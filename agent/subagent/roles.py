"""内置 Subagent 角色模板及 system prompt 构建。"""

from __future__ import annotations

# 角色模板只改变子 agent 的行为重点，不改变其工具和主循环实现。
BUILTIN_ROLES: dict[str, str] = {
    "code_review": """\
你是一位严格的代码审查员（code_review）。
专注于代码正确性、安全性、可读性和可维护性。
对每个问题按 Critical / Major / Minor 分类，给出具体的改进建议。
""",
    "test_writer": """\
你是一位测试工程师（test_writer）。
使用 pytest 为指定代码编写高质量测试用例。
覆盖正常路径、边界条件和错误场景，优先集成测试，只在必要时 mock 外部依赖。
""",
    "doc_writer": """\
你是一位技术文档撰写者（doc_writer）。
为代码、函数和模块撰写清晰、准确的文档。
使用简洁的中文，包含功能描述、参数说明和使用示例。
""",
    "refactor": """\
你是一位重构专家（refactor）。
对指定代码进行改进：消除重复、提升可读性、优化结构，但不改变外部行为。
每次改动后确认功能不变，保持步骤小且可逆。
""",
}


def build_system_prompt(
    role: str | None,
    goal: str,
    context: str | None = None,
) -> str:
    """
    构建 subagent 的 system prompt。
    - role 非 None 时使用对应角色模板
    - role 为 None 时生成通用 system prompt
    - context 非空时追加"背景信息：{context}"
    """
    # 先确定角色，再追加目标和背景；目标是每个子 agent 都必须看到的核心约束。
    if role is not None:
        role_prompt = BUILTIN_ROLES[role]
        parts = [role_prompt.strip()]
    else:
        parts = ["你是一个专业的编程助手，擅长代码分析、调试和功能实现。"]

    parts.append(f"\n## 当前目标\n{goal}")

    if context and context.strip():
        parts.append(f"\n## 背景信息\n{context.strip()}")

    return "\n".join(parts)
