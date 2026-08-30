"""工具：执行 shell 命令，返回 stdout + stderr + exit_code。"""

import subprocess
from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "bash",
    "description": "执行 shell 命令。返回 stdout、stderr 和退出码。",
    "parameters": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "要执行的 shell 命令"},
            "timeout": {"type": "integer", "description": "超时秒数（默认 30）"},
        },
        "required": ["command"],
    },
}

# 纯交互式命令——无参数运行会启动 REPL，挂住终端
_INTERACTIVE_CMDS = frozenset({"python", "python3", "node", "irb", "iex", "bash", "sh", "zsh", "fish", "ipython"})


def _is_interactive(command: str) -> bool:
    """检测是否是无参数的交互式命令（会启动 REPL）。"""
    token = command.strip().strip('"\'').split()[0] if command.strip() else ""
    # 命令只有一个 token（无参数）且是已知交互式程序
    parts = command.strip().split()
    return len(parts) == 1 and token in _INTERACTIVE_CMDS


def handler(command: str, timeout: int = 30) -> ToolResult:
    if _is_interactive(command):
        return ToolResult(
            status="error",
            output="",
            error=f"命令 '{command}' 会启动交互式 REPL，无法在 agent 环境中运行。请改用非交互式形式，例如 python -c '...' 或 python script.py",
        )

    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,  # 切断 stdin，防止交互式程序挂起
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        parts = []
        if result.stdout:
            parts.append(result.stdout)
        if result.stderr:
            parts.append(f"[stderr]\n{result.stderr}")
        parts.append(f"[exit_code: {result.returncode}]")
        output = "\n".join(parts).strip()
        status = "ok" if result.returncode == 0 else "error"
        return ToolResult(status=status, output=output)
    except subprocess.TimeoutExpired:
        return ToolResult(status="error", output="", error=f"命令超时（>{timeout}s）")
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))
