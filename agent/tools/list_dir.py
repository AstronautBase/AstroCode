"""工具：列出目录树状结构。"""

from __future__ import annotations
from pathlib import Path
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

IGNORED = {".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache", ".superpowers"}


def handler(path: str = ".", depth: int = 2) -> ToolResult:
    try:
        depth = min(max(depth, 0), 5)
        cwd = Path.cwd().resolve()
        root = Path(path).resolve()
        if not root.is_relative_to(cwd):
            return ToolResult(status="error", output="", error="拒绝访问项目目录外的路径")
        if not root.exists():
            return ToolResult(status="error", output="", error=f"目录不存在：{path}")
        lines = [str(root)]
        _tree(root, 0, depth, "", lines)
        return ToolResult(status="ok", output="\n".join(lines))
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))


def _tree(directory: Path, current_depth: int, max_depth: int, prefix: str, lines: list) -> None:
    # depth=0 语义：显示顶层条目但不递归；max(max_depth, 1) 使 depth=0 至少展示一层
    if current_depth >= max(max_depth, 1):
        return
    try:
        entries = sorted(directory.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
    except PermissionError:
        return
    entries = [e for e in entries if e.name not in IGNORED]
    for i, entry in enumerate(entries):
        is_last = i == len(entries) - 1
        connector = "└── " if is_last else "├── "
        name = entry.name + "/" if entry.is_dir() else entry.name
        lines.append(f"{prefix}{connector}{name}")
        if entry.is_dir():
            child_prefix = prefix + ("    " if is_last else "│   ")
            _tree(entry, current_depth + 1, max_depth, child_prefix, lines)
