"""L2 工作记忆：事件日志 + 派生快照。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

_MAX_EVENTS: int = 50
_MAX_DISPLAY: int = 3  # prompt 中展示的最近决策/失败条数


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class WorkingEvent:
    """不可变语义事件；快照字段由事件投影得到，便于压缩后保留事实。"""
    seq: int
    timestamp: str
    type: str  # FILE_READ/FILE_CHANGED/CMD_EXECUTED/VERIFIED/TOOL_FAILED/USER_APPROVED/USER_REJECTED
    data: dict


@dataclass
class WorkingMemory:
    """L2 工作记忆：事件日志记录过程，快照字段提供快速查询。"""
    current_goal: str = ""
    events: list[WorkingEvent] = field(default_factory=list)
    changed_files: list[str] = field(default_factory=list)   # persistent snapshot
    verification_status: str = "unknown"  # passed/failed/skipped/unavailable/unknown
    last_test: dict | None = None
    todo_items: list[dict] = field(default_factory=list)
    full_summary: str = ""
    current_revision: int = 0    # 每次文件变更自增
    verified_revision: int = -1  # 最近一次验证时的 revision；-1 = 从未验证
    _seq: int = field(default=0, repr=False)

    def _next_seq(self) -> int:
        seq = self._seq
        self._seq += 1
        return seq

    def emit(self, event_type: str, data: dict) -> None:
        """直接发布一个事件（跳过 update() 工具分发逻辑）。"""
        # 先写入事件，再投影到快照；即使旧事件被淘汰，累计的文件/验证状态
        # 仍保存在快照字段中。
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
        """根据单个事件更新可快速注入 prompt 的快照字段。"""
        if event.type == "FILE_CHANGED":
            path = event.data.get("path", "")
            if path and path not in self.changed_files:
                self.changed_files.append(path)
            self.current_revision += 1
        elif event.type == "VERIFIED":
            rev = event.data.get("revision", self.current_revision)
            status = event.data.get("status", "")
            self.verified_revision = rev
            self.verification_status = "skipped" if status == "not_applicable" else status
            self.last_test = {
                "status": status,
                "cmd": event.data.get("command") or "",
                "summary": event.data.get("summary", ""),
            }

    def update(self, tool_name: str, tool_args: dict, result) -> None:
        """工具调用完成后增量更新记忆；签名保持与旧版一致。"""
        # 工具层不依赖 memory；由这里按工具名称解释 ToolResult，保持两层解耦。
        error_text = str(
            getattr(result, "error", "") or getattr(result, "output", "")
        )[:120]
        if tool_name in ("write_file", "edit_file"):
            if result.status == "ok":
                path = str(tool_args.get("path", ""))[:120]
                self.emit("FILE_CHANGED", {"path": path})
            else:
                self.emit("TOOL_FAILED", {
                    "tool": tool_name,
                    "summary": error_text,
                })
        elif tool_name == "read_file":
            if result.status == "ok":
                self.emit("FILE_READ", {"path": str(tool_args.get("path", ""))[:120]})
            else:
                self.emit("TOOL_FAILED", {
                    "tool": tool_name,
                    "summary": error_text,
                })
        elif tool_name == "bash":
            cmd = str(tool_args.get("command", ""))[:120]
            if result.status == "ok":
                self.emit("CMD_EXECUTED", {"cmd": cmd, "exit_code": 0})
            else:
                self.emit("TOOL_FAILED", {
                    "tool": "bash",
                    "summary": error_text,
                })
        elif tool_name == "verify_project":
            meta = getattr(result, "metadata", {})
            if isinstance(meta, dict) and meta.get("kind") == "verification":
                # 注入当前 revision（工具本身不知道 revision）
                self.emit("VERIFIED", {**meta, "revision": self.current_revision})
            elif result.status != "ok":
                self.emit("TOOL_FAILED", {
                    "tool": tool_name,
                    "summary": error_text,
                })
        else:
            if result.status != "ok":
                self.emit("TOOL_FAILED", {
                    "tool": tool_name,
                    "summary": error_text,
                })

    # ── derived methods ────────────────────────────────────────────────────────

    def modified_files(self) -> list[str]:
        return list(self.changed_files)

    def recent_events(self, limit: int = 10) -> list[WorkingEvent]:
        return self.events[-limit:]

    def last_test_result(self) -> dict | None:
        return self.last_test

    def failed_attempts(self) -> list[WorkingEvent]:
        fails = [
            e for e in self.events
            if e.type == "TOOL_FAILED"
            or (e.type == "VERIFIED" and e.data.get("status") == "failed")
        ]
        return fails[-5:]

    def key_decisions(self) -> list[WorkingEvent]:
        decisions = [e for e in self.events if e.type in ("USER_APPROVED", "USER_REJECTED")]
        return decisions[-5:]

    # ── prompt rendering ───────────────────────────────────────────────────────

    def to_system_prompt_section(self) -> str:
        """将 L2 状态压缩成模型可读的工作记忆片段。"""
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
            lines.append(f"\n验证状态：{icon} {cmd} — {status_text}（{summary[:80]}）")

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
            lines.append(f"\n验证结果：{icon} {cmd} — {summary[:100]}")
        else:
            ran_cmds = [e for e in self.events if e.type == "CMD_EXECUTED"]
            if ran_cmds:
                lines.append("\n验证状态：已执行命令（未进行结构化验证）")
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
            "current_revision": self.current_revision,
            "verified_revision": self.verified_revision,
        }

    @classmethod
    def from_dict(cls, data: dict) -> WorkingMemory:
        # 读取时保留旧 Session 字段的默认行为，使事件模型升级不破坏历史会话。
        current_revision = data.get("current_revision", 0)
        # 向后兼容：旧格式无 verified_revision，根据 verification_status 估算
        _default_verified = (
            current_revision
            if data.get("verification_status") in ("passed", "skipped")
            else -1
        )
        wm = cls(
            current_goal=data.get("current_goal", ""),
            changed_files=list(data.get("changed_files", [])),
            verification_status=data.get("verification_status", "unknown"),
            last_test=data.get("last_test"),
            todo_items=list(data.get("todo_items", [])),
            full_summary=data.get("full_summary", ""),
            current_revision=current_revision,
            verified_revision=data.get("verified_revision", _default_verified),
        )
        raw_events = data.get("events", [])
        if raw_events:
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
        # 旧格式 completed_steps/failed_attempts — 无异常，不做转换
        return wm

    def reset_for_task(self, goal: str) -> None:
        """重置任务级字段；保留跨任务状态（full_summary、todo_items）。"""
        self.current_goal = goal
        self.changed_files = []
        self.current_revision = 0
        self.verified_revision = -1
        self.verification_status = "unknown"
        self.last_test = None
