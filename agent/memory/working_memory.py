"""L2 工作记忆：事件日志 + 派生快照。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

_MAX_EVENTS: int = 50
_MAX_DISPLAY: int = 3  # prompt 中展示的最近决策/失败条数
_TEST_PATTERNS = frozenset({
    "pytest", "python -m pytest", "unittest",
    "npm test", "cargo test", "go test", "make test",
})


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_TEST_SCRIPT_KEYWORDS = frozenset({"test", "validate", "check", "verify", "spec"})


def _is_test_command(cmd: str) -> bool:
    if any(p in cmd for p in _TEST_PATTERNS):
        return True
    # python path/to/validate_or_test_script.py → 也视为测试命令
    import re
    m = re.search(r'python\S*\s+(\S+\.py)', cmd)
    if m:
        script_name = m.group(1).lower().replace("\\", "/").split("/")[-1]
        if any(k in script_name for k in _TEST_SCRIPT_KEYWORDS):
            return True
    return False


@dataclass
class WorkingEvent:
    seq: int
    timestamp: str
    type: str  # FILE_READ/FILE_CHANGED/CMD_EXECUTED/TEST_PASSED/TEST_FAILED/TOOL_FAILED/USER_APPROVED/USER_REJECTED
    data: dict


@dataclass
class WorkingMemory:
    current_goal: str = ""
    events: list[WorkingEvent] = field(default_factory=list)
    changed_files: list[str] = field(default_factory=list)   # persistent snapshot
    verification_status: str = "unknown"  # passed/failed/skipped/unavailable/unknown
    last_test: dict | None = None
    todo_items: list[dict] = field(default_factory=list)
    full_summary: str = ""
    _seq: int = field(default=0, repr=False)

    def _next_seq(self) -> int:
        seq = self._seq
        self._seq += 1
        return seq

    def emit(self, event_type: str, data: dict) -> None:
        """直接发布一个事件（跳过 update() 工具分发逻辑）。"""
        event = WorkingEvent(
            seq=self._next_seq(),
            timestamp=_utc_now(),
            type=event_type,
            data=data,
        )
        self.events.append(event)
        self._project_event(event)
        if len(self.events) > _MAX_EVENTS:
            self.events = self.events[-_MAX_EVENTS:]

    def _project_event(self, event: WorkingEvent) -> None:
        """根据单个事件更新快照字段。"""
        if event.type == "FILE_CHANGED":
            path = event.data.get("path", "")
            if path and path not in self.changed_files:
                self.changed_files.append(path)
        elif event.type == "TEST_PASSED":
            self.verification_status = "passed"
            self.last_test = {
                "status": "passed",
                "cmd": event.data.get("cmd", ""),
                "summary": event.data.get("summary", ""),
            }
        elif event.type == "TEST_FAILED":
            self.verification_status = "failed"
            self.last_test = {
                "status": "failed",
                "cmd": event.data.get("cmd", ""),
                "summary": event.data.get("summary", ""),
            }

    def update(self, tool_name: str, tool_args: dict, result) -> None:
        """工具调用完成后增量更新记忆；签名保持与旧版一致。"""
        if tool_name in ("write_file", "edit_file"):
            if result.status == "ok":
                path = str(tool_args.get("path", ""))[:120]
                self.emit("FILE_CHANGED", {"path": path})
            else:
                self.emit("TOOL_FAILED", {
                    "tool": tool_name,
                    "summary": str(result.error)[:120],
                })
        elif tool_name == "read_file":
            if result.status == "ok":
                self.emit("FILE_READ", {"path": str(tool_args.get("path", ""))[:120]})
            else:
                self.emit("TOOL_FAILED", {
                    "tool": tool_name,
                    "summary": str(result.error)[:120],
                })
        elif tool_name == "bash":
            cmd = str(tool_args.get("command", ""))[:120]
            if _is_test_command(cmd):
                if result.status == "ok":
                    summary = str(result.output)[-200:]
                    self.emit("TEST_PASSED", {"cmd": cmd, "summary": summary})
                else:
                    summary = (str(result.error) or str(result.output))[-200:]
                    self.emit("TEST_FAILED", {"cmd": cmd, "summary": summary})
            else:
                if result.status == "ok":
                    self.emit("CMD_EXECUTED", {
                        "cmd": cmd,
                        "exit_code": 0,
                    })
                else:
                    self.emit("TOOL_FAILED", {
                        "tool": "bash",
                        "summary": str(result.error)[:120],
                    })
        else:
            if result.status != "ok":
                self.emit("TOOL_FAILED", {
                    "tool": tool_name,
                    "summary": str(result.error)[:120],
                })

    # ── derived methods ────────────────────────────────────────────────────────

    def modified_files(self) -> list[str]:
        return list(self.changed_files)

    def recent_events(self, limit: int = 10) -> list[WorkingEvent]:
        return self.events[-limit:]

    def last_test_result(self) -> dict | None:
        return self.last_test

    def failed_attempts(self) -> list[WorkingEvent]:
        fails = [e for e in self.events if e.type in ("TEST_FAILED", "TOOL_FAILED")]
        return fails[-5:]

    def key_decisions(self) -> list[WorkingEvent]:
        decisions = [e for e in self.events if e.type in ("USER_APPROVED", "USER_REJECTED")]
        return decisions[-5:]

    # ── prompt rendering ───────────────────────────────────────────────────────

    def to_system_prompt_section(self) -> str:
        has_content = any([
            self.current_goal,
            self.events,
            self.changed_files,
            self.full_summary,
            self.todo_items,
        ])
        if not has_content:
            return ""

        lines: list[str] = ["## 工作记忆"]

        if self.current_goal:
            lines.append(f"当前目标：{self.current_goal}")

        if self.full_summary:
            lines.append(f"\n历史摘要：\n{self.full_summary}")

        if self.changed_files:
            lines.append("\n已修改文件：")
            for f in self.changed_files:
                lines.append(f"  - {f}")

        if self.last_test:
            st = self.last_test.get("status", "")
            cmd = self.last_test.get("cmd", "")
            summary = self.last_test.get("summary", "")
            icon = "✓" if st == "passed" else "✗"
            status_text = "通过" if st == "passed" else "失败"
            lines.append(f"\n测试状态：{icon} {cmd} — {status_text}（{summary[:80]}）")

        decisions = self.key_decisions()
        if decisions:
            lines.append(f"\n关键决策（最近 {_MAX_DISPLAY} 条）：")
            for e in decisions[-_MAX_DISPLAY:]:
                verdict = "[批准]" if e.type == "USER_APPROVED" else "[拒绝]"
                lines.append(f"  - {verdict} {e.data.get('action', '')}")

        fails = self.failed_attempts()
        if fails:
            lines.append(f"\n失败尝试（最近 {_MAX_DISPLAY} 条）：")
            for e in fails[-_MAX_DISPLAY:]:
                lines.append(f"  - {e.data.get('cmd', e.data.get('tool', ''))} — {e.data.get('summary', '')[:60]}")

        if self.todo_items:
            pending = [t for t in self.todo_items if not t.get("done")]
            if pending:
                lines.append("\n待办事项：")
                for t in pending[:10]:
                    lines.append(f"  ☐ {t.get('text', '')}")

        return "\n".join(lines)

    def completion_summary(self) -> str:
        """循环结束后附加在 TUI 输出的完成摘要；无改动时返回空字符串。"""
        if not self.changed_files:
            return ""
        lines = [
            "─── 完成摘要 " + "─" * 35,
            f"修改文件（{len(self.changed_files)} 个）：",
        ]
        for f in self.changed_files:
            lines.append(f"  • {f}")

        if self.last_test:
            st = self.last_test.get("status", "")
            cmd = self.last_test.get("cmd", "")
            summary = self.last_test.get("summary", "")
            icon = "✓" if st == "passed" else "✗"
            lines.append(f"\n测试结果：{icon} {cmd} — {summary[:100]}")
        else:
            # 有 CMD_EXECUTED 记录说明跑过命令，只是不是标准测试框架
            ran_cmds = [e for e in self.events if e.type == "CMD_EXECUTED"]
            if ran_cmds:
                lines.append("\n验证状态：已执行验证命令（未检测到标准测试框架输出）")
            else:
                lines.append("\n⚠ 尚未运行验证命令")

        lines.append("─" * 47)
        return "\n".join(lines)

    # ── serialization ──────────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "current_goal": self.current_goal,
            "events": [asdict(e) for e in self.events],
            "changed_files": self.changed_files,
            "verification_status": self.verification_status,
            "last_test": self.last_test,
            "todo_items": self.todo_items,
            "full_summary": self.full_summary,
        }

    @classmethod
    def from_dict(cls, data: dict) -> WorkingMemory:
        wm = cls(
            current_goal=data.get("current_goal", ""),
            changed_files=list(data.get("changed_files", [])),
            verification_status=data.get("verification_status", "unknown"),
            last_test=data.get("last_test"),
            todo_items=list(data.get("todo_items", [])),
            full_summary=data.get("full_summary", ""),
        )
        raw_events = data.get("events", [])
        if raw_events:
            # new format
            wm.events = [
                WorkingEvent(
                    seq=e.get("seq", i),
                    timestamp=e.get("timestamp", ""),
                    type=e.get("type", ""),
                    data=e.get("data", {}),
                )
                for i, e in enumerate(raw_events)
            ]
            wm._seq = max((e.seq for e in wm.events), default=-1) + 1
        # old format: completed_steps / failed_attempts — no crash, no-op conversion
        # (summary text is already loaded via full_summary above)
        return wm
