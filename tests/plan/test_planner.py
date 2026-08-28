"""Planner.generate() 测试：mock LLM 注入预设响应验证计划生成和重试逻辑。"""

import json
import pytest
from agent.plan.planner import Plan, Planner


def _make_planner(responses: list[dict]) -> Planner:
    """创建 Planner，mock llm.chat() 按顺序返回预设响应。"""
    response_iter = iter(responses)

    class MockLLM:
        def chat(self, messages, tools=None):
            return next(response_iter)

    return Planner(MockLLM())


VALID_PLAN = {
    "goal": "测试目标",
    "steps": [
        {"id": 1, "desc": "第一步", "status": "pending"},
        {"id": 2, "desc": "第二步", "status": "pending"},
    ],
}


class TestPlanner:
    def test_generate_returns_plan(self):
        """mock LLM 返回合法 JSON，验证 Plan 解析正确。"""
        planner = _make_planner([
            {"role": "assistant", "content": json.dumps(VALID_PLAN, ensure_ascii=False)}
        ])
        plan = planner.generate("测试任务", [])
        assert isinstance(plan, Plan)
        assert plan.goal == "测试目标"
        assert len(plan.steps) == 2
        assert plan.steps[0]["desc"] == "第一步"

    def test_retry_on_bad_json(self):
        """第一次返回非 JSON，第二次返回合法 JSON，验证重试成功。"""
        planner = _make_planner([
            {"role": "assistant", "content": "这不是 JSON"},
            {"role": "assistant", "content": json.dumps(VALID_PLAN, ensure_ascii=False)},
        ])
        plan = planner.generate("测试任务", [])
        assert plan.goal == "测试目标"

    def test_raises_on_double_failure(self):
        """两次都返回非 JSON，验证抛出 ValueError。"""
        planner = _make_planner([
            {"role": "assistant", "content": "第一次非 JSON"},
            {"role": "assistant", "content": "第二次也非 JSON"},
        ])
        with pytest.raises(ValueError, match="计划生成失败"):
            planner.generate("测试任务", [])

    def test_plan_steps_have_required_fields(self):
        """验证生成的 Plan 步骤包含 id、desc、status 字段。"""
        planner = _make_planner([
            {"role": "assistant", "content": json.dumps(VALID_PLAN, ensure_ascii=False)}
        ])
        plan = planner.generate("任务", [])
        for step in plan.steps:
            assert "id" in step
            assert "desc" in step
            assert "status" in step
