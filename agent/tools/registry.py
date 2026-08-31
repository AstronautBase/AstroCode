"""工具注册表：存储工具 handler 与 OpenAI function schema，提供统一查询接口。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class ToolEntry:
    """一个工具的内部记录：名称、可调用实现和给模型看的参数 schema。"""
    name: str
    handler: Callable[..., "ToolResult"]  # noqa: F821
    schema: dict  # OpenAI function calling schema


class ToolRegistry:
    """工具名称到实现的映射，也是 LLM 与本地工具之间的边界。"""

    def __init__(self):
        self._tools: dict[str, ToolEntry] = {}

    def register(self, name: str, handler: Callable, schema: dict) -> None:
        # 注册时同时保存 handler 和 schema，避免模型清单与本地实现不同步。
        # 重复名称会覆盖旧注册，这是装配阶段修正工具实现时的既定行为。
        self._tools[name] = ToolEntry(name=name, handler=handler, schema=schema)

    def get(self, name: str) -> ToolEntry | None:
        return self._tools.get(name)

    def to_openai_tools(self) -> list[dict]:
        """把内部记录包装成 OpenAI ``tools`` 参数所需的格式。"""
        return [
            {"type": "function", "function": entry.schema}
            for entry in self._tools.values()
        ]

    def without(self, *names: str) -> "ToolRegistry":
        """返回移除了指定工具的新注册表副本，不影响原注册表。"""
        new_reg = ToolRegistry()
        for name, entry in self._tools.items():
            if name not in names:
                new_reg._tools[name] = entry
        return new_reg

    def __contains__(self, name: str) -> bool:
        return name in self._tools
