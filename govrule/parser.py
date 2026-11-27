"""语法分析：递归下降 + Pratt 表达式。

取舍（报告 §3.2）：**手写递归下降**，不用 Lark 生成。理由不是「手写更好」，是
零依赖约束下生成器进不了运行期；而它的价值（快速暴露左递归/优先级错误）在开发期
用一次就够，不该进产物。

子句是**行导向**的：一行一个子句，不跨行。这让缩进不参与语法（Windows 编辑器
混用 tab/space 不会改变语义），也让「一条规则长什么样」在 diff 里可读。
"""

from __future__ import annotations

from .astnodes import (
    Assertion, BinOp, Call, Evidence, Exemption, Ident, Int, Member, Regex, Rule, Scope, Str,
    StructuredAssert, Unary,
)
from .diagnostics import Diagnostic, DiagnosticError
from .lexer import Token, tokenize

COMPARISONS = {"==", "!=", "<=", ">=", "<", ">"}
BINDING_POWER = {op: 10 for op in COMPARISONS}


def parse(source: str, path: str = "<rule>") -> list[Rule]:
    lines = _split_lines(tokenize(source, path))
    rules: list[Rule] = []
    current: Rule | None = None
    seen: dict[int, set[str]] = {}

    for toks in lines:
        head = toks[0]
        if head.kind == "IDENT" and head.text == "rule":
            current = _parse_rule_head(toks, path)
            rules.append(current)
            seen[id(current)] = set()
            continue
        if current is None:
            raise DiagnosticError(Diagnostic(
                "E-PARSE-CLAUSE", path, head.line, head.col,
                "子句出现在任何 rule 之前", expected="rule <id>", found=head.text))
        key = _parse_clause(current, toks, path, seen[id(current)])
        seen[id(current)].add(key)

    for r in rules:
        _validate(r, path)
    return rules


def _split_lines(tokens: list[Token]) -> list[list[Token]]:
    out: list[list[Token]] = []
    buf: list[Token] = []
    for t in tokens:
        if t.kind == "NL" or t.kind == "EOF":
            if buf:
                out.append(buf)
            buf = []
            continue
        buf.append(t)
    if buf:
        out.append(buf)
    return out


def _expect(toks: list[Token], i: int, kind: str, path: str, what: str) -> Token:
    if i >= len(toks):
        last = toks[-1]
        raise DiagnosticError(Diagnostic(
            "E-PARSE-EXPR", path, last.line, last.col,
            f"缺少{what}", expected=what, found="行尾"))
    t = toks[i]
    if t.kind != kind:
        raise DiagnosticError(Diagnostic(
            "E-PARSE-TOKEN", path, t.line, t.col,
            f"这里应该是{what}", expected=kind, found=t.text or t.kind))
    return t


def _parse_rule_head(toks: list[Token], path: str) -> Rule:
    """规则 id 允许点分段（g01.dead-root）：段名是命名空间，不是成员访问。"""
    first = _expect(toks, 1, "IDENT", path, "规则 id")
    parts = [first.text]
    i = 2
    while i < len(toks) and toks[i].kind == "PUNCT" and toks[i].text == ".":
        seg = _expect(toks, i + 1, "IDENT", path, "规则 id 的段名")
        parts.append(seg.text)
        i += 2
    if i < len(toks):
        extra = toks[i]
        raise DiagnosticError(Diagnostic(
            "E-PARSE-TOKEN", path, extra.line, extra.col,
            "rule 行只接受一个 id", expected="行尾", found=extra.text))
    return Rule(rule_id=".".join(parts), line=first.line)


def _parse_clause(rule: Rule, toks: list[Token], path: str, seen: set[str]) -> str:
    head = toks[0]
    name = head.text

    def dup(key: str) -> None:
        if key in seen:
            raise DiagnosticError(Diagnostic(
                "E-PARSE-DUP", path, head.line, head.col,
                f"子句 {key} 重复声明", expected="每个子句最多出现一次", found=key))

    if name == "scope":
        dup("scope")
        kind = _expect(toks, 1, "IDENT", path, "scope 类型（目前只有 repo）")
        pattern = _expect(toks, 2, "STRING", path, "scope 的 glob 字符串")
        exclude: tuple[str, ...] = ()
        i = 3
        if i < len(toks) and toks[i].kind == "IDENT" and toks[i].text == "exclude":
            exclude = tuple(_parse_list(toks, i + 1, path))
        rule.scope = Scope(kind=kind.text, pattern=pattern.text, exclude=exclude)
        return "scope"

    if name == "select":
        dup("select")
        each = _expect(toks, 1, "IDENT", path, "each")
        unit = _expect(toks, 2, "IDENT", path, "file 或 line")
        if each.text != "each":
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, each.line, each.col,
                "select 只接受 each", expected="each", found=each.text))
        rule.select = unit.text
        return "select"

    if name == "extract":
        dup("extract")
        rule.extract = _parse_expr(toks, 1, path)
        if not isinstance(rule.extract, Call):
            t = toks[1]
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, t.line, t.col,
                "extract 必须是取值函数", expected="text-lines(...) 之一", found=t.text))
        return "extract"

    if name == "where":
        dup("where")
        rule.where = _parse_expr(toks, 1, path)
        return "where"

    if name == "assert":
        dup("assert")
        # 形态二：结构化断言（bijection(...) / same_shape(...)）
        if (len(toks) > 2 and toks[1].kind == "IDENT" and toks[2].kind == "PUNCT"
                and toks[2].text == "("):
            call = _parse_expr(toks, 1, path)
            if not isinstance(call, Call):
                t = toks[1]
                raise DiagnosticError(Diagnostic(
                    "E-PARSE-TOKEN", path, t.line, t.col,
                    "结构化断言必须是函数调用", expected="bijection(...)", found=t.text))
            rule.assertion = StructuredAssert(call.name, call.args)
            return "assert"
        kw = _expect(toks, 1, "IDENT", path, "count")
        if kw.text != "count":
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, kw.line, kw.col,
                "assert 目前只支持 count", expected="count", found=kw.text))
        op = _expect(toks, 2, "OP", path, "比较运算符")
        val = _expect(toks, 3, "INT", path, "整数阈值")
        rule.assertion = Assertion(op=op.text, value=int(val.text))
        return "assert"

    if name == "evidence":
        dup("evidence")
        i = 1
        ev = Evidence()
        while i < len(toks):
            t = toks[i]
            if t.kind != "IDENT":
                raise DiagnosticError(Diagnostic(
                    "E-PARSE-TOKEN", path, t.line, t.col,
                    "evidence 只接受 cite= / expected= / found=", expected="字段名", found=t.text))
            i += 1
            eq = _expect(toks, i, "OP", path, "=")
            if eq.text != "=":
                raise DiagnosticError(Diagnostic(
                    "E-PARSE-TOKEN", path, eq.line, eq.col, "缺少 =", expected="=", found=eq.text))
            i += 1
            expr, i = _parse_expr_at(toks, i, path)
            if t.text == "cite":
                ev.cite = expr
            elif t.text == "found":
                ev.found = expr
            elif t.text == "expected":
                if not isinstance(expr, Str):
                    raise DiagnosticError(Diagnostic(
                        "E-PARSE-TOKEN", path, t.line, t.col,
                        "expected 必须是字符串", expected="字符串字面量", found="表达式"))
                ev.expected = expr.value
            else:
                raise DiagnosticError(Diagnostic(
                    "E-PARSE-TOKEN", path, t.line, t.col,
                    f"未知的 evidence 字段 {t.text}", expected="cite / expected / found", found=t.text))
        rule.evidence = ev
        return "evidence"

    if name == "exempt":
        t = _expect(toks, 1, "IDENT", path, "豁免类别名")
        kw = _expect(toks, 2, "IDENT", path, "when")
        if kw.text != "when":
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, kw.line, kw.col,
                "exempt 只接受 <类别> when <表达式>", expected="when", found=kw.text))
        expr, i = _parse_expr_at(toks, 3, path)
        sev = "exempt"
        if i < len(toks):
            kw2 = toks[i]
            if not (kw2.kind == "IDENT" and kw2.text == "severity"):
                raise DiagnosticError(Diagnostic(
                    "E-PARSE-TOKEN", path, kw2.line, kw2.col,
                    "exempt 尾部只接受 severity",
                    expected="severity warn|exempt", found=kw2.text))
            sv = _expect(toks, i + 1, "IDENT", path, "warn 或 exempt")
            if sv.text not in {"warn", "exempt"}:
                raise DiagnosticError(Diagnostic(
                    "E-PARSE-TOKEN", path, sv.line, sv.col,
                    "severity 只能是 warn / exempt", expected="warn|exempt", found=sv.text))
            sev = sv.text
            i += 2
        if i < len(toks):
            extra = toks[i]
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, extra.line, extra.col,
                "exempt 行有多余内容", expected="行尾", found=extra.text))
        key = f"exempt:{t.text}"
        dup(key)
        rule.exemptions.append(Exemption(name=t.text, when=expr, severity=sev))
        return key

    if name == "code":
        dup("code")
        t = _expect(toks, 1, "IDENT", path, "诊断码（必须是 CODES 里的闭集成员）")
        from .diagnostics import CODES
        if t.text not in CODES:
            from .diagnostics import Diagnostic as _D
            raise DiagnosticError(_D(
                "E-CODE-UNKNOWN", path, t.line, t.col,
                f"诊断码 {t.text} 未登记", expected="diagnostics.CODES 中的码", found=t.text))
        rule.code = t.text
        return "code"

    if name == "severity":
        dup("severity")
        t = _expect(toks, 1, "IDENT", path, "blocking 或 warn")
        if t.text not in {"blocking", "warn"}:
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, t.line, t.col,
                f"severity 只能是 blocking / warn", expected="blocking|warn", found=t.text))
        rule.severity = t.text
        return "severity"

    if name == "granularity":
        dup("granularity")
        t = _expect(toks, 1, "IDENT", path, "line 或 file")
        if t.text not in {"line", "file"}:
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, t.line, t.col,
                "granularity 只能是 line / file", "line|file", t.text))
        rule.granularity = t.text
        return "granularity"

    if name == "status":
        dup("status")
        t = _expect(toks, 1, "IDENT", path, "active 或 experimental")
        if t.text not in {"active", "experimental"}:
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, t.line, t.col,
                "status 只能是 active / experimental", "active|experimental", t.text))
        rule.status = t.text
        return "status"

    if name == "assumes":
        dup("assumes")
        names: list[str] = []
        i = 1
        while i < len(toks) and toks[i].kind == "IDENT":
            names.append(toks[i].text)
            i += 1
            if i < len(toks) and toks[i].kind == "PUNCT" and toks[i].text == ",":
                i += 1
        if not names:
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, toks[0].line, toks[0].col,
                "assumes 至少需要一个假设名", expected="assumes a, b", found=""))
        rule.assumes = tuple(names)
        return "assumes"

    if name == "applies":
        dup("applies")
        kw = _expect(toks, 1, "IDENT", path, "platforms")
        if kw.text != "platforms":
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, kw.line, kw.col,
                "applies 只接受 platforms", expected="platforms", found=kw.text))
        eq = _expect(toks, 2, "OP", path, "=")
        if eq.text != "=":
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, eq.line, eq.col, "缺少 =", expected="=", found=eq.text))
        rule.platforms = tuple(_parse_list(toks, 3, path))
        return "applies"

    raise DiagnosticError(Diagnostic(
        "E-PARSE-CLAUSE", path, head.line, head.col,
        f"未知的子句 {name}", expected="scope/select/extract/where/assert/evidence/severity/applies",
        found=name))


def _parse_list(toks: list[Token], i: int, path: str) -> list[str]:
    lb = _expect(toks, i, "PUNCT", path, "[")
    if lb.text != "[":
        raise DiagnosticError(Diagnostic(
            "E-PARSE-TOKEN", path, lb.line, lb.col, "缺少 [", expected="[", found=lb.text))
    out: list[str] = []
    i += 1
    while i < len(toks) and not (toks[i].kind == "PUNCT" and toks[i].text == "]"):
        t = toks[i]
        if t.kind not in {"STRING", "IDENT"}:
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, t.line, t.col,
                "列表元素必须是字符串或标识符", expected="字符串", found=t.text))
        out.append(t.text)
        i += 1
        if i < len(toks) and toks[i].kind == "PUNCT" and toks[i].text == ",":
            i += 1
    _expect(toks, i, "PUNCT", path, "]")
    return out


# ---------------------------------------------------------------- 表达式（Pratt）

def _parse_expr(toks: list[Token], i: int, path: str):
    expr, i = _parse_expr_at(toks, i, path)
    if i < len(toks):
        t = toks[i]
        raise DiagnosticError(Diagnostic(
            "E-PARSE-EXPR", path, t.line, t.col,
            "表达式后有多余内容", expected="行尾", found=t.text))
    return expr


def _parse_expr_at(toks: list[Token], i: int, path: str, min_bp: int = 0):
    left, i = _parse_prefix(toks, i, path)
    while i < len(toks):
        t = toks[i]
        if t.kind == "IDENT" and t.text in {"and", "or"}:
            bp = 2 if t.text == "and" else 1     # or < and < 比较
            if bp < min_bp:
                break
            right, i = _parse_expr_at(toks, i + 1, path, bp + 1)
            left = BinOp(t.text, left, right)
            continue
        if t.kind != "OP" or t.text not in BINDING_POWER:
            break
        bp = BINDING_POWER[t.text]
        if bp < min_bp:
            break
        right, i = _parse_expr_at(toks, i + 1, path, bp + 1)
        left = BinOp(t.text, left, right)
    return left, i


def _parse_prefix(toks: list[Token], i: int, path: str):
    if i >= len(toks):
        last = toks[-1]
        raise DiagnosticError(Diagnostic(
            "E-PARSE-EXPR", path, last.line, last.col, "表达式不完整", expected="表达式", found="行尾"))
    t = toks[i]
    if t.kind == "IDENT" and t.text == "not":
        operand, i = _parse_expr_at(toks, i + 1, path, 20)
        return Unary("not", operand), i
    if t.kind == "STRING":
        return Str(t.text), i + 1
    if t.kind == "INT":
        return Int(int(t.text)), i + 1
    if t.kind == "REGEX":
        return Regex(t.text), i + 1
    if t.kind == "PUNCT" and t.text == "(":
        expr, i = _parse_expr_at(toks, i + 1, path)
        close = _expect(toks, i, "PUNCT", path, ")")
        if close.text != ")":
            raise DiagnosticError(Diagnostic(
                "E-PARSE-TOKEN", path, close.line, close.col, "缺少 )", expected=")", found=close.text))
        return expr, i + 1
    if t.kind == "IDENT":
        node = Ident(t.text)
        i += 1
        if i < len(toks) and toks[i].kind == "PUNCT" and toks[i].text == ".":
            attr = _expect(toks, i + 1, "IDENT", path, "属性名")
            return Member(node, attr.text), i + 2
        if i < len(toks) and toks[i].kind == "PUNCT" and toks[i].text == "(":
            args: list = []
            i += 1
            while i < len(toks) and not (toks[i].kind == "PUNCT" and toks[i].text == ")"):
                arg, i = _parse_expr_at(toks, i, path)
                args.append(arg)
                if i < len(toks) and toks[i].kind == "PUNCT" and toks[i].text == ",":
                    i += 1
            _expect(toks, i, "PUNCT", path, ")")
            return Call(t.text, tuple(args)), i + 1
        return node, i
    raise DiagnosticError(Diagnostic(
        "E-PARSE-EXPR", path, t.line, t.col,
        "无法解析的表达式起点", expected="标识符 / 字符串 / 正则 / 数字 / (", found=t.text or t.kind))


def _validate(rule: Rule, path: str) -> None:
    problems: list[Diagnostic] = []
    if rule.scope is None:
        problems.append(Diagnostic(
            "E-RULE-NOSCOPE", path, rule.line, 1,
            f"规则 {rule.rule_id} 没有 scope；未声明 = 不可判定，不是全部",
            expected="scope repo <glob>"))
    if rule.extract is None and not isinstance(rule.assertion, StructuredAssert):
        problems.append(Diagnostic(
            "E-RULE-NOEXTRACT", path, rule.line, 1,
            f"规则 {rule.rule_id} 没有 extract", expected="extract text-lines(...)"))
    if rule.assertion is None:
        problems.append(Diagnostic(
            "E-RULE-NOASSERT", path, rule.line, 1,
            f"规则 {rule.rule_id} 没有 assert", expected="assert count == 0"))
    if problems:
        raise DiagnosticError(*problems)
