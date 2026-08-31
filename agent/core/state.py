"""全局 Agent 运行时状态：模式、步数计数器、当前计划、会话 ID 等。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from agent.plan.tracker import PlanTracker


class Mode(Enum):
    """Agent 的三种执行权限模式。

    使用 Enum 而非裸字符串，可以让权限判断共享固定取值；`.value` 只在
    展示或序列化到外部时使用。注意 PLAN 执行阶段仍保持 Mode.PLAN。
    """

    ASK = "ask"
    PLAN = "plan"
    AUTO = "auto"

    def next(self) -> "Mode":
        """返回 Shift+Tab 应切换到的下一个模式。"""
        # 循环顺序是交互约定，不依赖 Enum 声明顺序；显式列表能直观看出
        # AUTO → PLAN → ASK → AUTO 的快捷键行为。
        order = [Mode.AUTO, Mode.PLAN, Mode.ASK]
        idx = order.index(self)
        return order[(idx + 1) % len(order)]


@dataclass
class AgentState:
    """一次会话中跨组件共享的可变运行时状态。

    Config 描述“启动时的固定参数”，AgentState 描述“运行到哪一步”。主循环、
    工具执行器和 TUI 都持有同一个实例，因此模式、步数和计划更新会立即可见。
    """

    mode: Mode = Mode.AUTO
    step_count: int = 0
    session_id: str = ""
    session_name: str = ""
    # 每个 AgentState 都必须拥有自己的列表；直接写 [] 会让不同会话共享同一
    # 个可变对象，导致一个会话的授权泄漏到另一个会话。
    trusted_commands: list[str] = field(default_factory=list)
    # 当前执行中的计划快照（plan 模式使用）。真正的步骤状态机由
    # current_tracker 持有；快照更适合展示和持久化。
    current_plan: Optional[dict] = None
    # todo 列表，每项格式：{"id": int, "text": str, "done": bool}
    todo_items: list[dict] = field(default_factory=list)
    # plan 模式运行时持有活跃 PlanTracker；loop 内工具通过此字段访问。
    # TYPE_CHECKING 导入避免 core.state 与 plan.tracker 在运行时循环依赖。
    current_tracker: "PlanTracker | None" = field(default=None, repr=False)

    def set_mode(self, mode: Mode) -> None:
        """设置模式；权限检查读取的是这个共享字段。"""
        self.mode = mode

    def cycle_mode(self) -> Mode:
        """按 Mode.next() 切换并返回新模式，供快捷键和 TUI 状态栏使用。"""
        self.mode = self.mode.next()
        return self.mode

    def reset_steps(self) -> None:
        """开始处理新的用户请求时清零本轮步数。"""
        self.step_count = 0

    def increment_step(self) -> int:
        """递增并返回当前步数，主循环用它实现 MAX_STEPS 熔断。"""
        self.step_count += 1
        return self.step_count
