"""斜杠命令路由：识别 /xxx 输入并分发到对应处理函数。"""

from __future__ import annotations

from agent.core.state import AgentState, Mode

COMMANDS = {
    "/mode": "切换执行模式：/mode [ask|plan|auto]",
    "/sessions": "列出历史会话",
    "/resume": "恢复会话：/resume <id或名称>",
    "/compact": "手动触发上下文压缩",
    "/clear": "清空当前对话历史（不删文件）",
    "/rename": "重命名当前会话：/rename <新名称>",
    "/exit": "退出 agent",
}


class CommandRouter:
    def __init__(self, state: AgentState, loop, renderer, store=None):
        self.state = state
        self.loop = loop
        self.renderer = renderer
        self.store = store

    def is_command(self, text: str) -> bool:
        return text.strip().startswith("/")

    def dispatch(self, text: str) -> bool:
        """
        执行斜杠命令，返回 True 表示已处理（不应送给 LLM）。
        返回 False 表示未识别（视为普通输入）。
        """
        parts = text.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        args = parts[1] if len(parts) > 1 else ""

        handlers = {
            "/mode": self._cmd_mode,
            "/sessions": self._cmd_sessions,
            "/resume": self._cmd_resume,
            "/compact": self._cmd_compact,
            "/clear": self._cmd_clear,
            "/rename": self._cmd_rename,
            "/exit": self._cmd_exit,
        }

        if cmd in handlers:
            handlers[cmd](args)
            return True

        self.renderer.print_error(f"未知命令 '{cmd}'。可用命令：{', '.join(COMMANDS.keys())}")
        return True

    def _cmd_mode(self, args: str) -> None:
        if not args:
            current = self.state.mode.value
            options = " | ".join(m.value for m in Mode)
            self.renderer.print_status(f"当前模式: {current}（可选: {options}）")
            return
        try:
            new_mode = Mode[args.strip().upper()]
            self.state.set_mode(new_mode)
            self.renderer.print_status(f"模式已设置为: {new_mode.value}")
        except KeyError:
            self.renderer.print_error(f"未知模式 '{args}'。可用：ask、plan、auto")

    def _cmd_sessions(self, args: str) -> None:
        self.renderer.print_status("会话管理功能待实现（T-26）")

    def _cmd_resume(self, args: str) -> None:
        self.renderer.print_status("会话恢复功能待实现（T-26）")

    def _cmd_compact(self, args: str) -> None:
        from agent.memory.compressor import compress, estimate_tokens, should_compress
        msgs = self.loop.messages
        if not msgs:
            self.renderer.print_status("当前对话历史为空，无需压缩。")
            return
        old_tokens = estimate_tokens(msgs)
        self.renderer.print_status("正在压缩上下文...")
        try:
            new_msgs, new_wm = compress(msgs, self.loop.working_memory, self.loop.llm)
        except Exception as e:
            self.renderer.print_error(f"压缩失败: {e}")
            return
        self.loop.messages = new_msgs
        self.loop.working_memory = new_wm
        new_tokens = estimate_tokens(new_msgs)
        self.renderer.print_status(
            f"已压缩：{old_tokens} → {new_tokens} tokens，摘要已更新。"
        )
        if new_wm.full_summary:
            self.renderer.print_status(f"摘要内容：{new_wm.full_summary[:200]}...")

    def _cmd_clear(self, args: str) -> None:
        self.loop.messages.clear()
        self.renderer.print_status("对话历史已清空。")

    def _cmd_rename(self, args: str) -> None:
        if not args.strip():
            self.renderer.print_error("用法：/rename <新名称>")
            return
        self.state.session_name = args.strip()
        self.renderer.print_status(f"会话已重命名为：{self.state.session_name}")
        if self.store:
            from agent.memory.session import Session
            session = Session(
                id=self.state.session_id,
                name=self.state.session_name,
                mode=self.state.mode.value,
                messages=self.loop.messages,
                working_memory=self.loop.working_memory,
                trusted_commands=self.state.trusted_commands,
                todo_items=self.state.todo_items,
            )
            self.store.save(session)

    def _cmd_exit(self, args: str) -> None:
        raise SystemExit(0)
