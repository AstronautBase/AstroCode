# Subagent 系统设计

设计日期：2026-08-29  
状态：草稿

---

## 一、问题与动机

当前 AstroCode 的主 agent 承担所有任务，复杂任务中上下文容易混乱，且难以将子任务隔离执行。Subagent 系统允许主 agent（或用户）将一个明确的子任务委托给独立的 agent 实例执行，结果返回后继续主流程。

典型场景：
- 主 agent 正在实现功能，中途调用 `dispatch_subagent(role="test_writer", goal="为新增的 auth.py 写测试")`
- 用户说"派一个 subagent 去审查 src/ 目录的代码"
- Skill prompt 中写明"请调用 subagent 完成以下独立子任务"

---

## 二、核心设计原则

1. **串行执行**：子 agent 同步运行，完成后结果作为 tool_result 返回主循环。不引入并发（规避终端输出交织和文件写冲突）。
2. **上下文隔离**：子 agent 有独立的 `messages` 和 `WorkingMemory`，不污染主对话历史。
3. **工具共享**：子 agent 复用主 agent 的 `LLMClient` 和 `ToolRegistry`，无需重新注册工具。
4. **嵌套深度限制**：最大嵌套层数为 2（主 → 子，不支持子再派孙），防止递归失控。
5. **步数独立**：子 agent 有独立的 `max_steps`（默认 20），不消耗主 agent 的步数配额。

---

## 三、触发方式

### 3.1 主 agent 自主触发

主 agent 在推理过程中判断子任务适合委托，调用 `dispatch_subagent` 工具：

```
用户：帮我实现 auth 模块并补充测试
主 agent：
  1. 调用 write_file 实现 auth.py
  2. 调用 dispatch_subagent(role="test_writer", goal="为 auth.py 写完整测试")
  3. 收到测试代码后，用 write_file 写入 tests/test_auth.py
```

### 3.2 用户显式触发

用户用自然语言明确要求使用 subagent，主 agent 理解后调用工具：

```
用户：派一个 subagent 去审查 src/ 目录，给我一份报告
主 agent：调用 dispatch_subagent(role="code_review", goal="审查 src/ 目录，输出报告")
```

无需新增斜杠命令，用户的自然语言请求由主 agent 推理转换。

---

## 四、dispatch_subagent 工具

### Schema

```python
SCHEMA = {
    "name": "dispatch_subagent",
    "description": (
        "派发一个子 agent 执行独立子任务。子 agent 有自己的对话历史，"
        "完成后返回最终结果。适用于可以独立完成、不需要主对话上下文的子任务。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "goal": {
                "type": "string",
                "description": "子 agent 需要完成的具体目标，应自包含、描述清晰"
            },
            "role": {
                "type": "string",
                "description": "内置角色名（可选）：code_review / test_writer / doc_writer / refactor",
                "enum": ["code_review", "test_writer", "doc_writer", "refactor"]
            },
            "context": {
                "type": "string",
                "description": "传递给子 agent 的额外背景信息（可选），如相关文件路径、约束条件"
            },
            "max_steps": {
                "type": "integer",
                "description": "子 agent 最大执行步数，默认 20",
                "default": 20
            }
        },
        "required": ["goal"]
    }
}
```

### 执行流程

```
dispatch_subagent 调用
  │
  ├── 查找 role → 拼接 system_prompt（角色模板 + goal + context）
  │
  ├── 创建 SubagentRunner(
  │     llm_client=parent.llm_client,
  │     registry=parent.registry,
  │     system_prompt=system_prompt,
  │     max_steps=max_steps,
  │     depth=parent.depth + 1      # 嵌套深度检查
  │   )
  │
  ├── runner.run(goal)
  │     └── 内部 AgentLoop，TUI 输出加缩进前缀
  │
  └── 返回 ToolResult(status="ok", output=最终回复文本)
```

---

## 五、内置角色模板（`agent/subagent/roles.py`）

每个角色定义一个 prompt 模板字符串，`dispatch_subagent` 时将其中的 `{goal}` 替换为子任务目标，`{context_section}` 替换为 `f"背景信息：{context}"` 或空字符串（context 为 None 时）。

### code_review

```
你是一名资深软件工程师，专注于代码审查。

审查时重点关注：
- 潜在 bug 和边界情况
- 安全性问题（注入、路径穿越、敏感信息泄露等）
- 可维护性（命名、模块划分、重复代码）
- 性能隐患

输出格式：
1. 总体评价（1-2句）
2. 问题列表（按严重程度排序，每条含位置和建议）
3. 可选优化点

任务：{goal}
{context_section}
```

### test_writer

```
你是一名测试工程师，专注于编写高质量的 pytest 测试。

测试原则：
- 只测外部行为（输入→输出），不测内部实现
- 覆盖正常路径、边界情况、错误路径
- 用 tmp_path fixture 隔离文件操作
- 不 mock 可以直接调用的本地代码

任务：{goal}
{context_section}
```

### doc_writer

```
你是一名技术文档工程师，专注于编写清晰的代码文档。

文档原则：
- docstring 说明函数的"做什么"和"为什么"，不重复"怎么做"
- 参数和返回值类型已有注解时不重复描述类型
- 模块级 docstring 一行说明模块职责

任务：{goal}
{context_section}
```

### refactor

```
你是一名重构专家，专注于在不改变外部行为的前提下改善代码结构。

重构原则：
- 先理解现有实现，再做最小必要改动
- 每次重构只做一件事（提取函数 / 重命名 / 消除重复）
- 改动后确认原有测试仍通过

任务：{goal}
{context_section}
```

---

## 六、模块设计

### `agent/subagent/runner.py` — SubagentRunner

```python
MAX_DEPTH = 2   # 主 agent depth=0，子 agent depth=1，不允许 depth=2 再派发

@dataclass
class SubagentRunner:
    llm_client: LLMClient
    registry: ToolRegistry
    config: Config
    system_prompt: str
    max_steps: int
    depth: int              # 当前嵌套深度，用于限制递归

    def run(self, goal: str) -> str:
        """
        运行子 agent 循环，返回最终回复文本。
        TUI 输出通过 on_token / on_tool_start / on_tool_end 回调，
        渲染层加 '│ ' 前缀区分父子输出。
        """
```

### `agent/subagent/roles.py` — 内置角色

```python
BUILTIN_ROLES: dict[str, str] = {
    "code_review":  CODE_REVIEW_PROMPT,
    "test_writer":  TEST_WRITER_PROMPT,
    "doc_writer":   DOC_WRITER_PROMPT,
    "refactor":     REFACTOR_PROMPT,
}

def build_system_prompt(role: str | None, goal: str, context: str | None) -> str:
    """将角色模板、goal、context 拼合为子 agent 的 system prompt"""
```

### `agent/tools/dispatch_subagent.py`

```python
def make_handler(
    llm_client: LLMClient,
    registry: ToolRegistry,
    config: Config,
    current_depth: int,
    on_subagent_token: Callable[[str], None] | None = None,
) -> callable:
    def handler(
        goal: str,
        role: str | None = None,
        context: str | None = None,
        max_steps: int = 20,
    ) -> ToolResult: ...
    return handler
```

---

## 七、TUI 渲染

子 agent 运行时，TUI 以缩进和颜色区分父子输出：

```
▶ dispatch_subagent(role="test_writer", goal="为 auth.py 写测试")

  │ [subagent: test_writer]
  │ 正在读取 auth.py...
  │ ▶ read_file(path="auth.py") ✓
  │ 生成测试用例...
  │ ▶ write_file(path="tests/test_auth.py") ✓
  │ 测试文件已生成，覆盖了 login / logout / token_refresh 三个场景。

✓ dispatch_subagent 完成
```

实现方式：`SubagentRunner` 的 `on_token` 回调在每个 token 前追加 `"  │ "`，`on_tool_start/end` 同样加缩进。

---

## 八、嵌套深度保护

`dispatch_subagent` handler 在执行前检查 `current_depth >= MAX_DEPTH`，若超限返回：

```
ToolResult(status="error", error="已达最大嵌套深度（2层），不能在子 agent 中再派发 subagent")
```

---

## 九、测试接缝

1. `SubagentRunner.run()` — mock LLMClient，注入预设响应序列，验证返回最终文本
2. `dispatch_subagent` handler — mock SubagentRunner，验证 goal/role/context 正确传递
3. 嵌套深度检查 — depth=2 时返回 error ToolResult，不创建 SubagentRunner
4. 内置角色 — `build_system_prompt` 验证角色模板、goal、context 均出现在输出中

---

## 十、Out of Scope（本设计范围内不实现）

- 并行 subagent（多线程/多进程）
- Subagent 间通信（共享内存、消息传递）
- 跨会话的 subagent 结果持久化（子 agent 的消息历史不写入主 session）
- Subagent 工具权限隔离（子 agent 使用与主 agent 相同的工具集）
- 动态注册新角色（运行时添加角色模板）
