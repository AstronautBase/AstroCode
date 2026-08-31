"""Plan Markdown 生成、解析和文件写入测试。"""
from __future__ import annotations

import pytest
from pathlib import Path
from agent.plan.planner import Plan, Planner, parse_markdown_plan


VALID_MD = """# 任务：添加错误处理

## 步骤

- [ ] 阅读 src/parser.py 了解现有结构
- [ ] 为 parse() 函数添加 ValueError 处理
- [ ] 在 tests/test_parser.py 添加错误处理测试
- [ ] 运行 `pytest tests/` 验证修改

## 背景

为 parser 添加健壮的错误处理。
"""


def test_parse_markdown_plan_returns_plan():
    plan = parse_markdown_plan(VALID_MD)
    assert isinstance(plan, Plan)
    assert "添加错误处理" in plan.goal
    assert len(plan.steps) == 4
    assert "健壮的错误处理" in plan.analysis


def test_parse_markdown_all_steps_pending():
    plan = parse_markdown_plan(VALID_MD)
    assert all(s["status"] == "pending" for s in plan.steps)


def test_parse_markdown_steps_have_ids():
    plan = parse_markdown_plan(VALID_MD)
    for i, step in enumerate(plan.steps):
        assert "id" in step
        assert step["id"] == i + 1


def test_parse_markdown_steps_have_desc():
    plan = parse_markdown_plan(VALID_MD)
    assert plan.steps[0]["desc"] == "阅读 src/parser.py 了解现有结构"


def test_parse_markdown_ignores_done_checkbox():
    md = "# 任务：测试\n\n## 步骤\n\n- [x] 已完成步骤\n- [ ] 未完成步骤\n"
    plan = parse_markdown_plan(md)
    # 重新解析时全部 pending（用于重载已编辑文件）
    assert len(plan.steps) == 2


def test_parse_markdown_raises_on_empty_steps():
    md = "# 任务：空\n\n## 步骤\n\n"
    with pytest.raises(ValueError, match="步骤"):
        parse_markdown_plan(md)


def test_parse_markdown_raises_on_no_goal():
    md = "## 步骤\n\n- [ ] 只有步骤没有标题\n"
    with pytest.raises(ValueError, match="标题"):
        parse_markdown_plan(md)


def _make_planner_md(responses: list[dict]) -> Planner:
    response_iter = iter(responses)

    class MockLLM:
        def chat(self, messages, tools=None):
            return next(response_iter)

    return Planner(MockLLM())


def test_planner_generate_returns_plan_and_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": VALID_MD}
    ])
    plan, path = planner.generate("添加错误处理", [])
    assert isinstance(plan, Plan)
    assert isinstance(path, Path)
    assert path.exists()
    assert path.suffix == ".md"
    assert "健壮的错误处理" in path.read_text(encoding="utf-8")


def test_planner_generate_writes_to_docs_plans(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": VALID_MD}
    ])
    _, path = planner.generate("测试任务", [])
    assert "plans" in str(path)


def test_planner_generate_creates_directory_if_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": VALID_MD}
    ])
    _, path = planner.generate("测试任务", [])
    assert path.parent.exists()


def test_planner_retry_on_bad_markdown(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": "这不是合法的计划格式"},
        {"role": "assistant", "content": VALID_MD},
    ])
    plan, _ = planner.generate("测试任务", [])
    assert len(plan.steps) == 4


def test_planner_raises_on_double_failure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": "## 步骤\n\n"},  # no goal
        {"role": "assistant", "content": "## 步骤\n\n"},  # still no goal
    ])
    with pytest.raises(ValueError, match="计划生成失败"):
        planner.generate("测试任务", [])
