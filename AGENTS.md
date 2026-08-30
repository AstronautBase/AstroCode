# AstroCode — AI 协作指南

本文件是所有 AI 会话的起点。阅读本文件可以快速理解项目上下文、架构决策和协作规则，**无需重复设计讨论**。

---

## 项目概述

AstroCode 是一个从零实现的 Python **编程智能体（coding agent）**，面向软件工程推免考核。

- 通过 OpenAI 兼容接口与 LLM 交互
- 自主读写文件、执行命令，完成编程任务
- **禁止**使用任何 agent 框架（LangChain、AutoGen、CrewAI 等）
- 所有核心逻辑自行实现：对话历史管理、工具定义与执行、模型输出解析、循环终止、错误处理

截止时间：**2026 年 9 月 2 日 24:00**

---

## 目录结构

```
AstroCode/
├── AGENTS.md               ← 你正在读的文件
├── main.py                 ← 入口：python main.py
├── .env                    ← 凭据（不入库）
├── .env.example            ← 配置模板
├── requirements.txt
├── agent/
│   ├── core/
│   │   ├── config.py       ← Config.from_env()，所有 .env 配置
│   │   ├── state.py        ← AgentState、Mode 枚举（ASK/PLAN/AUTO）
│   │   └── loop.py         ← Agent 主循环（核心）
│   ├── llm/
│   │   ├── client.py       ← OpenAI 兼容客户端，chat() / stream()
│   │   └── stream.py       ← 流式 chunk 合并逻辑
│   ├── tools/
│   │   ├── registry.py     ← ToolRegistry：注册 + to_openai_tools()
│   │   ├── executor.py     ← ToolExecutor：权限门 + 执行 + ToolResult
│   │   ├── read_file.py    ← 工具实现（同结构：SCHEMA + handler）
│   │   ├── write_file.py
│   │   ├── edit_file.py
│   │   ├── bash.py
│   │   ├── glob_tool.py
│   │   ├── grep_tool.py
│   │   ├── list_dir.py
│   │   ├── todo_write.py
│   │   ├── load_skill.py       ← 加载指定 skill 的完整 prompt 内容
│   │   ├── file_change_preview.py ← ask 模式文件级 unified diff 预览
│   │   └── dispatch_subagent.py ← 派发子任务给独立 SubagentRunner
│   ├── memory/
│   │   ├── working_memory.py  ← L2 工作记忆，每次工具调用后增量更新
│   │   ├── session.py         ← Session + SessionStore（JSON 文件持久化）
│   │   └── compressor.py      ← 上下文压缩（token 预算触发 + LLM 摘要）
│   ├── plan/
│   │   ├── planner.py      ← Planner.generate()：LLM 生成 JSON 计划
│   │   └── tracker.py      ← PlanTracker：步骤状态机 pending→running→done/failed
│   ├── skills/
│   │   ├── loader.py       ← SkillLoader：扫描目录，解析 SKILL.md frontmatter
│   │   ├── registry.py     ← SkillRegistry：index + 按需加载 + 缓存
│   │   └── builtins.py     ← 内置 skill（commit/review/test/refactor）
│   ├── verification/
│   │   └── verifier.py     ← Verifier：根据修改文件选择验证命令并返回 VerificationResult
│   ├── subagent/
│   │   ├── runner.py       ← SubagentRunner：嵌套 AgentLoop，MAX_DEPTH=2
│   │   └── roles.py        ← 内置角色模板（code_review/test_writer 等）
│   └── tui/
│       ├── app.py          ← prompt_toolkit 入口，组装所有依赖
│       ├── renderer.py     ← Rich 渲染：流式输出、工具折叠、计划进度
│       └── commands.py     ← CommandRouter：斜杠命令路由（含动态 skill 命令）
├── sessions/               ← 会话 JSON 文件（sessions/{id}.json）
└── docs/
    ├── SPEC.md             ← 功能规格（测试接缝、接口契约）
    ├── PRD.md              ← 产品需求文档（验收标准、优先级）
    ├── TICKETS.md          ← 31 个开发 tickets（T-01~T-31）
    ├── plans/              ← AI 实现计划（每次大任务前生成）
    ├── design-docs/        ← 设计决策记录
    └── reference/          ← 参考项目学习笔记（只读，勿修改）
```

---

## 核心架构决策（已定，不重新讨论）

### 三模式系统

| 模式 | 行为 |
|------|------|
| `auto`（默认） | 自由执行；危险 bash 命令触发分级确认 |
| `plan` | LLM 生成 Markdown 计划文件（`docs/plans/PLAN_*.md`）→ 用户 `[y/e/n]` 审批 → PlanTracker 逐步执行；步骤完成时写回 Markdown checkbox |
| `ask` | 每个写操作/bash 执行前逐一询问；write_file/edit_file 展示完整文件级 unified diff 预览 |

> ⚠️ **注意**：plan 模式执行阶段 `state.mode` 仍为 `PLAN`，不会自动变为 `AUTO`。
> 在 ToolExecutor 或其他权限门中新增检查时，危险操作的条件必须同时覆盖 `AUTO` 和 `PLAN`，
> 否则已审批的计划步骤将绕过权限检查。

切换：`/mode [ask|plan|auto]` 或 **Shift+Tab**

### WorkingMemory 事件模型（2026-08-30）

`WorkingMemory` 从平面字段列表改为事件日志（`events: list[WorkingEvent]`）加派生快照（`changed_files`、`verification_status`、`last_test`）。事件上限 50 条，淘汰时快照不丢失。`update()` 签名不变，兼容旧调用方。旧 JSON Session 格式通过 `from_dict()` 自动迁移。

### Verifier / FileChangePreview 模块

- `agent/verification/verifier.py`：根据修改文件和项目特征选择验证命令，运行并返回 `VerificationResult`。
- `agent/tools/file_change_preview.py`：计算完整文件级 unified diff，供 ask 模式展示真实变更预览。

### Plan 模式 Markdown 文件（2026-08-30）

`Planner.generate()` 返回 `(Plan, Path)` 而非单个 `Plan`。Markdown 文件是用户可读可编辑的制品；`PlanTracker` 是步骤状态权威，步骤完成时通过 `write_markdown()` 写回文件 checkbox。

### Subagent todo 隔离（2026-08-30）

`SubagentRunner` 为子 agent 注册独立的 `local_todos: list[dict]` 作为 `todo_write` handler 的 store，不再共享父级 `AgentState.todo_items`。子 agent 仍与父 agent 共享工作目录和文件工具，涉及写文件的操作仍经由父级权限回调。

### 三层记忆

```
L3  project_memory.md   项目目录下，启动时注入 system prompt
L2  WorkingMemory       每次工具调用后增量更新；压缩时生成 full_summary
L1  messages 列表       原始对话历史；超 token 预算（70%）后触发压缩
```

### Agent 主循环终止条件

1. 模型回复不含 `tool_call`（主条件）
2. `step_count >= MAX_STEPS`（默认 50，防死循环）

### 工具执行管线

```
权限门（ask/tiered 检查）→ tool handler → ToolResult → tool_result 消息 → 追加 messages
```

工具错误**不中断循环**，以 `ToolResult(status="error")` 返回给模型自行处理。

### 上下文压缩

`estimate_tokens(messages) > context_window * CONTEXT_BUDGET_RATIO` 时触发：
1. 保留最近 10 条消息
2. LLM 摘要旧消息 → 更新 `WorkingMemory.full_summary`
3. 旧消息替换为单条 system 摘要消息

---

## 工具规范

每个工具文件包含两个对象：

```python
SCHEMA: dict   # OpenAI function calling 格式的 JSON schema
handler: callable  # 实际执行函数，返回 ToolResult
```

新增工具时必须：
1. 在 `agent/tools/` 下新建文件，定义 `SCHEMA` 和 `handler`
2. 在 `agent/tui/app.py` 的 `_build_registry()` 中注册

---

## 斜杠命令

| 命令 | 功能 |
|------|------|
| `/mode [ask\|plan\|auto]` | 切换执行模式 |
| `/sessions` | 列出历史会话 |
| `/resume <id\|name>` | 恢复指定会话 |
| `/compact` | 手动触发上下文压缩 |
| `/clear` | 清空对话历史（不删文件） |
| `/rename <name>` | 重命名当前会话 |
| `/exit` | 退出 |

---

## 代码规范

### Python 风格

- Python **3.10+**，使用 `from __future__ import annotations` 支持新式类型注解
- 函数参数和返回值必须有类型注解
- 使用 `dataclass` 而非裸 `dict` 表示结构化数据
- 模块文件顶部必须有一行 docstring 说明模块职责

### 命名约定

- 类名：`PascalCase`
- 函数/变量：`snake_case`
- 常量：`UPPER_SNAKE_CASE`
- 工具文件命名：`{tool_name}.py`（与工具 schema name 对应），避免与标准库冲突时加 `_tool` 后缀（如 `glob_tool.py`）

### 错误处理

- 工具执行异常：捕获后返回 `ToolResult(status="error", error=str(e))`，**不向上抛**
- LLM API 错误：抛出自定义异常，由主循环/TUI 层统一展示
- 不使用裸 `except:` 或 `except Exception: pass`

### 文件操作安全

- 所有路径操作用 `pathlib.Path`
- 路径解析为绝对路径后检查是否在工作目录内（防路径穿越）
- 使用 `path.resolve()` 规范化路径

### 依赖原则

- `agent/core/` 不依赖 `agent/tui/`（避免循环依赖）
- `agent/tools/` 不依赖 `agent/memory/`（工具无状态）
- TUI 回调通过 `on_token`/`on_tool_start`/`on_tool_end` 注入 `AgentLoop`，不在 loop 里直接 import tui

### Stub 文件约定

当前 stub 文件中 `raise NotImplementedError` 标注了对应 ticket 编号（如 `# T-04 实现`）。实现时删除 `raise NotImplementedError` 这行，按 TICKETS.md 中的 AC 完成实现。

### 编码要求
- 优先选择简单、成熟的方案，避免过度设计和重复造轮子。
- 先检查项目现有代码、依赖和文档，再进行修改或新增。
- 从最小可用版本开始，逐步扩展功能，不为未来需求提前增加复杂度。
- 保持模块清晰、职责单一，优先复用已有能力。
- 架构决策考虑长期维护，避免只解决眼前问题的临时方案。
- 修改前先理解现有实现，尽量小范围改动，确保已有功能稳定
---

## 测试规范

### 运行测试

```bash
source .venv/Scripts/activate   # 先激活 .venv
pytest                           # 运行全部测试
pytest tests/tools/              # 只跑工具测试
pytest tests/core/               # 只跑主循环测试
pytest --cov=agent               # 带覆盖率报告
```

**实现任何功能后必须运行对应测试，确保全部通过再提交。**

### 测试原则

- 框架：`pytest`，测试目录结构与 `agent/` 对应（`tests/tools/`、`tests/memory/` 等）
- **只测外部行为**（输入→输出），不测私有方法或内部状态
- **优先集成测试**：工具层 mock LLM，在真实临时文件系统上运行；主循环用 mock LLM 注入预设响应序列验证循环行为
- 每个测试用 `tmp_path` fixture 隔离文件操作，不污染真实目录
- 文件工具有路径沙盒检查（`is_relative_to(cwd)`）时，测试必须用
  `monkeypatch.chdir(tmp_path)` 将 cwd 切换到临时目录，再用**相对路径**传参；
  直接传 `tmp_path` 绝对路径会被沙盒拒绝导致测试全部失败
- TUI 渲染、键盘快捷键、LLM 输出质量：手动验证，不写自动化测试

### 测试接缝（优先覆盖）

1. **工具执行器**：`ToolExecutor.execute(tool_name, args)` → `ToolResult`，无需 LLM
2. **Agent 主循环**：mock `LLMClient.chat()`，注入预设响应序列，验证终止条件
3. **会话持久化**：`SessionStore` 序列化/反序列化往返一致
4. **压缩器**：mock LLM，验证输出 messages 缩短、L2 摘要非空

---

## 日志系统

运行时日志写入 `logs/agent.log`（不影响 TUI 输出），在另一个终端实时观测：

```bash
# Git Bash / Linux
tail -f logs/agent.log

# PowerShell
Get-Content logs/agent.log -Wait
```

### 日志级别（在 `.env` 中配置）

```bash
LOG_LEVEL=DEBUG   # 查看 LLM 请求/响应、token 用量、每步状态
LOG_LEVEL=INFO    # 只看关键事件（默认，生产友好）
```

### 日志内容覆盖

- `agent.tui.app`：启动参数
- `agent.llm.client`：每次 API 请求的 model/messages 数量、响应的 finish_reason/token 用量
- `agent.core.loop`：每步的工具调用、结果 status、循环终止原因

新增模块时，在文件顶部加：

```python
from agent.core.logger import get_logger
log = get_logger(__name__)
```

然后在关键路径上加 `log.info(...)` / `log.debug(...)`。

---

## 开发流程

### 开始一个 ticket

1. 打开 [docs/TICKETS.md](docs/TICKETS.md)，找到对应 ticket（T-XX）
2. 阅读 AC（验收标准）列表
3. 检查依赖关系（TICKETS.md 底部依赖图），确保前置 ticket 已完成
4. 在 `docs/plans/` 下创建实现计划（复杂 ticket 需要）

### 实现完成后

1. 对照 AC 逐项验证
2. **运行 `pytest` 确认全部测试通过**（新功能需同时补充对应测试）
3. 在 TICKETS.md 中标记 AC 已完成（`- [x]`）

### 文档位置速查

| 需要什么 | 去哪里找 |
|----------|---------|
| 功能验收标准 | `docs/TICKETS.md` |
| 接口契约/测试接缝 | `docs/SPEC.md` |
| 优先级/用户故事 | `docs/PRD.md` |
| 设计决策记录 | `docs/design-docs/` |
| 实现计划 | `docs/plans/` |

---

## 禁止事项（重要）

- **不得**使用 agent 框架（LangChain、AutoGen、CrewAI、OpenAI Agents SDK 等）
- **不得**依赖 API 端托管的代码执行工具（Code Interpreter、Files API）
- **不得**将 `.env` 文件或 API key 提交到 git
- **不得**压缩或改写已推送的 git 历史（`git push --force`、`git rebase` 已推送分支）
- **不得**在仓库、README.txt 或演示视频中暴露 API key

---

## 快速启动

```bash
# 0. 创建并激活虚拟环境
python -m venv .venv

# 激活（Git Bash / Windows）
source .venv/Scripts/activate
# 或（PowerShell）
.venv\Scripts\Activate.ps1

# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置
cp .env.example .env
# 编辑 .env，填入真实的 OPENAI_API_KEY、OPENAI_BASE_URL、MODEL_NAME

# 3. 启动
python main.py

# 4. 运行测试
pytest
pytest --cov=agent   # 带覆盖率报告
```

> **注意**：每次新开终端都需要重新激活 `.venv`。
