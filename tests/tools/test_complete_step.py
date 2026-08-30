"""complete_step 工具测试。"""
from __future__ import annotations
import pytest
from agent.core.state import AgentState
from agent.plan.planner import Plan
from agent.plan.tracker import PlanTracker
from agent.tools.complete_step import make_handler


def _state_with_plan(num_steps: int = 2) -> AgentState:
    state = AgentState()
    steps = [{"id": i + 1, "desc": f"步骤{i+1}", "status": "pending"} for i in range(num_steps)]
    plan = Plan(goal="测试目标", steps=steps)
    state.current_tracker = PlanTracker(plan)
    state.current_plan = plan.to_dict()
    return state


class TestCompleteStep:
    def test_no_tracker_returns_error(self):
        state = AgentState()
        h = make_handler(state)
        result = h(step_id=1, status="success")
        assert result.status == "error"
        assert "无活跃计划" in result.error

    def test_success_marks_done_and_starts_next(self):
        state = _state_with_plan(2)
        h = make_handler(state)
        result = h(step_id=1, status="success")
        assert result.status == "ok"
        assert "步骤 2" in result.output
        assert state.current_tracker.plan.steps[0]["status"] == "done"
        assert state.current_tracker.plan.steps[1]["status"] == "running"

    def test_last_step_returns_completion_message(self):
        state = _state_with_plan(1)
        h = make_handler(state)
        result = h(step_id=1, status="success")
        assert result.status == "ok"
        assert "所有计划步骤执行完毕" in result.output

    def test_failed_status_marks_failed(self):
        state = _state_with_plan(2)
        h = make_handler(state)
        result = h(step_id=1, status="failed", note="编译错误")
        assert result.status == "ok"
        assert state.current_tracker.plan.steps[0]["status"] == "failed"

    def test_syncs_current_plan_dict_to_state(self):
        state = _state_with_plan(2)
        h = make_handler(state)
        h(step_id=1, status="success")
        done_step = next(s for s in state.current_plan["steps"] if s["id"] == 1)
        assert done_step["status"] == "done"
