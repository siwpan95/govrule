"""桥接判据：agent 总控契约（agent.contract.yml）不得漂移。

agent 是总入口；被治理仓通过契约声明角色、入口与边界。
govrule 在这里审批：契约缺字段、controlled_by 不是 agent、边界自相矛盾一律拦下。
本判据不读别仓工作树，只看当前 --root 仓里的契约文件。

**为什么不再用固定短语清单（2026-11-29 改）**

旧版要求每个契约的 `forbids` 逐字包含「会话总控 / 判据 DSL / 运行时事实状态」。
在单消费者体系里这是错的：各仓的禁止面本来就不同，而 `allin` **就是**运行时事实的
持有者——要求它声明「我不持有运行时事实」等于把边界写反（实测：allin 与
allin-governance 都被这条判红，而两份契约本身没有矛盾）。

判据应当检查**边界是否自洽**：`owns` 与 `forbids` 都非空、且不相交。
措辞留给各仓自己决定，解释权不在这里。
"""

from __future__ import annotations

import re

from .astnodes import Str, StructuredAssert
from .diagnostics import Diagnostic, DiagnosticError
from .evaluator import RuleResult
from .values import Verdict

REQUIRED = ("schema", "repo", "role", "entrypoint", "controlled_by", "owns", "forbids")

# 契约里用「/」分隔多项（历史写法），顺带容忍顿号、逗号与分号。
_SEP = re.compile(r"[/、,，;；]+")


def _terms(value) -> list[str]:
    return [t.strip() for t in _SEP.split(str(value or "")) if t.strip()]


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
    # 谁控制本仓：被治理仓由 agent 控制；**agent 自己由用户控制**。
    # 旧写法要求所有契约一律 `controlled_by=agent`，结果把 agent 自己的契约判红——
    # 它写的 `controlled_by: 用户` 才是事实（总入口不能被自己控制）。
    repo_id = str(data.get("repo") or "").strip()
    expected_ctrl = "用户" if repo_id == "agent" else "agent"
    if data.get("controlled_by") != expected_ctrl:
        bad.append(f"controlled_by={data.get('controlled_by')!r}（{repo_id} 应为 {expected_ctrl}）")
    owns, forbids_terms = _terms(data.get("owns")), _terms(data.get("forbids"))
    if not owns:
        bad.append("owns 为空：没声明本仓拥有哪些面")
    if not forbids_terms:
        bad.append("forbids 为空：没声明本仓不做什么")
    overlap = sorted({o.lower() for o in owns} & {f.lower() for f in forbids_terms})
    if overlap:
        bad.append(f"owns 与 forbids 重叠：{'/'.join(overlap)}（同一条不能既拥有又禁止）")
    if missing or bad:
        return RuleResult(rule.rule_id, Verdict.FAIL, 1, findings=[Diagnostic(
            "F-AGENT-CONTRACT", rel, 1, 1,
            f"缺字段={missing}；边界问题={bad}",
            expected="字段齐全 + controlled_by 正确（agent 由用户控制）+ owns/forbids 非空且不重叠",
            found=f"missing={missing}; bad={bad}")])
    return RuleResult(rule.rule_id, Verdict.PASS, 1, note=f"role={data.get('role')}")
