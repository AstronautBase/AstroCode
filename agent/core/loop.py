"""Agent 主循环：LLM 调用 → 工具执行 → 追加消息，直到任务完成。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Callable

from typing import TYPE_CHECKING

from agent.core.config import Config
import logging

from agent.core.state import AgentState, Mode
from agent.llm.client import LLMClient, LLMError
from agent.memory.compressor import compress, should_compress
from agent.memory.prompt_builder import build_system_prompt
from agent.memory.working_memory import WorkingMemory
from agent.tools.executor import ToolExecutor, ToolResult
from agent.tools.registry import ToolRegistry

if TYPE_CHECKING:
    from agent.skills.registry import SkillRegistry

log = logging.getLogger(__name__)


class AgentLoop:
    """协调 LLM、工具执行器、工作记忆和终止条件的单轮 Agent 引擎。"""

    def __init__(
        self,
        config: Config,
        state: AgentState,
        registry: ToolRegistry,
        on_token: Callable[[str], None] | None = None,
        on_tool_start: Callable[[str, dict], None] | None = None,
        on_tool_end: Callable[[str, str, str], None] | None = None,
        confirm_callback: Callable[[str], str] | None = None,
        skill_registry: "SkillRegistry | None" = None,
        llm_client: LLMClient | None = None,
    ):
        self.config = config
        self.state = state
        self.registry = registry
        self.llm = llm_client if llm_client is not None else LLMClient(config)
        self.executor = ToolExecutor(
            state=state,
            registry=registry,
            on_decision=self._record_decision,
        )
        self.working_memory = WorkingMemory()
        self._verify_injected: bool = False
        self.messages: list[dict] = []
        self.project_memory: str = ""
        self.skill_registry = skill_registry
        # 回调：供 TUI 层接收流式事件
        self.on_token = on_token or (lambda t: None)
        self.on_tool_start = on_tool_start or (lambda n, a: None)
        self.on_tool_end = on_tool_end or (lambda n, r, s: None)
        # 权限确认回调：None 时危险操作默认拒绝
        self._confirm_callback = confirm_callback
        # ESC 取消信号
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """请求取消当前执行轮次（由 TUI ESC 键触发）。"""
        self._cancel_event.set()

    def _record_decision(self, verdict: str, action: str, scope: str) -> None:
        """将 ToolExecutor 决策事件投影到 WorkingMemory。"""
        if verdict in ("approved", "trusted"):
            self.working_memory.emit("USER_APPROVED", {"action": action, "scope": scope})
        elif verdict == "rejected":
            self.working_memory.emit("USER_REJECTED", {"action": action, "scope": scope})
        # "cancelled" 不记录为用户决策

    def _needs_verification(self) -> bool:
        """有改动且当前 revision 未被验证过时返回 True。"""
        if self._verify_injected:
            return False
        if self.state.mode == Mode.PLAN:
            # plan 模式由步骤自身管理验证，不再重复触发
            return False
        if not self.working_memory.changed_files:
            return False
        return self.working_memory.verified_revision < self.working_memory.current_revision

    def _build_system_message(self) -> dict | None:
        """构建当前轮次的 system message（每轮重建）。"""
        content = build_system_prompt(
            self.state, self.working_memory, self.project_memory,
            context_window=self.config.context_window,
            skill_registry=self.skill_registry,
        )
        return {"role": "system", "content": content} if content else None

    def _run_once(self, messages: list[dict], tools: list[dict] | None) -> tuple[str, list[dict]]:
        """运行一轮 LLM 流式调用，分离文本与完整 tool_call。"""
        # LLMClient 已负责把分片 tool_call 合并；这里仅按类型收集，并把文本
        # 即时转发给 TUI，因此 core 不需要依赖具体渲染实现。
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

    def _check_and_compress(self) -> None:
        """T-20：若消息超出 token 预算则触发上下文压缩。"""
        if should_compress(self.messages, self.config):
            log.info("触发自动压缩，当前消息数=%d", len(self.messages))
            self.messages, self.working_memory = compress(
                self.messages, self.working_memory, self.llm
            )
            log.info("压缩完成，新消息数=%d", len(self.messages))

    def _parse_tool_call(self, tc: dict) -> tuple[str, dict]:
        """解析单个 tool_call 结构，返回 (name, args)。解析失败抛 ValueError。"""
        try:
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"]["arguments"])
            except json.JSONDecodeError:
                args = {}
            return name, args
        except (KeyError, TypeError) as e:
            raise ValueError(f"tool_call 结构无效: {e}") from e

    def _refresh_project_memory_if_needed(
        self, name: str, args: dict, result: ToolResult
    ) -> None:
        """T-21：write_file 写入 project_memory.md 后立即刷新 L3 缓存。"""
        if name == "write_file" and result.status == "ok":
            if str(args.get("path", "")).endswith("project_memory.md"):
                pm_path = Path("project_memory.md")
                if pm_path.exists():
                    try:
                        self.project_memory = pm_path.read_text(encoding="utf-8")
                        log.info("已重新加载项目记忆 %d 字符", len(self.project_memory))
                    except OSError as e:
                        log.warning("重新加载项目记忆失败: %s", e)

    def _execute_tool_calls(self, tool_calls: list[dict]) -> None:
        """执行本轮所有工具调用，将结果追加到 messages。"""
        # 一轮回复可能包含多个并行调用；每个调用都独立经过权限门、记忆更新
        # 和结果回写，最后由下一轮 LLM 同时看到全部结果。
        for tc in tool_calls:
            try:
                name, args = self._parse_tool_call(tc)
            except ValueError as e:
                tc_id = tc.get("id", "tool_error") if isinstance(tc, dict) else "tool_error"
                log.warning("tool_call 结构缺失字段: %s，tc=%s", e, str(tc)[:200])
                err_result = ToolResult(status="error", output="", error=str(e))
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
            self._refresh_project_memory_if_needed(name, args, result)

            tc_id = tc.get("id") or f"call_{name}"
            self.messages.append(result.to_tool_message(tc_id))

    def run(self, user_input: str) -> str:
        """执行一轮用户请求，返回最终助手回复文本。"""
        # messages 是 L1 原始历史；working_memory 是 L2 摘要状态；project_memory
        # 是 L3 项目背景。三者在每轮调用前组合，但只有 messages 会持续追加。
        log.info("用户输入: %s", user_input[:120])
        self._cancel_event.clear()
        self._verify_injected = False  # 每轮重置，允许新任务触发验证门
        self.messages.append({"role": "user", "content": user_input})
        self.working_memory.current_goal = user_input  # T-17：记录当前目标
        self.state.reset_steps()

        tools = self.registry.to_openai_tools() or None

        # 每次循环代表一次“请求 LLM →（可能）执行工具”的推理步。没有工具调用
        # 时表示模型认为任务可以用当前文本结束；MAX_STEPS 是防死循环兜底。
        while self.state.step_count < self.config.max_steps:
            if self._cancel_event.is_set():
                log.info("收到 ESC 取消信号，提前终止")
                return "[用户已取消当前任务]"
            step = self.state.step_count + 1

            # 压缩发生在请求 LLM 之前，保证本轮发送的历史不会超过预算。
            self._check_and_compress()

            # 每轮重建 system message（含最新工作记忆）
            sys_msg = self._build_system_message()
            # system message 每轮临时放在最前面，不写入 self.messages，因而能
            # 反映刚刚发生的工具结果、验证状态和计划进度。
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
                # 验证门：模型本轮已停止调用工具，但若有未验证改动，则追加一条
                # 用户级要求，强制再跑一轮 verify_project；每个请求最多注入一次。
                if self._needs_verification():
                    VERIFY_PROMPT = (
                        "[系统验证要求]\n"
                        "你已修改了以下文件：{files}。\n"
                        "请调用 verify_project 工具验证修改；完成后简要说明修改内容和验证结果。"
                    )
                    files_str = ", ".join(self.working_memory.changed_files)
                    verify_msg = VERIFY_PROMPT.format(files=files_str)
                    self.messages.append({"role": "user", "content": verify_msg})
                    self._verify_injected = True
                    log.info("已注入验证要求，继续循环")
                    continue  # 继续 while 循环
                return text

            # 有工具调用时不能直接返回文本：先执行并追加 role=tool 结果，下一轮
            # LLM 才能基于真实执行结果继续推理。
            log.debug("step=%d 工具调用数=%d", step, len(tool_calls))
            self._execute_tool_calls(tool_calls)

        log.warning("达到最大步骤数 %d，强制终止", self.config.max_steps)
        return "[已达到最大步骤数，任务中止]"
