"""SubagentRunner：包装独立 AgentLoop 以隔离执行子任务。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable

from agent.core.logger import get_logger
from agent.subagent.roles import build_system_prompt

log = get_logger(__name__)

MAX_DEPTH = 2


@dataclass
class SubagentRunner:
    """
    封装嵌套 AgentLoop 的子 agent 执行器。

    字段：
        llm_client   - 复用父 agent 的 LLMClient
        registry     - 复用父 agent 的 ToolRegistry
        config       - 父 agent 的 Config（max_steps 会被 self.max_steps 覆盖）
        system_prompt- 已构建好的 system prompt（由 build_system_prompt 生成）
        max_steps    - 子 agent 最大步骤数（默认 20）
        depth        - 当前嵌套深度（0 = 顶层 agent 的直接子 agent）
        on_token     - token 流回调（可注入带缩进前缀版本）
        on_tool_start- 工具开始回调
        on_tool_end  - 工具结束回调
    """

    llm_client: object
    registry: object
    config: object
    system_prompt: str
    max_steps: int = 20
    depth: int = 0
    on_token: Callable[[str], None] | None = None
    on_tool_start: Callable[[str, dict], None] | None = None
    on_tool_end: Callable[[str, str, str], None] | None = None

    def run(self, goal: str) -> str:
        """
        运行子 agent 直到任务完成，返回最终 assistant 消息文本。
        depth >= MAX_DEPTH 时抛 RuntimeError（由 dispatch_subagent handler 捕获）。
        """
        if self.depth >= MAX_DEPTH:
            raise RuntimeError(
                f"SubagentRunner 嵌套深度已达上限 {MAX_DEPTH}，禁止继续派发子 agent"
            )

        # 延迟导入避免循环依赖
        from agent.core.loop import AgentLoop
        from agent.core.state import AgentState, Mode
        from agent.memory.working_memory import WorkingMemory

        # 覆盖 max_steps
        subagent_config = replace(self.config, max_steps=self.max_steps)

        state = AgentState(mode=Mode.AUTO)
        loop = AgentLoop(
            config=subagent_config,
            state=state,
            registry=self.registry,
            on_token=self.on_token or (lambda t: None),
            on_tool_start=self.on_tool_start or (lambda n, a: None),
            on_tool_end=self.on_tool_end or (lambda n, r, s: None),
        )
        loop.llm = self.llm_client
        # 注入 system prompt 作为 project_memory（loop 在每轮 _build_system_message 时会拼入）
        loop.project_memory = self.system_prompt

        log.info("SubagentRunner depth=%d 开始执行 goal=%s", self.depth, goal[:80])
        result = loop.run(goal)
        log.info("SubagentRunner depth=%d 执行完成，回复长度=%d", self.depth, len(result))
        return result
