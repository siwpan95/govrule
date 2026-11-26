"""结构化断言：比两个集合的关系，而不是计数。

为什么「双射」不是一个 DIFF 码（research/m1-notes.md 的第 1 条结论）：
工业界没有现成的双射原语，它是「单射 + 双向差集」拼出来的；而且**两侧缺失的修复
动作不同**——「索引有、磁盘无」要删索引项，「磁盘有、索引无」要补索引项。合成一个
`INDEX_MISMATCH` 会把两种动作压成一句「不一致」，诊断价值当场归零。

所以本模块输出三种方向化诊断：
    F-BIJ-DUP          同一侧重复键（不满足单射）
    F-BIJ-LEFT-ONLY    只在左侧
    F-BIJ-RIGHT-ONLY   只在右侧
"""

from __future__ import annotations

from collections import Counter

from .astnodes import Call, Rule, Str, StructuredAssert
from .diagnostics import Diagnostic, DiagnosticError
from .evaluator import RuleResult
from .facts import Item, Repo, extract_files, extract_md_links
from .values import Verdict

SUPPORTED = {"bijection"}
EXTRACTOR_ARITY = {"files": 1, "md-links": 0}


def items_from(expr, repo: Repo, scope_files: list[str]) -> list[Item]:
    if not isinstance(expr, Call):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", 0, 1,
                                         "结构化断言的参数必须是抽取调用",
                                         "files(...) / md-links()", type(expr).__name__))
    if expr.name == "files":
        pat = expr.args[0].value if expr.args and isinstance(expr.args[0], Str) else "**/*"
        excl = tuple(a.value for a in expr.args[1:] if isinstance(a, Str))
        return extract_files(pat, excl)(repo, [])[0]
    if expr.name == "md-links":
        return extract_md_links(repo, scope_files)[0]
    raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", 0, 1,
                                     f"未知的抽取 {expr.name}", "files / md-links", expr.name))


def evaluate(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if a.name not in SUPPORTED:
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         f"未知的结构化断言 {a.name}", " / ".join(SUPPORTED), a.name))
    if len(a.args) != 2:
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "bijection 需要两个参数", "bijection(left, right)", str(len(a.args))))

    left = items_from(a.args[0], repo, scope_files)
    right = items_from(a.args[1], repo, scope_files)
    scanned = len(scope_files)
    if scanned == 0:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0,
                          note="scope 命中 0 个文件；双射无从判定")

    cl = Counter(i.text for i in left)
    cr = Counter(i.text for i in right)
    findings: list[Diagnostic] = []

    for side, counter, items in (("左", cl, left), ("右", cr, right)):
        for key, n in counter.items():
            if n > 1:
                first = next(i for i in items if i.text == key)
                findings.append(Diagnostic("F-BIJ-DUP", first.path, first.line, first.col,
                                           f"{side}侧键重复 {n} 次",
                                           expected="每个键只出现一次", found=key))

    for key in sorted(set(cl) - set(cr)):
        it = next(i for i in left if i.text == key)
        findings.append(Diagnostic("F-BIJ-LEFT-ONLY", it.path, it.line, it.col,
                                   "条目只在左侧存在", expected="右侧应有对应项", found=key))
    for key in sorted(set(cr) - set(cl)):
        it = next(i for i in right if i.text == key)
        findings.append(Diagnostic("F-BIJ-RIGHT-ONLY", it.path, it.line, it.col,
                                   "条目只在右侧存在", expected="左侧应有对应项", found=key))

    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, scanned, findings=findings, matched=len(findings))
