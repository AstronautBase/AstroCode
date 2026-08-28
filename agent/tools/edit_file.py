"""工具：精确字符串替换编辑文件（比 write_file 更安全）。"""

from __future__ import annotations
from pathlib import Path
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
    try:
        cwd = Path.cwd().resolve()
        p = Path(path).resolve()
        if not p.is_relative_to(cwd):
            return ToolResult(status="error", output="", error="拒绝访问项目目录外的路径")
        if not p.exists():
            return ToolResult(status="error", output="", error=f"文件不存在：{path}")
        content = p.read_text(encoding="utf-8")
        count = content.count(old_string)
        if count == 0:
            return ToolResult(status="error", output="", error=f"old_string 在文件中未找到")
        if count > 1:
            return ToolResult(status="error", output="", error=f"old_string 出现 {count} 次，请提供更多上下文以唯一确定替换位置")
        new_content = content.replace(old_string, new_string, 1)
        p.write_text(new_content, encoding="utf-8")
        return ToolResult(status="ok", output=str(p))
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))
