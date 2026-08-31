"""Rich 渲染层：流式输出、工具调用折叠面板、计划步骤进度。"""

from __future__ import annotations

import shutil
from io import StringIO
from typing import TYPE_CHECKING, Callable

from rich.console import Console
from rich.panel import Panel

if TYPE_CHECKING:
    from agent.tui.app import AstroApp

STATUS_ICONS = {"pending": "☐", "running": "⚙", "done": "✓", "failed": "✗"}


def _get_width() -> int:
    # 减去 3：1 为滚动条，2 为安全余量，避免 Rich 内容溢出输出窗口宽度
    return max(40, shutil.get_terminal_size((80, 24)).columns - 3)


def _rich_to_ansi(fn: Callable[[Console], None], width: int | None = None) -> str:
    """将 Rich 渲染内容转为带 ANSI 转义码的字符串。"""
    # Rich 不直接控制 prompt_toolkit 的输出窗口，而是先渲染到内存字符串，
    # 再由 AstroApp 统一追加，避免两个终端渲染系统争用 stdout。
    buf = StringIO()
    cap = Console(file=buf, force_terminal=True, width=width or _get_width())
    fn(cap)
    return buf.getvalue()


def _preview_args(args: dict) -> str:
    import json
    for v in args.values():
        if isinstance(v, str):
            s = v.replace("\n", "↵")
            return s[:60] + ("…" if len(s) > 60 else "")
    return json.dumps(args, ensure_ascii=False)[:60]


def _truncate_result(result: str, max_lines: int = 20) -> str:
    lines = result.splitlines()
    if len(lines) > max_lines:
        return "\n".join(lines[:max_lines]) + "\n…（仅展示前 20 行）"
    return result


class Renderer:
    """TUI 渲染层：所有输出路由到 AstroApp.output_field，未设置时降级 print。"""

    def __init__(self) -> None:
        self._app: AstroApp | None = None

    def set_app(self, app: AstroApp) -> None:
        """绑定 AstroApp 实例，输出将写入其 output_field。"""
        self._app = app

    # ── 核心发射接口 ──────────────────────────────────────

    def _emit(self, text: str) -> None:
        """发送纯文本 / ANSI 字符串到输出区；app 未设置时降级 print。"""
        if self._app:
            self._app.append_output(text)
        else:
            print(text, end="", flush=True)

    def _emit_rich(self, fn: Callable[[Console], None]) -> None:
        """将 Rich 渲染内容转为 ANSI 字符串后发射。"""
        self._emit(_rich_to_ansi(fn))

    # ── AgentLoop 回调 ────────────────────────────────────

    def on_token(self, token: str) -> None:
        """接收流式 token，直接追加到输出缓冲。"""
        # 这是注入 AgentLoop 的回调；loop 只发事件，不依赖 prompt_toolkit/Rich。
        self._emit(token)

    def on_tool_start(self, tool_name: str, args: dict) -> None:
        """工具调用开始，渲染折叠头部行。"""
        preview = _preview_args(args)
        self._emit_rich(
            lambda c: c.print(
                f"[bold cyan]▶ {tool_name}[/bold cyan][dim]({preview})[/dim]"
            )
        )

    def on_tool_end(self, tool_name: str, result: str, status: str = "ok") -> None:
        """工具调用结束，渲染状态面板。"""
        # 完整结果仍保存在 messages，这里截断仅影响屏幕展示，避免大文件输出刷屏。
        icon = "[green]✓[/green]" if status == "ok" else "[red]✗[/red]"
        preview = _truncate_result(result)
        self._emit_rich(
            lambda c: c.print(
                Panel(f"{icon} {tool_name}\n{preview}", border_style="dim")
            )
        )

    # ── 计划渲染 ──────────────────────────────────────────

    def render_plan(self, plan) -> None:
        """渲染计划步骤列表（带状态图标）。接受 Plan 对象或 dict。"""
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
        self._emit_rich(
            lambda c: c.print(
                Panel(content, title=f"计划：{goal}", border_style="cyan")
            )
        )

    # ── 工具性消息 ────────────────────────────────────────

    def print_status(self, message: str) -> None:
        self._emit_rich(lambda c: c.print(f"[dim]{message}[/dim]"))

    def print_error(self, message: str) -> None:
        self._emit_rich(lambda c: c.print(f"[bold red]错误：{message}[/bold red]"))
