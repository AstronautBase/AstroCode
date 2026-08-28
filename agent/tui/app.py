"""TUI 入口：prompt_toolkit PromptSession + 底部状态栏 + Shift+Tab 模式切换。"""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

from agent.core.config import Config
from agent.core.logger import get_logger, setup_logging
from agent.core.loop import AgentLoop, LLMError
from agent.core.state import AgentState, Mode
from agent.tui.commands import CommandRouter
from agent.tui.renderer import Renderer


def run() -> None:
    """启动 agent TUI 主循环。"""
    config = Config.from_env()
    setup_logging(config.log_level)
    log = get_logger(__name__)
    log.info("AstroCode 启动 model=%s mode=%s max_steps=%d",
             config.model, config.default_mode, config.max_steps)
    state = AgentState(mode=Mode[config.default_mode.upper()])
    state.session_id = f"sess_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:6]}"
    renderer = Renderer()
    loop = AgentLoop(
        config=config,
        state=state,
        registry=_build_registry(state),
        on_token=renderer.on_token,
        on_tool_start=renderer.on_tool_start,
        on_tool_end=renderer.on_tool_end,
        confirm_callback=_make_confirm_callback(),
    )
    # T-21：加载 L3 项目记忆
    _pm_path = Path("project_memory.md")
    if _pm_path.exists():
        try:
            loop.project_memory = _pm_path.read_text(encoding="utf-8")
            log.info("已加载项目记忆 %d 字符", len(loop.project_memory))
        except OSError as e:
            log.warning("读取 project_memory.md 失败: %s", e)
    from agent.memory.session import SessionStore, Session
    store = SessionStore()
    session = Session(
        id=state.session_id,
        mode=state.mode.value,
    )
    router = CommandRouter(state, loop, renderer, store=store)
    _start_prompt_session(state, loop, router, renderer, store, session)


def _build_registry(state: AgentState) -> "ToolRegistry":
    from agent.tools.registry import ToolRegistry
    from agent.tools import read_file, write_file, edit_file, bash, glob_tool, grep_tool, list_dir, todo_write

    registry = ToolRegistry()
    registry.register("read_file", read_file.handler, read_file.SCHEMA)
    registry.register("write_file", write_file.handler, write_file.SCHEMA)
    registry.register("edit_file", edit_file.handler, edit_file.SCHEMA)
    registry.register("bash", bash.handler, bash.SCHEMA)
    registry.register("glob", glob_tool.handler, glob_tool.SCHEMA)
    registry.register("grep", grep_tool.handler, grep_tool.SCHEMA)
    registry.register("list_dir", list_dir.handler, list_dir.SCHEMA)
    registry.register("todo_write", todo_write.make_handler(state), todo_write.SCHEMA)
    return registry


def _make_confirm_callback() -> "Callable[[str], str]":
    """返回在终端读取用户确认的回调（y/a/n）。"""
    def callback(prompt: str) -> str:
        try:
            return input(prompt).strip().lower() or "n"
        except (KeyboardInterrupt, EOFError):
            return "n"
    return callback


def _start_prompt_session(
    state: AgentState,
    loop: AgentLoop,
    router: "CommandRouter",
    renderer: "Renderer",
    store: "SessionStore",
    session: "Session",
) -> None:
    from rich.console import Console
    from prompt_toolkit import PromptSession
    from prompt_toolkit.key_binding import KeyBindings

    console = Console()
    console.print(f"[bold]AstroCode[/bold] [dim]模式: {state.mode.value} | /exit 退出 | /mode [ask|plan|auto] 切换模式[/dim]")
    console.print("[dim]" + "─" * 50 + "[/dim]")

    kb = KeyBindings()

    @kb.add("s-tab")
    def _handle_shift_tab(event: object) -> None:
        new_mode = state.cycle_mode()
        print(f"\n已切换至 {new_mode.value} 模式")

    pt_session: PromptSession = PromptSession(
        key_bindings=kb,
        bottom_toolbar=lambda: f"[{state.mode.value}] {state.session_name or '新会话'}",
    )

    _named = False  # 是否已自动命名

    while True:
        try:
            user_input = pt_session.prompt("\n> ").strip()
        except KeyboardInterrupt:
            continue
        except EOFError:
            console.print("\n[dim]退出[/dim]")
            break

        if not user_input:
            continue

        if router.is_command(user_input):
            router.dispatch(user_input)
            continue

        try:
            if state.mode == Mode.PLAN:
                _handle_plan_mode(user_input, loop, renderer, state, console, session)
            else:
                try:
                    loop.run(user_input)
                except LLMError as e:
                    renderer.print_error(f"LLM 调用失败：{e}")
                    retry = input("是否重试？[y/N] ").strip().lower()
                    if retry == "y":
                        try:
                            loop.run(user_input)
                        except LLMError as e2:
                            renderer.print_error(f"重试也失败了：{e2}")
                console.print()  # 流式输出后换行

            # T-19：首轮完成后自动命名
            if not _named and not state.session_name:
                try:
                    name_resp = loop.llm.chat(
                        [
                            {"role": "system", "content": "请用不超过10个中文字为这个对话会话起一个简短的名称，只输出名称本身，不要加引号或其他符号。"},
                            {"role": "user", "content": loop.messages[0]["content"] if loop.messages else "新会话"},
                        ],
                        max_tokens=20,
                    )
                    state.session_name = (name_resp.get("content") or "").strip()[:10]
                except Exception as e:
                    from agent.core.logger import get_logger as _get_logger
                    _get_logger(__name__).warning("会话自动命名失败: %s", e)
                if not state.session_name:
                    state.session_name = f"{datetime.now().strftime('%Y%m%d')}-session-{state.session_id[:6]}"
                _named = True

            # 持久化会话
            session.id = state.session_id
            session.name = state.session_name
            session.mode = state.mode.value
            session.messages = loop.messages
            session.working_memory = loop.working_memory
            session.trusted_commands = state.trusted_commands
            session.todo_items = state.todo_items
            store.save(session)

        except KeyboardInterrupt:
            console.print("\n[dim]已中断[/dim]")
        except Exception as e:
            renderer.print_error(str(e))


def _handle_plan_mode(
    user_input: str,
    loop: AgentLoop,
    renderer: "Renderer",
    state: AgentState,
    console: "Console",
    session: "Session",
) -> None:
    """Plan 模式：生成计划 → 用户审批 → 逐步执行。"""
    import json
    import os
    import subprocess
    import tempfile
    from agent.plan.planner import Planner
    from agent.plan.tracker import PlanTracker

    planner = Planner(loop.llm)

    # 1. 生成计划
    renderer.print_status("正在生成计划...")
    try:
        plan = planner.generate(user_input, loop.messages)
    except ValueError as e:
        renderer.print_error(str(e))
        return

    # 2. 展示计划
    renderer.render_plan(plan)

    # 3. 用户审批循环
    while True:
        try:
            choice = input("\n[y] 执行 / [n] 取消 / [e] 编辑 > ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            renderer.print_status("已取消")
            return

        if choice == "n":
            renderer.print_status("已取消计划")
            return

        if choice == "e":
            # 写入临时文件，打开编辑器
            from pathlib import Path as _Path
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", delete=False, encoding="utf-8"
            ) as f:
                json.dump(plan.to_dict(), f, ensure_ascii=False, indent=2)
                tmp_file = _Path(f.name)

            editor = os.environ.get("EDITOR", "vi")
            try:
                subprocess.call([editor, str(tmp_file)])
            except FileNotFoundError:
                subprocess.call(["notepad", str(tmp_file)])  # Windows 回退

            try:
                data = json.loads(tmp_file.read_text(encoding="utf-8"))
                from agent.plan.planner import Plan
                plan = Plan.from_dict(data)
                renderer.render_plan(plan)
            except (json.JSONDecodeError, KeyError) as e:
                renderer.print_error(f"JSON 格式错误：{e}，请重新编辑")
                continue
            finally:
                tmp_file.unlink(missing_ok=True)
            continue  # 重新显示审批提示

        if choice == "y":
            break

        renderer.print_error("请输入 y / n / e")

    # 4. 逐步执行
    tracker = PlanTracker(plan, on_update=renderer.render_plan)
    state.current_plan = plan.to_dict()

    try:
        while not tracker.is_complete():
            step = tracker.current_step()
            if step is None:
                break

            tracker.start_step(step["id"])
            console.print(f"\n[bold cyan]▶ 执行步骤 {step['id']}[/bold cyan]: {step['desc']}")

            msg_count_before = len(loop.messages)
            result = loop.run(f"[步骤 {step['id']}] {step['desc']}")
            console.print()  # 流式输出换行

            # 检查是否达到最大步骤数
            reached_max = "最大步骤数" in result
            # 检查本步骤中是否有工具返回错误
            new_msgs = loop.messages[msg_count_before:]
            tool_failed = any(
                m.get("role") == "tool" and "[错误]" in m.get("content", "")
                for m in new_msgs
            )

            if reached_max or tool_failed:
                tracker.fail_step(step["id"])
                fail_reason = result if reached_max else "步骤中有工具调用失败"
                loop.messages.append({
                    "role": "user",
                    "content": (
                        f"步骤 {step['id']} 失败：{fail_reason}。"
                        f"请决定是否继续后续步骤。"
                    ),
                })
            else:
                tracker.complete_step(step["id"])
    finally:
        session.plan = plan.to_dict()  # 持久化最终计划状态（含步骤完成情况）
        state.current_plan = None

    renderer.print_status("计划执行完成")
