"""抽样区间：Clopper-Pearson 精确二项区间。

为什么不用 Wilson：Wilson 在 p 接近 0 或 1 时覆盖不足（Brown/Cai/DasGupta 2001 指出）。
抽样裁决恰恰总在两端——全部误报或全部真问题，那正是 Wilson 最不准的地方。

为什么不用「rule of three」：3/n 是近似；n=7 时给 42.9%，精确解是 34.8%，高估 8.1 个百分点。

实现：二分法反解二项 CDF。n 小（<1000）足够快，且不引入 scipy 依赖。
"""

from __future__ import annotations

import math


def _cdf(k: int, n: int, p: float) -> float:
    """P(X ≤ k)，X ~ B(n, p)。"""
    if p <= 0:
        return 1.0
    if p >= 1:
        return 1.0 if k >= n else 0.0
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def _bisect(g, lo: float, hi: float, increasing: bool, iters: int = 100) -> float:
    """二分求 g(p)=0。increasing 说明 g 随 p 单调增。"""
    for _ in range(iters):
        mid = (lo + hi) / 2
        if (g(mid) < 0) == increasing:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def cp_interval(k: int, n: int, conf: float = 0.95) -> tuple[float, float]:
    """Clopper-Pearson **单侧** 95% 区间（下界、上界各用 alpha=0.05 的那一侧）。

    为什么单侧：裁决问的是「误报率是否低于 10%」这种单向问题，
    双侧会把一半的显著性预算浪费在不可能的方向上，区间白宽一截。

    已知值（用于自校验）：
    - 0/7  → 上界 34.8%（rule of three 给 42.9%，高估 8.1pp）
    - 7/7  → 下界 65.2%（上界恒为 1，**没有信息量**）
    - 0/29 → 上界 9.8%（这就是「要证明 <10% 需要 29 条」的来源）
    """
    if n <= 0:
        raise ValueError("n 必须为正")
    if not 0 <= k <= n:
        raise ValueError("k 必须在 [0, n]")
    alpha = 1 - conf
    if k == 0:
        lower = 0.0
    else:
        # 下界：P(X ≥ k | p) = alpha  →  1 - cdf(k-1, p)
        lower = _bisect(lambda p: (1 - _cdf(k - 1, n, p)) - alpha, 0.0, 1.0, increasing=True)
    if k == n:
        upper = 1.0
    else:
        # 上界：P(X ≤ k | p) = alpha  →  cdf(k, p)，随 p 单调减
        upper = _bisect(lambda p: _cdf(k, n, p) - alpha, 0.0, 1.0, increasing=False)
    return lower, upper
