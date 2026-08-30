"""计划步骤执行失败判定测试：验证工具错误、最大步数、成功三种路径。"""

from __future__ import annotations

import pytest
from agent.plan.planner import Plan
from agent.plan.tracker import PlanTracker


def _make_plan(num_steps: int = 2) -> Plan:
    steps = [{"id": i + 1, "desc": f"步骤{i + 1}", "status": "pending"} for i in range(num_steps)]
    return Plan(goal="测试目标", steps=steps)


class TestPlanTracker:
    def test_start_sets_running(self):
        plan = _make_plan()
        tracker = PlanTracker(plan)
        tracker.start_step(1)
        assert plan.steps[0]["status"] == "running"

    def test_complete_sets_done(self):
        plan = _make_plan()
        tracker = PlanTracker(plan)
        tracker.start_step(1)
        tracker.complete_step(1)
        assert plan.steps[0]["status"] == "done"

    def test_fail_sets_failed(self):
        plan = _make_plan()
        tracker = PlanTracker(plan)
        tracker.start_step(1)
        tracker.fail_step(1)
        assert plan.steps[0]["status"] == "failed"

    def test_is_complete_when_all_done(self):
        plan = _make_plan(2)
        tracker = PlanTracker(plan)
        tracker.complete_step(1)
        tracker.complete_step(2)
        assert tracker.is_complete()

    def test_is_complete_with_mixed_done_failed(self):
        plan = _make_plan(2)
        tracker = PlanTracker(plan)
        tracker.complete_step(1)
        tracker.fail_step(2)
        assert tracker.is_complete()

    def test_not_complete_with_pending(self):
        plan = _make_plan(2)
        tracker = PlanTracker(plan)
        tracker.complete_step(1)
        assert not tracker.is_complete()

    def test_current_step_returns_first_pending(self):
        plan = _make_plan(3)
        tracker = PlanTracker(plan)
        tracker.complete_step(1)
        step = tracker.current_step()
        assert step is not None
        assert step["id"] == 2

    def test_current_step_returns_none_when_complete(self):
        plan = _make_plan(1)
        tracker = PlanTracker(plan)
        tracker.complete_step(1)
        assert tracker.current_step() is None

    def test_on_update_called_on_status_change(self):
        plan = _make_plan()
        updates = []
        tracker = PlanTracker(plan, on_update=lambda p: updates.append(p.steps[0]["status"]))
        tracker.start_step(1)
        tracker.complete_step(1)
        assert updates == ["running", "done"]

    def test_advance_completes_step_and_starts_next(self):
        plan = _make_plan(3)
        tracker = PlanTracker(plan)
        nxt = tracker.advance(1)
        assert plan.steps[0]["status"] == "done"
        assert plan.steps[1]["status"] == "running"
        assert nxt is not None
        assert nxt["id"] == 2

    def test_advance_returns_none_when_last_step(self):
        plan = _make_plan(1)
        tracker = PlanTracker(plan)
        nxt = tracker.advance(1)
        assert plan.steps[0]["status"] == "done"
        assert nxt is None

    def test_advance_failed_status_marks_failed(self):
        plan = _make_plan(2)
        tracker = PlanTracker(plan)
        nxt = tracker.advance(1, "failed")
        assert plan.steps[0]["status"] == "failed"
        assert plan.steps[1]["status"] == "running"
        assert nxt["id"] == 2

    def test_advance_calls_on_update_exactly_once(self):
        plan = _make_plan(2)
        call_count = []
        tracker = PlanTracker(plan, on_update=lambda p: call_count.append(1))
        tracker.advance(1)
        assert len(call_count) == 1


class TestPlanExecutionLogic:
    """模拟 app.py 中的步骤失败判定逻辑，不依赖 TUI 层。"""

    def _detect_step_failure(self, result_text: str, new_messages: list[dict]) -> bool:
        """复现 app.py 中的失败判定逻辑。"""
        reached_max = "最大步骤数" in result_text
        tool_failed = any(
            m.get("role") == "tool" and "[错误]" in m.get("content", "")
            for m in new_messages
        )
        return reached_max or tool_failed

    def test_success_step_not_failed(self):
        result = "任务已完成"
        msgs = [{"role": "tool", "content": "文件已写入"}]
        assert not self._detect_step_failure(result, msgs)

    def test_max_steps_triggers_failure(self):
        result = "[已达到最大步骤数，任务中止]"
        msgs = []
        assert self._detect_step_failure(result, msgs)

    def test_tool_error_triggers_failure(self):
        result = "好的，我来尝试修复"
        msgs = [{"role": "tool", "content": "[错误] 文件不存在：foo.txt"}]
        assert self._detect_step_failure(result, msgs)

    def test_tool_ok_no_failure(self):
        result = "完成"
        msgs = [
            {"role": "assistant", "content": "我来写文件"},
            {"role": "tool", "content": "path/to/file.txt"},
        ]
        assert not self._detect_step_failure(result, msgs)
