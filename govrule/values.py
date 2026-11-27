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


def exit_code(verdict: Verdict) -> int:
    if verdict is Verdict.FAIL:
        return EXIT_BLOCKING
    if verdict is Verdict.UNKNOWN:
        return EXIT_INCOMPLETE
    if verdict is Verdict.SKIP:
        return EXIT_INCOMPLETE  # 全 skip 走这里；部分 skip 由聚合器处理
    return EXIT_OK
