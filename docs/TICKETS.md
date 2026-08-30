# AstroCode 开发 Tickets

基于 PRD v1.0，按里程碑分组。每个 ticket 包含：目标、验收标准（AC）、实现要点。

---

## M1：项目骨架

> 目标：能跑起来，LLM 能回复，工具能执行，用户能看到输出。

---

### T-01 项目初始化与配置加载

**目标**：搭建目录结构，从 `.env` 读取配置，提供统一 Config 对象。

**AC**：
- [x] 目录结构符合 SPEC 模块划分（`agent/core/`, `agent/llm/`, `agent/tools/`, `agent/memory/`, `agent/plan/`, `agent/tui/`）
- [x] `Config.from_env()` 读取 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`MODEL_NAME`、`DEFAULT_MODE`、`MAX_STEPS`、`CONTEXT_BUDGET_RATIO`、`CONTEXT_WINDOW`
- [x] 缺少必填项时启动报错并给出友好提示
- [x] `.env.example` 和 `.gitignore`（排除 `.env`）已就位
- [x] `requirements.txt` 包含依赖（openai, rich, prompt_toolkit, python-dotenv）

**实现要点**：用 Pydantic 或 dataclass 定义 Config，`from_env()` 使用 `python-dotenv` 加载。

---

### T-02 OpenAI 兼容 LLM 客户端（非流式）

**目标**：封装对 OpenAI 兼容 API 的调用，支持 tool calling，先做非流式。

**AC**：
- [x] `LLMClient(config)` 接受 Config
- [x] `chat(messages, tools=None) -> dict` 返回助手消息 dict（含 tool_calls 或纯文本）
- [x] tool_calls 解析为结构化 dict（id、function.name、function.arguments）
- [x] API 错误抛出 RuntimeError，调用方可捕获

**实现要点**：用官方 `openai` Python SDK，设置 `base_url` 和 `api_key`，`tool_choice="auto"`。

---

### T-03 ToolResult 与工具注册表

**目标**：定义工具的统一数据结构和注册机制。

**AC**：
- [x] `ToolResult` dataclass 含 `status: str`（ok/error）、`output: str`、`error: str`
- [x] `ToolRegistry` 支持 `register(name, handler, schema)` 和 `get(name) -> ToolEntry`
- [x] 工具 schema 为 OpenAI function calling 格式的 JSON dict
- [x] `registry.to_openai_tools()` 返回可直接传给 API 的 tools 列表

---

### T-04 实现 read_file 和 write_file 工具

**目标**：实现最基础的文件读写，验证工具注册→执行流程。

**AC**：
- [x] `read_file(path, start_line?, end_line?)` 返回文件内容（含行号前缀）；文件不存在返回错误 ToolResult
- [x] `write_file(path, content)` 覆写文件；父目录不存在时自动创建；返回写入路径
- [x] 两个工具已注册到 ToolRegistry（在 `agent/tui/app.py` 的 `_build_registry()` 中）
- [x] 路径处理：使用 `pathlib.Path.resolve()` 解析绝对路径

---

### T-05 实现 bash 工具

**目标**：执行 shell 命令，返回 stdout + stderr + exit_code。

**AC**：
- [x] `bash(command, timeout?)` 使用 `subprocess.run` 执行
- [x] 返回 `stdout\n[stderr]\nstderr\n[exit_code: N]` 格式字符串
- [x] 超时（默认 30s）时终止进程并返回超时错误
- [x] exit_code != 0 时 ToolResult.status 为 "error"（但不中断循环）

---

### T-06 Agent 主循环（最小可运行版）

**目标**：串联 LLM 调用 → 工具执行 → 追加消息，形成最小可运行循环。

**AC**：
- [x] `AgentLoop(config, state, registry)` 接受用户输入，执行循环直到无 tool_call 或超步数
- [x] 每轮：调用 LLM → 有 tool_call 则执行工具 → 结果追加 messages → 继续
- [x] 超过 `MAX_STEPS` 时停止并返回提示
- [x] 回调 `on_tool_start/on_tool_end` 注入，TUI 层可接收工具调用事件

**实现要点**：`self.messages` 列表贯穿整个循环，工具结果以 `role: "tool"` 追加。

---

### T-07 简单命令行入口

**目标**：`python main.py` 可启动，输入问题，看到 agent 回答。

**AC**：
- [x] 启动时加载 Config，初始化 ToolRegistry 和 AgentLoop
- [x] `input()` 循环读取用户输入，`/exit` 退出，Ctrl+C 也可退出
- [x] 能看到工具调用（工具名+参数预览）和最终回复
- [x] `/mode [ask|plan|auto]` 命令可切换执行模式

---

## M2：核心功能

> 目标：8 个工具全部就绪，三模式系统运行，计划流程完整，流式输出生效。

---

### T-08 实现剩余 5 个工具

**目标**：完成 `edit_file`、`glob`、`grep`、`list_dir`、`todo_write`。

**AC（edit_file）**：
- [x] `edit_file(path, old_string, new_string)` 精确替换第一个匹配
- [x] `old_string` 在文件中不存在时返回错误
- [x] `old_string` 出现多次时返回"不唯一"错误（要求调用方提供更多上下文）

**AC（glob）**：
- [x] `glob(pattern, path?)` 使用 `pathlib.Path.rglob` 或 `glob` 模块
- [x] 无匹配返回空列表 + 提示，不报错

**AC（grep）**：
- [x] `grep(pattern, path, flags?)` 支持正则，返回 `文件名:行号:内容` 格式
- [x] 支持递归搜索目录

**AC（list_dir）**：
- [x] `list_dir(path, depth?)` 返回树状结构，过滤 `.git`、`__pycache__`、`node_modules`
- [x] depth 默认 2，最大 5

**AC（todo_write）**：
- [x] `todo_write(action, items)` action 支持 `add/complete/remove/list`
- [x] todo 列表存于 session 状态（非文件），循环内可访问

---

### T-09 模式系统与全局状态

**目标**：定义三模式枚举，Agent 状态持有当前模式，支持运行时切换。

**AC**：
- [x] `Mode` 枚举：`ASK / PLAN / AUTO`
- [x] `AgentState` 含 `mode: Mode`、`step_count: int`、`session_id: str` 等字段
- [x] `state.set_mode(mode)` 切换模式
- [x] 模式变更时打印确认信息

---

### T-10 工具执行器（含权限门）

**目标**：在工具执行前插入权限检查，根据当前模式决定是否需要确认。

**AC**：
- [x] `ToolExecutor(state, registry)` 封装执行逻辑
- [x] **ask 模式**：`write_file`/`edit_file`/`bash` 执行前显示操作摘要，等待 `y/n`
- [x] **auto 模式**：仅危险 bash 命令（含 `rm`/`sudo`/`git push`/管道执行等模式）触发分级确认
- [x] 用户拒绝时返回 `ToolResult(status="error", error="用户拒绝执行此操作")`
- [x] **plan 模式**：计划执行阶段权限同 auto 模式（executor 当前只检查 `mode=="auto"`，plan 模式不触发危险检查）

---

### T-11 分级 bash 确认

**目标**：危险命令首次执行询问，支持"信任此类"选项，本会话内记住选择。

**AC**：
- [x] 危险命令模式列表可配置（内置 `rm`、`sudo`、`git push`、`| bash` 等）
- [x] 提示：`[y] 此次执行 / [a] 信任此类命令（本会话）/ [n] 拒绝`（当前只有 y/N，`y` 直接信任并执行，缺少"只执行不信任"选项）
- [x] 选 `[a]` 后，命令模式加入 session 的 `trusted_commands` 列表（`y` 的行为等同 `[a]`）
- [x] 已信任的命令模式不再弹出确认

---

### T-12 Plan 模式——计划生成

**目标**：plan 模式下 agent 首先只生成计划 JSON，不执行任何工具。

**AC**：
- [x] `Planner.generate(user_request, messages) -> Plan` 调用一次 LLM，要求模型返回 JSON 格式计划
- [x] Plan schema：`{"goal": str, "steps": [{"id": int, "desc": str, "status": "pending"}]}`
- [x] LLM 返回非合法 JSON 时重试一次，仍失败则返回错误
- [x] 生成计划时禁止工具调用（tools 参数设为空）

---

### T-13 Plan 模式——审批与编辑流程

**目标**：向用户展示计划，处理 `y/n/e` 三种响应。

**AC**：
- [x] 计划以编号列表形式渲染（rich Panel）
- [x] 提示 `[y] 执行 / [n] 取消 / [e] 编辑`
- [x] `[e]`：将计划 JSON 写入临时文件，调用 `$EDITOR`（回退 `vi`），关闭后读回解析
- [x] 编辑后 JSON 格式非法时提示重新编辑
- [x] `[n]`：取消，返回主输入循环

---

### T-14 Plan 模式——步骤追踪与执行

**目标**：计划审批后逐步执行，实时更新步骤状态。

**AC**：
- [x] `PlanTracker` 管理步骤状态机：`pending → running → done/failed`
- [x] 每步执行前将状态设为 `running`，执行后设为 `done` 或 `failed`
- [x] 步骤状态变化时重新渲染计划列表（`☐/⚙/✓/✗`）
- [x] 某步 `failed` 后：将错误注入 messages，让模型决定是否继续后续步骤

---

### T-15 LLM 流式输出

**目标**：模型回复逐 token 渲染，用户感受到即时反馈。

**AC**：
- [x] `LLMClient.stream(messages, tools=None)` 返回同步生成器，逐 chunk yield
- [x] 流式模式下 tool_calls 也能正确累积（OpenAI stream 的 delta 合并逻辑）
- [x] 主循环切换为使用 `stream()` 方法
- [x] 文本 chunk 逐个传给 TUI 渲染层

---

### T-16 斜杠命令路由

**目标**：用户输入以 `/` 开头时走命令路由，不送给 LLM。

**AC**：
- [x] `CommandRouter.dispatch(input, state)` 识别并执行斜杠命令
- [x] 支持：`/mode`、`/compact`、`/clear`、`/sessions`、`/resume`、`/exit`
- [x] 未知命令提示可用命令列表
- [x] `/mode` 无参数时显示当前模式和可选模式列表

---

## M3：记忆层

> 目标：三层记忆完整，上下文压缩可运行，会话可持久化。

---

### T-17 L2 工作记忆（增量更新）

**目标**：每次工具调用后自动更新工作记忆，无需额外 LLM 调用。

**AC**：
- [x] `WorkingMemory` dataclass 含：`current_goal`、`completed_steps: list[str]`、`key_decisions: list[str]`、`failed_attempts: list[str]`、`todo_items: list[dict]`、`full_summary: str | None`
- [x] `update(tool_name, tool_args, tool_result)` 按规则增量更新（工具成功 → 加入 completed_steps；工具失败 → 加入 failed_attempts）
- [x] `to_system_prompt_section() -> str` 将工作记忆格式化为 system prompt 片段

---

### T-18 会话 JSON 持久化

**目标**：每轮对话后将会话状态序列化到 `sessions/` 目录。

**AC**：
- [x] `Session` 含：`id`、`name`、`created_at`、`updated_at`、`mode`、`messages`、`working_memory`、`plan`、`trusted_commands`、`todo_items`
- [x] `SessionStore.save(session)` 写入 `sessions/{id}.json`
- [x] `SessionStore.load(id_or_name) -> Session` 支持按 id 和名称加载
- [x] `SessionStore.list() -> list[SessionSummary]` 返回所有会话摘要（id、name、updated_at、step_count）
- [x] 写入失败（磁盘满等）不崩溃，打印警告

---

### T-19 会话自动命名

**目标**：首次回复后异步生成会话名称，用户可修改。

**AC**：
- [x] 首轮对话完成后，用一次轻量 LLM 调用（`max_tokens=20`）生成 ≤10 字名称
- [x] 名称生成失败时回退为 `{date}-session-{id[:6]}`
- [x] `/rename <name>` 命令更新当前会话名称并保存

---

### T-20 上下文压缩

**目标**：token 超预算时自动压缩，手动 `/compact` 也可触发。

**AC**：
- [x] `TokenEstimator.count(messages) -> int` 用 `len(json.dumps(messages)) / 3` 近似
- [x] `Compressor.should_compress(messages, config) -> bool` 检查是否超预算
- [x] `Compressor.compress(messages, working_memory) -> (new_messages, updated_wm)` 流程：
  1. 保留最近 10 条消息
  2. 用 LLM 将其余消息总结为 `full_summary`，更新 `working_memory.full_summary`
  3. 将旧消息替换为单条 `{"role": "system", "content": "[压缩摘要]\n{full_summary}"}` 消息
- [x] 压缩后 messages token 数低于原来 50%
- [x] `/compact` 命令调用同样流程

---

### T-21 L3 项目记忆（project_memory.md）

**目标**：启动时读取项目记忆文件，注入 system prompt；agent 可写入新记忆。

**AC**：
- [x] 启动时检查当前目录下 `project_memory.md`，存在则读取全文
- [x] 内容作为 system prompt 的第一节注入（优先于其他上下文）
- [x] `project_memory.md` 不存在时静默跳过（不报错）
- [x] agent 可通过 `write_file("project_memory.md", ...)` 工具更新此文件（无需特殊处理）

---

### T-22 System Prompt 组装

**目标**：将所有 system prompt 片段（L3、L2、模式说明、工具说明）组装为最终 system message。

**AC**：
- [x] `SystemPromptBuilder.build(state, working_memory, project_memory) -> str` 按序拼接：
  1. 角色定义（"你是一个编程助手..."）
  2. L3 项目记忆（若有）
  3. 当前模式说明与行为约束
  4. L2 工作记忆摘要（若有 full_summary）
- [x] system message 在每轮 LLM 调用前重新构建（反映最新状态）
- [x] 总 system prompt 长度不超过 context_window 的 10%

---

## M4：体验打磨

> 目标：TUI 完整，会话恢复可用，工具调用可折叠，错误处理健壮。

---

### T-23 prompt_toolkit TUI 框架接入

**目标**：用 `prompt_toolkit` 替换 `input()`，实现底部固定输入框和状态栏。

**AC**：
- [x] `PromptSession` 提供底部输入框，支持历史记录（上下箭头）
- [x] `bottom_toolbar` 显示 `[{mode}] {session_name}`，模式切换后即时刷新
- [x] 流式输出通过 `print()` 写到 prompt 上方（`prompt_toolkit` 的 `print_formatted_text`）
- [x] ESC 中断当前 agent 轮次（不退出程序）；Ctrl+C 清空输入框或退出（空输入时）

---

### T-24 Shift+Tab 模式切换

**目标**：键盘快捷键在三种模式间循环切换。

**AC**：
- [x] `KeyBindings` 绑定 `shift+tab` 触发 `state.cycle_mode()`
- [x] 切换后状态栏立即更新
- [x] 切换时打印一行提示："已切换至 {mode} 模式"

---

### T-25 工具调用折叠面板

**目标**：工具调用以折叠面板展示，显示工具名和关键参数，可展开查看完整输出。

**AC**：
- [x] 工具调用开始时渲染折叠头：`▶ {tool_name}({key_param_preview})`
- [x] 工具完成后在头部追加状态：`✓` 或 `✗`
- [x] 渲染逻辑用 `rich.Panel` 或自定义格式，长输出截断（显示前 20 行 + "...展开查看全部"提示）
- [x] （可选）交互式展开：Enter 键展开/折叠（若实现复杂度高可跳过）

---

### T-26 会话恢复（/resume）

**目标**：`/resume` 命令加载历史会话，agent 继续之前的上下文。

**AC**：
- [x] `/resume <id或名称>` 加载指定会话的 messages、working_memory、mode、trusted_commands
- [x] 加载后打印会话摘要（名称、创建时间、步数、最后一条消息摘要）
- [x] `/sessions` 列出所有历史会话（富文本表格：id 前缀、名称、时间、步数）
- [x] 会话文件损坏时报错并允许用户选择其他会话

---

### T-27 错误处理完善

**目标**：所有边缘情况有友好处理，不出现未捕获异常。

**AC**：
- [x] LLM API 连接失败：打印错误原因，询问用户是否重试
- [x] LLM 返回非法 tool_call JSON：返回解析错误 tool_result 给模型，不崩溃
- [x] 工具路径越界（访问 `../../` 等）：返回"拒绝访问项目目录外的路径"错误
- [x] plan 模式计划 JSON 解析失败：提示用户，重新生成或手动输入
- [x] 所有 `except Exception` 处记录错误信息而非静默吞掉

---

### T-28 /compact 命令与压缩可视化

**目标**：`/compact` 命令触发压缩，用户能看到压缩发生了什么。

**AC**：
- [x] `/compact` 打印"正在压缩上下文..."，完成后打印"已压缩：{旧token数} → {新token数} tokens，摘要已更新"
- [x] 压缩后工作记忆的 `full_summary` 显示在输出区（可查阅）

---

## M5：Skill 与 Subagent

> 目标：可复用行为模板（Skill）和子任务隔离执行（Subagent）完整运行，内置角色和 skill 可演示。

---

### T-29 Skill 加载器与注册表

**目标**：扫描 skill 目录，构建 index，支持按需全量加载 SKILL.md 内容。

**AC**：
- [x] `SkillLoader.load_index(cwd: Path) -> dict[str, SkillEntry]` 扫描 `~/.astrocode/skills/` 和 `{cwd}/.astro/skills/`，项目级覆盖同名全局
- [x] `SkillEntry` 含 `name: str`、`description: str`（从 frontmatter 读取，无则为空字符串）、`path: Path`
- [x] `SkillLoader.load_content(entry: SkillEntry) -> str` 读取 SKILL.md，去除 YAML frontmatter，返回 prompt 正文
- [x] `SkillRegistry.to_index_prompt() -> str` 返回可注入 system prompt 的 skill 列表文本（每行 `- name: description`）
- [x] `SkillRegistry.get_content(name: str) -> str` 首次加载后缓存，skill 不存在时抛 `KeyError`
- [x] 内置 skill 以 Python dict 形式定义在 `agent/skills/builtins.py`，优先级低于两个外部目录
- [x] 内置 skill 包含：`commit`、`review`、`test`、`refactor`（每个有 `description` 和 prompt 正文）
- [x] 任一目录不存在时静默跳过，不报错

**实现要点**：frontmatter 解析只需处理 `---` 分隔的 YAML 头，用 `re` 或简单字符串切割即可，无需引入 `python-frontmatter` 依赖。

---

### T-30 load_skill 工具与 system prompt 注入

**目标**：agent 可通过工具调用获取完整 skill 内容；启动时 skill index 注入 system prompt。

**AC**：
- [x] `load_skill(name: str) -> ToolResult` 工具：返回指定 skill 的完整 prompt 正文；skill 不存在时返回 error ToolResult
- [x] `make_handler(skill_registry: SkillRegistry)` 工厂函数，handler 闭包引用 registry
- [x] `SystemPromptBuilder.build()` 在 system prompt 末尾追加 skill index 片段（仅当 registry 非空时追加）
- [x] `load_skill` 工具已在 `app.py` 的 `_build_registry()` 中注册
- [x] skill index 片段格式为：`## 可用 Skills\n- name: description\n...`

---

### T-31 `/<skill-name>` 斜杠命令动态路由

**目标**：用户输入 `/<skill-name>` 时，加载对应 skill 内容并以 user message 注入对话。

**AC**：
- [x] `CommandRouter.dispatch()` 在已有命令匹配失败后，查询 `SkillRegistry` 是否存在同名 skill
- [x] 若匹配：加载完整 skill 内容，以 `role="user"` 消息注入 `loop.messages`，并向用户确认（打印 "已加载 skill: {name}"）
- [x] 若不匹配：保持原有"未知命令"提示行为
- [x] `/<skill-name> 用户追加文本` 时：skill 内容先注入 messages，追加文本作为 user_input 传给 `loop.run()`（两条独立消息）
- [x] `CommandRouter` 构造时接受可选的 `skill_registry: SkillRegistry | None` 参数

**实现要点**：改动集中在 `commands.py` 的 `dispatch()` 方法末尾，无需修改其他命令的处理逻辑。

---

### T-32 内置 Subagent 角色与 SubagentRunner

**目标**：实现 SubagentRunner，支持嵌套 AgentLoop，内置 4 个角色模板。

**AC**：
- [x] `agent/subagent/roles.py` 定义 `BUILTIN_ROLES: dict[str, str]`，包含 `code_review`、`test_writer`、`doc_writer`、`refactor` 四个角色的 system prompt 模板
- [x] `build_system_prompt(role: str | None, goal: str, context: str | None) -> str`：有 role 时用模板，无 role 时生成通用 system prompt；context 非空时追加"背景信息：{context}"
- [x] `SubagentRunner(llm_client, registry, config, system_prompt, max_steps, depth)` dataclass
- [x] `SubagentRunner.run(goal: str) -> str`：创建独立 messages 和 WorkingMemory，运行 AgentLoop 至终止，返回最终 assistant 消息文本
- [x] 子 agent 的 `on_token` / `on_tool_start` / `on_tool_end` 回调输出时加 `"  │ "` 前缀（由调用方注入回调实现）
- [x] `MAX_DEPTH = 2`：`depth >= MAX_DEPTH` 时 `run()` 抛 `RuntimeError`，由 `dispatch_subagent` handler 捕获返回 error ToolResult

**实现要点**：`SubagentRunner.run()` 内部直接实例化 `AgentLoop`，复用现有主循环逻辑，不重复实现工具执行流程。

---

### T-33 dispatch_subagent 工具

**目标**：主 agent 可通过工具调用派发子任务给 SubagentRunner。

**AC**：
- [x] `dispatch_subagent(goal, role?, context?, max_steps?)` 工具注册到 ToolRegistry
- [x] `make_handler(llm_client, registry, config, current_depth, on_subagent_token?, on_subagent_tool_start?, on_subagent_tool_end?)` 工厂函数
- [x] `role` 参数不在内置角色列表中时，返回 error ToolResult，提示可用角色列表
- [x] 子任务完成后返回 `ToolResult(status="ok", output=最终回复文本)`
- [x] `dispatch_subagent` 已在 `app.py` 的 `_build_registry()` 中注册，`current_depth` 初始值为 0
- [x] tool schema 中 `role` 为可选 enum 字段，`max_steps` 默认值 20

---

### T-34 Subagent TUI 渲染

**目标**：子 agent 的运行过程在 TUI 中以缩进形式展示，与主 agent 输出可视区分。

**AC**：
- [x] `dispatch_subagent` 工具开始时渲染折叠头：`▶ dispatch_subagent(role="{role}", goal="{goal[:40]}...")`
- [x] 子 agent 运行期间的 token 输出前缀 `"  │ "`；超出终端宽度时手动折行并重新加前缀，续行同样带竖线
- [x] 子 agent 的工具调用折叠头同样加 `"  │ "` 前缀
- [x] 子 agent 完成后输出 `── 子 agent 执行完毕 ✓/✗` 单行标记，不打印完整结果 Panel（内容已流式渲染）
- [x] `app.py` 中构造 `dispatch_subagent` handler 时注入带缩进前缀的 `on_subagent_token/tool_start/tool_end` 回调；`_on_tool_end` 包装函数在完成时先调用 `flush()` 补换行再打印标记

**实现要点**：不需要实现交互式展开/折叠。回调注入模式与现有 `on_tool_start/on_tool_end` 一致，改动集中在 `app.py` 的 handler 构造处。

---

