# Plan 模式重设计规格文档

**日期**：2026-08-30  
**状态**：待实现  
**范围**：Plan 模式单次 run 重构 + WorkingMemory 任务边界隔离 + complete_step 工具 + PlanTracker.advance() + todo_write 契约修复 + 步骤失败判断修复

---

## 背景与问题

当前 plan 模式将一个完整计划拆成多次 `loop.run()` 调用，每步作为独立的用户消息注入。这导致三个根本问题：

### 问题 1：状态跨步骤污染

`loop.run()` 每次重置 `_verify_injected = False` 和 `step_count = 0`，但 **不重置** `WorkingMemory.changed_files`、`current_revision`、`verified_revision`。

结果：步骤 1 修改的文件仍在步骤 2 的 `changed_files` 里，步骤 2 开始时 `_verify_injected = False`，验证门对步骤 1 的文件再次触发。

### 问题 2：状态跨任务污染

多次用户请求之间，`WorkingMemory` 不重置。任务 A 的 `changed_files`、`verified_revision` 携带进任务 B，验证门验证了错误的文件集。

### 问题 3：步骤失败判断粗糙

```python
tool_failed = any(
    m.get("role") == "tool" and "[错误]" in m.get("content", "")
    for m in new_msgs
)
```

任何工具错误（包括探索性 `read_file` 找不到文件）都导致步骤失败。实际上步骤 1 已成功创建目录，却因为模型顺带读了一个不存在的文件而被标记为失败。

### 问题 4：todo_write 契约不一致

Schema 描述 `items` 为"任务描述或 ID 列表"，但 handler 对 `complete`/`remove` 执行 `int(i)`，期望整数 ID。模型发送文本描述时崩溃：`invalid literal for int() with base 10: '搭建分层项目结构...'`

---

## 设计目标

1. Plan 模式整个计划作为一次 `loop.run()`，状态全程连续
2. 每次顶层用户请求重置任务级工作记忆，跨任务不再污染
3. 步骤完成由模型显式调用工具标记，TUI 实时更新，单次渲染
4. `todo_write` 兼容文本匹配，不再崩溃

---

## 模块 1：WorkingMemory 任务边界

### 1.1 新增 `reset_for_task()`

```python
def reset_for_task(self, goal: str) -> None:
    """重置任务级字段，保留跨任务状态（full_summary、todo_items）。"""
    self.current_goal = goal
    self.changed_files = []
    self.current_revision = 0
    self.verified_revision = -1
    self.verification_status = "unknown"
    self.last_test = None
    # 保留：full_summary（压缩摘要）、todo_items（跨任务任务列表）
    # 事件日志也清空，历史由 full_summary 承载
    self.events = []
    self._seq = 0
```

### 1.2 调用时机

在 TUI 的两个入口处各调用一次，在调用 `loop.run()` 之前：

- `_handle_user_input()`（auto/ask 模式）
- `_handle_plan_mode()`（plan 模式）

**不在** plan 步骤循环内调用，整个计划共享同一个任务上下文。

---

## 模块 2：AgentState 持有 PlanTracker

### 2.1 现状问题

`PlanTracker` 仅活在 `_handle_plan_mode()` 局部作用域，`loop.run()` 内部的工具无法访问它。

### 2.2 变更

在 `AgentState` 增加字段：

```python
# state.py
from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from agent.plan.tracker import PlanTracker

@dataclass
class AgentState:
    ...
    current_tracker: "PlanTracker | None" = field(default=None, repr=False)
```

使用 `TYPE_CHECKING` 避免循环导入（`tracker.py` 不依赖 `state.py`）。

`_handle_plan_mode()` 中：

```python
tracker = PlanTracker(plan, plan_path=plan_path, on_update=self._renderer.render_plan)
self._state.current_tracker = tracker   # 挂上去
# ...执行计划...
self._state.current_tracker = None      # finally 里清理
```

---

## 模块 3：PlanTracker.advance()

### 3.1 问题

分两次调用 `complete_step(N)` + `start_step(N+1)` 会触发两次 `on_update`，输出区连续出现两个 Rich 面板。

### 3.2 新增原子方法

```python
def advance(self, step_id: int, status: StepStatus = "done") -> dict | None:
    """
    原子性地：将 step_id 设为 status，将下一个 pending 步骤设为 running。
    只触发一次 on_update（一次渲染）。
    返回下一步的 dict，若全部完成则返回 None。
    """
    for step in self.plan.steps:
        if step["id"] == step_id:
            step["status"] = status
            break
    nxt = self.current_step()   # 第一个仍为 pending 的步骤
    if nxt:
        nxt["status"] = "running"
    self.on_update(self.plan)   # 单次渲染
    return nxt
```

原有 `complete_step()` / `fail_step()` / `start_step()` 保留不删，供现有调用方和测试使用。

### 3.3 第一步的启动

`_handle_plan_mode()` 在调用 `loop.run()` 前手动启动第一步：

```python
if plan.steps:
    plan.steps[0]["status"] = "running"
    tracker.on_update(tracker.plan)   # 渲染初始状态：⚙1 ○2 ○3
```

---

## 模块 4：complete_step 工具

### 4.1 文件

新建 `agent/tools/complete_step.py`，约 40 行。

### 4.2 Schema

```python
SCHEMA = {
    "name": "complete_step",
    "description": (
        "在 plan 模式中，完成当前步骤后调用此工具推进计划。"
        "工具会更新进度面板并告知下一步内容。"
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
                "description": "步骤结果",
            },
            "note": {
                "type": "string",
                "description": "可选说明（失败原因或完成摘要）",
            },
        },
        "required": ["step_id", "status"],
    },
}
```

### 4.3 Handler 工厂

```python
def make_handler(state: AgentState):
    def handler(step_id: int, status: str = "success", note: str = "") -> ToolResult:
        tracker = state.current_tracker
        if tracker is None:
            return ToolResult(status="error", error="当前无活跃计划，complete_step 仅在 plan 模式下有效")

        step_status = "done" if status == "success" else "failed"
        nxt = tracker.advance(step_id, step_status)
        tracker.write_markdown()
        # 同步 dict 快照供 session 持久化
        state.current_plan = tracker.plan.to_dict()

        if nxt:
            return ToolResult(
                status="ok",
                output=f"步骤 {step_id} 已{'完成' if status == 'success' else '失败'}。"
                       f"下一步 → 步骤 {nxt['id']}: {nxt['desc']}"
            )
        return ToolResult(status="ok", output=f"步骤 {step_id} 已完成。所有计划步骤执行完毕。")

    return handler
```

### 4.4 注册

在 `agent/tui/app.py` 的 `_build_registry()` 中注册：

```python
from agent.tools.complete_step import SCHEMA as complete_step_schema, make_handler as make_complete_step
registry.register(complete_step_schema, make_complete_step(self._state))
```

---

## 模块 5：_handle_plan_mode 重构

### 5.1 变更概述

从"for-loop 多次 run()"改为"一次 run()"。

### 5.2 新流程

```python
def _handle_plan_mode(self, user_input: str) -> None:
    # 1. 生成并审批计划（不变）
    plan, plan_path = planner.generate(...)
    # ... 展示 + [y/e/n] 审批 ...

    # 2. 重置任务级工作记忆
    self._loop.working_memory.reset_for_task(user_input)

    # 3. 挂载 PlanTracker
    tracker = PlanTracker(plan, plan_path=plan_path, on_update=self._renderer.render_plan)
    self._state.current_tracker = tracker
    self._state.current_plan = plan.to_dict()

    # 4. 启动第一步（渲染初始进度）
    if plan.steps:
        plan.steps[0]["status"] = "running"
        tracker.on_update(tracker.plan)

    # 5. 构造执行消息
    steps_text = "\n".join(
        f"步骤{s['id']}: {s['desc']}" for s in plan.steps
    )
    plan_msg = (
        f"请执行以下计划，步骤已在进度面板中显示。\n\n"
        f"{steps_text}\n\n"
        f"规则：\n"
        f"- 按步骤顺序执行，完成每步后立即调用 complete_step(step_id, status)\n"
        f"- complete_step 会告知你下一步内容\n"
        f"- 遇到无法完成的步骤，调用 complete_step(step_id, status='failed', note='原因')\n"
        f"- 不要跳步或提前执行后续步骤\n"
        f"从步骤 {plan.steps[0]['id']} 开始。"
    )

    try:
        # 6. 单次 run — 内部多轮 LLM 调用，直到所有步骤完成
        self._loop.run(plan_msg)
    finally:
        self._state.current_tracker = None
        self._state.current_plan = None
```

### 5.3 移除的代码

- `while not tracker.is_complete():` for-loop
- `tracker.start_step()` / `tracker.complete_step()` / `tracker.fail_step()` 在 TUI 里的直接调用
- `tool_failed = any("[错误]" in ...)` 失败扫描
- 每步注入的 `"[步骤 N]"` 用户消息

---

## 模块 6：System Prompt 计划进度

### 6.1 在 build_system_prompt 中注入

当 `state.current_tracker` 非空时，在模式说明后插入进度段落：

```python
# prompt_builder.py
if state.current_tracker is not None:
    parts.append(f"\n{_render_plan_progress(state.current_tracker)}")
```

```python
def _render_plan_progress(tracker) -> str:
    STATUS_ICONS = {"pending": "○", "running": "→", "done": "✓", "failed": "✗"}
    lines = [f"## 计划进度（{tracker.plan.goal}）"]
    for s in tracker.plan.steps:
        icon = STATUS_ICONS.get(s["status"], "?")
        lines.append(f"  {icon} 步骤{s['id']}: {s['desc']}")
    return "\n".join(lines)
```

模型在每轮 LLM 调用时都能从 system message 看到最新进度，不依赖记忆。

---

## 模块 7：todo_write 契约修复

### 7.1 问题

`complete` / `remove` 执行 `int(i)`，模型发文本时崩溃。

### 7.2 修复：文本匹配降级

```python
def _resolve_ids(items: list, todos: list) -> set[int]:
    """将 items 解析为 ID 集合：先尝试整数转换，失败则按文本子串匹配。"""
    ids = set()
    for item in items:
        try:
            ids.add(int(item))
        except (ValueError, TypeError):
            # 文本匹配：找第一个包含该文本的未完成项
            text = str(item).strip()
            for t in todos:
                if text in t["text"]:
                    ids.add(t["id"])
                    break
    return ids
```

`_complete_todos` 和 `_remove_todos` 改用 `_resolve_ids()`。

Schema 的 `items` 描述更新为：
> "ID 列表（整数）或任务文本列表。推荐使用 ID；传文本时按子串匹配第一个。"

---

## 数据流全景（单次 plan run）

```
_handle_plan_mode():
  reset_for_task()           → WorkingMemory 清零
  tracker = PlanTracker()
  state.current_tracker = tracker
  plan.steps[0].status = "running" → render: ⚙1 ○2 ○3

loop.run(plan_msg):
  system msg: 角色 + 模式 + WorkingMemory(空) + 计划进度(⚙1)
  messages: [user: plan_msg]

  LLM call 1: 决策步骤1要做什么
  → tool: write_file(foo.cpp)
    WorkingMemory: changed_files=[foo.cpp], revision=1

  LLM call 2:
  system msg: ... + changed_files=[foo.cpp] + 计划进度(⚙1)
  → tool: complete_step(1, "success")
    tracker.advance(1, "done"):
      步骤1 → done，步骤2 → running
      on_update → render: ✓1 ⚙2 ○3  （单次渲染）
    返回: "步骤1完成。下一步 → 步骤2: ..."

  LLM call 3:
  system msg: ... + 计划进度(✓1 ⚙2 ○3)
  → tool: write_file(bar.cpp)
    WorkingMemory: changed_files=[foo.cpp, bar.cpp], revision=2

  ... （步骤2完成，步骤3同理）

  LLM call N: complete_step(3, "success")
    tracker.advance(3, "done") → 全部 done，返回 None
    返回: "所有步骤执行完毕"

  LLM call N+1: 无 tool_call，返回总结文本
    _needs_verification(): revision=3, verified=-1 → True
    注入验证要求，_verify_injected = True

  LLM call N+2: 调用 verify_project
    verified_revision = 3

  LLM call N+3: 无 tool_call
    _needs_verification(): 3 < 3 → False
    return text  ← loop.run() 退出

finally:
  state.current_tracker = None
  state.current_plan = None
```

---

## 不在本次范围内

- 上下文压缩策略优化（现有 compressor 已处理）
- Plan 步骤级别的验证（每步有独立 verify 命令）
- 步骤 `success_criteria` 字段（Planner 生成计划的质量问题，单独处理）
- Windows Shell 信息注入到 system prompt（独立改动，不依赖本次）

---

## 改动文件清单

| 文件 | 类型 | 说明 |
|---|---|---|
| `agent/memory/working_memory.py` | 修改 | 新增 `reset_for_task()` |
| `agent/core/state.py` | 修改 | 新增 `current_tracker` 字段 |
| `agent/plan/tracker.py` | 修改 | 新增 `advance()` 方法 |
| `agent/tools/complete_step.py` | 新增 | `SCHEMA` + `make_handler(state)` |
| `agent/tools/todo_write.py` | 修改 | `_resolve_ids()` 文本匹配降级 |
| `agent/tui/app.py` | 修改 | `_handle_plan_mode` 重构 + `_handle_user_input` 加 reset + 注册 complete_step |
| `agent/memory/prompt_builder.py` | 修改 | 注入计划进度段落 |
| `tests/` | 修改/新增 | 覆盖上述变更的测试 |
