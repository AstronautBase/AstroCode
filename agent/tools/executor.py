"""工具执行器：权限门 + 工具调用 + 结果封装。"""

from __future__ import annotations

import json
from dataclasses import dataclass

from agent.core.state import AgentState, Mode
from agent.tools.registry import ToolRegistry


@dataclass
class ToolResult:
    status: str       # "ok" | "error"
    output: str       # 正常输出内容
    error: str = ""   # 错误描述（status=="error" 时非空）

    def to_tool_message(self, tool_call_id: str) -> dict:
        content = self.output if self.status == "ok" else f"[错误] {self.error}"
        return {"role": "tool", "tool_call_id": tool_call_id, "content": content}


# 触发分级确认的危险命令模式
DANGEROUS_PATTERNS = ["rm ", "rmdir ", "sudo ", "git push", "| bash", "| sh", "| python", "wget -O", "curl -X POST"]


class ToolExecutor:
    def __init__(self, state: AgentState, registry: ToolRegistry):
        self.state = state
        self.registry = registry

    def execute(self, tool_name: str, arguments: dict, confirm_callback=None) -> ToolResult:
        """
        执行工具，先过权限门。
        confirm_callback(prompt) -> bool：用于 ask 模式下请求用户确认，返回 True 表示同意。
        """
        entry = self.registry.get(tool_name)
        if entry is None:
            return ToolResult(status="error", output="", error=f"未知工具: {tool_name}")

        # ask 模式：写操作和 bash 执行前询问用户
        if self.state.mode.value == "ask" and confirm_callback is not None:
            write_tools = {"write_file", "edit_file", "bash"}
            if tool_name in write_tools:
                prompt = f"执行 {tool_name}({json.dumps(arguments, ensure_ascii=False)[:80]})？[y/N] "
                if not confirm_callback(prompt):
                    return ToolResult(status="error", output="", error="用户拒绝执行")

        # auto 模式：危险 bash 命令分级确认
        if tool_name == "bash" and self.state.mode.value == "auto":
            cmd = arguments.get("command", "")
            if self._is_dangerous_bash(cmd) and not self._is_trusted(cmd):
                if confirm_callback is not None:
                    prompt = f"[危险命令] {cmd}\n确认执行？[y/N] "
                    if confirm_callback(prompt):
                        self.state.trusted_commands.append(cmd)
                    else:
                        return ToolResult(status="error", output="", error="用户拒绝执行危险命令")

        try:
            return entry.handler(**arguments)
        except Exception as e:
            return ToolResult(status="error", output="", error=str(e))

    def _is_dangerous_bash(self, command: str) -> bool:
        return any(pattern in command for pattern in DANGEROUS_PATTERNS)

    def _is_trusted(self, command: str) -> bool:
        return any(p in command for p in self.state.trusted_commands)
