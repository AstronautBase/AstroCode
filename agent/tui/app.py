"""TUI 入口：prompt_toolkit Application + asyncio + OpenCode 风格 intro/对话双态布局。"""

from __future__ import annotations

import asyncio
import queue
import re
import shutil
import uuid
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Callable

from prompt_toolkit import Application
from prompt_toolkit.data_structures import Point
from prompt_toolkit.filters import Condition, has_focus
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import (
    ConditionalContainer,
    HSplit,
    VSplit,
    Window,
)
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension as D
from prompt_toolkit.layout.margins import ScrollbarMargin
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import TextArea
from rich.console import Console as RichConsole
from rich.text import Text

# 用于剥离 ANSI 转义码，精确计算渲染行数（避免 fragment_lines 越界崩溃）
_ANSI_RE = re.compile(r"\x1b\[[^a-zA-Z]*[a-zA-Z]|\x1b[^[]")

from prompt_toolkit.mouse_events import MouseEvent, MouseEventType

from agent.core.config import Config
import logging

from agent.core.logger import setup_logging
from agent.core.loop import AgentLoop
from agent.llm.client import LLMError
from agent.core.state import AgentState, Mode
from agent.tui.commands import CommandRouter
from agent.tui.renderer import Renderer, _rich_to_ansi

log = logging.getLogger(__name__)

# ──────────────────────────────────────────────────────────────────────────────
# Logo 字符画常量
# ──────────────────────────────────────────────────────────────────────────────

_ASTRO_ROWS = [
    "▄▀▀▄  ▄▀▀▀  ▀██▀  █▀▀▄  ▄▀▀▄ ",
    "█▀▀█  ▀▀▀▄   ██   █▀▀▀  █  █ ",
    "█  █  ▄▄▄▀   ██   █  █  ▀▄▄▀ ",
]
_CODE_ROWS = [
    " ▄▀▀▀  ▄▀▀▄  █▀▀▄  █▀▀▀",
    " █     █  █  █  █  █▀▀▀",
    " ▀▄▄▄  ▀▄▄▀  █▄▄▀  █▄▄▄",
]


# ──────────────────────────────────────────────────────────────────────────────
# 可滚动输出控制器（支持鼠标滚轮）
# ──────────────────────────────────────────────────────────────────────────────

class _ScrollableOutputControl(FormattedTextControl):
    """
    继承 FormattedTextControl，重写 mouse_handler 支持鼠标滚轮滚动。
    滚动状态保存在 AstroApp._view_offset：0 = 底部（自动滚动），正数 = 向上偏移。
    """

    def __init__(self, app_ref: "AstroApp", **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._app_ref = app_ref

    def mouse_handler(self, mouse_event: MouseEvent) -> object:
        app = self._app_ref
        if mouse_event.event_type == MouseEventType.SCROLL_UP:
            app._view_offset = min(
                app._render_line_count, app._view_offset + 3
            )
            app._pt_app.invalidate()
            return None  # 事件已处理
        if mouse_event.event_type == MouseEventType.SCROLL_DOWN:
            app._view_offset = max(0, app._view_offset - 3)
            app._pt_app.invalidate()
            return None
        return super().mouse_handler(mouse_event)


# ──────────────────────────────────────────────────────────────────────────────
# 样式
# ──────────────────────────────────────────────────────────────────────────────

_APP_STYLE = Style.from_dict({
    "bg":                   "bg:#0d1117 fg:#c9d1d9",
    "output":               "bg:#0d1117 fg:#c9d1d9",
    "separator":            "fg:#30363d",
    "statusbar":            "bg:#161b22 fg:#8b949e",
    "statusbar.mode":       "bg:ansibrightcyan fg:#0d1117 bold",
    "prompt":               "fg:#58a6ff bold",
    "hint":                 "fg:#484f58",
    # intro 输入面板
    "accent-bar":           "bg:ansibrightcyan",           # 左侧细竖线，与 ASTRO logo 同色
    "input-bg":             "bg:#161b22 fg:#c9d1d9",       # 面板底色（比主背景略亮）
    "input-info":           "bg:#161b22 fg:#484f58",       # 面板内模型信息行
    "intro-mode":           "fg:ansibrightcyan bold",      # intro 面板内模式文字，与 ASTRO logo 同色
    "scrollbar.background": "bg:#161b22",
    "scrollbar.button":     "bg:#30363d",
})


# ──────────────────────────────────────────────────────────────────────────────
# Intro 屏内容生成（Logo + 提示，Rich 居中输出）
# ──────────────────────────────────────────────────────────────────────────────

def _make_intro_content(_config: Config) -> str:
    """生成 intro 界面 ANSI 字符串（仅 Logo + 副标题）。"""
    width = shutil.get_terminal_size((80, 24)).columns
    buf = StringIO()
    cap = RichConsole(file=buf, force_terminal=True, width=width)
    cap.print()
    for a_row, c_row in zip(_ASTRO_ROWS, _CODE_ROWS):
        line = Text()
        line.append(a_row, style="bold bright_cyan")
        line.append(c_row, style="bold bright_yellow")
        cap.print(line, justify="center")
    cap.print()
    cap.print("[dim]AI Coding Agent · v0.1[/dim]", justify="center")
    return buf.getvalue()


# ──────────────────────────────────────────────────────────────────────────────
# AstroApp
# ──────────────────────────────────────────────────────────────────────────────

class AstroApp:
    """
    OpenCode 风格双态 TUI：
      - Intro 界面：全屏居中 Logo + 输入框（首次使用）
      - 对话界面：上方可滚动输出（ANSI 渲染）+ 底部固定输入框
    Agent 在 asyncio.run_in_executor 线程中运行，通过 call_soon_threadsafe 安全更新 UI。
    """

    def __init__(
        self,
        config: Config,
        state: AgentState,
        loop: AgentLoop,
        router: CommandRouter,
        renderer: Renderer,
        store,
        session,
    ) -> None:
        self._config = config
        self._state = state
        self._loop = loop
        self._router = router
        self._renderer = renderer
        self._store = store
        self._session = session

        # ── 运行时状态 ────────────────────────────────────
        self._output_content: str = ""
        self._pt_loop: asyncio.AbstractEventLoop | None = None
        self._awaiting_confirm = False
        self._confirm_queue: queue.Queue[str] = queue.Queue()
        self._is_running = False
        self._named = False
        self._is_intro = True   # 初始显示 intro 界面

        # 滚动状态：0 = 底部（自动追尾），正数 = 向上偏移 N 行
        self._view_offset: int = 0
        # render 快照：text() 与 get_cursor_position() 使用同一内容，避免越界崩溃
        self._render_line_count: int = 0

        # 预生成 intro 内容（避免重复计算）
        self._intro_ansi = _make_intro_content(config)

        # ── 输出区控制器（快照模式 + 鼠标滚轮支持）────────
        self._output_ctrl = _ScrollableOutputControl(
            app_ref=self,
            text=self._snapshot_text,
            focusable=False,
            get_cursor_position=self._snapshot_cursor,
        )

        # ── 两个输入框：intro 左竖线面板 / chat 底部栏 ───
        # intro 页：左竖线面板内的输入（multiline=True 使长文本自动换行并撑高面板）
        self._intro_input = TextArea(
            height=D(min=1),
            multiline=True,
            wrap_lines=True,
            prompt=[("class:prompt", "> ")],
            style="class:input-bg",
        )
        # chat 页：底部固定输入栏
        self._chat_input = TextArea(
            height=1,
            multiline=True,
            wrap_lines=True,
            style="class:bg",
        )
        # 向外暴露当前活跃输入框（兼容旧引用）
        self.input_field = self._chat_input

        # 键绑定（须在 input_field 之后创建）
        self._kb = self._make_keybindings()

        # ── 布局过滤器 ────────────────────────────────────
        is_intro = Condition(lambda: self._is_intro)

        # intro 输入面板：
        #   - width=D(preferred=68) 固定宽度，切换 Mode 时面板不扩宽
        #   - 左侧 1char 蓝竖线
        #   - 上下 1行内边距；输入行可随文本换行而纵向扩展
        _intro_panel = VSplit([
            Window(width=1, style="class:accent-bar"),   # 左细蓝竖线（1char）
            HSplit([
                Window(height=1, style="class:input-bg"),   # 上内边距
                VSplit([
                    Window(width=2, style="class:input-bg"),   # 左内间距
                    self._intro_input,
                    Window(width=1, style="class:input-bg"),   # 右内间距
                ]),
                Window(
                    height=1,
                    content=FormattedTextControl(self._get_intro_info_text),
                    style="class:input-bg",
                ),
                Window(height=1, style="class:input-bg"),   # 下内边距
            ], style="class:input-bg"),
        ], style="class:input-bg", width=D(min=48, preferred=68, max=80))

        # ── Application ──────────────────────────────────
        self._pt_app = Application(
            layout=Layout(
                HSplit([
                    # ===== Intro 界面：Logo + 左竖线输入面板（居中，随输入高度自适应）=====
                    ConditionalContainer(
                        content=HSplit([
                            Window(height=D(weight=1), style="class:bg"),
                            Window(
                                content=FormattedTextControl(
                                    text=lambda: ANSI(self._intro_ansi),
                                    focusable=False,
                                ),
                                style="class:bg",
                                wrap_lines=False,
                            ),
                            Window(height=1, style="class:bg"),
                            # 居中输入面板（面板 width 固定，spacer 弹性吸收剩余空间）
                            VSplit([
                                Window(style="class:bg"),
                                _intro_panel,
                                Window(style="class:bg"),
                            ]),
                            Window(height=D(weight=2), style="class:bg"),
                        ]),
                        filter=is_intro,
                    ),
                    # ===== 对话界面：可滚动输出区 =====
                    ConditionalContainer(
                        content=Window(
                            content=self._output_ctrl,
                            wrap_lines=True,
                            style="class:output",
                            right_margins=[ScrollbarMargin(display_arrows=True)],
                        ),
                        filter=~is_intro,
                    ),
                    # 分隔线（对话界面专用）
                    ConditionalContainer(
                        content=Window(height=1, char="─", style="class:separator"),
                        filter=~is_intro,
                    ),
                    # 底部输入栏（对话界面专用）：上下各 1 行间隙
                    ConditionalContainer(
                        content=HSplit([
                            Window(height=1, style="class:bg"),
                            VSplit([
                                Window(
                                    width=2,
                                    content=FormattedTextControl(
                                        lambda: [("class:prompt", "> ")]
                                    ),
                                ),
                                self._chat_input,
                            ]),
                            Window(height=1, style="class:bg"),
                        ]),
                        filter=~is_intro,
                    ),
                    # 状态栏（仅对话界面显示）
                    ConditionalContainer(
                        content=Window(
                            height=1,
                            content=FormattedTextControl(self._get_status_text),
                            style="class:statusbar",
                        ),
                        filter=~is_intro,
                    ),
                ]),
                focused_element=self._intro_input,
            ),
            key_bindings=self._kb,
            full_screen=True,
            style=_APP_STYLE,
            mouse_support=True,
        )

    # ── 输出 ──────────────────────────────────────────────────────────────────

    def append_output(self, text: str) -> None:
        """线程安全地向输出区追加文本（可从 agent 线程调用）。"""
        # 规范化换行（Windows \r\n → \n，孤立 \r 删除）
        text = text.replace("\r\n", "\n").replace("\r", "")
        self._output_content += text
        if self._pt_loop and not self._pt_loop.is_closed():
            self._pt_loop.call_soon_threadsafe(self._pt_app.invalidate)

    # ── render 快照方法（保证 text / cursor_position 基于同一内容）──────────────

    def _snapshot_text(self) -> ANSI:
        """
        每次 render 时抓取内容快照，同步更新 _render_line_count。
        text() 先于 get_cursor_position() 被调用，确保两者一致。
        """
        snapshot = self._output_content          # 原子读取（Python 字符串不可变）
        plain = _ANSI_RE.sub("", snapshot)
        self._render_line_count = plain.count("\n")
        return ANSI(snapshot)

    def _snapshot_cursor(self) -> Point:
        """基于快照行数和滚动偏移返回游标位置，永不超出 fragment_lines 边界。"""
        y = max(0, self._render_line_count - self._view_offset)
        return Point(x=0, y=y)

    def _emit_rich(self, fn: Callable[[RichConsole], None]) -> None:
        """将 Rich 渲染结果转为 ANSI 字符串后发送到输出区。"""
        self.append_output(_rich_to_ansi(fn))

    # ── intro 面板信息行 ──────────────────────────────────────────────────────

    def _get_intro_info_text(self) -> list:
        """intro 输入面板底部：模式（纯色文字，无底色）+ 模型名 + 当前目录。
        mode 固定 4 字符宽（左对齐补空格），避免切换 mode 时面板宽度抖动。
        """
        mode = f"{self._state.mode.value.upper():<4}"   # 固定 4 char，防宽度变化
        cwd = Path.cwd().name
        return [
            ("class:intro-mode", f"  {mode}"),
            ("class:input-info", f"  ·  {self._config.model}  ·  {cwd}"),
        ]

    # ── 状态栏 ────────────────────────────────────────────────────────────────

    def _get_status_text(self) -> list:
        mode = self._state.mode.value.upper()
        name = self._state.session_name or "新会话"
        suffix = "  [运行中…]" if self._is_running else ""
        return [
            ("class:statusbar.mode", f" {mode} "),
            ("class:statusbar", f" · {name}{suffix} · Shift+Tab 切换 · /exit 退出"),
        ]

    # ── 键绑定 ────────────────────────────────────────────────────────────────

    def _make_keybindings(self) -> KeyBindings:
        kb = KeyBindings()
        intro_inp = self._intro_input
        chat_inp = self._chat_input

        # ── Intro 页 Enter：首次提交，切换到对话界面 ──────
        @kb.add("enter", filter=has_focus(intro_inp), eager=True)
        def on_enter_intro(event) -> None:
            text = intro_inp.text.strip()
            intro_inp.text = ""
            if not text:
                return
            # 先切换焦点再改状态，避免 redraw 找不到焦点控件
            event.app.layout.focus(chat_inp)
            self._is_intro = False
            self._view_offset = 0   # 回到底部，追踪新内容
            self._emit_user_message(text)
            asyncio.ensure_future(self._process_input(text))

        # ── Chat 页 Enter：普通对话 / 确认回复 ───────────
        @kb.add("enter", filter=has_focus(chat_inp), eager=True)
        def on_enter_chat(event) -> None:
            text = chat_inp.text.strip()
            chat_inp.text = ""
            if not text:
                return
            if self._awaiting_confirm:
                self._awaiting_confirm = False
                self._confirm_queue.put(text)
                return
            if self._is_running:
                return
            self._view_offset = 0   # 回到底部，追踪新内容
            self._emit_user_message(text)
            asyncio.ensure_future(self._process_input(text))

        @kb.add("escape", "enter", filter=has_focus(chat_inp))
        def on_meta_enter(event) -> None:
            """Alt+Enter 插入换行（多行输入）。"""
            chat_inp.buffer.insert_text("\n")

        # ── 输出区键盘滚动 ────────────────────────────────
        @kb.add("pageup")
        def on_pageup(event) -> None:
            self._view_offset = min(self._render_line_count, self._view_offset + 20)
            self._pt_app.invalidate()

        @kb.add("pagedown")
        def on_pagedown(event) -> None:
            self._view_offset = max(0, self._view_offset - 20)
            self._pt_app.invalidate()

        @kb.add("c-end")
        def on_ctrl_end(event) -> None:
            """Ctrl+End 跳回最底部（恢复自动追尾）。"""
            self._view_offset = 0
            self._pt_app.invalidate()

        @kb.add("s-tab")
        def on_shift_tab(event) -> None:
            new_mode = self._state.cycle_mode()
            if not self._is_intro:
                self._emit_rich(
                    lambda c: c.print(
                        f"[dim]→ 模式已切换至 [{new_mode.value.upper()}][/dim]\n"
                    )
                )

        @kb.add("escape", filter=Condition(lambda: self._is_running))
        def on_escape_cancel(event) -> None:
            """ESC 取消当前 agent 轮次（运行中），不退出程序。"""
            self._loop.cancel()
            self._emit_rich(lambda c: c.print("[dim]已请求取消，等待当前步骤完成...[/dim]"))

        @kb.add("c-c")
        def on_ctrl_c(event) -> None:
            active = intro_inp if self._is_intro else chat_inp
            if active.text:
                active.text = ""
            else:
                self._pt_app.exit()

        @kb.add("c-d")
        def on_ctrl_d(event) -> None:
            self._pt_app.exit()

        return kb

    # ── 用户消息渲染 ──────────────────────────────────────────────────────────

    def _emit_user_message(self, text: str) -> None:
        """渲染用户消息：上下横线 + 亮色 > 文本，各留一行空白。"""
        from rich.rule import Rule
        def _render(c: RichConsole) -> None:
            c.print()
            c.print(Rule(style="#30363d"))
            c.print()
            c.print(f"  [bold #79c0ff]> {text}[/bold #79c0ff]")
            c.print()
            c.print(Rule(style="#30363d"))
            c.print()
        self._emit_rich(_render)

    # ── 确认回调 ──────────────────────────────────────────────────────────────

    def make_confirm_callback(self) -> Callable[[str], str]:
        """阻塞 agent 线程，等待用户在输入框回复确认问题。"""
        from rich.markup import escape

        def callback(prompt_text: str) -> str:
            # AgentLoop 在 executor 线程中运行，因此可以阻塞等待 Queue；主事件
            # 循环仍负责刷新界面和接收用户输入，不会冻结 TUI。
            escaped = escape(prompt_text)
            self._emit_rich(
                lambda c: c.print(f"[yellow]{escaped}[/yellow]")
            )
            self._awaiting_confirm = True
            return self._confirm_queue.get()
        return callback

    # ── 输入处理 ──────────────────────────────────────────────────────────────

    async def _process_input(self, text: str) -> None:
        """异步分发：命令路由 / Agent 执行 / 后处理。"""
        loop = asyncio.get_event_loop()

        # 先走本地命令路由；只有 /skill 返回的 prompt 文本会继续进入 LLM。
        if self._router.is_command(text):
            cmd_result = await loop.run_in_executor(None, lambda: self._router.dispatch(text))
            if isinstance(cmd_result, str) and cmd_result:
                # skill 命令：返回了要交给 LLM 的文本，fall through 继续执行
                text = cmd_result
            else:
                return

        self._is_running = True
        self._pt_app.invalidate()
        try:
            if self._state.mode == Mode.PLAN:
                await loop.run_in_executor(None, lambda: self._handle_plan_mode(text))
            else:
                self._loop.working_memory.reset_for_task(text)  # 新增
                try:
                    # LLM/工具执行可能阻塞，放入 executor 后 prompt_toolkit 事件循环
                    # 仍能处理流式刷新、ESC 和确认输入。
                    await loop.run_in_executor(None, lambda: self._loop.run(text))
                except LLMError as e:
                    self._emit_rich(
                        lambda c: c.print(f"[bold red]LLM 调用失败：{e}[/bold red]")
                    )
                    confirm_fn = self.make_confirm_callback()
                    retry = await loop.run_in_executor(
                        None, lambda: confirm_fn("是否重试？[y/N]")
                    )
                    if retry.lower() == "y":
                        try:
                            await loop.run_in_executor(None, lambda: self._loop.run(text))
                        except LLMError as e2:
                            self._emit_rich(
                                lambda c: c.print(f"[bold red]重试也失败了：{e2}[/bold red]")
                            )
            self.append_output("\n")
            # 循环结束后附加完成摘要
            summary = self._loop.working_memory.completion_summary()
            if summary:
                self.append_output("\n" + summary + "\n")
            await loop.run_in_executor(None, lambda: self._post_run_hooks(text))
        except SystemExit:
            self._pt_app.exit()
        except Exception as e:
            log.exception("处理输入时发生异常")
            self._emit_rich(lambda c: c.print(f"[bold red]错误：{e}[/bold red]"))
        finally:
            self._is_running = False
            self._pt_app.invalidate()

    # ── 后处理 ────────────────────────────────────────────────────────────────

    def _post_run_hooks(self, user_input: str) -> None:
        """首轮自动命名 + 会话持久化（在 agent 线程中执行）。"""
        if not self._named and not self._state.session_name:
            try:
                name_resp = self._loop.llm.chat(
                    [
                        {
                            "role": "system",
                            "content": "请用不超过10个中文字为这个对话会话起一个简短的名称，只输出名称本身，不要加引号或其他符号。",
                        },
                        {
                            "role": "user",
                            "content": (
                                self._loop.messages[0]["content"]
                                if self._loop.messages
                                else "新会话"
                            ),
                        },
                    ],
                    max_tokens=20,
                )
                self._state.session_name = (name_resp.get("content") or "").strip()[:10]
            except Exception as e:
                log.warning("会话自动命名失败: %s", e)
            if not self._state.session_name:
                self._state.session_name = (
                    f"{datetime.now().strftime('%Y%m%d')}-{self._state.session_id[:6]}"
                )
            self._named = True
        _sync_session_state(self._session, self._state, self._loop)
        self._store.save(self._session)

    # ── Plan 模式 ─────────────────────────────────────────────────────────────

    def _handle_plan_mode(self, user_input: str) -> None:
        """Plan 模式：生成 Markdown 计划 → 展示文件内容 → [y/e/n] → 执行。"""
        import os
        import subprocess

        from agent.plan.planner import Planner, parse_markdown_plan
        from agent.plan.tracker import PlanTracker

        confirm = self.make_confirm_callback()
        planner = Planner(self._loop.llm)

        self._renderer.print_status("正在生成计划...")
        try:
            plan, plan_path = planner.generate(user_input, self._loop.messages)
        except ValueError as e:
            self._renderer.print_error(str(e))
            return

        # 展示计划文件内容（前 50 行）+ 路径
        try:
            file_lines = plan_path.read_text(encoding="utf-8").splitlines()
            preview_lines = file_lines[:50]
            preview = "\n".join(preview_lines)
            if len(file_lines) > 50:
                preview += f"\n... （仅显示前 50 行，共 {len(file_lines)} 行）"
        except OSError:
            preview = "(无法读取计划文件)"

        self._emit_rich(
            lambda c: c.print(f"\n[bold]计划文件：[/bold] {plan_path}\n\n[dim]{preview}[/dim]\n")
        )

        # Markdown 是审批边界：用户可以直接接受、打开编辑后重新解析，或取消；
        # 只有解析成功且明确选择 y 后才创建运行时 PlanTracker。
        while True:
            choice = confirm("[y] 开始执行 / [e] 用编辑器打开后按 Enter 确认 / [n] 取消").strip().lower()
            if choice == "n":
                self._renderer.print_status("已取消计划")
                return
            if choice == "e":
                editor = os.environ.get("EDITOR", "notepad" if os.name == "nt" else "vi")

                def _run_editor() -> None:
                    rc = subprocess.call([editor, str(plan_path)])
                    if rc != 0:
                        raise RuntimeError(f"编辑器退出码 {rc}")

                if self._pt_loop:
                    fut = asyncio.run_coroutine_threadsafe(
                        self._pt_app.run_in_terminal(_run_editor), self._pt_loop
                    )
                    try:
                        fut.result()
                    except RuntimeError as e:
                        self._renderer.print_error(str(e))
                        continue

                # 用户编辑后重新解析文件
                try:
                    new_text = plan_path.read_text(encoding="utf-8")
                    plan = parse_markdown_plan(new_text)
                except (ValueError, OSError) as e:
                    self._renderer.print_error(f"计划文件解析失败：{e}")
                    continue
                # 展示更新后的文件
                try:
                    updated_preview = "\n".join(new_text.splitlines()[:50])
                    self._emit_rich(
                        lambda c: c.print(f"\n[dim]{updated_preview}[/dim]\n")
                    )
                except Exception:
                    pass
                continue
            if choice == "y":
                break
            self._renderer.print_error("请输入 y / e / n")

        # 重置任务级工作记忆
        self._loop.working_memory.reset_for_task(user_input)

        # tracker 挂到共享 state 后，prompt builder 和 complete_step 工具都能
        # 访问同一个权威步骤状态。
        tracker = PlanTracker(plan, plan_path=plan_path, on_update=self._renderer.render_plan)
        self._state.current_tracker = tracker
        self._state.current_plan = plan.to_dict()
        self._session.plan_path = str(plan_path)

        # 启动第一步（渲染初始进度 ⚙1 ○2 ...）
        if plan.steps:
            plan.steps[0]["status"] = "running"
            tracker.on_update(tracker.plan)

        # 注入执行规则
        plan_inject = (
            "（系统注入）：计划已确认，正在执行中。请按步骤顺序执行，"
            "完成每个步骤后立即调用 complete_step(step_id, status) 工具推进计划。"
            "遇到无法完成的步骤，调用 complete_step(step_id, status='failed', note='原因')。"
            "不要跳步或提前执行后续步骤。\n"
            "验证说明：如果涉及了代码修改，最后需要进行必要的测试与验证"
        )
        self._loop.messages.append({"role": "system", "content": plan_inject})

        # 构造执行消息
        steps_text = "\n".join(
            f"步骤{s['id']}: {s['desc']}" for s in plan.steps
        )
        plan_msg = (
            f"请执行以下计划：\n\n{steps_text}\n\n"
            f"从步骤 {plan.steps[0]['id']} 开始，完成每步后调用 complete_step。"
        )

        try:
            self._loop.run(plan_msg)
        finally:
            self._state.current_tracker = None
            self._state.current_plan = None

        self._renderer.print_status("计划执行完成")

    # ── 启动 ──────────────────────────────────────────────────────────────────

    async def run_async(self) -> None:
        """主入口：运行 prompt_toolkit Application。"""
        self._pt_loop = asyncio.get_event_loop()
        await self._pt_app.run_async()


# ──────────────────────────────────────────────────────────────────────────────
# 模块级辅助函数
# ──────────────────────────────────────────────────────────────────────────────

def _sync_session_state(session, state: AgentState, loop: AgentLoop) -> None:
    """将运行时状态同步到 session 对象，供持久化使用。"""
    # Session 是持久化快照，不是运行时权威；保存前从 State/Loop 集中复制。
    session.id = state.session_id
    session.name = state.session_name
    session.mode = state.mode.value
    session.messages = loop.messages
    session.working_memory = loop.working_memory
    session.trusted_commands = state.trusted_commands
    session.todo_items = state.todo_items


def _build_registry(
    state: AgentState,
    config: "Config | None" = None,
    renderer: "Renderer | None" = None,
    llm_client: "LLMClient | None" = None,
    confirm_ref: "list | None" = None,
):
    """
    构建工具注册表和 Skill 注册表。
    config 和 renderer 均非 None 时注册 dispatch_subagent 工具。
    返回 (ToolRegistry, SkillRegistry, subagent_flush | None)。
    subagent_flush 是 dispatch_subagent 执行完毕后应先调用的 flush 回调。
    llm_client: 父 agent 的 LLMClient（共享实例）；为 None 时自行创建（仅向后兼容）。
    confirm_ref: 长度为 1 的列表，运行期持有 confirm_callback；子 agent 通过它继承父级回调。
    """
    from agent.skills.loader import SkillLoader
    from agent.skills.registry import SkillRegistry
    from agent.tools.load_skill import make_handler as make_load_skill_handler
    from agent.tools.load_skill import SCHEMA as load_skill_schema
    from agent.tools.registry import ToolRegistry
    from agent.tools import (
        bash, edit_file, glob_tool, grep_tool,
        list_dir, read_file, todo_write, write_file,
    )
    from agent.tools.verify import handler as verify_handler, SCHEMA as verify_schema

    # 所有工具都在装配层集中注册：core 只依赖抽象 Registry，不反向 import
    # 具体工具，也不会与 TUI 形成循环依赖。
    registry = ToolRegistry()
    registry.register("read_file",  read_file.handler,  read_file.SCHEMA)
    registry.register("write_file", write_file.handler, write_file.SCHEMA)
    registry.register("edit_file",  edit_file.handler,  edit_file.SCHEMA)
    registry.register("bash",       bash.handler,       bash.SCHEMA)
    registry.register("glob",       glob_tool.handler,  glob_tool.SCHEMA)
    registry.register("grep",       grep_tool.handler,  grep_tool.SCHEMA)
    registry.register("list_dir",   list_dir.handler,   list_dir.SCHEMA)
    registry.register("verify_project", verify_handler, verify_schema)
    registry.register(
        "todo_write",
        todo_write.make_handler(state),
        todo_write.SCHEMA,
    )
    from agent.tools.complete_step import SCHEMA as complete_step_schema
    from agent.tools.complete_step import make_handler as make_complete_step
    registry.register("complete_step", make_complete_step(state), complete_step_schema)

    # Skill 注册表
    skill_loader = SkillLoader()
    skill_index = skill_loader.load_index(Path.cwd())
    skill_registry = SkillRegistry(skill_index, skill_loader)

    # load_skill 工具
    registry.register("load_skill", make_load_skill_handler(skill_registry), load_skill_schema)

    # dispatch_subagent 工具
    subagent_flush: "Callable | None" = None
    if config is not None and renderer is not None:
        from agent.llm.client import LLMClient
        from agent.tools.dispatch_subagent import make_handler as make_dispatch_handler
        from agent.tools.dispatch_subagent import SCHEMA as dispatch_schema
        # 共享父 agent 的 LLMClient 实例；若未传入则创建新实例（向后兼容）
        shared_client = llm_client if llm_client is not None else LLMClient(config)
        cbs = _make_subagent_callbacks(renderer)
        subagent_flush = cbs["flush"]
        # confirm_callback 通过 confirm_ref 延迟绑定，使子 agent 继承父级 ask 回调
        _lazy_cb = (lambda p: confirm_ref[0](p)) if confirm_ref is not None else None
        dispatch_handler = make_dispatch_handler(
            llm_client=shared_client,
            registry=registry,
            config=config,
            current_depth=0,
            on_subagent_token=cbs["on_token"],
            on_subagent_tool_start=cbs["on_tool_start"],
            on_subagent_tool_end=cbs["on_tool_end"],
            parent_state=state,
            confirm_callback=_lazy_cb,
        )
        registry.register("dispatch_subagent", dispatch_handler, dispatch_schema)

    return registry, skill_registry, subagent_flush


def _make_subagent_callbacks(renderer: "Renderer") -> dict:
    """
    构建 subagent 的 TUI 渲染回调，所有输出经由 renderer._emit() 写入 TUI 缓冲区。
    token 输出加 "  │ " 前缀；超过终端宽度时手动折行并重新加前缀，
    确保折行续行也带竖线，不依赖 TUI 自动折行。
    """
    from agent.tui.renderer import _preview_args
    PREFIX = "  │ "
    PREFIX_LEN = len(PREFIX)

    # 跨 token 调用的可变状态
    at_line_start = [True]   # True = 下一个字符需先打印前缀
    current_col = [0]        # 当前行已写字符数（前缀后的内容列）

    def _max_content_width() -> int:
        """可用内容宽度 = 终端列数 - 前缀长度 - 1（安全边距）。"""
        cols = shutil.get_terminal_size((80, 24)).columns
        return max(20, cols - PREFIX_LEN - 1)

    def on_subagent_token(token: str) -> None:
        if not token:
            return
        max_w = _max_content_width()
        output: list[str] = []

        for i, segment in enumerate(token.split("\n")):
            if i > 0:
                # 源文本中的换行
                output.append("\n")
                at_line_start[0] = True
                current_col[0] = 0

            if not segment:
                continue

            # 行首加前缀
            if at_line_start[0]:
                output.append(PREFIX)
                at_line_start[0] = False
                current_col[0] = 0

            # 手动折行：超出 max_w 时插入换行 + 前缀
            pos = 0
            seg_len = len(segment)
            while pos < seg_len:
                available = max_w - current_col[0]
                if available <= 0:
                    output.append("\n")
                    output.append(PREFIX)
                    current_col[0] = 0
                    available = max_w
                chunk = min(available, seg_len - pos)
                output.append(segment[pos: pos + chunk])
                current_col[0] += chunk
                pos += chunk
                if pos < seg_len:
                    # 还有剩余，需要折行
                    output.append("\n")
                    output.append(PREFIX)
                    current_col[0] = 0

        if output:
            renderer._emit("".join(output))

    def flush() -> None:
        """子 agent 结束时，若当前行未换行则补一个换行，避免完成标记紧贴内容。"""
        if not at_line_start[0]:
            renderer._emit("\n")
            at_line_start[0] = True
            current_col[0] = 0

    def on_subagent_tool_start(tool_name: str, args: dict) -> None:
        # 子 agent 的工具调用折叠头加缩进前缀
        preview = _preview_args(args)
        _tn = tool_name
        _pv = preview
        renderer._emit_rich(
            lambda c: c.print(
                f"{PREFIX}[bold cyan]▶ {_tn}[/bold cyan][dim]({_pv})[/dim]"
            )
        )

    def on_subagent_tool_end(tool_name: str, result: str, status: str = "ok") -> None:  # noqa: ARG001
        icon = "[green]✓[/green]" if status == "ok" else "[red]✗[/red]"
        _icon = icon
        renderer._emit_rich(lambda c: c.print(f"{PREFIX}  {_icon}"))

    return {
        "on_token": on_subagent_token,
        "on_tool_start": on_subagent_tool_start,
        "on_tool_end": on_subagent_tool_end,
        "flush": flush,
    }


# ──────────────────────────────────────────────────────────────────────────────
# 入口
# ──────────────────────────────────────────────────────────────────────────────

def run() -> None:
    """启动 AstroCode TUI 主循环。"""
    # Windows 终端切换到 UTF-8 代码页，确保块字符正常显示
    import sys
    if sys.platform == "win32":
        import subprocess
        subprocess.run(["chcp", "65001"], shell=True, capture_output=True)

    # Composition root：从这里开始创建唯一的共享 Config、State、LLM、Registry、
    # AgentLoop、Session 和 TUI，再通过构造参数/回调连接各层。
    config = Config.from_env()
    setup_logging(config.log_level)
    log.info(
        "AstroCode 启动 model=%s mode=%s max_steps=%d",
        config.model, config.default_mode, config.max_steps,
    )

    state = AgentState(mode=Mode[config.default_mode.upper()])
    state.session_id = (
        f"sess_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:6]}"
    )
    renderer = Renderer()

    from agent.llm.client import LLMClient as _LLMClient
    shared_llm = _LLMClient(config)   # 父子 agent 共享同一 LLMClient 实例

    # confirm_ref[0] 在 app 创建后写入，子 agent 通过 lazy lambda 读取（ask 模式继承）
    confirm_ref: list = [None]
    registry, skill_registry, subagent_flush = _build_registry(
        state, config, renderer, llm_client=shared_llm, confirm_ref=confirm_ref
    )

    def _on_tool_end(tool_name: str, result: str, status: str = "ok") -> None:
        if tool_name == "dispatch_subagent":
            # subagent 输出已经实时流式渲染，完成后只输出一行标记
            if subagent_flush is not None:
                subagent_flush()
            _icon = "[green]✓[/green]" if status == "ok" else "[red]✗[/red]"
            renderer._emit_rich(lambda c: c.print(f"  [dim]── 子 agent 执行完毕 {_icon}[/dim]"))
        else:
            renderer.on_tool_end(tool_name, result, status)
        # todo_write(add/complete/remove) 后显示剩余待完成项；list 本身已是列表，不重复
        if tool_name == "todo_write" and state.todo_items:
            # 判断是否是 list 操作：结果行以 "[" 开头（即 [ ] 或 [x] 格式）
            _is_list_result = result.lstrip().startswith("[")
            if not _is_list_result:
                pending = [t for t in state.todo_items if not t["done"]]
                if pending:
                    _lines = [f"  [ ] {t['text']}" for t in pending]
                    renderer._emit_rich(
                        lambda c: c.print("📋 [bold]待完成步骤[/bold]\n" + "\n".join(_lines) + "\n")
                    )

    loop = AgentLoop(
        config=config,
        state=state,
        registry=registry,
        on_token=renderer.on_token,
        on_tool_start=renderer.on_tool_start,
        on_tool_end=_on_tool_end,
        confirm_callback=None,   # 由 AstroApp 创建后注入
        skill_registry=skill_registry,
        llm_client=shared_llm,
    )

    # 加载 L3 项目记忆
    pm_path = Path("project_memory.md")
    if pm_path.exists():
        try:
            loop.project_memory = pm_path.read_text(encoding="utf-8")
            log.info("已加载项目记忆 %d 字符", len(loop.project_memory))
        except OSError as e:
            log.warning("读取 project_memory.md 失败: %s", e)

    from agent.memory.session import Session, SessionStore
    store = SessionStore()
    session = Session(id=state.session_id, mode=state.mode.value)
    router = CommandRouter(state, loop, renderer, store=store, skill_registry=skill_registry)

    app = AstroApp(config, state, loop, router, renderer, store, session)
    renderer.set_app(app)
    # AstroApp 创建后才能生成依赖输入队列的确认回调，再反向注入父子 agent；
    # confirm_ref 解决注册工具时 App 尚未构造完成的时序问题。
    cb = app.make_confirm_callback()
    loop._confirm_callback = cb
    confirm_ref[0] = cb   # 子 agent 通过 confirm_ref 继承同一回调

    asyncio.run(app.run_async())
