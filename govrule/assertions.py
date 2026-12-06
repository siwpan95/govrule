"""结构化断言：比两个集合的关系，而不是计数。

为什么「双射」不是一个 DIFF 码（research/m1-notes.md 的第 1 条结论）：
工业界没有现成的双射原语，它是「单射 + 双向差集」拼出来的；而且**两侧缺失的修复
动作不同**——「索引有、磁盘无」要删索引项，「磁盘有、索引无」要补索引项。合成一个
`INDEX_MISMATCH` 会把两种动作压成一句「不一致」，诊断价值当场归零。

所以本模块输出三种方向化诊断：
    F-BIJ-DUP          同一侧重复键（不满足单射）
    F-BIJ-LEFT-ONLY    只在左侧
    F-BIJ-RIGHT-ONLY   只在右侧
"""

from __future__ import annotations

import re
import subprocess
from collections import Counter
from pathlib import Path

from .astnodes import Call, Rule, Str, StructuredAssert
from .diagnostics import Diagnostic, DiagnosticError
from .evaluator import RuleResult
from .facts import (Item, Repo, extract_files, extract_md_commands, extract_md_links,
                    extract_siblings, extract_yaml_query)
from .mdparse import DEFAULT_KEYS, first_mismatch, parse as parse_md
from .values import Verdict

SUPPORTED = {"bijection", "paired_shape", "all_resolve", "all_match", "ledger_ownership", "snapshot_coverage", "observed_contract", "agent_contract", "registry_boundary", "pkm_entry", "action_gate",
             "command_ok", "command_fails",
             "python_ok", "imports_resolve",
             "yaml_ok", "expiry_ok", "capture_exists", "capture_count", "self_identity",
             "ledger_ownership", "snapshot_coverage", "observed_contract", "agent_contract",
             "deletion_evidence",
             "yaml_fields", "yaml_expiry", "yaml_expect", "covers", "same_block", "path_exists"}
EXTRACTOR_ARITY = {"files": 1, "md-links": 1, "md-commands": 0}


def _empty_scope_verdict(rule: Rule, repo: Repo, note: str) -> RuleResult:
    """scope 命中 0 时的判定：**仓库里没有这类文件** ≠ **判不了**。

    前者是本判据不适用（SKIP），后者才是 UNKNOWN。
    不区分会让「纯 JS 仓跑 Python 语法检查」这类正常情形把整次运行染成 unknown——
    实测 6 个异构仓里 4 个因为缺 .py 直接 exit 3，闸门等于失效。
    """
    pattern = str(getattr(getattr(rule, "scope", None), "pattern", "") or "")
    # 先看静态前缀：`docs/**/*.md` 在没有 docs/ 的仓里同样属「不适用」，
    # 只看后缀会把「仓里有 README.md 但没有 docs/」误判成「判不了」。
    static = pattern.split("*", 1)[0].rstrip("/")
    if static and not (repo.root / static).exists():
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note=f"仓库内没有 {static}/ 目录，本判据不适用")
    m = re.search(r"[*](\.[A-Za-z0-9]+)$", pattern)
    if m:
        suffix = m.group(1).lower()
        if not any(f.lower().endswith(suffix) for f in repo.files("**/*")):
            return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                              note=f"仓库内没有任何 {suffix} 文件，本判据不适用")
    return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=note)


def items_from(expr, repo: Repo, scope_files: list[str]) -> list[Item]:
    if not isinstance(expr, Call):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", 0, 1,
                                         "结构化断言的参数必须是抽取调用",
                                         "files(...) / md-links()", type(expr).__name__))
    if expr.name == "files":
        pat = expr.args[0].value if expr.args and isinstance(expr.args[0], Str) else "**/*"
        excl = tuple(a.value for a in expr.args[1:] if isinstance(a, Str))
        return extract_files(pat, excl)(repo, [])[0]
    if expr.name == "md-links":
        # 参数可能是字符串（"md"）也可能是标识符（md）：两种都收
        raw = [getattr(a, "value", None) or getattr(a, "text", None) or getattr(a, "name", None)
               for a in (expr.args or [])]
        words = {str(v) for v in raw if v}
        no_self = "noself" in words
        only = tuple("." + w.lstrip(".") for w in words if w != "noself")
        return extract_md_links(repo, scope_files, only, no_self)[0]
    if expr.name == "md-commands":
        return extract_md_commands(repo, scope_files)[0]
    if expr.name == "siblings":
        return extract_siblings(repo, [])[0]
    if expr.name == "yaml-query":
        if len(expr.args) not in (2, 3) or not all(isinstance(x, Str) for x in expr.args):
            raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", 0, 1,
                                             "yaml-query 需要 (模式, 查询[, 变换])",
                                             'yaml-query("p/*.yaml", "id")', ""))
        vals = [x.value for x in expr.args]
        return extract_yaml_query(vals[0], vals[1], vals[2] if len(vals) > 2 else "raw")(repo, [])[0]
    raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", 0, 1,
                                     f"未知的抽取 {expr.name}", "files / md-links", expr.name))


def evaluate(rule: Rule, repo: Repo, scope_files: list[str], allow_exec: bool = False) -> RuleResult:
    """结构化断言的统一入口：分发后按**规则级 severity** 分流。

    severity=warn 的规则（如 g19.command-targets）命中不得计入阻断——
    findings 全转 warned，verdict 降为 PASS（报告但不出红），matched 保持命中数。
    2026-12-06：此前该语义只在「extract/where 型规则」的分流里实现，
    结构化断言（all_resolve 等）完全绕过——实测 g19 的命中被误计 blocking。
    """
    res = _dispatch(rule, repo, scope_files, allow_exec)
    if getattr(rule, "severity", "blocking") != "blocking" and res.findings:
        res = RuleResult(res.rule_id, Verdict.PASS, res.scanned,
                         warned=list(res.findings) + list(res.warned),
                         matched=res.matched, extracted=res.extracted,
                         exempted=res.exempted, note=res.note)
    return res


def _dispatch(rule: Rule, repo: Repo, scope_files: list[str], allow_exec: bool = False) -> RuleResult:
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if a.name not in SUPPORTED:
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         f"未知的结构化断言 {a.name}", " / ".join(SUPPORTED), a.name))
    if a.name == "paired_shape":
        return _paired_shape(rule, repo, scope_files)
    if a.name == "all_resolve":
        return _all_resolve(rule, repo, scope_files)
    if a.name == "all_match":
        return _all_match(rule, repo, scope_files)
    if a.name in {"python_ok", "imports_resolve"}:
        return _python(rule, repo, scope_files)
    if a.name == "yaml_ok":
        return _yaml_ok(rule, repo, scope_files)
    if a.name == "expiry_ok":
        return _expiry_ok(rule, repo)
    if a.name == "yaml_expect":
        return _yaml_expect(rule, repo)
    if a.name == "covers":
        return _covers(rule, repo, scope_files)
    if a.name == "same_block":
        return _same_block(rule, repo)
    if a.name == "path_exists":
        return _path_exists(rule, repo)
    if a.name == "capture_exists":
        return _capture_exists(rule, repo, scope_files)
    if a.name == "capture_count":
        return _capture_count(rule, repo, scope_files)
    if a.name == "ledger_ownership":
        return _ledger_ownership(rule, repo, scope_files)

    if a.name == "agent_contract":
        from .agent_contract import check as _agent_check
        return _agent_check(rule, repo, scope_files)

    if a.name == "observed_contract":
        from .observed_contract import check as _observed_check
        return _observed_check(rule, repo, scope_files)

    if a.name == "action_gate":
        from .action_gate import check as _action_check
        return _action_check(rule, repo, scope_files)

    if a.name == "pkm_entry":
        from .pkm_entry import check as _pkm_check
        return _pkm_check(rule, repo, scope_files)

    if a.name == "registry_boundary":
        from .registry_boundary import check as _registry_check
        return _registry_check(rule, repo, scope_files)

    if a.name == "snapshot_coverage":
        return _snapshot_coverage(rule, repo, scope_files)

    if a.name == "self_identity":
        return _self_identity(rule, repo, scope_files)
    if a.name == "deletion_evidence":
        return _deletion_evidence(rule, repo)
    if a.name in {"yaml_fields", "yaml_expiry"}:
        return _ledger(rule, repo)
    if a.name in {"command_ok", "command_fails"}:
        return _command(rule, repo, allow_exec)

    if len(a.args) != 2:
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "bijection 需要两个参数", "bijection(left, right)", str(len(a.args))))

    left = items_from(a.args[0], repo, scope_files)
    right = items_from(a.args[1], repo, scope_files)
    scanned = len(scope_files)
    if scanned == 0:
        return _empty_scope_verdict(rule, repo, "scope 命中 0 个文件；双射无从判定")

    cl = Counter(i.text for i in left)
    cr = Counter(i.text for i in right)
    findings: list[Diagnostic] = []

    for side, counter, items in (("左", cl, left), ("右", cr, right)):
        for key, n in counter.items():
            if n > 1:
                first = next(i for i in items if i.text == key)
                # 同一文档在索引里出现在多个分区（「最近更新」+ 分类）是正常编目习惯：
                # Sphinx 对「一个文档被多个 toctree 引用」也只打 INFO。降级为 warning。
                findings.append(Diagnostic("F-BIJ-DUP", first.path, first.line, first.col,
                                           f"{side}侧键重复 {n} 次",
                                           expected="每个键只出现一次", found=key,
                                           severity="warning"))

    for key in sorted(set(cl) - set(cr)):
        it = next(i for i in left if i.text == key)
        findings.append(Diagnostic("F-BIJ-LEFT-ONLY", it.path, it.line, it.col,
                                   "条目只在左侧存在", expected="右侧应有对应项", found=key))
    for key in sorted(set(cr) - set(cl)):
        it = next(i for i in right if i.text == key)
        # 方向分级依据（文档索引检查调研）：MkDocs 对「文件未进 nav」只给 info/warn，
        # Sphinx 对「不可达文件」也是 warning（orphan 可豁免），而**断链**默认是 error。
        # 落到我们这里：右侧多出（有文档未登记）= 孤儿页 → warning；
        # 左侧多出（索引指向不存在的文件）= 断链 → error，阻断。
        findings.append(Diagnostic("F-BIJ-RIGHT-ONLY", it.path, it.line, it.col,
                                   "条目只在右侧存在", expected="左侧应有对应项", found=key,
                                   severity="warning"))

    blocking = [f for f in findings if f.severity == "error"]
    warned = [f for f in findings if f.severity != "error"]
    verdict = Verdict.FAIL if blocking else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, scanned, findings=blocking, warned=warned,
                      matched=len(findings), extracted=len(items))


def _paired_shape(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """双语配对文档的结构形状比较。

    配对规则：`foo.md` ⇄ `foo<suffix>`（默认 `.en.md`）。选后缀而不是目录，
    是因为本仓与多数双语文档仓都按后缀放，且不用改目录结构（依据见 CST 调研笔记）。
    """
    suffix = ".en.md"
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    keys = DEFAULT_KEYS
    if a.args:
        from .astnodes import Str as _S
        if isinstance(a.args[0], _S):
            suffix = a.args[0].value
        if len(a.args) > 1 and isinstance(a.args[1], _S) and a.args[1].value == "numbering":
            keys = DEFAULT_KEYS + ("markers",)

    pairs: list[tuple[str, str]] = []
    for rel in scope_files:
        if rel.endswith(suffix):
            continue
        mate = rel[:-3] + suffix
        if mate in scope_files:
            pairs.append((rel, mate))

    if not pairs:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, len(scope_files),
                          note=f"没有找到 {suffix} 配对；判不了不等于形状一致")

    findings: list[Diagnostic] = []
    for base, mate in pairs:
        tb, tm = repo.read(base), repo.read(mate)
        if tb is None or tm is None:
            continue
        i, probe, want, got = first_mismatch(parse_md(tb), parse_md(tm), keys)
        if i < 0 or probe is None:
            continue
        findings.append(Diagnostic(
            "F-SHAPE-MISMATCH", base, probe.line, probe.col,
            f"第 {i + 1} 个结构块与 {mate} 不一致",
            expected=want, found=got))

    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(pairs), findings=findings,
                      matched=len(findings), extracted=len(pairs))


def _all_resolve(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """每个链接目标都必须是仓内真实存在的文件（g19 的可判子集）。

    只判「存在」，不判「锚点是否有效」——锚点要解析目标文档的标题，属于下一层。
    """
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 1:
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "all_resolve 需要一个抽取参数", "all_resolve(md-links())", str(len(a.args))))
    def _tracked_cache() -> list[str]:
        nonlocal _tracked
        if _tracked is None:
            _tracked = repo.files("**/*")
        return _tracked
    _tracked: list[str] | None = None
    items = items_from(a.args[0], repo, scope_files)
    if not scope_files:
        return _empty_scope_verdict(rule, repo, "scope 命中 0 个文件")
    # 「目标是否存在」问**文件系统**，不是「被跟踪清单」：
    # 刚写好还没 git add 的文档是真文件，不是断链（实测：新笔记未 add 时报 F-LINK-MISSING）。
    # 枚举（扫哪些文件）用 tracked，存在性用 stat——两者是不同的语义。
    def _exists(rel: str, doc: str = "") -> bool:
        """目标是否存在。**三个基准依次试**：仓根、文档所在目录、最近包根；最后后缀匹配。

        为什么要有后两个：文档里的 `node src/index.mjs` 往往是相对**子项目目录**写的，
        只按仓根解析会把它判成断链——实测 bloodmusic 的 `src/index.mjs`
        实际在 `host-js/src/index.mjs`，7 条抽样里有 5 条属于这类误报。
        """
        if (repo.root / rel).exists():
            return True
        if doc:
            parent = (repo.root / doc).parent
            if (parent / rel).exists():
                return True
        # 最近包根基准（0.84.0）：文档常以「包根为 cwd」写命令（`cd localapp && python server.py`）。
        # 从文档所在目录向上找最近的包清单，目标相对该包根解析——与 ESLint/TS 对最近
        # package.json 解析的业界惯例同向。注意 rel 已是**文档目录相对**形态
        # （extract_md_commands 预解析过），所以先还原出「相对文档目录的原始目标」，
        # 再用「包根 + 原始目标」试探——直接拼 rel 会得到双重前缀（实测 selftest 抓到）。
        if doc:
            import posixpath as _pp
            rel_norm = rel.replace("\\", "/")
            doc_dir = _pp.dirname(doc.replace("\\", "/"))
            try:
                raw = _pp.relpath(rel_norm, doc_dir) if doc_dir else rel_norm
            except ValueError:
                raw = rel_norm
            cur = (repo.root / doc).parent
            root_p = Path(repo.root)
            manifests = ("pyproject.toml", "package.json", "Cargo.toml",
                         "setup.py", "setup.cfg", "go.mod")
            while True:
                if any((cur / m).exists() for m in manifests):
                    if (cur / raw).exists():
                        return True
                if cur == root_p or root_p not in cur.parents:
                    break
                cur = cur.parent
        # 后缀匹配：文档里的命令常写子项目内路径（README 先 `cd host-js` 再 `node src/index.mjs`）。
        # 只看「同后缀是否存在」会放宽召回，但对比「要求路径必须在仓根」的误报率（实测 5/7），
        # 这个取舍更划算：真正写错的路径（`src/indx.mjs`）依然匹配不到。
        norm = rel.replace("\\", "/").lstrip("./")
        suffix = "/" + norm
        for tracked in _tracked_cache():
            if tracked == norm or tracked.endswith(suffix):
                return True
        return False
    # 诊断码以规则声明为准：同一条断言（all_resolve）服务两条规则，
    # 码写死会让「规则说自己是 F-CMD-TARGET、输出却是 F-LINK-MISSING」。
    code = getattr(rule, "code", "") or "F-LINK-MISSING"
    findings = [Diagnostic(code, i.path, i.line, i.col,
                           "目标不存在", expected="仓内存在该文件", found=i.text)
                for i in items if not _exists(i.text, i.path)]
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(scope_files), findings=findings,
                      matched=len(items), extracted=len(items))


def _all_match(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """每个被抽中的文件都必须匹配给定正则（g07：事实源必须带观测时点）。"""
    import re as _re
    from .astnodes import Regex as _R
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 2 or not isinstance(a.args[1], _R):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "all_match 需要 (抽取, /正则/)", "all_match(files(...), /re/)", ""))
    items = items_from(a.args[0], repo, scope_files)
    if not items:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0,
                          note="没有可判对象（零对象不等于零违规）")
    rx = _re.compile(a.args[1].pattern)
    findings: list[Diagnostic] = []
    for it in items:
        text = repo.read(it.path)
        if text is None:
            continue
        if not rx.search(text):
            findings.append(Diagnostic("F-NO-MATCH", it.path, 1, 1,
                                       "文件缺少必备模式",
                                       expected=a.args[1].pattern, found="未命中"))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(items), findings=findings, matched=len(items))


def _capture_exists(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """逐捕获求值（g20 的可判子集 PATH-EXISTS）：行匹配正则 → 捕获组 1 是路径 → 按行的极性判存在。

    `capture_exists(files(...), /<捕获路径的正则>/, /<否定标记>/, /<肯定标记>/)`——
    与参照 g20 语义严格对齐：**行必须带极性标记才判**（肯定=必须存在，
    否定=必须不存在；两不带 = 历史叙事/清单，不是承诺，跳过）。
    实测教训：无标记即判会把历史叙事行全部卷进来（allin SIWPAN 分区 287 条里 275 条
    是他机文件 + 无标记叙事）。
    只判**绝对路径**捕获（相对路径属仓内事实，归 files()/g19 系）。
    正则口径与参照 g20 对齐（ABS_PATH / POSITIVE / NEGATIVE）。
    """
    import re as _re
    from pathlib import Path as _P
    from .astnodes import Regex as _R
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) < 2 or not isinstance(a.args[0], Call) or \
            not all(isinstance(a.args[i], _R) for i in range(1, len(a.args))):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "capture_exists 需要 (抽取, /捕获正则/, /否定标记/, /肯定标记/)——标记正则 2-4 个",
                                         'capture_exists(files("docs/**/*.md"), /...(...).../, /已不存在/, /现已存在/)', ""))
    line_rx = _re.compile(a.args[1].pattern)
    neg_rx = _re.compile(a.args[2].pattern) if len(a.args) >= 3 and isinstance(a.args[2], _R) else None
    pos_rx = _re.compile(a.args[3].pattern) if len(a.args) >= 4 and isinstance(a.args[3], _R) else None
    findings: list[Diagnostic] = []
    matched = 0
    for f in scope_files:
        text = repo.read(f)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            m = line_rx.search(line)
            if not m:
                continue
            raw = m.group(1)
            target = raw.rstrip("`.,;:)]}'\"、）。】")
            if not target or len(target) < 4 or not _P(target).is_absolute():
                continue
            neg = bool(neg_rx and neg_rx.search(line))
            pos = bool(pos_rx and pos_rx.search(line))
            if not neg and not pos:
                continue   # 无极性标记 = 叙事/清单行，不是承诺（对齐参照 g20）
            matched += 1
            p = _P(target)
            if not p.is_absolute():
                p = Path(repo.root) / target   # 相对捕获按仓根解析（仓内事实）；绝对捕获按本机（机器事实）
            exists = p.exists()
            if neg and exists:
                findings.append(Diagnostic("F-PATH-CONTRADICTS", f, lineno, 1,
                                           "声称不存在但实际存在", expected="不存在", found=target))
            elif pos and not exists:
                findings.append(Diagnostic("F-PATH-MISSING", f, lineno, 1,
                                           "机器事实要求的路径在本机不存在", expected="存在", found=target))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(scope_files), findings=findings,
                      matched=matched, extracted=matched)


def _header_scope(text: str) -> tuple[list[tuple[int, str]], str]:
    """取「最新时点块」的 (行号, 行) 列表 + 时点串——镜像参照 g20_facts.header_scope。

    为什么必须有这一层：分区文件里「本机」满地都是（标题、历史叙述），不按时点块
    收敛会把整篇历史卷进来，误报成灾（REC-042 的极性门控是同一类教训）。参照只判
    带最新 `> **时点**` 的块，更早的是历史、判它等于逼人改历史。

    - 无时点标记：取第一个 `## ` 之前的行（对无结构的小样例 = 全文）。
    - 有标记：取日期最新的那些块（同一天多块都留），每块到下一个时点标记或 `## `。
    """
    import re as _re
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.startswith(">") and "**时点**" in ln]
    if not starts:
        end = next((i for i, ln in enumerate(lines) if ln.startswith("## ")), len(lines))
        return [(i + 1, ln) for i, ln in enumerate(lines[:end])], ""
    blocks: list[tuple[tuple[int, ...], int, int, str]] = []
    for idx, start in enumerate(starts):
        stop = starts[idx + 1] if idx + 1 < len(starts) else len(lines)
        for j in range(start + 1, stop):
            if lines[j].startswith("## "):
                stop = j
                break
        chunk = "\n".join(lines[start:stop])
        found = _re.search(r"20\d\d[-/年]\d{1,2}[-/月]\d{1,2}", chunk)
        key = tuple(int(x) for x in _re.findall(r"\d+", found.group(0))[:3]) if found else (0, 0, 0)
        blocks.append((key, start, stop, found.group(0) if found else ""))
    newest = max(b[0] for b in blocks)
    out: list[tuple[int, str]] = []
    stamp = ""
    for key, start, stop, found in blocks:
        if key == newest:
            out.extend((i + 1, ln) for i, ln in enumerate(lines[start:stop], start))
            stamp = found
    return out, stamp


def _self_identity(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """g20 的 SELF-IDENTITY 半边：本机行须带机器名（anchor）+ 本机文件的本机行路径须在本机存在（ownership）。

    `self_identity(files(...), /self-ref/, /机器名模式/, /绝对路径捕获/)`。

    两半严格镜像参照 g20_facts.check_self_identity：
      * **anchor**：行命中 `/self-ref/`（本机/这台机/该机）时，同行须有机器名
        —— 通用模式 `/机器名模式/` 命中，**或**含注入的 `repo.hostname`（大小写不敏感）。
        每个分区文件都以「本机」自称，裸「本机」不指明是哪台机（机器分区索引 §0 规则 3）。
        注入的 hostname 也认作锚点，是为了让正则没覆盖到的机器名（如 MacBook-Pro）
        不误报——这是「显式 input 参与判定」而非「引擎硬编码机器名」。
      * **ownership**：**仅当文件 stem（小写）== 注入的 hostname** 时，本机行捕获的
        绝对路径须在本机存在。他机文件在本机不判——拿本机磁盘判他机路径是「拿错盘」。
        `repo.hostname` 为空 = 未注入 → ownership 半边整体跳过（保守：不拿错盘）。

    判定域与参照 collect_machine_docs 对齐：只认顶层 `<机器名>.md` 与
    `<机器名>/<机器名>.md`（子目录 md 的 stem 须等于父目录名）；README/附属/
    月账等不是分区文件，一概不判。他机文件 exempt（参照：各机自验）。
    host 为空 = 无可判定对象，落 SKIP 而非 PASS（「没量到」不等于「没问题」）。
    """
    import re as _re
    from .astnodes import Regex as _R
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 4 or not isinstance(a.args[0], Call) or \
            not all(isinstance(a.args[i], _R) for i in range(1, 4)):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "self_identity 需要 (抽取, /本机正则/, /机器名正则/, /路径捕获正则/)",
                                         'self_identity(files("docs/事实源/机器/**/*.md"), /本机/, /DESKTOP-[A-Za-z0-9]+|SIWPAN/, /[A-Za-z]:[\\\\\\/][^`\\s]*/)', ""))
    self_rx = _re.compile(a.args[1].pattern)
    mach_rx = _re.compile(a.args[2].pattern, _re.IGNORECASE)
    path_rx = _re.compile(a.args[3].pattern)
    host = (repo.hostname or "").strip().lower()
    findings: list[Diagnostic] = []
    matched = 0
    # 判定域收敛（镜像参照 collect_machine_docs）：顶层 <机器名>.md 或
    # <机器名>/<机器名>.md；只判 stem == 注入 hostname 的本机文件，他机 exempt。
    if not host:
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note="未注入 hostname（--hostname / selftest 用例字段）——无可判定对象")
    prefix = "docs/事实源/机器/"
    own_files: list[str] = []
    for f in scope_files:
        rel = f[len(prefix):] if f.startswith(prefix) else f
        parts = rel.split("/")
        stem = Path(parts[-1]).stem.lower()
        if stem != host:
            continue  # README / 月账 / 附属 / 他机分区 —— 非本机主文档，exempt
        if len(parts) == 1:
            own_files.append(f)          # 顶层 <机器名>.md
        elif len(parts) == 2 and parts[0].lower() == stem:
            own_files.append(f)          # <机器名>/<机器名>.md
        # 更深层级（月账/附属/…）与 README 等均非主文档，跳过
    if not own_files:
        return RuleResult(rule.rule_id, Verdict.SKIP, len(scope_files),
                          note=f"注入 hostname={host} 在机器事实目录下无同名分区文件——无可判定对象")
    for f in own_files:
        text = repo.read(f)
        if text is None:
            continue
        is_own = True
        scoped, _stamp = _header_scope(text)
        for lineno, line in scoped:
            if not self_rx.search(line):
                continue
            matched += 1
            # anchor：同行须有机器名（通用模式 或 注入的 hostname）
            if not mach_rx.search(line) and not (host and host in line.lower()):
                findings.append(Diagnostic("F-SELF-ANCHOR", f, lineno, 1,
                                           "本机自述未标明机器名 —— 各机分区文件都以「本机」自称，"
                                           "裸「本机」无法判定指哪台机器（见 机器分区索引.md §0）",
                                           expected="同行机器名", found=line.strip()[:60]))
            # ownership：仅本机文件，本机行的绝对路径须在本机存在
            if is_own:
                for raw in path_rx.findall(line):
                    target = raw.rstrip("`.,;:)]}'\"、）。】")
                    if len(target) < 4:
                        continue
                    if not Path(target).exists():
                        findings.append(Diagnostic("F-SELF-OWNERSHIP", f, lineno, 1,
                                                   f"本机自述引用了本机不存在的路径：{target}"
                                                   f"（该文件属于 {host}；他机路径不得写成本机事实）",
                                                   expected="存在", found=target))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(scope_files), findings=findings,
                      matched=matched, extracted=matched)


def _ledger_ownership(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """月账归属（铁律 6 的月账版）：谁写的账，只能出现谁自己的签名。

    政策早已写下（机器分区索引.md「月账与交接的归属」，2026-11-25）：
    - 各机月账 `docs/事实源/机器/<机>/月账/` —— 各机只写自己那份；
    - 共持月账 `docs/记录/记忆/*.md` —— 冻结，不再追加各机过程记录。

    在此之前这是纯散文，靠自觉。自觉的实测结果：各机月账 16 行他机签名、
    共持月账冻结后仍有提交。**政策不机械化 = 没有政策**。

    用法：ledger_ownership(/签名正则/, "冻结日期 YYYY-MM-DD")
      - 签名正则命中形如 @`SIWPAN` / @DESKTOP-xxx 的行；
      - 机器名单从**路径本身**推导（`机器/<机>/月账/`），规则里不硬编码机器名——
        加一台新机器不该要改判据；
      - 冻结文件（`docs/记录/记忆/**`）：git log 显示冻结日之后有提交、
        且文件当前仍含签名行 → F-LEDGER-FROZEN（按文件一条，不逐行）。
    """
    import re as _re
    from .astnodes import Regex as _R, Str as _S
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    # 形如 ledger_ownership(files(<scope>), /签名正则/, "冻结日期")——
    # 与 self_identity 同形：第一参是抽取调用（校验形状，实际用 scope_files）。
    if len(a.args) != 3 or not isinstance(a.args[0], Call)             or not isinstance(a.args[1], _R) or not isinstance(a.args[2], _S):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "ledger_ownership 需要 (files(...), 签名正则, 冻结日期)",
                                         'ledger_ownership(files("docs/事实源/机器/*/月账/**"), /签名/, "2026-11-25")', ""))
    sig_rx = _re.compile(a.args[1].pattern)
    freeze_day = a.args[2].value

    # 机器名单：从 scope 路径推导，不硬编码
    machines: set[str] = set()
    for f in scope_files:
        m = _re.search(r"机器/([^/]+)/月账/", f)
        if m:
            machines.add(m.group(1))

    findings: list[Diagnostic] = []
    matched = 0
    frozen_checked = 0
    for f in scope_files:
        own_m = _re.search(r"机器/([^/]+)/月账/", f)
        text = repo.read(f)
        if text is None:
            continue
        if own_m:
            owner = own_m.group(1)
            others = machines - {owner}
            for lineno, line in enumerate(text.splitlines(), start=1):
                hits = [name for name in others
                        if re.search(r"@[`']?" + re.escape(name) + r"\b", line)]
                if hits or (sig_rx.search(line) and any(n in line for n in others)):
                    matched += 1
                    findings.append(Diagnostic(
                        "F-LEDGER-CROSS", f, lineno, 1,
                        f"{owner} 的月账里出现他机签名：{','.join(hits)}",
                        expected=f"只含 {owner} 自己的账；他机内容用指针（§卷+节）引用",
                        found=line.strip()[:70]))
        elif f.replace("\\", "/").startswith("docs/记录/记忆/"):
            # 共持月账：冻结日之后有提交且仍含签名 → 冻结失效（按文件一条）
            frozen_checked += 1
            if not any(sig_rx.search(line) for line in text.splitlines()):
                continue
            try:
                log = subprocess.run(
                    ["git", "log", f"--since={freeze_day}T00:00:00", "--format=%h %ad",
                     "--date=short", "--", f], cwd=repo.root,
                    capture_output=True, text=True, timeout=15)
                commits = [l for l in log.stdout.splitlines() if l.strip()]
            except Exception:                          # noqa: BLE001
                commits = ["<git 不可用，按当前文件含签名推定>"]
            if commits:
                findings.append(Diagnostic(
                    "F-LEDGER-FROZEN", f, 1, 1,
                    f"共持月账在冻结日 {freeze_day} 之后仍有 {len(commits)} 次提交"
                    f"（首笔 {commits[0]}），且文件仍含机器签名行",
                    expected="冻结后零追加；各机过程记录落本机月账",
                    found=f"commits={len(commits)}"))

    if not scope_files:
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note="scope 命中 0（本仓没有月账目录）——本判据不适用")
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(scope_files), findings=findings,
                      matched=matched, extracted=matched)


def _snapshot_coverage(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """快照覆盖率：每台有机器事实的机器，都必须有**新鲜**的扫描快照。

    这是「registry 整批丢失能否自动重建」的判据化——重建的原料是快照，
    没有快照的机器（2026-11-28 实测：三机里两台没有）在事故发生时只能干看着；
    过期快照更危险：用它重建会把已退役的仓当现行恢复（0.93 写回器在
    11-13 的旧快照上实测 69/83 对不上号）。

    用法：snapshot_coverage(files("facts/machine/*.json"), 7)
      - roster 从机器事实 JSON 的 stem 推导（与 g20 同构，不硬编码机器名）；
      - 每机检查 facts/machine/<机>/scan-snapshot.json：
        缺失 → F-SNAPSHOT-MISSING；generated_at 距今 > max_age 天 → F-SNAPSHOT-STALE。
    """
    import datetime as _dt
    import re as _re
    from .astnodes import Int as _I
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 2 or not isinstance(a.args[0], Call) or not isinstance(a.args[1], _I):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "snapshot_coverage 需要 (files(...), 最大天数)",
                                         'snapshot_coverage(files("facts/machine/*.json"), 7)', ""))
    max_age = a.args[1].value

    machines = sorted({Path(f).stem.lower() for f in scope_files})
    if not machines:
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note="scope 命中 0（本仓没有机器事实目录）——本判据不适用")

    now = _dt.datetime.now(_dt.timezone.utc)
    findings: list[Diagnostic] = []
    for m in machines:
        # 一律走 repo.read：虚拟仓（conformance 夹具）与真实盘同一套判定。
        # 此前用 Path.is_file() 判真实盘，夹具里「文件明明写了」却被判缺失——
        # 判定面分叉是老教训（ledger 夹具 KQABATS 同款）。
        rel = f"facts/machine/{m}/scan-snapshot.json"
        text = repo.read(rel)
        if text is None:
            findings.append(Diagnostic(
                "F-SNAPSHOT-MISSING", rel, 1, 1,
                f"{m} 没有扫描快照——registry 整批丢失时该机无法参与重建",
                expected="每机定期 discover_repos --snapshot", found="缺失"))
            continue
        try:
            import json as _json
            generated = str((_json.loads(text).get("generated_at") or ""))
            gen = _dt.datetime.fromisoformat(generated.replace("Z", "+00:00"))
        except Exception:                          # noqa: BLE001
            findings.append(Diagnostic(
                "F-SNAPSHOT-STALE", rel, 1, 1,
                "generated_at 缺失或不可解析——快照新鲜度无从判定，等同过期",
                expected=f"generated_at 在 {max_age} 天内", found="不可解析"))
            continue
        age_days = (now - gen).total_seconds() / 86400
        if age_days > max_age:
            findings.append(Diagnostic(
                "F-SNAPSHOT-STALE", f"facts/machine/{m}/scan-snapshot.json", 1, 1,
                f"快照已 {age_days:.0f} 天未更新（> {max_age}）——重建会以旧貌覆盖现状",
                expected=f"≤ {max_age} 天", found=f"generated_at={generated}"))

    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(scope_files), findings=findings,
                      matched=len(machines), extracted=len(machines))


def _deletion_evidence(rule: Rule, repo: Repo) -> RuleResult:
    """条件蕴含（g08）：提交里有删除 ⇒ message 必须带「功能面 × 接任者」证据。

    这是参照 g08_deletion_evidence.has_evidence 的 DSL 化：

    ```
    deletion_evidence(/功能面|capability surface|surface:/,
                      /接任者|successor|接任/,
                      2,                       # 表格行最少行数（表头 + 分隔 + ≥1 数据行）
                      /gov-deletion: allow/)   # 显式豁免注解（git trailer）
    ```

    四个参数全是显式输入——标记词、阈值、豁免词都由规则声明，判据本身不藏口径
    （Conventional Commits 教训：footer 是 git trailer，机器可读；改口径要改规则，不是改引擎）。

    - `repo.deletions is None`（未注入 / 非 git 仓）→ SKIP：判不了不等于没违规。
    - 注入了但列表空（无删除提交）→ PASS，scanned=0（参照：无删除 commit 自动 exempt）。
    - 每条删除提交：命中 allow 注解 → 豁免；兼具两标记 + 表格行数达标 → 通过；否则出码。
    """
    from .astnodes import Int as _I
    from .astnodes import Regex as _R

    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if repo.deletions is None:
        return RuleResult(rule.rule_id, Verdict.SKIP, 0,
                          note="删除事件未注入（非 git 仓或未采集）；判不了不等于没违规")
    if len(a.args) != 4 or not all(isinstance(x, (_R, _I)) for x in a.args):
        raise DiagnosticError(Diagnostic(
            "E-TYPE-ASSERT", "<rule>", rule.line, 1,
            "deletion_evidence 需要 (/功能面/, /接任者/, 最少表格行, /豁免注解/)",
            "Regex, Regex, Int, Regex", str(len(a.args))))
    surface, successor, min_rows, allow = a.args
    if not isinstance(surface, _R) or not isinstance(successor, _R) or not isinstance(allow, _R):
        raise DiagnosticError(Diagnostic(
            "E-TYPE-ASSERT", "<rule>", rule.line, 1,
            "deletion_evidence 的第 1/2/4 参必须是正则", "Regex, Regex, Int, Regex", "类型不符"))
    assert isinstance(min_rows, _I)
    try:
        sx = re.compile(surface.pattern)
        nx = re.compile(successor.pattern)
        ax = re.compile(allow.pattern)
    except re.error as e:
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         f"deletion_evidence 正则非法：{e}", "合法正则", ""))

    row_rx = re.compile(r"^\s*\|.*\|\s*$")
    findings: list[Diagnostic] = []
    exempted: Counter = Counter()
    matched = 0
    for ev in repo.deletions:
        rev = str(ev.get("rev", "?"))
        paths = ev.get("paths") or []
        msg = str(ev.get("message") or "")
        if ax.search(msg):
            exempted["gov-deletion: allow"] += 1
            continue
        surface_hit = bool(sx.search(msg))
        successor_hit = bool(nx.search(msg))
        rows = sum(1 for line in msg.splitlines() if row_rx.match(line))
        if surface_hit and successor_hit and rows >= min_rows.value:
            matched += 1
            continue
        missing = []
        if not surface_hit:
            missing.append("功能面")
        if not successor_hit:
            missing.append("接任者")
        if rows < min_rows.value:
            missing.append(f"功能面×接任者表格行 {rows}<{min_rows.value}")
        findings.append(Diagnostic(
            "F-DELETION-NO-EVIDENCE", rev, 1, 1,
            f"提交删除 {len(paths)} 个文件却未给出删除留证（缺：{'、'.join(missing)}）；"
            f"首个删除：{paths[0] if paths else '?'}",
            expected="功能面×接任者表格或显式豁免注解", found=msg.strip()[:200]))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(repo.deletions), findings=findings,
                      matched=matched, exempted=exempted)


def _capture_count(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """逐捕获求值（g20 的可判子集 COUNT）：行捕获「目录 + 声称条数」→ 实数条目必须相等。

    `capture_count(files(...), /<捕获目录的正则>/, /<捕获条数的正则>/, "dirs")`——
    第四参数可选计数口径："dirs" 只数子目录（缺省），"all" 数全部条目。
    目录不存在/不是目录的行跳过（那是 capture_exists 的管辖区）。
    """
    import re as _re
    from pathlib import Path as _P
    from .astnodes import Regex as _R, Str as _S
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) < 3 or not isinstance(a.args[0], Call) or \
            not isinstance(a.args[1], _R) or not isinstance(a.args[2], _R) or \
            (len(a.args) >= 4 and not isinstance(a.args[3], _S)):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "capture_count 需要 (抽取, /目录捕获/, /条数捕获/, 口径可选)",
                                         'capture_count(files("docs/**/*.md"), /...(...).../, /**(\\d+)**\\s*个目录/, "dirs")', ""))
    mode = a.args[3].value if len(a.args) >= 4 else "dirs"
    if mode not in ("dirs", "all"):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "capture_count 口径只支持 dirs / all", mode, ""))
    dir_rx = _re.compile(a.args[1].pattern)
    cnt_rx = _re.compile(a.args[2].pattern)
    findings: list[Diagnostic] = []
    matched = 0
    for f in scope_files:
        text = repo.read(f)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            m_dir = dir_rx.search(line)
            m_cnt = cnt_rx.search(line)
            if not m_dir or not m_cnt:
                continue
            target = m_dir.group(1).rstrip("`.,;:)]}'\"、）。】")
            d = _P(target)
            if len(target) < 4:
                continue
            if not d.is_absolute():
                d = Path(repo.root) / target   # 相对捕获按仓根解析，同 capture_exists
            if not d.is_dir():
                continue
            try:
                claimed = int(m_cnt.group(1))
            except (ValueError, IndexError):
                continue
            try:
                entries = list(d.iterdir())
            except OSError:
                continue
            actual = sum(1 for e in entries if e.is_dir()) if mode == "dirs" else len(entries)
            matched += 1
            if actual != claimed:
                findings.append(Diagnostic("F-CAPTURE-COUNT", f, lineno, 1,
                                           f"声称 {claimed}（口径 {mode}），实际 {actual}",
                                           expected=str(claimed), found=str(d)))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(scope_files), findings=findings,
                      matched=matched, extracted=matched)


def _command(rule: Rule, repo: Repo, allow_exec: bool) -> RuleResult:
    """跑一条命令，按退出码判定。默认不执行，除非显式放行。"""
    from .astnodes import Int as _I
    from .proc import run_command
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if not a.args or not isinstance(a.args[0], Str):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "命令断言需要命令字符串", 'command_ok("cmd")', ""))
    cmd = a.args[0].value
    timeout = a.args[1].value if len(a.args) > 1 and isinstance(a.args[1], _I) else 30

    if not allow_exec:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0,
                          note="命令未执行：需要 --allow-exec 或 GOVRULE_ALLOW_EXEC=1")

    res = run_command(cmd, repo.root, timeout)
    if res.refused:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0,
                          note="命令被拒（安全策略）：" + res.refused)
    if not res.launched:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=res.note)

    if a.name == "command_ok":
        ok = res.code == 0
        code = "F-CMD-FAILED"
        msg = "命令未通过"
        expected = "exit 0"
    else:
        ok = res.code != 0
        code = "F-CMD-SILENT"
        msg = "命令本该报错却成功了"
        expected = "exit != 0"

    if res.digest:
        msg = f"{msg}（输出 {res.size} 字节 sha256={res.digest[:12]}）"
    findings = [] if ok else [Diagnostic(code, cmd, 1, 1, msg,
                                         expected=expected, found=f"exit {res.code}：{res.output[:300]}")]
    verdict = Verdict.PASS if ok else Verdict.FAIL
    return RuleResult(rule.rule_id, verdict, 1, findings=findings, matched=1)


def _python(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """对 scope 内的 .py 做单文件检查。零文件 → UNKNOWN（零对象不等于零问题）。"""
    from .pyast import resolvable, scan
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    files = [f for f in scope_files if f.endswith(".py")]
    if not files:
        return _empty_scope_verdict(rule, repo, "scope 内没有 .py 文件")

    findings: list[Diagnostic] = []
    # 曝光量的单位必须与命中的单位一致：导入判据按**导入条数**算分母，
    # 否则会出现「命中率 263%」这种自相矛盾的数字（按文件算分母时实测如此）。
    examined = 0
    skipped_binary = 0
    unjudged = 0
    for rel in files:
        raw = repo.read_bytes(rel)          # 必须是 bytes：编码声明只有交给 ast 才生效
        if raw is None:
            # 二进制嗅探跳过 ≠ 判定通过。一个 .py 里全是 NUL 字节本来就判不了，
            # 静默 continue 会让规则在「一个文件都没看」的情况下报 pass（实测如此）。
            skipped_binary += 1
            continue
        rep = scan(raw, rel)
        examined += len(rep.imports) if a.name != "python_ok" else len(raw.splitlines())
        if rep.syntax_error:
            code = "F-PY-ENCODING" if rep.encoding_error else "F-PY-SYNTAX"
            findings.append(Diagnostic(code, rel, rep.line, 1,
                                       "编码声明无法识别" if rep.encoding_error else "语法错误",
                                       expected="可解析的 Python", found=rep.syntax_error))
            continue
        if a.name == "python_ok":
            for line, msg in rep.warnings:
                findings.append(Diagnostic("F-PY-WARN", rel, line, 1,
                                           "SyntaxWarning", expected="无告警", found=msg,
                                           severity="warning"))
        else:
            for line, mod in rep.imports:
                state = resolvable(mod, repo.root)
                if state is False:
                    findings.append(Diagnostic("F-PY-IMPORT", rel, line, 1,
                                               "导入无法解析", expected="标准库或仓内模块", found=mod))
                elif state is None:
                    unjudged += 1

    blocking = [f for f in findings if f.severity == "error"]
    warned = [f for f in findings if f.severity != "error"]
    if blocking:
        verdict = Verdict.FAIL
    elif (skipped_binary or unjudged) and not findings:
        # 有文件/导入判不了，又没有别的发现：这是 unknown，不是 pass。
        # 只跳过不表态，等于把「判不了」写成「没问题」——本仓最常见的空真形态。
        verdict = Verdict.UNKNOWN
    else:
        verdict = Verdict.PASS
    note_parts = []
    if skipped_binary:
        note_parts.append(f"{skipped_binary} 个文件因二进制内容跳过判定")
    if unjudged:
        note_parts.append(f"{unjudged} 个第三方导入无法判断（不在本机环境）")
    note = "；".join(note_parts)
    return RuleResult(rule.rule_id, verdict, len(files), findings=blocking,
                      warned=warned, matched=len(findings),
                      extracted=examined or len(files), note=note)


def _yaml_ok(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """scope 内每份 YAML 都必须能被子集解析器读懂。

    为什么「读不懂」要判红而不是降级：读错一份台账会给出**确定但错误**的结论，
    比判 UNKNOWN 危险得多。
    """
    from .yamlite import YamlError, parse_all
    files = [f for f in scope_files if f.endswith((".yaml", ".yml"))]
    if not files:
        return _empty_scope_verdict(rule, repo, "scope 内没有 YAML 文件")
    findings: list[Diagnostic] = []
    # 曝光量的单位必须与命中的单位一致：导入判据按**导入条数**算分母，
    # 否则会出现「命中率 263%」这种自相矛盾的数字（按文件算分母时实测如此）。
    examined = 0
    for rel in files:
        text = repo.read(rel)
        if text is None:
            findings.append(Diagnostic("F-YAML-BAD", rel, 1, 1,
                                       "文件无法按 UTF-8 解码（或为二进制）",
                                       expected="UTF-8 文本", found="解码失败"))
            continue
        try:
            parse_all(text)
        except YamlError as e:
            findings.append(Diagnostic("F-YAML-BAD", rel, e.line, 1,
                                       "台账无法解析", expected="本解析器支持的子集", found=e.message))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(files), findings=findings, matched=len(findings))


DATE_RE = None


def _parse_date(text: str):
    import re as _re
    global DATE_RE
    if DATE_RE is None:
        DATE_RE = _re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
    m = DATE_RE.match((text or "").strip())
    if not m:
        return None
    import datetime as _dt
    try:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _expiry_ok(rule: Rule, repo: Repo) -> RuleResult:
    """台账的日期列必须不早于今天。到期日当天仍算有效（业界常见口径，详见 YAML 调研笔记）。"""
    import csv as _csv
    import datetime as _dt
    import io as _io
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 2 or not isinstance(a.args[0], Str) or not isinstance(a.args[1], Str):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "expiry_ok 需要 (路径, 列名)", 'expiry_ok("ledger.csv", "expires")', ""))
    rel, column = a.args[0].value, a.args[1].value
    text = repo.read(rel)
    if text is None:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=f"读不到 {rel}")

    rows = list(_csv.DictReader(_io.StringIO(text)))
    if not rows:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=f"{rel} 没有数据行")
    today = _dt.date.today()
    findings: list[Diagnostic] = []
    for idx, row in enumerate(rows, start=2):   # 1 是表头
        raw = (row.get(column) or "").strip()
        if not raw:
            continue                                  # 空值 = 无期限
        d = _parse_date(raw)
        if d is None:
            findings.append(Diagnostic("F-BAD-DATE", rel, idx, 1,
                                       f"列 {column} 无法解析为日期", expected="YYYY-MM-DD", found=raw))
        elif d < today:
            findings.append(Diagnostic("F-EXPIRED", rel, idx, 1,
                                       f"条目已过期（{d}）", expected=f">= {today}", found=raw))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(rows), findings=findings, matched=len(rows))


def _ledger_rows(repo: Repo, rel: str, seq_key: str):
    """读台账：顶层映射 → 指定序列 → 每项是映射。返回 (rows, error)。"""
    from .yamlite import YamlError, parse_all
    text = repo.read(rel)
    if text is None:
        return None, f"读不到 {rel}"
    try:
        docs = parse_all(text)
    except YamlError as e:
        return None, f"{rel} 无法解析：{e.message}（line {e.line}）"
    if not docs:
        return None, f"{rel} 是空文档"
    data = docs[0].data
    if not isinstance(data, dict) or seq_key not in data:
        return None, f"{rel} 缺少顶层序列 {seq_key}"
    rows = data[seq_key]
    if not isinstance(rows, list):
        return None, f"{rel} 的 {seq_key} 不是序列"
    return rows, ""


def _ledger(rule: Rule, repo: Repo) -> RuleResult:
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 3 or not all(isinstance(x, Str) for x in a.args):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         f"{a.name} 需要三个字符串",
                                         'yaml_fields("f.yml", "exceptions", "id,kind,...")', ""))
    rel, seq_key, spec = a.args[0].value, a.args[1].value, a.args[2].value
    rows, err = _ledger_rows(repo, rel, seq_key)
    if rows is None:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=err)
    if not rows:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=f"{rel} 的 {seq_key} 为空")

    findings: list[Diagnostic] = []
    if a.name == "yaml_fields":
        required = [x.strip() for x in spec.split(",") if x.strip()]
        for idx, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                findings.append(Diagnostic("F-LEDGER-FIELD", rel, idx, 1,
                                           "条目不是映射", expected="键值映射", found=type(row).__name__))
                continue
            missing = [k for k in required if row.get(k) in (None, "")]
            if missing:
                label = row.get("id") or f"第 {idx} 条"
                findings.append(Diagnostic("F-LEDGER-FIELD", rel, idx, 1,
                                           f"{label} 缺必填字段", expected=",".join(required), found=",".join(missing)))
    else:
        import datetime as _dt
        today = _dt.date.today()
        for idx, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                continue
            if (row.get("status") or "").strip() == "closed":
                continue                       # 已关闭的不再计入燃尽
            raw = str(row.get(spec) or "").strip()
            d = _parse_date(raw)
            label = row.get("id") or f"第 {idx} 条"
            if d is None:
                findings.append(Diagnostic("F-BAD-DATE", rel, idx, 1,
                                           f"{label} 的 {spec} 缺失或无法解析",
                                           expected="YYYY-MM-DD", found=raw or "空"))
            elif d < today:
                findings.append(Diagnostic("F-EXPIRED", rel, idx, 1,
                                           f"{label} 已过期（{d}）", expected=f">= {today}", found=raw))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(rows), findings=findings, matched=len(rows))


def _yaml_expect(rule: Rule, repo: Repo) -> RuleResult:
    """按查询取值，并要求**每个**命中值都匹配正则。

    三条硬约定（见 docs/记录/2026-11-27-路径查询调研笔记.md）：
    - 查不到 → FAIL（前提不成立，多半是查询写错或台账改结构）；
    - 通配多值 → **全部**满足才算通过（all 语义）；
    - 值不是标量 → FAIL（把列表/映射当值比，说明查询少了一层）。
    """
    import re as _re
    from .astnodes import Regex as _R
    from .query import QueryError, select
    from .yamlite import YamlError, parse_all

    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 3 or not isinstance(a.args[0], Str) or not isinstance(a.args[1], Str)             or not isinstance(a.args[2], _R):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "yaml_expect 需要 (路径, 查询, /正则/)",
                                         'yaml_expect("f.yml", "a.b[0]", /re/)', ""))
    rel, expr, rx_lit = a.args[0].value, a.args[1].value, a.args[2].pattern
    text = repo.read(rel)
    if text is None:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=f"读不到 {rel}")
    try:
        docs = parse_all(text)
        if len(docs) != 1:
            return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0,
                              note=f"{rel} 有 {len(docs)} 个文档；查询只对单文档成立")
        hits = select(docs[0].data, expr)
    except (YamlError, QueryError, RecursionError) as e:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=f"{rel} 无法查询：{e}")

    if not hits:
        return RuleResult(rule.rule_id, Verdict.FAIL, 1,
                          findings=[Diagnostic("F-YAML-QUERY", rel, 1, 1,
                                               f"查询 {expr} 落空", expected="至少命中一个值", found="0 个")])

    rx = _re.compile(rx_lit)
    findings: list[Diagnostic] = []
    for idx, hit in enumerate(hits, start=1):
        if isinstance(hit, (dict, list)):
            findings.append(Diagnostic("F-YAML-QUERY", rel, 1, 1,
                                       f"查询 {expr} 的第 {idx} 个命中不是标量",
                                       expected="标量", found=type(hit).__name__))
        elif not rx.search(str(hit)):
            findings.append(Diagnostic("F-YAML-QUERY", rel, 1, 1,
                                       f"查询 {expr} 的第 {idx} 个取值不符",
                                       expected=rx_lit, found=str(hit)))
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(hits), findings=findings, matched=len(hits))


def _covers(rule: Rule, repo: Repo, scope_files: list[str]) -> RuleResult:
    """`covers(全集, 必须被覆盖的集合)`：后者每个元素都必须出现在前者里。

    为什么不是 bijection：登记表通常**多于**本地实存（有的仓没克隆、有的迁走了），
    真正要判的是「本地有的都必须登记」，单方向。
    """
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) < 2:
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "covers 至少需要两个集合参数",
                                         "covers(u1, u2, required)", str(len(a.args))))
    universe: list = []
    for arg in a.args[:-1]:
        universe.extend(items_from(arg, repo, scope_files))
    required = items_from(a.args[-1], repo, scope_files)
    if not required:
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note="没有待覆盖对象；判不了覆盖率")
    have = {i.text for i in universe}
    missing = [i for i in required if i.text not in have]
    findings = [Diagnostic("F-NOT-COVERED", i.path, i.line, i.col,
                           "实对象未在台账登记", expected="应出现在登记表中", found=i.text)
                for i in missing]
    verdict = Verdict.FAIL if findings else Verdict.PASS
    return RuleResult(rule.rule_id, verdict, len(required), findings=findings, matched=len(required))


def _same_block(rule: Rule, repo: Repo) -> RuleResult:
    """两份受管文本块必须逐行一致（去缩进后）。

    标记异常（缺失/重复/嵌套）判 FAIL —— 受管区界定不清时，「内容一致」无从谈起。
    """
    from .textblock import MarkerError, extract, first_diff, normalize
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) not in (2, 3) or not all(isinstance(x, Str) for x in a.args):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "same_block 需要 (源, 副本[, 标记名])",
                                         'same_block("a.yml", "b.yml")', str(len(a.args))))
    src, dst = a.args[0].value, a.args[1].value
    marker = a.args[2].value if len(a.args) == 3 else "GOVERNANCE"
    texts = {}
    for rel in (src, dst):
        t = repo.read(rel)
        if t is None:
            return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0, note=f"读不到 {rel}")
        texts[rel] = t
    try:
        left = normalize(extract(texts[src], marker))
        right = normalize(extract(texts[dst], marker))
    except MarkerError as e:
        return RuleResult(rule.rule_id, Verdict.FAIL, 1,
                          findings=[Diagnostic("F-BLOCK-MARKER", dst, 1, 1,
                                               f"标记异常：{e}", expected="唯一且闭合的 BEGIN/END",
                                               found=str(e))])
    idx, want, got = first_diff(left, right)
    if idx < 0:
        return RuleResult(rule.rule_id, Verdict.PASS, 2, matched=len(left))
    return RuleResult(rule.rule_id, Verdict.FAIL, 2,
                      findings=[Diagnostic("F-BLOCK-MISMATCH", dst, idx + 1, 1,
                                           f"受管块第 {idx + 1} 行与 {src} 不一致",
                                           expected=want[:120], found=got[:120])],
                      matched=len(left))


def _path_exists(rule: Rule, repo: Repo) -> RuleResult:
    """机器事实：给定绝对路径必须在本机存在。

    与 g01 方向相反：g01 判「源码里出现写死路径」，这里判「声明的机器事实是否真的成立」。
    只接受绝对路径——相对路径属于仓内事实，交给 `files()`。
    """
    from pathlib import Path as _P
    a = rule.assertion
    assert isinstance(a, StructuredAssert)
    if len(a.args) != 1 or not isinstance(a.args[0], Str):
        raise DiagnosticError(Diagnostic("E-TYPE-ASSERT", "<rule>", rule.line, 1,
                                         "path_exists 需要一个绝对路径字符串",
                                         'path_exists("<绝对路径>")', ""))
    raw = a.args[0].value
    p = _P(raw)
    if not p.is_absolute():
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 0,
                          note=f"{raw} 不是绝对路径；仓内事实请用 files()")
    import os as _os
    try:
        _os.stat(p)
        return RuleResult(rule.rule_id, Verdict.PASS, 1, matched=1)
    except FileNotFoundError:
        return RuleResult(rule.rule_id, Verdict.FAIL, 1,
                          findings=[Diagnostic("F-PATH-MISSING", raw, 1, 1,
                                               "声明的机器路径不存在",
                                               expected="目录或文件存在", found=raw)])
    except (PermissionError, OSError, ValueError) as e:
        # 官方文档明说 Path.exists() 的 False 混了「不存在/不可访问/非法名」三种情况，
        # 判据要能分开：不存在是缺陷，读不了是判不了。
        return RuleResult(rule.rule_id, Verdict.UNKNOWN, 1,
                          note=f"{raw} 无法判定：{type(e).__name__}")
