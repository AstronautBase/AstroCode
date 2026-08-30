"""ask 模式 diff 预览：计算完整文件级 unified diff。"""
from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path

_MAX_DIFF_LINES = 20
_CONTEXT_LINES = 2


@dataclass
class PreviewResult:
    diff_text: str
    total_lines: int      # 总变更行数（差异行，不含上下文）
    truncated: bool
    status: str           # ok / new_file / binary / encoding_error / not_found


class FileChangePreview:
    @staticmethod
    def for_edit(path: str, old_string: str, new_string: str) -> PreviewResult:
        """计算 edit_file 操作的 diff：替换 old_string → new_string 后全文对比。"""
        p = Path(path)
        if not p.exists():
            return PreviewResult("", 0, False, "not_found")
        try:
            old_content = p.read_text(encoding="utf-8", errors="strict")
        except UnicodeDecodeError:
            return PreviewResult("", 0, False, "binary")
        except OSError:
            return PreviewResult("", 0, False, "not_found")
        new_content = old_content.replace(old_string, new_string, 1)
        if new_content == old_content:
            return PreviewResult("", 0, False, "not_found")
        return _make_diff(old_content, new_content)

    @staticmethod
    def for_write(path: str, new_content: str) -> PreviewResult:
        """计算 write_file 操作的 diff；新文件时返回行数说明。"""
        p = Path(path)
        if not p.exists():
            line_count = new_content.count("\n") + (1 if new_content and not new_content.endswith("\n") else 0)
            return PreviewResult(
                f"[新建文件，共 {line_count} 行]",
                line_count,
                False,
                "new_file",
            )
        try:
            old_content = p.read_text(encoding="utf-8", errors="strict")
        except UnicodeDecodeError:
            return PreviewResult("", 0, False, "binary")
        except OSError:
            return PreviewResult("", 0, False, "not_found")
        return _make_diff(old_content, new_content)


def _make_diff(old_content: str, new_content: str) -> PreviewResult:
    diff_lines = list(difflib.unified_diff(
        old_content.splitlines(keepends=True),
        new_content.splitlines(keepends=True),
        fromfile="before",
        tofile="after",
        n=_CONTEXT_LINES,
    ))
    change_lines = [l for l in diff_lines if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    total = len(change_lines)
    truncated = len(diff_lines) > _MAX_DIFF_LINES
    shown = diff_lines[:_MAX_DIFF_LINES]
    text = "".join(shown)
    if truncated:
        text += f"\n... 仅显示前 {_MAX_DIFF_LINES} 行，共 {total} 行变更"
    return PreviewResult(text, total, truncated, "ok")
