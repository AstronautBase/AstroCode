"""OpenAI 兼容 LLM 客户端：支持同步调用和流式调用，处理 tool calling。"""

from __future__ import annotations

from typing import Generator

from openai import OpenAI

import logging

from agent.core.config import Config

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """LLM API 调用失败时抛出，供上层统一处理。"""


class LLMClient:
    """OpenAI Chat Completions 的薄适配层。

    其他模块只依赖这里的 ``chat``/``stream`` 契约，不直接接触 OpenAI
    SDK 的 response 对象。这样替换兼容接口、模拟 LLM 或集中处理异常时，
    不需要修改主循环和计划系统。
    """

    def __init__(self, config: Config):
        # 客户端实例只在构造时读取配置；后续请求统一复用连接配置和模型名。
        self._client = OpenAI(api_key=config.api_key, base_url=config.base_url)
        self._model = config.model

    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        max_tokens: int | None = None,
    ) -> dict:
        """非流式调用，返回稳定的 assistant message dict。

        ``tools`` 和 ``max_tokens`` 仅在调用方提供时加入 kwargs，避免把
        ``None`` 传给不同兼容实现后产生参数兼容性问题。
        """
        kwargs: dict = {"model": self._model, "messages": messages}
        if tools:
            kwargs["tools"] = tools
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens

        log.debug("→ LLM 请求 model=%s messages=%d tools=%d",
                  self._model, len(messages), len(tools) if tools else 0)
        try:
            response = self._client.chat.completions.create(**kwargs)
        except Exception as e:
            # SDK 的异常类型很多，这里统一转成项目自己的 LLMError；上层
            # 不必绑定某个供应商的异常类，同时保留原异常作为 cause 便于调试。
            log.error("LLM API 调用失败: %s", e)
            raise LLMError(f"LLM API 调用失败: {e}") from e

        # 只提取 Agent 需要的字段，避免把 SDK 对象放进会话 JSON 或消息历史。
        msg = response.choices[0].message
        usage = response.usage
        log.debug("← LLM 响应 finish_reason=%s tool_calls=%s prompt=%s completion=%s",
                  response.choices[0].finish_reason,
                  len(msg.tool_calls) if msg.tool_calls else 0,
                  usage.prompt_tokens if usage else "?",
                  usage.completion_tokens if usage else "?")
        result: dict = {"role": msg.role, "content": msg.content or ""}
        if msg.tool_calls:
            result["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in msg.tool_calls
            ]
        return result

    @staticmethod
    def _new_tool_call_entry() -> dict:
        """创建一个可累积的标准化 tool_call 缓冲项。"""
        return {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}

    def _merge_tool_call_delta(self, buf: dict, tc) -> None:
        """将一个分片 delta 合并到对应缓冲项中。

        流式响应可能把函数名和 JSON 参数拆成多个 chunk，因此这里采用
        字符串追加；不能假设单个 chunk 就是完整、可解析的调用。
        """
        if tc.id:
            buf["id"] = tc.id
        if tc.function:
            if tc.function.name:
                buf["function"]["name"] += tc.function.name
            if tc.function.arguments:
                buf["function"]["arguments"] += tc.function.arguments

    def stream(self, messages: list[dict], tools: list[dict] | None = None) -> Generator[str | dict, None, None]:
        """流式调用：yield 文本 token，结束时再 yield 完整 tool_call。

        上层可以即时显示文本；工具调用则必须等流结束后重组完毕，再交给
        ``ToolExecutor``，从而避免把半截 JSON 当成工具参数执行。
        """
        import openai

        kwargs: dict = {"model": self._model, "messages": messages, "stream": True}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        log.debug("→ LLM 流式请求 model=%s messages=%d tools=%d",
                  self._model, len(messages), len(tools) if tools else 0)
        try:
            stream_iter = self._client.chat.completions.create(**kwargs)
        except Exception as e:
            log.error("LLM API 流式调用失败: %s", e)
            raise LLMError(f"LLM API 流式调用失败: {e}") from e

        # 同一轮响应可能包含多个并行工具调用。API 用 tc.index 标识调用槽位，
        # 因此按 index 分桶累积，而不是把所有 delta 拼成一个调用。
        tool_calls_buf: dict[int, dict] = {}

        try:
            for chunk in stream_iter:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if not delta:
                    continue

                # 文本和 tool_calls 可以在同一流中交错出现，分别处理。
                if delta.content:
                    yield delta.content

                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        if idx not in tool_calls_buf:
                            tool_calls_buf[idx] = self._new_tool_call_entry()
                        self._merge_tool_call_delta(tool_calls_buf[idx], tc)
        except Exception as e:
            log.error("LLM 流式迭代中断: %s", e)
            raise LLMError(f"LLM 流式迭代失败: {e}") from e

        # 只有流正常结束后才能确定参数完整；按 index 排序保证并行调用的
        # 输出顺序稳定，便于测试、日志和上层消息重放。
        for idx in sorted(tool_calls_buf):
            log.debug("← 工具调用 %s", tool_calls_buf[idx]["function"]["name"])
            yield tool_calls_buf[idx]
