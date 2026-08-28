"""Rich 渲染层：流式输出、工具调用折叠面板、计划步骤进度。"""

from __future__ import annotations

from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel

console = Console()

STATUS_ICONS = {"pending": "☐", "running": "⚙", "done": "✓", "failed": "✗"}


class Renderer:
    def __init__(self):
        self._live: Live | None = None
        self._buffer: str = ""

    def on_token(self, token: str) -> None:
        """接收流式 token，追加到当前输出缓冲。"""
        raise NotImplementedError  # T-15/T-23 实现

    def on_tool_start(self, tool_name: str, args: dict) -> None:
        """工具调用开始，渲染折叠头部。"""
        raise NotImplementedError  # T-25 实现

    def on_tool_end(self, tool_name: str, result: str) -> None:
        """工具调用结束，更新头部状态符号。"""
        raise NotImplementedError  # T-25 实现

    def render_plan(self, plan) -> None:
        """渲染计划步骤列表（带状态图标）。"""
        raise NotImplementedError  # T-14 实现

    def print_status(self, message: str) -> None:
        console.print(f"[dim]{message}[/dim]")

    def print_error(self, message: str) -> None:
        console.print(f"[bold red]错误：{message}[/bold red]")
