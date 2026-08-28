"""工具：文件名 glob 模式匹配。"""

from __future__ import annotations
from pathlib import Path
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
    try:
        cwd = Path.cwd().resolve()
        base = Path(path).resolve()
        if not base.is_relative_to(cwd):
            return ToolResult(status="error", output="", error="拒绝访问项目目录外的路径")
        matches = sorted(base.rglob(pattern))
        if not matches:
            return ToolResult(status="ok", output=f"无匹配文件：{pattern}")
        lines = [str(m.relative_to(base)) for m in matches]
        return ToolResult(status="ok", output="\n".join(lines))
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))
