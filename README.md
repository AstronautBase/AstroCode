# AstroCode

从零实现的 Python **编程智能体（coding agent）**，面向软件工程推免考核。

## 项目简介

AstroCode 不依赖任何 agent 框架（LangChain、AutoGen 等），通过 OpenAI 兼容接口与 LLM 交互，能够自主读写文件、执行命令，完成编程任务。

## 快速开始

```bash
# 创建并激活虚拟环境
python -m venv .venv
source .venv/Scripts/activate      # Git Bash / Windows
# .venv\Scripts\Activate.ps1       # PowerShell

# 安装依赖
pip install -r requirements.txt

# 配置（填入 API key、base_url、model）
cp .env.example .env

# 启动
python main.py

# 实时日志（另开终端）
tail -f logs/agent.log             # Git Bash / Linux
# Get-Content logs/agent.log -Wait # PowerShell

# 测试
pytest
pytest --cov=agent
```

> 每次新开终端都需要重新激活 `.venv`。

---

## 核心功能

### 三模式执行

| 模式 | 行为 | 切换 |
|------|------|------|
| `auto`（默认）| 自主执行；危险 bash 命令触发分级确认 | |
| `plan` | LLM 生成 Markdown 计划文件（保存在 `docs/plans/PLAN_*.md`）→ 用户 `[y/e/n]` 审批 → 逐步执行 | |
| `ask` | 每次写文件或执行命令前逐一确认，并展示 unified diff 预览 | |

切换：`/mode [ask|plan|auto]` 或 **Shift+Tab** 循环

### Plan 模式

plan 模式通过 LLM 生成 Markdown 计划文件（保存在 `docs/plans/PLAN_*.md`）。生成后 TUI 展示文件内容并提示：
- `[y]` 开始执行
- `[e]` 用系统编辑器打开文件修改后确认
- `[n]` 取消

每个步骤由 PlanTracker 管理状态；步骤完成后自动写回 Markdown 文件的 checkbox。

### 验证闭环

每次代理循环结束时，若有文件被修改但未运行测试，系统自动向下一轮注入验证要求（最多一次）。循环结束后 TUI 展示完成摘要：已修改文件、测试结果。

### Todo 面板

auto 模式下 LLM 可用 `todo_write` 工具管理步骤列表；TUI 在循环结束后展示 completion_summary（含已修改文件和测试状态）。子 agent 的 todo 列表与父 agent 隔离。

---

### 斜杠命令

| 命令 | 功能 |
|------|------|
| `/mode [ask\|plan\|auto]` | 切换执行模式 |
| `/sessions` | 列出历史会话 |
| `/resume <id或名称>` | 恢复指定会话 |
| `/compact` | 手动触发上下文压缩 |
| `/clear` | 清空对话历史（不删文件） |
| `/rename <name>` | 重命名当前会话 |
| `/exit` | 退出 |
| `/<skill-name> [text]` | 执行 skill（动态注册） |

内置 skill 命令：`/commit`、`/review`、`/test`、`/refactor`

---

### 键盘快捷键

| 快捷键 | 功能 |
|--------|------|
| **Enter** | 提交输入 / 确认回复 |
| **Alt+Enter** | 插入换行（多行输入） |
| **Shift+Tab** | 循环切换模式：AUTO → PLAN → ASK |
| **PageUp / PageDown** | 滚动输出区 ±20 行 |
| **Ctrl+End** | 跳到底部（恢复自动追尾） |
| **Escape**（运行时） | 取消当前 agent 轮次 |
| **Ctrl+C** | 清空输入行 / 退出 |
| **Ctrl+D** | 退出应用 |

---

### 内置工具（10 个）

| 工具 | 功能 | 关键参数 |
|------|------|---------|
| `read_file` | 读取文件，支持行号范围 | `path`, `start_line?`, `end_line?` |
| `write_file` | 覆写/新建文件 | `path`, `content` |
| `edit_file` | 精确字符串替换（替换串必须唯一） | `path`, `old_string`, `new_string` |
| `bash` | 执行 shell 命令 | `command`, `timeout=30` |
| `glob` | glob 模式文件匹配 | `pattern`, `path="."` |
| `grep` | 正则搜索文件内容 | `pattern`, `path`, `flags="i\|m"` |
| `list_dir` | 树状列出目录（depth 0-5） | `path="."`, `depth=2` |
| `todo_write` | 待办事项管理 | `action=add\|complete\|remove\|list` |
| `load_skill` | 加载 skill 完整内容 | `name` |
| `dispatch_subagent` | 派发子 agent 执行独立任务 | `goal`, `role?`, `context?`, `max_steps=20` |

**权限门：**
- ask 模式：`write_file`、`edit_file`、`bash` 需逐一确认
- auto/plan 模式：bash 命令匹配危险模式（`rm`、`sudo`、`git push`、`| bash` 等 9 项）触发分级确认；`[a]始终信任` 加入 trusted_commands

---

### Skill 系统

内置 skill：`commit`、`review`、`test`、`refactor`

加载优先级：项目级 `.astro/skills/` > 全局 `~/.astrocode/skills/` > 内置

每个 skill 是带 frontmatter 的 Markdown 文件，`description` 字段用于索引注入 system prompt，正文作为完整 prompt 内容。

---

### SubAgent 系统

`dispatch_subagent` 工具可将独立子任务派发给嵌套 agent 执行，最大嵌套深度为 2。

内置角色：

| 角色 | 定位 |
|------|------|
| `code_review` | 按 Critical/Major/Minor 分类的代码审查 |
| `test_writer` | pytest 测试用例生成 |
| `doc_writer` | 技术文档撰写 |
| `refactor` | 保持行为不变的代码重构 |

子 agent 复用父 agent 的 `LLMClient` 和 `ToolRegistry`，继承模式和权限回调。

---

### 三层记忆

| 层 | 存储 | 生命周期 | 注入时机 |
|----|------|---------|---------|
| **L3** `project_memory.md` | 项目目录文件 | 持久 | 启动读入；`write_file` 后自动刷新 |
| **L2** `WorkingMemory` | 内存 + Session JSON | 会话内 | 每轮重建 system message 时注入 |
| **L1** `messages` | 内存列表 | 会话内 | 原始历史；超 token 预算后触发压缩 |

**WorkingMemory 字段：**

```
current_goal          当前用户输入
events                事件日志（上限 50 条，超限淘汰旧事件）
changed_files         已修改文件快照（事件淘汰后仍保留）
verification_status   最近验证状态：passed/failed/skipped/unavailable/unknown
last_test             最后一次验证结果快照
todo_items            待办事项列表
full_summary          Compressor 生成的压缩摘要
```

---

### 上下文压缩

触发条件：`estimate_tokens(messages) > context_window × 0.7`

流程：保留最近 10 条消息 → LLM 摘要其余消息 → 更新 `working_memory.full_summary` → 替换为单条摘要消息

---

### 会话持久化

会话存储在 `sessions/{id}.json`，ID 格式为 `sess_YYYYMMDD_XXXXXX`。

**Session 字段：**

```
id                 唯一标识
name               会话名称
created_at         创建时间（ISO）
updated_at         最后更新时间（ISO）
mode               执行模式
messages           完整消息历史
working_memory     L2 工作记忆快照
plan               当前执行计划（可为空，向后兼容保留）
plan_path          计划 Markdown 文件路径（e.g., "docs/plans/PLAN_*.md"）
trusted_commands   已信任的危险命令
todo_items         待办事项
```

---

## 配置参数（.env）

| 变量 | 必填 | 默认值 | 说明 |
|------|------|--------|------|
| `OPENAI_API_KEY` | ✓ | — | API key |
| `OPENAI_BASE_URL` | ✓ | — | 兼容接口地址 |
| `MODEL_NAME` | ✓ | — | 模型名称 |
| `DEFAULT_MODE` | | `auto` | 启动默认模式 |
| `MAX_STEPS` | | `50` | 单轮最大步骤数 |
| `CONTEXT_WINDOW` | | `128000` | LLM 上下文窗口 |
| `CONTEXT_BUDGET_RATIO` | | `0.7` | 压缩触发比例 |
| `LOG_LEVEL` | | `INFO` | `DEBUG` / `INFO` |

---

## 项目文档

| 文档 | 说明 |
|------|------|
| [docs/TICKETS.md](docs/TICKETS.md) | 开发 ticket，含验收标准 |
| [docs/PRD.md](docs/PRD.md) | 产品需求和优先级 |
| [docs/SPEC.md](docs/SPEC.md) | 接口契约和测试接缝 |
| [docs/design-docs/](docs/design-docs/) | 设计决策记录 |
| [AGENTS.md](AGENTS.md) | AI 协作指南（架构决策、代码规范） |
