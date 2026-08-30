"""工具：在文件内容中做正则搜索。"""

from __future__ import annotations
import re
from pathlib import Path
import logging

from agent.tools.executor import ToolResult

log = logging.getLogger(__name__)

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
    """在单个文件中搜索，返回匹配行列表；读取失败时抛出异常，由调用方处理。"""
    text = fp.read_text(encoding="utf-8", errors="replace")
    return [
        f"{fp}:{lineno}:{line}"
        for lineno, line in enumerate(text.splitlines(), 1)
        if compiled.search(line)
    ]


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

        results: list[str] = []
        read_errors: list[str] = []
        for fp in files:
            try:
                results.extend(_search_file(fp, compiled))
            except Exception as e:
                log.warning("读取文件 %s 失败：%s", fp, e)
                read_errors.append(f"{fp}: {e}")

        if not results and not read_errors:
            return ToolResult(status="ok", output=f"无匹配结果：{pattern}")

        if not results and read_errors:
            return ToolResult(
                status="error", output="",
                error="所有文件读取失败：\n" + "\n".join(read_errors),
            )

        output = "\n".join(results)
        if read_errors:
            output += "\n\n[以下文件读取失败]\n" + "\n".join(read_errors)
        return ToolResult(status="ok", output=output)

    except re.error as e:
        return ToolResult(status="error", output="", error=f"正则表达式错误：{e}")
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))
