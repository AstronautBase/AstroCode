"""load_skill 工具：按名称加载 skill 的完整 prompt 正文。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent.tools.executor import ToolResult

if TYPE_CHECKING:
    from agent.skills.registry import SkillRegistry

SCHEMA: dict = {
    "name": "load_skill",
    "description": "加载指定 skill 的完整 prompt 内容，以便在对话中使用。",
    "parameters": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "要加载的 skill 名称（如 commit、review、test、refactor）",
            },
        },
        "required": ["name"],
    },
}


def make_handler(skill_registry: "SkillRegistry"):
    """工厂函数：返回绑定 registry 的 handler，保持工具接口无全局状态。"""

    def handler(name: str) -> ToolResult:
        # 工具层只负责把 KeyError 转成模型可理解的 ToolResult；不存在的
        # skill 不应让 AgentLoop 因异常中断。
        try:
            content = skill_registry.get_content(name)
        except KeyError:
            available = ", ".join(skill_registry.list_names())
            return ToolResult(
                status="error",
                output="",
                error=f"Skill '{name}' 不存在。可用 skill：{available}",
            )
        return ToolResult(status="ok", output=content, error="")

    return handler
