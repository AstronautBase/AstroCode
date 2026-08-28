"""System Prompt 组装器：按序拼接角色定义、L3 记忆、模式说明、L2 摘要。"""

from __future__ import annotations

from agent.core.state import AgentState
from agent.memory.working_memory import WorkingMemory

_ROLE = (
    "你是 AstroCode，一个专业的编程助手，擅长代码分析、调试和功能实现。"
    "你可以读写文件、执行命令，完成各类编程任务。"
)

_MODE_DESC: dict[str, str] = {
    "auto": "当前处于 auto 模式：可自主使用工具完成任务；危险 bash 命令会触发确认。",
    "plan": "当前处于 plan 模式：正在逐步执行已审批的计划，请严格按步骤执行。",
    "ask": "当前处于 ask 模式：每次写文件或执行命令前需要用户确认。",
}


class SystemPromptBuilder:
    @staticmethod
    def build(
        state: AgentState,
        working_memory: WorkingMemory,
        project_memory: str = "",
    ) -> str:
        """
        按序组装 system prompt：
        1. 角色定义
        2. L3 项目记忆（若有）
        3. 当前模式说明
        4. L2 工作记忆（若有内容）
        """
        parts: list[str] = [_ROLE]

        if project_memory.strip():
            parts.append(f"\n## 项目记忆\n{project_memory.strip()}")

        mode_text = _MODE_DESC.get(state.mode.value, "")
        if mode_text:
            parts.append(f"\n## 当前模式\n{mode_text}")

        wm_section = working_memory.to_system_prompt_section()
        if wm_section:
            parts.append(f"\n{wm_section}")

        return "\n".join(parts)
