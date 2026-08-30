"""结构化验证器：根据修改文件类型制定验证计划并执行，返回带 kind 和 revision 的结果。"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

_DOC_EXTENSIONS = frozenset({".md", ".rst", ".txt", ".adoc"})
_DOC_NAMES = frozenset({"README.md", "AGENTS.md", "CHANGELOG.md", "LICENSE"})
_PYTEST_INDICATORS = frozenset({"pytest.ini", "pyproject.toml", "setup.cfg", "setup.py", "tox.ini"})


@dataclass
class VerificationCheck:
    command: str
    kind: str  # test / syntax / config / build


@dataclass
class VerificationPlan:
    requirement: str  # required / recommended / not_applicable / unavailable
    checks: list[VerificationCheck] = field(default_factory=list)
    reason: str = ""


@dataclass
class VerificationResult:
    revision: int
    status: str          # passed / failed / unavailable / skipped / not_applicable
    command: str | None
    summary: str
    exit_code: int | None
    kind: str            # test / syntax / config / build / not_applicable / unavailable


def _is_doc(path: str) -> bool:
    p = Path(path)
    return p.suffix in _DOC_EXTENSIONS or p.name in _DOC_NAMES


class Verifier:
    def plan(self, changed_files: list[str], cwd: Path) -> VerificationPlan:
        """根据修改文件和项目结构制定验证计划。"""
        if changed_files:
            non_doc = [f for f in changed_files if not _is_doc(f)]
            if not non_doc:
                return VerificationPlan("not_applicable", [], "仅文档修改，无需运行验证")

        # 检测 pytest 基础设施
        for indicator in _PYTEST_INDICATORS:
            if (cwd / indicator).exists():
                return VerificationPlan(
                    "required",
                    [VerificationCheck("pytest tests/", "test")],
                    f"检测到 {indicator}",
                )

        # 有 Python 文件但无 pytest → 语法检查（只对实际存在的文件）
        py_files = [
            f for f in (changed_files or [])
            if Path(f).suffix == ".py" and (cwd / f).exists()
        ]
        if py_files:
            targets = " ".join(py_files[:10])  # 最多 10 个文件
            return VerificationPlan(
                "recommended",
                [VerificationCheck(f"python -m compileall -q {targets}", "syntax")],
                "无测试基础设施，仅做语法检查",
            )

        return VerificationPlan("unavailable", [], "未找到可用的验证方式")

    def run(self, plan: VerificationPlan, revision: int) -> VerificationResult:
        """按计划执行验证，返回带 revision 的结构化结果。"""
        if plan.requirement == "not_applicable":
            return VerificationResult(revision, "not_applicable", None, plan.reason, None, "not_applicable")
        if plan.requirement == "unavailable" or not plan.checks:
            return VerificationResult(revision, "unavailable", None, plan.reason, None, "unavailable")

        check = plan.checks[0]
        try:
            proc = subprocess.run(
                check.command,
                shell=True,  # ponytail: shell=True，与现有 bash 工具保持一致
                capture_output=True,
                text=True,
                timeout=120,
                stdin=subprocess.DEVNULL,
            )
        except FileNotFoundError as e:
            return VerificationResult(revision, "unavailable", check.command, str(e), None, check.kind)
        except subprocess.TimeoutExpired:
            return VerificationResult(revision, "unavailable", check.command, "验证命令超时", None, check.kind)

        combined = (proc.stdout + proc.stderr)[-400:]
        status = "passed" if proc.returncode == 0 else "failed"
        return VerificationResult(revision, status, check.command, combined, proc.returncode, check.kind)
