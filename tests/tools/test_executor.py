"""工具执行器测试：验证权限门和工具路由行为。"""

import pytest
from agent.core.state import AgentState, Mode
from agent.tools.executor import ToolExecutor, ToolResult
from agent.tools.registry import ToolRegistry


def _make_executor(mode: Mode = Mode.AUTO) -> ToolExecutor:
    state = AgentState(mode=mode)
    registry = ToolRegistry()
    registry.register("ok_tool", lambda: ToolResult(status="ok", output="done"), {"name": "ok_tool"})
    registry.register("echo_tool", lambda msg: ToolResult(status="ok", output=msg), {"name": "echo_tool"})
    return ToolExecutor(state, registry)


class TestToolExecutor:
    def test_executes_registered_tool(self):
        ex = _make_executor()
        result = ex.execute("ok_tool", {})
        assert result.status == "ok"
        assert result.output == "done"

    def test_unknown_tool_returns_error(self):
        ex = _make_executor()
        result = ex.execute("no_such_tool", {})
        assert result.status == "error"
        assert "未知工具" in result.error

    def test_passes_arguments_to_handler(self):
        ex = _make_executor()
        result = ex.execute("echo_tool", {"msg": "hello"})
        assert result.output == "hello"

    def test_handler_exception_returns_error(self):
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        registry.register("bad_tool", lambda: 1 / 0, {"name": "bad_tool"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("bad_tool", {})
        assert result.status == "error"

    def test_ask_mode_write_tool_denied(self):
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        ex = ToolExecutor(state, registry)
        # confirm_callback 返回 False → 拒绝
        result = ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: False)
        assert result.status == "error"
        assert "拒绝" in result.error

    def test_ask_mode_write_tool_approved(self):
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output="written"), {"name": "write_file"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: True)
        assert result.status == "ok"

    def test_auto_mode_dangerous_bash_denied(self):
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output=""), {"name": "bash"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("bash", {"command": "rm -rf /"}, confirm_callback=lambda _: False)
        assert result.status == "error"
