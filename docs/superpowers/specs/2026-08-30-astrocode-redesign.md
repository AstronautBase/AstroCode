# AstroCode 再设计规格文档

**日期**：2026-08-30  
**状态**：待实现  
**范围**：WorkingMemory 事件模型 + AgentLoop 注入 + Plan schema 扩展 + Subagent 隔离修复 + ask 模式 diff 预览

---

## 背景与目标

AstroCode 已完成全部 34 个基础 ticket，具备完整的 coding agent 骨架。当前设计叙事是：

> 控制平面（ToolExecutor 权限门）与执行平面（工具本地执行）分离，LLM 只提出意图，系统决定是否执行。

但目前缺乏"**结果感知**"：LLM 不知道改了哪些文件、测试是否通过、用户批准了什么。WorkingMemory 的 `completed_steps` 只是工具调用字符串列表，`key_decisions` 从不被填充。

**再设计目标**：升级为"**有状态感知的 coding agent**"——LLM 在每一步都能从 system prompt 中读到：已修改文件、最新测试状态、失败尝试、用户决策记录。

---

## 模块 1：WorkingMemory 事件模型

### 1.1 现状

```python
@dataclass
class WorkingMemory:
    current_goal: str = ""
    completed_steps: list[str]   # "edit_file(foo.py)" — 没有语义
    key_decisions: list[str]     # 永远为空
    failed_attempts: list[str]   # "bash(pytest)" — 没有结构
    todo_items: list[dict]
    full_summary: str
```

### 1.2 新结构

```python
@dataclass
class WorkingEvent:
    type: str    # 见 1.3 事件类型表
    data: dict   # 事件特定数据

@dataclass
class WorkingMemory:
    current_goal: str = ""
    events: list[WorkingEvent] = field(default_factory=list)  # 上限 _MAX_EVENTS=50
    todo_items: list[dict] = field(default_factory=list)
    full_summary: str = ""
```

删除 `completed_steps`、`key_decisions`、`failed_attempts` 三个字段，改为从 `events` 派生。

### 1.3 事件类型

| 类型常量 | 触发条件 | data 字段 |
|---------|---------|-----------|
| `FILE_READ` | `read_file` 成功 | `{"path": str}` |
| `FILE_CHANGED` | `write_file` / `edit_file` 成功 | `{"path": str}` |
| `CMD_EXECUTED` | `bash` 成功，非测试命令 | `{"cmd": str, "exit_code": int}` |
| `TEST_PASSED` | `bash` 成功，测试命令，exit_code==0 | `{"cmd": str, "summary": str}` |
| `TEST_FAILED` | `bash` 完成，测试命令，exit_code!=0 | `{"cmd": str, "summary": str}` |
| `USER_APPROVED` | ask 模式用户批准执行 | `{"action": str}` |
| `USER_REJECTED` | ask 模式用户拒绝执行 | `{"action": str}` |

> `PLAN_STEP_DONE` / `PLAN_STEP_FAILED` 不再需要：计划文件 `- [x]` 本身即进度状态，FILE_CHANGED 事件已覆盖文件更新记录。

**测试命令检测**：

```python
_TEST_PATTERNS = frozenset({"pytest", "python -m pytest", "unittest", "npm test", "cargo test", "go test", "make test"})

def _is_test_command(cmd: str) -> bool:
    return any(p in cmd for p in _TEST_PATTERNS)
```

**事件上限**：events 超过 `_MAX_EVENTS=50` 时，丢弃最旧的（保留最近 50 条），与原有 `_MAX_ITEMS=20` 逻辑一致。

### 1.4 派生方法

```python
def modified_files(self) -> list[str]:
    """去重、有序的已修改文件路径（FILE_CHANGED 事件）。"""
    seen, result = set(), []
    for e in self.events:
        if e.type == "FILE_CHANGED":
            p = e.data.get("path", "")
            if p and p not in seen:
                seen.add(p)
                result.append(p)
    return result

def last_test_result(self) -> WorkingEvent | None:
    """最后一条 TEST_PASSED 或 TEST_FAILED 事件。"""
    for e in reversed(self.events):
        if e.type in ("TEST_PASSED", "TEST_FAILED"):
            return e
    return None

def failed_attempts(self) -> list[WorkingEvent]:
    """最近 5 条失败事件（TEST_FAILED）。"""
    fails = [e for e in self.events if e.type == "TEST_FAILED"]
    return fails[-5:]

def key_decisions(self) -> list[WorkingEvent]:
    """最近 5 条用户决策（USER_APPROVED + USER_REJECTED）。"""
    decisions = [e for e in self.events if e.type in ("USER_APPROVED", "USER_REJECTED")]
    return decisions[-5:]
```

### 1.5 update() 签名不变

```python
def update(self, tool_name: str, tool_args: dict, result: ToolResult) -> None:
```

调用方（`AgentLoop._execute_tool_calls`）无需修改。内部按 tool_name 和 result 分发到对应事件。

### 1.6 to_system_prompt_section() 新输出

```
## 工作记忆

当前目标：为 executor.py 添加 diff 预览

已修改文件：
- agent/tools/executor.py
- agent/memory/working_memory.py

测试状态：✓ pytest tests/ — 通过（15 个测试，0.3s）
[或] ✗ pytest tests/test_foo.py — 失败（最后 3 行输出）

关键决策（最近 3 条）：
- [批准] edit_file(agent/core/loop.py)
- [拒绝] bash(rm -rf logs/)

失败尝试（最近 3 条）：
- pytest tests/test_memory.py — AssertionError: WorkingMemory.events
```

### 1.7 序列化兼容性

`WorkingEvent` 为 dataclass，可通过 `dataclasses.asdict()` 序列化为 dict。Session JSON 中旧格式（含 `completed_steps` 等字段）反序列化时，`Session.from_dict()` 检测到无 `events` 字段时返回空 `WorkingMemory`，不报错。

---

## 模块 2：AgentLoop 事件注入点

### 2.1 loop.py 修改范围

`_execute_tool_calls()` 不需要修改——它调用 `working_memory.update(tool_name, args, result)`，这个签名保持不变。

### 2.2 executor.py 注入 USER_APPROVED / USER_REJECTED

`ToolExecutor.execute()` 在触发确认回调后，需要通知 WorkingMemory。由于 `ToolExecutor` 不持有 WorkingMemory 的引用，通过新增回调参数实现：

**方案**：`ToolExecutor.__init__` 增加可选参数 `on_decision: Callable[[str, str], None] | None = None`，在用户批准或拒绝后调用 `on_decision("approved"/"rejected", action_summary)`。

`AgentLoop` 在构造 `ToolExecutor` 时注入：

```python
self.executor = ToolExecutor(
    registry=self.registry,
    state=self.state,
    on_decision=lambda verdict, action: self.working_memory.emit(
        "USER_APPROVED" if verdict == "approved" else "USER_REJECTED",
        {"action": action}
    )
)
```

`WorkingMemory.emit()` 为新增的公开直接注入方法（不经过 `update()`，供外部直接发布事件）：

```python
def emit(self, event_type: str, data: dict) -> None:
    """直接发布一个事件（不经过 update() 的工具调用分发逻辑）。"""
    self.events.append(WorkingEvent(type=event_type, data=data))
    if len(self.events) > _MAX_EVENTS:
        self.events = self.events[-_MAX_EVENTS:]
```

`update()` 内部也调用 `emit()` 完成事件写入，两者共享同一写入路径。

---

## 模块 3：Plan 模式重设计——Markdown 文件驱动

### 3.1 核心设计变化

**旧设计**：Planner 生成 JSON 步骤数组，用户通过临时文件编辑 JSON，PlanTracker 管理内存状态机。

**新设计**：Planner 生成 **Markdown 计划文件**（存于 `docs/plans/`），用户直接编辑该文件，LLM 读取文件并**自己管理进度**（用 `edit_file` 将 `- [ ]` 改为 `- [x]`）。

计划文件是这次执行的**第一类制品**，而非中间状态。

### 3.2 计划文件格式

```markdown
# 任务：{goal}

## 步骤

- [ ] 阅读 src/parser.py 了解现有结构
- [ ] 为 parse() 函数添加 ValueError 和 TypeError 处理
- [ ] 在 tests/test_parser.py 添加错误处理测试
- [ ] 运行 `pytest tests/` 验证修改不引入回归

## 背景

{planner 生成的任务背景说明，可选}
```

规则：
- 步骤用 `- [ ]` 标记，完成后 LLM 用 `edit_file` 改为 `- [x]`
- 文件名：`docs/plans/PLAN_{YYYYMMDD_HHMMSS}.md`
- 格式对用户友好，可在任意编辑器修改

### 3.3 Planner 改造

`Planner.generate()` 签名改为：

```python
def generate(self, user_request: str, messages: list[dict]) -> Path:
    """生成 Markdown 计划文件，返回文件路径。"""
```

system prompt（`PLAN_SYSTEM`）改为要求输出 Markdown：

```
你是计划生成助手。用户提出任务后，用以下 Markdown 格式输出计划，不包含其他内容：

# 任务：{任务标题}

## 步骤

- [ ] 步骤一描述
- [ ] 步骤二描述
...

## 背景（可选）

对任务的背景说明。

规则：
- 步骤应具体可执行（不超过 8 步）
- 涉及代码修改的步骤后，建议添加验证步骤（运行测试命令）
- 不要包含 JSON 或其他格式
```

生成成功后写入 `docs/plans/PLAN_{timestamp}.md`（目录不存在则创建），返回 `Path`。

### 3.4 TUI 确认流程改造

旧流程：展示 JSON → 临时文件编辑 → 解析回 JSON

新流程：

```
1. Planner.generate() → 写入 docs/plans/PLAN_xxx.md
2. TUI 展示文件内容（前 50 行）+ 文件路径
3. 提示：[y] 开始执行 / [e] 用编辑器打开后按 Enter 确认 / [n] 取消
4. 用户选 [e]：用系统默认编辑器打开文件，等待用户关闭后继续
5. 确认后：AgentLoop 以 plan_path 启动
```

### 3.5 AgentLoop 在 Plan 模式的启动

plan 模式执行时，系统在**首轮 user message** 中注入计划文件引用：

```
（系统）：计划已生成，请读取 docs/plans/PLAN_xxx.md，
按步骤执行，完成每步后用 edit_file 将该步骤的 `- [ ]` 改为 `- [x]`。
```

同时 system prompt 的"当前模式"部分变为：

```
当前模式：plan
计划文件：docs/plans/PLAN_20260830_143022.md（还剩 3 步未完成）
```

LLM 需要自己 `read_file` 读取计划文件，执行每步，再 `edit_file` 打勾。这完全利用已有工具，无需新增工具。

### 3.6 PlanTracker 简化

旧 `PlanTracker` 是步骤状态机（`pending/running/done/failed`）。新设计大幅简化：

```python
@dataclass
class PlanTracker:
    plan_path: Path

    def is_complete(self) -> bool:
        """所有步骤已完成（无 `- [ ]`）。"""
        try:
            return "- [ ]" not in self.plan_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return True

    def uncompleted_count(self) -> int:
        """剩余未完成步骤数。"""
        try:
            return self.plan_path.read_text(encoding="utf-8").count("- [ ]")
        except FileNotFoundError:
            return 0
```

`prompt_builder.py` 调用 `tracker.uncompleted_count()` 在 system prompt 中显示剩余步骤数。

旧的 `start_step()` / `complete_step()` / `fail_step()` / `current_step()` 方法**全部删除**。

### 3.7 Session 字段更新

`Session.plan` 从 `dict | None` 改为 `plan_path: str | None`（存储计划文件相对路径）：

```python
plan_path: str | None = None   # e.g., "docs/plans/PLAN_20260830_143022.md"
```

`/resume` 恢复时，若 `plan_path` 存在且文件未完成，system prompt 自动带入计划文件引用。

### 3.8 Auto 模式的计划支持

auto 模式**不强制生成计划文件**，但 system prompt 加入提示：

```
对于多步骤复杂任务，建议先用 write_file 创建 docs/plans/PLAN_xxx.md
列出执行步骤（使用 `- [ ]` 格式），再按计划执行并逐步打勾。
```

LLM 自行判断是否需要创建计划文件。无需 TUI 层干预。

---

## 模块 4：Subagent todo 隔离

### 4.1 现状问题

`todo_write` handler 是绑定父 agent `state.todo_items` 的闭包。子 agent 调用 `todo_write` 时，直接修改父 agent 的 todo 列表，违反"隔离的执行上下文"设计目标。

### 4.2 修复方案

`SubagentRunner` 构建子注册表时，用本地 todo 列表**替换**（而非继承）`todo_write` handler：

```python
# agent/subagent/runner.py

def _build_child_registry(self) -> ToolRegistry:
    child = self.registry.without("dispatch_subagent")
    local_todos: list[dict] = []
    # 重新注册 todo_write，绑定本地状态
    # ToolRegistry.replace() 若不存在则需新增（先 without 再 register 也可）
    from agent.tools.todo_write import SCHEMA as TODO_SCHEMA, make_handler
    child = child.without("todo_write")
    child.register("todo_write", make_handler(local_todos), TODO_SCHEMA)
    return child
```

`todo_write.py` 中将 handler 工厂函数 `make_handler(todo_items)` 提取为公开 API（目前可能是闭包，需要重构为可复用的工厂）。

### 4.3 子 agent 结果回传

子 agent 的 todo 操作对父 agent 不可见，结果仅通过 `ToolResult.output` 字符串返回。父 agent 自行决定是否将子任务结果合并进自身状态。这明确了语义：子 agent 是**委托执行**，不是**共享状态**。

---

## 模块 5：ask 模式 diff 预览

### 5.1 现状

`ToolExecutor` 在 ask 模式下展示：`工具名 + 参数摘要`，用户不知道文件会怎么变。

### 5.2 新设计

`write_file` / `edit_file` 在询问用户前，生成 unified diff 插入确认消息：

**`edit_file`**（old_string → new_string，无需读文件）：

```python
import difflib
diff_lines = list(difflib.unified_diff(
    old_string.splitlines(keepends=True),
    new_string.splitlines(keepends=True),
    fromfile="before",
    tofile="after",
    n=2  # 上下文行数
))
diff_preview = "".join(diff_lines[:20])  # 最多展示 20 行 diff
```

**`write_file`**（若文件已存在，读取当前内容做对比；新文件显示行数）：

```python
if path.exists():
    old_content = path.read_text(encoding="utf-8", errors="replace")
    # 同上生成 diff
else:
    diff_preview = f"[新建文件，共 {content.count(chr(10)) + 1} 行]"
```

确认消息格式：

```
[edit_file] agent/tools/executor.py

  --- before
  +++ after
  @@ -45,6 +45,7 @@
  -    if state.mode == Mode.ASK:
  +    if state.mode in (Mode.ASK, Mode.PLAN):

执行此操作？[y/n/a(始终)]
```

### 5.3 实现位置

`executor.py` 的 `_build_confirm_message(tool_name, args)` 方法（当前可能是内联逻辑）提取为独立方法，`edit_file` / `write_file` 分支生成 diff。

**依赖**：`difflib`（标准库），无新依赖。

---

## 实现顺序与依赖关系

```
1. working_memory.py      (WorkingEvent + 新结构 + 派生方法 + emit())
2. executor.py            (on_decision 回调 + diff 预览)
3. loop.py                (ToolExecutor 构造注入 on_decision)
4. todo_write.py          (提取 make_handler(todo_items) 工厂函数)
5. subagent/runner.py     (本地 todo 注册替换)
6. plan/planner.py        (PLAN_SYSTEM 改为 Markdown 输出；generate() 返回 Path)
7. plan/tracker.py        (简化为 PlanTracker(plan_path)，删除状态机方法)
8. memory/session.py      (plan: dict|None → plan_path: str|None)
9. memory/prompt_builder.py (计划文件剩余步骤数；auto 模式建议)
10. tui/app.py            (plan 模式 TUI 流程：展示文件 → [y/e/n])
11. tests/ 更新           (test_compressor.py + 新增 test_plan_tracker.py)
```

第 1 步是其他所有步骤的基础，必须先完成并通过测试。步骤 6-10 是 Plan 模式改造，可以并行设计但需按序集成。

---

## 不在本次范围内

- session.py 检查点保存——复杂度高，风险大，留待后续
- executor.py `shell=True` 安全性——不在本次范围
- 统一操作风险模型（read=safe, write=medium, bash=depends）——实现量大
- 面试用评测表——文档任务，不是代码任务

---

## 成功标准

1. `pytest` 全部通过（当前 177 passed，不得减少）
2. `WorkingMemory.events` 序列化后可通过 Session JSON 往返
3. `to_system_prompt_section()` 输出包含 modified_files、test_result、key_decisions
4. ask 模式下 write_file/edit_file 显示 diff 而非裸参数
5. 子 agent 调用 todo_write 后，父 agent 的 todo_items 不变
6. plan 模式：`Planner.generate()` 写出合法 Markdown 文件到 `docs/plans/`
7. plan 模式：TUI 展示计划文件内容并支持 [y/e/n] 三种响应
8. plan 模式：LLM 执行后，计划文件中的 `- [ ]` 被正确改为 `- [x]`（端到端验证）
9. `PlanTracker.is_complete()` 在所有 `- [ ]` 消失后返回 True
