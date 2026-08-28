"""WorkingMemory update/to_system_prompt_section 行为测试。"""
from __future__ import annotations
import pytest
from unittest.mock import MagicMock
from agent.memory.working_memory import WorkingMemory


def _make_result(status: str, output: str = "", error: str = "") -> MagicMock:
    r = MagicMock()
    r.status = status
    r.output = output
    r.error = error
    return r


def test_update_success_adds_to_completed_steps():
    wm = WorkingMemory()
    result = _make_result("ok", output="写入成功")
    wm.update("write_file", {"path": "a.txt"}, result)
    assert len(wm.completed_steps) == 1
    assert "write_file" in wm.completed_steps[0]


def test_update_failure_adds_to_failed_attempts():
    wm = WorkingMemory()
    result = _make_result("error", error="文件不存在")
    wm.update("read_file", {"path": "missing.txt"}, result)
    assert len(wm.failed_attempts) == 1
    assert "read_file" in wm.failed_attempts[0]


def test_update_does_not_add_success_to_failed():
    wm = WorkingMemory()
    result = _make_result("ok", output="ok")
    wm.update("bash", {"command": "ls"}, result)
    assert wm.failed_attempts == []


def test_update_does_not_add_failure_to_completed():
    wm = WorkingMemory()
    result = _make_result("error", error="err")
    wm.update("bash", {"command": "rm"}, result)
    assert wm.completed_steps == []


def test_update_bounds_list_to_max_20():
    wm = WorkingMemory()
    for i in range(25):
        wm.update("bash", {"command": f"cmd{i}"}, _make_result("ok"))
    assert len(wm.completed_steps) <= 20


def test_to_system_prompt_section_empty_returns_empty_string():
    wm = WorkingMemory()
    assert wm.to_system_prompt_section() == ""


def test_to_system_prompt_section_includes_completed_steps():
    wm = WorkingMemory()
    wm.completed_steps = ["step1", "step2"]
    section = wm.to_system_prompt_section()
    assert "step1" in section
    assert "step2" in section


def test_to_system_prompt_section_includes_failed_attempts():
    wm = WorkingMemory()
    wm.failed_attempts = ["fail1"]
    section = wm.to_system_prompt_section()
    assert "fail1" in section


def test_to_system_prompt_section_includes_full_summary_if_set():
    wm = WorkingMemory()
    wm.full_summary = "已完成核心功能"
    section = wm.to_system_prompt_section()
    assert "已完成核心功能" in section


def test_to_system_prompt_section_includes_current_goal():
    wm = WorkingMemory()
    wm.current_goal = "实现登录功能"
    section = wm.to_system_prompt_section()
    assert "实现登录功能" in section
