# AstroCode

从零实现的 Python **编程智能体（coding agent）**，面向软件工程推免考核。

## 项目简介

AstroCode 是一个不依赖任何 agent 框架（LangChain、AutoGen 等）的编程智能体，通过 OpenAI 兼容接口与 LLM 交互，能够自主读写文件、执行命令，完成编程任务。

## 开发状态

**当前里程碑**：M1 骨架开发中（31 个 ticket 待实现，截止 2026-09-02）

详细进度见 [docs/TICKETS.md](docs/TICKETS.md)

## 快速开始

### 1. 准备环境

```bash
# 创建虚拟环境
python -m venv .venv

# 激活（Git Bash / Windows）
source .venv/Scripts/activate
# 或（PowerShell）
.venv\Scripts\Activate.ps1

# 安装依赖
pip install -r requirements.txt
```

### 2. 配置

```bash
cp .env.example .env
# 用编辑器打开 .env，填入：
# OPENAI_API_KEY=your_key
# OPENAI_BASE_URL=your_base_url
# MODEL_NAME=your_model
```

### 3. 运行

```bash
python main.py

# 日志
# Git Bash / Linux
tail -f logs/agent.log
# PowerShell
Get-Content logs/agent.log -Wait
```

### 4. 测试

```bash
pytest
pytest --cov=agent   # 带覆盖率
```

> **注意**：每次新开终端都需要重新激活 `.venv`。

## 项目文档

| 文档 | 说明 |
|------|------|
| [docs/TICKETS.md](docs/TICKETS.md) | 31 个开发 ticket，含验收标准 |
| [docs/PRD.md](docs/PRD.md) | 产品需求和优先级 |
| [docs/SPEC.md](docs/SPEC.md) | 接口契约和测试接缝 |
| [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md) | AI 协作指南 |

## 核心功能（规划中）

- **三模式执行**：auto（自动）/ plan（计划审批）/ ask（逐步确认）
- **8 个内置工具**：read_file、write_file、edit_file、bash、glob、grep、list_dir、todo_write
- **三层记忆**：项目记忆（L3）+ 工作记忆（L2）+ 对话历史（L1）
- **上下文压缩**：长对话自动压缩，不丢失关键信息
- **会话持久化**：支持保存和恢复历史会话
