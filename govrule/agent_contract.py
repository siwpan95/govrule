"""桥接判据：agent 总控契约（agent.contract.yml）不得漂移。

agent 是总入口；被治理仓通过契约声明角色、入口与禁止面。
govrule 在这里审批：契约缺字段、controlled_by 不是 agent、角色越界一律拦下。
本判据不读别仓工作树，只看当前 --root 仓里的契约文件。
"""

from __future__ import annotations

from .astnodes import Str, StructuredAssert
from .diagnostics import Diagnostic, DiagnosticError
from .evaluator import RuleResult
from .values import Verdict

REQUIRED = ("schema", "repo", "role", "entrypoint", "controlled_by", "owns", "forbids")
FORBIDDEN_CLAIMS = ("会话总控", "判据 DSL", "运行时事实状态")


def check(rule, repo, scope_files):
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 2 or not all(isinstance(x, Str) for x in a.args):
        raise DiagnosticError(Diagnostic(
            "E-TYPE-ASSERT", "<rule>", rule.line, 1,
            "agent_contract 需要 (文件路径, 契约 schema)",
            'agent_contract("agent.contract.yml", "agent-entry-contract/v1")', ""))
    rel, schema = a.args[0].value, a.args[1].value
    if not scope_files:
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note="本仓没有 agent.contract.yml——不受 agent 总控（或契约文件丢失）")
    try:
        from .yamlite import parse_all
        data = parse_all(repo.read(rel) or "")[0].data or {}
    except Exception as exc:                           # noqa: BLE001
        return RuleResult(rule.rule_id, Verdict.FAIL, 1, findings=[Diagnostic(
            "F-AGENT-CONTRACT", rel, 1, 1, f"契约解析失败：{exc}",
            expected="合法 YAML 映射", found="不可解析")])
    missing = [k for k in REQUIRED if not data.get(k)]
    bad = []
    if data.get("schema") != schema:
        bad.append(f"schema={data.get('schema')!r} != {schema!r}")
    if data.get("controlled_by") != "agent":
        bad.append(f"controlled_by={data.get('controlled_by')!r}（应为 agent）")
    forbids = str(data.get("forbids") or "")
    for claim in FORBIDDEN_CLAIMS:
        # 禁止面里应明确声明「本仓不做什么」；未声明即边界不清
        if claim not in forbids:
            bad.append(f"forbids 未声明「{claim}」")
    if missing or bad:
        return RuleResult(rule.rule_id, Verdict.FAIL, 1, findings=[Diagnostic(
            "F-AGENT-CONTRACT", rel, 1, 1,
            f"缺字段={missing}；边界问题={bad}",
            expected="字段齐全 + controlled_by=agent + 禁止面明确",
            found=f"missing={missing}; bad={bad}")])
    return RuleResult(rule.rule_id, Verdict.PASS, 1, note=f"role={data.get('role')}")
