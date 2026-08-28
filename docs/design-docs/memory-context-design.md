# AstroCode 记忆与上下文管理设计

> 对应实现：M3 T-17~T-22
> 状态：设计稿

---

## 1. 总体架构

AstroCode 使用三层记忆架构管理对话上下文：

```
┌─────────────────────────────────────────────────┐
│  L3  project_memory.md（项目目录，跨会话持久）     │
│       启动时读取 → 注入 system prompt 开头         │
├─────────────────────────────────────────────────┤
│  L2  WorkingMemory（内存，单会话生命周期）          │
│       每次工具调用后增量更新                        │
│       压缩时 LLM 生成 full_summary                │
├─────────────────────────────────────────────────┤
│  L1  messages 列表（原始对话历史）                  │
│       超 token 预算（context_window × 70%）后触发压缩 │
└─────────────────────────────────────────────────┘
```

---

## 2. 数据结构

### 2.1 WorkingMemory（L2）

```python
@dataclass
class WorkingMemory:
    current_goal: str = ""
    completed_steps: list[str] = field(default_factory=list)   # 最多 20 条
    key_decisions: list[str] = field(default_factory=list)
    failed_attempts: list[str] = field(default_factory=list)   # 最多 20 条
    todo_items: list[dict] = field(default_factory=list)
    full_summary: str = ""   # 由 Compressor 压缩时生成
```

**更新时机**：每次工具调用结束后（`AgentLoop.run()` 内）
**更新规则**：
- 工具成功（status=="ok"）→ 追加 completed_steps
- 工具失败（status=="error"）→ 追加 failed_attempts
- 列表超过 20 条时，截取最后 20 条

### 2.2 Session（会话持久化）

```python
@dataclass
class Session:
    id: str              # "sess_YYYYMMDD_hex6"
    name: str            # 自动命名或用户手动命名
    created_at: str      # ISO 8601 UTC
    updated_at: str
    mode: str            # "auto" | "plan" | "ask"
    messages: list[dict]
    working_memory: WorkingMemory
    plan: dict | None
    trusted_commands: list[str]
    todo_items: list[dict]
```

持久化路径：`sessions/{id}.json`

---

## 3. 组件接口

### 3.1 WorkingMemory

| 方法 | 签名 | 说明 |
|------|------|------|
| `update` | `(tool_name: str, tool_args: dict, result: Any) -> None` | 增量更新，result 有 .status/.output/.error 属性 |
| `to_system_prompt_section` | `() -> str` | 格式化为 Markdown 片段；内容为空时返回 `""` |
| `to_dict` | `() -> dict` | 序列化（已实现） |
| `from_dict` | `(data: dict) -> WorkingMemory` | 反序列化（已实现） |

### 3.2 SessionStore

| 方法 | 签名 | 说明 |
|------|------|------|
| `save` | `(session: Session) -> None` | 写 JSON；OSError 打印警告不崩溃 |
| `load` | `(id_or_name: str) -> Session` | 精确 ID → ID 前缀 → 名称；找不到抛 FileNotFoundError |
| `list` | `() -> list[SessionSummary]` | 按 updated_at 降序 |

### 3.3 compress()

```
compress(messages, working_memory, llm_client)
  → (new_messages, updated_working_memory)
```

流程：
1. 若 `len(messages) <= RECENT_KEEP(10)`，直接返回副本
2. `old = messages[:-10]`，`recent = messages[-10:]`
3. 调用 `llm_client.chat(summary_prompt)` 生成摘要
4. `updated_wm = dataclasses.replace(working_memory, full_summary=摘要)`
5. 返回 `[{"role":"system","content":"[压缩摘要]\n摘要"}] + recent`

### 3.4 SystemPromptBuilder.build()

```
build(state: AgentState, working_memory: WorkingMemory, project_memory: str = "")
  → str
```

组装顺序（缺失则跳过）：
1. 角色定义（固定文本）
2. `## 项目记忆` + project_memory
3. `## 当前模式` + 模式说明
4. `WorkingMemory.to_system_prompt_section()` 的输出

---

## 4. 数据流

```
用户输入
   │
   ▼
AgentLoop.run()
   ├── 1. should_compress(messages) → 触发 compress()（若超预算）
   ├── 2. SystemPromptBuilder.build() → system_message（每轮重建）
   ├── 3. LLMClient.stream([system_msg] + messages)
   ├── 4. ToolExecutor.execute() → ToolResult
   ├── 5. working_memory.update(name, args, result)  ← T-17
   └── 6. messages.append(tool_result_msg)
   │
   ▼
_start_prompt_session（app.py）
   ├── 首轮完成 → LLM 自动命名（max 10 字）
   └── 每轮完成 → SessionStore.save(session)
```

---

## 5. 关键设计决策

| 决策 | 说明 | 原因 |
|------|------|------|
| System message 每轮重建 | 不持久化 system msg，每次 LLM 调用前动态生成 | 反映最新工作记忆状态 |
| 压缩在循环开头触发 | 先检查，再构建 system msg，再调 LLM | 避免带过长历史调用 |
| tool import 在函数内部 | commands.py 的 /compact 在函数内 import compress | 避免模块级循环依赖风险 |
| store=None 为可选参数 | CommandRouter 的 store 参数默认 None | 保持现有测试兼容性 |
| WorkingMemory 列表上限 20 | completed_steps 和 failed_attempts 各最多 20 条 | 防止无限增长撑爆 system prompt |

---

## 6. 测试接缝

| 测试文件 | 覆盖点 |
|---------|-------|
| `tests/memory/test_working_memory.py` | update() 规则、to_system_prompt_section() 格式 |
| `tests/memory/test_session.py` | save/load 往返一致、按名称加载、损坏文件不崩溃 |
| `tests/memory/test_compressor.py` | 保留最近10条、旧消息替换为摘要、working_memory 更新 |
| `tests/tui/test_commands.py` | /compact /sessions /resume /rename 命令行为 |

LLM 调用均用 `MagicMock` 替代，不依赖真实 API。
