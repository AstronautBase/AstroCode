"""TUI 入口：prompt_toolkit PromptSession + 底部状态栏 + Shift+Tab 模式切换。"""

from __future__ import annotations

from typing import Callable

from agent.core.config import Config
from agent.core.logger import get_logger, setup_logging
from agent.core.loop import AgentLoop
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
    router = CommandRouter(state, loop, renderer)
    _start_prompt_session(state, loop, router, renderer)


def _build_registry(state):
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


def _make_confirm_callback() -> Callable[[str], str]:
    """返回在终端读取用户确认的回调（y/a/n）。"""
    def callback(prompt: str) -> str:
        try:
            return input(prompt).strip().lower() or "n"
        except (KeyboardInterrupt, EOFError):
            return "n"
    return callback


def _start_prompt_session(state, loop, router, renderer) -> None:
    from rich.console import Console
    console = Console()
    console.print(f"[bold]AstroCode[/bold] [dim]模式: {state.mode.value} | /exit 退出 | /mode [ask|plan|auto] 切换模式[/dim]")
    console.print("[dim]" + "─" * 50 + "[/dim]")

    while True:
        try:
            user_input = input("\n> ").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]退出[/dim]")
            break

        if not user_input:
            continue

        if router.is_command(user_input):
            router.dispatch(user_input)
            continue

        try:
            if state.mode == Mode.PLAN:
                _handle_plan_mode(user_input, loop, renderer, state, console)
            else:
                loop.run(user_input)
                console.print()  # 流式输出后换行
        except KeyboardInterrupt:
            console.print("\n[dim]已中断[/dim]")
        except Exception as e:
            renderer.print_error(str(e))


def _handle_plan_mode(
    user_input: str,
    loop,
    renderer,
    state,
    console,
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
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", delete=False, encoding="utf-8"
            ) as f:
                json.dump(plan.to_dict(), f, ensure_ascii=False, indent=2)
                tmp_path = f.name

            editor = os.environ.get("EDITOR", "vi")
            try:
                subprocess.call([editor, tmp_path])
            except FileNotFoundError:
                subprocess.call(["notepad", tmp_path])  # Windows 回退

            try:
                with open(tmp_path, encoding="utf-8") as f:
                    data = json.load(f)
                from agent.plan.planner import Plan
                plan = Plan.from_dict(data)
                renderer.render_plan(plan)
            except (json.JSONDecodeError, KeyError) as e:
                renderer.print_error(f"JSON 格式错误：{e}，请重新编辑")
                continue
            finally:
                os.unlink(tmp_path)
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

            result = loop.run(f"[步骤 {step['id']}] {step['desc']}")
            console.print()  # 流式输出换行

            if "最大步骤数" in result:
                tracker.fail_step(step["id"])
                loop.messages.append({
                    "role": "user",
                    "content": (
                        f"步骤 {step['id']} 执行超过最大步骤数（可能失败）。"
                        f"请决定是否继续后续步骤。"
                    ),
                })
            else:
                tracker.complete_step(step["id"])
    finally:
        state.current_plan = None

    renderer.print_status("计划执行完成")
