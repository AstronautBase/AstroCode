"""工具：列出目录树状结构。"""

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "list_dir",
    "description": "以树状结构列出目录内容，过滤 .git、__pycache__ 等。",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "目录路径（默认当前目录）"},
            "depth": {"type": "integer", "description": "最大深度（默认 2，最大 5）"},
        },
        "required": [],
    },
}

IGNORED = {".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache"}


def handler(path: str = ".", depth: int = 2) -> ToolResult:
    raise NotImplementedError  # T-08 实现
