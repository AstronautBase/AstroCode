"""工具执行器：权限门 + 工具调用 + 结果封装。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

from agent.core.state import AgentState, Mode
from agent.tools.registry import ToolRegistry

ConfirmCallback = Callable[[str], str]  # 返回 "y" / "a" / "n"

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
    status: str       # "ok" | "error"
    output: str       # 正常输出内容（含 stderr/exit_code）
    error: str = ""   # 错误描述（status=="error" 时非空）

    def to_tool_message(self, tool_call_id: str) -> dict:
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
    def __init__(self, state: AgentState, registry: ToolRegistry) -> None:
        self.state = state
        self.registry = registry

    def execute(
        self,
        tool_name: str,
        arguments: dict,
        confirm_callback: ConfirmCallback | None = None,
    ) -> ToolResult:
        """执行工具，先过权限门。confirm_callback(prompt) -> "y"/"a"/"n"。"""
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
            return ToolResult(status="error", output="", error=str(e))

    def _check_ask_mode_permission(
        self,
        tool_name: str,
        arguments: dict,
        confirm_callback: ConfirmCallback | None,
    ) -> ToolResult | None:
        """ask 模式下对写操作工具进行确认，返回拒绝结果或 None（放行）。"""
        if self.state.mode != Mode.ASK or tool_name not in _WRITE_TOOLS:
            return None
        if confirm_callback is None:
            return ToolResult(status="error", output="", error="ask 模式下无确认回调，拒绝执行")
        prompt = f"执行 {tool_name}({json.dumps(arguments, ensure_ascii=False)[:80]})？[y/n] "
        if confirm_callback(prompt) != "y":
            return ToolResult(status="error", output="", error="用户拒绝执行此操作")
        return None

    def _check_bash_safety(
        self,
        tool_name: str,
        arguments: dict,
        confirm_callback: ConfirmCallback | None,
    ) -> ToolResult | None:
        """auto/plan 模式下对危险 bash 命令进行分级确认，返回拒绝结果或 None（放行）。"""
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
        elif answer != "y":
            return ToolResult(status="error", output="", error="用户拒绝执行此操作")
        return None

    def _matched_patterns(self, command: str) -> list[str]:
        """返回命令命中的危险模式键列表。"""
        return [key for key in DANGEROUS_PATTERNS if key in command]

    def _is_trusted(self, matched: list[str]) -> bool:
        """若所有命中模式均已信任，返回 True。"""
        return all(p in self.state.trusted_commands for p in matched)
