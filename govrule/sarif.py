"""SARIF 2.1.0 输出。

为什么不是自定义 JSON（报告 §3.6 / §5.3）：诊断的消费者不只是人，还有编辑器、
代码扫描平台、CI 汇总器。SARIF 是这条链上唯一被广泛实现的格式，抄它能省掉
「每个编辑器各写一个适配器」。

关键取舍：`ruleId` 用我们的闭集码（`codes.toml`），**不是**规则 id。
理由：同一条判据换实现（Python 门禁 → DSL）时，码必须不变，否则历史基线全部失效。
"""

from __future__ import annotations

import json
from pathlib import Path

from .diagnostics import CODE_TABLE
from .evaluator import RuleResult

SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"


def _rules_meta(used_codes: set[str]) -> list[dict]:
    out = []
    for code in sorted(used_codes):
        meta = CODE_TABLE.get(code, {})
        out.append({
            "id": code,
            "name": code.replace("-", "_"),
            "shortDescription": {"text": meta.get("title", code)},
            "defaultConfiguration": {"level": "error" if meta.get("severity") == "error" else "warning"},
            "properties": {"kind": meta.get("kind", "finding"), "since": meta.get("since", "")},
        })
    return out


def _counts(results: list[RuleResult]) -> dict[str, int]:
    out = {"pass": 0, "fail": 0, "unknown": 0, "skip": 0}
    for r in results:
        out[r.verdict.value] = out.get(r.verdict.value, 0) + 1
    return out


def _exit_reason(results: list[RuleResult]) -> str:
    """退出码的**原因**，机器可读。与 cli.aggregate 的优先级保持一致。"""
    vs = [r.verdict.value for r in results]
    if not vs:
        return "incomplete"
    if "fail" in vs:
        return "blocking"
    if "unknown" in vs:
        return "incomplete"
    if "pass" in vs:
        return "ok"
    return "incomplete"


def _exit_code(results: list[RuleResult]) -> int:
    return {"ok": 0, "blocking": 1, "incomplete": 3}[_exit_reason(results)]


def build(results: list[RuleResult], root: Path) -> dict:
    used = {f.code for r in results for f in (*r.findings, *r.warned)}
    findings = [f for r in results for f in r.findings]
    warned = [f for r in results for f in r.warned]
    results_out = []
    for d in [*findings, *warned]:
        results_out.append({
            "ruleId": d.code,
            "level": "error" if d.severity == "error" else "warning",
            "message": {"text": d.message},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": d.path, "uriBaseId": "SRCROOT"},
                    "region": {"startLine": max(1, d.line), "startColumn": max(1, d.col)},
                }
            }],
            "properties": {"expected": d.expected, "found": d.found},
        })
    return {
        "$schema": SCHEMA,
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "govrule",
                "informationUri": "https://gitee.com/siwpan/govrule",
                "rules": _rules_meta(used),
            }},
            "originalUriBaseIds": {"SRCROOT": {"uri": Path(root).resolve().as_uri() + "/"}},
            "results": results_out,
            "invocations": [{
                # executionSuccessful 说的是「工具跑成了没有」，不是「有没有发现问题」。
                # 原先写成 all(pass|skip)：一旦有 FAIL 就 false，消费方会当成工具崩了，
                # 反而把 results 里真实的违规丢掉。判不了（UNKNOWN）才是没跑成。
                "executionSuccessful": all(r.verdict.value != "unknown" for r in results),
                "exitCode": _exit_code(results),
                "exitCodeDescription": _exit_reason(results),
                "properties": {
                    "exitReason": _exit_reason(results),
                    "counts": _counts(results),
                    "rules": {r.rule_id: {"scanned": r.scanned, "verdict": r.verdict.value,
                                          "matched": r.matched, "examined": r.extracted}
                              for r in results},
                },
            }],
        }],
    }


def dumps(results: list[RuleResult], root: Path) -> str:
    return json.dumps(build(results, root), ensure_ascii=False, indent=2)
