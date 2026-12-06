"""审批半边：`pkm.entry.yml` 知识资产声明（PKM 拆解 S1，2026-12-06）。

拆的地基（调研报告 §3）：**声明权还给各域，判据交给 govrule**。
每仓自持一份声明——「我有哪些知识资产、owner 是谁、新鲜度目标、失效条件」——
PKM 的联邦视图只**引用**它，绝不复制（Backstage 的 Location 纪律）。

本断言只审**已声明**的仓的声明质量（无声明 = 判据不适用，SKIP）：

* schema / repo / role / owner 四必填非空；
* ``assets`` 非空，每项 path **必须在仓内真实可匹配**（glob 解析 > 0 个文件）——
  声明了不存在的资产 = 又一份「两个说法」；
* kind 在词表内；freshness 是 generated / <N>d / never；expires 是 never / 日期 / on:<条件>；
* ``knowledge.toolkit`` 明确「不再自建（none）／仍自建（self/external:<path>）」——
  取消各独立 PKM 从这里开始有账可查。

时点与失效条件（freshness/expires）来自 allin 的「时点 + 失效条件」头部字段口径，
即复盘 P4/P5 的落地位——同一份声明承载，不另开一套。
"""

from __future__ import annotations

import re

from .astnodes import Call, StructuredAssert
from .diagnostics import Diagnostic, DiagnosticError
from .astnodes import Rule
from .values import Verdict
from .evaluator import RuleResult
from .yamlite import YamlError, parse_all

SCHEMA = "pkm/entry/v0"
REQUIRED = ("schema", "repo", "role", "owner")
KINDS = ("index", "spec", "fact", "record", "corpus", "control")
TOOLKITS = ("none", "self")
_FRESH = re.compile(r"^(generated|\d+d|never)$")
_EXPIRES = re.compile(r"^(never|\d{4}-\d{2}-\d{2}|on:.+)$")


def check(rule: Rule, repo, scope_files: list[str]) -> RuleResult:
    """pkm_entry(files("pkm.entry.yml"))"""
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 1 or not isinstance(a.args[0], Call):
        raise DiagnosticError(Diagnostic(
            "E-TYPE-ASSERT", "<rule>", rule.line, 1,
            "pkm_entry 需要 (files(...))",
            'pkm_entry(files("pkm.entry.yml"))', ""))

    if not scope_files:
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note="本仓无 pkm.entry.yml —— 未声明，不进入联邦视图（判据不适用）")

    findings: list[Diagnostic] = []
    for f in scope_files:
        text = repo.read(f)
        if text is None:
            continue
        try:
            docs = parse_all(text)
        except YamlError as exc:
            findings.append(Diagnostic(
                "F-PKM-ENTRY", f, exc.line, 1, f"声明解析失败：{exc.message}",
                expected="合法 yamlite", found="解析错误"))
            continue
        if not docs or not isinstance(docs[0].data, dict):
            findings.append(Diagnostic(
                "F-PKM-ENTRY", f, 1, 1, "声明顶层不是 mapping",
                expected=f"mapping（schema: {SCHEMA}）", found="非 mapping"))
            continue
        data = docs[0].data
        missing = [k for k in REQUIRED if data.get(k) in (None, "")]
        if missing:
            findings.append(Diagnostic(
                "F-PKM-ENTRY", f, 1, 1, "声明缺必填字段：" + "、".join(missing),
                expected=" / ".join(REQUIRED), found="缺 " + "、".join(missing)))
            continue
        if data.get("schema") != SCHEMA:
            findings.append(Diagnostic(
                "F-PKM-ENTRY", f, 1, 1, f"schema 不是 {SCHEMA}",
                expected=SCHEMA, found=str(data.get("schema"))))
            continue

        assets = data.get("assets")
        if not isinstance(assets, list) or not assets:
            findings.append(Diagnostic(
                "F-PKM-ENTRY", f, 1, 1, "assets 必须是非空列表",
                expected="assets: [至少一条]", found=str(type(assets).__name__)))
            continue

        for idx, asset in enumerate(assets, 1):
            where = f"{f}#assets[{idx}]"
            if not isinstance(asset, dict):
                findings.append(Diagnostic(
                    "F-PKM-ENTRY", where, 1, 1, "asset 不是 mapping",
                    expected="mapping", found=str(type(asset).__name__)))
                continue
            path = str(asset.get("path") or "")
            if not path:
                findings.append(Diagnostic(
                    "F-PKM-ENTRY", where, 1, 1, "asset 缺 path",
                    expected="path: <glob>", found="缺字段"))
                continue
            # 声明的资产必须在仓内真实可匹配（glob 解析 > 0 个文件）
            matched = repo.files(path)
            if not matched:
                findings.append(Diagnostic(
                    "F-PKM-ENTRY", where, 1, 1,
                    f"声明的资产在仓内不存在：{path}",
                    expected="glob 至少命中 1 个文件", found=f"{path} → 0 个"))
            kind = str(asset.get("kind") or "")
            if kind not in KINDS:
                findings.append(Diagnostic(
                    "F-PKM-ENTRY", where, 1, 1, f"kind 不在词表：{kind}",
                    expected=" / ".join(KINDS), found=kind))
            fresh = str(asset.get("freshness") or "")
            if fresh and not _FRESH.match(fresh):
                findings.append(Diagnostic(
                    "F-PKM-ENTRY", where, 1, 1,
                    f"freshness 口径非法：{fresh}",
                    expected="generated / <N>d / never", found=fresh))
            expires = str(asset.get("expires") or "")
            if expires and not _EXPIRES.match(expires):
                findings.append(Diagnostic(
                    "F-PKM-ENTRY", where, 1, 1,
                    f"expires 口径非法：{expires}",
                    expected="never / YYYY-MM-DD / on:<条件>", found=expires))

        knowledge = data.get("knowledge") or {}
        toolkit = ""
        if isinstance(knowledge, dict):
            toolkit = str(knowledge.get("toolkit") or "")
        if toolkit not in TOOLKITS and not toolkit.startswith("external:"):
            findings.append(Diagnostic(
                "F-PKM-ENTRY", f, 1, 1,
                f"knowledge.toolkit 口径非法或缺失：{toolkit!r}",
                expected="none / self / external:<path>", found=toolkit or "缺字段"))
        # P1-3：knowledge.refs —— 跨仓知识引用（2026-12-06）。
        # 引用 = 声明「本仓依赖兄弟仓的哪个文件」，联邦视图据此聚合；
        # 校验：repo/path 必填，且 <仓群根>/<repo>/<path> 必须可解析（fail closed）。
        refs = knowledge.get("refs") if isinstance(knowledge, dict) else None
        if refs is not None:
            if not isinstance(refs, list):
                findings.append(Diagnostic(
                    "F-PKM-ENTRY", f, 1, 1, "knowledge.refs 不是列表",
                    expected="[{repo, path, why?}]", found=type(refs).__name__))
            else:
                repos_root = repo.root.resolve().parent
                for i, r in enumerate(refs):
                    if not isinstance(r, dict) or not r.get("repo") or not r.get("path"):
                        findings.append(Diagnostic(
                            "F-PKM-ENTRY", f, 1, 1, f"knowledge.refs[{i}] 缺 repo/path",
                            expected="{repo, path, why?}", found=str(r)))
                        continue
                    target = repos_root / str(r["repo"]) / str(r["path"])
                    if not target.exists():
                        findings.append(Diagnostic(
                            "F-PKM-REF-DEAD", f, 1, 1,
                            f"知识引用不可解析：{r['repo']}:{r['path']}",
                            expected="<仓群根>/<repo>/<path> 存在", found=str(target)))

    return RuleResult(rule.rule_id, Verdict.FAIL if findings else Verdict.PASS,
                      scanned=len(scope_files), findings=findings,
                      matched=len(findings), extracted=1)
