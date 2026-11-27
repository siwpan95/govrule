"""规则自测：证明每条判据在**坏输入**下真的会红。

为什么需要它：规则「跑绿」有两种可能——判据成立，或者判据根本没生效。
后者在门禁里是最贵的错误：它让人以为有保护，实际上没有。

做法：每条规则配一组故意写坏的样例，断言三件事
1. 判定必须是 FAIL（不是 PASS、不是 UNKNOWN）；
2. 必须出现预期诊断码（防止「红了但红错地方」）；
3. 样例必须被扫到（`scanned > 0`，防止空跑）。

防空跑的硬约束：样例少于一例、规则找不到、样例文件一个都没被扫到时，一律按失败处理——
「零用例即通过」是这类工具最常见的假绿来源。
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .diagnostics import DiagnosticError
from .evaluator import RuleResult, evaluate
from .facts import Repo
from .parser import parse
from .typeck import check
from .values import Verdict
from .yamlite import YamlError, parse_all


@dataclass
class Case:
    case_id: str
    rule: str
    expect: str
    files: dict = field(default_factory=dict)
    rules_dir: str = "rules"
    platform: str = "nt"


@dataclass
class CaseResult:
    case: Case
    ok: bool
    detail: str


def load_cases(path: Path) -> list[Case]:
    docs = parse_all(path.read_text(encoding="utf-8"))
    if not docs or not isinstance(docs[0].data, dict):
        raise YamlError(0, "用例文件为空或顶层不是映射")
    raw = docs[0].data.get("cases")
    if not isinstance(raw, list) or not raw:
        raise YamlError(0, "cases 必须是非空序列（零用例即通过是不允许的）")
    cases: list[Case] = []
    for idx, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise YamlError(0, f"第 {idx} 个用例不是映射")
        files = item.get("files") or {}
        if not isinstance(files, dict) or not files:
            raise YamlError(0, f"第 {idx} 个用例没有 files：写坏的样例必须可见")
        norm: dict[str, object] = {}
        for k, v in files.items():
            if isinstance(v, dict) and "bytes" in v:
                norm[str(k)] = int(v["bytes"])      # 大文件样例：按字节数生成，不塞进 YAML
            else:
                norm[str(k)] = str(v)
        cases.append(Case(
            case_id=str(item.get("id") or f"case-{idx}"),
            rule=str(item.get("rule") or ""),
            expect=str(item.get("expect") or ""),
            files=norm,
            rules_dir=str(item.get("rules_dir") or "rules"),
            platform=str(item.get("platform") or "nt"),
        ))
    return cases


def run_case(case: Case, rules_root: Path) -> CaseResult:
    if not case.rule:
        return CaseResult(case, False, "用例缺少 rule")
    rules_dir = (rules_root / case.rules_dir).resolve()
    try:
        rules = []
        for f in sorted(rules_dir.glob("*.rule")):
            parsed = parse(f.read_text(encoding="utf-8"), str(f))
            problems = [p for r in parsed for p in check(r)]
            if problems:
                raise DiagnosticError(*problems)
            rules.extend(parsed)
    except (DiagnosticError, OSError) as e:      # 载入失败要如实报出
        return CaseResult(case, False, f"规则载入失败：{e}")
    target = next((r for r in rules if r.rule_id == case.rule), None)
    if target is None:
        return CaseResult(case, False, f"找不到规则 {case.rule}（在 {case.rules_dir}）")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in case.files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(text, int):
                p.write_bytes(b"x" * text)
            else:
                p.write_text(str(text), encoding="utf-8")
        result: RuleResult = evaluate(target, Repo(root), case.platform)

    if result.verdict is Verdict.UNKNOWN:
        return CaseResult(case, False, f"判不了（{result.note or '未知原因'}）——样例可能没被扫到")
    if result.verdict is not Verdict.FAIL:
        return CaseResult(case, False, f"期望 FAIL，实际 {result.verdict.value}"
                                       f"（scanned={result.scanned}）——这条判据没有真正生效")
    if result.scanned <= 0:
        return CaseResult(case, False, "scanned=0：样例空跑，判据没看任何对象")
    codes = {f.code for f in result.findings}
    if case.expect and case.expect not in codes:
        return CaseResult(case, False, f"红了但码不对：期望 {case.expect}，实得 {sorted(codes) or '无'}")
    return CaseResult(case, True, f"{len(result.findings)} 条发现，码 {sorted(codes)}")
