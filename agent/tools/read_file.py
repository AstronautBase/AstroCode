"""工具：读取文件内容，支持行号范围。"""

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "read_file",
    "description": "读取文件内容。支持指定行号范围，返回带行号前缀的文本。",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "文件路径（相对于工作目录）"},
            "start_line": {"type": "integer", "description": "起始行号（1-indexed，可选）"},
            "end_line": {"type": "integer", "description": "结束行号（1-indexed，可选）"},
        },
        "required": ["path"],
    },
}


def handler(path: str, start_line: int | None = None, end_line: int | None = None) -> ToolResult:
    raise NotImplementedError  # T-04 实现
