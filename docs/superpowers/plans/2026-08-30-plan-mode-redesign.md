# Plan 模式重设计实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 plan 模式从多次 `loop.run()` 重构为单次连续执行，同时修复跨任务状态污染和 todo_write 契约崩溃。

**Architecture:** 新增 `complete_step` 工具由模型显式推进步骤；`PlanTracker` 挂到 `AgentState.current_tracker` 供工具访问；`WorkingMemory.reset_for_task()` 在每次顶层用户请求时清零任务级状态。

**Tech Stack:** Python 3.10+，pytest，现有工具注册框架（`make_handler(state)` 模式）

**Spec:** `docs/superpowers/specs/2026-08-30-plan-mode-redesign.md`

## Global Constraints

- Python 3.10+，`from __future__ import annotations` 开头
- 所有新 handler 返回 `ToolResult`，不上抛异常
- 工具文件结构：`SCHEMA: dict` + `make_handler(...)` 工厂函数
- 测试用 `tmp_path` / `monkeypatch.chdir` 隔离文件操作
- 不得引入新的第三方依赖
- 每个 Task 结束时运行 `pytest` 验证全部通过再提交

---

## 文件变更清单

| 文件 | 操作 | 说明 |
|---|---|---|
| `agent/memory/working_memory.py` | 修改 | 新增 `reset_for_task()` |
| `agent/core/state.py` | 修改 | 新增 `current_tracker` 字段 |
| `agent/plan/tracker.py` | 修改 | 新增 `advance()` 方法 |
| `agent/tools/todo_write.py` | 修改 | `_resolve_ids()` 文本匹配降级 |
| `agent/tools/complete_step.py` | 新建 | `SCHEMA` + `make_handler(state)` |
| `agent/memory/prompt_builder.py` | 修改 | 注入计划进度段落 |
| `agent/tui/app.py` | 修改 | 注册工具 + reset 调用 + plan 模式重构 |
| `docs/design-docs/plan-mode-design.md` | 修改 | 更新为新设计 |
| `tests/memory/test_working_memory.py` | 修改 | 新增 reset_for_task 测试 |
| `tests/plan/test_plan_execution.py` | 修改 | 新增 advance 测试；删除旧失败判定测试 |
| `tests/tools/test_tools.py` | 修改 | 新增 todo_write 文本匹配测试 |
| `tests/tools/test_complete_step.py` | 新建 | complete_step 工具测试 |
| `tests/memory/test_prompt_builder.py` | 新建 | 计划进度注入测试 |

---

### Task 1：WorkingMemory.reset_for_task()

**Files:**
- Modify: `agent/memory/working_memory.py`（在 `from_dict` 之后约 line 271 插入）
- Test: `tests/memory/test_working_memory.py`（追加）

**Interfaces:**
- Produces: `WorkingMemory.reset_for_task(goal: str) -> None`

- [ ] **Step 1：写失败测试**

在 `tests/memory/test_working_memory.py` 末尾追加：

```python
# ── reset_for_task ─────────────────────────────────────────────────────────────

def test_reset_for_task_clears_task_fields():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "a.py"}, _ok())
    wm.update("verify_project", {}, _verified("passed"))
    wm.full_summary = "历史摘要"
    wm.todo_items = [{"id": 1, "text": "旧任务", "done": False}]

    wm.reset_for_task("新目标")

    assert wm.current_goal == "新目标"
    assert wm.changed_files == []
    assert wm.current_revision == 0
    assert wm.verified_revision == -1
    assert wm.verification_status == "unknown"
    assert wm.last_test is None
    assert wm.events == []

def test_reset_for_task_preserves_cross_task_fields():
    wm = WorkingMemory()
    wm.full_summary = "历史摘要"
    wm.todo_items = [{"id": 1, "text": "旧任务", "done": False}]

    wm.reset_for_task("新目标")

    assert wm.full_summary == "历史摘要"
    assert len(wm.todo_items) == 1

def test_reset_for_task_allows_fresh_revision_tracking():
    wm = WorkingMemory()
    wm.update("write_file", {"path": "old.py"}, _ok())  # revision=1, verified=-1

    wm.reset_for_task("新任务")
    wm.update("write_file", {"path": "new.py"}, _ok())

    assert wm.current_revision == 1
    assert "new.py" in wm.changed_files
    assert "old.py" not in wm.changed_files
```

- [ ] **Step 2：确认测试失败**

```bash
pytest tests/memory/test_working_memory.py::test_reset_for_task_clears_task_fields -v
```

期望：`FAILED` with `AttributeError: 'WorkingMemory' object has no attribute 'reset_for_task'`

- [ ] **Step 3：实现 reset_for_task()**

在 `agent/memory/working_memory.py` 的 `from_dict` 方法之后插入：

```python
def reset_for_task(self, goal: str) -> None:
    """重置任务级字段；保留跨任务状态（full_summary、todo_items）。"""
    self.current_goal = goal
    self.changed_files = []
    self.current_revision = 0
    self.verified_revision = -1
    self.verification_status = "unknown"
    self.last_test = None
    self.events = []
    self._seq = 0
```

- [ ] **Step 4：运行测试确认通过**

```bash
pytest tests/memory/test_working_memory.py -v
```

期望：全部 PASS

- [ ] **Step 5：提交**

```bash
git add agent/memory/working_memory.py tests/memory/test_working_memory.py
git commit -m "feat(memory): add reset_for_task() to isolate task-scoped state"
```

---

### Task 2：AgentState.current_tracker 字段

**Files:**
- Modify: `agent/core/state.py`

**Interfaces:**
- Produces: `AgentState.current_tracker: PlanTracker | None`（默认 `None`）

- [ ] **Step 1：修改 state.py**

在 `agent/core/state.py` 顶部已有的导入块里加入：

```python
from __future__ import annotations
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from agent.plan.tracker import PlanTracker
```

（注意：文件已有 `from __future__ import annotations`，只需补 `TYPE_CHECKING` 部分）

在 `AgentState` dataclass 的 `todo_items` 字段之后加：

```python
# plan 模式运行时持有活跃 PlanTracker；loop 内工具通过此字段访问
current_tracker: "PlanTracker | None" = field(default=None, repr=False)
```

- [ ] **Step 2：运行全量测试确认无回归**

```bash
pytest -x -q
```

期望：全部 PASS（新字段不影响现有测试）

- [ ] **Step 3：提交**

```bash
git add agent/core/state.py
git commit -m "feat(state): add current_tracker field for plan mode tool access"
```

---

### Task 3：PlanTracker.advance()

**Files:**
- Modify: `agent/plan/tracker.py`（在 `fail_step` 之后插入）
- Test: `tests/plan/test_plan_execution.py`（在 `TestPlanTracker` 类中追加）

**Interfaces:**
- Produces: `PlanTracker.advance(step_id: int, status: str = "done") -> dict | None`
- 返回下一个 pending 步骤的 dict，若全部完成返回 `None`
- 只触发一次 `on_update`

- [ ] **Step 1：写失败测试**

在 `tests/plan/test_plan_execution.py` 的 `TestPlanTracker` 类末尾追加：

```python
    def test_advance_completes_step_and_starts_next(self):
        plan = _make_plan(3)
        tracker = PlanTracker(plan)
        nxt = tracker.advance(1)
        assert plan.steps[0]["status"] == "done"
        assert plan.steps[1]["status"] == "running"
        assert nxt is not None
        assert nxt["id"] == 2

    def test_advance_returns_none_when_last_step(self):
        plan = _make_plan(1)
        tracker = PlanTracker(plan)
        nxt = tracker.advance(1)
        assert plan.steps[0]["status"] == "done"
        assert nxt is None

    def test_advance_failed_status_marks_failed(self):
        plan = _make_plan(2)
        tracker = PlanTracker(plan)
        nxt = tracker.advance(1, "failed")
        assert plan.steps[0]["status"] == "failed"
        assert plan.steps[1]["status"] == "running"
        assert nxt["id"] == 2

    def test_advance_calls_on_update_exactly_once(self):
        plan = _make_plan(2)
        call_count = []
        tracker = PlanTracker(plan, on_update=lambda p: call_count.append(1))
        tracker.advance(1)
        assert len(call_count) == 1
```

- [ ] **Step 2：确认测试失败**

```bash
pytest tests/plan/test_plan_execution.py::TestPlanTracker::test_advance_completes_step_and_starts_next -v
```

期望：`FAILED` with `AttributeError: 'PlanTracker' object has no attribute 'advance'`

- [ ] **Step 3：实现 advance()**

在 `agent/plan/tracker.py` 的 `fail_step` 方法之后插入：

```python
def advance(self, step_id: int, status: StepStatus = "done") -> dict | None:
    """原子性：将 step_id 设为 status，将下一个 pending 步骤设为 running，触发一次 on_update。"""
    for step in self.plan.steps:
        if step["id"] == step_id:
            step["status"] = status
            break
    nxt = self.current_step()  # 第一个仍为 pending 的步骤
    if nxt:
        nxt["status"] = "running"
    self.on_update(self.plan)
    return nxt
```

- [ ] **Step 4：运行测试确认通过**

```bash
pytest tests/plan/test_plan_execution.py -v
```

期望：全部 PASS

- [ ] **Step 5：提交**

```bash
git add agent/plan/tracker.py tests/plan/test_plan_execution.py
git commit -m "feat(tracker): add advance() for atomic step transition with single render"
```

---

### Task 4：todo_write 文本匹配修复

**Files:**
- Modify: `agent/tools/todo_write.py`（`make_handler` 内部）
- Test: `tests/tools/test_tools.py`（追加 `TestTodoWrite` 类）

**Interfaces:**
- `complete` 和 `remove` 的 `items` 现在接受整数字符串 `"1"` 或文本 `"任务描述"`

- [ ] **Step 1：写失败测试**

在 `tests/tools/test_tools.py` 末尾追加：

```python
class TestTodoWrite:
    def _handler(self):
        from agent.tools.todo_write import make_handler
        state = AgentState()
        return make_handler(state)

    def test_add_creates_items(self):
        h = self._handler()
        result = h("add", ["任务一", "任务二"])
        assert result.status == "ok"
        assert "任务一" in result.output

    def test_complete_by_integer_id(self):
        h = self._handler()
        h("add", ["任务一"])
        result = h("complete", ["1"])
        assert result.status == "ok"
        assert "1" in result.output

    def test_complete_by_full_text(self):
        h = self._handler()
        h("add", ["搭建分层项目结构"])
        result = h("complete", ["搭建分层项目结构"])
        assert result.status == "ok"

    def test_complete_by_partial_text(self):
        h = self._handler()
        h("add", ["搭建分层项目结构"])
        result = h("complete", ["搭建分层"])
        assert result.status == "ok"

    def test_remove_by_text(self):
        h = self._handler()
        h("add", ["任务一"])
        result = h("remove", ["任务一"])
        assert result.status == "ok"

    def test_complete_no_match_returns_error(self):
        h = self._handler()
        h("add", ["任务一"])
        result = h("complete", ["完全不存在的任务描述xyz"])
        assert result.status == "error"
```

- [ ] **Step 2：确认文本匹配测试失败**

```bash
pytest tests/tools/test_tools.py::TestTodoWrite::test_complete_by_full_text -v
```

期望：`FAILED` with `ValueError: invalid literal for int()`

- [ ] **Step 3：实现 _resolve_ids() 并替换 complete/remove 逻辑**

在 `agent/tools/todo_write.py` 的 `make_handler` 函数内、`_complete_todos` 定义之前插入辅助函数：

```python
    def _resolve_ids(items: list, todos: list) -> set[int]:
        """将 items 解析为 todo ID 集合：先尝试整数转换，失败则按文本子串匹配。"""
        ids: set[int] = set()
        for item in items:
            try:
                ids.add(int(item))
            except (ValueError, TypeError):
                text = str(item).strip()
                for t in todos:
                    if text in t["text"]:
                        ids.add(t["id"])
                        break
        return ids
```

将 `_complete_todos` 中的 `ids = {int(i) for i in items}` 替换为：

```python
        ids = _resolve_ids(items, todos)
```

将 `_remove_todos` 中的 `ids = {int(i) for i in items}` 替换为：

```python
        ids = _resolve_ids(items, _get())
```

同时更新 `SCHEMA` 中 `items` 的 `description`：

```python
"description": "add 时为任务文本列表；complete/remove 时为 ID 列表（整数字符串）或任务文本（按子串匹配）",
```

- [ ] **Step 4：运行测试确认通过**

```bash
pytest tests/tools/test_tools.py::TestTodoWrite -v
```

期望：全部 PASS

- [ ] **Step 5：提交**

```bash
git add agent/tools/todo_write.py tests/tools/test_tools.py
git commit -m "fix(todo_write): accept text descriptions in complete/remove via substring match"
```

---

### Task 5：complete_step 工具

**Files:**
- Create: `agent/tools/complete_step.py`
- Test: `tests/tools/test_complete_step.py`（新建）

**Interfaces:**
- Consumes: `AgentState.current_tracker`（Task 2），`PlanTracker.advance()`（Task 3）
- Produces: `SCHEMA: dict`，`make_handler(state: AgentState) -> Callable`

- [ ] **Step 1：写失败测试**

新建 `tests/tools/test_complete_step.py`：

```python
"""complete_step 工具测试。"""
from __future__ import annotations
import pytest
from agent.core.state import AgentState
from agent.plan.planner import Plan
from agent.plan.tracker import PlanTracker
from agent.tools.complete_step import make_handler


def _state_with_plan(num_steps: int = 2) -> AgentState:
    state = AgentState()
    steps = [{"id": i + 1, "desc": f"步骤{i+1}", "status": "pending"} for i in range(num_steps)]
    plan = Plan(goal="测试目标", steps=steps)
    state.current_tracker = PlanTracker(plan)
    state.current_plan = plan.to_dict()
    return state


class TestCompleteStep:
    def test_no_tracker_returns_error(self):
        state = AgentState()
        h = make_handler(state)
        result = h(step_id=1, status="success")
        assert result.status == "error"
        assert "无活跃计划" in result.error

    def test_success_marks_done_and_starts_next(self):
        state = _state_with_plan(2)
        h = make_handler(state)
        result = h(step_id=1, status="success")
        assert result.status == "ok"
        assert "步骤 2" in result.output
        assert state.current_tracker.plan.steps[0]["status"] == "done"
        assert state.current_tracker.plan.steps[1]["status"] == "running"

    def test_last_step_returns_completion_message(self):
        state = _state_with_plan(1)
        h = make_handler(state)
        result = h(step_id=1, status="success")
        assert result.status == "ok"
        assert "所有计划步骤执行完毕" in result.output

    def test_failed_status_marks_failed(self):
        state = _state_with_plan(2)
        h = make_handler(state)
        result = h(step_id=1, status="failed", note="编译错误")
        assert result.status == "ok"
        assert state.current_tracker.plan.steps[0]["status"] == "failed"

    def test_syncs_current_plan_dict_to_state(self):
        state = _state_with_plan(2)
        h = make_handler(state)
        h(step_id=1, status="success")
        done_step = next(s for s in state.current_plan["steps"] if s["id"] == 1)
        assert done_step["status"] == "done"
```

- [ ] **Step 2：确认测试失败**

```bash
pytest tests/tools/test_complete_step.py -v
```

期望：`FAILED` with `ModuleNotFoundError: No module named 'agent.tools.complete_step'`

- [ ] **Step 3：实现 complete_step.py**

新建 `agent/tools/complete_step.py`：

```python
"""工具：在 plan 模式中完成当前步骤并推进计划。"""
from __future__ import annotations

from agent.core.state import AgentState
from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "complete_step",
    "description": (
        "在 plan 模式执行过程中，完成当前步骤后调用此工具推进计划进度。"
        "工具会更新 TUI 进度面板并返回下一步的描述。"
        "非 plan 模式下调用将返回错误。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "step_id": {
                "type": "integer",
                "description": "刚完成的步骤 ID",
            },
            "status": {
                "type": "string",
                "enum": ["success", "failed"],
                "description": "步骤执行结果",
            },
            "note": {
                "type": "string",
                "description": "可选说明（完成摘要或失败原因）",
            },
        },
        "required": ["step_id", "status"],
    },
}


def make_handler(state: AgentState):
    """返回绑定了 AgentState 的 complete_step handler。"""

    def handler(step_id: int, status: str = "success", note: str = "") -> ToolResult:
        tracker = state.current_tracker
        if tracker is None:
            return ToolResult(
                status="error",
                error="当前无活跃计划，complete_step 仅在 plan 模式执行期间有效",
            )
        step_status = "done" if status == "success" else "failed"
        nxt = tracker.advance(step_id, step_status)
        tracker.write_markdown()
        state.current_plan = tracker.plan.to_dict()

        if nxt:
            return ToolResult(
                status="ok",
                output=(
                    f"步骤 {step_id} 已{'完成' if status == 'success' else '标记为失败'}。"
                    f"下一步 → 步骤 {nxt['id']}: {nxt['desc']}"
                ),
            )
        return ToolResult(
            status="ok",
            output=f"步骤 {step_id} 已完成。所有计划步骤执行完毕。",
        )

    return handler
```

- [ ] **Step 4：运行测试确认通过**

```bash
pytest tests/tools/test_complete_step.py -v
```

期望：全部 PASS

- [ ] **Step 5：提交**

```bash
git add agent/tools/complete_step.py tests/tools/test_complete_step.py
git commit -m "feat(tools): add complete_step tool for explicit plan step advancement"
```

---

### Task 6：build_system_prompt 计划进度注入

**Files:**
- Modify: `agent/memory/prompt_builder.py`
- Test: `tests/memory/test_prompt_builder.py`（新建）

**Interfaces:**
- Consumes: `AgentState.current_tracker`（Task 2）
- `build_system_prompt()` 签名不变

- [ ] **Step 1：写失败测试**

新建 `tests/memory/test_prompt_builder.py`：

```python
"""System prompt builder 计划进度注入测试。"""
from __future__ import annotations
from agent.core.state import AgentState
from agent.memory.working_memory import WorkingMemory
from agent.memory.prompt_builder import build_system_prompt
from agent.plan.planner import Plan
from agent.plan.tracker import PlanTracker


def _tracker(num_steps: int = 3) -> PlanTracker:
    steps = [{"id": i + 1, "desc": f"步骤{i+1}", "status": "pending"} for i in range(num_steps)]
    return PlanTracker(Plan(goal="测试计划", steps=steps))


def test_no_tracker_no_progress_section():
    state = AgentState()
    result = build_system_prompt(state, WorkingMemory())
    assert "计划进度" not in result


def test_tracker_injects_progress_section():
    state = AgentState()
    state.current_tracker = _tracker(2)
    result = build_system_prompt(state, WorkingMemory())
    assert "计划进度" in result
    assert "步骤1" in result
    assert "步骤2" in result


def test_tracker_shows_status_icons():
    state = AgentState()
    t = _tracker(3)
    t.advance(1)  # step1→done, step2→running
    state.current_tracker = t
    result = build_system_prompt(state, WorkingMemory())
    assert "✓" in result   # done
    assert "→" in result   # running
    assert "○" in result   # pending
```

- [ ] **Step 2：确认测试失败**

```bash
pytest tests/memory/test_prompt_builder.py::test_tracker_injects_progress_section -v
```

期望：`FAILED`（`"计划进度"` 不在输出中）

- [ ] **Step 3：实现计划进度注入**

在 `agent/memory/prompt_builder.py` 顶部的常量区（`_MODE_DESC` 之后）新增：

```python
_PLAN_STATUS_ICONS: dict[str, str] = {
    "pending": "○", "running": "→", "done": "✓", "failed": "✗",
}


def _render_plan_progress(tracker) -> str:
    lines = [f"## 当前计划进度（{tracker.plan.goal}）"]
    for s in tracker.plan.steps:
        icon = _PLAN_STATUS_ICONS.get(s.get("status", "pending"), "?")
        lines.append(f"  {icon} 步骤{s['id']}: {s['desc']}")
    return "\n".join(lines)
```

在 `build_system_prompt()` 函数内，`mode_text` 追加之后、`wm_section` 之前插入：

```python
    if state.current_tracker is not None:
        parts.append(f"\n{_render_plan_progress(state.current_tracker)}")
```

- [ ] **Step 4：运行测试确认通过**

```bash
pytest tests/memory/test_prompt_builder.py -v
```

期望：全部 PASS

- [ ] **Step 5：提交**

```bash
git add agent/memory/prompt_builder.py tests/memory/test_prompt_builder.py
git commit -m "feat(prompt): inject plan progress section into system message when plan is active"
```

---

### Task 7：_handle_plan_mode 重构 + TUI reset 调用 + 工具注册

**Files:**
- Modify: `agent/tui/app.py`（三处：`_build_registry`、`_process_input`、`_handle_plan_mode`）
- Modify: `tests/plan/test_plan_execution.py`（删除旧 `TestPlanExecutionLogic`）

**Interfaces:**
- Consumes: Tasks 1–6 全部

- [ ] **Step 1：在 `_build_registry` 注册 complete_step**

在 `agent/tui/app.py` 的 `_build_registry` 函数里，`todo_write` 注册之后加：

```python
    from agent.tools.complete_step import SCHEMA as complete_step_schema
    from agent.tools.complete_step import make_handler as make_complete_step
    registry.register("complete_step", make_complete_step(state), complete_step_schema)
```

- [ ] **Step 2：在 auto/ask 模式入口加 reset_for_task**

在 `agent/tui/app.py` 的 `_process_input` 方法里（约 line 514），找到：

```python
                await loop.run_in_executor(None, lambda: self._loop.run(text))
```

改为：

```python
                self._loop.working_memory.reset_for_task(text)
                await loop.run_in_executor(None, lambda: self._loop.run(text))
```

（注意：两处调用 `self._loop.run(text)` 的位置——原始调用和重试调用——都要在各自前面加 `reset_for_task`，或者把 reset 提到两处调用之前的公共位置。最简单：在 `if self._state.mode == Mode.PLAN:` 的 `else:` 分支开头加一次即可，重试时不需要再 reset。）

实际位置在 `else:` 分支开头（line ~513）：

```python
            else:
                self._loop.working_memory.reset_for_task(text)  # 新增
                try:
                    await loop.run_in_executor(None, lambda: self._loop.run(text))
```

- [ ] **Step 3：重构 _handle_plan_mode**

将 `agent/tui/app.py` 中 `_handle_plan_mode` 里，从 `# 注入计划上下文` 注释（约 line 656，即 `plan_inject = ...` 变量赋值）一直到 `self._renderer.print_status("计划执行完成")` 这一整段（包含旧的 `tracker = PlanTracker(...)`、`while not tracker.is_complete():` 循环和 `finally` 块）**完整替换**为以下实现：

```python
        # 重置任务级工作记忆
        self._loop.working_memory.reset_for_task(user_input)

        # 挂载 PlanTracker
        tracker = PlanTracker(plan, plan_path=plan_path, on_update=self._renderer.render_plan)
        self._state.current_tracker = tracker
        self._state.current_plan = plan.to_dict()

        # 启动第一步（渲染初始进度 ⚙1 ○2 ...）
        if plan.steps:
            plan.steps[0]["status"] = "running"
            tracker.on_update(tracker.plan)

        # 注入执行规则（system 消息，帮助模型理解 complete_step 工具）
        plan_inject = (
            "（系统注入）：计划已确认，正在执行中。请按步骤顺序执行，"
            "完成每个步骤后立即调用 complete_step(step_id, status) 工具推进计划。"
            "遇到无法完成的步骤，调用 complete_step(step_id, status='failed', note='原因')。"
            "不要跳步或提前执行后续步骤。"
        )
        self._loop.messages.append({"role": "system", "content": plan_inject})

        # 构造执行消息
        steps_text = "\n".join(
            f"步骤{s['id']}: {s['desc']}" for s in plan.steps
        )
        plan_msg = (
            f"请执行以下计划：\n\n{steps_text}\n\n"
            f"从步骤 {plan.steps[0]['id']} 开始，完成每步后调用 complete_step。"
        )

        try:
            self._loop.run(plan_msg)
        finally:
            self._state.current_tracker = None
            self._state.current_plan = None
```

同时删除原来的 `while not tracker.is_complete():` 循环和 `tool_failed` 扫描逻辑（约 line 669–701）。

- [ ] **Step 4：删除旧失败判定测试**

在 `tests/plan/test_plan_execution.py` 中删除整个 `TestPlanExecutionLogic` 类（约 line 79–113），这些测试测试的是已被移除的失败扫描逻辑。

- [ ] **Step 5：运行全量测试**

```bash
pytest -x -q
```

期望：全部 PASS

- [ ] **Step 6：提交**

```bash
git add agent/tui/app.py tests/plan/test_plan_execution.py
git commit -m "refactor(plan): single-run plan mode with complete_step tool; remove crude failure detection"
```

---

### Task 8：更新设计文档

**Files:**
- Modify: `docs/design-docs/plan-mode-design.md`

- [ ] **Step 1：更新文档**

将 `docs/design-docs/plan-mode-design.md` 中以下内容替换为新设计：

**组件关系图**（替换旧图）：

```
AgentState.mode == PLAN
    ↓
app.py: _handle_plan_mode(user_input)
    ├── Planner.generate() → (Plan, Path)
    ├── renderer.render_plan(plan)
    ├── 用户审批（y/n/e）
    ├── working_memory.reset_for_task()
    ├── PlanTracker(plan, on_update=renderer.render_plan)
    │       └── state.current_tracker = tracker
    └── loop.run(plan_msg)          ← 单次调用，内部多轮 LLM
            ├── model → complete_step(1, "success")
            │       └── tracker.advance(1) → on_update（一次渲染）
            ├── model → complete_step(2, "success")
            └── model → 无 tool_call → 退出
```

**步骤追踪与执行**（替换旧执行循环设计）：

```
PlanTracker.advance(step_id, status) → 原子性推进：
  1. 将 step_id 设为 status（done/failed）
  2. 将下一个 pending 步骤设为 running
  3. 调用 on_update 一次 → 单次 TUI 渲染
  4. 返回下一步 dict（全部完成时返回 None）

complete_step 工具：
  - 调用 tracker.advance()
  - 写回 Markdown 文件
  - 同步 state.current_plan dict
  - 返回下一步描述给模型
```

**删除**旧的"为什么逐步执行而不是一次执行？"段落，替换为：

```
## 为什么单次 loop.run()？

旧设计每步独立调用 loop.run()，导致：
- 每步重置 _verify_injected，验证门对累积文件重复触发
- 每步注入新用户消息，上下文无谓膨胀

新设计将整个计划作为一次 loop.run()：
- WorkingMemory 跨步骤连续积累，任务结束统一验证
- 模型通过 complete_step 工具显式推进，步骤边界清晰
- system message 每轮重建，含 PlanTracker 实时进度
```

- [ ] **Step 2：确认全量测试通过**

```bash
pytest -q
```

期望：全部 PASS

- [ ] **Step 3：提交**

```bash
git add docs/design-docs/plan-mode-design.md
git commit -m "docs: update plan-mode-design.md to reflect single-run architecture"
```
