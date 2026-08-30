# AstroCode 再设计实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 升级 AstroCode 为有状态感知的 coding agent——WorkingMemory 事件模型、Markdown 计划驱动、结构化验证闭环、ask 模式 diff 预览

**Architecture:** WorkingMemory 从平面字段列表改为事件日志加派生快照；ToolExecutor 通过 on_decision 回调发布用户决策事件，与 WorkingMemory 解耦；Planner 输出 Markdown 文件而非临时 JSON，PlanTracker 成为 Markdown 的权威写回方；新增 Verifier 模块在循环结束时检查是否有未验证的文件变更；SubagentRunner 建立本地 todo_store 替换父级共享引用。

**Tech Stack:** Python 3.10+, difflib (stdlib), dataclasses, pathlib, pytest

**Spec:** docs/superpowers/specs/2026-08-30-astrocode-redesign.md

## Global Constraints

- Python 3.10+, `from __future__ import annotations` 位于每个文件顶部
- 所有公开函数和方法必须有完整类型注解
- 工具错误不向上抛，返回 `ToolResult(status="error", error=...)`
- 测试用 `tmp_path` 隔离文件操作；凡涉及当前目录的测试须 `monkeypatch.chdir(tmp_path)` + 相对路径
- 不引入新第三方依赖（difflib 是标准库）
- 177 个现有测试全部必须继续通过，不得减少
- 每个 Task 以 `pytest` 全绿作为完成条件，再 git commit
- `_MAX_EVENTS = 50`（WorkingMemory 事件上限）

---

### Task 1: WorkingMemory 事件模型核心重写

**Files:**
- Modify: `agent/memory/working_memory.py`（全部重写）
- Modify: `tests/memory/test_working_memory.py`（替换为新测试）
- Modify: `tests/memory/test_compressor.py`（适配新字段）

**Interfaces:**
- Produces:
  - `WorkingEvent(seq, timestamp, type, data)` dataclass
  - `WorkingMemory.emit(event_type: str, data: dict) -> None`
  - `WorkingMemory.update(tool_name: str, tool_args: dict, result: ToolResult) -> None`（签名不变）
  - `WorkingMemory.modified_files() -> list[str]`
  - `WorkingMemory.recent_events(limit: int = 10) -> list[WorkingEvent]`
  - `WorkingMemory.last_test_result() -> dict | None`
  - `WorkingMemory.failed_attempts() -> list[WorkingEvent]`（返回类型从 `list[str]` 改为 `list[WorkingEvent]`）
  - `WorkingMemory.key_decisions() -> list[WorkingEvent]`（同上）
  - `WorkingMemory.to_system_prompt_section() -> str`（输出格式更新）
  - `WorkingMemory.to_dict() -> dict`
  - `WorkingMemory.from_dict(data: dict) -> WorkingMemory`（类方法，含旧格式兼容）
  - `WorkingMemory.completion_summary() -> str`

**Consumes:** 无上游 Task 依赖

- [ ] **Step 1: 写新 WorkingMemory 测试（先全部失败）**

在 `tests/memory/test_working_memory.py` 中替换旧测试，写入以下测试（旧的 `test_update_*` 和 `test_to_system_prompt_*` 测试会因字段消失而失败）：

```python
"""WorkingMemory 事件模型测试。"""
from __future__ import annotations
import pytest
from unittest.mock import MagicMock
from agent.memory.working_memory import WorkingMemory, WorkingEvent, _MAX_EVENTS


def _ok(output: str = "ok") -> MagicMock:
    r = MagicMock(); r.status = "ok"; r.output = output; r.error = ""; return r

def _err(error: str = "fail") -> MagicMock:
    r = MagicMock(); r.status = "error"; r.output = ""; r.error = error; return r


# ── emit / update ─────────────────────────────────────────────────────────────

def test_emit_appends_event():
    wm = WorkingMemory()
    wm.emit("FILE_READ", {"path": "foo.py"})
    assert len(wm.events) == 1
    assert wm.events[0].type == "FILE_READ"

def test_emit_assigns_incrementing_seq():
    wm = WorkingMemory()
    wm.emit("FILE_READ", {"path": "a.py"})
    wm.emit("FILE_READ", {"path": "b.py"})
    assert wm.events[0].seq == 0
    assert wm.events[1].seq == 1

def test_emit_respects_max_events():
    wm = WorkingMemory()
    for i in range(_MAX_EVENTS + 5):
        wm.emit("FILE_READ", {"path": f"f{i}.py"})
    assert len(wm.events) == _MAX_EVENTS

def test_update_write_file_emits_file_changed():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    assert any(e.type == "FILE_CHANGED" for e in wm.events)

def test_update_read_file_emits_file_read():
    wm = WorkingMemory()
    wm.update("read_file", {"path": "a.py"}, _ok())
    assert any(e.type == "FILE_READ" for e in wm.events)

def test_update_edit_file_emits_file_changed():
    wm = WorkingMemory()
    wm.update("edit_file", {"path": "a.py"}, _ok())
    assert any(e.type == "FILE_CHANGED" for e in wm.events)

def test_update_bash_test_pass_emits_test_passed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("1 passed"))
    assert any(e.type == "TEST_PASSED" for e in wm.events)

def test_update_bash_test_fail_emits_test_failed():
    wm = WorkingMemory()
    r = _err("1 failed"); r.status = "error"
    wm.update("bash", {"command": "pytest tests/"}, r)
    assert any(e.type == "TEST_FAILED" for e in wm.events)

def test_update_bash_non_test_emits_cmd_executed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "ls -la"}, _ok())
    assert any(e.type == "CMD_EXECUTED" for e in wm.events)

def test_update_tool_error_emits_tool_failed():
    wm = WorkingMemory()
    wm.update("read_file", {"path": "missing.txt"}, _err("not found"))
    assert any(e.type == "TOOL_FAILED" for e in wm.events)

def test_update_test_error_emits_test_failed_not_tool_failed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _err("1 failed"))
    types = {e.type for e in wm.events}
    assert "TEST_FAILED" in types
    assert "TOOL_FAILED" not in types


# ── snapshot projections ───────────────────────────────────────────────────────

def test_changed_files_updated_on_file_changed():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    assert "a.py" in wm.changed_files

def test_changed_files_not_duplicated():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    wm.update("write_file", {"path": "a.py"}, _ok())
    assert wm.changed_files.count("a.py") == 1

def test_changed_files_survive_event_eviction():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "important.py"}, _ok())
    for i in range(_MAX_EVENTS + 5):
        wm.update("bash", {"command": f"ls {i}"}, _ok())
    assert "important.py" in wm.changed_files

def test_verification_status_updated_on_test_passed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("3 passed"))
    assert wm.verification_status == "passed"

def test_verification_status_updated_on_test_failed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _err("2 failed"))
    assert wm.verification_status == "failed"

def test_last_test_set_on_test_result():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("5 passed"))
    assert wm.last_test is not None
    assert wm.last_test.get("cmd") == "pytest tests/"

def test_last_test_survives_event_eviction():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("5 passed"))
    for i in range(_MAX_EVENTS + 5):
        wm.update("bash", {"command": f"ls {i}"}, _ok())
    assert wm.last_test is not None


# ── derived methods ────────────────────────────────────────────────────────────

def test_modified_files_returns_changed_files_copy():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "x.py"}, _ok())
    assert wm.modified_files() == ["x.py"]

def test_recent_events_returns_last_n():
    wm = WorkingMemory()
    for i in range(15):
        wm.emit("FILE_READ", {"path": f"f{i}.py"})
    recent = wm.recent_events(5)
    assert len(recent) == 5
    assert recent[-1].data["path"] == "f14.py"

def test_failed_attempts_returns_test_and_tool_failed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest"}, _err("fail"))
    wm.update("read_file", {"path": "x.py"}, _err("not found"))
    fails = wm.failed_attempts()
    assert len(fails) == 2
    assert all(e.type in ("TEST_FAILED", "TOOL_FAILED") for e in fails)

def test_key_decisions_returns_user_events():
    wm = WorkingMemory()
    wm.emit("USER_APPROVED", {"action": "edit_file", "scope": "a.py"})
    wm.emit("USER_REJECTED", {"action": "bash", "scope": "rm"})
    decisions = wm.key_decisions()
    assert len(decisions) == 2


# ── to_system_prompt_section ───────────────────────────────────────────────────

def test_to_system_prompt_empty_returns_empty_string():
    wm = WorkingMemory()
    assert wm.to_system_prompt_section() == ""

def test_to_system_prompt_includes_goal():
    wm = WorkingMemory()
    wm.current_goal = "修复登录"
    assert "修复登录" in wm.to_system_prompt_section()

def test_to_system_prompt_includes_changed_files():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "auth.py"}, _ok())
    section = wm.to_system_prompt_section()
    assert "auth.py" in section

def test_to_system_prompt_includes_test_status_passed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _ok("7 passed"))
    section = wm.to_system_prompt_section()
    assert "通过" in section or "passed" in section.lower() or "✓" in section

def test_to_system_prompt_includes_test_status_failed():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/"}, _err("2 failed"))
    section = wm.to_system_prompt_section()
    assert "失败" in section or "failed" in section.lower() or "✗" in section

def test_to_system_prompt_includes_key_decisions():
    wm = WorkingMemory()
    wm.emit("USER_APPROVED", {"action": "edit_file(auth.py)", "scope": "auth.py"})
    section = wm.to_system_prompt_section()
    assert "批准" in section or "edit_file" in section

def test_to_system_prompt_includes_failed_attempts():
    wm = WorkingMemory()
    wm.update("bash", {"command": "pytest tests/test_auth.py"}, _err("AssertionError"))
    section = wm.to_system_prompt_section()
    assert "pytest" in section or "AssertionError" in section


# ── serialization ──────────────────────────────────────────────────────────────

def test_to_dict_contains_events():
    wm = WorkingMemory()
    wm.emit("FILE_READ", {"path": "a.py"})
    d = wm.to_dict()
    assert "events" in d
    assert len(d["events"]) == 1

def test_from_dict_new_format_roundtrip():
    wm = WorkingMemory()
    wm.current_goal = "目标"
    wm.update("write_file", {"path": "a.py"}, _ok())
    d = wm.to_dict()
    restored = WorkingMemory.from_dict(d)
    assert restored.current_goal == "目标"
    assert "a.py" in restored.changed_files
    assert len(restored.events) == 1

def test_from_dict_old_format_compat():
    """旧格式 completed_steps/failed_attempts 字段能无异常加载，不丢失 current_goal。"""
    old_data = {
        "current_goal": "旧目标",
        "completed_steps": ["write_file(a.py)"],
        "key_decisions": [],
        "failed_attempts": ["bash: fail"],
        "todo_items": [],
        "full_summary": "摘要",
    }
    restored = WorkingMemory.from_dict(old_data)
    assert restored.current_goal == "旧目标"
    assert restored.full_summary == "摘要"

def test_from_dict_missing_fields_uses_defaults():
    restored = WorkingMemory.from_dict({})
    assert restored.current_goal == ""
    assert restored.events == []
    assert restored.changed_files == []


# ── completion_summary ─────────────────────────────────────────────────────────

def test_completion_summary_empty_when_no_changes():
    wm = WorkingMemory()
    assert wm.completion_summary() == ""

def test_completion_summary_lists_changed_files():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    summary = wm.completion_summary()
    assert "a.py" in summary

def test_completion_summary_shows_test_passed():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    wm.update("bash", {"command": "pytest tests/"}, _ok("3 passed"))
    summary = wm.completion_summary()
    assert "通过" in summary or "passed" in summary.lower() or "✓" in summary

def test_completion_summary_warns_no_tests_run():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    summary = wm.completion_summary()
    assert "⚠" in summary or "未运行" in summary or "尚未" in summary
```

- [ ] **Step 2: 运行测试，确认全部失败**

```bash
pytest tests/memory/test_working_memory.py -v 2>&1 | head -40
```

预期：大量 FAILED（`WorkingEvent` 不存在，`_MAX_EVENTS` 不存在，`WorkingMemory` 无 `emit`/`from_dict`/`completion_summary` 等）

- [ ] **Step 3: 实现 working_memory.py 新版本**

将 `agent/memory/working_memory.py` 完整替换为：

```python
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


def _is_test_command(cmd: str) -> bool:
    return any(p in cmd for p in _TEST_PATTERNS)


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
            lines.append("\n⚠ 尚未运行测试")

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
    def from_dict(cls, data: dict) -> "WorkingMemory":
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
```

- [ ] **Step 4: 修复 test_compressor.py 对旧字段的引用**

`test_compressor.py` 在 `test_compress_preserves_existing_working_memory_fields` 中引用了 `wm.completed_steps`。将该测试改为使用 `wm.current_goal` 和 `wm.full_summary`（这两个字段在新版 WorkingMemory 中仍存在）：

```python
def test_compress_preserves_existing_working_memory_fields():
    """压缩后 working_memory 的 current_goal 等字段应保留。"""
    msgs = make_messages(15)
    wm = WorkingMemory()
    wm.current_goal = "my goal"
    llm = make_llm("new summary")
    _, updated_wm = compress(msgs, wm, llm)
    assert updated_wm.current_goal == "my goal"
```

同时删除 `test_load_working_memory_roundtrip` 中对 `completed_steps` 的引用。在 `tests/memory/test_session.py` 中找到该测试并更新为检查 `changed_files` 和 `full_summary`：

```python
def test_load_working_memory_roundtrip(store):
    session = make_session()
    session.working_memory.full_summary = "摘要内容"
    store.save(session)
    loaded = store.load(session.id)
    assert loaded.working_memory.full_summary == "摘要内容"
```

- [ ] **Step 5: 运行全部测试确认绿灯**

```bash
pytest tests/memory/ -v
```

预期：所有 memory 测试通过。然后：

```bash
pytest -v 2>&1 | tail -20
```

预期：总通过数 >= 177（旧 177 – 删掉的旧测试 + 新增测试）

- [ ] **Step 6: Commit**

```bash
git add agent/memory/working_memory.py tests/memory/test_working_memory.py tests/memory/test_compressor.py tests/memory/test_session.py
git commit -m "feat(memory): replace WorkingMemory list fields with event log + derived snapshots"
```

---

### Task 2: Session 兼容层 + SessionStore._parse 适配

**Files:**
- Modify: `agent/memory/session.py`（`_parse` 适配 + `plan_path` 字段）
- Modify: `tests/memory/test_session.py`（新增 from_dict 兼容测试）

**Interfaces:**
- Consumes: `WorkingMemory.from_dict(data: dict) -> WorkingMemory`（Task 1）
- Produces:
  - `Session.plan_path: str | None`（新字段）
  - `SessionStore._parse` 正确调用 `WorkingMemory.from_dict()`

- [ ] **Step 1: 写新 Session 测试**

追加到 `tests/memory/test_session.py`：

```python
def test_save_load_working_memory_events_roundtrip(store):
    """新格式 working_memory.events 可序列化往返。"""
    from agent.memory.working_memory import WorkingEvent
    session = make_session()
    session.working_memory.emit("FILE_CHANGED", {"path": "foo.py"})
    store.save(session)
    loaded = store.load(session.id)
    assert len(loaded.working_memory.events) == 1
    assert loaded.working_memory.events[0].type == "FILE_CHANGED"
    assert "foo.py" in loaded.working_memory.changed_files


def test_session_has_plan_path_field():
    from agent.memory.session import Session
    s = Session()
    assert s.plan_path is None  # default


def test_save_load_plan_path(store):
    session = make_session()
    session.plan_path = "docs/plans/PLAN_20260830_120000.md"
    store.save(session)
    loaded = store.load(session.id)
    assert loaded.plan_path == "docs/plans/PLAN_20260830_120000.md"


def test_load_old_session_without_plan_path(store, tmp_path):
    """旧 JSON 中无 plan_path 字段时，加载后 plan_path 为 None。"""
    import json
    from pathlib import Path
    old_data = {
        "id": "sess_test_001",
        "name": "old",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
        "mode": "auto",
        "messages": [],
        "working_memory": {
            "current_goal": "",
            "completed_steps": [],
            "key_decisions": [],
            "failed_attempts": [],
            "todo_items": [],
            "full_summary": "",
        },
        "plan": None,
        "trusted_commands": [],
        "todo_items": [],
    }
    (store.dir / "sess_test_001.json").write_text(
        json.dumps(old_data), encoding="utf-8"
    )
    loaded = store.load("sess_test_001")
    assert loaded.plan_path is None
    assert loaded.working_memory.current_goal == ""
```

- [ ] **Step 2: 运行测试，确认失败**

```bash
pytest tests/memory/test_session.py -v 2>&1 | tail -20
```

预期：`test_save_load_working_memory_events_roundtrip`、`test_session_has_plan_path_field`、`test_save_load_plan_path` 失败（`Session` 无 `plan_path`，`_parse` 未调用 `WorkingMemory.from_dict`）

- [ ] **Step 3: 更新 session.py**

在 `Session` dataclass 中增加 `plan_path: str | None = None`。

在 `SessionStore.save()` 的 `data` 字典中添加 `"plan_path": session.plan_path`。

将 `SessionStore._parse()` 中构建 `WorkingMemory` 的行从：
```python
session.working_memory = WorkingMemory(**{k: v for k, v in wm_data.items() if k in WorkingMemory.__dataclass_fields__})
```
改为：
```python
session.working_memory = WorkingMemory.from_dict(wm_data)
```

（`from_dict` 在 Task 1 中已实现，处理新旧两种格式。）

- [ ] **Step 4: 运行全部测试**

```bash
pytest tests/memory/ -v 2>&1 | tail -10
pytest -v 2>&1 | tail -5
```

预期：全绿

- [ ] **Step 5: Commit**

```bash
git add agent/memory/session.py tests/memory/test_session.py
git commit -m "feat(session): add plan_path field; use WorkingMemory.from_dict for backward compat"
```

---

### Task 3: FileChangePreview 模块 + ToolExecutor on_decision 回调

**Files:**
- Create: `agent/tools/file_change_preview.py`
- Modify: `agent/tools/executor.py`（`on_decision` 参数 + 预览集成）
- Create: `tests/tools/test_file_change_preview.py`
- Modify: `tests/tools/test_executor.py`（on_decision 回调测试）

**Interfaces:**
- Consumes: 无上游 Task 依赖（纯 stdlib）
- Produces:
  - `FileChangePreview.for_edit(path: str, old_string: str, new_string: str) -> PreviewResult`
  - `FileChangePreview.for_write(path: str, new_content: str) -> PreviewResult`
  - `PreviewResult(diff_text: str, total_lines: int, truncated: bool, status: str)` dataclass（`status`: `"ok"/"new_file"/"binary"/"encoding_error"/"not_found"`）
  - `ToolExecutor.__init__(state, registry, on_decision=None)` 新增可选参数
  - `on_decision: Callable[[str, str, str], None] | None`（verdict, action_summary, scope）

- [ ] **Step 1: 写 FileChangePreview 测试**

```python
"""FileChangePreview 测试。"""
from __future__ import annotations
import pytest
from pathlib import Path
from agent.tools.file_change_preview import FileChangePreview, PreviewResult


def test_for_edit_returns_diff(tmp_path):
    p = tmp_path / "a.py"
    p.write_text("line1\nline2\nline3\n", encoding="utf-8")
    result = FileChangePreview.for_edit(str(p), "line2", "LINE2")
    assert result.status == "ok"
    assert "-line2" in result.diff_text
    assert "+LINE2" in result.diff_text


def test_for_edit_nonexistent_file(tmp_path):
    p = tmp_path / "missing.py"
    result = FileChangePreview.for_edit(str(p), "x", "y")
    assert result.status == "not_found"
    assert result.diff_text == ""


def test_for_write_existing_file_shows_diff(tmp_path):
    p = tmp_path / "b.py"
    p.write_text("old\n", encoding="utf-8")
    result = FileChangePreview.for_write(str(p), "new\n")
    assert result.status == "ok"
    assert "-old" in result.diff_text
    assert "+new" in result.diff_text


def test_for_write_new_file(tmp_path):
    p = tmp_path / "new.py"
    result = FileChangePreview.for_write(str(p), "line1\nline2\n")
    assert result.status == "new_file"
    assert "2" in result.diff_text  # 行数


def test_diff_truncated_at_20_lines(tmp_path):
    """超过 20 行差异时截断并标注。"""
    old = "".join(f"old{i}\n" for i in range(30))
    new = "".join(f"new{i}\n" for i in range(30))
    p = tmp_path / "big.py"
    p.write_text(old, encoding="utf-8")
    result = FileChangePreview.for_write(str(p), new)
    assert result.truncated
    assert "仅显示前" in result.diff_text or "showing" in result.diff_text.lower()


def test_binary_file_returns_binary_status(tmp_path):
    p = tmp_path / "img.bin"
    p.write_bytes(b"\x00\x01\x02\xff\xfe")
    result = FileChangePreview.for_write(str(p), "text")
    assert result.status == "binary"
```

- [ ] **Step 2: 运行测试，确认失败**

```bash
pytest tests/tools/test_file_change_preview.py -v
```

预期：`ModuleNotFoundError: agent.tools.file_change_preview`

- [ ] **Step 3: 实现 FileChangePreview**

创建 `agent/tools/file_change_preview.py`：

```python
"""ask 模式 diff 预览：计算完整文件级 unified diff。"""
from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path

_MAX_DIFF_LINES = 20
_CONTEXT_LINES = 2


@dataclass
class PreviewResult:
    diff_text: str
    total_lines: int      # 总变更行数（差异行，不含上下文）
    truncated: bool
    status: str           # ok / new_file / binary / encoding_error / not_found


class FileChangePreview:
    @staticmethod
    def for_edit(path: str, old_string: str, new_string: str) -> PreviewResult:
        """计算 edit_file 操作的 diff：替换 old_string → new_string 后全文对比。"""
        p = Path(path)
        if not p.exists():
            return PreviewResult("", 0, False, "not_found")
        try:
            old_content = p.read_text(encoding="utf-8", errors="strict")
        except UnicodeDecodeError:
            return PreviewResult("", 0, False, "binary")
        except OSError:
            return PreviewResult("", 0, False, "not_found")
        new_content = old_content.replace(old_string, new_string, 1)
        return _make_diff(old_content, new_content)

    @staticmethod
    def for_write(path: str, new_content: str) -> PreviewResult:
        """计算 write_file 操作的 diff；新文件时返回行数说明。"""
        p = Path(path)
        if not p.exists():
            line_count = new_content.count("\n") + (1 if new_content and not new_content.endswith("\n") else 0)
            return PreviewResult(
                f"[新建文件，共 {line_count} 行]",
                line_count,
                False,
                "new_file",
            )
        try:
            old_content = p.read_text(encoding="utf-8", errors="strict")
        except UnicodeDecodeError:
            return PreviewResult("", 0, False, "binary")
        except OSError:
            return PreviewResult("", 0, False, "not_found")
        return _make_diff(old_content, new_content)


def _make_diff(old_content: str, new_content: str) -> PreviewResult:
    diff_lines = list(difflib.unified_diff(
        old_content.splitlines(keepends=True),
        new_content.splitlines(keepends=True),
        fromfile="before",
        tofile="after",
        n=_CONTEXT_LINES,
    ))
    change_lines = [l for l in diff_lines if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    total = len(change_lines)
    truncated = len(diff_lines) > _MAX_DIFF_LINES
    shown = diff_lines[:_MAX_DIFF_LINES]
    text = "".join(shown)
    if truncated:
        text += f"\n... 仅显示前 {_MAX_DIFF_LINES} 行，共 {total} 行变更"
    return PreviewResult(text, total, truncated, "ok")
```

- [ ] **Step 4: 运行 FileChangePreview 测试确认通过**

```bash
pytest tests/tools/test_file_change_preview.py -v
```

预期：全部通过

- [ ] **Step 5: 写 ToolExecutor on_decision 测试**

在 `tests/tools/test_executor.py` 末尾追加：

```python
class TestOnDecisionCallback:
    def test_on_decision_called_on_ask_approved(self):
        """ask 模式用户批准后，on_decision 以 'approved' 调用。"""
        from agent.tools.executor import ToolExecutor
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        decisions = []
        ex = ToolExecutor(state, registry, on_decision=lambda v, a, s: decisions.append(v))
        ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "y")
        assert "approved" in decisions

    def test_on_decision_called_on_ask_rejected(self):
        """ask 模式用户拒绝后，on_decision 以 'rejected' 调用。"""
        from agent.tools.executor import ToolExecutor
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        decisions = []
        ex = ToolExecutor(state, registry, on_decision=lambda v, a, s: decisions.append(v))
        ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "n")
        assert "rejected" in decisions

    def test_on_decision_called_on_bash_trusted(self):
        """危险 bash 命令选 'a' 后，on_decision 以 'trusted' 调用。"""
        from agent.tools.executor import ToolExecutor
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        registry.register("bash", lambda command: ToolResult(status="ok", output=""), {"name": "bash"})
        decisions = []
        ex = ToolExecutor(state, registry, on_decision=lambda v, a, s: decisions.append(v))
        ex.execute("bash", {"command": "rm -rf /tmp/x"}, confirm_callback=lambda _: "a")
        assert "trusted" in decisions

    def test_on_decision_none_does_not_crash(self):
        """on_decision=None 时不报错。"""
        from agent.tools.executor import ToolExecutor
        state = AgentState(mode=Mode.ASK)
        registry = ToolRegistry()
        registry.register("write_file", lambda path, content: ToolResult(status="ok", output=""), {"name": "write_file"})
        ex = ToolExecutor(state, registry, on_decision=None)
        result = ex.execute("write_file", {"path": "x.txt", "content": "y"}, confirm_callback=lambda _: "y")
        assert result.status == "ok"
```

- [ ] **Step 6: 运行测试确认失败**

```bash
pytest tests/tools/test_executor.py::TestOnDecisionCallback -v
```

预期：FAILED（`ToolExecutor.__init__` 无 `on_decision` 参数）

- [ ] **Step 7: 更新 executor.py**

在 `ToolExecutor.__init__` 中增加 `on_decision: Callable[[str, str, str], None] | None = None`：

```python
from typing import Callable

ConfirmCallback = Callable[[str], str]
DecisionCallback = Callable[[str, str, str], None]  # verdict, action_summary, scope

class ToolExecutor:
    def __init__(
        self,
        state: AgentState,
        registry: ToolRegistry,
        on_decision: DecisionCallback | None = None,
    ) -> None:
        self.state = state
        self.registry = registry
        self._on_decision = on_decision
```

在 `_check_ask_mode_permission` 中，根据 `confirm_callback(prompt)` 的返回值 `"y"` 或其他值，在函数末尾调用 `self._on_decision`：

```python
def _check_ask_mode_permission(self, tool_name, arguments, confirm_callback):
    if self.state.mode != Mode.ASK or tool_name not in _WRITE_TOOLS:
        return None
    if confirm_callback is None:
        return ToolResult(status="error", output="", error="ask 模式下无确认回调，拒绝执行")
    
    # 生成 diff 预览（write_file / edit_file）
    preview_text = ""
    if tool_name in ("write_file", "edit_file"):
        from agent.tools.file_change_preview import FileChangePreview
        if tool_name == "edit_file":
            pr = FileChangePreview.for_edit(
                str(arguments.get("path", "")),
                str(arguments.get("old_string", "")),
                str(arguments.get("new_string", "")),
            )
        else:
            pr = FileChangePreview.for_write(
                str(arguments.get("path", "")),
                str(arguments.get("content", "")),
            )
        if pr.status in ("ok", "new_file"):
            preview_text = f"\n{pr.diff_text}\n"
    
    import json
    prompt = (
        f"[{tool_name}] {arguments.get('path', json.dumps(arguments, ensure_ascii=False)[:60])}"
        f"{preview_text}\n执行此操作？[y/n/a(始终)] "
    )
    answer = confirm_callback(prompt)
    verdict = "approved" if answer == "y" else ("trusted" if answer == "a" else "rejected")
    if self._on_decision:
        scope = str(arguments.get("path", list(arguments.keys())[:1]))
        self._on_decision(verdict, f"{tool_name}({scope})", scope)
    if answer not in ("y", "a"):
        return ToolResult(status="error", output="", error="用户拒绝执行此操作")
    return None
```

在 `_check_bash_safety` 中同样增加 `on_decision` 调用：

```python
answer = confirm_callback(prompt)
if answer == "a":
    self.state.trusted_commands.extend(matched)
    if self._on_decision:
        self._on_decision("trusted", cmd[:80], cmd[:40])
elif answer == "y":
    if self._on_decision:
        self._on_decision("approved", cmd[:80], cmd[:40])
else:
    if self._on_decision:
        self._on_decision("rejected", cmd[:80], cmd[:40])
    return ToolResult(status="error", output="", error="用户拒绝执行此操作")
return None
```

- [ ] **Step 8: 运行全部测试确认绿灯**

```bash
pytest tests/tools/ -v 2>&1 | tail -20
pytest -v 2>&1 | tail -5
```

预期：全绿（`on_decision=None` 路径与旧接口完全兼容）

- [ ] **Step 9: Commit**

```bash
git add agent/tools/file_change_preview.py agent/tools/executor.py tests/tools/test_file_change_preview.py tests/tools/test_executor.py
git commit -m "feat(tools): add FileChangePreview; add on_decision callback to ToolExecutor"
```

---

### Task 4: Verifier 模块

**Files:**
- Create: `agent/verification/__init__.py`
- Create: `agent/verification/verifier.py`
- Create: `tests/verification/__init__.py`
- Create: `tests/verification/test_verifier.py`

**Interfaces:**
- Consumes: 无上游 Task 依赖
- Produces:
  - `VerificationResult(status: str, command: str | None, summary: str, exit_code: int | None)` dataclass
  - `Verifier.choose_command(changed_files: list[str]) -> str | None`
  - `Verifier.run(command: str) -> VerificationResult`

- [ ] **Step 1: 写 Verifier 测试**

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

```bash
pytest tests/verification/ -v 2>&1 | head -20
```

预期：`ModuleNotFoundError`

- [ ] **Step 3: 实现 verifier.py**

创建 `agent/verification/__init__.py`（空文件）。

创建 `agent/verification/verifier.py`：

```python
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
```

创建 `tests/verification/__init__.py`（空文件）。

- [ ] **Step 4: 运行 Verifier 测试确认通过**

```bash
pytest tests/verification/ -v
```

预期：全部通过

- [ ] **Step 5: 运行全部测试确认不破坏现有测试**

```bash
pytest -v 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```bash
git add agent/verification/ tests/verification/
git commit -m "feat(verification): add Verifier and VerificationResult"
```

---

### Task 5: AgentLoop 事件注入 + 验证门

**Files:**
- Modify: `agent/core/loop.py`（注入 on_decision、`_needs_verification`、验证门）
- Modify: `tests/core/test_loop.py`（新增验证门和 on_decision 测试）

**Interfaces:**
- Consumes:
  - `WorkingMemory.emit(event_type, data)` (Task 1)
  - `ToolExecutor(state, registry, on_decision=...)` (Task 3)
  - `Verifier.choose_command(changed_files)` (Task 4)
  - `Verifier.run(command)` (Task 4)
  - `VerificationResult` (Task 4)
- Produces:
  - `AgentLoop._record_decision(verdict: str, action: str, scope: str) -> None`
  - `AgentLoop._needs_verification() -> bool`

- [ ] **Step 1: 写验证门和 on_decision 测试**

在 `tests/core/test_loop.py` 末尾追加（在已有 `class TestAgentLoop:` 之外新建类）：

```python
class TestAgentLoopDecisionAndVerification:
    def _make_loop_with_memory(self):
        """返回 loop 和一个能记录事件的 WorkingMemory。"""
        config = Config(
            api_key="test", base_url="http://localhost",
            model="test-model", max_steps=10,
        )
        state = AgentState(mode=Mode.AUTO)
        registry = ToolRegistry()
        loop = AgentLoop(config=config, state=state, registry=registry)
        return loop

    def test_record_decision_approved_emits_user_approved(self):
        loop = self._make_loop_with_memory()
        loop._record_decision("approved", "edit_file(foo.py)", "foo.py")
        decisions = loop.working_memory.key_decisions()
        assert len(decisions) == 1
        assert decisions[0].type == "USER_APPROVED"

    def test_record_decision_rejected_emits_user_rejected(self):
        loop = self._make_loop_with_memory()
        loop._record_decision("rejected", "bash(rm)", "rm")
        decisions = loop.working_memory.key_decisions()
        assert decisions[0].type == "USER_REJECTED"

    def test_record_decision_trusted_emits_user_approved(self):
        loop = self._make_loop_with_memory()
        loop._record_decision("trusted", "bash(rm)", "rm")
        decisions = loop.working_memory.key_decisions()
        assert decisions[0].type == "USER_APPROVED"

    def test_record_decision_cancelled_not_emitted_as_rejected(self):
        """cancelled 不应记录为 USER_REJECTED（不同语义）。"""
        loop = self._make_loop_with_memory()
        loop._record_decision("cancelled", "bash(x)", "x")
        # cancelled 不应产生 USER_APPROVED 或 USER_REJECTED 事件
        decisions = loop.working_memory.key_decisions()
        assert len(decisions) == 0

    def test_needs_verification_false_when_no_changed_files(self):
        loop = self._make_loop_with_memory()
        assert not loop._needs_verification()

    def test_needs_verification_false_when_already_passed(self):
        loop = self._make_loop_with_memory()
        loop.working_memory.emit("FILE_CHANGED", {"path": "a.py"})
        loop.working_memory.verification_status = "passed"
        assert not loop._needs_verification()

    def test_needs_verification_true_when_changed_and_unknown(self):
        loop = self._make_loop_with_memory()
        loop.working_memory.emit("FILE_CHANGED", {"path": "a.py"})
        assert loop._needs_verification()

    def test_needs_verification_false_when_inject_already_done(self):
        loop = self._make_loop_with_memory()
        loop.working_memory.emit("FILE_CHANGED", {"path": "a.py"})
        loop._verify_injected = True
        assert not loop._needs_verification()
```

- [ ] **Step 2: 运行测试确认失败**

```bash
pytest tests/core/test_loop.py::TestAgentLoopDecisionAndVerification -v
```

预期：FAILED（`_record_decision`、`_needs_verification`、`_verify_injected` 不存在）

- [ ] **Step 3: 更新 loop.py**

在 `AgentLoop.__init__` 中：

1. 将 `self.executor = ToolExecutor(state, registry)` 改为：
```python
self.executor = ToolExecutor(
    state=state,
    registry=registry,
    on_decision=self._record_decision,
)
```

2. 添加 `self._verify_injected: bool = False`

在类体中添加以下两个方法：

```python
def _record_decision(self, verdict: str, action: str, scope: str) -> None:
    """将 ToolExecutor 决策事件投影到 WorkingMemory。"""
    if verdict in ("approved", "trusted"):
        self.working_memory.emit("USER_APPROVED", {"action": action, "scope": scope})
    elif verdict == "rejected":
        self.working_memory.emit("USER_REJECTED", {"action": action, "scope": scope})
    # "cancelled" 不记录为用户决策

def _needs_verification(self) -> bool:
    """只有"有改动 且 未验证通过 且 未注入过"时才需要验证。"""
    if self._verify_injected:
        return False
    if not self.working_memory.changed_files:
        return False
    return self.working_memory.verification_status != "passed"
```

在 `run()` 方法中，在 `return text`（最终正常退出）之前插入验证门逻辑：

```python
if not tool_calls:
    log.info("step=%d 无工具调用，循环终止。回复长度=%d", step, len(text))
    # 验证门：有改动且未验证时，最多注入一次
    if self._needs_verification():
        from agent.verification.verifier import Verifier
        VERIFY_PROMPT = (
            "[系统验证要求]\n"
            "你已修改了以下文件：{files}。\n"
            "结束前请运行相关验证命令；如果项目没有可用测试，请明确说明。\n"
            "最终报告必须包含修改文件、验证命令、验证结果和未验证内容。"
        )
        files_str = ", ".join(self.working_memory.changed_files)
        verify_msg = VERIFY_PROMPT.format(files=files_str)
        self.messages.append({"role": "user", "content": verify_msg})
        self._verify_injected = True
        log.info("已注入验证要求，继续循环")
        continue  # 继续 while 循环
    return text
```

- [ ] **Step 4: 运行全部测试确认绿灯**

```bash
pytest tests/core/test_loop.py -v
pytest -v 2>&1 | tail -5
```

- [ ] **Step 5: 验证 TUI completion_summary 展示**

在 `agent/tui/app.py` 的 `_process_input` 方法中，在 `self.append_output("\n")` 之后追加：

```python
# 循环结束后附加完成摘要
summary = self._loop.working_memory.completion_summary()
if summary:
    self.append_output("\n" + summary + "\n")
```

不需要测试此 TUI 层改动（TUI 无单元测试基础设施），靠手动验证。

- [ ] **Step 6: 运行全部测试确认绿灯**

```bash
pytest -v 2>&1 | tail -5
```

- [ ] **Step 7: Commit**

```bash
git add agent/core/loop.py agent/tui/app.py tests/core/test_loop.py
git commit -m "feat(loop): inject on_decision callback; add _needs_verification verification gate"
```

---

### Task 6: Plan 模式重设计——Markdown Planner + PlanTracker 写回

**Files:**
- Modify: `agent/plan/planner.py`（Markdown 输出 + 解析 + 写文件，签名改为返回 `tuple[Plan, Path]`）
- Modify: `agent/plan/tracker.py`（增加 `plan_path: Path` 字段 + `write_markdown()` 方法）
- Create: `tests/plan/test_plan_markdown.py`（新测试）
- Modify: `tests/plan/test_planner.py`（适配新签名）

**Interfaces:**
- Consumes: `Session.plan_path: str | None` (Task 2)
- Produces:
  - `Planner.generate(user_request: str, messages: list[dict]) -> tuple[Plan, Path]`（签名变更）
  - `parse_markdown_plan(text: str) -> Plan`（模块函数）
  - `PlanTracker(plan: Plan, plan_path: Path, on_update: Callable | None = None)`（新 plan_path 参数）
  - `PlanTracker.write_markdown() -> None`

- [ ] **Step 1: 写 Planner Markdown 测试**

创建 `tests/plan/test_plan_markdown.py`：

```python
"""Plan Markdown 生成、解析和文件写入测试。"""
from __future__ import annotations
import pytest
from pathlib import Path
from agent.plan.planner import Plan, Planner, parse_markdown_plan


VALID_MD = """# 任务：添加错误处理

## 步骤

- [ ] 阅读 src/parser.py 了解现有结构
- [ ] 为 parse() 函数添加 ValueError 处理
- [ ] 在 tests/test_parser.py 添加错误处理测试
- [ ] 运行 `pytest tests/` 验证修改

## 背景

为 parser 添加健壮的错误处理。
"""


def test_parse_markdown_plan_returns_plan():
    plan = parse_markdown_plan(VALID_MD)
    assert isinstance(plan, Plan)
    assert "添加错误处理" in plan.goal
    assert len(plan.steps) == 4


def test_parse_markdown_all_steps_pending():
    plan = parse_markdown_plan(VALID_MD)
    assert all(s["status"] == "pending" for s in plan.steps)


def test_parse_markdown_steps_have_ids():
    plan = parse_markdown_plan(VALID_MD)
    for i, step in enumerate(plan.steps):
        assert "id" in step
        assert step["id"] == i + 1


def test_parse_markdown_steps_have_desc():
    plan = parse_markdown_plan(VALID_MD)
    assert plan.steps[0]["desc"] == "阅读 src/parser.py 了解现有结构"


def test_parse_markdown_ignores_done_checkbox():
    md = "# 任务：测试\n\n## 步骤\n\n- [x] 已完成步骤\n- [ ] 未完成步骤\n"
    plan = parse_markdown_plan(md)
    # 重新解析时全部 pending（用于重载已编辑文件）
    assert len(plan.steps) == 2


def test_parse_markdown_raises_on_empty_steps():
    md = "# 任务：空\n\n## 步骤\n\n"
    with pytest.raises(ValueError, match="步骤"):
        parse_markdown_plan(md)


def test_parse_markdown_raises_on_no_goal():
    md = "## 步骤\n\n- [ ] 只有步骤没有标题\n"
    with pytest.raises(ValueError, match="标题"):
        parse_markdown_plan(md)


def _make_planner_md(responses: list[dict]) -> Planner:
    response_iter = iter(responses)
    class MockLLM:
        def chat(self, messages, tools=None):
            return next(response_iter)
    return Planner(MockLLM())


def test_planner_generate_returns_plan_and_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": VALID_MD}
    ])
    plan, path = planner.generate("添加错误处理", [])
    assert isinstance(plan, Plan)
    assert isinstance(path, Path)
    assert path.exists()
    assert path.suffix == ".md"


def test_planner_generate_writes_to_docs_plans(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": VALID_MD}
    ])
    _, path = planner.generate("测试任务", [])
    assert "plans" in str(path)


def test_planner_generate_creates_directory_if_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": VALID_MD}
    ])
    _, path = planner.generate("测试任务", [])
    assert path.parent.exists()


def test_planner_retry_on_bad_markdown(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": "这不是合法的计划格式"},
        {"role": "assistant", "content": VALID_MD},
    ])
    plan, _ = planner.generate("测试任务", [])
    assert len(plan.steps) == 4


def test_planner_raises_on_double_failure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner_md([
        {"role": "assistant", "content": "## 步骤\n\n"},  # no goal
        {"role": "assistant", "content": "## 步骤\n\n"},  # still no goal
    ])
    with pytest.raises(ValueError, match="计划生成失败"):
        planner.generate("测试任务", [])
```

- [ ] **Step 2: 运行测试确认失败**

```bash
pytest tests/plan/test_plan_markdown.py -v 2>&1 | head -30
```

预期：`ImportError: cannot import name 'parse_markdown_plan' from 'agent.plan.planner'`；`Planner.generate` 签名不匹配

- [ ] **Step 3: 适配旧 test_planner.py**

`tests/plan/test_planner.py` 中的所有 `plan = planner.generate(...)` 现在返回 `(Plan, Path)`。将其全部改为：

```python
# 旧: plan = planner.generate("测试任务", [])
# 新（在 tmp_path 环境中）:
plan, _ = planner.generate("测试任务", [])
```

在所有含 `planner.generate` 的测试上加 `tmp_path` fixture 和 `monkeypatch.chdir(tmp_path)`：

```python
def test_generate_returns_plan(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([
        {"role": "assistant", "content": json.dumps(VALID_PLAN, ensure_ascii=False)}
    ])
    plan, _ = planner.generate("测试任务", [])
    ...
```

同时需要更新 `_make_planner` 返回的 MockLLM 能处理 Markdown 格式（因为 `PLAN_SYSTEM` 将改为输出 Markdown），最简单的方法是把 `VALID_PLAN` 也对应为 Markdown 格式，**或**直接删除旧 `test_planner.py` 并将其并入新的 `test_plan_markdown.py`。选择后者，更新 `tests/plan/test_planner.py` 只保留对解析错误抛 `ValueError` 的测试（这与新实现兼容）：

```python
"""Planner.generate() 基础测试（适配 Markdown 格式）。"""
import pytest
from pathlib import Path
from agent.plan.planner import Planner, parse_markdown_plan

VALID_MD = """# 任务：测试目标

## 步骤

- [ ] 第一步
- [ ] 第二步
"""

def _make_planner(responses):
    response_iter = iter(responses)
    class MockLLM:
        def chat(self, messages, tools=None):
            return next(response_iter)
    return Planner(MockLLM())


def test_generate_returns_plan_and_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([{"role": "assistant", "content": VALID_MD}])
    plan, path = planner.generate("测试任务", [])
    assert plan.goal == "测试目标"
    assert len(plan.steps) == 2
    assert isinstance(path, Path)

def test_retry_on_bad_markdown(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([
        {"role": "assistant", "content": "非法格式"},
        {"role": "assistant", "content": VALID_MD},
    ])
    plan, _ = planner.generate("测试任务", [])
    assert len(plan.steps) == 2

def test_raises_on_double_failure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([
        {"role": "assistant", "content": "## 步骤\n"},
        {"role": "assistant", "content": "## 步骤\n"},
    ])
    with pytest.raises(ValueError, match="计划生成失败"):
        planner.generate("测试任务", [])

def test_plan_steps_have_required_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner = _make_planner([{"role": "assistant", "content": VALID_MD}])
    plan, _ = planner.generate("任务", [])
    for step in plan.steps:
        assert "id" in step
        assert "desc" in step
        assert "status" in step
```

- [ ] **Step 4: 重写 planner.py**

```python
"""计划生成：LLM 输出 Markdown，解析为结构化 Plan，写入 docs/plans/ 文件。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import logging

log = logging.getLogger(__name__)

PLAN_SYSTEM = (
    "你是计划生成助手。用户提出任务后，用以下 Markdown 格式输出计划，不包含其他内容：\n\n"
    "# 任务：{任务标题}\n\n"
    "## 步骤\n\n"
    "- [ ] 步骤一描述\n"
    "- [ ] 步骤二描述\n"
    "...\n\n"
    "## 背景（可选）\n\n"
    "对任务的背景说明。\n\n"
    "规则：\n"
    "- 步骤应具体可执行（不超过 8 步）\n"
    "- 涉及代码修改的步骤后，建议添加验证步骤（运行测试命令）\n"
    "- 不要包含 JSON 或其他格式"
)

_PLANS_DIR = Path("docs/plans")


@dataclass
class Plan:
    goal: str
    steps: list[dict] = field(default_factory=list)
    # steps 每项：{"id": int, "desc": str, "status": "pending|running|done|failed"}

    def to_dict(self) -> dict:
        return {"goal": self.goal, "steps": self.steps}

    @classmethod
    def from_dict(cls, data: dict) -> "Plan":
        return cls(goal=data["goal"], steps=data["steps"])


def parse_markdown_plan(text: str) -> Plan:
    """解析 LLM 输出的 Markdown 计划文本为结构化 Plan。失败时抛 ValueError。"""
    # 提取标题
    title_match = re.search(r"^#\s+任务[：:]\s*(.+)$", text, re.MULTILINE)
    if not title_match:
        raise ValueError("计划 Markdown 缺少 '# 任务：...' 标题行")
    goal = title_match.group(1).strip()

    # 提取步骤（- [ ] 或 - [x]）
    step_lines = re.findall(r"^- \[[ xX]\]\s+(.+)$", text, re.MULTILINE)
    if not step_lines:
        raise ValueError("计划 Markdown 步骤列表为空，至少需要一个 '- [ ] ...' 步骤")

    steps = [
        {"id": i + 1, "desc": desc.strip(), "status": "pending"}
        for i, desc in enumerate(step_lines)
    ]
    return Plan(goal=goal, steps=steps)


def _render_markdown(plan: Plan) -> str:
    """将结构化 Plan 渲染为 Markdown 文本（供 PlanTracker.write_markdown() 写回用）。"""
    status_map = {"pending": " ", "running": " ", "done": "x", "failed": "x"}
    lines = [f"# 任务：{plan.goal}", "", "## 步骤", ""]
    for step in plan.steps:
        box = status_map.get(step.get("status", "pending"), " ")
        desc = step.get("desc", "")
        lines.append(f"- [{box}] {desc}")
    return "\n".join(lines) + "\n"


class Planner:
    MAX_RETRIES = 2

    def __init__(self, llm_client) -> None:
        self.llm = llm_client

    def generate(self, user_request: str, messages: list[dict]) -> tuple[Plan, Path]:
        """生成结构化计划及其 Markdown 视图，返回 (plan, plan_path)。"""
        msgs = [
            {"role": "system", "content": PLAN_SYSTEM},
            {"role": "user", "content": user_request},
        ]
        log.debug("生成计划：%s", user_request[:100])
        resp = self.llm.chat(msgs, tools=None)

        last_error: Exception | None = None
        for attempt in range(self.MAX_RETRIES):
            try:
                plan = parse_markdown_plan(resp.get("content", ""))
                path = self._write_plan_file(plan)
                log.info("计划生成成功：%d 步，写入 %s", len(plan.steps), path)
                return plan, path
            except ValueError as e:
                last_error = e
                log.warning("计划解析失败（第 %d 次）: %s", attempt + 1, e)
                if attempt < self.MAX_RETRIES - 1:
                    retry_msg = {
                        "role": "user",
                        "content": "请只输出 Markdown 格式计划，以 '# 任务：...' 开头，步骤用 '- [ ] ' 格式。",
                    }
                    resp = self.llm.chat(msgs + [resp, retry_msg], tools=None)

        raise ValueError(f"计划生成失败：{last_error}") from last_error

    def _write_plan_file(self, plan: Plan) -> Path:
        """将 Plan 写入 docs/plans/PLAN_{timestamp}.md，返回路径。"""
        _PLANS_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = _PLANS_DIR / f"PLAN_{timestamp}.md"
        path.write_text(_render_markdown(plan), encoding="utf-8")
        return path
```

- [ ] **Step 5: 更新 tracker.py**

```python
"""计划步骤追踪器：管理步骤状态机，可写回 Markdown 文件。"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from agent.plan.planner import Plan, _render_markdown

StepStatus = str  # "pending" | "running" | "done" | "failed"


class PlanTracker:
    def __init__(
        self,
        plan: Plan,
        plan_path: Path | None = None,
        on_update: Callable[[Plan], None] | None = None,
    ) -> None:
        self.plan = plan
        self.plan_path = plan_path
        self.on_update = on_update or (lambda p: None)

    def start_step(self, step_id: int) -> None:
        self._set_status(step_id, "running")

    def complete_step(self, step_id: int) -> None:
        self._set_status(step_id, "done")

    def fail_step(self, step_id: int) -> None:
        self._set_status(step_id, "failed")

    def _set_status(self, step_id: int, status: StepStatus) -> None:
        for step in self.plan.steps:
            if step["id"] == step_id:
                step["status"] = status
                self.on_update(self.plan)
                return

    def current_step(self) -> dict | None:
        for step in self.plan.steps:
            if step["status"] == "pending":
                return step
        return None

    def is_complete(self) -> bool:
        return all(s["status"] in ("done", "failed") for s in self.plan.steps)

    def write_markdown(self) -> None:
        """将当前状态写回 Markdown 文件（若 plan_path 已设置）。"""
        if self.plan_path is None:
            return
        try:
            self.plan_path.write_text(_render_markdown(self.plan), encoding="utf-8")
        except OSError as e:
            import logging
            logging.getLogger(__name__).warning("写回计划 Markdown 失败: %s", e)
```

- [ ] **Step 6: 运行全部测试确认绿灯**

```bash
pytest tests/plan/ -v
pytest -v 2>&1 | tail -5
```

- [ ] **Step 7: Commit**

```bash
git add agent/plan/planner.py agent/plan/tracker.py tests/plan/test_plan_markdown.py tests/plan/test_planner.py
git commit -m "feat(plan): Planner outputs Markdown file; PlanTracker gains write_markdown"
```

---

### Task 7: TUI Plan 模式流程改造 + Todo 固定面板

**Files:**
- Modify: `agent/tui/app.py`（`_handle_plan_mode` 重写 + todo 面板）
- Modify: `agent/memory/session.py`（`_sync_session_state` 同步 `plan_path`）
- Modify: `agent/memory/prompt_builder.py`（auto 模式 todo 建议注入）

注：TUI 无单元测试基础设施，此 Task 以手动验证为补充，但仍运行 `pytest` 确认无回归。

**Interfaces:**
- Consumes:
  - `Planner.generate() -> tuple[Plan, Path]` (Task 6)
  - `PlanTracker(plan, plan_path, on_update)` (Task 6)
  - `Session.plan_path` (Task 2)

- [ ] **Step 1: 更新 `_handle_plan_mode` 以读取 Markdown 文件**

在 `agent/tui/app.py` 中，将 `_handle_plan_mode` 方法完整替换为：

```python
def _handle_plan_mode(self, user_input: str) -> None:
    """Plan 模式：生成 Markdown 计划 → 展示文件内容 → [y/e/n] → 执行。"""
    import os
    import subprocess

    from agent.plan.planner import Planner
    from agent.plan.tracker import PlanTracker

    confirm = self.make_confirm_callback()
    planner = Planner(self._loop.llm)

    self._renderer.print_status("正在生成计划...")
    try:
        plan, plan_path = planner.generate(user_input, self._loop.messages)
    except ValueError as e:
        self._renderer.print_error(str(e))
        return

    # 展示计划文件内容（前 50 行）+ 路径
    try:
        file_lines = plan_path.read_text(encoding="utf-8").splitlines()
        preview_lines = file_lines[:50]
        preview = "\n".join(preview_lines)
        if len(file_lines) > 50:
            preview += f"\n... （仅显示前 50 行，共 {len(file_lines)} 行）"
    except OSError:
        preview = "(无法读取计划文件)"

    self._emit_rich(
        lambda c: c.print(f"\n[bold]计划文件：[/bold] {plan_path}\n\n[dim]{preview}[/dim]\n")
    )

    while True:
        choice = confirm("[y] 开始执行 / [e] 用编辑器打开后按 Enter 确认 / [n] 取消").strip().lower()
        if choice == "n":
            self._renderer.print_status("已取消计划")
            return
        if choice == "e":
            editor = os.environ.get("EDITOR", "notepad" if os.name == "nt" else "vi")

            def _run_editor() -> None:
                rc = subprocess.call([editor, str(plan_path)])
                if rc != 0:
                    raise RuntimeError(f"编辑器退出码 {rc}")

            if self._pt_loop:
                import asyncio
                fut = asyncio.run_coroutine_threadsafe(
                    self._pt_app.run_in_terminal(_run_editor), self._pt_loop
                )
                try:
                    fut.result()
                except RuntimeError as e:
                    self._renderer.print_error(str(e))
                    continue

            # 用户编辑后重新解析文件
            from agent.plan.planner import parse_markdown_plan
            try:
                new_text = plan_path.read_text(encoding="utf-8")
                plan = parse_markdown_plan(new_text)
            except (ValueError, OSError) as e:
                self._renderer.print_error(f"计划文件解析失败：{e}")
                continue
            # 展示更新后的文件
            try:
                preview_lines = new_text.splitlines()[:50]
                self._emit_rich(
                    lambda c: c.print(f"\n[dim]{'chr(10)'.join(preview_lines)}[/dim]\n")
                )
            except Exception:
                pass
            continue
        if choice == "y":
            break
        self._renderer.print_error("请输入 y / e / n")

    # 注入计划上下文
    plan_inject = (
        f"（系统注入）：计划已确认。当前计划由 PlanTracker 管理，"
        f"计划文件为 {plan_path}。请按当前步骤执行；"
        f"完成修改后运行该步骤的验证命令，不要仅通过修改 Markdown checkbox 声明完成。"
    )
    self._loop.messages.append({"role": "user", "content": plan_inject})

    tracker = PlanTracker(plan, plan_path=plan_path, on_update=self._renderer.render_plan)
    self._state.current_plan = plan.to_dict()
    self._session.plan_path = str(plan_path)

    try:
        while not tracker.is_complete():
            step = tracker.current_step()
            if step is None:
                break
            tracker.start_step(step["id"])
            _step = step
            self._emit_rich(
                lambda c: c.print(
                    f"\n[bold cyan]▶ 执行步骤 {_step['id']}[/bold cyan]: {_step['desc']}"
                )
            )
            msg_before = len(self._loop.messages)
            result = self._loop.run(f"[步骤 {step['id']}] {step['desc']}")
            self.append_output("\n")
            new_msgs = self._loop.messages[msg_before:]
            tool_failed = any(
                m.get("role") == "tool" and "[错误]" in m.get("content", "")
                for m in new_msgs
            )
            if "最大步骤数" in result or tool_failed:
                tracker.fail_step(step["id"])
                self._loop.messages.append({
                    "role": "user",
                    "content": f"步骤 {step['id']} 失败。请决定是否继续。",
                })
            else:
                tracker.complete_step(step["id"])
            tracker.write_markdown()  # 写回最新状态
    finally:
        self._session.plan = plan.to_dict()
        self._state.current_plan = None

    self._renderer.print_status("计划执行完成")
```

- [ ] **Step 2: 更新 _sync_session_state 同步 plan_path**

在 `agent/tui/app.py` 的 `_sync_session_state` 函数中追加一行：

```python
def _sync_session_state(session, state: AgentState, loop: AgentLoop) -> None:
    session.id = state.session_id
    session.name = state.session_name
    session.mode = state.mode.value
    session.messages = loop.messages
    session.working_memory = loop.working_memory
    session.trusted_commands = state.trusted_commands
    session.todo_items = state.todo_items
    # plan_path 在 _handle_plan_mode 中直接写入 session，此处不覆盖
```

（plan_path 已在 `_handle_plan_mode` 中直接写入 session，无需此处额外同步）

- [ ] **Step 3: 更新 prompt_builder.py 注入 auto 模式 todo 建议**

在 `agent/memory/prompt_builder.py` 的 `_MODE_DESC` 中更新 `auto` 条目：

```python
_MODE_DESC: dict[str, str] = {
    "auto": (
        "当前处于 auto 模式：可自主使用工具完成任务；危险 bash 命令会触发确认。"
        "对于多步骤复杂任务，建议先用 todo_write 列出执行步骤，再逐步完成并标记。"
    ),
    "plan": "当前处于 plan 模式：正在逐步执行已审批的计划，请严格按步骤执行。",
    "ask": "当前处于 ask 模式：每次写文件或执行命令前需要用户确认。",
}
```

- [ ] **Step 4: 运行全部测试确认绿灯**

```bash
pytest -v 2>&1 | tail -10
```

预期：全绿（TUI 改动无单元测试，不影响测试数量）

- [ ] **Step 5: Commit**

```bash
git add agent/tui/app.py agent/memory/prompt_builder.py agent/memory/session.py
git commit -m "feat(tui): plan mode shows Markdown file + y/e/n prompt; auto mode gets todo hint"
```

---

### Task 8: Subagent todo 隔离

**Files:**
- Modify: `agent/tools/todo_write.py`（`make_handler` 接受 `list[dict]` 替代 state 对象）
- Modify: `agent/subagent/runner.py`（注册本地 todo_store）
- Modify: `tests/subagent/test_subagent.py`（新增 todo 隔离测试）

**Interfaces:**
- Consumes: 无新依赖
- Produces:
  - `todo_write.make_handler(todo_store: list[dict]) -> Callable`（接受纯列表替代 state 对象，兼容旧的 state 对象调用）

注：`todo_write.make_handler(state)` 在 `agent/tui/app.py` 的 `_build_registry()` 中以 `state` 对象调用。`state.todo_items` 是 `list[dict]`，而 `make_handler` 内部只使用 `state.todo_items`。最小变更：让 `make_handler` 接受 `list[dict]` 直接引用（而不是持有 `state` 引用），但这会破坏 `_remove_todos` 中 `state.todo_items = [...]` 的写回。

正确方案：引入一个极简的容器类：

```python
@dataclass
class TodoStore:
    items: list[dict] = field(default_factory=list)
    # 不需要 todo_items 属性，make_handler 直接用 store.items

def make_handler(store):
    """store 可以是 TodoStore，也可以是有 .todo_items 属性的 AgentState（向后兼容）。"""
```

但这会破坏 `_build_registry` 中 `todo_write.make_handler(state)` 的调用。

最小改动方案（ponytail）：在 `todo_write.py` 中，把 handler 内部对 `state.todo_items` 的所有引用改为使用一个局部变量的引用，通过检测 `hasattr(store, 'todo_items')` 实现兼容，并向 `SubagentRunner` 提供一个纯 `list`：

- [ ] **Step 1: 写 todo 隔离测试**

在 `tests/subagent/test_subagent.py` 末尾追加：

```python
class TestTodoIsolation:
    def test_subagent_todo_does_not_affect_parent(self, tmp_path, monkeypatch):
        """子 agent 调用 todo_write 后，父 agent 的 todo_items 不变。"""
        from agent.tools.todo_write import make_handler, SCHEMA
        from agent.tools.registry import ToolRegistry
        from agent.core.state import AgentState, Mode
        from agent.tools.executor import ToolResult

        parent_state = AgentState(mode=Mode.AUTO)
        parent_state.todo_items = []

        # 父 agent handler（绑定 parent_state）
        parent_handler = make_handler(parent_state)
        parent_result = parent_handler(action="add", items=["父级任务"])
        assert len(parent_state.todo_items) == 1

        # 子 agent handler（绑定独立列表）
        child_todos: list[dict] = []
        child_handler = make_handler(child_todos)
        child_result = child_handler(action="add", items=["子级任务"])

        # 子 agent 不影响父级
        assert len(parent_state.todo_items) == 1
        assert parent_state.todo_items[0]["text"] == "父级任务"
        assert len(child_todos) == 1
        assert child_todos[0]["text"] == "子级任务"

    def test_make_handler_with_plain_list(self):
        """make_handler 接受纯 list[dict] 时正常工作。"""
        from agent.tools.todo_write import make_handler
        store: list[dict] = []
        handler = make_handler(store)
        result = handler(action="add", items=["任务1"])
        assert result.status == "ok"
        assert len(store) == 1

    def test_make_handler_with_state_still_works(self):
        """make_handler 接受 AgentState 时向后兼容。"""
        from agent.tools.todo_write import make_handler
        from agent.core.state import AgentState, Mode
        state = AgentState(mode=Mode.AUTO)
        handler = make_handler(state)
        result = handler(action="add", items=["任务"])
        assert result.status == "ok"
        assert len(state.todo_items) == 1
```

- [ ] **Step 2: 运行测试确认失败**

```bash
pytest tests/subagent/test_subagent.py::TestTodoIsolation -v
```

预期：`test_make_handler_with_plain_list` 失败（当前 `make_handler` 访问 `store.todo_items` 属性，纯 `list` 无此属性）

- [ ] **Step 3: 更新 todo_write.py 支持纯列表**

将 `agent/tools/todo_write.py` 中的 `make_handler` 函数更新，让它同时接受 `AgentState`（有 `todo_items` 属性）和纯 `list[dict]`：

```python
def make_handler(store):
    """
    返回绑定了 store 的 handler。
    store 可以是：
    - 有 .todo_items 属性的 AgentState（向后兼容）
    - 直接的 list[dict]（子 agent 隔离使用）
    """
    # 统一访问接口：_get_todos() / _set_todos()
    if hasattr(store, "todo_items"):
        def _get_todos():
            return store.todo_items
        def _set_todos(v):
            store.todo_items = v
    else:
        # store 本身就是 list[dict]
        def _get_todos():
            return store
        def _set_todos(v):
            store.clear()
            store.extend(v)

    def _list_todos(_items):
        todos = _get_todos()
        if not todos:
            return ToolResult(status="ok", output="（Todo 列表为空）")
        lines = [
            f"[{'x' if t['done'] else ' '}] {t['id']}. {t['text']}"
            for t in todos
        ]
        return ToolResult(status="ok", output="\n".join(lines))

    def _add_todos(items):
        if not items:
            return ToolResult(status="error", output="", error="add 操作需要提供 items")
        todos = _get_todos()
        next_id = max((t["id"] for t in todos), default=0) + 1
        added = []
        for text in items:
            todos.append({"id": next_id, "text": str(text), "done": False})
            added.append(f"{next_id}. {text}")
            next_id += 1
        return ToolResult(status="ok", output="已添加：\n" + "\n".join(added))

    def _complete_todos(items):
        if not items:
            return ToolResult(status="error", output="", error="complete 操作需要提供 items（ID 列表）")
        todos = _get_todos()
        ids = {int(i) for i in items}
        completed = []
        for t in todos:
            if t["id"] in ids:
                t["done"] = True
                completed.append(str(t["id"]))
        if not completed:
            return ToolResult(status="error", output="", error=f"未找到 ID：{items}")
        return ToolResult(status="ok", output=f"已完成：{', '.join(completed)}")

    def _remove_todos(items):
        if not items:
            return ToolResult(status="error", output="", error="remove 操作需要提供 items（ID 列表）")
        todos = _get_todos()
        ids = {int(i) for i in items}
        _set_todos([t for t in todos if t["id"] not in ids])
        removed = len(todos) - len(_get_todos())
        return ToolResult(status="ok", output=f"已删除 {removed} 项")

    _dispatch = {
        "list": _list_todos,
        "add": _add_todos,
        "complete": _complete_todos,
        "remove": _remove_todos,
    }

    def handler(action: str, items: list | None = None) -> ToolResult:
        try:
            fn = _dispatch.get(action)
            if fn is None:
                return ToolResult(status="error", output="", error=f"未知 action：{action}，支持 add/complete/remove/list")
            return fn(items)
        except Exception as e:
            return ToolResult(status="error", output="", error=str(e))

    return handler
```

- [ ] **Step 4: 更新 SubagentRunner 注册本地 todo_write**

在 `agent/subagent/runner.py` 的 `run()` 方法中，在 `child_registry = self.registry.without("dispatch_subagent")` 之后插入本地 todo 注册：

```python
child_registry = self.registry.without("dispatch_subagent")

# 子 agent 使用本地 todo_store，不污染父级 todo_items
from agent.tools.todo_write import SCHEMA as TODO_SCHEMA, make_handler as make_todo_handler
local_todos: list[dict] = []
child_registry = child_registry.without("todo_write")
child_registry.register("todo_write", make_todo_handler(local_todos), TODO_SCHEMA)
```

- [ ] **Step 5: 运行全部测试确认绿灯**

```bash
pytest tests/subagent/ -v
pytest -v 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```bash
git add agent/tools/todo_write.py agent/subagent/runner.py tests/subagent/test_subagent.py
git commit -m "fix(subagent): isolate todo_write handler; child agent no longer pollutes parent todo_items"
```

---

### Task 9: 文档更新

**Files:**
- Modify: `README.md`
- Modify: `AGENTS.md`
- Create: `docs/design-docs/working-memory-events.md`

注：文档无测试，以 `pytest` 全绿作为完成前置条件，无额外测试。

- [ ] **Step 1: 确认 pytest 全绿**

```bash
pytest -v 2>&1 | tail -5
```

预期：所有测试通过（>= 新增后的总数）

- [ ] **Step 2: 更新 README.md**

在 README 中找到 Plan 模式说明部分，更新为：

```markdown
### Plan 模式

plan 模式通过 LLM 生成 Markdown 计划文件（保存在 `docs/plans/PLAN_*.md`）。生成后 TUI 展示文件内容并提示：
- `[y]` 开始执行
- `[e]` 用系统编辑器打开文件修改后确认
- `[n]` 取消

每个步骤由 PlanTracker 管理状态；步骤完成后自动写回 Markdown 文件的 checkbox。
```

在验证说明部分追加：

```markdown
### 验证闭环

每次代理循环结束时，若有文件被修改但未运行测试，系统自动向下一轮注入验证要求（最多一次）。循环结束后 TUI 展示完成摘要：已修改文件、测试结果。
```

在 todo 面板说明部分追加：

```markdown
### Todo 面板

auto 模式下 LLM 可用 `todo_write` 工具管理步骤列表；TUI 在循环结束后展示 completion_summary（含已修改文件和测试状态）。子 agent 的 todo 列表与父 agent 隔离。
```

- [ ] **Step 3: 更新 AGENTS.md**

在架构决策部分追加：

```markdown
### WorkingMemory 事件模型（2026-08-30）

`WorkingMemory` 从平面字段列表改为事件日志（`events: list[WorkingEvent]`）加派生快照（`changed_files`、`verification_status`、`last_test`）。事件上限 50 条，淘汰时快照不丢失。`update()` 签名不变，兼容旧调用方。旧 JSON Session 格式通过 `from_dict()` 自动迁移。

### Verifier / FileChangePreview 模块

- `agent/verification/verifier.py`：根据修改文件和项目特征选择验证命令，运行并返回 `VerificationResult`。
- `agent/tools/file_change_preview.py`：计算完整文件级 unified diff，供 ask 模式展示真实变更预览。

### Plan 模式 Markdown 文件（2026-08-30）

`Planner.generate()` 返回 `(Plan, Path)` 而非单个 `Plan`。Markdown 文件是用户可读可编辑的制品；`PlanTracker` 是步骤状态权威，步骤完成时通过 `write_markdown()` 写回文件 checkbox。

### Subagent todo 隔离（2026-08-30）

`SubagentRunner` 为子 agent 注册独立的 `local_todos: list[dict]` 作为 `todo_write` handler 的 store，不再共享父级 `AgentState.todo_items`。子 agent 仍与父 agent 共享工作目录和文件工具，涉及写文件的操作仍经由父级权限回调。
```

- [ ] **Step 4: 新建工作记忆事件模型设计文档**

创建 `docs/design-docs/working-memory-events.md`，内容如下（关键设计决策）：

```markdown
# WorkingMemory 事件模型设计决策

**日期**：2026-08-30  
**状态**：已实现

## 问题

旧 `WorkingMemory` 的 `completed_steps` 和 `failed_attempts` 是字符串列表，语义缺失，LLM 无法从 system prompt 中知道哪些文件被改动、测试是否通过。

## 决策

采用事件日志（`events: list[WorkingEvent]`）加派生快照（`changed_files`、`verification_status`、`last_test`）的双层结构：

- **事件日志**：细粒度操作记录，上限 50 条，超限淘汰旧事件
- **快照字段**：持久化当前状态，不随事件淘汰而丢失

## 关键约束

- `update()` 签名保持不变（`tool_name, tool_args, result`），兼容 `AgentLoop._execute_tool_calls` 无需修改
- `emit()` 是统一写入路径，`update()` 内部也调用 `emit()`
- 旧 Session JSON（含 `completed_steps`）通过 `from_dict()` 自动迁移

## 未实现

- 事件持久化到独立存储（当前跟随 Session JSON 序列化）
- 事件流式推送到 TUI（当前只在循环结束后展示摘要）
```

- [ ] **Step 5: 运行全部测试最终确认**

```bash
pytest -v 2>&1 | tail -10
```

预期：全绿

- [ ] **Step 6: Commit**

```bash
git add README.md AGENTS.md docs/design-docs/working-memory-events.md
git commit -m "docs: update README/AGENTS for event model, Verifier, Markdown plan, subagent todo isolation"
```

---

## 自检：规格覆盖扫描

| 规格章节 | 对应 Task |
|---------|-----------|
| 模块 1：WorkingMemory 事件模型（1.1-1.7） | Task 1 |
| Session 序列化兼容 | Task 2 |
| 模块 2：AgentLoop 事件注入（on_decision） | Task 3（ToolExecutor）+ Task 5（loop） |
| 模块 2：USER_APPROVED/REJECTED 映射 | Task 5 |
| 模块 3：Planner Markdown 文件（3.2-3.3） | Task 6 |
| 模块 3：PlanTracker write_markdown（3.6） | Task 6 |
| 模块 3：Session plan_path（3.7） | Task 2 + Task 7 |
| 模块 3：TUI [y/e/n] 确认流程（3.4） | Task 7 |
| 模块 3：系统注入计划上下文（3.5） | Task 7 |
| 模块 3：auto 模式 todo 建议（3.8） | Task 7 |
| 模块 4：Subagent todo 隔离（4.2-4.3） | Task 8 |
| 模块 5：FileChangePreview diff 预览（5.2-5.3） | Task 3 |
| 模块 6：Verifier + VerificationResult（6.2） | Task 4 |
| 模块 6：验证门 _needs_verification（6.2） | Task 5 |
| 模块 6：completion_summary 展示（6.3） | Task 1（方法）+ Task 5（TUI 调用） |
| 文档更新 | Task 9 |

所有规格要求均有对应 Task 覆盖。

---

### Critical Files for Implementation

- `E:/proj/nju-ytm/AstroCode/agent/memory/working_memory.py`
- `E:/proj/nju-ytm/AstroCode/agent/tools/executor.py`
- `E:/proj/nju-ytm/AstroCode/agent/core/loop.py`
- `E:/proj/nju-ytm/AstroCode/agent/plan/planner.py`
- `E:/proj/nju-ytm/AstroCode/agent/subagent/runner.py`

---

The plan is complete. Note that this is a read-only planning session — the plan text above must be saved to `docs/superpowers/plans/2026-08-30-astrocode-redesign.md` by a separate write operation.

**Two execution options:**

**1. Subagent-Driven (recommended)** — dispatch a fresh subagent per task, review between tasks; use `superpowers:subagent-driven-development`

**2. Inline Execution** — execute tasks in this session using `superpowers:executing-plans`