"""工具：在 plan 模式中完成当前步骤并推进计划。"""
from __future__ import annotations

from agent.core.state import AgentState
from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "complete_step",
    "description": (
        "在 plan 模式执行过程中，完成当前步骤后调用此工具推进计划进度。"
        "工具会更新 TUI 进度面板并返回下一步的描述。"
        "非 plan 模式下调用将返回错误。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "step_id": {
                "type": "integer",
                "description": "刚完成的步骤 ID",
            },
            "status": {
                "type": "string",
                "enum": ["success", "failed"],
                "description": "步骤执行结果",
            },
            "note": {
                "type": "string",
                "description": "可选说明（完成摘要或失败原因）",
            },
        },
        "required": ["step_id", "status"],
    },
}


def make_handler(state: AgentState):
    """返回绑定了 AgentState 的 handler，供工具访问当前 tracker。"""

    def handler(step_id: int, status: str = "success", note: str = "") -> ToolResult:
        # tracker 是步骤状态的权威来源；current_plan 是展示/持久化快照，
        # 因而每次推进后都要写回 Markdown 并同步快照。
        tracker = state.current_tracker
        if tracker is None:
            return ToolResult(
                status="error",
                output="",
                error="当前无活跃计划，complete_step 仅在 plan 模式执行期间有效",
            )
        step_status = "done" if status == "success" else "failed"
        nxt = tracker.advance(step_id, step_status)
        tracker.write_markdown()
        state.current_plan = tracker.plan.to_dict()

        if nxt:
            return ToolResult(
                status="ok",
                output=(
                    f"步骤 {step_id} 已{'完成' if status == 'success' else '标记为失败'}。"
                    f"下一步 → 步骤 {nxt['id']}: {nxt['desc']}"
                ),
            )
        return ToolResult(
            status="ok",
            output=f"步骤 {step_id} 已完成。所有计划步骤执行完毕。",
        )

    return handler
