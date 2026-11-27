"""指标自洽性：把「定义里写死的恒等式」变成可执行的约束。

为什么需要它：`definition` 是一句中文，改口径时它不会自动跟着变。
`sum_of` 把「这个数应等于那几个数之和」写成结构，机器就能验——
否则定义只是注释，注释迟早和实现对不上（这一点在本仓已经发生过多次）。

刻意保持极简：只支持「等于若干项之和」。更复杂的算式（加权、差值、比例）
宁可写成显式测试，也不在这里造一套表达式求值器。
"""

from __future__ import annotations


def _val(metrics: dict, name: str) -> float:
    return float((metrics.get(name) or {}).get("value", 0))


def bounds_violations(metrics: dict) -> list[str]:
    """检查两类边界约束（不做表达式求值）：

    - ``at_most: [a, b]``  本项数值必须 ≤ 列出的每一项；
    - ``ratio_of: [p, q]`` 本项数值必须等于 p/q（容差 1e-9）。
    """
    out: list[str] = []
    for name, m in metrics.items():
        if not isinstance(m, dict):
            continue
        for other in m.get("at_most") or []:
            if other not in metrics:
                out.append(f"{name}: at_most 指向不存在的指标 {other}")
            elif _val(metrics, name) > _val(metrics, other):
                out.append(f"{name}={_val(metrics, name):g} 超过 {other}={_val(metrics, other):g}")
        ratio = m.get("ratio_of")
        if ratio:
            if len(ratio) != 2 or any(r not in metrics for r in ratio):
                out.append(f"{name}: ratio_of 需要两个存在的指标，得到 {ratio}")
                continue
            num, den = _val(metrics, ratio[0]), _val(metrics, ratio[1])
            if den == 0:
                continue          # 分母为 0 时比值无定义，不判（由定义说明）
            want = num / den
            if abs(_val(metrics, name) - want) > 1e-9:
                out.append(f"{name}={_val(metrics, name):g} 与 {ratio[0]}/{ratio[1]}={want:g} 不符")
    return out


def all_violations(metrics: dict) -> list[str]:
    return identity_violations(metrics) + bounds_violations(metrics)


def identity_violations(metrics: dict) -> list[str]:
    """检查 metrics 里所有 `sum_of` 约束，返回违反项的描述（空列表=自洽）。"""
    out: list[str] = []
    for name, m in metrics.items():
        if not isinstance(m, dict):
            continue
        parts = m.get("sum_of")
        if not parts:
            continue
        missing = [p for p in parts if p not in metrics]
        if missing:
            out.append(f"{name}: sum_of 指向不存在的指标 {missing}")
            continue
        total = sum(int(metrics[p].get("value", 0)) for p in parts)
        got = int(m.get("value", 0))
        if total != got:
            out.append(
                f"{name}={got} 与 {'+'.join(parts)}={total} 不符"
                f"（定义说它是这几项之和）")
    return out
