"""Verifier 模块测试。"""
from __future__ import annotations
import pytest
from unittest.mock import patch, MagicMock
from agent.verification.verifier import Verifier, VerificationResult


def test_choose_command_python_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    v = Verifier()
    cmd = v.choose_command(["agent/foo.py"])
    assert cmd is not None
    assert "pytest" in cmd


def test_choose_command_no_test_infra(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = Verifier()
    cmd = v.choose_command(["README.md"])
    # 纯文档修改，无测试基础设施，应返回 None
    assert cmd is None


def test_choose_command_only_docs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    v = Verifier()
    cmd = v.choose_command(["docs/README.md", "AGENTS.md"])
    # 全是文档，跳过
    assert cmd is None


def test_run_success_returns_passed():
    v = Verifier()
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="5 passed", stderr="")
        result = v.run("pytest tests/")
    assert result.status == "passed"
    assert result.exit_code == 0
    assert "5 passed" in result.summary


def test_run_failure_returns_failed():
    v = Verifier()
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="FAILED test_foo")
        result = v.run("pytest tests/")
    assert result.status == "failed"
    assert result.exit_code == 1


def test_run_file_not_found_returns_unavailable():
    v = Verifier()
    with patch("subprocess.run", side_effect=FileNotFoundError("pytest not found")):
        result = v.run("pytest tests/")
    assert result.status == "unavailable"


def test_verification_result_dataclass():
    r = VerificationResult(status="passed", command="pytest", summary="ok", exit_code=0)
    assert r.status == "passed"
    assert r.command == "pytest"
