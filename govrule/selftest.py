"""规则自测：证明每条判据在**坏输入**下真的会红，在**好输入**下不会误报。

为什么需要它：规则「跑绿」有两种可能——判据成立，或者判据根本没生效。
后者在门禁里是最贵的错误：它让人以为有保护，实际上没有。

每条用例断言（依据 docs/记录/2026-11-27-规则自测调研笔记.md）：
- `invalid`：必须 FAIL、必须出**预期诊断码**、（给了 `line` 时）必须落在该行；
- `valid`（`expect: pass`）：必须 PASS —— 防「永远红」的规则，这正是 Semgrep 的 TN 用例。

防空跑的硬约束（三家工具的教训）：
- 用例为空 → 失败（Semgrep `--test` 零注解仍 exit 0，是假绿入口）；
- 规则找不到 → 失败（CodeQL 缺 `.expected` 即失败，同思路）；
- 样例没被扫到（`scanned == 0`）→ 失败；
- `--require-all`（默认开）：规则目录里每条规则都必须有用例，除非在 manifest 的
  `skip_rules` 里写明理由 —— 只跑一半规则的自测不算自测。
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .diagnostics import DiagnosticError
from .evaluator import evaluate
from .facts import Repo
from .parser import parse
from .typeck import check
from .values import Verdict
from .yamlite import YamlError, parse_all

VALID = "pass"

#: 样例里的「坏东西」不写字面量：否则本仓自己的 g01/g03 会把夹具当违规扫出来
#: （实测：假凭证被 provider-token 命中、假盘符被 windows 命中）。
#: 占位符在写出临时文件时才展开，仓库里永远不存在真实形态的坏串。
SUBSTITUTIONS = {
    # 拆开写：本仓 g03 会扫源码，完整前缀会被当成真实凭证
    "${TOKEN_PREFIX}": "g" + "hp_",
    "${TOK_GL}": "glpat-",
    "${TOK_AWS}": "AK" + "IA",
    "${TOK_SK}": "sk-",
    "${TOK_GHAT}": "github" + "_pat_",
    "${DRIVE}": "C",
}


@dataclass
class Case:
    case_id: str
    rule: str
    expect: str
    files: dict = field(default_factory=dict)
    rules_dir: str = "rules"
    platform: str = "nt"
    #: g20 SELF-IDENTITY 的显式 input：本用例假设的当前主机名（文件名 stem 与它相等才是「本机文件」）
    hostname: str = ""
    #: g08 DELETION-EVIDENCE 的显式 input：删除事件列表，每项 {rev, paths, message}。
    #: 临时目录不是 git 仓，判据对象（提交）必须声明式注入，同 hostname。
    deletions: list[dict] | None = None
    line: int = 0
    #: 已知边界：这条样例期望**不**被检出，用来把判据的边界写下来。
    #: 它不是「通过」，也不该被当成通过——单独统计、单独列。
    known_gap: bool = False

    @property
    def is_valid_case(self) -> bool:
        return self.expect.strip().lower() == VALID


@dataclass
class CaseResult:
    case: Case
    ok: bool
    category: str = ""
    detail: str = ""


@dataclass
class Manifest:
    cases: list[Case]
    skip_rules: dict[str, str] = field(default_factory=dict)


def load_manifest(path: Path) -> Manifest:
    docs = parse_all(path.read_text(encoding="utf-8"))
    if not docs or not isinstance(docs[0].data, dict):
        raise YamlError(0, "用例文件为空或顶层不是映射")
    data = docs[0].data
    raw = data.get("cases")
    if not isinstance(raw, list) or not raw:
        raise YamlError(0, "cases 必须是非空序列（零用例即通过是不允许的）")

    skips: dict[str, str] = {}
    for item in data.get("skip_rules") or []:
        if isinstance(item, dict) and item.get("rule"):
            skips[str(item["rule"])] = str(item.get("reason") or "")

    cases: list[Case] = []
    for idx, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise YamlError(0, f"第 {idx} 个用例不是映射")
        files = item.get("files") or {}
        if not isinstance(files, dict) or not files:
            raise YamlError(0, f"第 {idx} 个用例没有 files：样例必须可见")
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
            hostname=str(item.get("hostname") or ""),
            deletions=item.get("deletions"),
            line=int(item.get("line") or 0),
            known_gap=bool(item.get("known_gap")),
        ))
    return Manifest(cases, skips)


def _load_rules(rules_dir: Path):
    rules = []
    for f in sorted(rules_dir.glob("*.rule")):
        parsed = parse(f.read_text(encoding="utf-8"), str(f))
        problems = [p for r in parsed for p in check(r)]
        if problems:
            raise DiagnosticError(*problems)
        rules.extend(parsed)
    return rules


def materialize(case: Case, root: Path) -> None:
    """把用例里的文件写到 root。占位符在这一步才展开（仓里不出现真实坏串）。

    单独抽出来给 `probe` 用：差分测试要求**同一份夹具**喂给两个实现，
    复制一份落盘逻辑就会出现「夹具悄悄不同」的假分歧。
    """
    for rel, text in case.files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, int):
            p.write_bytes(b"x" * text)
        else:
            body = str(text)
            for k, v in SUBSTITUTIONS.items():
                body = body.replace(k, v)
            # ${TMPROOT}：临时仓自己的绝对路径（正斜杠）。用例要断言「本机路径存在」时
            # 必须用它——写死 `D:/projects/repos` 会让同一份用例只在作者那台机器上绿
            # （实测：换机后 g20 两条 valid 用例直接误报 F-SELF-OWNERSHIP）。
            body = body.replace("${TMPROOT}", str(Path(root).resolve()).replace("\\", "/"))
            p.write_text(body, encoding="utf-8")


def run_case(case: Case, rules_root: Path) -> CaseResult:
    if not case.rule:
        return CaseResult(case, False, "no-rule", "用例缺少 rule")
    if not case.expect:
        return CaseResult(case, False, "no-expect", "用例缺少 expect（诊断码或 pass）")

    rules_dir = (rules_root / case.rules_dir).resolve()
    try:
        rules = _load_rules(rules_dir)
    except (DiagnosticError, OSError) as e:
        return CaseResult(case, False, "load", f"规则载入失败：{e}")
    target = next((r for r in rules if r.rule_id == case.rule), None)
    if target is None:
        return CaseResult(case, False, "missing", f"找不到规则 {case.rule}（在 {case.rules_dir}）")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        materialize(case, root)
        result = evaluate(target, Repo(root, hostname=case.hostname,
                                       deletions=case.deletions), case.platform)

    if result.scanned <= 0:
        return CaseResult(case, False, "not-run", "scanned=0：样例空跑，判据没看任何对象")

    if case.is_valid_case:
        if result.verdict is Verdict.PASS:
            return CaseResult(case, True, "ok", f"valid 用例通过（scanned={result.scanned}）")
        codes = sorted({f.code for f in result.findings})
        return CaseResult(case, False, "unexpected",
                          f"valid 用例误报：{result.verdict.value}，码 {codes or '无'}")

    if result.verdict is Verdict.UNKNOWN:
        return CaseResult(case, False, "not-run", f"判不了（{result.note or '未知原因'}）")
    if result.verdict is not Verdict.FAIL:
        return CaseResult(case, False, "unexpected-pass",
                          f"期望 FAIL，实际 {result.verdict.value}（scanned={result.scanned}）"
                          " —— 这条判据没有真正生效")

    hits = [f for f in result.findings if f.code == case.expect]
    if not hits:
        codes = sorted({f.code for f in result.findings})
        return CaseResult(case, False, "wrong-code",
                          f"红了但码不对：期望 {case.expect}，实得 {codes or '无'}")
    if case.line and case.line not in {f.line for f in hits}:
        got = sorted({f.line for f in hits})
        return CaseResult(case, False, "wrong-location",
                          f"码对了但行不对：期望 line {case.line}，实得 {got}")
    return CaseResult(case, True, "ok", f"{len(result.findings)} 条发现，码 {case.expect}")


def coverage_gap(manifest: Manifest, rules_roots: dict[str, Path]) -> list[str]:
    """每个规则目录里没被任何用例覆盖的规则（skip_rules 里的除外）。"""
    covered = {(c.rules_dir, c.rule) for c in manifest.cases}
    gaps: list[str] = []
    for dir_key, rd in rules_roots.items():
        if not rd.is_dir():
            continue
        for f in sorted(rd.glob("*.rule")):
            for r in parse(f.read_text(encoding="utf-8"), str(f)):
                if (dir_key, r.rule_id) not in covered and r.rule_id not in manifest.skip_rules:
                    gaps.append(f"{dir_key}/{r.rule_id}")
    return gaps
