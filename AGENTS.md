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
│   │   └── todo_write.py
│   ├── memory/
│   │   ├── working_memory.py  ← L2 工作记忆，每次工具调用后增量更新
│   │   ├── session.py         ← Session + SessionStore（JSON 文件持久化）
│   │   └── compressor.py      ← 上下文压缩（token 预算触发 + LLM 摘要）
│   ├── plan/
│   │   ├── planner.py      ← Planner.generate()：LLM 生成 JSON 计划
│   │   └── tracker.py      ← PlanTracker：步骤状态机 pending→running→done/failed
│   └── tui/
│       ├── app.py          ← prompt_toolkit 入口，组装所有依赖
│       ├── renderer.py     ← Rich 渲染：流式输出、工具折叠、计划进度
│       └── commands.py     ← CommandRouter：斜杠命令路由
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
| `plan` | 先 LLM 生成 JSON 计划 → 用户 Y/N/E 审批 → 执行 |
| `ask` | 每个写操作/bash 执行前逐一询问 |

切换：`/mode [ask|plan|auto]` 或 **Shift+Tab**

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

---

## 开发流程

### 开始一个 ticket

1. 打开 [docs/TICKETS.md](docs/TICKETS.md)，找到对应 ticket（T-XX）
2. 阅读 AC（验收标准）列表
3. 检查依赖关系（TICKETS.md 底部依赖图），确保前置 ticket 已完成
4. 在 `docs/plans/` 下创建实现计划（复杂 ticket 需要）

### 实现完成后

- 对照 AC 逐项验证
- 运行相关测试（若已有）
- 在 TICKETS.md 中标记 AC 已完成（`- [x]`）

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
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置
cp .env.example .env
# 编辑 .env，填入真实的 OPENAI_API_KEY、OPENAI_BASE_URL、MODEL_NAME

# 3. 启动
python main.py
```
