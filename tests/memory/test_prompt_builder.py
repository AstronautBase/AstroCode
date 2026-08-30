"""System prompt builder 计划进度注入测试。"""
from __future__ import annotations
from agent.core.state import AgentState
from agent.memory.working_memory import WorkingMemory
from agent.memory.prompt_builder import build_system_prompt
from agent.plan.planner import Plan
from agent.plan.tracker import PlanTracker


def _tracker(num_steps: int = 3) -> PlanTracker:
    steps = [{"id": i + 1, "desc": f"步骤{i+1}", "status": "pending"} for i in range(num_steps)]
    return PlanTracker(Plan(goal="测试计划", steps=steps))


def test_no_tracker_no_progress_section():
    state = AgentState()
    result = build_system_prompt(state, WorkingMemory())
    assert "计划进度" not in result


def test_tracker_injects_progress_section():
    state = AgentState()
    state.current_tracker = _tracker(2)
    result = build_system_prompt(state, WorkingMemory())
    assert "计划进度" in result
    assert "步骤1" in result
    assert "步骤2" in result


def test_tracker_shows_status_icons():
    state = AgentState()
    t = _tracker(3)
    t.advance(1)  # step1→done, step2→running
    state.current_tracker = t
    result = build_system_prompt(state, WorkingMemory())
    assert "✓" in result   # done
    assert "→" in result   # running
    assert "○" in result   # pending
