"""SessionStore 序列化 / 反序列化测试。"""
from __future__ import annotations
import json
import pytest
from pathlib import Path
from agent.memory.session import Session, SessionStore, SessionSummary
from agent.memory.working_memory import WorkingMemory


@pytest.fixture
def store(tmp_path):
    return SessionStore(tmp_path / "sessions")


def make_session(**kwargs) -> Session:
    s = Session(**kwargs)
    s.name = kwargs.get("name", "test-session")
    return s


def test_save_creates_json_file(store, tmp_path):
    session = make_session()
    store.save(session)
    files = list(store.dir.glob("*.json"))
    assert len(files) == 1


def test_save_and_load_roundtrip(store):
    session = make_session()
    session.messages = [{"role": "user", "content": "hello"}]
    session.mode = "plan"
    session.trusted_commands = ["rm"]
    store.save(session)

    loaded = store.load(session.id)
    assert loaded.id == session.id
    assert loaded.name == session.name
    assert loaded.mode == session.mode
    assert loaded.messages == session.messages
    assert loaded.trusted_commands == session.trusted_commands


def test_load_working_memory_roundtrip(store):
    session = make_session()
    session.working_memory.completed_steps = ["step1"]
    session.working_memory.full_summary = "摘要内容"
    store.save(session)

    loaded = store.load(session.id)
    assert loaded.working_memory.completed_steps == ["step1"]
    assert loaded.working_memory.full_summary == "摘要内容"


def test_load_by_name(store):
    session = make_session(name="my-session")
    store.save(session)
    loaded = store.load("my-session")
    assert loaded.id == session.id


def test_load_by_id_prefix(store):
    session = make_session()
    store.save(session)
    prefix = session.id[:10]
    loaded = store.load(prefix)
    assert loaded.id == session.id


def test_load_nonexistent_raises(store):
    with pytest.raises(FileNotFoundError):
        store.load("nonexistent-id")


def test_list_empty_returns_empty_list(store):
    assert store.list() == []


def test_list_returns_summaries(store):
    s1 = make_session(name="s1")
    s2 = make_session(name="s2")
    store.save(s1)
    store.save(s2)
    summaries = store.list()
    assert len(summaries) == 2
    names = {s.name for s in summaries}
    assert "s1" in names and "s2" in names


def test_list_summary_has_correct_fields(store):
    session = make_session(name="named")
    session.messages = [{"role": "user", "content": "hi"}]
    store.save(session)
    summaries = store.list()
    assert len(summaries) == 1
    s = summaries[0]
    assert isinstance(s, SessionSummary)
    assert s.id == session.id
    assert s.name == "named"
    assert s.updated_at != ""
    assert isinstance(s.step_count, int)


def test_save_failure_does_not_raise(store, monkeypatch):
    """写入失败时打印警告，不崩溃。"""
    session = make_session()
    monkeypatch.setattr(Path, "write_text", lambda *a, **kw: (_ for _ in ()).throw(OSError("disk full")))
    # 不应抛出异常
    store.save(session)
