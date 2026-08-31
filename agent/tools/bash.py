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

# 后台启动模式——子进程会脱离 subprocess 控制直接向终端写输出，导致 TUI 乱码
_BG_PATTERNS = ("start /b", "start/b", " & ", "& disown", "nohup ")


def _is_interactive(command: str) -> bool:
    """检测是否是无参数的交互式命令（会启动 REPL）。"""
    token = command.strip().strip('"\'').split()[0] if command.strip() else ""
    parts = command.strip().split()
    return len(parts) == 1 and token in _INTERACTIVE_CMDS


def _bg_pattern(command: str) -> str | None:
    """若命令会把进程放到后台并直接写终端，返回命中的模式；否则返回 None。"""
    lower = command.lower()
    for pat in _BG_PATTERNS:
        if pat in lower:
            return pat
    return None


def handler(command: str, timeout: int = 30) -> ToolResult:
    # REPL 会等待输入，后台进程会绕过输出捕获并直接污染 TUI；两者都要在
    # 创建子进程之前拒绝。
    if _is_interactive(command):
        return ToolResult(
            status="error",
            output="",
            error=f"命令 '{command}' 会启动交互式 REPL，无法在 agent 环境中运行。请改用非交互式形式，例如 python -c '...' 或 python script.py",
        )

    pat = _bg_pattern(command)
    if pat is not None:
        return ToolResult(
            status="error",
            output="",
            error=(
                f"命令含有后台启动模式 '{pat.strip()}'，子进程会直接向终端写输出，"
                "导致 TUI 界面损坏。\n"
                "请改用前台运行并捕获输出，例如：\n"
                "  • 验证启动：python -m uvicorn main:app --port 8000 --timeout-graceful-shutdown 0 &> /dev/null\n"
                "  • Windows：python -m uvicorn main:app --port 8000 > NUL 2>&1\n"
                "  • 或者只检查语法/导入，不实际启动服务"
            ),
        )

    try:
        # 关闭 stdin 防止命令卡在读输入，timeout 则避免单次调用永久占住主循环。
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
        # 非零退出码仍携带 stderr 和 exit_code 返回，模型可以据此修正命令。
        status = "ok" if result.returncode == 0 else "error"
        return ToolResult(status=status, output=output)
    except subprocess.TimeoutExpired:
        return ToolResult(status="error", output="", error=f"命令超时（>{timeout}s）")
    except Exception as e:
        return ToolResult(status="error", output="", error=str(e))
