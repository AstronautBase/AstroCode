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
        # 取第一个 str 类型值作为关键参数预览
        key_param_preview: str = ""
        for v in args.values():
            if isinstance(v, str):
                key_param_preview = v
                break
        if not key_param_preview:
            key_param_preview = json.dumps(args, ensure_ascii=False)[:60]
        console.print(f"[bold cyan]▶ {tool_name}[/bold cyan][dim]({key_param_preview})[/dim]")

    def on_tool_end(self, tool_name: str, result: str, status: str = "ok") -> None:
        """工具调用结束，渲染状态符号和截断输出。"""
        lines = result.splitlines() if result else []
        truncated = False
        if len(lines) > 20:
            lines = lines[:20]
            truncated = True
        preview = "\n".join(lines)
        if truncated:
            preview += "\n...（展开查看全部）"
        if status == "ok":
            icon = "[green]✓[/green]"
        else:
            icon = "[red]✗[/red]"
        console.print(Panel(f"{icon} {tool_name}\n{preview}", border_style="dim"))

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
