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
        # T-15/T-23: 流式输出占位，非流式模式下不调用
        print(token, end="", flush=True)

    def on_tool_start(self, tool_name: str, args: dict) -> None:
        """工具调用开始，渲染折叠头部。"""
        import json
        args_preview = json.dumps(args, ensure_ascii=False)
        if len(args_preview) > 60:
            args_preview = args_preview[:60] + "..."
        console.print(f"[dim cyan]⚙ {tool_name}({args_preview})[/dim cyan]")

    def on_tool_end(self, tool_name: str, result: str) -> None:
        """工具调用结束，更新头部状态符号。"""
        preview = result[:100].replace("\n", " ") if result else ""
        if len(result) > 100:
            preview += "..."
        console.print(f"[dim green]✓ {tool_name}: {preview}[/dim green]")

    def render_plan(self, plan) -> None:
        """渲染计划步骤列表（带状态图标）。接受 Plan 对象或 dict。"""
        from rich.panel import Panel as RichPanel

        if isinstance(plan, dict):
            goal = plan.get("goal", "")
            steps = plan.get("steps", [])
        else:
            goal = getattr(plan, "goal", "")
            steps = getattr(plan, "steps", [])

        lines = []
        for step in steps:
            status = step.get("status", "pending")
            icon = STATUS_ICONS.get(status, "?")
            desc = step.get("desc", step.get("description", ""))
            lines.append(f"  {icon} {step.get('id', '?')}. {desc}")

        content = "\n".join(lines) if lines else "（无步骤）"
        console.print(RichPanel(content, title=f"计划：{goal}", border_style="cyan"))

    def print_status(self, message: str) -> None:
        console.print(f"[dim]{message}[/dim]")

    def print_error(self, message: str) -> None:
        console.print(f"[bold red]错误：{message}[/bold red]")
