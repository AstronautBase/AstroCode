"""工具 handler 集成测试：验证 read_file、write_file、bash 的输入→输出行为。"""

import pytest
from agent.tools.read_file import handler as read_file
from agent.tools.write_file import handler as write_file
from agent.tools.bash import handler as bash


class TestWriteFile:
    def test_creates_new_file(self, tmp_path):
        path = str(tmp_path / "hello.txt")
        result = write_file(path, "hello world")
        assert result.status == "ok"
        assert (tmp_path / "hello.txt").read_text() == "hello world"

    def test_creates_parent_dirs(self, tmp_path):
        path = str(tmp_path / "a" / "b" / "c.txt")
        result = write_file(path, "deep")
        assert result.status == "ok"
        assert (tmp_path / "a" / "b" / "c.txt").exists()

    def test_overwrites_existing_file(self, tmp_path):
        p = tmp_path / "f.txt"
        p.write_text("old")
        result = write_file(str(p), "new")
        assert result.status == "ok"
        assert p.read_text() == "new"


class TestReadFile:
    def test_reads_full_content(self, tmp_path):
        p = tmp_path / "f.txt"
        p.write_text("line1\nline2\nline3\n")
        result = read_file(str(p))
        assert result.status == "ok"
        assert "line1" in result.output
        assert "line2" in result.output
        assert "line3" in result.output

    def test_output_has_line_numbers(self, tmp_path):
        p = tmp_path / "f.txt"
        p.write_text("a\nb\nc\n")
        result = read_file(str(p))
        assert "1\t" in result.output
        assert "2\t" in result.output

    def test_reads_line_range(self, tmp_path):
        p = tmp_path / "f.txt"
        p.write_text("a\nb\nc\nd\n")
        result = read_file(str(p), start_line=2, end_line=3)
        assert result.status == "ok"
        assert "b" in result.output
        assert "c" in result.output
        assert "a" not in result.output
        assert "d" not in result.output

    def test_error_on_missing_file(self, tmp_path):
        result = read_file(str(tmp_path / "nonexistent.txt"))
        assert result.status == "error"
        assert result.error

    def test_error_on_directory(self, tmp_path):
        result = read_file(str(tmp_path))
        assert result.status == "error"


class TestBash:
    def test_runs_simple_command(self):
        result = bash("echo hello")
        assert result.status == "ok"
        assert "hello" in result.output

    def test_captures_exit_code(self):
        result = bash("exit 0", timeout=5)
        assert "[exit_code: 0]" in result.output

    def test_nonzero_exit_is_error(self):
        result = bash("exit 1", timeout=5)
        assert result.status == "error"
        assert "[exit_code: 1]" in result.output

    def test_captures_stderr(self):
        result = bash("echo err >&2", timeout=5)
        assert "err" in result.output

    def test_timeout(self):
        result = bash("sleep 60", timeout=1)
        assert result.status == "error"
        assert "超时" in result.error
