"""计划步骤追踪器：管理步骤状态机，触发 TUI 重渲染。"""

from __future__ import annotations

from typing import Callable

from agent.plan.planner import Plan

StepStatus = str  # "pending" | "running" | "done" | "failed"


class PlanTracker:
    def __init__(self, plan: Plan, on_update: Callable[[Plan], None] | None = None):
        self.plan = plan
        self.on_update = on_update or (lambda p: None)

    def start_step(self, step_id: int) -> None:
        self._set_status(step_id, "running")

    def complete_step(self, step_id: int) -> None:
        self._set_status(step_id, "done")

    def fail_step(self, step_id: int) -> None:
        self._set_status(step_id, "failed")

    def _set_status(self, step_id: int, status: StepStatus) -> None:
        for step in self.plan.steps:
            if step["id"] == step_id:
                step["status"] = status
                self.on_update(self.plan)
                return

    def current_step(self) -> dict | None:
        for step in self.plan.steps:
            if step["status"] == "pending":
                return step
        return None

    def is_complete(self) -> bool:
        return all(s["status"] in ("done", "failed") for s in self.plan.steps)
