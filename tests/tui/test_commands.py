"""CommandRouter 斜杠命令路由测试（T-16）。"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock

from agent.core.state import AgentState, Mode
from agent.tui.commands import CommandRouter, COMMANDS


def _make_router(mode: Mode = Mode.AUTO) -> tuple[CommandRouter, AgentState, MagicMock, MagicMock]:
    state = AgentState(mode=mode)
    loop = MagicMock()
    loop.messages = []
    renderer = MagicMock()
    router = CommandRouter(state=state, loop=loop, renderer=renderer)
    return router, state, loop, renderer


class TestIsCommand:
    def test_slash_prefix_is_command(self):
        router, *_ = _make_router()
        assert router.is_command("/mode ask") is True

    def test_plain_text_is_not_command(self):
        router, *_ = _make_router()
        assert router.is_command("hello world") is False

    def test_leading_spaces_still_detected(self):
        router, *_ = _make_router()
        assert router.is_command("  /exit") is True


class TestModeCommand:
    def test_mode_set_to_ask(self):
        router, state, _, renderer = _make_router(Mode.AUTO)
        router.dispatch("/mode ask")
        assert state.mode == Mode.ASK

    def test_mode_set_to_plan(self):
        router, state, _, renderer = _make_router(Mode.AUTO)
        router.dispatch("/mode plan")
        assert state.mode == Mode.PLAN

    def test_mode_set_to_auto(self):
        router, state, _, renderer = _make_router(Mode.ASK)
        router.dispatch("/mode auto")
        assert state.mode == Mode.AUTO

    def test_mode_no_arg_shows_current_and_options(self):
        """无参数时显示当前模式和可选列表，不改变模式。"""
        router, state, _, renderer = _make_router(Mode.ASK)
        router.dispatch("/mode")
        assert state.mode == Mode.ASK  # 不切换
        # print_status 被调用，内容含当前模式和选项
        call_args = renderer.print_status.call_args[0][0]
        assert "ask" in call_args.lower()
        assert "auto" in call_args.lower()
        assert "plan" in call_args.lower()

    def test_mode_invalid_shows_error(self):
        router, state, _, renderer = _make_router(Mode.AUTO)
        router.dispatch("/mode invalid")
        renderer.print_error.assert_called_once()
        assert state.mode == Mode.AUTO  # 未改变


class TestClearCommand:
    def test_clear_empties_messages(self):
        router, _, loop, _ = _make_router()
        loop.messages = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
        router.dispatch("/clear")
        assert loop.messages == []

    def test_clear_prints_status(self):
        router, _, loop, renderer = _make_router()
        router.dispatch("/clear")
        renderer.print_status.assert_called_once()


class TestExitCommand:
    def test_exit_raises_system_exit(self):
        router, *_ = _make_router()
        with pytest.raises(SystemExit):
            router.dispatch("/exit")


class TestUnknownCommand:
    def test_unknown_command_shows_available_list(self):
        router, _, _, renderer = _make_router()
        result = router.dispatch("/foo")
        assert result is True
        renderer.print_error.assert_called_once()
        error_msg = renderer.print_error.call_args[0][0]
        # 应包含部分已知命令
        assert "/mode" in error_msg or "mode" in error_msg

    def test_dispatch_returns_true_for_unknown(self):
        router, *_ = _make_router()
        assert router.dispatch("/notacommand") is True


class TestDispatchReturnValue:
    def test_known_command_returns_true(self):
        router, *_ = _make_router()
        assert router.dispatch("/clear") is True

    def test_mode_command_returns_true(self):
        router, *_ = _make_router()
        assert router.dispatch("/mode ask") is True


# ─── /compact 命令测试 ───────────────────────────────────────────────────────

class TestCompactCommand:
    def _make_router(self, messages=None):
        from unittest.mock import MagicMock
        from agent.tui.commands import CommandRouter
        from agent.core.state import AgentState, Mode
        state = AgentState(mode=Mode.AUTO)
        loop = MagicMock()
        loop.messages = messages or []
        loop.working_memory = MagicMock()
        loop.working_memory.full_summary = ""
        loop.llm = MagicMock()
        renderer = MagicMock()
        return CommandRouter(state, loop, renderer), loop, renderer

    def test_compact_empty_messages_prints_status(self):
        router, loop, renderer = self._make_router(messages=[])
        router.dispatch("/compact")
        renderer.print_status.assert_called_once()

    def test_compact_calls_compress_and_updates_loop(self, monkeypatch):
        from agent.memory.working_memory import WorkingMemory
        msgs = [{"role": "user", "content": f"m{i}"} for i in range(15)]
        router, loop, renderer = self._make_router(messages=msgs)
        new_wm = WorkingMemory(full_summary="压缩摘要")
        new_msgs = [{"role": "system", "content": "[压缩摘要]\n压缩摘要"}] + msgs[-10:]

        # _cmd_compact 内部用 from agent.memory.compressor import compress（函数内 import）
        # 所以应 patch 源模块的属性，Python 会在调用时重新 fetch
        monkeypatch.setattr(
            "agent.memory.compressor.compress",
            lambda m, wm, llm: (new_msgs, new_wm),
        )
        router.dispatch("/compact")
        assert loop.messages == new_msgs


# ─── /sessions + /resume 测试 ─────────────────────────────────────────────

class TestSessionsCommand:
    def _make_router(self, store=None):
        from unittest.mock import MagicMock
        from agent.tui.commands import CommandRouter
        from agent.core.state import AgentState, Mode
        state = AgentState(mode=Mode.AUTO)
        state.session_id = "sess_20260828_aabbcc"
        loop = MagicMock()
        loop.messages = []
        loop.working_memory = MagicMock()
        renderer = MagicMock()
        return CommandRouter(state, loop, renderer, store=store), loop, renderer, state

    def test_sessions_no_store_prints_status(self):
        router, _, renderer, _ = self._make_router(store=None)
        router.dispatch("/sessions")
        renderer.print_status.assert_called()

    def test_sessions_empty_store_prints_status(self):
        from unittest.mock import MagicMock
        store = MagicMock()
        store.list.return_value = []
        router, _, renderer, _ = self._make_router(store=store)
        router.dispatch("/sessions")
        renderer.print_status.assert_called()

    def test_resume_no_args_prints_error(self):
        router, _, renderer, _ = self._make_router(store=MagicMock())
        router.dispatch("/resume")
        renderer.print_error.assert_called()

    def test_resume_not_found_prints_error(self):
        from unittest.mock import MagicMock
        store = MagicMock()
        store.load.side_effect = FileNotFoundError("not found")
        router, _, renderer, _ = self._make_router(store=store)
        router.dispatch("/resume some-id")
        renderer.print_error.assert_called()

    def test_resume_restores_loop_messages(self):
        from unittest.mock import MagicMock
        from agent.memory.session import Session
        from agent.memory.working_memory import WorkingMemory
        session = Session()
        session.messages = [{"role": "user", "content": "hello"}]
        session.working_memory = WorkingMemory(completed_steps=["done"])
        session.trusted_commands = ["rm"]
        store = MagicMock()
        store.load.return_value = session
        router, loop, renderer, state = self._make_router(store=store)
        router.dispatch("/resume my-session")
        assert loop.messages == session.messages
        assert state.trusted_commands == ["rm"]
