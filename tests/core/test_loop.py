"""Agent 主循环测试：mock LLM 注入预设响应序列，验证循环行为。"""

import json
import pytest
from unittest.mock import MagicMock, patch
from agent.core.config import Config
from agent.core.loop import AgentLoop, LLMError
from agent.core.state import AgentState, Mode
from agent.tools.executor import ToolResult
from agent.tools.registry import ToolRegistry


def _make_loop(responses: list[dict]) -> AgentLoop:
    """创建 AgentLoop，mock LLM 按顺序返回预设 responses。"""
    config = Config(
        api_key="test",
        base_url="http://localhost",
        model="test-model",
        max_steps=10,
    )
    state = AgentState(mode=Mode.AUTO)
    registry = ToolRegistry()
    registry.register(
        "echo",
        lambda msg: ToolResult(status="ok", output=f"ECHO:{msg}"),
        {"name": "echo"},
    )

    loop = AgentLoop(config=config, state=state, registry=registry)

    def _make_stream(responses):
        response_iter = iter(responses)
        def mock_stream(messages, tools=None):
            resp = next(response_iter)
            if resp.get("content"):
                yield resp["content"]
            for tc in resp.get("tool_calls", []):
                yield tc
        return mock_stream

    loop.llm.stream = _make_stream(responses)
    return loop


class TestAgentLoop:
    def test_immediate_text_response(self):
        """LLM 直接回文字，不调用工具，一步返回。"""
        loop = _make_loop([{"role": "assistant", "content": "hello"}])
        result = loop.run("hi")
        assert result == "hello"
        assert loop.state.step_count == 1

    def test_tool_call_then_text(self):
        """LLM 先调用工具，再返回文字，正常终止。"""
        tool_call_response = {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "echo", "arguments": json.dumps({"msg": "test"})},
                }
            ],
        }
        text_response = {"role": "assistant", "content": "done"}
        loop = _make_loop([tool_call_response, text_response])
        result = loop.run("run echo")
        assert result == "done"
        assert loop.state.step_count == 2

    def test_tool_result_appended_to_messages(self):
        """工具结果以 role=tool 追加到 messages。"""
        tool_call_response = {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_x",
                    "type": "function",
                    "function": {"name": "echo", "arguments": json.dumps({"msg": "world"})},
                }
            ],
        }
        text_response = {"role": "assistant", "content": "ok"}
        loop = _make_loop([tool_call_response, text_response])
        loop.run("test")
        tool_results = [m for m in loop.messages if m.get("role") == "tool"]
        assert len(tool_results) == 1
        assert "ECHO:world" in tool_results[0]["content"]

    def test_max_steps_terminates_loop(self):
        """超过 MAX_STEPS 时循环终止，返回中止提示。"""
        # 每次都返回 tool_call，永不终止
        endless_call = {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_n",
                    "type": "function",
                    "function": {"name": "echo", "arguments": json.dumps({"msg": "x"})},
                }
            ],
        }
        # max_steps=10，准备 20 个响应
        loop = _make_loop([endless_call] * 20)
        result = loop.run("infinite")
        assert "最大步骤数" in result
        assert loop.state.step_count == 10

    def test_user_message_appended(self):
        """用户输入被追加到 messages。"""
        loop = _make_loop([{"role": "assistant", "content": "ok"}])
        loop.run("my question")
        user_msgs = [m for m in loop.messages if m.get("role") == "user"]
        assert any("my question" in m["content"] for m in user_msgs)

    def test_llm_error_raised_on_stream_failure(self):
        """LLM 流式调用抛异常时，_run_once 将其包装为 LLMError 并向上抛。"""
        loop = _make_loop([])

        def _failing_stream(messages, tools=None):
            raise ConnectionError("网络中断")
            yield  # 使其成为生成器

        loop.llm.stream = _failing_stream
        with pytest.raises(LLMError, match="网络中断"):
            loop.run("触发错误")

    def test_malformed_tool_call_appends_error_result(self):
        """tool_call 缺少 function.name 字段时，追加 error ToolResult 并继续，不崩溃。"""
        # 构造一个缺少 function 字段的 tool_call
        malformed_tc = {"id": "bad_call", "type": "function"}  # 无 "function" key
        text_response = {"role": "assistant", "content": "完成"}

        loop = _make_loop([])
        call_count = 0

        def _stream_with_malformed(messages, tools=None):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                yield malformed_tc  # 产出结构不完整的 tool_call
            else:
                yield "完成"

        loop.llm.stream = _stream_with_malformed
        result = loop.run("测试畸形 tool_call")
        # 循环不崩溃，最终返回文字
        assert result == "完成"
        # 有一条 role=tool 的错误消息
        tool_msgs = [m for m in loop.messages if m.get("role") == "tool"]
        assert len(tool_msgs) == 1
        assert "无效" in tool_msgs[0]["content"] or "error" in tool_msgs[0].get("content", "")


class TestAgentLoopDecisionAndVerification:
    def _make_loop_with_memory(self):
        """返回 loop 和一个能记录事件的 WorkingMemory。"""
        config = Config(
            api_key="test", base_url="http://localhost",
            model="test-model", max_steps=10,
        )
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        loop = AgentLoop(config=config, state=state, registry=registry)
        return loop

    def test_record_decision_approved_emits_user_approved(self):
        loop = self._make_loop_with_memory()
        loop._record_decision("approved", "edit_file(foo.py)", "foo.py")
        decisions = loop.working_memory.key_decisions()
        assert len(decisions) == 1
        assert decisions[0].type == "USER_APPROVED"

    def test_record_decision_rejected_emits_user_rejected(self):
        loop = self._make_loop_with_memory()
        loop._record_decision("rejected", "bash(rm)", "rm")
        decisions = loop.working_memory.key_decisions()
        assert decisions[0].type == "USER_REJECTED"

    def test_record_decision_trusted_emits_user_approved(self):
        loop = self._make_loop_with_memory()
        loop._record_decision("trusted", "bash(rm)", "rm")
        decisions = loop.working_memory.key_decisions()
        assert decisions[0].type == "USER_APPROVED"

    def test_record_decision_cancelled_not_emitted_as_rejected(self):
        """cancelled 不应记录为 USER_REJECTED（不同语义）。"""
        loop = self._make_loop_with_memory()
        loop._record_decision("cancelled", "bash(x)", "x")
        # cancelled 不应产生 USER_APPROVED 或 USER_REJECTED 事件
        decisions = loop.working_memory.key_decisions()
        assert len(decisions) == 0

    def test_needs_verification_false_when_no_changed_files(self):
        loop = self._make_loop_with_memory()
        assert not loop._needs_verification()

    def test_needs_verification_false_when_verified_revision_matches(self):
        loop = self._make_loop_with_memory()
        loop.working_memory.emit("FILE_CHANGED", {"path": "a.py"})  # current_revision = 1
        loop.working_memory.verified_revision = 1
        assert not loop._needs_verification()

    def test_needs_verification_true_when_changed_and_unknown(self):
        loop = self._make_loop_with_memory()
        loop.working_memory.emit("FILE_CHANGED", {"path": "a.py"})  # current_revision = 1, verified = -1
        assert loop._needs_verification()

    def test_needs_verification_true_when_new_changes_after_verify(self):
        loop = self._make_loop_with_memory()
        loop.working_memory.emit("FILE_CHANGED", {"path": "a.py"})
        loop.working_memory.verified_revision = 1  # was verified
        loop.working_memory.emit("FILE_CHANGED", {"path": "b.py"})  # current_revision = 2
        assert loop._needs_verification()

    def test_needs_verification_false_when_inject_already_done(self):
        loop = self._make_loop_with_memory()
        loop.working_memory.emit("FILE_CHANGED", {"path": "a.py"})
        loop._verify_injected = True
        assert not loop._needs_verification()
