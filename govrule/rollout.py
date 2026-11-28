"""掌权比例灰度与反向影子（影子切换 §5 建议 5）。

背景：判据分批（0.88.0）解决的是「哪些规则可以掌权」，本模块解决的是
「**多大比例**的请求真正由新实现掌权，以及出问题怎么退回 0%」。

一手依据：
- LaunchDarkly 教程给出比例阶梯 1%→5%→10%→25%→50%→100%，并要求
  guarded rollout 在指标回归时自动回滚；
- Fowler "Feature Toggles"：canary cohort 用 user ID 取模，同一用户稳定落在同一档；
- Google CRE "dark launch"：异常时 "drop the dark launch traffic fraction back down to 0%"；
- Scientist：读行为切换后旧实现继续跑一段时间（本模块用 reverse shadow 表达）。

本模块是**纯函数 + 配置态**，不碰判据核心（`shadow.py`）。掌权比例只影响
「谁的回答被采纳」，不影响台账记账——影子证据无论比例如何都照常累积。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

#: 比例阶梯（抄 LaunchDarkly）。顺序即推进顺序，不得跳档。
ROLLOUT_STEPS = (1, 5, 10, 25, 50, 100)


def _bucket(rule: str, actor: str) -> int:
    """稳定分桶 0..99（抄 Fowler「user ID 取模」）。

    用 sha256 而非 Python 内置 hash：内置 hash 带随机种子，跨进程不稳定——
    同一 actor 两次运行会被分到不同桶，等于没有 sticky 会话，比例放量失去意义。
    """
    digest = hashlib.sha256(f"{rule}\x00{actor}".encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % 100


def in_rollout(rule: str, actor: str, percent: int) -> bool:
    """这个 actor 是否归新实现掌权。0% 全员影子 / 100% 全员掌权。"""
    if percent <= 0:
        return False
    if percent >= 100:
        return True
    return _bucket(rule, actor) < percent


#: 兼容别名：rollout_fraction 就是「当前比例」（百分数），保留给配置读取方。
def rollout_fraction(state: "RolloutState") -> int:
    return state.percent


@dataclass
class RolloutState:
    """单条规则的掌权状态。

    direction:
      - ``forward``  : 参照掌权，DSL 影子观察；
      - ``reverse``  : DSL 掌权，旧参照当 candidate 反向影子（切换后的过渡态）。
    """
    rule: str
    percent: int = 0                  # DSL 掌权比例（0=全影子，100=全掌权）
    direction: str = "forward"
    last_step_at: str = ""            # 上次升档时点（每档至少留一个完整扫描周期）

    def __post_init__(self) -> None:
        if self.direction not in ("forward", "reverse"):
            raise ValueError(f"direction 必须是 forward/reverse，收到 {self.direction!r}")
        if not 0 <= self.percent <= 100:
            raise ValueError(f"percent 必须在 0..100，收到 {self.percent}")


def next_step(percent: int) -> int:
    """推进到下一档；已到 100% 则封顶不再升。"""
    for step in ROLLOUT_STEPS:
        if step > percent:
            return step
    return 100


def guard_action(state: RolloutState, *, new_divergence: bool = False,
                 void_rate: float = 0.0, ref_unavailable: bool = False) -> int:
    """指标触发的「降比例」动作（抄 Google drop-to-0% + LaunchDarkly guarded）。

    任何触发都**先降到 0 再诊断**，禁止「先看看再说」——这正是笔记 §4.1 写死的口径。
    返回值是新的 percent（调用方写回 state.percent）。无触发时保持当前比例。
    """
    if ref_unavailable or new_divergence or void_rate > 0.20:
        return 0
    return state.percent


def reverse_pair(state: RolloutState) -> dict[str, str] | None:
    """切换后是否要跑反向影子（旧实现当 candidate）。

    只有进入 reverse 态（DSL 已掌权）才跑；forward 态返回 None 表示不跑。
    产物明确写出谁是 control、谁是 candidate，避免「谁说了算」靠口头约定。
    """
    if state.direction != "reverse":
        return None
    return {"control": "dsl", "candidate": "ref", "rule": state.rule}
