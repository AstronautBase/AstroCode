"""OpenAI 兼容 LLM 客户端：支持同步调用和流式调用，处理 tool calling。"""

from __future__ import annotations

from typing import Generator

from openai import OpenAI

import logging

from agent.core.config import Config

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """LLM API 调用失败时抛出。"""


class LLMClient:
    def __init__(self, config: Config):
        self._client = OpenAI(api_key=config.api_key, base_url=config.base_url)
        self._model = config.model

    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        max_tokens: int | None = None,
    ) -> dict:
        """非流式调用，返回 assistant message dict（含 content 和 tool_calls）。"""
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
            log.error("LLM API 调用失败: %s", e)
            raise LLMError(f"LLM API 调用失败: {e}") from e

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
        return {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}

    def _merge_tool_call_delta(self, buf: dict, tc) -> None:
        """将单个 tool_call delta 合并到 buf 中。"""
        if tc.id:
            buf["id"] = tc.id
        if tc.function:
            if tc.function.name:
                buf["function"]["name"] += tc.function.name
            if tc.function.arguments:
                buf["function"]["arguments"] += tc.function.arguments

    def stream(self, messages: list[dict], tools: list[dict] | None = None) -> Generator[str | dict, None, None]:
        """流式调用：yield str（文本 token）或 dict（完整 tool_call）。"""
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

        tool_calls_buf: dict[int, dict] = {}

        try:
            for chunk in stream_iter:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if not delta:
                    continue

                # 文本 token
                if delta.content:
                    yield delta.content

                # 工具调用 delta 累积
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        if idx not in tool_calls_buf:
                            tool_calls_buf[idx] = self._new_tool_call_entry()
                        self._merge_tool_call_delta(tool_calls_buf[idx], tc)
        except Exception as e:
            log.error("LLM 流式迭代中断: %s", e)
            raise LLMError(f"LLM 流式迭代失败: {e}") from e

        # 流结束后，逐个 yield 完整的 tool_call dict
        for idx in sorted(tool_calls_buf):
            log.debug("← 工具调用 %s", tool_calls_buf[idx]["function"]["name"])
            yield tool_calls_buf[idx]
