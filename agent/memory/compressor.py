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


def compress(
    messages: list[dict],
    working_memory: WorkingMemory,
    llm_client,
) -> tuple[list[dict], WorkingMemory]:
    """
    压缩消息列表：
    1. 保留最近 RECENT_KEEP 条
    2. 用 LLM 摘要其余消息，更新 working_memory.full_summary
    3. 返回 (新messages, 更新后的working_memory)
    """
    if len(messages) <= RECENT_KEEP:
        # 消息太少，无需压缩；仍返回副本以保持接口一致
        return list(messages), working_memory

    old_messages = messages[:-RECENT_KEEP]
    recent_messages = messages[-RECENT_KEEP:]

    # 构建摘要请求（不传工具，纯摘要）
    summary_prompt = [
        {
            "role": "system",
            "content": (
                "请对以下对话历史进行简洁摘要（中文），重点保留：\n"
                "- 已完成的任务和操作结果\n"
                "- 关键决策和代码改动\n"
                "- 遇到的错误及其处理方式\n"
                "摘要应简洁，不超过 500 字。"
            ),
        },
        *old_messages,
        {"role": "user", "content": "请总结以上对话历史。"},
    ]

    original_tokens = estimate_tokens(messages)

    response = llm_client.chat(summary_prompt)
    summary = response.get("content", "")

    # 确保压缩后 token 数低于原来 50%：若摘要过长则截断
    summary_message: dict = {
        "role": "system",
        "content": f"[压缩摘要]\n{summary}",
    }
    new_msgs = [summary_message] + recent_messages
    if estimate_tokens(new_msgs) > original_tokens * 0.5:
        # 计算允许摘要占用的最大字符数（目标：压缩后总量 ≤ 原来 40%）
        target_tokens = int(original_tokens * 0.4)
        recent_tokens = estimate_tokens(recent_messages)
        max_summary_tokens = max(50, target_tokens - recent_tokens)
        max_summary_chars = max_summary_tokens * 3
        summary = summary[:max_summary_chars] + "…（摘要已截断）"
        summary_message = {
            "role": "system",
            "content": f"[压缩摘要]\n{summary}",
        }
        new_msgs = [summary_message] + recent_messages

    # 更新工作记忆（保留已有字段，只更新 full_summary）
    import dataclasses
    updated_wm = dataclasses.replace(working_memory, full_summary=summary)

    return new_msgs, updated_wm
