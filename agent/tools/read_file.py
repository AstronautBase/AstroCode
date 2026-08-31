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
    from pathlib import Path

    try:
        # resolve 后再检查相对关系，可同时阻止 ../ 路径穿越和指向目录外的链接。
        cwd = Path.cwd().resolve()
        p = Path(path).resolve()
        if not p.is_relative_to(cwd):
            return ToolResult(status="error", output="", error=f"拒绝访问项目目录外的路径: {path}")
        if not p.exists():
            return ToolResult(status="error", output="", error=f"文件不存在: {path}")
        if not p.is_file():
            return ToolResult(status="error", output="", error=f"路径不是文件: {path}")

        # 保留原换行，只给选中行加 1-indexed 行号，便于模型定位后续编辑范围。
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        start = (start_line - 1) if start_line else 0
        end = end_line if end_line else len(lines)
        selected = lines[start:end]

        content = "".join(f"{start + i + 1}\t{line}" for i, line in enumerate(selected))
        return ToolResult(status="ok", output=content)
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))
