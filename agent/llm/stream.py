"""流式响应处理：将 OpenAI stream chunks 合并为完整的 tool_calls 和文本。"""

from __future__ import annotations


def merge_stream_chunks(chunks) -> tuple[str, list[dict]]:
    """
    消费 OpenAI stream，返回 (text_content, tool_calls)。
    tool_calls 中每项为 {"id": str, "name": str, "arguments": str}。
    """
    raise NotImplementedError  # T-15 实现
