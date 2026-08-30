"""WorkingMemory 事件模型测试。"""
from __future__ import annotations
import pytest
from unittest.mock import MagicMock
from agent.memory.working_memory import WorkingMemory, WorkingEvent, _MAX_EVENTS


def _ok(output: str = "ok") -> MagicMock:
    r = MagicMock(); r.status = "ok"; r.output = output; r.error = ""; return r

def _err(error: str = "fail") -> MagicMock:
    r = MagicMock(); r.status = "error"; r.output = ""; r.error = error; return r


# ── emit / update ─────────────────────────────────────────────────────────────

def test_emit_appends_event():
    wm = WorkingMemory()
    wm.emit("FILE_READ", {"path": "foo.py"})
    assert len(wm.events) == 1
    assert wm.events[0].type == "FILE_READ"

def test_emit_assigns_incrementing_seq():
    wm = WorkingMemory()
    wm.emit("FILE_READ", {"path": "a.py"})
    wm.emit("FILE_READ", {"path": "b.py"})
    assert wm.events[0].seq == 0
    assert wm.events[1].seq == 1

def test_emit_respects_max_events():
    wm = WorkingMemory()
    for i in range(_MAX_EVENTS + 5):
        wm.emit("FILE_READ", {"path": f"f{i}.py"})
    assert len(wm.events) == _MAX_EVENTS

def test_update_write_file_emits_file_changed():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    assert any(e.type == "FILE_CHANGED" for e in wm.events)

def test_update_read_file_emits_file_read():
    wm = WorkingMemory()
    wm.update("read_file", {"path": "a.py"}, _ok())
    assert any(e.type == "FILE_READ" for e in wm.events)

def test_update_edit_file_emits_file_changed():
    wm = WorkingMemory()
    wm.update("edit_file", {"path": "a.py"}, _ok())
    assert any(e.type == "FILE_CHANGED" for e in wm.events)

def test_update_bash_test_pass_emits_test_passed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("1 passed"))
    assert any(e.type == "TEST_PASSED" for e in wm.events)

def test_update_bash_test_fail_emits_test_failed():
    wm = WorkingMemory()
    r = _err("1 failed"); r.status = "error"
    wm.update("bash", {"command": "pytest tests/"}, r)
    assert any(e.type == "TEST_FAILED" for e in wm.events)

def test_update_bash_non_test_emits_cmd_executed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "ls -la"}, _ok())
    assert any(e.type == "CMD_EXECUTED" for e in wm.events)

def test_update_tool_error_emits_tool_failed():
    wm = WorkingMemory()
    wm.update("read_file", {"path": "missing.txt"}, _err("not found"))
    assert any(e.type == "TOOL_FAILED" for e in wm.events)

def test_update_test_error_emits_test_failed_not_tool_failed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _err("1 failed"))
    types = {e.type for e in wm.events}
    assert "TEST_FAILED" in types
    assert "TOOL_FAILED" not in types


# ── snapshot projections ───────────────────────────────────────────────────────

def test_changed_files_updated_on_file_changed():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    assert "a.py" in wm.changed_files

def test_changed_files_not_duplicated():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    wm.update("write_file", {"path": "a.py"}, _ok())
    assert wm.changed_files.count("a.py") == 1

def test_changed_files_survive_event_eviction():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "important.py"}, _ok())
    for i in range(_MAX_EVENTS + 5):
        wm.update("bash", {"command": f"ls {i}"}, _ok())
    assert "important.py" in wm.changed_files

def test_verification_status_updated_on_test_passed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("3 passed"))
    assert wm.verification_status == "passed"

def test_verification_status_updated_on_test_failed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _err("2 failed"))
    assert wm.verification_status == "failed"

def test_last_test_set_on_test_result():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("5 passed"))
    assert wm.last_test is not None
    assert wm.last_test.get("cmd") == "pytest tests/"

def test_last_test_survives_event_eviction():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("5 passed"))
    for i in range(_MAX_EVENTS + 5):
        wm.update("bash", {"command": f"ls {i}"}, _ok())
    assert wm.last_test is not None


# ── derived methods ────────────────────────────────────────────────────────────

def test_modified_files_returns_changed_files_copy():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "x.py"}, _ok())
    assert wm.modified_files() == ["x.py"]

def test_recent_events_returns_last_n():
    wm = WorkingMemory()
    for i in range(15):
        wm.emit("FILE_READ", {"path": f"f{i}.py"})
    recent = wm.recent_events(5)
    assert len(recent) == 5
    assert recent[-1].data["path"] == "f14.py"

def test_failed_attempts_returns_test_and_tool_failed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest"}, _err("fail"))
    wm.update("read_file", {"path": "x.py"}, _err("not found"))
    fails = wm.failed_attempts()
    assert len(fails) == 2
    assert all(e.type in ("TEST_FAILED", "TOOL_FAILED") for e in fails)

def test_key_decisions_returns_user_events():
    wm = WorkingMemory()
    wm.emit("USER_APPROVED", {"action": "edit_file", "scope": "a.py"})
    wm.emit("USER_REJECTED", {"action": "bash", "scope": "rm"})
    decisions = wm.key_decisions()
    assert len(decisions) == 2


# ── to_system_prompt_section ───────────────────────────────────────────────────

def test_to_system_prompt_empty_returns_empty_string():
    wm = WorkingMemory()
    assert wm.to_system_prompt_section() == ""

def test_to_system_prompt_includes_goal():
    wm = WorkingMemory()
    wm.current_goal = "修复登录"
    assert "修复登录" in wm.to_system_prompt_section()

def test_to_system_prompt_includes_changed_files():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "auth.py"}, _ok())
    section = wm.to_system_prompt_section()
    assert "auth.py" in section

def test_to_system_prompt_includes_test_status_passed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("7 passed"))
    section = wm.to_system_prompt_section()
    assert "通过" in section or "passed" in section.lower() or "✓" in section

def test_to_system_prompt_includes_test_status_failed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _err("2 failed"))
    section = wm.to_system_prompt_section()
    assert "失败" in section or "failed" in section.lower() or "✗" in section

def test_to_system_prompt_includes_key_decisions():
    wm = WorkingMemory()
    wm.emit("USER_APPROVED", {"action": "edit_file(auth.py)", "scope": "auth.py"})
    section = wm.to_system_prompt_section()
    assert "批准" in section or "edit_file" in section

def test_to_system_prompt_includes_failed_attempts():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/test_auth.py"}, _err("AssertionError"))
    section = wm.to_system_prompt_section()
    assert "pytest" in section or "AssertionError" in section


# ── serialization ──────────────────────────────────────────────────────────────

def test_to_dict_contains_events():
    wm = WorkingMemory()
    wm.emit("FILE_READ", {"path": "a.py"})
    d = wm.to_dict()
    assert "events" in d
    assert len(d["events"]) == 1

def test_from_dict_new_format_roundtrip():
    wm = WorkingMemory()
    wm.current_goal = "目标"
    wm.update("write_file", {"path": "a.py"}, _ok())
    d = wm.to_dict()
    restored = WorkingMemory.from_dict(d)
    assert restored.current_goal == "目标"
    assert "a.py" in restored.changed_files
    assert len(restored.events) == 1

def test_from_dict_old_format_compat():
    """旧格式 completed_steps/failed_attempts 字段能无异常加载，不丢失 current_goal。"""
    old_data = {
        "current_goal": "旧目标",
        "completed_steps": ["write_file(a.py)"],
        "key_decisions": [],
        "failed_attempts": ["bash: fail"],
        "todo_items": [],
        "full_summary": "摘要",
    }
    restored = WorkingMemory.from_dict(old_data)
    assert restored.current_goal == "旧目标"
    assert restored.full_summary == "摘要"

def test_from_dict_missing_fields_uses_defaults():
    restored = WorkingMemory.from_dict({})
    assert restored.current_goal == ""
    assert restored.events == []
    assert restored.changed_files == []


# ── completion_summary ─────────────────────────────────────────────────────────

def test_completion_summary_empty_when_no_changes():
    wm = WorkingMemory()
    assert wm.completion_summary() == ""

def test_completion_summary_lists_changed_files():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    summary = wm.completion_summary()
    assert "a.py" in summary

def test_completion_summary_shows_test_passed():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    wm.update("bash", {"command": "pytest tests/"}, _ok("3 passed"))
    summary = wm.completion_summary()
    assert "通过" in summary or "passed" in summary.lower() or "✓" in summary

def test_completion_summary_warns_no_tests_run():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    summary = wm.completion_summary()
    assert "⚠" in summary or "未运行" in summary or "尚未" in summary
