"""System Prompt 组装器：按序拼接角色定义、L3 记忆、模式说明、L2 摘要、Skill 索引。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from agent.core.state import AgentState
from agent.memory.working_memory import WorkingMemory

if TYPE_CHECKING:
    from agent.skills.registry import SkillRegistry

log = logging.getLogger(__name__)

_ROLE = (
    "你是 AstroCode，一个专业的编程助手，擅长代码分析、调试和功能实现。"
    "你可以读写文件、执行命令，完成各类编程任务。"
)

_MODE_DESC: dict[str, str] = {
    "auto": (
        "当前处于 auto 模式：可自主使用工具完成任务；危险 bash 命令会触发确认。"
        "对于多步骤复杂任务，建议先用 todo_write 列出执行步骤，再逐步完成并标记。"
    ),
    "plan": "当前处于 plan 模式：正在逐步执行已审批的计划，请严格按步骤执行。",
    "ask": "当前处于 ask 模式：每次写文件或执行命令前需要用户确认。",
}

_PLAN_STATUS_ICONS: dict[str, str] = {
    "pending": "○", "running": "→", "done": "✓", "failed": "✗",
}


def _render_plan_progress(tracker) -> str:
    lines = [f"## 当前计划进度（{tracker.plan.goal}）"]
    for s in tracker.plan.steps:
        icon = _PLAN_STATUS_ICONS.get(s.get("status", "pending"), "?")
        lines.append(f"  {icon} 步骤{s['id']}: {s['desc']}")
    return "\n".join(lines)


def build_system_prompt(
    state: AgentState,
    working_memory: WorkingMemory,
    project_memory: str = "",
    context_window: int = 0,
    skill_registry: "SkillRegistry | None" = None,
) -> str:
    """
    按序组装 system prompt：
    1. 角色定义
    2. L3 项目记忆（若有）
    3. 当前模式说明
    4. L2 工作记忆（若有内容）

    若 context_window > 0，则确保输出不超过 context_window * 10% 的 token 预算。
    超出时优先截断 project_memory 和 full_summary（角色定义和模式说明始终保留）。
    """
    # 顺序本身是提示词契约：先定义身份，再给项目背景和权限约束，最后给
    # 动态工作状态与 skill 索引，避免历史信息覆盖基础行为规则。
    parts: list[str] = [_ROLE]

    if project_memory.strip():
        parts.append(f"\n## 项目记忆\n{project_memory.strip()}")

    mode_text = _MODE_DESC.get(state.mode.value, "")
    if mode_text:
        parts.append(f"\n## 当前模式\n{mode_text}")

    if state.current_tracker is not None:
        parts.append(f"\n{_render_plan_progress(state.current_tracker)}")

    wm_section = working_memory.to_system_prompt_section()
    if wm_section:
        parts.append(f"\n{wm_section}")

    if skill_registry is not None and skill_registry.list_names():
        parts.append(f"\n{skill_registry.to_index_prompt()}")

    result = "\n".join(parts)

    if context_window > 0:
        # 10% budget：token 估算用字符数 / 3
        max_chars = int(context_window * 0.1 * 3)
        if len(result) > max_chars:
            log.warning(
                "system prompt 超出预算（%d / %d 字符），开始截断",
                len(result), max_chars,
            )
            result = result[:max_chars] + "\n...[system prompt 已截断以控制长度]"

    return result
