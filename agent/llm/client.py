"""OpenAI 兼容 LLM 客户端：支持同步调用和流式调用，处理 tool calling。"""

from __future__ import annotations

from typing import Generator

from openai import OpenAI

from agent.core.config import Config
from agent.core.logger import get_logger

log = get_logger(__name__)


class LLMClient:
    def __init__(self, config: Config):
        self._client = OpenAI(api_key=config.api_key, base_url=config.base_url)
        self._model = config.model

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """非流式调用，返回 assistant message dict（含 content 和 tool_calls）。"""
        kwargs: dict = {"model": self._model, "messages": messages}
        if tools:
            kwargs["tools"] = tools

        log.debug("→ LLM 请求 model=%s messages=%d tools=%d",
                  self._model, len(messages), len(tools) if tools else 0)
        try:
            response = self._client.chat.completions.create(**kwargs)
        except Exception as e:
            log.error("LLM API 调用失败: %s", e)
            raise RuntimeError(f"LLM API 调用失败: {e}") from e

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

    def stream(self, messages: list[dict], tools: list[dict] | None = None) -> Generator[str | dict, None, None]:
        """流式调用，yield 文本 token 或完整 tool_call dict。"""
        raise NotImplementedError  # T-15 实现
