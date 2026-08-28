"""计划生成：调用一次 LLM，要求输出结构化 JSON 计划。"""

from __future__ import annotations

from dataclasses import dataclass, field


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


class Planner:
    def __init__(self, llm_client):
        self.llm = llm_client

    def generate(self, user_request: str, messages: list[dict]) -> Plan:
        """
        调用 LLM（不传 tools），要求返回 JSON 格式计划。
        LLM 返回非合法 JSON 时重试一次，仍失败则抛出 ValueError。
        """
        raise NotImplementedError  # T-12 实现
