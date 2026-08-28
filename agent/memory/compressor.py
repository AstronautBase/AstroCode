"""上下文压缩器：token 预算触发，LLM 摘要旧历史，更新 L2 工作记忆。"""

from __future__ import annotations

import json

from agent.core.config import Config
from agent.memory.working_memory import WorkingMemory

# 压缩时保留最近 N 条消息不动
RECENT_KEEP = 10


def estimate_tokens(messages: list[dict]) -> int:
    """粗略估算 token 数（字符数 / 3）。"""
    return len(json.dumps(messages, ensure_ascii=False)) // 3


def should_compress(messages: list[dict], config: Config) -> bool:
    budget = int(config.context_window * config.context_budget_ratio)
    return estimate_tokens(messages) > budget


def compress(messages: list[dict], working_memory: WorkingMemory, llm_client) -> tuple[list[dict], WorkingMemory]:
    """
    压缩消息列表：
    1. 保留最近 RECENT_KEEP 条
    2. 用 LLM 摘要其余消息，更新 working_memory.full_summary
    3. 返回 (新messages, 更新后的working_memory)
    """
    raise NotImplementedError  # T-20 实现
