"""工具：文件名 glob 模式匹配。"""

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "glob",
    "description": "用 glob 模式匹配文件名，返回匹配的文件路径列表。",
    "parameters": {
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "glob 模式，如 **/*.py"},
            "path": {"type": "string", "description": "搜索根目录（默认当前目录）"},
        },
        "required": ["pattern"],
    },
}


def handler(pattern: str, path: str = ".") -> ToolResult:
    raise NotImplementedError  # T-08 实现
