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

### 1.2 新结构：事件日志 + 派生快照

```python
@dataclass
class WorkingEvent:
    seq: int
    timestamp: str
    type: str    # 见 1.3 事件类型表
    data: dict   # 事件特定数据，禁止放入完整文件内容或大段命令输出

@dataclass
class WorkingMemory:
    current_goal: str = ""
    events: list[WorkingEvent] = field(default_factory=list)  # 只保留最近事件
    changed_files: list[str] = field(default_factory=list)    # 持久化快照，不能随事件淘汰
    verification_status: str = "unknown"                      # passed/failed/skipped/unavailable/unknown
    last_test: dict | None = None                              # 最后一次验证结果快照
    todo_items: list[dict] = field(default_factory=list)
    full_summary: str = ""
```

`events` 是事实记录；`changed_files`、`verification_status` 和 `last_test` 是从事件投影出的当前状态。
事件达到上限后可以淘汰旧事件，但不能因此丢失快照中的已修改文件和最后验证结果。
原有 `completed_steps`、`key_decisions`、`failed_attempts` 不再作为内部存储字段，改为派生方法，必要时保留兼容属性。

### 1.3 事件类型

| 类型常量 | 触发条件 | data 字段 |
|---------|---------|-----------|
| `FILE_READ` | `read_file` 成功 | `{"path": str}` |
| `FILE_CHANGED` | `write_file` / `edit_file` 成功 | `{"path": str}` |
| `CMD_EXECUTED` | `bash` 成功，非测试命令 | `{"cmd": str, "exit_code": int}` |
| `TEST_PASSED` | `bash` 成功，测试命令，exit_code==0 | `{"cmd": str, "summary": str}` |
| `TEST_FAILED` | `bash` 完成，测试命令，exit_code!=0 | `{"cmd": str, "summary": str}` |
| `TOOL_FAILED` | 任意工具返回 error（测试命令除外） | `{"tool": str, "summary": str}` |
| `USER_APPROVED` | 任意需要确认的操作获用户批准 | `{"action": str, "scope": str}` |
| `USER_REJECTED` | 任意需要确认的操作被用户拒绝 | `{"action": str, "scope": str}` |

> 计划步骤状态仍由 `PlanTracker` 维护，不由 `FILE_CHANGED` 或 LLM 修改 checkbox 推断。计划步骤的完成/失败是执行状态，不是文件事件。

**测试命令检测**：

```python
_TEST_PATTERNS = frozenset({"pytest", "python -m pytest", "unittest", "npm test", "cargo test", "go test", "make test"})

def _is_test_command(cmd: str) -> bool:
    return any(p in cmd for p in _TEST_PATTERNS)
```

**事件上限**：events 超过 `_MAX_EVENTS=50` 时丢弃最旧事件；所有重要的当前状态必须同时写入快照字段。

### 1.4 派生方法

```python
def modified_files(self) -> list[str]:
    """返回持久化快照中的去重、有序修改文件。"""
    return list(self.changed_files)

def _project_event(self, event: WorkingEvent) -> None:
    """根据单个事件更新快照；实现细节不暴露给调用方。"""
    ...

def recent_events(self, limit: int = 10) -> list[WorkingEvent]:
    """返回最近事件，供调试和 prompt 展示。"""
    return self.events[-limit:]

def last_test_result(self) -> dict | None:
    """返回最后一次验证快照；事件被淘汰后仍可用。"""
    return self.last_test

def failed_attempts(self) -> list[WorkingEvent]:
    """最近 5 条失败事件（TEST_FAILED 或 TOOL_FAILED）。"""
    fails = [e for e in self.events if e.type in ("TEST_FAILED", "TOOL_FAILED")]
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

`WorkingEvent` 为 dataclass，可通过 `dataclasses.asdict()` 序列化为 dict。兼容逻辑放在现有 `SessionStore._parse()` 或新增的 `WorkingMemory.from_dict()` 中：

- 有 `events` 字段时读取事件和快照。
- 只有旧字段时，将旧的完成/失败记录转换为兼容事件，并保留可用文本。
- 缺少新字段时使用默认值，不得静默丢弃整个工作记忆。

---

## 模块 2：AgentLoop 事件注入点

### 2.1 loop.py 修改范围

`_execute_tool_calls()` 继续调用 `working_memory.update(tool_name, args, result)`，这个签名保持不变；`update()` 负责生成工具相关事件并更新快照。

### 2.2 executor.py 注入 USER_APPROVED / USER_REJECTED

`ToolExecutor.execute()` 在触发确认回调后，需要通知 WorkingMemory。由于 `ToolExecutor` 不持有 WorkingMemory 的引用，通过新增“决策事件接缝”实现：

**方案**：`ToolExecutor.__init__` 增加可选参数 `on_decision: Callable[[str, str, str], None] | None = None`，在用户批准、拒绝、信任或取消后调用 `on_decision(verdict, action_summary, scope)`。ToolExecutor 只发布决策，不直接依赖 WorkingMemory。

`AgentLoop` 在构造 `ToolExecutor` 时注入：

```python
self.executor = ToolExecutor(
    registry=self.registry,
    state=self.state,
    on_decision=self._record_decision
)
```

`AgentLoop._record_decision(verdict, action, scope)` 将 `approved`、`rejected`、`trusted`、`cancelled` 映射为对应事件；不要把所有非 `approved` 的结果都误记为 `USER_REJECTED`。

`WorkingMemory.emit()` 为新增的公开直接注入方法（不经过 `update()`，供外部直接发布事件）：

```python
def emit(self, event_type: str, data: dict) -> None:
    """直接发布一个事件（不经过 update() 的工具调用分发逻辑）。"""
    self.events.append(WorkingEvent(
        seq=self._next_seq(), timestamp=utc_now(), type=event_type, data=data
    ))
    self._project_event(self.events[-1])
    if len(self.events) > _MAX_EVENTS:
        self.events = self.events[-_MAX_EVENTS:]
```

`update()` 内部也调用 `emit()` 完成事件写入，两者共享同一写入路径。

事件中的 `cmd`、`summary` 和 `action` 必须经过长度限制和敏感信息清理；完整工具输出仍只留在 L1 或日志中，不能未经处理直接注入 system prompt。

---

## 模块 3：Plan 模式重设计——Markdown 文件驱动

### 3.1 核心设计变化：结构化计划 + Markdown 视图

**旧设计**：Planner 生成 JSON 步骤数组，用户通过临时文件编辑 JSON，PlanTracker 管理内存状态机。

**新设计**：Planner 仍生成结构化 `Plan`，同时生成一个 Markdown 视图文件供用户阅读和编辑。结构化 `Plan` 与 `PlanTracker` 是机器执行的权威状态；Markdown 是第一类用户制品，但不由 LLM 自己修改 checkbox 作为完成证据。

这样同时获得可编辑性和确定性：用户可以编辑 Markdown，系统重新解析并校验后更新 `Plan`；步骤只有在执行结果和验证条件满足后才标记完成。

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
- 步骤用 `- [ ]` / `- [x]` 展示状态；状态更新由 `PlanTracker` 写回，不以 LLM 自己修改 checkbox 作为执行证据
- 文件名：`docs/plans/PLAN_{YYYYMMDD_HHMMSS}.md`
- 格式对用户友好，可在任意编辑器修改

每个步骤在内部至少包含 `id`、`desc`、`status`、`verify`（可选）和 `depends_on`（可选）。Markdown 解析时拒绝空步骤、重复步骤和非法状态。

### 3.3 Planner 改造

`Planner.generate()` 签名改为：

```python
def generate(self, user_request: str, messages: list[dict]) -> tuple[Plan, Path]:
    """生成结构化计划及其 Markdown 视图，返回 (plan, plan_path)。"""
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

生成成功后先校验结构化计划，再写入 `docs/plans/PLAN_{timestamp}.md`（目录不存在则创建），返回 `(Plan, Path)`。LLM 输出可以是 Markdown，但必须经过解析和校验，不能把任意文本直接当作计划。

Markdown 解析器只接受约定的标题、步骤 checkbox 和可选背景区，步骤行转换为带稳定 `id` 的结构化步骤；用户编辑后重新解析时保留原有 ID，新增步骤分配新 ID。解析失败或步骤结构改变时拒绝执行并要求重新编辑。

### 3.4 TUI 确认流程改造

旧流程：展示 JSON → 临时文件编辑 → 解析回 JSON

新流程：

```
1. Planner.generate() → 得到结构化 Plan 并写入 docs/plans/PLAN_xxx.md
2. TUI 展示文件内容（前 50 行）+ 文件路径
3. 提示：[y] 开始执行 / [e] 用编辑器打开后按 Enter 确认 / [n] 取消
4. 用户选 [e]：用系统默认编辑器打开文件，等待用户关闭后继续
5. 确认后：PlanTracker 使用结构化 Plan 启动，plan_path 作为可读制品保存
```

### 3.5 AgentLoop 在 Plan 模式的启动

plan 模式执行时，系统在**当前轮次的内部上下文**中注入：

```
（系统注入）：计划已确认。当前计划由 PlanTracker 管理，计划文件为
docs/plans/PLAN_xxx.md。请按当前步骤执行；完成修改后运行该步骤的验证命令，
不要仅通过修改 Markdown checkbox 声明完成。
```

**关键设计：结构化 Plan 是执行跟踪，计划文件是用户可读制品，`todo_write` 是辅助展示。**
LLM 读取计划理解目标；PlanTracker 决定当前步骤和状态；todo 可以由 LLM 维护，但不替代 PlanTracker。

`state.todo_items` 已经存在且被 WorkingMemory 和 Session 持久化，TUI 实时展示当前 todo 列表。这完全复用现有机制，无需新增工具。

### 3.6 PlanTracker 保留为权威状态机

`PlanTracker` 继续管理步骤状态（`pending/running/done/failed`），并可把当前状态渲染回 Markdown：

```python
@dataclass
class PlanTracker:
    plan: Plan
    plan_path: Path

    def current_step(self) -> dict | None: ...
    def start_step(self, step_id: int) -> None: ...
    def complete_step(self, step_id: int) -> None: ...
    def fail_step(self, step_id: int) -> None: ...
    def is_complete(self) -> bool: ...
    def write_markdown(self) -> None: ...
```

步骤完成前必须满足执行成功和验证条件；失败时保留失败原因并允许模型决定重试或继续。`state.todo_items` 只用于 TUI 展示和辅助规划。

### 3.7 Session 字段更新

`Session` 增加 `plan_path: str | None`，同时暂时保留旧的 `plan` 字段读取兼容：

```python
plan_path: str | None = None   # e.g., "docs/plans/PLAN_20260830_143022.md"
```

`/resume` 恢复时，若 `plan_path` 存在且文件仍在工作目录内，则恢复结构化 Plan 和 Tracker 状态；文件不存在时保留已保存的 Plan 快照并提示用户，不得静默从头开始。

### 3.8 Auto 模式与 Todo 步骤

auto 模式**不生成 Markdown 计划文件**，但 system prompt 提示 LLM 可以自行决定是否用 `todo_write` 管理步骤：

```
对于多步骤复杂任务，建议先用 todo_write 列出执行步骤，再逐步完成并标记。
```

无论 plan 还是 auto 模式，TUI 都实时展示 `state.todo_items`，效果等同于 Claude Code 的 "Update Todos" 面板。

### 3.9 TUI Todo 展示改进

当前 todo 项只在工具调用时显示为一次性输出。新设计：在 TUI 输出区的**固定区域**（输入栏上方或折叠面板）实时展示当前 `state.todo_items`，格式：

```
 📋 当前步骤
  [x] 读取 parser.py 了解现有结构
  [x] 添加 ValueError 处理
  [ ] 添加 TypeError 处理
  [ ] 运行 pytest 验证
```

每次 `todo_write` 调用后自动刷新（无需滚动查看）。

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

`todo_write.py` 中将 handler 工厂函数提取为公开 API。工厂可以接收独立的 `TodoStore`（或本地 todo 列表），不要继续接收父 agent 的 `AgentState` 闭包。

### 4.3 子 agent 结果回传

子 agent 的 todo 操作对父 agent 不可见，结果仅通过 `ToolResult.output` 字符串返回。父 agent 自行决定是否将子任务结果合并进自身状态。这明确了语义：子 agent 是**委托执行**，不是**共享状态**。

本设计只保证消息、工作记忆和 todo 隔离；子 agent 仍与父 agent 共享工作目录和文件工具，因此不宣称文件系统隔离。涉及写文件的子任务应继续经过父级权限回调。

---

## 模块 5：ask 模式 diff 预览

### 5.1 现状

`ToolExecutor` 在 ask 模式下展示：`工具名 + 参数摘要`，用户不知道文件会怎么变。

### 5.2 新设计

`write_file` / `edit_file` 在询问用户前，先在内存中计算“完整文件旧内容 → 完整文件新内容”的 unified diff，再将预览插入确认消息。不能只对 `old_string` 和 `new_string` 两个片段做 diff，因为那样没有真实文件行号和上下文。

**`edit_file`**（先读取文件，验证唯一匹配，再计算替换后的完整内容）：

```python
import difflib
new_content = old_content.replace(old_string, new_string, 1)
diff_lines = list(difflib.unified_diff(
    old_content.splitlines(keepends=True),
    new_content.splitlines(keepends=True),
    fromfile="before",
    tofile="after",
    n=2  # 上下文行数
))
diff_preview = "".join(diff_lines[:20])  # 最多展示 20 行，并显示总变更行数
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

将文件读取、替换预览和 unified diff 生成提取为 `FileChangePreview` 模块；`ToolExecutor` 只负责权限策略、调用预览模块和等待用户决策。预览被截断时必须显示“仅显示前 N 行，共 M 行变更”。二进制文件、编码错误和不存在的文件要返回明确的预览状态，而不是继续执行。

**依赖**：`difflib`（标准库），无新依赖。

---

---

## 模块 6：结构化验证闭环

### 6.1 当前问题

主循环终止条件："LLM 不再发起 tool_call"。这只表明模型认为完成了，不表明代码实际可运行。修改了文件但没跑测试的情况下，系统也会正常退出。

### 6.2 验证器与验证门（Verification Gate）

验证逻辑不直接写在 `AgentLoop` 中，抽成可替换的 `Verifier` 模块。它根据修改文件和项目特征选择验证命令，并返回结构化 `VerificationResult`：

```python
@dataclass
class VerificationResult:
    status: str  # passed/failed/skipped/unavailable
    command: str | None
    summary: str
    exit_code: int | None

class Verifier:
    def choose_command(self, changed_files: list[str]) -> str | None: ...
    def run(self, command: str) -> VerificationResult: ...
```

只有“最后一次文件修改发生在最后一次验证之后”时才需要验证；文档、纯查询任务或找不到测试命令时应分别跳过或返回 `unavailable`，不能强行循环。

若需要验证，向下一轮上下文加入带有明确内部标记的验证要求（最多 **1 次**，避免死循环）：

```python
VERIFY_PROMPT = (
    "[系统验证要求]\n"
    "你已修改了以下文件：{files}。\n"
    "结束前请运行相关验证命令；如果项目没有可用测试，请明确说明。\n"
    "最终报告必须包含修改文件、验证命令、验证结果和未验证内容。"
)
```

`_verify_injected: bool = False` 标志防止重复注入。

验证要求应作为 AgentLoop 的内部 pending instruction 参与下一轮 system prompt 构建，不伪装成普通用户意图；如果暂时复用 `messages`，必须使用明确前缀并在压缩和 Session 恢复时保留其语义。

### 6.3 完成报告展示

循环最终结束（无论是否触发了验证门），TUI 根据 WorkingMemory 自动在输出末尾附加完成摘要：

```
─── 完成摘要 ──────────────────────────────────
修改文件（2 个）：
  • agent/tools/executor.py
  • agent/memory/working_memory.py

测试结果：✓ pytest tests/ — 17 个测试通过（0.4s）
未验证修改：无
───────────────────────────────────────────────
```

若 `modified_files()` 为空（纯查询任务），不展示摘要。  
若 `last_test_result()` 为 None 且有改动，显示"⚠ 尚未运行测试"警告。

### 6.4 实现位置

- `agent/verification/`：新增 `Verifier` 和 `VerificationResult`
- `AgentLoop.run()`：在正常结束前调用验证门，最多触发一次
- `AgentLoop._needs_verification()`：新增方法
- `tui/app.py`：`_handle_agent_response()` 末尾附加完成摘要
- 完成摘要的文本生成提取为 `working_memory.completion_summary() -> str`

---

## 实现顺序与依赖关系

```
【阶段 A：WorkingMemory 事件模型】
1. working_memory.py      (WorkingEvent + 新结构 + 派生方法 + emit())
2. session.py             (WorkingMemory.from_dict；旧 Session JSON 兼容)
3. executor.py            (on_decision 回调 + FileChangePreview 接入)
4. verification/          (Verifier + VerificationResult)
5. loop.py                (事件接缝、验证门 + _needs_verification)
6. tui/app.py             (completion_summary 展示)

【阶段 B：Plan 模式重设计】
7. plan/planner.py        (结构化 Plan + Markdown 视图；输出解析和校验)
8. plan/tracker.py        (保留状态机，增加 Markdown 读写适配)
9. memory/session.py      (增加 plan_path，保留旧 plan 读取兼容)
10. memory/prompt_builder.py (plan_path 提示；auto 模式 todo 建议)
11. tui/app.py             (计划编辑流程 + Todo 固定面板展示)

【阶段 C：Subagent 隔离】
12. todo_write.py         (提取 TodoStore / make_handler 工厂函数)
13. subagent/runner.py    (本地 todo 注册替换，并记录共享工作区限制)

【阶段 D：测试更新】
14. tests/memory/test_working_memory.py (事件、快照、兼容反序列化)
15. tests/memory/test_compressor.py    (适配新 WorkingMemory 结构)
16. tests/plan/test_plan_tracker.py    (Markdown 解析和状态机)
17. tests/verification/                (验证门和结果分类)
18. tests/tools/test_executor.py        (diff、决策事件、拒绝路径)
```

阶段 A 是其他所有阶段的基础，必须先完成并通过测试。B/C 可以并行开发，但 B 依赖 A 的 WorkingMemory 结构。Plan Markdown 改造必须在旧 JSON Session 兼容测试通过后进行。

---

## 不在本次范围内

- session.py 每次工具完成后的检查点保存——本次只做格式兼容，检查点机制留待后续
- executor.py `shell=True` 的完整替换——本次只记录风险，不宣称 bash 已沙盒化
- 统一操作风险模型（read=safe, write=medium, bash=depends）——实现量大
- 面试用评测表——文档任务，不是代码任务

---

## 成功标准

**阶段 A**
1. `pytest` 全部通过（当前 177 passed，不得减少）
2. `WorkingMemory.events` 序列化后可通过 Session JSON 往返
3. `to_system_prompt_section()` 输出包含 modified_files、test_result、key_decisions
4. ask 模式下 write_file/edit_file 显示真实文件级 unified diff，并标记截断
5. 修改文件后 LLM 未验证就结束 → 验证门最多自动注入一次
6. 完成摘要：有改动时展示修改文件、验证状态和未验证内容

**阶段 B**
7. `Planner.generate()` 同时返回合法结构化 Plan 和 `docs/plans/` Markdown 视图
8. TUI 展示计划文件内容并支持 `[y/e/n]` 三种响应
9. plan 模式执行时，LLM 收到计划文件引用，但 PlanTracker 仍是步骤状态权威
10. TUI 固定区域实时展示 `state.todo_items`

**阶段 C**
11. 子 agent 调用 todo_write 后，父 agent 的 todo_items 不变；文档明确共享工作区风险
