"""工具：在文件内容中做正则搜索。"""

from __future__ import annotations
import re
from pathlib import Path
from agent.core.logger import get_logger
from agent.tools.executor import ToolResult

log = get_logger(__name__)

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


def _search_file(fp: Path, compiled: re.Pattern) -> list[str]:
    """在单个文件中搜索，返回匹配行列表；读取失败只记录日志，不混入结果。"""
    try:
        text = fp.read_text(encoding="utf-8", errors="replace")
        return [
            f"{fp}:{lineno}:{line}"
            for lineno, line in enumerate(text.splitlines(), 1)
            if compiled.search(line)
        ]
    except Exception as e:
        log.warning("读取文件 %s 失败：%s", fp, e)
        return []


def handler(pattern: str, path: str, flags: str = "") -> ToolResult:
    try:
        re_flags = 0
        if "i" in flags:
            re_flags |= re.IGNORECASE
        if "m" in flags:
            re_flags |= re.MULTILINE
        compiled = re.compile(pattern, re_flags)

        cwd = Path.cwd().resolve()
        p = Path(path).resolve()
        if not p.is_relative_to(cwd):
            return ToolResult(status="error", output="", error="拒绝访问项目目录外的路径")

        if p.is_file():
            files = [p]
        elif p.is_dir():
            files = sorted(f for f in p.rglob("*") if f.is_file())
        else:
            return ToolResult(status="error", output="", error=f"路径不存在：{path}")

        results = [line for fp in files for line in _search_file(fp, compiled)]

        if not results:
            return ToolResult(status="ok", output=f"无匹配结果：{pattern}")
        return ToolResult(status="ok", output="\n".join(results))
    except re.error as e:
        return ToolResult(status="error", output="", error=f"正则表达式错误：{e}")
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))
