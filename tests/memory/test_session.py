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
    session.working_memory.full_summary = "摘要内容"
    store.save(session)

    loaded = store.load(session.id)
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


def test_save_load_working_memory_events_roundtrip(store):
    """新格式 working_memory.events 可序列化往返。"""
    from agent.memory.working_memory import WorkingEvent
    session = make_session()
    session.working_memory.emit("FILE_CHANGED", {"path": "foo.py"})
    store.save(session)
    loaded = store.load(session.id)
    assert len(loaded.working_memory.events) == 1
    assert loaded.working_memory.events[0].type == "FILE_CHANGED"
    assert "foo.py" in loaded.working_memory.changed_files


def test_session_has_plan_path_field():
    from agent.memory.session import Session
    s = Session()
    assert s.plan_path is None  # default


def test_save_load_plan_path(store):
    session = make_session()
    session.plan_path = "docs/plans/PLAN_20260830_120000.md"
    store.save(session)
    loaded = store.load(session.id)
    assert loaded.plan_path == "docs/plans/PLAN_20260830_120000.md"


def test_load_old_session_without_plan_path(store, tmp_path):
    """旧 JSON 中无 plan_path 字段时，加载后 plan_path 为 None。"""
    import json
    from pathlib import Path
    old_data = {
        "id": "sess_test_001",
        "name": "old",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
        "mode": "auto",
        "messages": [],
        "working_memory": {
            "current_goal": "",
            "completed_steps": [],
            "key_decisions": [],
            "failed_attempts": [],
            "todo_items": [],
            "full_summary": "",
        },
        "plan": None,
        "trusted_commands": [],
        "todo_items": [],
    }
    (store.dir / "sess_test_001.json").write_text(
        json.dumps(old_data), encoding="utf-8"
    )
    loaded = store.load("sess_test_001")
    assert loaded.plan_path is None
    assert loaded.working_memory.current_goal == ""
