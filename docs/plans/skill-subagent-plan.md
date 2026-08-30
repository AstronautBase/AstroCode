# 实现计划：Skill 系统 + Subagent 系统

计划日期：2026-08-29  
基于：docs/design-docs/skill-system.md + docs/design-docs/subagent-system.md  
Tickets：T-29 ~ T-34

---

## Context

AstroCode 是一个从零实现的 Python coding agent（无 agent 框架），已完成 M1-M4（T-01~T-28）。
本计划实现 M5：Skill 系统和 Subagent 系统。

项目工作目录：`e:/proj/nju-ytm/AstroCode/.claude/worktrees/feat+skill-subagent/`  
入口：`main.py`，核心：`agent/`，测试：`tests/`，运行测试：`pytest`

---

## Global Constraints

- Python 3.10+，`from __future__ import annotations`，全类型注解
- 无 agent 框架（LangChain、AutoGen 等）
- 工具文件结构：`SCHEMA: dict` + `handler: callable`（或 `make_handler` 工厂）
- 新工具必须在 `agent/tui/app.py` 的 `_build_registry()` 中注册
- 错误不向上抛，以 `ToolResult(status="error", error=...)` 返回
- 模块顶部必须有一行 docstring + `log = get_logger(__name__)`
- 测试用 `tmp_path` 隔离文件操作，路径沙盒检查须用 `monkeypatch.chdir(tmp_path)` + 相对路径
- `pytest` 全部通过后才能完成任务

---

## Task 1：SkillLoader + SkillRegistry + 内置 Skill

**目标**：构建 skill 两阶段加载的数据层。

**文件**：
- 新建 `agent/skills/__init__.py`（空）
- 新建 `agent/skills/loader.py`
- 新建 `agent/skills/registry.py`
- 新建 `agent/skills/builtins.py`
- 新建 `tests/skills/test_skill_loader.py`

**SkillEntry dataclass**（在 `loader.py` 中定义）：
```python
@dataclass
class SkillEntry:
    name: str
    description: str   # 来自 frontmatter，无则为空字符串
    path: Path | None  # None 表示内置（Python dict 来源）
    content: str | None = None  # 内置 skill 的 prompt 正文，文件 skill 为 None
```

**SkillLoader**（`loader.py`）：
```python
class SkillLoader:
    def load_index(self, cwd: Path) -> dict[str, SkillEntry]:
        """
        优先级（从低到高）：
          1. 内置 skill（agent/skills/builtins.py 中的 BUILTIN_SKILLS dict）
          2. 全局 ~/.astrocode/skills/ 下的目录
          3. 项目 {cwd}/.astro/skills/ 下的目录
        同名时高优先级覆盖低优先级。
        任一目录不存在时静默跳过。
        """

    def load_content(self, entry: SkillEntry) -> str:
        """
        内置 skill：直接返回 entry.content
        文件 skill：读 entry.path/SKILL.md，去除 YAML frontmatter（--- ... --- 块），返回正文
        entry.path/SKILL.md 不存在时返回空字符串（不抛异常）
        """

    def _parse_frontmatter(self, text: str) -> tuple[dict, str]:
        """
        解析 --- ... --- YAML 头，返回 (metadata_dict, body_text)
        无 frontmatter 时返回 ({}, 原文)
        只需提取 description 字段，用简单字符串解析即可（无需 yaml 库）
        """
```

**SkillRegistry**（`registry.py`）：
```python
class SkillRegistry:
    def __init__(self, index: dict[str, SkillEntry], loader: SkillLoader): ...

    def list_names(self) -> list[str]: ...
    def get_description(self, name: str) -> str: ...  # 不存在返回空字符串
    def get_content(self, name: str) -> str:
        """首次加载后缓存；name 不存在时抛 KeyError"""
    def to_index_prompt(self) -> str:
        """
        返回注入 system prompt 的文本，格式：
        ## 可用 Skills
        以下 skills 已加载，你可以通过 load_skill(name) 获取完整 prompt：
        - commit: 生成规范的 git commit message 并执行提交
        - review: 对代码进行全面审查，找出潜在问题
        ...
        如果用户的任务与某个 skill 高度相关，主动加载并遵循其指引。
        """
    def has_skill(self, name: str) -> bool: ...
```

**BUILTIN_SKILLS**（`builtins.py`）：
```python
BUILTIN_SKILLS: dict[str, dict[str, str]] = {
    "commit": {
        "description": "生成符合 Conventional Commits 规范的 git commit message 并执行提交",
        "content": """你是一名遵循 Conventional Commits 规范的工程师。

请执行以下步骤：
1. 用 bash 工具运行 `git diff --staged` 查看暂存区变更（若无暂存，运行 `git diff HEAD`）
2. 根据变更内容生成简洁的 commit message（格式：type(scope): subject）
3. 用 bash 工具执行 `git add -A && git commit -m "..."`

type 规范：feat / fix / docs / refactor / test / chore""",
    },
    "review": {
        "description": "对代码进行全面审查，找出潜在 bug 和改进点",
        "content": """你是一名资深软件工程师，专注于代码审查。

请对用户指定的代码或目录进行审查，重点关注：
- 潜在 bug 和边界情况处理
- 安全性问题（注入、路径穿越、敏感信息暴露等）
- 可维护性（命名、模块划分、重复代码）
- 性能隐患

输出格式：
1. 总体评价（1-2句）
2. 问题列表（按严重程度排序，每条含文件位置和修改建议）
3. 可选优化点""",
    },
    "test": {
        "description": "为指定模块生成 pytest 测试，覆盖边界情况",
        "content": """你是一名测试工程师，专注于编写高质量的 pytest 测试。

测试原则：
- 只测外部行为（输入→输出），不测内部实现细节
- 覆盖正常路径、边界情况、错误路径
- 用 tmp_path fixture 隔离文件操作
- 不 mock 可以直接调用的本地代码

请为用户指定的模块或文件生成测试，并确保测试能够直接运行通过。""",
    },
    "refactor": {
        "description": "识别重构点并改善代码结构，保持外部行为不变",
        "content": """你是一名重构专家，专注于在不改变外部行为的前提下改善代码结构。

重构原则：
- 先用 read_file 理解现有实现，再做最小必要改动
- 每次重构只做一件事（提取函数 / 重命名 / 消除重复 / 简化条件）
- 改动后确认原有测试仍通过（运行 pytest）
- 不为未来需求提前增加抽象

请分析用户指定的代码，识别最高价值的重构点并执行。""",
    },
}
```

**测试（`tests/skills/test_skill_loader.py`）**：
1. `test_load_index_empty`：两个外部目录都不存在时，只返回内置 skill
2. `test_load_index_project_overrides_global`：项目级同名 skill 覆盖全局级
3. `test_load_index_project_overrides_builtin`：项目级覆盖内置同名 skill
4. `test_load_content_builtin`：内置 skill 返回 content 字段内容
5. `test_load_content_file`：文件 skill 去除 frontmatter 后返回正文
6. `test_load_content_no_frontmatter`：无 frontmatter 的 SKILL.md 全文返回
7. `test_registry_to_index_prompt`：输出包含所有 skill 名称和描述
8. `test_registry_get_content_cached`：第二次调用不重新读文件（mock loader 验证调用次数）
9. `test_registry_get_content_not_found`：不存在的 skill 抛 KeyError

---

## Task 2：load_skill 工具 + system prompt index 注入

**目标**：注册 `load_skill` 工具，system prompt 末尾追加 skill index。

**文件**：
- 新建 `agent/tools/load_skill.py`
- 修改 `agent/tui/app.py`（注册工具 + 初始化 skill loader/registry）
- 修改 `agent/memory/prompt_builder.py`（追加 skill index）
- 新建 `tests/tools/test_load_skill.py`

**load_skill 工具**（`agent/tools/load_skill.py`）：
```python
SCHEMA = {
    "name": "load_skill",
    "description": "加载指定 skill 的完整 prompt 内容，用于了解如何执行特定类型的任务。当用户任务与某个 skill 相关时调用。",
    "parameters": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "skill 名称（见系统提示中的可用 Skills 列表）"}
        },
        "required": ["name"]
    }
}

def make_handler(skill_registry: SkillRegistry) -> Callable[[str], ToolResult]:
    def handler(name: str) -> ToolResult:
        # skill 不存在返回 error ToolResult，列出可用 skill 名称
        ...
    return handler
```

**app.py 修改**：
在 `_build_registry()` 末尾：
```python
# 初始化 skill loader/registry
from agent.skills.loader import SkillLoader
from agent.skills.registry import SkillRegistry
from agent.tools.load_skill import make_handler as make_load_skill_handler

skill_loader = SkillLoader()
skill_index = skill_loader.load_index(Path.cwd())
skill_registry = SkillRegistry(skill_index, skill_loader)
registry.register("load_skill", make_load_skill_handler(skill_registry), load_skill.SCHEMA)
```

同时将 `skill_registry` 存为实例属性（`self._skill_registry`），供 CommandRouter 使用（Task 3）。

**prompt_builder.py 修改**：
`SystemPromptBuilder.__init__` 接受可选的 `skill_registry: SkillRegistry | None = None`；
`build()` 末尾追加 `skill_registry.to_index_prompt()`（仅当 registry 非空且有 skill 时）。

对应在 `app.py` 中初始化 `SystemPromptBuilder` 时传入 `skill_registry`。

**测试**：
1. `test_load_skill_ok`：skill 存在时返回 `status="ok"` 和 prompt 内容
2. `test_load_skill_not_found`：skill 不存在返回 `status="error"`，错误信息含可用列表
3. `test_prompt_builder_with_skills`：`build()` 输出包含 skill index 片段
4. `test_prompt_builder_no_skills`：空 registry 时不追加 skill 片段

---

## Task 3：`/<skill-name>` 动态斜杠命令路由

**目标**：CommandRouter 识别 skill 名称作为斜杠命令，加载内容注入对话。

**文件**：
- 修改 `agent/tui/commands.py`
- 修改 `agent/tui/app.py`（将 skill_registry 传给 CommandRouter）
- 新建 `tests/tui/test_skill_commands.py`

**commands.py 修改**：
`CommandRouter.__init__` 新增 `skill_registry: SkillRegistry | None = None` 参数（可选，向下兼容）。

`dispatch()` 末尾（已有命令均未匹配后）：
```python
if self._skill_registry and self._skill_registry.has_skill(cmd):
    return self._cmd_skill(cmd, args)
# 现有"未知命令"提示
```

新增方法：
```python
def _cmd_skill(self, name: str, user_text: str) -> None:
    """
    加载 skill 内容，以 user message 注入 self._loop.messages。
    若 user_text 非空，再追加第二条 user message。
    打印确认："已加载 skill: {name}"。
    """
```

`CommandRouter` 需要持有 `self._loop` 引用以访问 `messages`（已有）。

**app.py 修改**：构造 `CommandRouter` 时传入 `skill_registry=self._skill_registry`。

**测试**：
1. `test_skill_command_injects_content`：`/review` 后 loop.messages 最后一条为 skill 内容
2. `test_skill_command_with_user_text`：`/review 关注安全` 注入两条 user messages
3. `test_unknown_command_unchanged`：`/nonexistent` 走原有未知命令提示，不注入消息

---

## Task 4：SubagentRunner + 内置角色模板

**目标**：实现 SubagentRunner，支持嵌套 AgentLoop，提供 4 个内置角色。

**文件**：
- 新建 `agent/subagent/__init__.py`（空）
- 新建 `agent/subagent/roles.py`
- 新建 `agent/subagent/runner.py`
- 新建 `tests/subagent/test_runner.py`

**roles.py**：
```python
MAX_DEPTH = 2  # 最大嵌套深度，主 agent depth=0，子 agent depth=1

BUILTIN_ROLES: dict[str, str] = {
    "code_review": CODE_REVIEW_TEMPLATE,
    "test_writer": TEST_WRITER_TEMPLATE,
    "doc_writer": DOC_WRITER_TEMPLATE,
    "refactor": REFACTOR_TEMPLATE,
}

def build_system_prompt(role: str | None, goal: str, context: str | None) -> str:
    """
    有 role 时：用模板，替换 {goal} 和 {context_section}
      context_section = f"背景信息：{context}" if context else ""
    无 role 时：生成通用 system prompt：
      "你是一名编程助手，请完成以下任务：{goal}\n{context_section}"
    role 不在 BUILTIN_ROLES 时抛 ValueError(f"未知角色: {role}，可用：{list(BUILTIN_ROLES)}")
    """
```

角色模板（与 subagent-system.md 设计文档一致）：
- CODE_REVIEW_TEMPLATE：资深工程师视角，检查 bug/安全/可维护性，输出编号问题列表
- TEST_WRITER_TEMPLATE：测试工程师视角，pytest，只测外部行为
- DOC_WRITER_TEMPLATE：文档工程师，docstring + README
- REFACTOR_TEMPLATE：重构专家，先理解后最小改动

**SubagentRunner dataclass**（`runner.py`）：
```python
@dataclass
class SubagentRunner:
    llm_client: LLMClient
    registry: ToolRegistry
    config: Config
    system_prompt: str
    max_steps: int
    depth: int
    on_token: Callable[[str], None] | None = None
    on_tool_start: Callable[[str, dict], None] | None = None
    on_tool_end: Callable[[str, ToolResult], None] | None = None

    def run(self, goal: str) -> str:
        """
        depth >= MAX_DEPTH 时抛 RuntimeError("已达最大嵌套深度")
        创建 AgentLoop，独立 messages=[system_msg, user_msg(goal)]，独立 WorkingMemory
        运行至终止（无 tool_call 或超 max_steps）
        返回最终 assistant 消息文本
        """
```

**AgentLoop 创建方式**（在 runner.py 中）：
```python
from agent.core.loop import AgentLoop
from agent.memory.working_memory import WorkingMemory
from agent.tools.executor import ToolExecutor

messages = [
    {"role": "system", "content": self.system_prompt},
    {"role": "user", "content": goal},
]
working_memory = WorkingMemory()
executor = ToolExecutor(state, self.registry)
loop = AgentLoop(
    config=self.config,
    state=state,
    registry=self.registry,
    on_token=self.on_token,
    on_tool_start=self.on_tool_start,
    on_tool_end=self.on_tool_end,
)
loop.messages = messages
loop.working_memory = working_memory
result = loop.run(goal)
return result
```

注意：需查看现有 `AgentLoop.__init__` 和 `run()` 签名再确定调用方式。

**测试**：
1. `test_build_system_prompt_with_role`：输出包含角色模板、goal、context
2. `test_build_system_prompt_no_role`：无 role 时包含 goal
3. `test_build_system_prompt_unknown_role`：抛 ValueError
4. `test_runner_depth_limit`：depth=2 时 `run()` 抛 RuntimeError
5. `test_runner_returns_final_message`：mock LLMClient 返回纯文本，`run()` 返回该文本

---

## Task 5：dispatch_subagent 工具 + app.py 注册

**目标**：注册 `dispatch_subagent` 工具，主 agent 可通过工具调用派发子任务。

**文件**：
- 新建 `agent/tools/dispatch_subagent.py`
- 修改 `agent/tui/app.py`（注册 dispatch_subagent 工具）
- 新建 `tests/tools/test_dispatch_subagent.py`

**dispatch_subagent 工具**：
```python
SCHEMA = {
    "name": "dispatch_subagent",
    "description": (
        "派发一个子 agent 执行独立的子任务。子 agent 有自己独立的对话历史，"
        "完成后返回最终结果文本。适用于可独立完成的子任务，避免污染主对话上下文。"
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
                "description": "传递给子 agent 的额外背景信息（可选）"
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

def make_handler(
    llm_client: LLMClient,
    registry: ToolRegistry,
    config: Config,
    current_depth: int,
    on_subagent_token: Callable[[str], None] | None = None,
    on_subagent_tool_start: Callable[[str, dict], None] | None = None,
    on_subagent_tool_end: Callable[[str, ToolResult], None] | None = None,
) -> Callable[..., ToolResult]:
    def handler(
        goal: str,
        role: str | None = None,
        context: str | None = None,
        max_steps: int = 20,
    ) -> ToolResult:
        # role 不在 BUILTIN_ROLES 且不为 None 时返回 error ToolResult
        # 构建 SubagentRunner，depth=current_depth+1
        # runner.run(goal) 抛 RuntimeError 时捕获返回 error ToolResult
        # 成功返回 ToolResult(status="ok", output=result_text)
        ...
    return handler
```

**app.py 修改**：在 `_build_registry()` 末尾注册：
```python
from agent.tools.dispatch_subagent import SCHEMA as dispatch_subagent_schema
from agent.tools.dispatch_subagent import make_handler as make_dispatch_handler
from agent.subagent.runner import SubagentRunner  # 只用于类型，不直接实例化

registry.register(
    "dispatch_subagent",
    make_dispatch_handler(
        llm_client=self._llm_client,
        registry=registry,
        config=self._config,
        current_depth=0,
        on_subagent_token=...,     # Task 6 实现带缩进的回调
        on_subagent_tool_start=...,
        on_subagent_tool_end=...,
    ),
    dispatch_subagent_schema,
)
```

**测试**：
1. `test_dispatch_ok`：mock SubagentRunner.run 返回文本，handler 返回 `status="ok"`
2. `test_dispatch_unknown_role`：未知 role 返回 `status="error"`
3. `test_dispatch_depth_exceeded`：SubagentRunner.run 抛 RuntimeError，handler 返回 `status="error"`

---

## Task 6：Subagent TUI 渲染（缩进输出）

**目标**：dispatch_subagent 运行时输出带 `│ ` 缩进，可视区分父子 agent。

**文件**：
- 修改 `agent/tui/app.py`（在注册 dispatch_subagent 时传入带缩进的回调）

**实现**：在 `app.py` 中构造带缩进前缀的回调：
```python
def _make_subagent_callbacks(self):
    """返回带 '  │ ' 前缀的 token/tool_start/tool_end 回调"""
    prefix = "  │ "

    def on_subagent_token(token: str) -> None:
        # 在每个 token 前加前缀... 但 token 是流式的，不能每个 token 都加前缀
        # 实现：记录"是否是行首"，行首时加前缀，换行后重置
        # 简化版：直接用 print(prefix + token, end="", flush=True) 对每个换行处理
        # 更简单：print(token, end="", flush=True)，不加前缀（降级实现）
        # 推荐：用一个 state 变量追踪是否在行首
        ...

    def on_subagent_tool_start(tool_name: str, args: dict) -> None:
        # 复用现有 on_tool_start 的渲染逻辑，但输出前打印 prefix
        ...

    def on_subagent_tool_end(tool_name: str, result: ToolResult) -> None:
        ...

    return on_subagent_token, on_subagent_tool_start, on_subagent_tool_end
```

**dispatch_subagent 工具头渲染**：
- 工具开始时：`▶ dispatch_subagent(role="{role}", goal="{goal[:40]}...")` — 复用现有 `on_tool_start`
- 子 agent 输出前先打印 `  │ [subagent: {role or "custom"}]\n`
- 工具结束时：`✓` 或 `✗` — 复用现有 `on_tool_end`

**简化策略**：如果行首追踪复杂，可降级为在子 agent 开始前打 header、结束后打 footer，中间 token 输出带简单缩进（每行开头加前缀）。核心是视觉区分，不需要完美的流式缩进。

**此 Task 无需新增测试**（TUI 渲染手动验证）。

---

## Dependency Graph

```
Task 1 (SkillLoader/Registry) ← Task 2 (load_skill + prompt) ← Task 3 (CommandRouter)
Task 4 (SubagentRunner/Roles) ← Task 5 (dispatch_subagent tool) ← Task 6 (TUI rendering)
```

Tasks 1 和 4 相互独立，可先后执行。
每个 Task 依赖前一个 Task 的输出。

---

## 验收标准

完成所有 Task 后：
- `pytest` 全部通过（含新增测试）
- `/<skill-name>` 能触发 skill 注入
- `load_skill("commit")` 返回内置 commit skill 的 prompt
- system prompt 包含 skill index
- `dispatch_subagent(goal="...", role="code_review")` 能运行并返回结果
- subagent 输出带 `│ ` 缩进前缀
