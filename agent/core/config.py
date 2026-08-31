"""配置加载：从 .env 读取所有运行时参数，提供统一 Config 对象。"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

# 在模块导入时加载项目根目录的 .env。之后 from_env() 只负责读取已经合并
# 到 os.environ 的配置，因此调用方不需要关心配置来自文件还是系统环境。
load_dotenv()


@dataclass
class Config:
    """Agent 的集中式运行配置。

    配置作为对象传给 LLM、主循环和 TUI，而不是让各模块分别读取环境变量；
    测试也可以直接构造 Config，从而不依赖真实凭据。
    """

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
        # 先集中检查必填项，再一次性构造 Config；否则缺少配置时会在发起
        # 请求才失败，错误位置和提示都不够明确。
        missing = [v for v in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "MODEL_NAME") if not os.getenv(v)]
        if missing:
            raise EnvironmentError(f"缺少必填环境变量: {', '.join(missing)}。请检查 .env 文件。")

        return cls(
            # 环境变量本质上都是字符串，数值参数必须在边界处转换成 int/float，
            # 避免下游比较或计算时出现隐蔽的类型错误。
            api_key=os.environ["OPENAI_API_KEY"],
            base_url=os.environ["OPENAI_BASE_URL"],
            model=os.environ["MODEL_NAME"],
            default_mode=os.getenv("DEFAULT_MODE", "auto"),
            max_steps=int(os.getenv("MAX_STEPS", "50")),
            context_budget_ratio=float(os.getenv("CONTEXT_BUDGET_RATIO", "0.7")),
            context_window=int(os.getenv("CONTEXT_WINDOW", "128000")),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )
