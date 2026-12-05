"""证据 v2：判定证据升为「ObjectRef + facts + 可复算指针」三件套（SPEC-002 §5 P0）。

形态（``schema: govrule/evidence/v2``）::

    {
      "schema": "govrule/evidence/v2",
      "objects":  [{ref: {domain,id,kind,locator,digest}, facts: {input, data}}],
      "findings": [{rule, object_id, line, col, code, message, expected, found, severity}]
    }

设计要点：

* **证据不存正文**——object 只有引用（含 digest）与事实；正文永远在源仓 git；
* findings 用 ``object_id`` 外键引用，不再内嵌路径字符串（一处改，处处生效）；
* 同一 locator 跨规则**共享一个 object**（dedupe）：18 条规则同判一个文件时，
  事实只算一次；
* 复算与 tnt 同口径：``verify_pack`` 重算 digest/size，实现直接复用
  ``tnt.digest_bytes`` / ``RepoAdapter``——不另写哈希。

P0 定位是**并行产物**：v1 的 run 输出一个字节不变，v2 包由本模块从同一批
``RuleResult`` 现算。等 P1 把引擎切到域驱动后，v2 成为主输出、本模块退化为
兼容层——到那时才需要 ``GOVRULE_DOMAIN_V2`` 回退开关（当前无需）。
"""

from __future__ import annotations

from pathlib import Path

from .domains.repo_domain import RepoAdapter
from .tnt import digest_bytes

SCHEMA = "govrule/evidence/v2"


def build(results: list, root: Path) -> dict:
    """``RuleResult[]`` → 证据包 v2。只读、不判定——判定归 evaluator。"""
    adapter = RepoAdapter()
    refs = {r.locator: r for r in adapter.universe(Path(root), {})}

    objects: dict[str, dict] = {}     # locator -> object（dedupe）
    findings: list[dict] = []
    for res in results:
        for f in res.findings:
            locator = f.path
            obj = objects.get(locator)
            if obj is None:
                ref = refs.get(locator)
                if ref is not None:
                    facts = adapter.facts(ref)
                    digest = facts["input"]["digest"]
                else:
                    # 伪路径（非文件对象的诊断，如断言参数的引用）与缺失文件：
                    # 不冒充可复算——digest 留空，verify_pack 会把它列出来
                    facts = {"input": {"locator": locator, "bytes": None,
                                       "lines": None, "digest": ""}, "data": {}}
                    digest = ""
                obj = {
                    "ref": {"domain": "repo", "id": locator, "kind": "file",
                            "locator": locator, "digest": digest},
                    "facts": facts,
                }
                objects[locator] = obj
            findings.append({
                "rule": res.rule_id,
                "object_id": locator,
                "line": f.line,
                "col": f.col,
                "code": f.code,
                "message": f.message,
                "expected": f.expected,
                "found": f.found,
                "severity": f.severity,
            })

    return {"schema": SCHEMA, "objects": list(objects.values()), "findings": findings}


def verify_pack(pack: dict, root: Path) -> list[str]:
    """逐对象重算 digest/size。返回问题列表（空 = 全绿）；缺失对象也算问题。

    这是「证据可复算」的最低闸：pack 里写了 digest，就必须在源仓重算一致。
    空 digest（伪路径/缺失文件）不是「通过」——显式列出，不静默吞。
    """
    if pack.get("schema") != SCHEMA:
        return [f"schema 不是 {SCHEMA}：{pack.get('schema')!r}"]
    problems: list[str] = []
    repo_root = Path(root)
    for obj in pack.get("objects") or ():
        ref = (obj or {}).get("ref") or {}
        locator = ref.get("locator", "")
        want = ref.get("digest", "")
        if not locator:
            problems.append("object 缺 locator")
            continue
        if not want:
            problems.append(f"{locator}: 无 digest（伪路径或缺失文件）——不可复算")
            continue
        full = repo_root / locator
        try:
            raw = full.read_bytes()
        except OSError:
            problems.append(f"{locator}: 源文件不可读（缺失）")
            continue
        got, size = digest_bytes(raw)
        if got != want:
            problems.append(f"{locator}: digest 不一致（pack {want[:19]}… vs 重算 {got[:19]}…）")
            continue
        want_bytes = ((obj.get("facts") or {}).get("input") or {}).get("bytes")
        if want_bytes is not None and want_bytes != size:
            problems.append(f"{locator}: size 不一致（pack {want_bytes} vs 重算 {size}）")
    return problems
