# Plan 模式设计文档（T-12/T-13/T-14）

## 概述

Plan 模式是 AstroCode 三模式系统中最结构化的执行方式。用户输入任务后，agent 首先生成一个 JSON 计划并呈现给用户审批，用户确认（或编辑）后逐步执行每个步骤，并实时展示步骤状态。

---

## 组件关系

```
AgentState.mode == PLAN
    ↓
app.py: _handle_plan_mode(user_input, ...)
    ├── Planner.generate() → Plan
    ├── renderer.render_plan(plan)  
    ├── 用户审批（y/n/e）
    │   └── 'e': $EDITOR 编辑 → JSON 重新解析
    └── 执行循环
        ├── PlanTracker.start_step()
        ├── AgentLoop.run(step.desc)
        └── PlanTracker.complete_step() / fail_step()
                └── on_update → renderer.render_plan()（实时刷新）
```

---

## Planner.generate()（T-12）

### 职责

调用一次 LLM（不传工具），要求模型返回 JSON 格式的计划。

### 接口

```python
class Planner:
    def __init__(self, llm_client: LLMClient)
    def generate(self, user_request: str, messages: list[dict]) -> Plan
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
- `current_step()` → 返回第一个 pending 步骤
- `is_complete()` → 所有步骤 done 或 failed

### 执行循环设计

```python
tracker = PlanTracker(plan, on_update=renderer.render_plan)
state.current_plan = plan.to_dict()

while not tracker.is_complete():
    step = tracker.current_step()
    if step is None:
        break
    
    tracker.start_step(step["id"])
    
    # 执行该步骤：注入步骤描述作为用户输入
    result = loop.run(f"[步骤 {step['id']}] {step['desc']}")
    
    # 判断步骤是否成功
    if "最大步骤数" in result:
        tracker.fail_step(step["id"])
        # 注入失败信息，让模型决定是否继续
        loop.messages.append({
            "role": "user",
            "content": f"步骤 {step['id']} 执行超过最大步骤数: {result}\n请决定是否继续后续步骤。"
        })
    else:
        tracker.complete_step(step["id"])

state.current_plan = None
renderer.print_status("计划执行完成")
```

### 步骤失败处理

当步骤失败后，错误信息以 `role: "user"` 注入 loop.messages，下一轮 LLM 调用时模型可见此错误，自行决定：
- 跳过后续步骤（只回复文字说明）
- 修改策略重试
- 要求用户澄清

这种设计将"失败恢复"的决策权保留给 LLM，符合 agent 的自主性原则。

### 为什么逐步执行而不是一次执行？

**一次执行**：将整个计划注入 system prompt，一次 loop.run()。优点：简单。缺点：步骤状态无法实时更新（无法知道哪步在执行），失败定位困难。

**逐步执行**：每步独立 loop.run()，PlanTracker 精确控制状态。优点：实时状态可视（☐→⚙→✓），失败隔离，符合 T-14 AC。缺点：每步 LLM 重新建立上下文（通过 messages 历史传递）。

选择：**逐步执行**，符合 tickets AC 且用户体验更好。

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
