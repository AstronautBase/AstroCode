"""OpenAI 兼容 LLM 客户端：支持同步调用和流式调用，处理 tool calling。"""

from __future__ import annotations

from typing import Generator

from openai import OpenAI

from agent.core.config import Config


class LLMClient:
    def __init__(self, config: Config):
        self._client = OpenAI(api_key=config.api_key, base_url=config.base_url)
        self._model = config.model

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """非流式调用，返回 assistant message dict。"""
        raise NotImplementedError  # T-02 实现

    def stream(self, messages: list[dict], tools: list[dict] | None = None) -> Generator[str | dict, None, None]:
        """流式调用，yield 文本 token 或完整 tool_call dict。"""
        raise NotImplementedError  # T-15 实现
