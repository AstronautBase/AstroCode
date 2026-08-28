"""工具：在文件内容中做正则搜索。"""

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "grep",
    "description": "在文件或目录中搜索正则表达式，返回 文件名:行号:内容 格式结果。",
    "parameters": {
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "正则表达式"},
            "path": {"type": "string", "description": "文件或目录路径"},
            "flags": {"type": "string", "description": "标志：i（忽略大小写）、r（递归）等"},
        },
        "required": ["pattern", "path"],
    },
}


def handler(pattern: str, path: str, flags: str = "r") -> ToolResult:
    raise NotImplementedError  # T-08 实现
