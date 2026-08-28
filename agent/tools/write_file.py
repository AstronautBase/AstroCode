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
    from pathlib import Path

    try:
        cwd = Path.cwd().resolve()
        p = Path(path).resolve()
        if not p.is_relative_to(cwd):
            return ToolResult(status="error", output="", error=f"拒绝访问项目目录外的路径: {path}")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return ToolResult(status="ok", output=f"已写入 {p}（{len(content)} 字节）")
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))
