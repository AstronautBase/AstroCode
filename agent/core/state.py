"""全局 Agent 运行时状态：模式、步数计数器、当前计划、会话 ID 等。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from agent.plan.tracker import PlanTracker


class Mode(Enum):
    ASK = "ask"
    PLAN = "plan"
    AUTO = "auto"

    def next(self) -> "Mode":
        """Shift+Tab 循环切换时用。"""
        order = [Mode.AUTO, Mode.PLAN, Mode.ASK]
        idx = order.index(self)
        return order[(idx + 1) % len(order)]


@dataclass
class AgentState:
    mode: Mode = Mode.AUTO
    step_count: int = 0
    session_id: str = ""
    session_name: str = ""
    trusted_commands: list[str] = field(default_factory=list)
    # 当前执行中的计划（plan 模式使用）
    current_plan: Optional[dict] = None
    # todo 列表，每项格式：{"id": int, "text": str, "done": bool}
    todo_items: list[dict] = field(default_factory=list)
    # plan 模式运行时持有活跃 PlanTracker；loop 内工具通过此字段访问
    current_tracker: "PlanTracker | None" = field(default=None, repr=False)

    def set_mode(self, mode: Mode) -> None:
        self.mode = mode

    def cycle_mode(self) -> Mode:
        self.mode = self.mode.next()
        return self.mode

    def reset_steps(self) -> None:
        self.step_count = 0

    def increment_step(self) -> int:
        self.step_count += 1
        return self.step_count
