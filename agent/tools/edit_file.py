"""工具：精确字符串替换编辑文件（比 write_file 更安全）。"""

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "edit_file",
    "description": "在文件中精确替换一处字符串。old_string 必须在文件中唯一存在。",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "文件路径"},
            "old_string": {"type": "string", "description": "要替换的原始字符串（必须唯一）"},
            "new_string": {"type": "string", "description": "替换后的新字符串"},
        },
        "required": ["path", "old_string", "new_string"],
    },
}


def handler(path: str, old_string: str, new_string: str) -> ToolResult:
    raise NotImplementedError  # T-08 实现
