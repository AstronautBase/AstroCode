"""Agent 主循环：LLM 调用 → 工具执行 → 追加消息，直到任务完成。"""

from __future__ import annotations

from typing import Callable, Iterator

from agent.core.config import Config
from agent.core.state import AgentState, Mode
from agent.llm.client import LLMClient
from agent.memory.working_memory import WorkingMemory
from agent.tools.executor import ToolExecutor
from agent.tools.registry import ToolRegistry


class AgentLoop:
    def __init__(
        self,
        config: Config,
        state: AgentState,
        registry: ToolRegistry,
        on_token: Callable[[str], None] | None = None,
        on_tool_start: Callable[[str, dict], None] | None = None,
        on_tool_end: Callable[[str, str], None] | None = None,
    ):
        self.config = config
        self.state = state
        self.registry = registry
        self.llm = LLMClient(config)
        self.executor = ToolExecutor(state, registry)
        self.working_memory = WorkingMemory()
        self.messages: list[dict] = []
        # 回调：供 TUI 层接收流式事件
        self.on_token = on_token or (lambda t: None)
        self.on_tool_start = on_tool_start or (lambda n, a: None)
        self.on_tool_end = on_tool_end or (lambda n, r: None)

    def run(self, user_input: str) -> str:
        """执行一轮用户请求，返回最终助手回复文本。"""
        raise NotImplementedError  # T-06 实现
