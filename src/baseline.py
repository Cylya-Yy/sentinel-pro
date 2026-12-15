"""内置对照基线：SnowNLP（已 vendor 到 vendor/snownlp）。

SnowNLP 是 GitHub 上星标最高的中文情感分析库之一（~6.6k★，MIT 协议），
其情感模型基于**电商评论语料**训练，因此对**金融 / 行业语境**的判别能力有限
（实测：在自建中文情绪基准集上方向准确率仅约四成）。

本项目把它**整包内置**进来，作用是**客观对照基线**：
  - 让"为什么准"有可比的第三方参照，而不是自说自话；
  - 反证自研规则引擎在金融/行业语境下的必要性（详见 README）。

调用方式：直接把 vendor 目录加入 sys.path 后 `from snownlp import SnowNLP`，
**不依赖 pip 安装、不发起任何网络请求**。若内置包缺失则静默降级（返回 None），
不影响主流程。
"""
from __future__ import annotations

import os
import sys

_VENDOR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor"
)

_SnowNLP = None
_tried = False


def _ensure():
    """惰性加载内置的 SnowNLP，只尝试一次。"""
    global _SnowNLP, _tried
    if _tried:
        return _SnowNLP
    _tried = True
    try:
        if _VENDOR not in sys.path:
            sys.path.insert(0, _VENDOR)
        from snownlp import SnowNLP  # type: ignore

        _SnowNLP = SnowNLP
    except Exception:  # noqa: BLE001 - 内置包缺失时静默降级
        _SnowNLP = None
    return _SnowNLP


def available() -> bool:
    """内置 SnowNLP 是否可用。"""
    return _ensure() is not None


def pos_prob(text: str) -> float | None:
    """SnowNLP 判为"正面"的概率（0~1）；不可用或异常时返回 None。"""
    cls = _ensure()
    if cls is None:
        return None
    try:
        return float(cls(text).sentiments)
    except Exception:  # noqa: BLE001
        return None


def sentiment(text: str) -> float | None:
    """把 SnowNLP 正面概率映射到 -1(极负) ~ +1(极正)；不可用时返回 None。"""
    p = pos_prob(text)
    if p is None:
        return None
    return round(p * 2 - 1, 4)
