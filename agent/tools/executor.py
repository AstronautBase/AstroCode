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

# 触发分级确认的危险命令模式（键 = 模式字符串）
DANGEROUS_PATTERNS = {
    "rm ":          "rm ",
    "rmdir ":       "rmdir ",
    "sudo ":        "sudo ",
    "git push":     "git push",
    "| bash":       "| bash",
    "| sh":         "| sh",
    "| python":     "| python",
    "wget -O":      "wget -O",
    "curl -X POST": "curl -X POST",
}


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

        # ask 模式：写操作和 bash 执行前询问用户
        if self.state.mode == Mode.ASK and tool_name in _WRITE_TOOLS:
            if confirm_callback is None:
                return ToolResult(status="error", output="", error="ask 模式下无确认回调，拒绝执行")
            prompt = f"执行 {tool_name}({json.dumps(arguments, ensure_ascii=False)[:80]})？[y/n] "
            if confirm_callback(prompt) != "y":
                return ToolResult(status="error", output="", error="用户拒绝执行此操作")

        # auto/plan 模式：危险 bash 命令分级确认（plan 执行阶段权限同 auto）
        if tool_name == "bash" and self.state.mode in (Mode.AUTO, Mode.PLAN):
            cmd = arguments.get("command", "")
            matched = self._matched_patterns(cmd)
            if matched and not self._is_trusted(matched):
                if confirm_callback is None:
                    return ToolResult(status="error", output="", error="无确认回调，拒绝执行危险命令")
                prompt = f"[危险命令] {cmd}\n确认执行？[y]一次 / [a]始终信任 / [n]拒绝 > "
                answer = confirm_callback(prompt)
                if answer == "a":
                    self.state.trusted_commands.extend(matched)
                elif answer != "y":
                    return ToolResult(status="error", output="", error="用户拒绝执行此操作")

        try:
            return entry.handler(**arguments)
        except Exception as e:
            return ToolResult(status="error", output="", error=str(e))

    def _matched_patterns(self, command: str) -> list[str]:
        """返回命令命中的危险模式键列表。"""
        return [key for key in DANGEROUS_PATTERNS if key in command]

    def _is_trusted(self, matched: list[str]) -> bool:
        """若所有命中模式均已信任，返回 True。"""
        return all(p in self.state.trusted_commands for p in matched)
