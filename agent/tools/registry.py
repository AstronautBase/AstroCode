"""工具注册表：存储工具 handler 与 OpenAI function schema，提供统一查询接口。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class ToolEntry:
    name: str
    handler: Callable[..., "ToolResult"]  # noqa: F821
    schema: dict  # OpenAI function calling schema


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolEntry] = {}

    def register(self, name: str, handler: Callable, schema: dict) -> None:
        self._tools[name] = ToolEntry(name=name, handler=handler, schema=schema)

    def get(self, name: str) -> ToolEntry | None:
        return self._tools.get(name)

    def to_openai_tools(self) -> list[dict]:
        """返回可直接传给 OpenAI API 的 tools 参数。"""
        return [
            {"type": "function", "function": entry.schema}
            for entry in self._tools.values()
        ]

    def __contains__(self, name: str) -> bool:
        return name in self._tools
