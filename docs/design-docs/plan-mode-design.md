# Plan 模式设计文档（T-12/T-13/T-14）

## 概述

Plan 模式是 AstroCode 三模式系统中最结构化的执行方式。用户输入任务后，agent 首先生成一个 JSON 计划并呈现给用户审批，用户确认（或编辑）后逐步执行每个步骤，并实时展示步骤状态。

---

## 组件关系

```
AgentState.mode == PLAN
    ↓
app.py: _handle_plan_mode(user_input)
    ├── Planner.generate() → (Plan, Path)
    ├── renderer.render_plan(plan)
    ├── 用户审批（y/n/e）
    │   └── 'e': $EDITOR 编辑 → Markdown 重新解析
    ├── working_memory.reset_for_task()
    ├── PlanTracker(plan, on_update=renderer.render_plan)
    │       └── state.current_tracker = tracker
    └── loop.run(plan_msg)          ← 单次调用，内部多轮 LLM
            ├── model → complete_step(1, "success")
            │       └── tracker.advance(1) → on_update（一次渲染）
            ├── model → complete_step(2, "success")
            └── model → 无 tool_call → 退出
```

---

## Planner.generate()（T-12）

### 职责

调用一次 LLM（不传工具），要求模型返回 JSON 格式的计划。

### 接口

```python
class Planner:
    def __init__(self, llm_client: LLMClient)
    def generate(self, user_request: str, messages: list[dict]) -> tuple[Plan, Path]
```

### Plan 数据结构

```python
@dataclass
class Plan:
    goal: str
    steps: list[dict]  # [{"id": int, "desc": str, "status": "pending"}]
```

### LLM 调用设计

**为什么使用 chat() 而非 stream()?**  
计划生成需要完整的 JSON 响应才能解析，流式输出会增加解析复杂度而无实际收益。Planner 是唯一继续使用 `chat()` 的调用方。

**System Prompt**：严格约束输出格式，禁止自由文字

```
你是计划生成助手。用户提出任务后，你必须且只能返回如下 JSON，不包含任何其他内容：
{"goal": "任务目标", "steps": [{"id": 1, "desc": "步骤描述", "status": "pending"}]}
```

**消息构建**：只传 system prompt + user_request，不带历史消息（避免干扰 JSON 输出）

### 重试逻辑

```
第一次调用 → 尝试 json.loads()
    成功 → 返回 Plan
    失败 → 追加提示消息重试一次
第二次调用 → 尝试 json.loads()
    成功 → 返回 Plan
    失败 → 抛出 ValueError("计划生成失败：LLM 未返回合法 JSON")
```

上层调用方（app.py）捕获 ValueError，向用户展示错误并返回主输入循环。

---

## 审批流程（T-13）

### 状态机

```
生成计划 → 展示计划 → 等待用户输入
    │
    ├── 'y' → 执行计划
    ├── 'n' → 取消，返回主循环
    └── 'e' → 编辑模式
            │
            ├── 写入临时文件
            ├── 调用 $EDITOR（或回退 'vi'）
            ├── 读回文件内容
            ├── json.loads() 解析
            │   ├── 成功 → Plan.from_dict() → 返回 'y' 流程
            │   └── 失败 → 提示"JSON 格式错误，请重新编辑" → 回到 'e' 流程
            └── （循环直到解析成功或用户选 n）
```

### 编辑器调用实现

```python
import subprocess
import tempfile
import os
import json

with tempfile.NamedTemporaryFile(
    mode="w", suffix=".json", delete=False, encoding="utf-8"
) as f:
    json.dump(plan.to_dict(), f, ensure_ascii=False, indent=2)
    tmp_path = f.name

editor = os.environ.get("EDITOR", "vi")
subprocess.call([editor, tmp_path])  # 阻塞等待编辑器关闭

with open(tmp_path, encoding="utf-8") as f:
    content = f.read()
os.unlink(tmp_path)

try:
    data = json.loads(content)
    plan = Plan.from_dict(data)
except (json.JSONDecodeError, KeyError) as e:
    renderer.print_error(f"JSON 格式错误：{e}，请重新编辑")
    # 继续循环
```

**为什么用 subprocess.call 而非 subprocess.run？**  
`call` 是 `run` 的简写，行为等同，且更简洁。两者都阻塞等待。

---

## 步骤追踪与执行（T-14）

### PlanTracker 状态机

```
pending ──→ running ──→ done
                    └──→ failed
```

PlanTracker 已在 `agent/plan/tracker.py` 完整实现。其核心方法：
- `start_step(id)` → 设 running，触发 on_update
- `complete_step(id)` → 设 done，触发 on_update
- `fail_step(id)` → 设 failed，触发 on_update
- `advance(step_id, status)` → 原子性推进：设 step_id 状态，设下一个 pending 为 running，触发一次 on_update（单次渲染）
- `current_step()` → 返回第一个 pending 步骤
- `is_complete()` → 所有步骤 done 或 failed

### 单次 run 执行设计

整个计划作为一次 `loop.run()` 调用，内部多轮 LLM 调用，模型通过 `complete_step` 工具显式推进步骤。

```python
# 挂载 PlanTracker 到 state，工具通过 state.current_tracker 访问
tracker = PlanTracker(plan, plan_path=plan_path, on_update=renderer.render_plan)
state.current_tracker = tracker
state.current_plan = plan.to_dict()

# 启动第一步（渲染初始进度 ⚙1 ○2 ...）
plan.steps[0]["status"] = "running"
tracker.on_update(tracker.plan)

try:
    loop.run(plan_msg)   # 单次调用，内部模型自主推进所有步骤
finally:
    state.current_tracker = None
    state.current_plan = None
```

`PlanTracker.advance()` 原子性推进：
1. 将 step_id 设为 status（done/failed）
2. 将下一个 pending 步骤设为 running
3. 调用 on_update 一次 → 单次 TUI 渲染
4. 返回下一步 dict（全部完成时返回 None）

### complete_step 工具

模型通过 `complete_step(step_id, status)` 工具显式标记步骤完成：
- 调用 `tracker.advance(step_id, step_status)`
- 写回 Markdown 文件
- 同步 `state.current_plan` dict
- 返回下一步描述给模型

步骤失败时，模型调用 `complete_step(step_id, status="failed", note="原因")`，计划追踪器记录失败但继续执行后续步骤。

### system message 进度注入

每轮 LLM 调用时，`build_system_prompt()` 从 `state.current_tracker` 读取最新步骤状态，注入进度段落：

```
## 当前计划进度（任务目标）
  ✓ 步骤1: 安装依赖
  → 步骤2: 修改 auth.py
  ○ 步骤3: 更新测试
```

模型无需依赖记忆，每轮都能从 system message 看到最新进度。

### 为什么单次 loop.run()？

旧设计每步独立调用 `loop.run()`，导致：
- 每步重置 `_verify_injected`，验证门对累积文件重复触发（跨步骤状态污染）
- 每步注入新用户消息，上下文无谓膨胀

新设计将整个计划作为一次 `loop.run()`：
- `WorkingMemory` 跨步骤连续积累，任务结束统一验证
- 模型通过 `complete_step` 工具显式推进，步骤边界清晰
- system message 每轮重建，含 PlanTracker 实时进度

---

## 渲染输出格式

`renderer.render_plan(plan)` 展示格式（使用 Rich Panel）：

```
╭─ 计划：将用户认证系统改为 JWT ────────────────────────────╮
│  ☐ 1. 安装 PyJWT 依赖                                     │
│  ⚙ 2. 修改 auth.py 中的 token 生成逻辑（当前执行中）       │
│  ✓ 3. 更新测试文件                                        │
│  ✗ 4. 更新文档（失败）                                    │
╰────────────────────────────────────────────────────────────╯
```

状态图标：`☐`=pending，`⚙`=running，`✓`=done，`✗`=failed

---

## 与 AgentLoop 的集成点

Plan 模式的所有逻辑在 `app.py` 的 `_handle_plan_mode()` 函数中封装，不修改 AgentLoop 内部逻辑。AgentLoop 对 plan 模式透明——它只是接收步骤描述字符串并执行。

这种设计：
- 保持 AgentLoop 的单一职责
- 允许未来扩展（例如并行步骤执行）而不需改 loop
- 测试 Planner 时无需 mock AgentLoop

### app.py 主循环调用序列

```python
# 在 run() 主循环的用户输入处理分支
if state.mode == Mode.PLAN:
    _handle_plan_mode(user_input, planner, loop, renderer, state)
elif not router.dispatch(user_input, state, loop):
    # 非斜杠命令，auto/ask 模式
    loop.run(user_input)
    # 流式时 on_token 已输出，无需额外 print
```

`planner = Planner(loop.llm)` 在 `app.py` 的 `run()` 函数启动时一次性创建。
