"""Verifier 模块测试。"""
from __future__ import annotations
import pytest
from unittest.mock import patch, MagicMock
from agent.verification.verifier import (
    Verifier, VerificationPlan, VerificationCheck, VerificationResult,
)


# ── Verifier.plan() ──────────────────────────────────────────────────────────

def test_plan_returns_not_applicable_for_doc_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = Verifier()
    plan = v.plan(["docs/README.md", "AGENTS.md"], tmp_path)
    assert plan.requirement == "not_applicable"
    assert plan.checks == []


def test_plan_detects_pytest_infra(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    v = Verifier()
    plan = v.plan(["agent/foo.py"], tmp_path)
    assert plan.requirement == "required"
    assert len(plan.checks) == 1
    assert plan.checks[0].kind == "test"
    assert "pytest" in plan.checks[0].command


def test_plan_detects_pyproject(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[tool.pytest]\n", encoding="utf-8")
    v = Verifier()
    plan = v.plan(["main.py"], tmp_path)
    assert plan.requirement == "required"
    assert plan.checks[0].kind == "test"


def test_plan_python_files_no_pytest_returns_syntax(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = Verifier()
    plan = v.plan(["agent/foo.py", "agent/bar.py"], tmp_path)
    assert plan.requirement == "recommended"
    assert plan.checks[0].kind == "syntax"
    assert "compileall" in plan.checks[0].command


def test_plan_no_files_no_infra_returns_unavailable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = Verifier()
    plan = v.plan([], tmp_path)
    assert plan.requirement == "unavailable"


def test_plan_only_doc_names_returns_not_applicable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    v = Verifier()
    # 全是文档名，即使有 pytest.ini 也跳过
    plan = v.plan(["README.md", "CHANGELOG.md"], tmp_path)
    assert plan.requirement == "not_applicable"


# ── Verifier.run() ───────────────────────────────────────────────────────────

def test_run_not_applicable_plan_returns_not_applicable():
    v = Verifier()
    plan = VerificationPlan("not_applicable", [], "仅文档")
    result = v.run(plan, revision=5)
    assert result.status == "not_applicable"
    assert result.revision == 5
    assert result.kind == "not_applicable"
    assert result.command is None


def test_run_unavailable_plan_returns_unavailable():
    v = Verifier()
    plan = VerificationPlan("unavailable", [], "无工具")
    result = v.run(plan, revision=3)
    assert result.status == "unavailable"
    assert result.revision == 3
    assert result.kind == "unavailable"


def test_run_success_returns_passed():
    v = Verifier()
    plan = VerificationPlan("required", [VerificationCheck("pytest tests/", "test")], "")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="5 passed", stderr="")
        result = v.run(plan, revision=2)
    assert result.status == "passed"
    assert result.exit_code == 0
    assert result.revision == 2
    assert result.kind == "test"
    assert "5 passed" in result.summary


def test_run_failure_returns_failed():
    v = Verifier()
    plan = VerificationPlan("required", [VerificationCheck("pytest tests/", "test")], "")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="FAILED test_foo")
        result = v.run(plan, revision=1)
    assert result.status == "failed"
    assert result.exit_code == 1
    assert result.kind == "test"


def test_run_file_not_found_returns_unavailable():
    v = Verifier()
    plan = VerificationPlan("required", [VerificationCheck("pytest tests/", "test")], "")
    with patch("subprocess.run", side_effect=FileNotFoundError("pytest not found")):
        result = v.run(plan, revision=0)
    assert result.status == "unavailable"
    assert result.revision == 0


def test_run_syntax_check_kind():
    v = Verifier()
    plan = VerificationPlan(
        "recommended",
        [VerificationCheck("python -m compileall -q foo.py", "syntax")],
        "",
    )
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        result = v.run(plan, revision=1)
    assert result.kind == "syntax"
    assert result.status == "passed"


# ── VerificationResult dataclass ─────────────────────────────────────────────

def test_verification_result_has_revision_and_kind():
    r = VerificationResult(
        revision=7,
        status="passed",
        command="pytest",
        summary="ok",
        exit_code=0,
        kind="test",
    )
    assert r.revision == 7
    assert r.kind == "test"
    assert r.status == "passed"


# ── VerificationPlan / VerificationCheck dataclasses ────────────────────────

def test_verification_plan_dataclass():
    plan = VerificationPlan(
        "required",
        [VerificationCheck("pytest tests/", "test")],
        "has pytest.ini",
    )
    assert plan.requirement == "required"
    assert plan.checks[0].kind == "test"
    assert plan.reason == "has pytest.ini"
