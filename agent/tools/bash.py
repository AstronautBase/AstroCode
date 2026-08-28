"""工具：执行 shell 命令，返回 stdout + stderr + exit_code。"""

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "bash",
    "description": "执行 shell 命令。返回 stdout、stderr 和退出码。",
    "parameters": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "要执行的 shell 命令"},
            "timeout": {"type": "integer", "description": "超时秒数（默认 30）"},
        },
        "required": ["command"],
    },
}


def handler(command: str, timeout: int = 30) -> ToolResult:
    raise NotImplementedError  # T-05 实现
