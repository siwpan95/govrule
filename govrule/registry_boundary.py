"""审批半边：agent 的 tnt registry（tnt-registry.yml）结构契约。

三仓分工（SPEC-003 §3）：token 内容永远在源仓的 git 里；agent 只持有**引用清单**
（registry，append-only）。本断言守 registry 的结构纪律：

* schema 必须是 ``tnt/registry/v0``；
* ``tokens`` 是非空列表，每条至少含五字段：id / digest / size / kind / source；
* digest 必须 ``sha256:`` 前缀（算法显式进标识符）、size 必须正整数；
* kind / domain 必须在 SPEC-003 词表内；
* ``id`` 的 digest12 后缀必须与 ``digest`` 自洽（发现名与身份不分离）；
* ``status: superseded`` 必须带 ``superseded_by``（append-only 的作废不是删除）。

「每条 digest 在源仓可重算」是**执行面**：``govrule token verify`` 负责（T1 的
agent token 动词复用它），本断言只守结构 —— 与 g20 的「结构面 / 执行面」分工一致。
"""

from __future__ import annotations

from .astnodes import Call, Str, StructuredAssert
from .diagnostics import Diagnostic, DiagnosticError
from .astnodes import Rule
from .tnt import DOMAINS, KINDS
from .values import Verdict
from .evaluator import RuleResult
from .yamlite import YamlError, parse_all

SCHEMA = "tnt/registry/v0"
REQUIRED_FIELDS = ("id", "digest", "size", "kind", "source")


def check(rule: Rule, repo, scope_files: list[str]) -> RuleResult:
    """registry_boundary(files("tnt-registry.yml"))"""
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 1 or not isinstance(a.args[0], Call):
        raise DiagnosticError(Diagnostic(
            "E-TYPE-ASSERT", "<rule>", rule.line, 1,
            "registry_boundary 需要 (files(...))",
            'registry_boundary(files("tnt-registry.yml"))', ""))

    findings: list[Diagnostic] = []
    if not scope_files:
        # 与 observed_contract 同构：scope 空 = 判据对这仓不适用（SKIP），不是违规。
        # 只有 agent 声明持有 tnt registry；别的仓没有这个文件是常态。
        # agent 侧「registry 被删」的漏报由执行面兜底（T1 agent token verify /
        # agent check 编排时显式跑 token verify）。
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note="本仓无 tnt-registry.yml —— 判据不适用（仅 agent 声明持有）")

    for f in scope_files:
        text = repo.read(f)
        if text is None:
            continue
        try:
            docs = parse_all(text)
        except YamlError as exc:
            findings.append(Diagnostic(
                "F-AGENT-REGISTRY", f, exc.line, 1,
                f"registry 解析失败：{exc.message}",
                expected="合法 yamlite 文档", found="解析错误"))
            continue
        if not docs or not isinstance(docs[0].data, dict):
            findings.append(Diagnostic(
                "F-AGENT-REGISTRY", f, 1, 1, "registry 顶层不是 mapping",
                expected=f"mapping（schema: {SCHEMA}）", found="非 mapping"))
            continue
        data = docs[0].data
        if data.get("schema") != SCHEMA:
            findings.append(Diagnostic(
                "F-AGENT-REGISTRY", f, 1, 1, "registry schema 不是 tnt/registry/v0",
                expected=SCHEMA, found=str(data.get("schema"))))
            continue
        tokens = data.get("tokens")
        if not isinstance(tokens, list) or not tokens:
            findings.append(Diagnostic(
                "F-AGENT-REGISTRY", f, 1, 1, "registry 缺非空 tokens 列表",
                expected="tokens: [至少一条]", found=str(type(tokens).__name__)))
            continue

        seen_ids: set[str] = set()
        for idx, tok in enumerate(tokens, 1):
            where = f"{f}#tokens[{idx}]"
            if not isinstance(tok, dict):
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1, "token 条目不是 mapping",
                    expected="mapping", found=str(type(tok).__name__)))
                continue
            missing = [k for k in REQUIRED_FIELDS if tok.get(k) in (None, "")]
            if missing:
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1,
                    "token 缺必填字段：" + "、".join(missing),
                    expected=" / ".join(REQUIRED_FIELDS),
                    found="缺 " + "、".join(missing)))
                continue
            tid = str(tok["id"])
            digest = str(tok["digest"])
            size = tok["size"]
            kind = str(tok["kind"])
            source = str(tok["source"])
            if tid in seen_ids:
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1,
                    f"registry 内 id 重复（append-only 被破坏）：{tid}",
                    expected="id 全仓唯一", found=tid))
            seen_ids.add(tid)
            if not digest.startswith("sha256:"):
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1,
                    "digest 缺 sha256: 前缀（算法必须显式进标识符）",
                    expected="sha256:<64hex>", found=digest[:32]))
            elif len(digest) != len("sha256:") + 64:
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1,
                    "digest 长度不是 64 hex", expected="sha256:<64hex>",
                    found=f"{len(digest) - 7} hex"))
            if not isinstance(size, int) or size < 1:
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1, "size 必须是正整数（双闸之一）",
                    expected="int ≥ 1", found=str(size)))
            if kind not in KINDS:
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1, f"kind 不在词表：{kind}",
                    expected=" / ".join(KINDS), found=kind))
            domain = tok.get("domain")
            if domain is not None and str(domain) not in DOMAINS:
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1, f"domain 不在词表：{domain}",
                    expected=" / ".join(DOMAINS), found=str(domain)))
            if "@" not in source or ":" not in source:
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1,
                    "source 格式非法（应为 <repo>@<commit>:<rel>）",
                    expected="<repo>@<commit>:<rel>", found=source))
            digest12 = digest.split(":", 1)[-1][:12]
            if "#" in tid and not tid.endswith("#" + digest12):
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1,
                    "id 的 digest12 后缀与 digest 不自洽",
                    expected=tid.split("#")[0] + "#" + digest12, found=tid))
            if str(tok.get("status", "active")) == "superseded" and not tok.get("superseded_by"):
                findings.append(Diagnostic(
                    "F-AGENT-REGISTRY", where, 1, 1,
                    "superseded 条目缺 superseded_by（append-only 作废不是删除）",
                    expected="superseded_by: <id>", found="缺字段"))

    return RuleResult(rule.rule_id, Verdict.FAIL if findings else Verdict.PASS,
                      scanned=len(scope_files), findings=findings,
                      matched=len(findings), extracted=1)
