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

    # ── ask 模式 ──────────────────────────────────────────

    def test_ask_mode_write_tool_denied(self):
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "n")
        assert result.status == "error"
        assert "拒绝" in result.error

    def test_ask_mode_write_tool_approved(self):
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output="written"), {"name": "write_file"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "y")
        assert result.status == "ok"

    def test_ask_mode_no_callback_defaults_deny(self):
        """ask 模式下无回调，危险操作默认拒绝。"""
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=None)
        assert result.status == "error"
        assert "回调" in result.error

    def test_ask_mode_read_tool_no_confirm_needed(self):
        """ask 模式下只读工具无需确认。"""
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("read_file", lambda path: ToolResult(status="ok", output="content"), {"name": "read_file"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("read_file", {"path": "x.txt"}, confirm_callback=None)
        assert result.status == "ok"

    # ── auto 模式危险命令 ────────────────────────────────

    def test_auto_mode_dangerous_bash_denied(self):
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output=""), {"name": "bash"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("bash", {"command": "rm -rf /"}, confirm_callback=lambda _: "n")
        assert result.status == "error"

    def test_auto_mode_dangerous_bash_no_callback_denies(self):
        """auto 模式下危险命令无回调，默认拒绝。"""
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output=""), {"name": "bash"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("bash", {"command": "rm -rf /"}, confirm_callback=None)
        assert result.status == "error"
        assert "回调" in result.error

    def test_auto_mode_dangerous_bash_approved_once(self):
        """y 只批准此次，不写入信任列表。"""
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        called = []
        registry.register("bash", lambda command: (called.append(1), ToolResult(status="ok", output="ok"))[1], {"name": "bash"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("bash", {"command": "rm -rf /tmp/test"}, confirm_callback=lambda _: "y")
        assert result.status == "ok"
        assert "rm " not in state.trusted_commands  # 模式未进信任列表

    def test_auto_mode_dangerous_bash_trust_all(self):
        """a 将命中的危险模式写入信任列表，后续同模式免询问。"""
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output="ok"), {"name": "bash"})
        ex = ToolExecutor(state, registry)

        # 第一次选 a（信任此类）
        result1 = ex.execute("bash", {"command": "rm -rf /tmp/a"}, confirm_callback=lambda _: "a")
        assert result1.status == "ok"
        assert "rm " in state.trusted_commands

        # 第二次同模式不再询问（回调不应被调用）
        asked = []
        def cb(p: str) -> str:
            asked.append(p)
            return "n"
        result2 = ex.execute("bash", {"command": "rm -rf /tmp/b"}, confirm_callback=cb)
        assert result2.status == "ok"
        assert not asked  # 未调用回调


    # ── plan 模式危险命令（T-10）────────────────────────────

    def test_plan_mode_dangerous_bash_triggers_confirm(self):
        """plan 模式下危险命令同样触发分级确认。"""
        state = AgentState(mode=Mode.PLAN)
        registry = ToolRegistry()
        asked = []
        registry.register("bash", lambda command: ToolResult(status="ok", output="ok"), {"name": "bash"})
        ex = ToolExecutor(state, registry)

        def cb(p: str) -> str:
            asked.append(p)
            return "y"

        result = ex.execute("bash", {"command": "rm -rf /tmp/test"}, confirm_callback=cb)
        assert result.status == "ok"
        assert asked, "plan 模式危险命令应触发确认回调"

    def test_plan_mode_dangerous_bash_denied(self):
        """plan 模式下拒绝危险命令，返回 error。"""
        state = AgentState(mode=Mode.PLAN)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output=""), {"name": "bash"})
        ex = ToolExecutor(state, registry)
        result = ex.execute("bash", {"command": "sudo reboot"}, confirm_callback=lambda _: "n")
        assert result.status == "error"

    def test_plan_mode_safe_bash_no_confirm(self):
        """plan 模式下非危险命令直接执行，不触发确认。"""
        state = AgentState(mode=Mode.PLAN)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output="ok"), {"name": "bash"})
        ex = ToolExecutor(state, registry)
        asked = []
        result = ex.execute("bash", {"command": "ls -la"}, confirm_callback=lambda p: asked.append(p) or "n")
        assert result.status == "ok"
        assert not asked, "plan 模式安全命令不应触发确认"


class TestOnDecisionCallback:
    def test_on_decision_called_on_ask_approved(self):
        """ask 模式用户批准后，on_decision 以 'approved' 调用。"""
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        decisions = []
        ex = ToolExecutor(state, registry, on_decision=lambda v, a, s: decisions.append(v))
        ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "y")
        assert "approved" in decisions

    def test_on_decision_called_on_ask_rejected(self):
        """ask 模式用户拒绝后，on_decision 以 'rejected' 调用。"""
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        decisions = []
        ex = ToolExecutor(state, registry, on_decision=lambda v, a, s: decisions.append(v))
        ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "n")
        assert "rejected" in decisions

    def test_on_decision_called_on_bash_trusted(self):
        """危险 bash 命令选 'a' 后，on_decision 以 'trusted' 调用。"""
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output=""), {"name": "bash"})
        decisions = []
        ex = ToolExecutor(state, registry, on_decision=lambda v, a, s: decisions.append(v))
        ex.execute("bash", {"command": "rm -rf /tmp/x"}, confirm_callback=lambda _: "a")
        assert "trusted" in decisions

    def test_on_decision_none_does_not_crash(self):
        """on_decision=None 时不报错。"""
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        ex = ToolExecutor(state, registry, on_decision=None)
        result = ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "y")
        assert result.status == "ok"


class TestToolResultToMessage:
    def test_ok_sends_output(self):
        r = ToolResult(status="ok", output="hello")
        msg = r.to_tool_message("call_1")
        assert msg["content"] == "hello"

    def test_error_includes_output_and_error(self):
        """错误状态时模型应同时收到 error 描述和 output（含 stderr/exit_code）。"""
        r = ToolResult(status="error", output="[stderr]\nerr msg\n[exit_code: 1]", error="")
        msg = r.to_tool_message("call_2")
        assert "exit_code" in msg["content"]

    def test_error_with_both_error_and_output(self):
        r = ToolResult(status="error", output="stdout here\n[exit_code: 2]", error="命令超时")
        msg = r.to_tool_message("call_3")
        assert "命令超时" in msg["content"]
        assert "exit_code" in msg["content"]
