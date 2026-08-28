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
        raise NotImplementedError  # T-10 实现

    def _is_dangerous_bash(self, command: str) -> bool:
        return any(pattern in command for pattern in DANGEROUS_PATTERNS)

    def _is_trusted(self, command: str) -> bool:
        return any(p in command for p in self.state.trusted_commands)
