"""dispatch_subagent 工具：主 agent 派发子任务给独立 SubagentRunner。"""

from __future__ import annotations

from typing import Callable

from agent.subagent.roles import BUILTIN_ROLES, build_system_prompt
from agent.tools.executor import ToolResult

SCHEMA: dict = {
    "name": "dispatch_subagent",
    "description": (
        "派发子任务给独立的子 agent 执行。子 agent 有独立的对话历史，"
        "完成后返回结果文本。适合需要专注执行、与主对话隔离的任务。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "goal": {
                "type": "string",
                "description": "子 agent 要完成的目标或任务描述",
            },
            "role": {
                "type": "string",
                "enum": list(BUILTIN_ROLES.keys()),
                "description": (
                    "子 agent 角色（可选）。"
                    f"可用：{', '.join(BUILTIN_ROLES.keys())}"
                ),
            },
            "context": {
                "type": "string",
                "description": "传递给子 agent 的背景信息（可选）",
            },
            "max_steps": {
                "type": "integer",
                "description": "子 agent 最大执行步骤数（默认 20）",
                "default": 20,
            },
        },
        "required": ["goal"],
    },
}


def make_handler(
    llm_client: object,
    registry: object,
    config: object,
    current_depth: int = 0,
    on_subagent_token: Callable[[str], None] | None = None,
    on_subagent_tool_start: Callable[[str, dict], None] | None = None,
    on_subagent_tool_end: Callable[[str, str, str], None] | None = None,
    parent_state: object = None,
    confirm_callback: Callable[[str], str] | None = None,
) -> Callable:
    """
    工厂函数：返回绑定了上下文的 dispatch_subagent handler 闭包。

    参数：
        llm_client            - 父 agent 的 LLMClient
        registry              - 父 agent 的 ToolRegistry
        config                - 父 agent 的 Config
        current_depth         - 当前嵌套深度（顶层传 0）
        on_subagent_token     - 子 agent token 流回调（TUI 加前缀）
        on_subagent_tool_start- 子 agent 工具调用开始回调
        on_subagent_tool_end  - 子 agent 工具调用结束回调
    """

    def _noop_token(t: str) -> None:
        pass

    def _noop_tool_start(n: str, a: dict) -> None:
        pass

    def _noop_tool_end(n: str, r: str, s: str) -> None:
        pass

    # 闭包绑定父级 LLM、注册表、回调和深度，工具调用时只需提供任务参数。
    def handler(
        goal: str,
        role: str | None = None,
        context: str | None = None,
        max_steps: int = 20,
    ) -> ToolResult:
        # 先校验角色，避免在 build_system_prompt 中因未知 key 产生未解释异常。
        if role is not None and role not in BUILTIN_ROLES:
            available = ", ".join(BUILTIN_ROLES.keys())
            return ToolResult(
                status="error",
                output="",
                error=f"未知角色 '{role}'。可用角色：{available}",
            )

        system_prompt = build_system_prompt(role=role, goal=goal, context=context)

        from agent.subagent.runner import SubagentRunner

        runner = SubagentRunner(
            llm_client=llm_client,
            registry=registry,
            config=config,
            system_prompt=system_prompt,
            max_steps=max_steps,
            depth=current_depth + 1,
            on_token=on_subagent_token or _noop_token,
            on_tool_start=on_subagent_tool_start or _noop_tool_start,
            on_tool_end=on_subagent_tool_end or _noop_tool_end,
            parent_state=parent_state,
            confirm_callback=confirm_callback,
        )

        try:
            # Runner 内部负责隔离 state/todo 和执行深度；工具层只负责把结果
            # 转成主循环可处理的 ToolResult。
            result_text = runner.run(goal)
        except RuntimeError as e:
            return ToolResult(status="error", output="", error=str(e))
        except Exception as e:
            return ToolResult(status="error", output="", error=f"子 agent 执行失败: {e}")

        return ToolResult(status="ok", output=result_text, error="")

    return handler
