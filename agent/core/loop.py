"""Agent 主循环：LLM 调用 → 工具执行 → 追加消息，直到任务完成。"""

from __future__ import annotations

from typing import Callable, Iterator

from agent.core.config import Config
from agent.core.logger import get_logger
from agent.core.state import AgentState, Mode
from agent.llm.client import LLMClient
from agent.memory.compressor import compress, should_compress
from agent.memory.prompt_builder import SystemPromptBuilder
from agent.memory.working_memory import WorkingMemory
from agent.tools.executor import ToolExecutor
from agent.tools.registry import ToolRegistry

log = get_logger(__name__)


class LLMError(RuntimeError):
    """LLM API 调用失败时抛出。"""


class AgentLoop:
    def __init__(
        self,
        config: Config,
        state: AgentState,
        registry: ToolRegistry,
        on_token: Callable[[str], None] | None = None,
        on_tool_start: Callable[[str, dict], None] | None = None,
        on_tool_end: Callable[[str, str, str], None] | None = None,
        confirm_callback: Callable[[str], str] | None = None,
    ):
        self.config = config
        self.state = state
        self.registry = registry
        self.llm = LLMClient(config)
        self.executor = ToolExecutor(state, registry)
        self.working_memory = WorkingMemory()
        self.messages: list[dict] = []
        self.project_memory: str = ""
        # 回调：供 TUI 层接收流式事件
        self.on_token = on_token or (lambda t: None)
        self.on_tool_start = on_tool_start or (lambda n, a: None)
        self.on_tool_end = on_tool_end or (lambda n, r, s: None)
        # 权限确认回调：None 时危险操作默认拒绝
        self._confirm_callback = confirm_callback

    def _build_system_message(self) -> dict | None:
        """构建当前轮次的 system message（每轮重建）。"""
        content = SystemPromptBuilder.build(
            self.state, self.working_memory, self.project_memory,
            context_window=self.config.context_window,
        )
        return {"role": "system", "content": content} if content else None

    def _run_once(self, messages: list[dict], tools: list[dict] | None) -> tuple[str, list[dict]]:
        """运行一轮 LLM 流式调用，返回 (text, tool_calls)，并触发 on_token 回调。"""
        text_parts: list[str] = []
        tool_calls: list[dict] = []
        try:
            for item in self.llm.stream(messages, tools):
                if isinstance(item, str):
                    text_parts.append(item)
                    self.on_token(item)
                else:
                    tool_calls.append(item)
        except Exception as e:
            raise LLMError(str(e)) from e
        return "".join(text_parts), tool_calls

    def run(self, user_input: str) -> str:
        """执行一轮用户请求，返回最终助手回复文本。"""
        import json

        log.info("用户输入: %s", user_input[:120])
        self.messages.append({"role": "user", "content": user_input})
        self.working_memory.current_goal = user_input  # T-17：记录当前目标
        self.state.reset_steps()

        tools = self.registry.to_openai_tools() or None

        while self.state.step_count < self.config.max_steps:
            step = self.state.step_count + 1

            # T-20：检查是否需要压缩
            if should_compress(self.messages, self.config):
                log.info("触发自动压缩，当前消息数=%d", len(self.messages))
                self.messages, self.working_memory = compress(
                    self.messages, self.working_memory, self.llm
                )
                log.info("压缩完成，新消息数=%d", len(self.messages))

            # 每轮重建 system message（含最新工作记忆）
            sys_msg = self._build_system_message()
            effective_messages = ([sys_msg] + self.messages) if sys_msg else list(self.messages)

            log.debug("step=%d 消息数=%d 调用 LLM", step, len(effective_messages))
            text, tool_calls = self._run_once(effective_messages, tools)
            assistant_msg: dict = {"role": "assistant", "content": text}
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            self.messages.append(assistant_msg)
            self.state.increment_step()

            if not tool_calls:
                log.info("step=%d 无工具调用，循环终止。回复长度=%d", step, len(text))
                return text

            log.debug("step=%d 工具调用数=%d", step, len(tool_calls))
            for tc in tool_calls:
                try:
                    name = tc["function"]["name"]
                    try:
                        args = json.loads(tc["function"]["arguments"])
                    except json.JSONDecodeError:
                        args = {}
                except (KeyError, TypeError) as e:
                    tc_id = tc.get("id", "tool_error") if isinstance(tc, dict) else "tool_error"
                    log.warning("tool_call 结构缺失字段: %s，tc=%s", e, str(tc)[:200])
                    from agent.tools.executor import ToolResult as _ToolResult
                    err_result = _ToolResult(status="error", output="", error=f"tool_call 结构无效: {e}")
                    self.messages.append(err_result.to_tool_message(tc_id))
                    continue

                log.info("调用工具 %s，参数=%s", name, str(args)[:200])
                self.on_tool_start(name, args)
                result = self.executor.execute(name, args, self._confirm_callback)
                outcome = result.output if result.status == "ok" else result.error
                log.info("工具 %s 结果 status=%s，输出长度=%d", name, result.status, len(outcome))
                self.on_tool_end(name, outcome, result.status)

                # T-17：工具调用后增量更新工作记忆
                self.working_memory.update(name, args, result)
                # 同步 todo 列表到工作记忆（authoritative source 在 state）
                self.working_memory.todo_items = list(self.state.todo_items)
                # T-21：write_file 写入 project_memory.md 后立即刷新缓存
                if name == "write_file" and result.status == "ok":
                    if str(args.get("path", "")).endswith("project_memory.md"):
                        from pathlib import Path as _Path
                        _pm = _Path("project_memory.md")
                        if _pm.exists():
                            try:
                                self.project_memory = _pm.read_text(encoding="utf-8")
                                log.info("已重新加载项目记忆 %d 字符", len(self.project_memory))
                            except OSError as e:
                                log.warning("重新加载项目记忆失败: %s", e)

                self.messages.append(result.to_tool_message(tc["id"]))

        log.warning("达到最大步骤数 %d，强制终止", self.config.max_steps)
        return "[已达到最大步骤数，任务中止]"
