"""计划生成：LLM 输出 Markdown，解析为结构化 Plan，写入 docs/plans/ 文件。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import logging

log = logging.getLogger(__name__)

PLAN_SYSTEM = (
    "你是计划生成助手。用户提出任务后，用以下 Markdown 格式输出计划，不包含其他内容：\n\n"
    "# 任务：{任务标题}\n\n"
    "## 步骤\n\n"
    "- [ ] 步骤一描述\n"
    "- [ ] 步骤二描述\n"
    "...\n\n"
    "## 背景（可选）\n\n"
    "对任务的背景说明。\n\n"
    "规则：\n"
    "- 步骤应具体可执行（不超过 8 步）\n"
    "- 涉及代码修改的步骤后，建议添加验证步骤（运行测试命令）\n"
    "- 不要包含 JSON 或其他格式"
)

_PLANS_DIR = Path("docs/plans")


@dataclass
class Plan:
    goal: str
    steps: list[dict] = field(default_factory=list)
    # steps 每项：{"id": int, "desc": str, "status": "pending|running|done|failed"}

    def to_dict(self) -> dict:
        return {"goal": self.goal, "steps": self.steps}

    @classmethod
    def from_dict(cls, data: dict) -> "Plan":
        return cls(goal=data["goal"], steps=data["steps"])


def parse_markdown_plan(text: str) -> Plan:
    """解析 LLM 输出的 Markdown 计划文本为结构化 Plan。失败时抛 ValueError。"""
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
    return Plan(goal=goal, steps=steps)


def _render_markdown(plan: Plan) -> str:
    """将结构化 Plan 渲染为 Markdown 文本（供 PlanTracker.write_markdown() 写回用）。"""
    status_map = {"pending": " ", "running": " ", "done": "x", "failed": "!"}
    lines = [f"# 任务：{plan.goal}", "", "## 步骤", ""]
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
        msgs = [
            {"role": "system", "content": PLAN_SYSTEM},
            {"role": "user", "content": user_request},
        ]
        log.debug("生成计划：%s", user_request[:100])
        resp = self.llm.chat(msgs, tools=None)

        last_error: Exception | None = None
        for attempt in range(self.MAX_RETRIES):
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
        _PLANS_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = _PLANS_DIR / f"PLAN_{timestamp}.md"
        path.write_text(_render_markdown(plan), encoding="utf-8")
        return path
