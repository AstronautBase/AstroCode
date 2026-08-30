"""结构化验证器：选择测试命令并运行，返回结构化结果。"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

_DOC_EXTENSIONS = frozenset({".md", ".rst", ".txt", ".adoc"})
_PYTEST_INDICATORS = {"pytest.ini", "pyproject.toml", "setup.cfg", "setup.py", "tox.ini"}


@dataclass
class VerificationResult:
    status: str           # passed / failed / skipped / unavailable
    command: str | None
    summary: str
    exit_code: int | None


class Verifier:
    def choose_command(self, changed_files: list[str]) -> str | None:
        """根据已修改文件和项目特征选择验证命令；无可用命令时返回 None。"""
        if not changed_files:
            return None

        # 全是文档修改 → 跳过
        non_doc = [
            f for f in changed_files
            if Path(f).suffix not in _DOC_EXTENSIONS
            and Path(f).name not in ("README.md", "AGENTS.md", "CHANGELOG.md")
        ]
        if not non_doc:
            return None

        # 检测项目测试基础设施
        cwd = Path(".")
        for indicator in _PYTEST_INDICATORS:
            if (cwd / indicator).exists():
                return "pytest tests/"

        # 无测试基础设施
        return None

    def run(self, command: str) -> VerificationResult:
        """运行验证命令，捕获输出，返回结构化结果。"""
        try:
            proc = subprocess.run(
                command,
                shell=True,  # ponytail: shell=True，已知风险，与现有 bash 工具保持一致
                capture_output=True,
                text=True,
                timeout=120,
            )
        except FileNotFoundError as e:
            return VerificationResult("unavailable", command, str(e), None)
        except subprocess.TimeoutExpired:
            return VerificationResult("unavailable", command, "验证命令超时", None)

        combined = (proc.stdout + proc.stderr)[-400:]
        if proc.returncode == 0:
            return VerificationResult("passed", command, combined, proc.returncode)
        return VerificationResult("failed", command, combined, proc.returncode)
