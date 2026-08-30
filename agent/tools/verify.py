"""工具：验证当前修改的代码，自动选择合适的验证方式（pytest/语法检查等）。"""
from __future__ import annotations

from pathlib import Path

from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "verify_project",
    "description": (
        "验证当前修改的代码。自动根据项目结构选择验证方式（pytest、语法检查等）。"
        "修改代码后应调用此工具确认改动正确。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "description": "已修改的文件路径列表（可选；不提供时基于项目测试基础设施决策）",
            }
        },
        "required": [],
    },
}

_STATUS_ICON = {
    "passed": "✓",
    "failed": "✗",
    "not_applicable": "—",
    "unavailable": "？",
    "skipped": "—",
}


def handler(files: list[str] | None = None) -> ToolResult:
    from agent.verification.verifier import Verifier

    verifier = Verifier()
    cwd = Path(".")
    plan = verifier.plan(files or [], cwd)
    result = verifier.run(plan, 0)  # revision 由 working_memory.update() 注入

    metadata = {
        "kind": "verification",
        "revision": 0,           # working_memory.update() 用当前 current_revision 覆盖
        "status": result.status,
        "command": result.command,
        "verification_kind": result.kind,
        "summary": result.summary,
        "exit_code": result.exit_code,
    }

    icon = _STATUS_ICON.get(result.status, "?")
    cmd_str = f" `{result.command}`" if result.command else ""
    summary_str = f"\n{result.summary.strip()}" if result.summary and result.summary.strip() else ""
    output = f"[验证] {icon} {result.status}{cmd_str}{summary_str}"

    return ToolResult(status="ok", output=output, metadata=metadata)
