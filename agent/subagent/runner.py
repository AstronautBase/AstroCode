"""SubagentRunner：包装独立 AgentLoop 以隔离执行子任务。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable

import logging

from agent.subagent.roles import build_system_prompt

log = logging.getLogger(__name__)

MAX_DEPTH = 2


@dataclass
class SubagentRunner:
    """
    封装嵌套 AgentLoop 的子 agent 执行器。

    字段：
        llm_client      - 复用父 agent 的 LLMClient
        registry        - 复用父 agent 的 ToolRegistry
        config          - 父 agent 的 Config（max_steps 会被 self.max_steps 覆盖）
        system_prompt   - 已构建好的 system prompt（由 build_system_prompt 生成）
        max_steps       - 子 agent 最大步骤数（默认 20）
        depth           - 当前嵌套深度（0 = 顶层 agent 的直接子 agent）
        on_token        - token 流回调（可注入带缩进前缀版本）
        on_tool_start   - 工具开始回调
        on_tool_end     - 工具结束回调
        parent_state    - 父 agent 的 AgentState（用于继承 mode）
        confirm_callback- 父 agent 的确认回调（ask 模式透传）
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
    parent_state: object = None
    confirm_callback: Callable[[str], str] | None = None

    def run(self, goal: str) -> str:
        """
        运行子 agent 直到任务完成，返回最终 assistant 消息文本。
        depth >= MAX_DEPTH 时抛 RuntimeError（由 dispatch_subagent handler 捕获）。
        """
        # 深度限制是递归防护，避免子 agent 无限派发导致资源和上下文失控。
        if self.depth >= MAX_DEPTH:
            raise RuntimeError(
                f"SubagentRunner 嵌套深度已达上限 {MAX_DEPTH}，禁止继续派发子 agent"
            )

        # 延迟导入避免循环依赖
        from agent.core.loop import AgentLoop
        from agent.core.state import AgentState, Mode
        from agent.memory.working_memory import WorkingMemory

        # 子 agent 使用自己的步数上限，但复用父级 Config 的 API 配置。
        subagent_config = replace(self.config, max_steps=self.max_steps)

        # 继承父级 mode，保持权限语义一致；移除 dispatch_subagent 防止继续递归。
        parent_mode = self.parent_state.mode if self.parent_state is not None else Mode.AUTO
        state = AgentState(mode=parent_mode)
        child_registry = self.registry.without("dispatch_subagent")

        # 子 agent 使用本地 todo_store，不污染父级 todo_items；文件工具仍共享
        # 同一工作目录，因此子 agent 的代码修改对父 agent 可见。
        from agent.tools.todo_write import SCHEMA as TODO_SCHEMA, make_handler as make_todo_handler
        local_todos: list[dict] = []
        child_registry = child_registry.without("todo_write")
        child_registry.register("todo_write", make_todo_handler(local_todos), TODO_SCHEMA)
        loop = AgentLoop(
            config=subagent_config,
            state=state,
            registry=child_registry,
            on_token=self.on_token or (lambda t: None),
            on_tool_start=self.on_tool_start or (lambda n, a: None),
            on_tool_end=self.on_tool_end or (lambda n, r, s: None),
            confirm_callback=self.confirm_callback,
            llm_client=self.llm_client,
        )
        # AgentLoop 原生没有独立的“子 agent system prompt”参数，因此借用
        # project_memory 注入；每轮重建 system message 时会自动拼入这段角色背景。
        loop.project_memory = self.system_prompt

        log.info("SubagentRunner depth=%d 开始执行 goal=%s", self.depth, goal[:80])
        result = loop.run(goal)
        log.info("SubagentRunner depth=%d 执行完成，回复长度=%d", self.depth, len(result))
        return result
