"""日志配置：写入文件，不影响 TUI 输出。用 `tail -f logs/agent.log` 实时观测。"""

from __future__ import annotations

import logging
import os
from pathlib import Path


def setup_logging(log_level: str = "INFO", log_dir: str = "logs") -> None:
    """配置 root logger，输出到文件。只需在启动时调用一次。"""
    Path(log_dir).mkdir(exist_ok=True)
    log_path = Path(log_dir) / "agent.log"

    level = getattr(logging, log_level.upper(), logging.INFO)

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
        force=True,  # 允许重复调用时覆盖已有配置
    )


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
