"""计划生成：LLM 输出 Markdown，解析为结构化 Plan，写入 docs/plans/ 文件。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import logging

log = logging.getLogger(__name__)

PLAN_SYSTEM = (
    "你是计划生成助手。用户提出任务后，用以下 Markdown 格式输出计划：\n\n"
    "# 任务：{任务标题}\n\n"
    "## 计划说明\n\n"
    "对任务的背景说明。\n\n"
    "## 步骤\n\n"
    "- [ ] 步骤一描述\n"
    "- [ ] 步骤二描述\n"
    "...\n\n"
    "规则：\n"
    "- 根据任务复杂度控制步骤数量\n"
    "- 默认选择更少的步骤；不要为了凑数拆分步骤\n"
    "- 一个步骤应对应一个有明确产出的阶段；将同一目标下的相关文件、代码和测试合并描述\n"
    "- 不要把创建目录、读取文件、修改一个函数、运行一次命令等机械细节分别列成步骤\n"
    "- 步骤总数不超过 8 步，优先保证计划简洁而完整\n"
    "- 涉及代码修改的步骤后，建议添加验证步骤（运行测试命令）\n"
    "- 不要包含 JSON 或其他格式"
)

_PLANS_DIR = Path("docs/plans")


@dataclass
class Plan:
    """计划的结构化表示；Markdown 是它面向用户的可读视图。"""
    goal: str
    steps: list[dict] = field(default_factory=list)
    analysis: str = ""
    # steps 每项：{"id": int, "desc": str, "status": "pending|running|done|failed"}

    def to_dict(self) -> dict:
        return {"goal": self.goal, "steps": self.steps, "analysis": self.analysis}

    @classmethod
    def from_dict(cls, data: dict) -> "Plan":
        return cls(goal=data["goal"], steps=data["steps"], analysis=data.get("analysis", ""))


def parse_markdown_plan(text: str) -> Plan:
    """解析 LLM 输出的 Markdown 计划文本为结构化 Plan。失败时抛 ValueError。"""
    # 只接受约定的标题和 checkbox 步骤，尽早拒绝格式不完整的模型输出，
    # 避免把一个不可执行的计划写入磁盘后才发现问题。
    # 提取标题
    title_match = re.search(r"^#\s+任务[：:]\s*(.+)$", text, re.MULTILINE)
    if not title_match:
        raise ValueError("计划 Markdown 缺少 '# 任务：...' 标题行")
    goal = title_match.group(1).strip()

    # 提取步骤（- [ ] 或 - [x]）
    step_lines = re.findall(r"^- \[[ xX!]\]\s+(.+)$", text, re.MULTILINE)
    if not step_lines:
        raise ValueError("计划 Markdown 步骤列表为空，至少需要一个 '- [ ] ...' 步骤")

    steps = [
        {"id": i + 1, "desc": desc.strip(), "status": "pending"}
        for i, desc in enumerate(step_lines)
    ]

    # 模型可能把背景称为“计划说明”“背景”或“分析”；这些段落只作为
    # 解释性内容保存，不参与步骤执行。未提供时保持空字符串以兼容旧计划。
    analysis_parts: list[str] = []
    headings = list(re.finditer(r"^##\s+([^\n]+)$", text, re.MULTILINE))
    for index, heading in enumerate(headings):
        title = heading.group(1).strip().lower()
        if title not in {"计划说明", "背景", "分析", "说明"}:
            continue
        body_start = heading.end()
        body_end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[body_start:body_end].strip()
        if body:
            analysis_parts.append(body)

    return Plan(goal=goal, steps=steps, analysis="\n\n".join(analysis_parts))


def _render_markdown(plan: Plan) -> str:
    """将结构化 Plan 渲染为 Markdown 文本（供 PlanTracker.write_markdown() 写回用）。"""
    status_map = {"pending": " ", "running": " ", "done": "x", "failed": "!"}
    lines = [f"# 任务：{plan.goal}", ""]
    if plan.analysis.strip():
        lines.extend(["## 计划说明", "", plan.analysis.strip(), ""])
    lines.extend(["## 步骤", ""])
    for step in plan.steps:
        box = status_map.get(step.get("status", "pending"), " ")
        desc = step.get("desc", "")
        lines.append(f"- [{box}] {desc}")
    return "\n".join(lines) + "\n"


class Planner:
    MAX_RETRIES = 2

    def __init__(self, llm_client) -> None:
        self.llm = llm_client

    def generate(self, user_request: str, messages: list[dict]) -> tuple[Plan, Path]:
        """生成结构化计划及其 Markdown 视图，返回 (plan, plan_path)。"""
        # 计划生成是独立的一次 chat，不携带工具；模型的职责只是产出步骤，
        # 真正执行仍由后续 AgentLoop 和 complete_step 工具负责。
        msgs = [
            {"role": "system", "content": PLAN_SYSTEM},
            {"role": "user", "content": user_request},
        ]
        log.debug("生成计划：%s", user_request[:100])
        resp = self.llm.chat(msgs, tools=None)

        last_error: Exception | None = None
        for attempt in range(self.MAX_RETRIES):
            # 解析失败时把原回复和纠正要求一起发回，让模型修正格式而不是
            # 在本地猜测或静默丢弃内容。
            try:
                plan = parse_markdown_plan(resp.get("content", ""))
                path = self._write_plan_file(plan)
                log.info("计划生成成功：%d 步，写入 %s", len(plan.steps), path)
                return plan, path
            except ValueError as e:
                last_error = e
                log.warning("计划解析失败（第 %d 次）: %s", attempt + 1, e)
                if attempt < self.MAX_RETRIES - 1:
                    assistant_msg = {"role": "assistant", "content": resp.get("content", "")}
                    retry_msg = {
                        "role": "user",
                        "content": "请只输出 Markdown 格式计划，以 '# 任务：...' 开头，步骤用 '- [ ] ' 格式。",
                    }
                    resp = self.llm.chat(msgs + [assistant_msg, retry_msg], tools=None)

        raise ValueError(f"计划生成失败：{last_error}") from last_error

    def _write_plan_file(self, plan: Plan) -> Path:
        """将 Plan 写入 docs/plans/PLAN_{timestamp}.md，返回路径。"""
        # Markdown 文件既是用户审批/编辑的制品，也是执行过程中展示进度的载体。
        _PLANS_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = _PLANS_DIR / f"PLAN_{timestamp}.md"
        path.write_text(_render_markdown(plan), encoding="utf-8")
        return path
