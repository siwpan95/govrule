"""静态类型检查：让「规则写错」在提交前暴露，而不是跑到第 19 个仓才炸。

为什么需要这一层（报告 §3.5 / §5.4）：运行期只能给出 `Unknown`，而 `Unknown` 会被
聚合层的 `Fail` 掩盖 —— 最后没人知道「这条规则根本没生效」。类型检查把三类错误
提前到 `check` 阶段：

1. **域错**：scope glob 写了绝对路径 / 反斜杠 / 上跳 —— 判定域会悄悄变成空集；
2. **名错**：表达式引用了没绑定的名字（`line` / `path` 之外一律不认）；
3. **型错**：`where` 必须是布尔、`assert` 必须是整数比较、`count` 不许为负。

纪律（抄 Rego 的 safety check）：**能静态拒的，绝不留给运行期**。
"""

from __future__ import annotations

from .astnodes import (PREDICATE_ARITY, BinOp, Call, Ident, Int, Member, Regex, Rule, Str,
                       StructuredAssert, Unary)
from .diagnostics import Diagnostic, code_status

#: 取值函数的签名：名字 -> (最少参数, 最多参数, 允许的 flag)
EXTRACTORS: dict[str, tuple[int, int, frozenset[str]]] = {
    "text-lines": (0, 3, frozenset({"comments", "fences", "base64"})),
    "filename": (0, 0, frozenset()),
    "file-meta": (0, 0, frozenset()),
    "md-links": (0, 1, frozenset()),
    "files": (1, 9, frozenset()),
    "siblings": (0, 0, frozenset()),
    "md-commands": (0, 0, frozenset()),
    "yaml-query": (2, 3, frozenset()),
}

PLATFORMS = {"nt", "posix"}
SEVERITIES = {"blocking", "warn"}


def _err(code: str, rule_line: int, msg: str, expected: str = "", found: str = "") -> Diagnostic:
    return Diagnostic(code, "<rule>", rule_line, 1, msg, expected=expected, found=found)


def type_of(expr) -> str:
    """极小的类型系统：bool / int / str / regex / unknown。

    没有 union、没有泛型——不是偷懒，是判据的表达力上界决定的
    （见 research/m1-notes.md 对 CEL 类型系统的对照）。
    """
    if isinstance(expr, Str):
        return "str"
    if isinstance(expr, Int):
        return "int"
    if isinstance(expr, Regex):
        return "regex"
    if isinstance(expr, Ident):
        return {"line": "str", "path": "str"}.get(expr.name, "unknown")
    if isinstance(expr, Member):
        if isinstance(expr.obj, Ident) and expr.obj.name == "line":
            return {"text": "str", "span": "str", "name": "str", "path": "str", "size": "int"}.get(expr.attr, "unknown")
        return "unknown"
    if isinstance(expr, Unary):
        return "bool" if expr.op == "not" else "unknown"
    if isinstance(expr, BinOp):
        if expr.op in {"and", "or"}:
            return "bool"
        if expr.op in {"==", "!=", "<", "<=", ">", ">="}:
            return "bool"
        return "unknown"
    if isinstance(expr, Call):
        if expr.name in PREDICATE_ARITY:
            return "bool"
        return "unknown"
    return "unknown"


def _check_scope(rule: Rule) -> list[Diagnostic]:
    out: list[Diagnostic] = []
    sc = rule.scope
    assert sc is not None
    if sc.kind != "repo":
        out.append(_err("E-TYPE-SCOPE", rule.line, f"未知的 scope 类型 {sc.kind}", "repo", sc.kind))
    pats = [sc.pattern, *sc.exclude]
    for p in pats:
        if "\\" in p:
            out.append(_err("E-TYPE-SCOPE", rule.line, "glob 里出现反斜杠（跨平台会失配）", "用 / 分隔", p))
        if p.startswith("/") or (len(p) > 1 and p[1] == ":"):
            out.append(_err("E-TYPE-SCOPE", rule.line, "glob 不许是绝对路径", "相对仓根", p))
        if ".." in p.split("/"):
            out.append(_err("E-TYPE-SCOPE", rule.line, "glob 不许上跳", "仓内相对路径", p))
        if p.strip() == "":
            out.append(_err("E-TYPE-SCOPE", rule.line, "glob 为空", "非空 glob", ""))
    return out


def _check_extract(rule: Rule) -> list[Diagnostic]:
    out: list[Diagnostic] = []
    call = rule.extract
    assert call is not None
    if call.name not in EXTRACTORS:
        out.append(_err("E-TYPE-EXTRACT", rule.line, f"未知的取值函数 {call.name}",
                        " / ".join(EXTRACTORS), call.name))
        return out
    lo, hi, flags = EXTRACTORS[call.name]
    if not (lo <= len(call.args) <= hi):
        out.append(_err("E-TYPE-EXTRACT", rule.line,
                        f"{call.name} 参数个数不对", f"{lo}..{hi}", str(len(call.args))))
    for a in call.args:
        if not isinstance(a, Ident) or a.name not in flags:
            got = a.name if isinstance(a, Ident) else type(a).__name__
            out.append(_err("E-TYPE-EXTRACT", rule.line,
                            f"{call.name} 不接受参数 {got}", " / ".join(sorted(flags)) or "无参数", got))
    return out


def _check_expr(expr, rule: Rule, where: str) -> list[Diagnostic]:
    out: list[Diagnostic] = []
    if isinstance(expr, Ident) and expr.name not in {"line", "path"}:
        out.append(_err("E-TYPE-BINDING", rule.line, f"{where} 引用了未绑定的名字 {expr.name}",
                        "line / path", expr.name))
    if isinstance(expr, Member):
        if not (isinstance(expr.obj, Ident) and expr.obj.name == "line"):
            out.append(_err("E-TYPE-BINDING", rule.line, f"{where} 只有 line 有属性",
                            "line.text / line.span / line.size", "." + expr.attr))
        elif expr.attr not in {"text", "span", "name", "path", "size"}:
            out.append(_err("E-TYPE-BINDING", rule.line, f"line 没有属性 {expr.attr}",
                            "text/span/name/path/size", expr.attr))
    if isinstance(expr, Call) and expr.name not in PREDICATE_ARITY:
        out.append(_err("E-TYPE-BINDING", rule.line, f"未知函数 {expr.name}",
                        " / ".join(PREDICATE_ARITY), expr.name))
    for child in _children(expr):
        out.extend(_check_expr(child, rule, where))
    return out


def _children(expr):
    if isinstance(expr, BinOp):
        return [expr.left, expr.right]
    if isinstance(expr, Unary):
        return [expr.operand]
    if isinstance(expr, Call):
        return list(expr.args)
    if isinstance(expr, Member):
        return [expr.obj]
    return []


def check(rule: Rule) -> list[Diagnostic]:
    """一条规则的全部静态问题。空列表 = 通过。"""
    out: list[Diagnostic] = []
    if rule.scope is not None:
        out.extend(_check_scope(rule))
    if rule.extract is not None:
        out.extend(_check_extract(rule))
    elif not isinstance(rule.assertion, StructuredAssert):
        out.append(_err("E-RULE-NOEXTRACT", rule.line, "规则缺少 extract", "extract ..."))

    for expr, where in [(rule.where, "where"), *[(e.when, f"exempt {e.name}") for e in rule.exemptions]]:
        if expr is None:
            continue
        out.extend(_check_expr(expr, rule, where))
        t = type_of(expr)
        if t != "bool":
            out.append(_err("E-TYPE-PRED", rule.line, f"{where} 必须是布尔表达式", "bool", t))

    a = rule.assertion
    if isinstance(a, StructuredAssert):
        if a.name not in {"bijection", "paired_shape", "all_resolve", "all_match",
                          "command_ok", "command_fails",
                          "python_ok", "imports_resolve",
                          "yaml_ok", "expiry_ok", "capture_exists", "capture_count", "self_identity",
                          "ledger_ownership", "snapshot_coverage", "observed_contract", "agent_contract",
                          "registry_boundary", "pkm_entry",
                          "deletion_evidence",
                          "yaml_fields", "yaml_expiry",
                          "yaml_expect", "covers",
                          "same_block", "path_exists"}:
            out.append(_err("E-TYPE-ASSERT", rule.line, f"未知的结构化断言 {a.name}", "bijection", a.name))
        if a.name == "paired_shape":
            return out
        if a.name in {"python_ok", "imports_resolve", "yaml_ok"}:
            if a.args:
                out.append(_err("E-TYPE-ASSERT", rule.line, f"{a.name} 不接受参数",
                                "无参数", str(len(a.args))))
            return out
        if a.name == "same_block":
            if len(a.args) not in (2, 3) or not all(isinstance(x, Str) for x in a.args):
                out.append(_err("E-TYPE-ASSERT", rule.line, "same_block 需要 (源, 副本[, 标记名])",
                                'same_block("a.yml", "b.yml")', str(len(a.args))))
            return out
        if a.name == "path_exists":
            if len(a.args) != 1 or not isinstance(a.args[0], Str):
                out.append(_err("E-TYPE-ASSERT", rule.line, "path_exists 需要一个字符串",
                                'path_exists("<绝对路径>")', str(len(a.args))))
            return out
        if a.name == "covers":
            if len(a.args) < 2:
                out.append(_err("E-TYPE-ASSERT", rule.line, "covers 至少两个集合参数",
                                "covers(u1, u2, required)", str(len(a.args))))
            return out
        if a.name == "yaml_expect":
            ok = (len(a.args) == 3 and isinstance(a.args[0], Str)
                  and isinstance(a.args[1], Str) and isinstance(a.args[2], Regex))
            if not ok:
                out.append(_err("E-TYPE-ASSERT", rule.line, "yaml_expect 需要 (字符串, 字符串, 正则)",
                                'yaml_expect("f.yml", "a.b[0]", /re/)', str(len(a.args))))
            return out
        if a.name == "deletion_evidence":
            ok = (len(a.args) == 4 and isinstance(a.args[0], Regex)
                  and isinstance(a.args[1], Regex) and isinstance(a.args[2], Int)
                  and isinstance(a.args[3], Regex))
            if not ok:
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "deletion_evidence 需要 (/功能面/, /接任者/, 最少表格行, /豁免注解/)",
                                "/re/, /re/, Int, /re/", str(len(a.args))))
            elif a.args[2].value < 1:
                out.append(_err("E-TYPE-ASSERT", rule.line, "表格最少行数须 ≥1", ">= 1",
                                str(a.args[2].value)))
            return out
        if a.name in {"yaml_fields", "yaml_expiry"}:
            if len(a.args) != 3 or not all(isinstance(x, Str) for x in a.args):
                out.append(_err("E-TYPE-ASSERT", rule.line, f"{a.name} 需要三个字符串",
                                'yaml_fields("f.yml", "exceptions", "id,kind")', str(len(a.args))))
            return out
        if a.name == "expiry_ok":
            if len(a.args) != 2 or not all(isinstance(x, Str) for x in a.args):
                out.append(_err("E-TYPE-ASSERT", rule.line, "expiry_ok 需要两个字符串",
                                'expiry_ok("ledger.csv", "expires")', str(len(a.args))))
            return out
        if a.name in {"command_ok", "command_fails"}:
            if not a.args or not isinstance(a.args[0], Str):
                out.append(_err("E-TYPE-ASSERT", rule.line, f"{a.name} 第一条参数必须是命令字符串",
                                "字符串字面量", type(a.args[0]).__name__ if a.args else "无"))
            if len(a.args) > 1 and not isinstance(a.args[1], Int):
                out.append(_err("E-TYPE-ASSERT", rule.line, "超时必须是整数秒", "整数", type(a.args[1]).__name__))
            if len(a.args) > 2:
                out.append(_err("E-TYPE-ASSERT", rule.line, f"{a.name} 最多两个参数", "cmd[, timeout]", str(len(a.args))))
            return out
        for idx, arg in enumerate(a.args):
            ok_regex = (a.name == "all_match" and idx == 1 and isinstance(arg, Regex))
            # capture_exists / capture_count：首参抽取调用，其余参数是正则与口径字符串
            if a.name in {"capture_exists", "capture_count"}:
                if idx == 0 and isinstance(arg, Call) and arg.name in {"files", "md-links", "md-commands"}:
                    continue
                if idx >= 1 and isinstance(arg, (Regex, Str)):
                    continue
                got = arg.name if isinstance(arg, Call) else type(arg).__name__
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                f"{a.name} 需要 (抽取, /正则/[, /否定正则|口径字符串/])",
                                "files(...) + Regex/Str", got))
                continue
            # self_identity：首参抽取调用，其余三个全是正则（本机/机器名/路径捕获）
            if a.name == "self_identity":
                if idx == 0 and isinstance(arg, Call) and arg.name in {"files", "md-links", "md-commands"}:
                    continue
                if idx >= 1 and isinstance(arg, Regex):
                    continue
                got = arg.name if isinstance(arg, Call) else type(arg).__name__
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "self_identity 需要 (抽取, /本机正则/, /机器名正则/, /路径捕获正则/)",
                                "files(...) + 3 个 Regex", got))
                continue
            if a.name == "agent_contract":
                if len(a.args) == 2 and all(isinstance(x, Str) for x in a.args):
                    continue
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "agent_contract 需要两个字符串", "文件路径 + schema", str(len(a.args))))
                continue
            if a.name == "observed_contract":
                if idx == 0 and isinstance(arg, Call) and arg.name in {"files", "md-links", "md-commands"}:
                    continue
                if idx == 1 and isinstance(arg, Int):
                    continue
                got = arg.name if isinstance(arg, Call) else type(arg).__name__
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "observed_contract 需要 (抽取, 最大天数)",
                                "files(...) + Int", got))
                continue
            if a.name == "pkm_entry":
                if idx == 0 and isinstance(arg, Call) and arg.name in {"files", "md-links", "md-commands"}:
                    continue
                got = arg.name if isinstance(arg, Call) else type(arg).__name__
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "pkm_entry 需要 (抽取,)",
                                "files(...)", got))
                continue
            if a.name == "registry_boundary":
                if idx == 0 and isinstance(arg, Call) and arg.name in {"files", "md-links", "md-commands"}:
                    continue
                got = arg.name if isinstance(arg, Call) else type(arg).__name__
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "registry_boundary 需要 (抽取,)",
                                "files(...)", got))
                continue
            if a.name == "snapshot_coverage":
                # (files(...), 整数天数)
                if idx == 0 and isinstance(arg, Call) and arg.name in {"files", "md-links", "md-commands"}:
                    continue
                if idx == 1 and isinstance(arg, Int):
                    continue
                got = arg.name if isinstance(arg, Call) else type(arg).__name__
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "snapshot_coverage 需要 (抽取, 最大天数)",
                                "files(...) + Int", got))
                continue
            if a.name == "ledger_ownership":
                # (files(...), /签名正则/, "冻结日期")
                if idx == 0 and isinstance(arg, Call) and arg.name in {"files", "md-links", "md-commands"}:
                    continue
                if idx == 1 and isinstance(arg, Regex):
                    continue
                if idx == 2 and isinstance(arg, Str):
                    continue
                got = arg.name if isinstance(arg, Call) else type(arg).__name__
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "ledger_ownership 需要 (抽取, /签名正则/, 冻结日期)",
                                "files(...) + Regex + Str", got))
                continue
            if ok_regex:
                continue
            if not isinstance(arg, Call) or arg.name not in {"files", "md-links", "md-commands"}:
                got = arg.name if isinstance(arg, Call) else type(arg).__name__
                out.append(_err("E-TYPE-ASSERT", rule.line,
                                "结构化断言只接受 files(...) / md-links() / md-commands()",
                                "抽取调用", got))
    if a is not None and not isinstance(a, StructuredAssert):
        if a.value < 0:
            out.append(_err("E-TYPE-ASSERT", rule.line, "assert 的阈值不能为负", ">= 0", str(a.value)))
        if a.op not in {"==", "!=", "<", "<=", ">", ">="}:
            out.append(_err("E-TYPE-ASSERT", rule.line, f"未知比较符 {a.op}", "== != < <= > >=", a.op))

    if rule.code not in {c for c in _all_codes()}:
        out.append(_err("E-TYPE-CODE", rule.line, f"诊断码 {rule.code} 未登记", "codes.toml 中的码", rule.code))
    elif code_status(rule.code) == "deprecated":
        out.append(_err("E-TYPE-CODE", rule.line, f"诊断码 {rule.code} 已废弃", "active 码", rule.code))

    if rule.severity not in SEVERITIES:
        out.append(_err("E-TYPE-ASSERT", rule.line, f"未知严重级 {rule.severity}", "blocking / warn", rule.severity))
    for p in rule.platforms:
        if p not in PLATFORMS:
            out.append(_err("E-TYPE-SCOPE", rule.line, f"未知平台 {p}", "nt / posix", p))
    if not rule.platforms:
        out.append(_err("W-RULE-NOAPPLIES", rule.line, "未声明适用平台", "platforms=[...]", ""))
    return out


def _all_codes() -> set[str]:
    from .diagnostics import CODES
    return set(CODES)
