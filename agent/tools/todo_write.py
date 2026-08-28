"""工具：管理 agent 的 todo 列表（存于会话状态）。"""

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "todo_write",
    "description": "管理任务列表。支持 add/complete/remove/list 操作。",
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["add", "complete", "remove", "list"],
                "description": "操作类型",
            },
            "items": {
                "type": "array",
                "items": {"type": "string"},
                "description": "add/complete/remove 时提供的任务描述或 ID 列表",
            },
        },
        "required": ["action"],
    },
}


def make_handler(state):
    """返回绑定了 state 的 handler，todo 列表存在 state.todo_items 中。"""
    def handler(action: str, items: list[str] | None = None) -> ToolResult:
        raise NotImplementedError  # T-08 实现
    return handler
