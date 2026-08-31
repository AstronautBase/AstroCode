"""斜杠命令路由：识别 /xxx 输入并分发到对应处理函数。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import logging

from agent.core.state import AgentState, Mode

if TYPE_CHECKING:
    from agent.skills.registry import SkillRegistry

log = logging.getLogger(__name__)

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
    """处理本地控制命令，避免会话管理等操作被误送给 LLM。"""

    def __init__(
        self,
        state: AgentState,
        loop,
        renderer,
        store=None,
        skill_registry: "SkillRegistry | None" = None,
    ):
        self.state = state
        self.loop = loop
        self.renderer = renderer
        self.store = store
        self._skill_registry = skill_registry

    def is_command(self, text: str) -> bool:
        return text.strip().startswith("/")

    _HANDLERS: dict[str, str] = {
        "/mode": "_cmd_mode",
        "/sessions": "_cmd_sessions",
        "/resume": "_cmd_resume",
        "/compact": "_cmd_compact",
        "/clear": "_cmd_clear",
        "/rename": "_cmd_rename",
        "/exit": "_cmd_exit",
    }

    def dispatch(self, text: str) -> bool | str:
        """
        执行斜杠命令。
        - True  : 命令已处理，无需运行 agent loop
        - False : 未识别，视为普通输入
        - str   : skill 已加载，返回值应作为 user_input 传给 loop.run()
        """
        parts = text.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        args = parts[1] if len(parts) > 1 else ""

        # 普通斜杠命令在本地完成并返回 True；动态 skill 返回文本，由 TUI
        # 继续交给 AgentLoop。返回值类型就是两条数据路径的分界。
        method_name = self._HANDLERS.get(cmd)
        if method_name:
            getattr(self, method_name)(args)
            return True

        # 检查是否为 skill 名称（去掉前导 /）
        skill_name = cmd[1:]  # 去掉 "/"
        if self._skill_registry is not None and skill_name in self._skill_registry.list_names():
            result = self._cmd_skill(skill_name, args)
            return result if result is not None else True

        self.renderer.print_error(f"未知命令 '{cmd}'。可用命令：{', '.join(COMMANDS.keys())}")
        return True

    def _cmd_skill(self, name: str, extra_text: str) -> str | None:
        """
        加载 skill 内容，返回应传给 loop.run() 的文本；加载失败返回 None。

        - 无 extra_text：直接返回 skill 内容（loop.run 负责追加为 user message）
        - 有 extra_text：先将 skill 内容注入 messages，再返回 extra_text
        """
        try:
            content = self._skill_registry.get_content(name)
        except KeyError:
            self.renderer.print_error(f"加载 skill '{name}' 失败")
            return None
        self.renderer.print_status(f"已加载 skill: {name}")
        if extra_text.strip():
            # skill 内容先注入，extra_text 作为后续 user message 触发执行
            self.loop.messages.append({"role": "user", "content": content})
            return extra_text.strip()
        return content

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
        if not self.store:
            self.renderer.print_status("会话持久化未启用。")
            return
        summaries = self.store.list()
        if not summaries:
            self.renderer.print_status("暂无历史会话。")
            return
        from rich.table import Table
        from agent.tui.renderer import _rich_to_ansi
        table = Table(title="历史会话", show_header=True)
        table.add_column("ID（前缀）", style="cyan")
        table.add_column("名称")
        table.add_column("更新时间")
        table.add_column("消息数", justify="right")
        for s in summaries:
            table.add_row(
                s.id[-10:],
                s.name or "（未命名）",
                s.updated_at[:19].replace("T", " "),
                str(s.step_count),
            )
        self.renderer._emit(_rich_to_ansi(lambda c: c.print(table)))

    def _cmd_resume(self, args: str) -> None:
        if not self.store:
            self.renderer.print_status("会话持久化未启用。")
            return
        if not args.strip():
            self.renderer.print_error("用法：/resume <id或名称>")
            return
        try:
            session = self.store.load(args.strip())
        except FileNotFoundError:
            self.renderer.print_error(f"找不到会话: {args.strip()}")
            return
        except Exception as e:
            self.renderer.print_error(f"加载会话失败: {e}")
            if self.store:
                others = self.store.list()
                if others:
                    lines = ["可用会话："] + [
                        f"  {s.id[-10:]}  {s.name or '（未命名）'}" for s in others
                    ]
                    self.renderer.print_status("\n".join(lines) + "\n用 /resume <id> 尝试其他会话。")
            return

        # 恢复时替换主循环和共享 State 的内容，而不是新建 AgentLoop；TUI、
        # 回调和工具注册表仍沿用当前进程中的实例。
        self.loop.messages = session.messages
        self.loop.working_memory = session.working_memory
        self.state.session_id = session.id
        self.state.session_name = session.name
        self.state.trusted_commands = session.trusted_commands
        self.state.todo_items = session.todo_items
        try:
            self.state.set_mode(Mode[session.mode.upper()])
        except KeyError:
            log.warning("会话模式 '%s' 无效，保持当前模式", session.mode)

        last_msg = ""
        if session.messages:
            last_msg = session.messages[-1].get("content", "")[:80]

        created_at_str = session.created_at[:19].replace("T", " ") if session.created_at else "未知"
        self.renderer.print_status(
            f"已恢复会话「{session.name}」\n"
            f"  ID: {session.id}\n"
            f"  创建时间: {created_at_str}\n"
            f"  消息数: {len(session.messages)}\n"
            f"  最后消息: {last_msg}"
        )

    def _cmd_compact(self, args: str) -> None:
        from agent.memory.compressor import compress, estimate_tokens, should_compress, RECENT_KEEP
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
        if new_tokens == old_tokens:
            self.renderer.print_status(
                f"消息数不足（≤{RECENT_KEEP}条），无需压缩。当前约 {old_tokens} tokens。"
            )
            return
        self.renderer.print_status(
            f"已压缩：{old_tokens} → {new_tokens} tokens，摘要已更新。"
        )
        if new_wm.full_summary:
            self.renderer.print_status(f"摘要内容：{new_wm.full_summary[:200]}...")

    def _cmd_clear(self, args: str) -> None:
        # /clear 只清空 L1 对话，不删除磁盘文件，也不重置 L2/L3 记忆。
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
