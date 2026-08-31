"""上下文压缩器：token 预算触发，LLM 摘要旧历史，更新 L2 工作记忆。"""

from __future__ import annotations

import dataclasses
import json
import logging

from agent.core.config import Config

log = logging.getLogger(__name__)
from agent.memory.working_memory import WorkingMemory

# 压缩时保留最近 N 条消息不动
RECENT_KEEP: int = 10
_TARGET_RATIO: float = 0.5      # 压缩后/压缩前大小的目标比例
_COMPRESSION_RATIO: float = 0.4 # 截断后目标比例
_MIN_SUMMARY_TOKENS: int = 50   # 摘要最少 token 数
_MAX_SUMMARY_CHARS: int = 500   # 摘要字符上限


def estimate_tokens(messages: list[dict]) -> int:
    """粗略估算 token 数（字符数 / 3），用于预算决策而非计费。"""
    return len(json.dumps(messages, ensure_ascii=False)) // 3


def should_compress(messages: list[dict], config: Config) -> bool:
    """当消息估算长度超过 context_window 的预算比例时触发压缩。"""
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

    # 摘要旧历史并原样保留最近窗口；近期消息通常包含当前工具调用链，
    # 直接截断会让模型失去正在执行任务的上下文。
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
                f"摘要应简洁，不超过 {_MAX_SUMMARY_CHARS} 字。"
            ),
        },
        *old_messages,
        {"role": "user", "content": "请总结以上对话历史。"},
    ]

    original_tokens = estimate_tokens(messages)

    # 摘要请求不带 tools，避免模型把“总结”误判成需要执行工具的任务。
    response = llm_client.chat(summary_prompt)
    summary = response.get("content", "")

    # 确保压缩后 token 数低于原来 50%：若摘要过长则截断
    summary_message: dict = {
        "role": "system",
        "content": f"[压缩摘要]\n{summary}",
    }
    new_msgs = [summary_message] + recent_messages
    if estimate_tokens(new_msgs) > original_tokens * _TARGET_RATIO:
        # 第一次：截断摘要
        target_tokens = int(original_tokens * _COMPRESSION_RATIO)
        recent_tokens = estimate_tokens(recent_messages)
        max_summary_tokens = max(_MIN_SUMMARY_TOKENS, target_tokens - recent_tokens)
        max_summary_chars = max_summary_tokens * 3
        summary = summary[:max_summary_chars] + "…（摘要已截断）"
        summary_message = {
            "role": "system",
            "content": f"[压缩摘要]\n{summary}",
        }
        new_msgs = [summary_message] + recent_messages

        # 第二次验证：若 recent 本身已超预算，缩减保留窗口至 5 条
        if estimate_tokens(new_msgs) > original_tokens * _TARGET_RATIO:
            trimmed = recent_messages[-5:]
            new_msgs = [summary_message] + trimmed
            log.warning("压缩后仍超阈值（recent 窗口过大），已将保留窗口缩减至 %d 条", len(trimmed))

    # 更新工作记忆（保留已有字段，只更新 full_summary）
    updated_wm = dataclasses.replace(working_memory, full_summary=summary)

    return new_msgs, updated_wm
