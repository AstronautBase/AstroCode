"""计划生成：调用一次 LLM，要求输出结构化 JSON 计划。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from agent.core.logger import get_logger

log = get_logger(__name__)

PLAN_SYSTEM = (
    "你是计划生成助手。用户提出任务后，你必须且只能返回如下 JSON，不包含任何其他内容：\n"
    '{"goal": "任务目标", "steps": [{"id": 1, "desc": "步骤描述", "status": "pending"}]}'
)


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
    MAX_RETRIES = 2

    def __init__(self, llm_client):
        self.llm = llm_client

    def _call_llm(self, messages: list[dict]) -> dict:
        """发起一次 LLM 调用，返回响应 dict。"""
        return self.llm.chat(messages, tools=None)

    def _parse_response(self, resp: dict) -> Plan:
        """将 LLM 响应解析为 Plan；解析失败抛 ValueError。"""
        try:
            data = json.loads(resp["content"])
            plan = Plan.from_dict(data)
            log.info("计划生成成功：%d 步", len(plan.steps))
            return plan
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            raise ValueError(f"计划 JSON 解析失败: {e}") from e

    def generate(self, user_request: str, messages: list[dict]) -> Plan:
        """
        调用 LLM（不传 tools），要求返回 JSON 格式计划。
        LLM 返回非合法 JSON 时重试一次，仍失败则抛出 ValueError。
        """
        msgs = [
            {"role": "system", "content": PLAN_SYSTEM},
            {"role": "user", "content": user_request},
        ]
        log.debug("生成计划：%s", user_request[:100])
        resp = self._call_llm(msgs)

        for attempt in range(self.MAX_RETRIES):
            try:
                return self._parse_response(resp)
            except ValueError as e:
                log.warning("计划 JSON 解析失败（第 %d 次）: %s", attempt + 1, e)
                if attempt < self.MAX_RETRIES - 1:
                    retry_msg = {
                        "role": "user",
                        "content": "请只返回 JSON，不要包含其他文字。格式：{\"goal\":\"...\",\"steps\":[{\"id\":1,\"desc\":\"...\",\"status\":\"pending\"}]}",
                    }
                    resp = self._call_llm(msgs + [resp, retry_msg])
                else:
                    raise ValueError(
                        "计划生成失败：LLM 未返回合法 JSON（两次尝试均失败）"
                    ) from e
        # 不应到达此处
        raise ValueError("计划生成失败")
