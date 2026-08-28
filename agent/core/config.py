"""配置加载：从 .env 读取所有运行时参数，提供统一 Config 对象。"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    api_key: str
    base_url: str
    model: str
    default_mode: str = "auto"
    max_steps: int = 50
    context_budget_ratio: float = 0.7
    context_window: int = 128000
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Config":
        missing = [v for v in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "MODEL_NAME") if not os.getenv(v)]
        if missing:
            raise EnvironmentError(f"缺少必填环境变量: {', '.join(missing)}。请检查 .env 文件。")

        return cls(
            api_key=os.environ["OPENAI_API_KEY"],
            base_url=os.environ["OPENAI_BASE_URL"],
            model=os.environ["MODEL_NAME"],
            default_mode=os.getenv("DEFAULT_MODE", "auto"),
            max_steps=int(os.getenv("MAX_STEPS", "50")),
            context_budget_ratio=float(os.getenv("CONTEXT_BUDGET_RATIO", "0.7")),
            context_window=int(os.getenv("CONTEXT_WINDOW", "128000")),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )
