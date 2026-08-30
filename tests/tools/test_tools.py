"""工具 handler 集成测试：验证 read_file、write_file、bash 的输入→输出行为。"""

import pytest
from agent.tools.read_file import handler as read_file
from agent.tools.write_file import handler as write_file
from agent.tools.bash import handler as bash


class TestWriteFile:
    def test_creates_new_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = write_file("hello.txt", "hello world")
        assert result.status == "ok"
        assert (tmp_path / "hello.txt").read_text() == "hello world"

    def test_creates_parent_dirs(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = write_file("a/b/c.txt", "deep")
        assert result.status == "ok"
        assert (tmp_path / "a" / "b" / "c.txt").exists()

    def test_overwrites_existing_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("old")
        result = write_file("f.txt", "new")
        assert result.status == "ok"
        assert (tmp_path / "f.txt").read_text() == "new"

    def test_rejects_path_outside_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = write_file("/tmp/evil.txt", "bad")
        assert result.status == "error"
        assert "项目目录" in result.error


class TestReadFile:
    def test_reads_full_content(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("line1\nline2\nline3\n")
        result = read_file("f.txt")
        assert result.status == "ok"
        assert "line1" in result.output
        assert "line2" in result.output
        assert "line3" in result.output

    def test_output_has_line_numbers(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("a\nb\nc\n")
        result = read_file("f.txt")
        assert "1\t" in result.output
        assert "2\t" in result.output

    def test_reads_line_range(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("a\nb\nc\nd\n")
        result = read_file("f.txt", start_line=2, end_line=3)
        assert result.status == "ok"
        assert "b" in result.output
        assert "c" in result.output
        assert "a" not in result.output
        assert "d" not in result.output

    def test_error_on_missing_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = read_file("nonexistent.txt")
        assert result.status == "error"
        assert result.error

    def test_error_on_directory(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = read_file(".")
        assert result.status == "error"

    def test_rejects_path_outside_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = read_file("/etc/passwd")
        assert result.status == "error"
        assert "项目目录" in result.error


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
        # 用 Python 子进程替代 sleep，跨平台兼容
        result = bash('python -c "import time; time.sleep(60)"', timeout=1)
        assert result.status == "error"
        assert "超时" in result.error

    def test_error_output_preserved_for_model(self):
        """非零退出时 to_tool_message 应保留 stderr 和 exit_code，供模型修复。"""
        result = bash("echo detail >&2 && exit 2", timeout=5)
        assert result.status == "error"
        msg = result.to_tool_message("call_1")
        assert "exit_code" in msg["content"]


# ──────────────────────────────────────────────
# T-08 新工具测试
# ──────────────────────────────────────────────

from agent.tools.edit_file import handler as edit_file
from agent.tools.glob_tool import handler as glob_files
from agent.tools.grep_tool import handler as grep
from agent.tools.list_dir import handler as list_dir
from agent.tools.todo_write import make_handler as make_todo_handler
from agent.core.state import AgentState


class TestEditFile:
    def test_replaces_unique_string(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("hello world")
        result = edit_file("f.txt", "hello", "hi")
        assert result.status == "ok"
        assert (tmp_path / "f.txt").read_text() == "hi world"

    def test_error_if_not_found(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("hello world")
        result = edit_file("f.txt", "notexist", "x")
        assert result.status == "error"
        assert "未找到" in result.error

    def test_error_if_not_unique(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("ab ab ab")
        result = edit_file("f.txt", "ab", "cd")
        assert result.status == "error"
        assert "次" in result.error  # "出现 N 次"

    def test_error_if_file_not_exist(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = edit_file("nonexistent.txt", "x", "y")
        assert result.status == "error"


class TestGlob:
    def test_finds_matching_files(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.py").write_text("")
        (tmp_path / "b.py").write_text("")
        (tmp_path / "c.txt").write_text("")
        result = glob_files("*.py")
        assert result.status == "ok"
        assert "a.py" in result.output
        assert "b.py" in result.output
        assert "c.txt" not in result.output

    def test_empty_result_on_no_match(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = glob_files("*.xyz")
        assert result.status == "ok"
        assert "无匹配" in result.output


class TestGrep:
    def test_finds_pattern_in_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.py").write_text("def foo():\n    pass\n")
        result = grep("def ", "f.py")
        assert result.status == "ok"
        assert "def foo" in result.output

    def test_recursive_search_in_dir(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.py").write_text("class Foo:\n    pass\n")
        (tmp_path / "b.py").write_text("class Bar:\n    pass\n")
        result = grep("class ", ".")
        assert result.status == "ok"
        assert "Foo" in result.output
        assert "Bar" in result.output

    def test_output_format_file_line_content(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("hello world\n")
        result = grep("hello", "f.txt")
        assert result.status == "ok"
        # 格式：文件路径:行号:内容
        assert ":1:" in result.output

    def test_no_match_returns_ok(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("nothing here\n")
        result = grep("xyz123", "f.txt")
        assert result.status == "ok"
        assert "无匹配" in result.output


class TestListDir:
    def test_tree_output(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.py").write_text("")
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "b.py").write_text("")
        result = list_dir(".", depth=2)
        assert result.status == "ok"
        assert "a.py" in result.output
        assert "sub" in result.output

    def test_filters_git_pycache(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".git").mkdir()
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "real.py").write_text("")
        result = list_dir(".")
        assert result.status == "ok"
        assert ".git" not in result.output
        assert "__pycache__" not in result.output
        assert "real.py" in result.output

    def test_depth_limit(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        # 创建深度 3 的目录结构
        d = tmp_path
        for name in ["a", "b", "c"]:
            d = d / name
            d.mkdir()
        (d / "deep.txt").write_text("")
        result = list_dir(".", depth=1)
        assert result.status == "ok"
        assert "deep.txt" not in result.output


class TestTodoWrite:
    def _make_state(self):
        return AgentState()

    def test_add_todo(self):
        state = self._make_state()
        handler = make_todo_handler(state)
        result = handler("add", ["任务A", "任务B"])
        assert result.status == "ok"
        assert len(state.todo_items) == 2
        assert state.todo_items[0]["text"] == "任务A"
        assert not state.todo_items[0]["done"]

    def test_complete_todo(self):
        state = self._make_state()
        handler = make_todo_handler(state)
        handler("add", ["任务A"])
        result = handler("complete", [1])
        assert result.status == "ok"
        assert state.todo_items[0]["done"] is True

    def test_list_todos(self):
        state = self._make_state()
        handler = make_todo_handler(state)
        handler("add", ["任务X"])
        result = handler("list", None)
        assert result.status == "ok"
        assert "任务X" in result.output
        assert "[ ]" in result.output

    def test_remove_todo(self):
        state = self._make_state()
        handler = make_todo_handler(state)
        handler("add", ["任务A", "任务B"])
        result = handler("remove", [1])
        assert result.status == "ok"
        assert len(state.todo_items) == 1
        assert state.todo_items[0]["text"] == "任务B"

    def test_list_empty(self):
        state = self._make_state()
        handler = make_todo_handler(state)
        result = handler("list", None)
        assert result.status == "ok"
        assert "空" in result.output

    def test_complete_by_integer_id(self):
        """完成任务：通过整数字符串 ID"""
        state = self._make_state()
        handler = make_todo_handler(state)
        handler("add", ["任务一"])
        result = handler("complete", ["1"])
        assert result.status == "ok"
        assert "1" in result.output

    def test_complete_by_full_text(self):
        """完成任务：通过完整文本"""
        state = self._make_state()
        handler = make_todo_handler(state)
        handler("add", ["搭建分层项目结构"])
        result = handler("complete", ["搭建分层项目结构"])
        assert result.status == "ok"

    def test_complete_by_partial_text(self):
        """完成任务：通过文本子串"""
        state = self._make_state()
        handler = make_todo_handler(state)
        handler("add", ["搭建分层项目结构"])
        result = handler("complete", ["搭建分层"])
        assert result.status == "ok"

    def test_remove_by_text(self):
        """删除任务：通过文本"""
        state = self._make_state()
        handler = make_todo_handler(state)
        handler("add", ["任务一"])
        result = handler("remove", ["任务一"])
        assert result.status == "ok"

    def test_complete_no_match_returns_error(self):
        """完成任务：无匹配时返回错误"""
        state = self._make_state()
        handler = make_todo_handler(state)
        handler("add", ["任务一"])
        result = handler("complete", ["完全不存在的任务描述xyz"])
        assert result.status == "error"
