"""四值判据：这门语言的第一个类型。

设计依据（报告 §5.1）：治理失效的四种现场——scope 未声明 / SKIP / scanned 0 /
UNVERIFIED——在日志里全都长得像「干净」。所以判定不能是 bool。

    Verdict = Pass | Fail | Skip | Unknown

三条硬规则：
1. combine 取最坏（Fail > Unknown > Skip > Pass），`Unknown` 不许被 truthiness 吞掉；
2. 全部 Skip ⇒ exit 3（「一个都没跑」不等于「一个都没问题」）；
3. Unknown ⇒ exit 3（INCOMPLETE），与 Fail 的 exit 1 分开——「没量到」和「量到了不合格」
   是两种不同的坏，混成一个码就没人能靠退出码分辨。
"""

from __future__ import annotations

from enum import Enum


class Verdict(Enum):
    PASS = "pass"
    FAIL = "fail"
    SKIP = "skip"
    UNKNOWN = "unknown"

    @property
    def rank(self) -> int:
        return {"pass": 0, "skip": 1, "unknown": 2, "fail": 3}[self.value]

    def __bool__(self) -> bool:  # 故意不实现「真值即通过」
        raise TypeError(
            "Verdict 不支持真值判断：`if verdict:` 会把 Unknown 当成假。"
            "请显式比较 verdict is Verdict.PASS，或用 combine() 聚合。"
        )


def combine(a: Verdict, b: Verdict) -> Verdict:
    return a if a.rank >= b.rank else b


def worst(vs: list[Verdict]) -> Verdict:
    """取最坏判定（按 rank）。**禁止用它出退出码**。

    它对 `PASS + SKIP` 给 SKIP，而退出码语义要求 ok——这正是 0.31 之前
    shadow 与 run 各给 0/3 的根源。改名并加这句，是为了让「用作退出码」这件事
    在代码里显得突兀；出码请用 aggregate_verdicts()。
    """
    return combine_all(vs)


def combine_all(vs: list[Verdict]) -> Verdict:
    if not vs:
        return Verdict.SKIP  # 空集不是 Pass。g15 的「空真通过」就是这么来的
    out = vs[0]
    for v in vs[1:]:
        out = combine(out, v)
    return out


#: 退出码词汇（与 allin-governance 的 0/1/2/3 对齐）
EXIT_OK = 0
EXIT_BLOCKING = 1
#: 工具自身出错（规则写错、参数非法、参照命令跑不起来）。
#: 名字不叫 EXIT_USAGE：2 不只在「用法错」时出现，叫 usage 会让人以为「重试就好」。
EXIT_TOOL_ERROR = 2
EXIT_USAGE = EXIT_TOOL_ERROR          # 兼容旧名，勿在新代码里用
EXIT_INCOMPLETE = 3


#: 原因表：**唯一**的字面量来源。四个视图（名字/退出码/描述/判定）都从它派生。
#: 之前同一组字符串写了四遍（REASONS / _EXIT_OF / _DESCRIPTION_OF / 内联 dict），
#: 加一个原因要改四处，而 Python 不会因为漏改而报错。
_REASON: dict[str, tuple[int, str, Verdict]] = {
    "ok": (EXIT_OK, "检查完成，未发现问题", Verdict.PASS),
    "blocking": (EXIT_BLOCKING, "检查完成，发现需要处理的问题", Verdict.FAIL),
    "incomplete": (EXIT_INCOMPLETE, "检查未完成：有判据无法判定", Verdict.UNKNOWN),
    "tool_error": (EXIT_TOOL_ERROR, "工具自身出错：规则或参数有误", Verdict.UNKNOWN),
}

REASONS = tuple(_REASON)


def _self_check() -> None:
    """import 时自检：表结构与退出码互不重复。

    这里只能查「互斥/完备」，查不出「映射写反」——那要靠外部 oracle 的测试。
    """
    codes = [v[0] for v in _REASON.values()]
    if len(set(codes)) != len(codes):
        raise RuntimeError(f"原因表的退出码有重复：{_REASON}")
    if set(REASONS) != set(_REASON):
        raise RuntimeError("REASONS 与 _REASON 不同步")


_self_check()


def reason_of(vs: list[Verdict]) -> str:
    """一组判定 → 原因。优先级是显式的，不靠 rank 比较。

    FAIL > UNKNOWN > PASS > 全 SKIP。`PASS + SKIP` 归 ok：
    「不适用的规则被跳过、适用的都过了」不是「没做完」。
    """
    if not vs:
        return "incomplete"
    if any(v is Verdict.FAIL for v in vs):
        return "blocking"
    if any(v is Verdict.UNKNOWN for v in vs):
        return "incomplete"
    if any(v is Verdict.PASS for v in vs):
        return "ok"
    return "incomplete"


def _row(reason: str) -> tuple[int, str, Verdict]:
    try:
        return _REASON[reason]
    except KeyError:
        raise ValueError(f"未知原因 {reason!r}（合法值：{', '.join(REASONS)}）") from None


def exit_of_reason(reason: str) -> int:
    return _row(reason)[0]


def description_of(reason: str) -> str:
    return _row(reason)[1]


def verdict_of_reason(reason: str) -> Verdict:
    return _row(reason)[2]


def aggregate_verdicts(vs: list[Verdict]) -> tuple[Verdict, int, str]:
    """唯一出口：(verdict, exit, reason)。cli 与 sarif 都必须从这里派生。"""
    reason = reason_of(vs)
    return verdict_of_reason(reason), exit_of_reason(reason), reason
