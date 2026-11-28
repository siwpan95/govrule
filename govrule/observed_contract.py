"""审批半边：观测态（registry/observed/*.json）的机器字段契约。

三仓分工：allin-governance 产出 catalog → allin 消费写 observed →
govrule 在这里审批，之后才允许进入人工目录 registry/projects/（人审）。
人工字段零容忍：把「观测」伪装成「已确认」比缺字段更危险。
"""

from __future__ import annotations

import datetime as _dt
import json as _json

from .astnodes import Call, Int, Regex, Str, StructuredAssert
from .diagnostics import Diagnostic, DiagnosticError
from .astnodes import Rule
from .values import Verdict
from .evaluator import RuleResult


def check(rule: Rule, repo, scope_files: list[str]) -> RuleResult:
    """observed_contract(files(...), max_age_days)"""
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 2 or not isinstance(a.args[0], Call) or not isinstance(a.args[1], Int):
        raise DiagnosticError(Diagnostic(
            "E-TYPE-ASSERT", "<rule>", rule.line, 1,
            "observed_contract 需要 (files(...), 最大天数)",
            'observed_contract(files("platform/registry/observed/*.json"), 7)', ""))
    max_age = a.args[1].value
    required = ("id", "path", "checkout", "launch", "publish", "_origin", "_scanned_at")
    human = ("name", "category", "note", "verify", "manual", "version",
             "status", "order", "port", "stop", "health")
    origins = {"scan", "snapshot-restore"}
    now = _dt.datetime.now(_dt.timezone.utc)
    findings: list[Diagnostic] = []
    for f in scope_files:
        text = repo.read(f)
        if text is None:
            continue
        try:
            data = _json.loads(text)
        except Exception:                                   # noqa: BLE001
            findings.append(Diagnostic("F-OBSERVED-CONTRACT", f, 1, 1,
                                       "观测态 JSON 不可解析", expected="合法 JSON", found="不可解析"))
            continue
        missing = [k for k in required if k not in data]
        leaked = [k for k in human if k in data]
        origin = str(data.get("_origin") or "")
        if missing or leaked or origin not in origins:
            findings.append(Diagnostic(
                "F-OBSERVED-CONTRACT", f, 1, 1,
                f"机器字段缺失={missing} 人工字段混入={leaked} 来源={origin!r}",
                expected="字段齐全 + 无人属字段 + _origin in scan/snapshot-restore",
                found=f"missing={missing}, leaked={leaked}, origin={origin}"))
        pub = data.get("publish") or {}
        if "repo" not in pub or "branch" not in pub:
            findings.append(Diagnostic(
                "F-OBSERVED-CONTRACT", f, 1, 1,
                "publish 缺 repo/branch——无法据观测态重建机器字段",
                expected="publish.repo + publish.branch", found=_json.dumps(pub, ensure_ascii=False)[:60]))
        try:
            stamp = _dt.datetime.fromisoformat(str(data.get("_scanned_at", "")).replace("Z", "+00:00"))
            age = (now - stamp).total_seconds() / 86400
            if age > max_age:
                findings.append(Diagnostic(
                    "F-OBSERVED-STALE", f, 1, 1,
                    f"观测态已 {age:.0f} 天未刷新（> {max_age}）",
                    expected=f"<= {max_age} 天", found=str(data.get("_scanned_at"))))
        except Exception:                                   # noqa: BLE001
            findings.append(Diagnostic(
                "F-OBSERVED-STALE", f, 1, 1,
                "_scanned_at 缺失或不可解析——新鲜度无从判定，等同过期",
                expected="ISO 时点且未过期", found=str(data.get("_scanned_at"))))
    if not scope_files:
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note="观测目录为空——尚无待审批的登记产物")
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(scope_files), findings=findings,
                      matched=len(scope_files), extracted=len(scope_files))
