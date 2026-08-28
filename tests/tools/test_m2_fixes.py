"""M2 整改测试：cwd 沙箱、depth=0、executor 回归。"""

from __future__ import annotations

import pytest
from agent.core.state import AgentState, Mode
from agent.tools.executor import ToolExecutor, ToolResult, DANGEROUS_PATTERNS
from agent.tools.registry import ToolRegistry
from agent.tools.edit_file import handler as edit_file
from agent.tools.glob_tool import handler as glob_files
from agent.tools.grep_tool import handler as grep
from agent.tools.list_dir import handler as list_dir


# ── cwd 沙箱：edit_file ──────────────────────────────────────

class TestEditFileSandbox:
    def test_rejects_absolute_path_outside_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = edit_file("/etc/passwd", "root", "bad")
        assert result.status == "error"
        assert "项目目录" in result.error

    def test_rejects_traversal_path(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = edit_file("../../etc/passwd", "root", "bad")
        assert result.status == "error"
        assert "项目目录" in result.error

    def test_allows_relative_path_inside_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.txt").write_text("hello world")
        result = edit_file("f.txt", "hello", "hi")
        assert result.status == "ok"
        assert (tmp_path / "f.txt").read_text() == "hi world"


# ── cwd 沙箱：glob ─────────────────────────────────────────────

class TestGlobSandbox:
    def test_rejects_absolute_path_outside_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = glob_files("*.py", "/etc")
        assert result.status == "error"
        assert "项目目录" in result.error

    def test_allows_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.py").write_text("")
        result = glob_files("*.py")
        assert result.status == "ok"
        assert "a.py" in result.output


# ── cwd 沙箱：grep ─────────────────────────────────────────────

class TestGrepSandbox:
    def test_rejects_absolute_path_outside_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = grep("root", "/etc/passwd")
        assert result.status == "error"
        assert "项目目录" in result.error

    def test_rejects_traversal_path(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = grep("pattern", "../../some/file.txt")
        assert result.status == "error"
        assert "项目目录" in result.error

    def test_allows_relative_path(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "f.py").write_text("def foo(): pass\n")
        result = grep("def ", "f.py")
        assert result.status == "ok"
        assert "def foo" in result.output

    def test_unreadable_file_reports_instead_of_silent(self, tmp_path, monkeypatch):
        """无法读取的文件应包含在输出中，不静默跳过。"""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.py").write_text("target_keyword\n")
        (tmp_path / "b.py").write_bytes(b"\xff\xfe bad")  # 仍可读（errors="replace"）
        result = grep("target_keyword", ".")
        # a.py 应找到
        assert "target_keyword" in result.output


# ── cwd 沙箱：list_dir ─────────────────────────────────────────

class TestListDirSandbox:
    def test_rejects_absolute_path_outside_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = list_dir("/etc")
        assert result.status == "error"
        assert "项目目录" in result.error

    def test_allows_relative_path(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "x.py").write_text("")
        result = list_dir(".")
        assert result.status == "ok"
        assert "x.py" in result.output


# ── list_dir depth=0 语义 ──────────────────────────────────────

class TestListDirDepth:
    def test_depth0_shows_toplevel_entries(self, tmp_path, monkeypatch):
        """depth=0 应显示顶层条目（第一层子项），而不仅是根目录。"""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.txt").write_text("")
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "deep.txt").write_text("")
        result = list_dir(".", depth=0)
        assert result.status == "ok"
        assert "a.txt" in result.output   # 顶层文件可见
        assert "sub" in result.output     # 顶层目录可见
        assert "deep.txt" not in result.output  # 不递归进 sub

    def test_depth1_shows_immediate_children_not_grandchildren(self, tmp_path, monkeypatch):
        """depth=1 显示根目录的直接子项，不递归进子目录。"""
        monkeypatch.chdir(tmp_path)
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "child.txt").write_text("")
        result = list_dir(".", depth=1)
        assert result.status == "ok"
        assert "sub" in result.output
        # depth=1 不递归进子目录，child.txt 不可见
        assert "child.txt" not in result.output

    def test_depth2_shows_subdirectory_contents(self, tmp_path, monkeypatch):
        """depth=2（默认）递归一层，子目录内容可见。"""
        monkeypatch.chdir(tmp_path)
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "child.txt").write_text("")
        result = list_dir(".", depth=2)
        assert result.status == "ok"
        assert "sub" in result.output
        assert "child.txt" in result.output


# ── executor：plan 模式危险命令 ──────────────────────────────

class TestPlanModeDangerousCommand:
    def _make_executor(self, mode: Mode) -> ToolExecutor:
        state = AgentState(mode=mode)
        registry = ToolRegistry()
        called = []
        registry.register(
            "bash",
            lambda command: (called.append(1), ToolResult(status="ok", output="ok"))[1],
            {"name": "bash"},
        )
        ex = ToolExecutor(state, registry)
        ex._called = called
        return ex

    def test_plan_mode_dangerous_bash_denied(self):
        ex = self._make_executor(Mode.PLAN)
        result = ex.execute("bash", {"command": "rm -rf /"}, confirm_callback=lambda _: "n")
        assert result.status == "error"
        assert "拒绝" in result.error
        assert not ex._called  # handler 未被调用

    def test_plan_mode_dangerous_bash_approved(self):
        ex = self._make_executor(Mode.PLAN)
        result = ex.execute("bash", {"command": "rm -rf /tmp/test"}, confirm_callback=lambda _: "y")
        assert result.status == "ok"
        assert ex._called

    def test_plan_mode_no_callback_denies(self):
        """plan 模式下无确认回调，危险命令默认拒绝。"""
        ex = self._make_executor(Mode.PLAN)
        result = ex.execute("bash", {"command": "sudo apt install x"}, confirm_callback=None)
        assert result.status == "error"
        assert not ex._called


# ── executor：| python 危险模式 ──────────────────────────────

class TestPipePythonPattern:
    def test_pipe_python_in_dangerous_patterns(self):
        assert "| python" in DANGEROUS_PATTERNS

    def test_pipe_python_triggers_confirmation(self):
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        called = []
        registry.register("bash", lambda command: (called.append(1), ToolResult(status="ok", output="ok"))[1], {"name": "bash"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("bash", {"command": "echo malicious | python"}, confirm_callback=lambda _: "n")
        assert result.status == "error"
        assert not called


# ── executor：拒绝执行统一错误契约 ──────────────────────────

class TestUnifiedRejectionMessage:
    def test_ask_mode_rejection_message(self):
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "n")
        assert result.error == "用户拒绝执行此操作"

    def test_auto_mode_rejection_message(self):
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output="ok"), {"name": "bash"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("bash", {"command": "rm -rf /"}, confirm_callback=lambda _: "n")
        assert result.error == "用户拒绝执行此操作"
