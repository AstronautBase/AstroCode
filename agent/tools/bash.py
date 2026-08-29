"""工具：执行 shell 命令，返回 stdout + stderr + exit_code。"""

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


def handler(command: str, timeout: int = 30) -> ToolResult:
    import subprocess

    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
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
