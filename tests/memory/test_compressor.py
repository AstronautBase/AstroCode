"""compress() 核心逻辑测试（mock LLM）。"""
from __future__ import annotations
import pytest
from unittest.mock import MagicMock
from agent.memory.compressor import compress, estimate_tokens, RECENT_KEEP
from agent.memory.working_memory import WorkingMemory


def make_messages(n: int) -> list[dict]:
    """生成 n 条消息（交替 user/assistant）。"""
    msgs = []
    for i in range(n):
        role = "user" if i % 2 == 0 else "assistant"
        msgs.append({"role": role, "content": f"消息{i}"})
    return msgs


def make_llm(summary: str = "这是摘要") -> MagicMock:
    llm = MagicMock()
    llm.chat.return_value = {"role": "assistant", "content": summary}
    return llm


def test_compress_keeps_recent_messages():
    msgs = make_messages(15)
    llm = make_llm()
    new_msgs, _ = compress(msgs, WorkingMemory(), llm)
    # 最后 RECENT_KEEP 条应被保留
    recent = msgs[-RECENT_KEEP:]
    for m in recent:
        assert m in new_msgs


def test_compress_replaces_old_with_summary_message():
    msgs = make_messages(15)
    llm = make_llm("压缩摘要内容")
    new_msgs, _ = compress(msgs, WorkingMemory(), llm)
    # 第一条应是 system 摘要消息
    assert new_msgs[0]["role"] == "system"
    assert "压缩摘要内容" in new_msgs[0]["content"]


def test_compress_updates_working_memory_full_summary():
    msgs = make_messages(15)
    llm = make_llm("摘要更新内容")
    _, updated_wm = compress(msgs, WorkingMemory(), llm)
    assert "摘要更新内容" in updated_wm.full_summary


def test_compress_result_shorter_than_original():
    msgs = make_messages(20)
    llm = make_llm("短摘要")
    new_msgs, _ = compress(msgs, WorkingMemory(), llm)
    original_tokens = estimate_tokens(msgs)
    new_tokens = estimate_tokens(new_msgs)
    assert new_tokens < original_tokens


def test_compress_calls_llm_with_old_messages():
    msgs = make_messages(15)
    llm = make_llm()
    compress(msgs, WorkingMemory(), llm)
    assert llm.chat.called


def test_compress_small_messages_below_threshold_still_works():
    """消息数 <= RECENT_KEEP 时也能正常运行（不报错）。"""
    msgs = make_messages(5)
    llm = make_llm()
    new_msgs, wm = compress(msgs, WorkingMemory(), llm)
    # 消息数很少时，可直接返回（取决于实现），不应报错
    assert isinstance(new_msgs, list)


def test_compress_preserves_existing_working_memory_fields():
    """压缩后 working_memory 的 completed_steps 等字段应保留。"""
    msgs = make_messages(15)
    wm = WorkingMemory()
    wm.completed_steps = ["step1", "step2"]
    wm.current_goal = "my goal"
    llm = make_llm("new summary")
    _, updated_wm = compress(msgs, wm, llm)
    assert updated_wm.completed_steps == ["step1", "step2"]
    assert updated_wm.current_goal == "my goal"
