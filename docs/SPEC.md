# Spec: AstroCode — 编程智能体

## Problem Statement

软件工程专业推免要求独立设计并实现一个编程智能体（coding agent）：它通过与大语言模型（LLM）交互，能自主地读写文件、执行命令，完成用户交给它的编程任务。现有 agent 框架（LangChain、AutoGen 等）不能使用，需要从零实现对话历史管理、工具定义与本地执行、模型输出解析、循环终止、错误处理等核心逻辑。

## Solution

实现一个本地运行的 Python coding agent，具备：
- 基于 OpenAI 兼容接口的 LLM 对话能力（可配置 baseUrl/apiKey）
- 8 个本地工具（文件读写、shell 执行、目录搜索等）
- 三种执行模式（ask / plan / auto），覆盖从保守到自主的使用场景
- 三层记忆机制（原始历史 L1、工作记忆 L2、项目记忆 L3）及自动上下文压缩
- 基于 prompt_toolkit + rich 的 TUI，含流式输出、计划步骤可视化、底部状态栏
- JSON 文件持久化会话，支持按 session-id 或名称恢复

## User Stories

### 基础对话
1. 作为用户，我想在终端启动 agent 并输入编程任务，使 agent 能理解我的意图并开始执行。
2. 作为用户，我想看到 LLM 的回复以流式打字机效果逐 token 打印，使等待过程有即时反馈。
3. 作为用户，我想输入 `/exit` 退出 agent，使我可以随时终止会话。
4. 作为用户，我想输入 `/clear` 清空当前对话历史（不删文件），使我可以开启新话题而不用重启进程。

### 模式系统
5. 作为用户，我想启动时默认进入 auto 模式，使 agent 能立即自主执行任务而无需每步确认。
6. 作为用户，我想通过 `/mode plan` 切换到计划模式，使 agent 先出计划供我审批再执行。
7. 作为用户，我想通过 `/mode ask` 切换到逐步确认模式，使每个写操作/命令执行前都经过我的同意。
8. 作为用户，我想通过 Shift+Tab 快捷键在三种模式间循环切换，使模式切换不需要打字命令。
9. 作为用户，我能在底部状态栏随时看到当前模式和会话名称，使我不会忘记当前处于何种权限状态。

### 计划模式
10. 作为用户，在 plan 模式下提交任务后，我想先看到一份结构化的执行计划（有编号步骤和描述），使我能在 agent 行动前理解它的意图。
11. 作为用户，审批计划时我可以选择 `[y]` 执行、`[n]` 取消、`[e]` 编辑，使我能在执行前修正不合理的步骤。
12. 作为用户，选择 `[e]` 后系统打开编辑器让我修改计划 JSON，关闭后 agent 按修改后的计划执行，使人机协作更精确。
13. 作为用户，我想看到每个计划步骤的状态从 `☐`（待执行）→ `⚙`（执行中）→ `✓`（完成）或 `✗`（失败）实时变化，使我能追踪进度。

### 工具执行
15. 作为用户，我想让 agent 读取指定文件内容（支持行号范围），使它能精确获取代码片段。
16. 作为用户，我想让 agent 覆写或新建文件，使它能完成代码生成任务。
17. 作为用户，我想让 agent 用精确字符串替换方式编辑文件（而非整体覆写），使误操作风险最小。
18. 作为用户，我想让 agent 执行 shell 命令（如运行测试、安装依赖），使它能完成完整的开发工作流。
19. 作为用户，我想让 agent 用 glob 模式匹配文件，使它能快速定位目标文件。
20. 作为用户，我想让 agent 在文件内容中做正则搜索（grep），使它能找到特定代码模式。
21. 作为用户，我想让 agent 列出目录结构，使它能了解项目布局。
22. 作为用户，我想让 agent 维护一个 todo 列表（可增删改查），使它在非计划模式下也能展示自己的工作进度。

### 权限与安全
23. 作为用户，执行 bash 命令时，某类命令（如 rm、git push）首次出现时会弹出确认提示，使我不会因 agent 误操作丢失数据。
24. 作为用户，确认过"信任此类命令"后，同类命令在当前会话不再重复询问，使体验流畅。
25. 作为用户，ask 模式下每次文件写操作前我都能看到 diff 预览并选择确认/取消，使我对所有变更有完整控制权。

### 工具调用可视化
26. 作为用户，我想在输出区看到工具调用的折叠条目（显示工具名和关键参数），使我知道 agent 正在做什么。
27. 作为用户，我可以展开工具调用条目查看完整的输入参数和返回结果，使我能调试 agent 的行为。
28. 作为用户，工具执行出错时，错误信息显示在输出区，agent 继续尝试解决，使工作流不因单次失败中断。

### 记忆与上下文
29. 作为用户，当对话历史超过 context window 70% 时，agent 自动压缩旧历史并生成摘要，使长任务不会因超出 token 限制而失败。
30. 作为用户，我可以输入 `/compact` 手动触发上下文压缩，使我能主动控制 token 用量。
31. 作为用户，agent 在整个任务过程中维护工作记忆（当前目标、已完成步骤、关键决策、失败尝试），使压缩后它仍记得任务背景。
32. 作为用户，agent 能读取项目目录下的 `project_memory.md` 文件并将其内容注入 system prompt，使它能记住项目级别的约定和偏好。
33. 作为用户，agent 能在 `project_memory.md` 中写入新的项目记忆，使跨会话的上下文得以保留。

### 会话持久化与恢复
34. 作为用户，每次对话自动保存为 JSON 文件（含消息历史、工作记忆、模式状态、权限记录），使意外退出不丢失进度。
35. 作为用户，会话被自动命名（agent 根据对话内容生成），使我不需要手动给每次对话取名。
36. 作为用户，我可以修改会话名称，使会话列表更易于识别。
37. 作为用户，输入 `/sessions` 查看历史会话列表（含名称、时间、摘要），使我能找到想恢复的会话。
38. 作为用户，输入 `/resume <id或名称>` 恢复指定会话，agent 重新加载历史并继续，使长任务可以分多次完成。

### Skill 系统
40. 作为用户，我想在 `~/.astrocode/skills/` 或项目 `.astro/skills/` 目录中放置 skill 目录（含 `SKILL.md`），使 agent 启动时自动识别这些可复用的行为模板。
41. 作为用户，我想输入 `/<skill-name>` 触发指定 skill，agent 立即以该 skill 的 prompt 指引行事，使我无需每次重新描述规范和要求。
42. 作为用户，我想让 agent 在 system prompt 中看到所有可用 skill 的名称和描述，使它能自主判断是否需要加载某个 skill 来辅助当前任务。
43. 作为用户，我想项目级 skill 能覆盖全局同名 skill，使我能为特定项目定制行为而不影响其他项目。

### Subagent 系统
44. 作为用户，我想让主 agent 能自主决定将某个子任务派发给独立的 subagent 执行，使复杂任务的子步骤上下文相互隔离、不干扰主对话。
45. 作为用户，我想通过自然语言（如"派一个 subagent 去审查 src/"）显式要求主 agent 使用 subagent，使我能按需控制任务的执行方式。
46. 作为用户，我想在 TUI 中看到 subagent 的执行过程（带缩进的工具调用和输出），使我能追踪子任务的进展。
47. 作为用户，我想通过 `role` 参数指定内置 subagent 角色（code_review / test_writer / doc_writer / refactor），使我无需为常见任务编写 system prompt。

### 配置
39. 作为用户，我能通过 `.env` 文件配置 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`MODEL_NAME`、`DEFAULT_MODE`、`MAX_STEPS`，使部署任何 OpenAI 兼容的提供商都只需改配置而不改代码。

## Implementation Decisions

### 模块划分

- **`agent/core/`** — 主循环（loop.py）、全局状态（state.py，含模式、步数计数器、当前计划）、配置（config.py，从 .env 读取）
- **`agent/llm/`** — OpenAI 兼容客户端封装（client.py）、流式响应处理（stream.py）
- **`agent/tools/`** — 工具注册表（registry.py）、执行器含权限门（executor.py）、各工具实现（含 load_skill、dispatch_subagent）
- **`agent/memory/`** — L2 工作记忆（working_memory.py）、会话 JSON 持久化（session.py）、上下文压缩器（compressor.py）
- **`agent/plan/`** — 计划生成（planner.py）、步骤状态追踪（tracker.py）
- **`agent/skills/`** — Skill 扫描加载（loader.py）、注册表（registry.py）、内置 skill 定义（builtins.py）
- **`agent/subagent/`** — SubagentRunner（runner.py）、内置角色模板（roles.py）
- **`agent/tui/`** — prompt_toolkit 应用入口（app.py）、rich 渲染（renderer.py）、斜杠命令路由（commands.py）
- **`sessions/`** — 会话 JSON 文件存放目录

### Agent 主循环

```
用户输入
  → 斜杠命令？→ 本地处理，不送 LLM
  → plan 模式？→ planner.generate() → 用户审批 → 执行
  → 其他模式：
      while True:
        response = llm.stream(messages)
        if no tool_call or steps >= MAX_STEPS: break
        results = tool_executor.run(tool_calls)   # 含权限门
        working_memory.update(tool_calls, results)
        messages.append(assistant_msg + tool_results)
        check_token_budget() → maybe compress()
```

### 工具执行管线

每次工具调用经过：权限门（ask/tiered 模式检查）→ 工具 handler 执行 → ToolResult（含 status/output/error）→ 格式化为 tool_result 消息。错误信息作为正常 tool_result 返回给模型，不抛异常中断循环。

### 计划格式（原型决策）

```json
{
  "goal": "重构 utils.py",
  "steps": [
    {"id": 1, "desc": "读取 utils.py 了解现有结构", "status": "pending"},
    {"id": 2, "desc": "分析函数职责，识别重构点", "status": "pending"},
    {"id": 3, "desc": "重写并写回文件", "status": "pending"}
  ]
}
```

`status` 字段取值：`pending | running | done | failed`。计划存于 session JSON，步骤状态随执行实时更新。

### 记忆架构

- **L1**：`messages` 列表，直接送 LLM，超 token 预算后旧条目被 L2 摘要替代
- **L2**：`WorkingMemory` dataclass，字段 `current_goal / completed_steps / key_decisions / failed_attempts / todo_items`，每次工具调用后增量更新；压缩时 LLM 生成 `full_summary` 字段注入 system prompt
- **L3**：`project_memory.md`，启动时读取全文注入 system prompt；agent 通过 `write_file` 工具更新

### 上下文压缩触发

估算当前 messages token 数（`len(json.dumps(messages)) / 3` 近似），超过 `context_window * 0.7` 时触发。压缩调用一次 LLM，输入为旧消息列表，输出为结构化 L2 摘要，旧消息替换为单条 `system` 摘要消息。

### TUI 布局

使用 `prompt_toolkit` 的 `PromptSession` + `bottom_toolbar`（显示模式和会话名）+ `key_bindings`（Shift+Tab 切换模式）。输出区用 `rich.Console` + `rich.Live` 渲染流式内容。工具调用以可折叠的 `rich.Panel` 展示，计划步骤用带状态符号的列表实时更新。

### 模式与权限

- `auto`：bash 命令进分级确认逻辑（首次出现询问，记住选择）；文件写操作不询问
- `plan`：先走 planner，审批后进入类 auto 执行
- `ask`：所有 `write_file`/`edit_file`/`bash` 调用前显示预览，等待 `y/n`

分级确认的"已信任命令模式"存于 session JSON，仅当前会话有效（不跨会话持久化）。

### 斜杠命令集

`/mode [ask|plan|auto]` · `/sessions` · `/resume <id|name>` · `/compact` · `/clear` · `/exit`

### 循环终止条件

1. 模型回复不含任何 `tool_call`（主条件）
2. 步数计数器 ≥ `MAX_STEPS`（默认 50，兜底防死循环）

### 配置（.env）

`OPENAI_API_KEY` · `OPENAI_BASE_URL` · `MODEL_NAME` · `DEFAULT_MODE`（默认 `auto`）· `MAX_STEPS`（默认 `50`）· `CONTEXT_BUDGET_RATIO`（默认 `0.7`）

## Testing Decisions

### 什么是好的测试

- 只测外部行为（工具的输入→输出、主循环在给定 LLM 响应下的决策），不测内部实现细节
- 测试应与具体文件名、类名解耦，针对接口契约而非实现
- 优先集成测试（mock LLM，真实工具执行），而非大量 unit test

### 测试的主要接缝

**接缝 1：工具执行器**（最高可测接缝）  
输入：工具名 + 参数字典；输出：`ToolResult`。可在无 LLM 的情况下测试所有工具的正确性、错误处理、权限门行为。

**接缝 2：Agent 主循环**（端到端 mock 测试）  
Mock LLM client，注入预设的"先返回 tool_call，再返回纯文本"序列，验证：循环在正确时机终止、工具被正确调用、MAX_STEPS 兜底生效。

**接缝 3：会话持久化**  
输入：`Session` 对象；验证：序列化→写文件→读文件→反序列化后与原对象等价。

**接缝 4：上下文压缩器**  
输入：超预算的 messages 列表 + mock LLM；验证：输出的 messages 长度缩短、L2 摘要字段非空。

### 测试范围

- 全部 8 个工具：覆盖正常路径 + 常见错误路径（文件不存在、bash 返回非零、glob 无匹配）
- 主循环：≥3 种场景（无工具调用立即终止、多轮工具调用后终止、MAX_STEPS 超限）
- 会话 JSON 序列化/反序列化
- 压缩触发逻辑
- Skill 加载：目录扫描、优先级覆盖、load_skill 工具返回正确内容
- Subagent：SubagentRunner mock LLM 运行终止、嵌套深度超限返回 error、dispatch_subagent 工具端到端

### 测试不覆盖

- TUI 渲染效果（依赖终端环境，手动演示验证）
- 模式切换的键盘快捷键（prompt_toolkit 层，手动验证）
- LLM 输出质量（不在本项目控制范围内）

## Out of Scope

- 远程会话（所有内容本地运行）
- Web UI / 浏览器访问
- 跨会话的分级确认记忆（trusted patterns 仅当前会话有效）
- 上下文窗口超限的滑动窗口截断（使用 LLM 摘要替代）
- RAG / 向量检索
- 多文件 diff 预览（ask 模式只做简单文本确认）
- 并行 subagent（多线程/多进程），仅支持串行派发
- Skill 参数化模板替换（$ARGS/$INPUT），skill prompt 为静态文本
- Skill 版本管理与发布平台

## Further Notes

- 项目规则：禁止使用 agent 框架（LangChain、AutoGen 等），可用模型厂商 API 客户端库
- 截止时间：2026 年 9 月 2 日 24:00（北京时间）
- 提交物：公开 Git 仓库（新建）+ README.txt（≤1000字）+ 演示视频（≤2分钟，mp4，≤200MB）
- API key 等凭据通过 `.env`（不入库）提供，`.env` 必须加入 `.gitignore`
- 演示视频建议展示：plan 模式生成计划→审批→执行全流程 + `/compact` 触发压缩 + `/resume` 恢复会话，三个场景覆盖全部核心特色
