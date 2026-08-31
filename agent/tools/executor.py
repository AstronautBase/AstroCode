"""工具执行器：权限门 + 工具调用 + 结果封装。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from agent.core.state import AgentState, Mode
from agent.tools.registry import ToolRegistry

ConfirmCallback = Callable[[str], str]  # 返回 "y" / "a" / "n"
DecisionCallback = Callable[[str, str, str], None]  # verdict, action_summary, scope

# ask 模式需要确认的写操作工具
_WRITE_TOOLS = {"write_file", "edit_file", "bash"}

# 触发分级确认的危险命令模式
DANGEROUS_PATTERNS: frozenset[str] = frozenset({
    "rm ",
    "rmdir ",
    "sudo ",
    "git push",
    "| bash",
    "| sh",
    "| python",
    "wget -O",
    "curl -X POST",
})


@dataclass
class ToolResult:
    """工具执行的统一结果协议，供执行器、主循环和消息转换共同使用。"""
    status: str       # "ok" | "error"
    output: str       # 正常输出内容（含 stderr/exit_code）
    error: str = ""   # 错误描述（status=="error" 时非空）
    metadata: dict = field(default_factory=dict)  # 结构化元数据（如验证结果）

    def to_tool_message(self, tool_call_id: str) -> dict:
        # 错误也必须回传给模型，让模型自行修正参数或选择替代方案。
        if self.status == "ok":
            content = self.output
        else:
            parts: list[str] = []
            if self.error:
                parts.append(f"[错误] {self.error}")
            if self.output:
                parts.append(self.output)
            content = "\n".join(parts) if parts else "[错误]"
        return {"role": "tool", "tool_call_id": tool_call_id, "content": content}


class ToolExecutor:
    """执行工具前统一经过权限检查，执行异常则封装为 ToolResult。"""

    def __init__(
        self,
        state: AgentState,
        registry: ToolRegistry,
        on_decision: DecisionCallback | None = None,
    ) -> None:
        self.state = state
        self.registry = registry
        self._on_decision = on_decision

    def execute(
        self,
        tool_name: str,
        arguments: dict,
        confirm_callback: ConfirmCallback | None = None,
    ) -> ToolResult:
        """执行工具，先过权限门。confirm_callback(prompt) -> "y"/"a"/"n"。"""
        # 权限门放在 handler 之前，确保具体工具不能绕过安全检查。
        entry = self.registry.get(tool_name)
        if entry is None:
            return ToolResult(status="error", output="", error=f"未知工具: {tool_name}")

        denied = self._check_ask_mode_permission(tool_name, arguments, confirm_callback)
        if denied is not None:
            return denied

        denied = self._check_bash_safety(tool_name, arguments, confirm_callback)
        if denied is not None:
            return denied

        try:
            return entry.handler(**arguments)
        except Exception as e:
            # 工具错误是可恢复结果，交给模型在下一轮处理，而不是打断主循环。
            return ToolResult(status="error", output="", error=str(e))

    def _check_ask_mode_permission(
        self,
        tool_name: str,
        arguments: dict,
        confirm_callback: ConfirmCallback | None,
    ) -> ToolResult | None:
        """ask 模式下对写操作工具进行确认，返回拒绝结果或 None（放行）。"""
        # 这是 ASK 专属的逐次写操作确认；AUTO/PLAN 的危险 bash 由下一个门处理。
        if self.state.mode != Mode.ASK or tool_name not in _WRITE_TOOLS:
            return None
        if confirm_callback is None:
            return ToolResult(status="error", output="", error="ask 模式下无确认回调，拒绝执行")

        # 生成 diff 预览（write_file / edit_file）
        preview_text = ""
        if tool_name in ("write_file", "edit_file"):
            from agent.tools.file_change_preview import FileChangePreview
            if tool_name == "edit_file":
                pr = FileChangePreview.for_edit(
                    str(arguments.get("path", "")),
                    str(arguments.get("old_string", "")),
                    str(arguments.get("new_string", "")),
                )
            else:
                pr = FileChangePreview.for_write(
                    str(arguments.get("path", "")),
                    str(arguments.get("content", "")),
                )
            if pr.status in ("ok", "new_file"):
                preview_text = f"\n{pr.diff_text}\n"

        path_display = arguments.get("path", json.dumps(arguments, ensure_ascii=False)[:60])
        prompt = (
            f"[{tool_name}] {path_display}"
            f"{preview_text}\n执行此操作？[y/n/a(始终)] "
        )
        answer = confirm_callback(prompt)
        if answer == "y":
            verdict = "approved"
        elif answer == "a":
            verdict = "trusted"
        else:
            verdict = "rejected"
        if self._on_decision:
            scope = "session" if answer == "a" else "once"
            self._on_decision(verdict, f"{tool_name}({path_display})", scope)
        if answer not in ("y", "a"):
            return ToolResult(status="error", output="", error="用户拒绝执行此操作")
        return None

    def _check_bash_safety(
        self,
        tool_name: str,
        arguments: dict,
        confirm_callback: ConfirmCallback | None,
    ) -> ToolResult | None:
        """auto/plan 模式下对危险 bash 命令进行分级确认，返回拒绝结果或 None（放行）。"""
        # PLAN 执行阶段仍是 PLAN，因此危险命令检查必须覆盖 AUTO 和 PLAN。
        if tool_name != "bash" or self.state.mode not in (Mode.AUTO, Mode.PLAN):
            return None
        cmd = arguments.get("command", "")
        matched = self._matched_patterns(cmd)
        if not matched or self._is_trusted(matched):
            return None
        if confirm_callback is None:
            return ToolResult(status="error", output="", error="无确认回调，拒绝执行危险命令")
        prompt = f"[危险命令] {cmd}\n确认执行？[y]一次 / [a]始终信任 / [n]拒绝 > "
        answer = confirm_callback(prompt)
        if answer == "a":
            self.state.trusted_commands.extend(matched)
            if self._on_decision:
                self._on_decision("trusted", cmd[:80], "session")
        elif answer == "y":
            if self._on_decision:
                self._on_decision("approved", cmd[:80], "once")
        else:
            if self._on_decision:
                self._on_decision("rejected", cmd[:80], "once")
            return ToolResult(status="error", output="", error="用户拒绝执行此操作")
        return None

    def _matched_patterns(self, command: str) -> list[str]:
        """返回命令命中的危险模式键列表。"""
        return [key for key in DANGEROUS_PATTERNS if key in command]

    def _is_trusted(self, matched: list[str]) -> bool:
        """仅当命令命中的每一种危险模式都已被用户信任时才放行。"""
        return all(p in self.state.trusted_commands for p in matched)
