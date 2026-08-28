"""TUI 入口：prompt_toolkit PromptSession + 底部状态栏 + Shift+Tab 模式切换。"""

from __future__ import annotations

from agent.core.config import Config
from agent.core.loop import AgentLoop
from agent.core.state import AgentState, Mode
from agent.tui.commands import CommandRouter
from agent.tui.renderer import Renderer


def run() -> None:
    """启动 agent TUI 主循环。"""
    config = Config.from_env()
    state = AgentState(mode=Mode[config.default_mode.upper()])
    renderer = Renderer()
    loop = AgentLoop(
        config=config,
        state=state,
        registry=_build_registry(state),
        on_token=renderer.on_token,
        on_tool_start=renderer.on_tool_start,
        on_tool_end=renderer.on_tool_end,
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


def _start_prompt_session(state, loop, router, renderer) -> None:
    raise NotImplementedError  # T-23 实现
