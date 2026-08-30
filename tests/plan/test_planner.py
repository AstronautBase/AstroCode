"""Planner.generate() 基础测试（适配 Markdown 格式）。"""
from __future__ import annotations

import pytest
from pathlib import Path
from agent.plan.planner import Planner, parse_markdown_plan

VALID_MD = """# 任务：测试目标

## 步骤

- [ ] 第一步
- [ ] 第二步
"""


def _make_planner(responses):
    response_iter = iter(responses)

    class MockLLM:
        def chat(self, messages, tools=None):
            return next(response_iter)

    return Planner(MockLLM())


def test_generate_returns_plan_and_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([{"role": "assistant", "content": VALID_MD}])
    plan, path = planner.generate("测试任务", [])
    assert plan.goal == "测试目标"
    assert len(plan.steps) == 2
    assert isinstance(path, Path)


def test_retry_on_bad_markdown(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([
        {"role": "assistant", "content": "非法格式"},
        {"role": "assistant", "content": VALID_MD},
    ])
    plan, _ = planner.generate("测试任务", [])
    assert len(plan.steps) == 2


def test_raises_on_double_failure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([
        {"role": "assistant", "content": "## 步骤\n"},
        {"role": "assistant", "content": "## 步骤\n"},
    ])
    with pytest.raises(ValueError, match="计划生成失败"):
        planner.generate("测试任务", [])


def test_plan_steps_have_required_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([{"role": "assistant", "content": VALID_MD}])
    plan, _ = planner.generate("任务", [])
    for step in plan.steps:
        assert "id" in step
        assert "desc" in step
        assert "status" in step
