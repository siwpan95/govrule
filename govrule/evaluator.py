"""求值器：把一条规则作用到一个仓上，产出四值 + scanned + findings。

三条实现纪律，对应报告里三个具体结论：

1. **未知优先于通过**：断言成立但 `scanned == 0` ⇒ `Unknown`，不是 `Pass`。
   「没扫到东西」和「扫了且干净」必须可分（§5.1 零输入判死）。
2. **失败要给证据**：每条 finding 都带 path / line / col / expected / found，
   不给「第 3 行有问题」这种要人去猜的输出（§3.6）。
3. **不吞异常**：取值函数不存在、表达式类型不对，一律抛诊断，不返回空列表。
   「静默返回 []」是这套体系里最贵的 bug——它会看起来像干净。
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field

from .astnodes import (PREDICATE_ARITY, Assertion, BinOp, Call, Ident, Int, Member, Regex, Rule,
                       Str, StructuredAssert, Unary)
from .diagnostics import CODES, Diagnostic, DiagnosticError
from .facts import EXTRACTORS, Item, Repo, extract_text_lines
from .values import Verdict


@dataclass
class RuleResult:
    rule_id: str
    verdict: Verdict
    scanned: int
    findings: list[Diagnostic] = field(default_factory=list)   # 阻断项
    warned: list[Diagnostic] = field(default_factory=list)     # 报告但不阻断
    exempted: Counter = field(default_factory=Counter)         # 分类计数：豁免必须可见
    note: str = ""
    matched: int = 0
    #: 抽取出的候选条目数（**曝光量**）。命中数没有分母就没有意义：
    #: 「零命中」在本仓 = 0 次曝光，在跑过 10 万条之后才是「零命中」。
    extracted: int = 0

    def summary(self) -> str:
        parts = [f"{self.rule_id}: scanned {self.scanned}", f"blocking {len(self.findings)}"]
        # 曝光量：零命中要有分母才有意义。即使是 0 也要打出来——
        # 「0 次曝光」和「10 万次曝光零命中」是两件事。
        parts.append(f"examined {self.extracted}")
        if self.warned:
            parts.append(f"warn {len(self.warned)}")
        if self.exempted:
            detail = ", ".join(f"{k}={v}" for k, v in sorted(self.exempted.items()))
            parts.append(f"exempted [{detail}]")
        parts.append(f"verdict {self.verdict.value}")
        return "; ".join(parts)


_REPO_CFG_CACHE: dict[str, dict] = {}


def repo_excludes(repo: Repo, rule_id: str) -> tuple[str, ...]:
    """读目标仓根下的 `.govrule.yml`，取出该规则（或 "*"）的额外排除。

    为什么放在目标仓而不是规则里：同一套判据在 A 仓要扫 `docs/记录/`、在 B 仓要冻结它。
    把冻结写进规则，等于让一个仓的政策污染所有仓。
    """
    p = repo.root / ".govrule.yml"
    # 缓存键带上 mtime：同一进程里改了配置却不生效，是一种很难发现的错觉
    try:
        stamp = p.stat().st_mtime_ns if p.is_file() else 0
    except OSError:
        stamp = 0
    key = f"{repo.root}|{stamp}"
    cfg = _REPO_CFG_CACHE.get(key)
    if cfg is None:
        cfg = {}
        if p.is_file():
            try:
                from .yamlite import parse_all
                data = parse_all(p.read_text(encoding="utf-8"))[0].data or {}
                cfg = data.get("exclude") or {}
            except Exception:                      # noqa: BLE001
                cfg = {}
        _REPO_CFG_CACHE[key] = cfg
    globs: list[str] = []
    for k in ("*", rule_id):
        v = cfg.get(k) or []
        if isinstance(v, list):
            globs.extend(str(x) for x in v)
    return tuple(globs)


def scope_files(rule: Rule, repo: Repo) -> list[str]:
    """规则的对象枚举（v1 内建路径）：scope 的 (pattern, exclude) + 仓级 .govrule.yml。

    域驱动路径（GOVRULE_DOMAIN_V2=1）由适配器按**同一语义**枚举；
    `govrule dual-run` 逐规则比对两条路径——等价性是被验证的，不是被假设的。
    """
    extra = repo_excludes(repo, rule.rule_id)
    return repo.files(rule.scope.pattern, tuple(rule.scope.exclude) + extra)


def evaluate(rule: Rule, repo: Repo, platform: str = "nt", allow_exec: bool = False,
             scope_files_fn=None) -> RuleResult:
    if platform not in rule.platforms:
        return RuleResult(rule.rule_id, Verdict.SKIP, 0, note=f"platform {platform} not in {rule.platforms}")

    assert rule.scope is not None and rule.assertion is not None
    # 目标仓可以声明自己的冻结区（`.govrule.yml`）：规则本身不该知道
    # 「这个仓的历史记录只增不改」，那是仓的政策，不是判据的性质。
    #
    # scope_files_fn 是**域驱动路径**的注入口（SPEC-002 P0，GOVRULE_DOMAIN_V2=1）：
    # 由域适配器按同一 (pattern, exclude) 语义枚举对象。缺省走 v1 内建——
    # 两条路径的等价性由 `govrule dual-run` 在五仓上逐规则比对，不靠口头保证。
    files = scope_files_fn(rule, repo) if scope_files_fn is not None else scope_files(rule, repo)

    if isinstance(rule.assertion, StructuredAssert):
        from .assertions import evaluate as evaluate_structured
        return evaluate_structured(rule, repo, files, allow_exec)

    assert rule.extract is not None
    name = rule.extract.name
    if name not in EXTRACTORS:
        raise DiagnosticError(Diagnostic(
            "E-PARSE-EXPR", "<rule>", rule.line, 1,
            f"未知的取值函数 {name}", expected=" / ".join(EXTRACTORS), found=name))

    flags = {a.name for a in rule.extract.args if isinstance(a, Ident)}
    if name == "text-lines":
        items, scanned = extract_text_lines(repo, files, flags)
    else:
        items, scanned = EXTRACTORS[name](repo, files)

    hits = [it for it in items if _truthy(rule.where, it, repo)] if rule.where else items

    # 豁免先于判定：豁免不是「事后剔除」，它改变判定集合本身。
    #
    # 规则级 severity=warn（2026-12-06 修复）：此前只有**豁免**的 severity 参与分流，
    # 规则文件的 `severity warn` 形同虚设——g19.command-targets 明明声明「报告但不阻断」，
    # 实测 56 条命中被计成 blocking（peasy-ai 43 / ai-dacao 151 的存量大头）。
    # 现按规则级 severity 分流：warn 规则的全部命中进 warned、不进 findings，
    # verdict 由 blocking 数决定（PASS 但报告带出 warned）。
    rule_is_warn = getattr(rule, "severity", "blocking") != "blocking"
    blocking: list[Item] = []
    warned: list[Item] = []
    exempted: Counter = Counter()
    for it in hits:
        ex = _first_exemption(rule, it)
        if ex is None:
            (warned if rule_is_warn else blocking).append(it)
        elif ex.severity == "warn":
            warned.append(it)
        else:
            exempted[ex.name] += 1

    count = len(blocking)
    exposed = count + len(warned)      # 曝光量 = 命中总数（warn 也是命中，进报告）
    extracted = len(items)

    if scanned == 0:
        # 与 assertions 里同一判定：仓库没有这类文件 → SKIP；否则 UNKNOWN
        from .assertions import _empty_scope_verdict
        v = _empty_scope_verdict(rule, repo, "scope 命中 0 个可读文件；判不了不等于没违规")
        return RuleResult(rule.rule_id, v.verdict, 0, note=v.note,
                          matched=exposed, exempted=exempted, extracted=extracted)

    if _satisfied(rule.assertion, count):
        return RuleResult(rule.rule_id, Verdict.PASS, scanned, matched=exposed,
                          warned=[_finding(rule, it, "warning") for it in warned],
                          exempted=exempted, extracted=extracted)

    # 判定集合必须完整：显示截断是渲染层的事，不是判定层的事。
    findings = [_finding(rule, it) for it in blocking]
    return RuleResult(rule.rule_id, Verdict.FAIL, scanned, findings=findings, matched=exposed,
                      extracted=extracted,
                      warned=[_finding(rule, it, "warning") for it in warned],
                      exempted=exempted)


def _first_exemption(rule: Rule, item: Item):
    for ex in rule.exemptions:
        if _truthy(ex.when, item, None):
            return ex
    return None


def _satisfied(a: Assertion, count: int) -> bool:
    return {
        "==": count == a.value,
        "!=": count != a.value,
        "<=": count <= a.value,
        ">=": count >= a.value,
        "<": count < a.value,
        ">": count > a.value,
    }[a.op]


def _finding(rule: Rule, item: Item, severity: str | None = None) -> Diagnostic:
    ev = rule.evidence
    found = _render_value(ev.found, item) if ev.found is not None else item.text
    return Diagnostic(
        code=rule.code,
        path=item.path,
        line=item.line,
        col=item.col,
        message=CODES.get(rule.code, rule.rule_id),
        expected=ev.expected,
        found=found,
        severity=severity or ("error" if rule.severity == "blocking" else "warning"),
    )


_DRIVE_PATH = __import__("re").compile(
    r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]+[A-Za-z0-9_.~\-/\\]*")


def _is_dead(text: str) -> bool:
    """判断一行里的盘符路径是不是「死根」：**父目录不存在**。

    这是 g01 的核心判据，也是我们与它最大的语义差：只比形状会把每一条真实路径
    都算成违规（实测 allin 仓 2451 条）。判存在性之后，剩下的才是真问题。
    """
    m = _DRIVE_PATH.search(text)
    if not m:
        return False
    raw = m.group(0)
    # 双反斜杠形式的盘符路径（转义后出现两个分隔符）与多余分隔符先归一化，
    # 否则父目录会算错：连续两个分隔符拼出的路径不合法，isdir 返回 False，
    # 活路径会被误判成死根。
    norm = __import__("re").sub(r"[\\/]+", "/", raw)
    parent = norm.rsplit("/", 1)[0] or norm
    return not os.path.isdir(parent)


def _render_value(expr, item: Item) -> str:
    v = _value(expr, item)
    return str(v)


def _truthy(expr, item: Item, repo: Repo) -> bool:
    return bool(_value(expr, item))


def _value(expr, item: Item):
    """表达式求值。作用域里只有 `line` 一个绑定，没有全局变量、没有环境链。

    这是刻意的：能引用的事实是有限集，判据才可解释（报告 §4.2 抄 OPA 的
    base/virtual 二分，但不抄它的隐式作用域）。
    """
    if isinstance(expr, Ident):
        if expr.name == "line":
            return item.text
        if expr.name == "path":
            return item.path
        raise DiagnosticError(Diagnostic(
            "E-PARSE-EXPR", item.path, item.line, item.col,
            f"未绑定的名字 {expr.name}", expected="line / path", found=expr.name))

    if isinstance(expr, Member):
        if not isinstance(expr.obj, Ident) or expr.obj.name != "line":
            raise DiagnosticError(Diagnostic(
                "E-PARSE-EXPR", item.path, item.line, item.col,
                "只有 line 有属性", expected="line.text / line.span / line.size / line.name",
                found="其他对象"))
        return {
            "text": item.text,
            "span": f"{item.path}:{item.line}:{item.col}",
            "size": item.size,
            "name": item.name,
            "path": item.path,
        }.get(expr.attr, "")

    if isinstance(expr, Str):
        return expr.value
    if isinstance(expr, Int):
        return expr.value
    if isinstance(expr, Regex):
        return expr.pattern

    if isinstance(expr, Unary):
        return not _value(expr.operand, item)

    if isinstance(expr, Call):
        if expr.name == "is-dead" and len(expr.args) == 1:
            return _is_dead(str(_value(expr.args[0], item)))
        if expr.name == "generated" and not expr.args:
            # 文件级事实，与 line 无关：判据关心的是「这份文件归谁维护」，
            # 不是「这一行写了什么」。所以它是谓词，不是抽取器。
            return item.generated
        if expr.name == "matches" and len(expr.args) == 2:
            subject = _value(expr.args[0], item)
            pattern = _value(expr.args[1], item)
            import re
            return re.search(pattern, str(subject)) is not None
        raise DiagnosticError(Diagnostic(
            "E-PARSE-EXPR", item.path, item.line, item.col,
            f"未知的函数 {expr.name}",
            expected=" / ".join(PREDICATE_ARITY), found=expr.name))

    if isinstance(expr, BinOp):
        if expr.op == "and":
            return bool(_value(expr.left, item)) and bool(_value(expr.right, item))
        if expr.op == "or":
            return bool(_value(expr.left, item)) or bool(_value(expr.right, item))
        left = _value(expr.left, item)
        right = _value(expr.right, item)
        if expr.op == "==":
            return left == right
        if expr.op == "!=":
            return left != right
        if expr.op == ">":
            return left > right
        if expr.op == ">=":
            return left >= right
        if expr.op == "<":
            return left < right
        if expr.op == "<=":
            return left <= right
        raise DiagnosticError(Diagnostic(
            "E-PARSE-EXPR", item.path, item.line, item.col,
            f"未知的运算符 {expr.op}", expected="== != < <= > >=", found=expr.op))

    raise DiagnosticError(Diagnostic(
        "E-PARSE-EXPR", item.path, item.line, item.col,
        "无法求值的表达式", expected="值或比较", found=type(expr).__name__))
