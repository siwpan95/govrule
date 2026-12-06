"""双通道补丁 1 收口：action.gate 判据族（2026-12-06 实测补位）。

调研 §3 的三块连接件：补丁 2（plan_digest）✅、补丁 3（风险表）✅、
**补丁 1（proposal schema + action.gate）**——schema 字段在 plan_approval 里早已实装，
缺的是 govrule 侧的**独立判据**：让 proposal 在 agent 之外也能被机械校验。

判据（对 *.proposal.json，fail closed）：
  A1  schema ∈ {agent/proposal/v1}
  A2  action 在 allowlist（模型不能发明动作）
  A3  risk ∈ 风险词表（与 agent RISK_TIERS 同源）
  A4  args 是 mapping；target 非空字符串（不可野指针）
  A5  stop == wait-approval（禁止「写完即执行」）
  A6  evidence 每项带 source + digest（tnt token 面）
"""
from __future__ import annotations

import json

from .astnodes import StructuredAssert
from .diagnostics import Diagnostic, DiagnosticError
from .astnodes import Rule
from .values import Verdict
from .evaluator import RuleResult

SCHEMA = "agent/proposal/v1"
#: 动作 allowlist（与 agent 侧 tool 通道同源；模型不能发明动作）
ALLOWED_ACTIONS = ("govrule.run", "govrule.prose", "pkm.gen", "repo.push",
                   "http_get", "math_eval", "read_file", "time_now", "dice_roll")
RISKS = ("read", "net", "exec", "pay")


def check(rule: Rule, repo, scope_files: list[str]) -> RuleResult:
    a = rule.assertion
    assert isinstance(a, StructuredAssert), "action_gate 需要结构化断言"
    if len(a.args) != 1:
        raise DiagnosticError(Diagnostic(
            "E-TYPE-ASSERT", "<rule>", rule.line, 1,
            "action_gate 需要 (files(...))", 'action_gate(files("*.proposal.json"))', ""))

    findings: list[Diagnostic] = []
    for f in scope_files:
        text = repo.read(f)
        if text is None:
            continue
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1,
                                       f"proposal 不是合法 JSON：{exc.msg}",
                                       expected="合法 JSON", found="解析失败"))
            continue
        if not isinstance(data, dict):
            findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1,
                                       "proposal 顶层不是 mapping",
                                       expected="mapping", found=type(data).__name__))
            continue

        if data.get("schema") != SCHEMA:
            findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1,
                                       f"schema 非法：{data.get('schema')!r}",
                                       expected=SCHEMA, found=str(data.get("schema"))))
        action = data.get("action")
        if action not in ALLOWED_ACTIONS:
            findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1,
                                       f"action 不在 allowlist：{action!r}",
                                       expected="/".join(ALLOWED_ACTIONS), found=str(action)))
        if data.get("risk") not in RISKS:
            findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1,
                                       f"risk 不在风险词表：{data.get('risk')!r}",
                                       expected="/".join(RISKS), found=str(data.get("risk"))))
        if not isinstance(data.get("args"), dict):
            findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1, "args 不是 mapping",
                                       expected="mapping", found=type(data.get("args")).__name__))
        if not isinstance(data.get("target"), str) or not data["target"].strip():
            findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1, "target 缺失或为空（野指针风险）",
                                       expected="非空字符串", found=str(data.get("target"))))
        if data.get("stop") != "wait-approval":
            findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1,
                                       f"stop 非法：{data.get('stop')!r}（禁止写完即执行）",
                                       expected="wait-approval", found=str(data.get("stop"))))
        evidence = data.get("evidence")
        if evidence is not None:
            if not isinstance(evidence, list):
                findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1, "evidence 不是列表",
                                           expected="[{source, digest}]", found=type(evidence).__name__))
            else:
                for i, ev in enumerate(evidence):
                    if not isinstance(ev, dict) or not ev.get("source") or not ev.get("digest"):
                        findings.append(Diagnostic("F-ACTION-GATE", f, 1, 1,
                                                   f"evidence[{i}] 缺 source/digest",
                                                   expected="{source, digest}", found=str(ev)))

    return RuleResult(rule.rule_id, Verdict.FAIL if findings else Verdict.PASS,
                      scanned=len(scope_files), findings=findings,
                      matched=len(findings))
