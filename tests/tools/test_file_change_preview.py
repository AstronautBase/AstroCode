"""FileChangePreview 测试。"""
from __future__ import annotations
import pytest
from pathlib import Path
from agent.tools.file_change_preview import FileChangePreview, PreviewResult


def test_for_edit_returns_diff(tmp_path):
    p = tmp_path / "a.py"
    p.write_text("line1\nline2\nline3\n", encoding="utf-8")
    result = FileChangePreview.for_edit(str(p), "line2", "LINE2")
    assert result.status == "ok"
    assert "-line2" in result.diff_text
    assert "+LINE2" in result.diff_text


def test_for_edit_nonexistent_file(tmp_path):
    p = tmp_path / "missing.py"
    result = FileChangePreview.for_edit(str(p), "x", "y")
    assert result.status == "not_found"
    assert result.diff_text == ""


def test_for_write_existing_file_shows_diff(tmp_path):
    p = tmp_path / "b.py"
    p.write_text("old\n", encoding="utf-8")
    result = FileChangePreview.for_write(str(p), "new\n")
    assert result.status == "ok"
    assert "-old" in result.diff_text
    assert "+new" in result.diff_text


def test_for_write_new_file(tmp_path):
    p = tmp_path / "new.py"
    result = FileChangePreview.for_write(str(p), "line1\nline2\n")
    assert result.status == "new_file"
    assert "2" in result.diff_text  # 行数


def test_diff_truncated_at_20_lines(tmp_path):
    """超过 20 行差异时截断并标注。"""
    old = "".join(f"old{i}\n" for i in range(30))
    new = "".join(f"new{i}\n" for i in range(30))
    p = tmp_path / "big.py"
    p.write_text(old, encoding="utf-8")
    result = FileChangePreview.for_write(str(p), new)
    assert result.truncated
    assert "仅显示前" in result.diff_text or "showing" in result.diff_text.lower()


def test_binary_file_returns_binary_status(tmp_path):
    p = tmp_path / "img.bin"
    p.write_bytes(b"\x00\x01\x02\xff\xfe")
    result = FileChangePreview.for_write(str(p), "text")
    assert result.status == "binary"
