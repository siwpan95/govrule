"""指标自洽性：把「定义里写死的恒等式」变成可执行的约束。

为什么需要它：`definition` 是一句中文，改口径时它不会自动跟着变。
`sum_of` 把「这个数应等于那几个数之和」写成结构，机器就能验——
否则定义只是注释，注释迟早和实现对不上（这一点在本仓已经发生过多次）。

刻意保持极简：只支持「等于若干项之和」。更复杂的算式（加权、差值、比例）
宁可写成显式测试，也不在这里造一套表达式求值器。
"""

from __future__ import annotations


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
