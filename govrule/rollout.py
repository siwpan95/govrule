"""灰度判定语义：档位、稳定分桶、熔断、反向影子（**纯函数，无状态**）。

边界（对照 agent.contract.yml 的 forbids「运行时事实状态」）
------------------------------------------------------------
本模块只回答「该不该升档 / 该不该回 0 / 谁当 control」这类**判定**，
不读文件、不持状态、不加锁。掌权比例的真身与读写在 agent 仓：

  - 状态文件：`agent/state/rollout.yml`
  - 状态机 CLI：`python -m agent rollout show|advance|guard|reverse|validate`
  - 控制面在锁内读-改-写，判定通过 `govrule rollout-plan` 委派回本模块——
    判据解释权仍单点在 govrule，但状态不在本仓落地。

一手依据（保持原调研口径）：
- LaunchDarkly 比例阶梯 1%→5%→10%→25%→50%→100%，指标回归自动回滚；
- Fowler Feature Toggles：canary cohort 用稳定 ID 取模；
- Google CRE dark launch：异常时把流量比例降回 0%；
- Scientist：切换后旧实现继续跑一段反向影子。
"""

from __future__ import annotations

import hashlib

#: 比例阶梯。顺序即推进顺序，不得跳档。
ROLLOUT_STEPS = (1, 5, 10, 25, 50, 100)

#: 参照侧 void 率熔断线（与 guard_action 的 VOID_GUARD_THRESHOLD 同一口径）。
VOID_GUARD_THRESHOLD = 0.20


def _bucket(rule: str, actor: str) -> int:
    """稳定分桶 0..99。

    用 sha256 而非内置 hash：内置 hash 带随机种子，跨进程不稳定——
    同一 actor 两次运行落到不同桶，等于没有 sticky 会话。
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


def next_step(percent: int) -> int:
    """推进到下一档；已到 100% 封顶不再升。"""
    for step in ROLLOUT_STEPS:
        if step > percent:
            return step
    return 100


def guard_action(percent: int, *, new_divergence: bool = False,
                 void_rate: float = 0.0, ref_unavailable: bool = False) -> int:
    """指标触发的降比例判定：任一信号成立 → 0，否则保持当前比例。

    任何触发都先降到 0 再诊断，禁止「先看看再说」。
    """
    if ref_unavailable or new_divergence or void_rate > VOID_GUARD_THRESHOLD:
        return 0
    return percent


def guard_reasons(*, new_divergence: bool = False,
                  void_rate: float = 0.0,
                  ref_unavailable: bool = False) -> list[str]:
    """与主判定同源的理由串（控制面写 guard_reason 用，不自己拼阈值文案）。"""
    out: list[str] = []
    if ref_unavailable:
        out.append("ref_unavailable")
    if new_divergence:
        out.append("new_divergence")
    if void_rate > VOID_GUARD_THRESHOLD:
        out.append(f"void_rate={void_rate:.2f}>{VOID_GUARD_THRESHOLD:.2f}")
    return out


def reverse_pair(direction: str, rule: str) -> dict[str, str] | None:
    """是否跑反向影子；forward 返回 None，reverse 明确写出谁是 control。"""
    if direction != "reverse":
        return None
    return {"control": "dsl", "candidate": "ref", "rule": rule}
