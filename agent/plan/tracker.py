"""计划步骤追踪器：管理步骤状态机，可写回 Markdown 文件。"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from agent.plan.planner import Plan, _render_markdown

StepStatus = str  # "pending" | "running" | "done" | "failed"


class PlanTracker:
    def __init__(
        self,
        plan: Plan,
        plan_path: Path | None = None,
        on_update: Callable[[Plan], None] | None = None,
    ) -> None:
        self.plan = plan
        self.plan_path = plan_path
        self.on_update = on_update or (lambda p: None)

    def start_step(self, step_id: int) -> None:
        self._set_status(step_id, "running")

    def complete_step(self, step_id: int) -> None:
        self._set_status(step_id, "done")

    def fail_step(self, step_id: int) -> None:
        self._set_status(step_id, "failed")

    def advance(self, step_id: int, status: StepStatus = "done") -> dict | None:
        """原子性：将 step_id 设为 status，将下一个 pending 步骤设为 running，触发一次 on_update。"""
        for step in self.plan.steps:
            if step["id"] == step_id:
                step["status"] = status
                break
        nxt = self.current_step()  # 第一个仍为 pending 的步骤
        if nxt:
            nxt["status"] = "running"
        self.on_update(self.plan)
        return nxt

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

    def write_markdown(self) -> None:
        """将当前状态写回 Markdown 文件（若 plan_path 已设置）。"""
        if self.plan_path is None:
            return
        try:
            self.plan_path.write_text(_render_markdown(self.plan), encoding="utf-8")
        except OSError as e:
            import logging
            logging.getLogger(__name__).warning("写回计划 Markdown 失败: %s", e)
