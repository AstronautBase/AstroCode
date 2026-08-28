"""工具：覆写或新建文件。"""

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "write_file",
    "description": "覆写或新建文件。父目录不存在时自动创建。",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "文件路径"},
            "content": {"type": "string", "description": "文件完整内容"},
        },
        "required": ["path", "content"],
    },
}


def handler(path: str, content: str) -> ToolResult:
    raise NotImplementedError  # T-04 实现
