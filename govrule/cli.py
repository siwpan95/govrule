"""CLI：把规则集作用到一个仓，输出四值汇总与退出码。

退出码词汇（与 allin-governance 对齐，但把 Unknown 单列）：

    0  全部 Pass
    1  至少一条 Fail
    2  用法错误
    3  Incomplete —— 有 Unknown，或全部 Skip（「没量到」不等于「没问题」）

`3` 不给 `1` 是刻意的：如果「没量到」和「量到不合格」共用一个码，CI 日志里就再也
分不出「要修代码」还是「要修判据」。这正是报告 §5.1 说 Unknown 不能被吞掉的理由。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from . import baseline as bl_mod
from .shadow import VOID_CODES
from .selftest import SUBSTITUTIONS
from . import sarif as sarif_mod
from . import shadow as shadow_mod
from . import typeck as tc
from .diagnostics import Diagnostic, DiagnosticError
from .evaluator import RuleResult, evaluate
from .facts import Repo, collect_deletions
from .parser import parse
from .values import (EXIT_BLOCKING, EXIT_INCOMPLETE, EXIT_OK, EXIT_TOOL_ERROR,
                     Verdict, aggregate_verdicts)
from . import tnt as tnt_mod


def _require_rules(rules_dir: Path) -> None:
    """规则目录必须存在且非空 —— 否则「一条规则都没跑」会被读成「一切正常」。"""
    if not rules_dir.is_dir():
        raise DiagnosticError(Diagnostic("E-PARSE-CLAUSE", str(rules_dir), 1, 1,
                                         "规则目录不存在", expected="一个含 *.rule 的目录",
                                         found=str(rules_dir)))
    if not list(rules_dir.glob("*.rule")):
        raise DiagnosticError(Diagnostic("E-RULE-NOASSERT", str(rules_dir), 1, 1,
                                         "规则目录里没有 .rule 文件", expected="至少一条规则",
                                         found="0 条"))


def load_rules(rules_dir: Path) -> list:
    rules = []
    for p in sorted(rules_dir.glob("*.rule")):
        for r in parse(p.read_text(encoding="utf-8"), str(p)):
            r.source = str(p)
            rules.append(r)
    return rules


def _resolve_hostname(hostname: str | None) -> str:
    """g20 的显式 input：调用方传 -> 用它；没传 -> 本机 platform.node()。

    对齐 OPA 教训：策略不自己读环境，由调用方注入；CLI 缺省把「本机」解析成
    hostname 只是便利入口，判据本身只认 Repo.hostname 这个显式字段。
    """
    if hostname:
        return hostname.strip().lower()
    import platform as _plat
    return _plat.node().lower()


def run_rules(rules_dir: Path, root: Path, platform: str = "nt", allow_exec: bool = False,
              include_experimental: bool = False, hostname: str | None = None,
              revision: str = "HEAD", revision_range: str = "",
              read_log: list[str] | None = None) -> list[RuleResult]:
    rules = load_rules(rules_dir)
    if not include_experimental:
        rules = [r for r in rules if getattr(r, "status", "active") != "experimental"]
    # g08 的显式 input 懒采集：只有规则集真的含 deletion_evidence 时才起 git 子进程，
    # 默认路径零开销（g08 规则本身标 experimental）。
    deletions = None
    if any(getattr(getattr(r, "assertion", None), "name", None) == "deletion_evidence" for r in rules):
        deletions = collect_deletions(root, revision, revision_range)
    repo = Repo(root, hostname=_resolve_hostname(hostname), deletions=deletions,
                read_log=read_log if read_log is not None else [])
    domain_fn = _domain_scope_fn()
    return [evaluate(r, repo, platform, allow_exec, scope_files_fn=domain_fn) for r in rules]


def _allow_exec(args) -> bool:
    import os
    return bool(getattr(args, "allow_exec", False) or os.environ.get("GOVRULE_ALLOW_EXEC") == "1")


def _keys(results: list[RuleResult], granularity: dict[str, str] | None = None) -> set[tuple[str, str, int]]:
    """基线的键：规则|路径|行号。

    有意不用内容摘要：一次无害的格式化会让所有存量变成「新增」（baseline.py 里已记）。
    代价是「同一条问题整体上移几行」会被当成新增——这个缺陷已知且被接受。
    """
    gran = granularity or {}
    out: set[tuple[str, str, int]] = set()
    for r in results:
        # 文件级判据（granularity file）用 line=0 作占位：这类事实的「位置」是文件本身，
        # 记行号会让基线在顶部插一行后整体失效。
        line_of = (lambda f: 0) if gran.get(r.rule_id) == "file" else (lambda f: f.line)
        for f in (*r.findings, *r.warned):
            out.add((r.rule_id, f.path, line_of(f)))
    return out


def _granularity(rules_dir: Path) -> dict[str, str]:
    """规则 → 粒度。基线键要用：文件级事实不能带行号。"""
    return {r.rule_id: getattr(r, "granularity", "line") for r in load_rules(rules_dir)}


def aggregate(results: list[RuleResult]) -> tuple[Verdict, int]:
    """四值 → (verdict, 退出码)。**唯一**的合成入口，实现在 values 里。

    曾经 cli、sarif、shadow 各写一遍，同一批规则在两处得到过不同退出码（PASS+SKIP：0 vs 3）。
    """
    verdict, code, _reason = aggregate_verdicts([r.verdict for r in results])
    return verdict, code


def _ref_gate_of(rule: str, map_path: Path) -> str:
    """规则 → 参照门禁名。取自 reference-map.yml 的 ref 字段。"""
    from .yamlite import parse_all
    if not map_path.is_file():
        return ""
    try:
        data = parse_all(map_path.read_text(encoding="utf-8"))[0].data
    except Exception:                                  # noqa: BLE001
        return ""
    entry = (data.get("rules") or {}).get(rule) or {}
    ref = entry.get("ref")
    return "" if not ref or ref == "none" else str(ref)


def _run_reference_for_case(args, rule: str, root: Path) -> tuple[str, str]:
    """在同一份 fixture 上跑参照实现。返回 (退出码或 "-" , 说明)。

    退出码只作**观察值**记录：两份实现的码表不同（参照 3=ENV，我们 3=判不了），
    所以这里映射成可比语义再显示，避免直接把 3 当成「一致」。
    """
    import subprocess as sp

    template = getattr(args, "ref_cmd", "")
    if not template:
        return "-", ""
    gate = _ref_gate_of(rule, getattr(args, "ref_map", Path("evidence/reference-map.yml")))
    if not gate:
        return "-", "无参照门禁（映射表 ref 为空或 none）"
    cmd = template.replace("{gate}", gate)
    try:
        proc = sp.run(cmd, shell=True, cwd=str(root), capture_output=True, text=True,
                      timeout=getattr(args, "ref_timeout", 60))
    except sp.TimeoutExpired:
        return "timeout", "参照超时：未判定"
    code = proc.returncode
    if code in VOID_CODES:
        return str(code), f"{VOID_CODES[code]}（{code}）：参照没跑成，不是「无问题」"
    return str(code), "ok"


def _preflight_fixture(root: Path) -> tuple[bool, str]:
    """fixture 目录能否被公平判定：git 必须认**它自己**是仓库根。

    git 查仓库是从 cwd 逐级向上找 `.git` 的——fixture 若落在别的仓的子树里，
    父仓会把它吞掉，参照实现就会拿父仓当判定域（扫了别的仓，还给出「结果」）。
    这类污染最隐蔽：输出正常，结论无效。
    """
    import subprocess as sp

    top = sp.run(["git", "rev-parse", "--show-toplevel"], cwd=str(root),
                 capture_output=True, text=True)
    if top.returncode != 0:
        return False, "不是 git 仓：参照会 EXIT_ENV"
    toplevel = Path(top.stdout.strip()).resolve()
    if toplevel != root.resolve():
        return False, f"被父仓捕获：git 认定根是 {toplevel}，不是 fixture 自己"
    tracked = sp.run(["git", "ls-files"], cwd=str(root), capture_output=True, text=True)
    if not tracked.stdout.strip():
        return False, "没有跟踪文件：参照会拒绝判定空语料"
    return True, ""


def _cmd_conformance(args) -> int:
    """把一致性用例当作数据跑：同一批 fixture 分别喂给 DSL 与（可选）参照实现。

    用例里的期望值是**手写**的，不调用被测函数——这是它与单元测试的关键差别：
    单元测试常常拿被测代码当 oracle，一致性用例拿文件里的字面量当 oracle。
    """
    from .yamlite import parse_all

    suite = Path(args.suite)
    files = sorted(suite.rglob("*.yml")) + sorted(suite.rglob("*.yaml"))
    if not files:
        print(f"没有用例：{suite}", file=sys.stderr)
        return EXIT_TOOL_ERROR

    bad = 0
    rows = []
    for case_file in files:
        text = case_file.read_text(encoding="utf-8")
        try:
            data = parse_all(text)[0].data
        except Exception as e:                        # noqa: BLE001
            print(f"用例无法解析 {case_file}: {e}", file=sys.stderr)
            bad += 1
            continue
        case_id = str(data.get("id") or case_file.stem)
        rule = str(data.get("rule") or "")
        want_exit = int(data.get("expect_exit") or 0)
        want_reason = str(data.get("expect_reason") or "")
        want_findings = data.get("expect_findings") or []
        ref_expect = str(data.get("ref_expect") or "ignore")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for rel, content in (data.get("files") or {}).items():
                target = root / str(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                # 坏样本不写字面量：否则参照门禁（不认 conformance/ 排除）会把 fixture
                # 当成真违规，本仓就永远过不了自己的门禁。占位符只在建临时仓时展开。
                text = str(content)
                subs = {**SUBSTITUTIONS, "${DRIVE}": "Z",
                        "${TMPROOT}": str(root).replace("\\", "/")}
                for k, v in subs.items():
                    text = text.replace(k, v)
                target.write_text(text, encoding="utf-8")
            # 参照门禁要求 git work tree；不初始化的话它一律 EXIT_ENV(3)，
            # 于是「参照列」永远空白——比对看着有输出，其实什么都没比（实测 11/11 都是 3）。
            # 只 init 不够：参照要求「有被跟踪文件」，否则 EXIT_ENV 拒绝判定
            # （原话：lists no tracked files; refusing to judge an empty corpus）。
            for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
                __import__("subprocess").run(argv, cwd=str(root), capture_output=True)
            results = run_rules(args.rules, root, args.platform, False, True)
            results = [r for r in results if r.rule_id == rule] if rule else results
            verdict, code, reason = aggregate_verdicts([r.verdict for r in results])
            got = sorted((f.path, f.line) for r in results for f in r.findings)
            want = sorted((str(f["path"]), int(f.get("line") or 0)) for f in want_findings)
            ok = (code == want_exit and reason == want_reason and got == want)
            ref_exit, ref_note = _run_reference_for_case(args, rule, root)
            pre_ok, pre_note = _preflight_fixture(root)
            if not pre_ok and ref_exit != "-":
                ref_exit, ref_note = "-", pre_note
            # 跨实现关系在这里判定（不是在打印时）：统计与展示必须用同一个结果
            ref_same = None
            if ref_exit not in {"-", "timeout"}:
                ref_sem = {"0": "ok", "1": "blocking"}.get(ref_exit, "void")
                if ref_sem != "void":
                    ref_same = ref_sem == ("ok" if code == 0 else "blocking")
                    if ref_expect == "agree" and not ref_same:
                        ok = False
                    elif ref_expect == "differ" and ref_same:
                        ok = False

        # 与自身求与：上面的跨实现判定不能被这行覆盖（原先是直接赋值，把 ok 重置了）
        rows.append((case_id, rule, ok, code, reason, got, want, ref_exit, ref_note, ref_expect))

    ref_used = any(r[7] != "-" for r in rows)
    quiet = getattr(args, "json", False)
    for case_id, rule, ok, code, reason, got, want, ref_exit, ref_note, ref_expect in rows:
        if quiet:
            break
        mark = "ok  " if ok else "FAIL"
        tail = ""
        if ref_used:
            ref_sem = {"0": "ok", "1": "blocking"}.get(ref_exit, "void")
            same = ref_sem == ("ok" if code == 0 else "blocking") if ref_sem != "void" else True
            tail = f"  ref={ref_exit}" + ("" if same or ref_sem == "void" else "  ≠")
            if not ok and ref_expect != "ignore":
                tail += "  ← 与声明的跨实现关系不符"
        print(f"{mark} {case_id:<22} {rule:<18} exit={code} reason={reason}{tail}")
        if not ok:
            print(f"     期望 exit/reason: 见用例；findings 期望 {want}")
            print(f"     实得 findings: {got}")
        if ref_note and ref_note != "ok":
            print(f"     ref: {ref_note}")
    bad = sum(1 for r in rows if not r[2])
    if getattr(args, "json", False):
        import json as _json
        agreed = sum(1 for r in rows if r[9] == "agree")
        differed = sum(1 for r in rows if r[9] == "differ")
        print(_json.dumps({
            "definition_version": 1,
            "verdict": "pass" if not bad else "fail",
            "metrics": {
                "cases": {"label": "用例数", "value": len(rows),
                          "definition": "套件里的用例文件数"},
                "failures": {"label": "失败", "value": bad,
                             "definition": "与用例里手写期望不符的用例数"},
                "expect_agree": {"label": "声明应一致", "value": agreed,
                                 "definition": "ref_expect=agree 的用例数：跨实现必须给出同一结论"},
                "expect_differ": {"label": "声明有差异", "value": differed,
                                  "definition": "ref_expect=differ 的用例数：差异是设计如此，一致反而算失败"},
            },
        }, ensure_ascii=False, indent=2))
        return EXIT_OK if not bad else EXIT_BLOCKING

    print(f"== conformance | {len(rows)} 例 | 失败 {bad}"
          + ("（含参照列）" if ref_used else ""))
    return EXIT_OK if not bad else EXIT_BLOCKING


def _class_problems(rule_id: str, entry: dict) -> list[str]:
    """判据类别是**闭集**：covers/missing ⊆ ref_classes，两者不交且并起来等于全集。

    否则会出现「covers 含 links，note 却写着没有链接解析」这种自相矛盾——
    实测真发生过，人读三遍未必看得出，机器一眼就能。
    """
    out: list[str] = []
    classes = entry.get("ref_classes")
    if not classes:
        return out
    universe = set(classes)
    cov = set(entry.get("covers") or [])
    mis = set(entry.get("missing") or [])
    if not cov <= universe:
        out.append(f"{rule_id}: covers 含参照没有的类别 {sorted(cov - universe)}")
    if not mis <= universe:
        out.append(f"{rule_id}: missing 含参照没有的类别 {sorted(mis - universe)}")
    if cov & mis:
        out.append(f"{rule_id}: covers 与 missing 重叠 {sorted(cov & mis)}")
    # 只有在两类都合法时才谈「穷尽」：否则上面已报「含参照没有的类别」，
    # 再报一条「漏了 []」只会让人困惑（实测造错时就出现了这种空集提示）
    if cov <= universe and mis <= universe and cov | mis != universe:
        out.append(f"{rule_id}: 类别未穷尽，漏了 {sorted(universe - cov - mis)}")
    return out


def _cmd_map(args) -> int:
    """校验规则 ↔ 参照映射：每条规则都要有声明；阈值型判据必须与规则正文一致。

    这是**静态**校验：不等观测到分歧才发现阈值不一致。
    """
    from .parser import parse
    from .yamlite import YamlError, parse_all

    map_path = Path(args.map)
    rules_dir = Path(args.rules)
    if not map_path.is_file():
        print(f"{map_path}: 映射文件不存在", file=sys.stderr)
        return EXIT_TOOL_ERROR
    try:
        doc = parse_all(map_path.read_text(encoding="utf-8"))[0].data or {}
    except YamlError as e:
        print(f"{map_path}: 无法解析：{e}", file=sys.stderr)
        return EXIT_TOOL_ERROR
    declared = doc.get("rules") or {}
    if not isinstance(declared, dict) or not declared:
        print("映射表为空：零声明不算通过", file=sys.stderr)
        return EXIT_TOOL_ERROR

    problems: list[str] = []
    seen: set[str] = set()
    for f in sorted(rules_dir.glob("*.rule")):
        for r in parse(f.read_text(encoding="utf-8"), str(f)):
            seen.add(r.rule_id)
            entry = declared.get(r.rule_id)
            if entry is None:
                problems.append(f"{r.rule_id}: 没有可比性声明")
                continue
            if not isinstance(entry, dict):
                problems.append(f"{r.rule_id}: 声明不是映射")
                continue
            if "ref" not in entry:
                problems.append(f"{r.rule_id}: 缺少 ref（没有参照就写 none，不能省略）")
            if "comparable" not in entry:
                problems.append(f"{r.rule_id}: 缺少 comparable")
            if entry.get("comparable") == "partial" and not entry.get("covers"):
                problems.append(f"{r.rule_id}: comparable=partial 必须写 covers")
            problems.extend(_class_problems(r.rule_id, entry))
            th = entry.get("threshold")
            if isinstance(th, dict):
                raw = f.read_text(encoding="utf-8")
                if str(th.get("value")) not in raw:
                    problems.append(
                        f"{r.rule_id}: 声明阈值 {th.get('value')} 与规则正文不一致"
                        f"（阈值必须单点定义，不能两处各写一份）")

    for name, entry in declared.items():
        if "," in name:
            # 组合口径（两条规则合起来对一条参照门禁）：没有对应的规则文件，
            # 所以上面的循环永远碰不到它——单独校验一次，否则它写错了也没人发现。
            if isinstance(entry, dict):
                problems.extend(_class_problems(name, entry))
            continue
        if name not in seen:
            problems.append(f"{name}: 映射表里有，但规则集里没有（过期声明）")

    for p in problems:
        print("PROBLEM " + p)
    comparable = sum(1 for v in declared.values()
                     if isinstance(v, dict) and v.get("comparable") is True)
    print(f"== map | {len(seen)} 条规则 | 完全可比 {comparable} | 问题 {len(problems)}")
    return EXIT_OK if not problems else EXIT_TOOL_ERROR


def _assume_holds(name: str, root: Path) -> bool:
    """就地判断一条假设是否成立（只支持可机判的假设名）。

    不可机的假设返回 True —— 「无法证伪」比「一律判红」更有用：
    后者会逼人随便写个假设名蒙过去。
    """
    files = None
    def _files():
        nonlocal files
        if files is None:
            files = [f.lower() for f in Repo(root).files("**/*")]
        return files

    if name == "has_python_files":
        return any(f.endswith(".py") for f in _files())
    if name == "has_markdown":
        return any(f.endswith(".md") for f in _files())
    if name == "has_docs_dir":
        return (root / "docs").is_dir()
    if name == "has_git":
        return (root / ".git").exists()
    if name == "has_tnt_registry":
        # SPEC-003 §3：agent.registry-boundary 只对「声明了 tnt registry 的仓」适用
        # （当前即 agent）。其他仓没有这个文件 = 判据不适用（skip），不是违规。
        return (root / "tnt-registry.yml").is_file()
    return True


def _cmd_smoke(args) -> int:
    """异构语料冒烟：按假设选仓，报告每仓 verdict 与「扫到了多少」。

    为什么单独一条命令：同质语料上一切正常，正是假设失效的典型表现。
    这里要求每个仓都声明它覆盖哪条假设；没有 assumes 的仓不加——
    否则只是又跑了一遍同质语料。
    """
    from .yamlite import parse_all

    data = parse_all(Path(args.manifest).read_text(encoding="utf-8"))[0].data or {}
    cases = data.get("cases") or []
    if not cases:
        print(f"{args.manifest}: 没有用例", file=sys.stderr)
        return EXIT_TOOL_ERROR
    if not os.environ.get("GOVRULE_FLEET") and "${FLEET}" in Path(args.manifest).read_text(encoding="utf-8"):
        print("未设置 GOVRULE_FLEET：清单里的 ${FLEET} 无法展开", file=sys.stderr)
        return EXIT_TOOL_ERROR

    rows: list[tuple[str, str, str, int, int]] = []
    bad = 0
    for case in cases:
        root = Path(str(case.get("repo")).replace("${FLEET}", os.environ.get("GOVRULE_FLEET", "")))
        kind = str(case.get("kind") or "")
        assumes = case.get("assumes") or []
        refutes = case.get("refutes") or []
        if not assumes and not refutes:
            # 既不说它满足什么、也不说它违反什么——那只是又跑一遍同质语料
            rows.append((root.name, kind, "未声明假设", 0, 0))
            bad += 1
            continue
        if not (root / ".git").exists():
            rows.append((root.name, kind, "非 git 仓", 0, len(assumes)))
            bad += 1
            continue
        declared = set()
        for r in load_rules(args.rules):
            declared.update(getattr(r, "assumes", ()) or ())
        unknown_assumes = [a for a in assumes if isinstance(a, str) and a not in declared]
        if unknown_assumes:
            # 清单说「这个仓覆盖 X」，但没有任何规则声明过 X —— 两处各写各的
            rows.append((root.name, kind, f"未知假设 {unknown_assumes[0]}", 0, len(assumes)))
            bad += 1
            continue
        unmet = [a for a in assumes if isinstance(a, str) and not _assume_holds(a, root)]
        if unmet:
            rows.append((root.name, kind, f"假设不成立 {unmet[0]}", 0, len(assumes)))
            bad += 1
            continue
        # refutes：本仓**故意违反**这些假设。此时声明了该假设的规则必须给 SKIP，
        # 给 pass/unknown 都算失败——前者是空真，后者会让整次运行 exit 3。
        refutes = [a for a in refutes if isinstance(a, str)]
        violated = [a for a in refutes if _assume_holds(a, root)]
        if violated:
            rows.append((root.name, kind, f"本应违反却成立 {violated[0]}", 0, len(refutes)))
            bad += 1
            continue
        try:
            res = run_rules(args.rules, root, args.platform, False, True)
        except Exception as e:                      # noqa: BLE001
            rows.append((root.name, kind, f"崩溃：{type(e).__name__}", 0, len(assumes)))
            bad += 1
            continue
        wrong = []
        for rr in res:
            if any(a in (getattr(rr, "assumes", ()) or ()) for a in refutes) and rr.verdict is not Verdict.SKIP:
                wrong.append(f"{rr.rule_id}={rr.verdict.value}")
        if wrong:
            rows.append((root.name, kind, f"违反假设却未 SKIP：{wrong[0]}", 0, len(refutes)))
            bad += 1
            continue
        verdict, _code, _reason = aggregate_verdicts([r.verdict for r in res])
        scanned = sum(r.scanned for r in res)
        # smoke 判的是「机制是否成立」：能跑完、不崩溃、覆盖率非零、假设有声明。
        # 至于判出 fail——那是被检仓的问题，不是冒烟失败。
        note = verdict.value if scanned else "扫描为空"
        if not scanned:
            bad += 1
        rows.append((root.name, kind, note, scanned, len(assumes)))

    print(f"  {'仓':<24}{'类型':<12}{'判定':<12}{'扫描':>7}{'假设':>6}")
    for name, kind, note, scanned, n_assume in rows:
        print(f"  {name:<24}{kind:<12}{note:<12}{scanned:>7}{n_assume:>6}")
    print(f"== smoke | {len(rows)} 仓 | 异常 {bad}")
    return EXIT_OK if not bad else EXIT_BLOCKING


def _cmd_triage(args) -> int:
    """按分层给出「下一批该抽哪几条」，输出 YAML 骨架等人填 outcome。

    为什么要有这一步：`next_n: 29` 只是个数字，真要验证得有人一条条判定。
    把「抽哪几条」变成确定性的（按仓分层 + 等距取样），复核就不再是可选项，
    也不会每次都靠手感挑样本。
    """
    import subprocess as sp

    roots = sorted(p for p in Path(args.fleet).iterdir()
                   if (p / ".git").exists()) if args.fleet else [Path(args.root)]
    hits: dict[str, list] = {}
    for rp in roots:
        res = run_rules(args.rules, rp, args.platform, False, True)
        # 命中 = findings + warned（warn 规则的信号同样是候选样本——
        # 复核的是「判据发得对不对」，不是「severity 高不高」；2026-12-06）
        f = [x for r in res if r.rule_id == args.rule
             for x in list(r.findings) + list(r.warned)]
        if f:
            hits[rp.name] = f
    if not hits:
        print(f"{args.rule}: 没有任何命中，无需抽样", file=sys.stderr)
        return EXIT_OK

    total = sum(len(v) for v in hits.values())
    # 分层：单仓占 ≥50% 的独立成层（否则它会淹没其他仓）；
    # 其余按命中数降序，按比例分配，每层至少 2 条（1 条算不出区间）。
    strata = sorted(hits.items(), key=lambda kv: -len(kv[1]))
    budget = args.next_n
    picks: list[tuple[str, object]] = []
    for name, findings in strata:
        if budget <= 0:
            break
        share = max(2, round(args.next_n * len(findings) / total))
        take = min(share, len(findings), budget)
        step = max(1, len(findings) // take)
        picked = findings[::step][:take]
        picks.extend((name, f) for f in picked)
        budget -= len(picked)

    print(f"# {args.rule}: 命中 {total} 条（{len(hits)} 仓），本轮抽 {len(picks)} 条")
    print("# 填 outcome: FP / TP / unsure；填完把结论并入 evidence/triage/<rule>.yml")
    print("samples:")
    for name, f in picks:
        print(f"  - repo: {name}")
        print(f"    path: {f.path}")
        print(f"    line: {f.line}")
        print(f"    target: {str(f.found)[:80]}")
        print('    outcome: ""')
    return EXIT_OK


def _cmd_exposure(args) -> int:
    """跨仓汇总曝光量与命中率：零命中要有分母，「转正/退场」才有依据。"""
    import subprocess as sp

    roots = sorted(p for p in Path(args.fleet).iterdir()
                   if (p / ".git").exists() and p.name != "govrule")         if args.fleet else [Path(args.root)]
    per_rule: dict[str, dict] = {}
    status_of = {r.rule_id: getattr(r, "status", "active") for r in load_rules(args.rules)}
    # 超时与失败**不能静默丢弃**：「曝光 38」这种数必须让人看得出分母是否完整。
    dropped: list[tuple[str, str]] = []

    for root in roots:
        try:
            proc = sp.run(
                [sys.executable, "-m", "govrule", "run", "--rules", str(args.rules),
                 "--root", str(root), "--platform", args.platform, "--json"]
                + (["--include-experimental"] if args.include_experimental else []),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=getattr(args, "timeout", 120),
                # 子进程输出含中文。默认 text=True 按**本机 locale** 解码：
                # 英文 Windows（cp1252）上直接解析失败，被记成「输出无法解析」——
                # 实测 2026-11-29 GitHub windows-latest 的 9 条 exposure 用例全红。
                env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        except sp.TimeoutExpired:
            dropped.append((root.name, f"超时>{getattr(args, 'timeout', 120)}s"))
            continue
        except OSError as e:                       # noqa: PERF203
            dropped.append((root.name, type(e).__name__))
            continue
        if proc.returncode not in (0, 1):
            dropped.append((root.name, f"exit {proc.returncode}"))
            continue
        try:
            rows = json.loads(proc.stdout)["rules"]
        except (json.JSONDecodeError, KeyError):
            dropped.append((root.name, "输出无法解析"))
            continue

        for row in rows:
            slot = per_rule.setdefault(row["rule"], {"examined": 0, "hits": 0,
                                                     "repos": 0, "empty": 0})
            slot["examined"] += row.get("examined") or 0
            slot["hits"] += len(row.get("findings") or []) + len(row.get("warned") or [])
            slot["repos"] += 1
            if not row.get("examined"):
                slot["empty"] += 1

    used = len(roots) - len(dropped)
    head = (f"== exposure | 纳入 {used}/{len(roots)} 个仓 | {len(per_rule)} 条规则"
            + (f"  ⚠ 未纳入 {len(dropped)} 个" if dropped else ""))
    print(head)
    if dropped:
        print("   未纳入：" + "、".join(f"{n}({why})" for n, why in dropped))
        print("   注意：分子与分母都只覆盖已纳入的仓，结论不适用于整批")
    triage = {}
    tdir = Path(args.rules).parent / "evidence" / "triage"
    if tdir.is_dir():
        from .yamlite import parse_all as _pa
        for f in tdir.glob("*.yml"):
            try:
                d = _pa(f.read_text(encoding="utf-8"))[0].data or {}
            except Exception:                       # noqa: BLE001
                continue
            triage[str(d.get("rule") or "")] = str(d.get("decision") or "")
    print(f"  {'rule':<34}{'仓':>4}{'曝光':>10}{'命中':>6}{'命中率':>9}  复核  裁决  转正判据")
    for rule, slot in sorted(per_rule.items()):
        rate = (slot["hits"] / slot["examined"]) if slot["examined"] else 0.0
        # 复核标记：命中率不是误报率（本仓无标注），只能作为**抽样复核的触发线**。
        # 参考量级：Google 的实测口径是警告类误报 <10%、阻断类接近 0；Coverity 经验是 >30% 被忽略。
        flagged = "抽样" if rate > 0.10 else "    "
        decision = triage.get(rule, "")
        line = (f"  {rule:<34}{slot['repos']:>4}{slot['examined']:>10}"
                f"{slot['hits']:>6}{rate:>8.2%}  {flagged}  {decision:<16}")
        if status_of.get(rule) != "experimental":
            print(line + "—")
            continue
        # 升级与退场是两个方向：有真阳才谈转正；零命中 + 足够样本才谈退场。
        if slot["hits"] >= args.min_hits:
            print(line + f"可评估转正（命中 {slot['hits']} ≥ {args.min_hits}）")
        elif slot["hits"] == 0 and slot["examined"] >= max(
                args.deprecate_n, getattr(args, "min_examined", 0) or 0):
            print(line + f"可评估退场（0 命中 / 曝光 {slot['examined']} ≥ {args.deprecate_n}）")
        elif slot["hits"] == 0:
            need = max(args.deprecate_n, getattr(args, "min_examined", 0) or 0)
            print(line + f"样本不足（0 命中，需曝光 {need}）")
        else:
            print(line + f"命中偏少（{slot['hits']} < {args.min_hits}）")

    # 超时属于「没做完」（incomplete=3），不属于「用法错误」（2）：
    # JUnit 把超时归 <error>，GitLab 用 job_execution_timeout，都不当 skipped。
    return EXIT_OK if not dropped or getattr(args, "allow_partial", False) else EXIT_INCOMPLETE

def _cmd_token(args) -> int:
    """tnt token 三动词（SPEC-003 §5）：compute / verify / resolve。

    退出码：0 一致 / 1 双闸不一致 / 2 用法或环境错（fail-closed，不回落猜路径）。
    """
    try:
        if args.action == "compute":
            target = Path(args.path).resolve()
            root = tnt_mod.find_repo_root(target)
            rel = target.relative_to(root).as_posix()
            token = tnt_mod.compute(root, rel, args.repo, args.domain, args.kind,
                                    commit=args.commit, revision=args.revision)
            if args.json:
                print(json.dumps(token, ensure_ascii=False, indent=2))
            else:
                print(token["id"])
                print(f"  digest: {token['digest']}")
                print(f"  size:   {token['size']} ({token['shape']})")
                print(f"  source: {token['source']}")
                if token.get("revision"):
                    print(f"  revision: {token['revision']}")
            return EXIT_OK

        if args.action == "verify":
            repo_roots = tnt_mod._repo_roots(list(args.repo_root), args.repos_root)
            if args.registry:
                tokens = tnt_mod.load_registry(Path(args.registry))
                if not tokens:
                    print("[tnt] registry 里没有 active token", file=sys.stderr)
                    return EXIT_ENV
                buckets: dict[int, list] = {0: [], 1: [], 2: []}
                for tok in tokens:
                    code, msg, _ = tnt_mod.verify(tok, repo_roots, strict=args.strict)
                    buckets.setdefault(code, []).append((tok.get("id", "?"), msg))
                mism = buckets.get(1, [])
                envs = buckets.get(2, [])
                if args.json:
                    print(json.dumps({
                        "total": len(tokens), "ok": len(buckets.get(0, [])),
                        "mismatch": len(mism), "env_error": len(envs),
                        "problems": [{"id": i, "message": m} for i, m in mism + envs],
                    }, ensure_ascii=False, indent=2))
                else:
                    for i, m in mism:
                        print(f"  MISMATCH {i}: {m}")
                    for i, m in envs:
                        print(f"  ENV-ERR  {i}: {m}")
                    print(f"== registry verify: {len(tokens)} token(s), ok {len(buckets.get(0, []))}, "
                          f"mismatch {len(mism)}, env {len(envs)}")
                if envs:
                    return EXIT_ENV
                return EXIT_OK if not mism else EXIT_BLOCKING
            token = tnt_mod.load_token(args.token_file)
            code, msg, detail = tnt_mod.verify(token, repo_roots, strict=args.strict)
            if args.json:
                print(json.dumps({"exit": code, "message": msg, **detail},
                                 ensure_ascii=False, indent=2))
            else:
                print(msg)
            return code

        if args.action == "resolve":
            entry = tnt_mod.resolve(args.id, args.registry)
            print(json.dumps(entry, ensure_ascii=False, indent=2))
            if entry.get("status") == "superseded":
                print(f"note: 该 token 已被 {entry.get('superseded_by', '?')} 取代（查询仍成功）")
            return EXIT_OK

        print(f"[tnt] 未知 action：{args.action}", file=sys.stderr)
        return EXIT_TOOL_ERROR
    except tnt_mod.TntError as exc:
        print(f"[tnt] {exc.message}", file=sys.stderr)
        return exc.exit_code


def _make_domain_fn():
    """域驱动的对象枚举函数（总是可用）——dual-run 的两路之一。"""
    from .domains import get
    from .evaluator import repo_excludes
    adapter = get("repo")

    def _fn(rule, repo):
        # 与 evaluator.scope_files 同一合成：scope.exclude + 仓级 .govrule.yml
        excl = tuple(rule.scope.exclude) + repo_excludes(repo, rule.rule_id)
        return [o.locator for o in adapter.universe(
            repo.root, {"pattern": rule.scope.pattern, "exclude": list(excl)})]

    return _fn


def _domain_scope_fn():
    """GOVRULE_DOMAIN_V2=1（默认开）→ 域驱动枚举；=0 → 回退 v1 内建（SPEC-002 P0 回退开关）。"""
    import os
    if os.environ.get("GOVRULE_DOMAIN_V2", "1") == "0":
        return None
    return _make_domain_fn()


def _cmd_dual_run(args) -> int:
    """v1 内建 vs 域驱动：逐规则比对结论与证据——SPEC-002 P0 的零分歧验收。"""
    rules = load_rules(args.rules)
    if not args.include_experimental:
        rules = [r for r in rules if getattr(r, "status", "active") != "experimental"]
    if args.only:
        rules = [r for r in rules if args.only in r.rule_id]
    repo = Repo(args.root, hostname=_resolve_hostname(args.hostname))
    platform = "nt" if os.name == "nt" else "posix"
    domain_fn = _make_domain_fn()
    diffs = []
    for rule in rules:
        v1 = evaluate(rule, repo, platform, False, scope_files_fn=None)
        v2 = evaluate(rule, repo, platform, False, scope_files_fn=domain_fn)
        f1 = [(f.code, f.path, f.line, f.col, f.message) for f in v1.findings]
        f2 = [(f.code, f.path, f.line, f.col, f.message) for f in v2.findings]
        w1 = [f.render() for f in v1.warned]
        w2 = [f.render() for f in v2.warned]
        if v1.verdict != v2.verdict or f1 != f2 or w1 != w2 or v1.scanned != v2.scanned:
            diffs.append({
                "rule": rule.rule_id,
                "verdict": [v1.verdict.value, v2.verdict.value],
                "findings": [len(f1), len(f2)],
                "scanned": [v1.scanned, v2.scanned],
                "first_diff": next((f"{x!r} != {y!r}" for x, y in zip(f1, f2) if x != y), ""),
            })
    if args.json:
        print(json.dumps({"rules": len(rules), "diffs": diffs}, ensure_ascii=False, indent=2))
    else:
        for d in diffs:
            print(f"  DIFF {d['rule']}: verdict {d['verdict']} findings {d['findings']} "
                  f"scanned {d['scanned']} {d['first_diff']}")
        print(f"== dual-run: {len(rules)} rule(s), {len(diffs)} divergence(s)"
              f"（GOVRULE_DOMAIN_V2 两路逐规则比对）")
    return EXIT_OK if not diffs else EXIT_BLOCKING


def _cmd_evidence_v2(args) -> int:
    """证据 v2：build（v1 判定 → 三件套证据包）/ verify（复算包内 digest）。

    并行产物：不改变 run 的 v1 输出一个字节（SPEC-002 P0 的零分歧前提）。
    """
    from . import evidence_v2 as ev2
    if args.action == "verify":
        if args.pack is None:
            print("[evidence-v2] verify 需要 --pack <证据包.json>", file=sys.stderr)
            return EXIT_TOOL_ERROR
        try:
            pack = json.loads(args.pack.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[evidence-v2] 证据包不可读：{exc}", file=sys.stderr)
            return EXIT_TOOL_ERROR
        problems = ev2.verify_pack(pack, args.root)
        for p in problems:
            print("  " + p)
        print(f"== evidence-v2 verify: {len(problems)} problem(s) over "
              f"{len(pack.get('objects') or [])} object(s)")
        return EXIT_OK if not problems else EXIT_BLOCKING

    rules = load_rules(args.rules)
    repo = Repo(args.root)
    platform = "nt" if os.name == "nt" else "posix"
    results = []
    for rule in rules:
        if args.only and args.only not in rule.rule_id:
            continue
        results.append(evaluate(rule, repo, platform, False))
    pack = ev2.build(results, args.root)
    if args.json:
        print(json.dumps(pack, ensure_ascii=False, indent=2))
    else:
        digest_ok = sum(1 for o in pack["objects"]
                        if (o["ref"].get("digest") or "").startswith("sha256:"))
        print(f"objects {len(pack['objects'])}（可复算 {digest_ok}）| "
              f"findings {len(pack['findings'])} | schema {pack['schema']}")
    return EXIT_OK


def _cmd_ledger(args) -> int:
    """影子台账的放行判据：**连续 N 次没有漏报**（only_ref=0）。

    为什么不是「连续 N 次零分歧」：多报（only_dsl）是更严格，漏报才是保护缺失。
    把两者合成一个「分歧」计数器，会让「我们比参照更严」也拖住切换——
    而被拖住的理由与安全无关。
    """
    import json
    # --json 时把人类可读输出静音：机读消费者不该在 stdout 里先吃到一堆中文
    _saved_stdout = sys.stdout
    if getattr(args, "json", False):
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    path = Path(args.ledger)
    if not path.is_file():
        print(f"{path}: 台账不存在", file=sys.stderr)
        return EXIT_TOOL_ERROR
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    if not records:
        print("台账为空：零记录不算通过", file=sys.stderr)
        return EXIT_TOOL_ERROR

    firing: set[str] = set()
    cases_path = Path(getattr(args, "cases", "selftest/cases.yml"))
    if cases_path.is_file():
        try:
            from .selftest import load_manifest
            firing = {c.rule for c in load_manifest(cases_path).cases if not c.is_valid_case}
        except Exception:                      # noqa: BLE001 —— 用例文件坏了不该让台账崩
            firing = set()

    declared_map = {}
    mpath = path.parent / "reference-map.yml"
    if mpath.is_file():
        from .yamlite import parse_all as _pa
        declared_map = (_pa(mpath.read_text(encoding="utf-8"))[0].data or {}).get("rules") or {}

    # 差异类不是免死金牌：必须带理由、最少抽样数、到期日。
    # 缺任一项 → 该类视为无效，挂在它名下的漏报重新变回「未解释」。
    import datetime as _dt
    classes: set[str] = set()
    class_issues: list[str] = []
    unused: list[str] = []
    _referenced = set()
    for _r in records:
        _n = str(_r.get("note") or "")
        if _n.startswith("class:"):
            _referenced.add(_n[6:].strip())
    for _v in (declared_map or {}).values():
        if isinstance(_v, dict):
            _referenced.update(_v.get("known_miss_classes") or [])
    cpath = path.parent / "shadow-classes.yml"
    if cpath.is_file():
        from .yamlite import parse_all
        doc = parse_all(cpath.read_text(encoding="utf-8"))[0].data or {}
        today = _dt.date.today().isoformat()
        for c in doc.get("classes") or []:
            if not isinstance(c, dict) or not c.get("id"):
                continue
            cid = str(c["id"])
            why = []
            if not str(c.get("reason") or "").strip():
                why.append("缺理由")
            # 抽样从台账里数，不用手写清单：手写的清单不会随记录增长，
            # 等于「写一次就永久达标」。
            _roots = {str(_r.get("root") or "") for _r in records
                      if str(_r.get("note") or "") == f"class:{cid}"}
            for _rule, _meta in (declared_map or {}).items():
                if isinstance(_meta, dict) and cid in (_meta.get("known_miss_classes") or []):
                    _roots |= {str(_r.get("root") or "") for _r in records
                               if str(_r.get("rule") or "") == _rule and _r.get("only_ref", 0) > 0}
            _roots.discard("")
            need = int(c.get("min_samples") or 0)
            # 规则级（blanket）豁免要更硬的证据：它一次性解释掉整条规则的全部漏报，
            # 所以门槛抬到 5 个不同仓（AICPA/FRC 对周频控制的样本量下限是 5–9）。
            if any(isinstance(_m, dict) and cid in (_m.get("known_miss_classes") or [])
                   for _m in (declared_map or {}).values()):
                need = max(need, 5)
            have = len(_roots)
            if have < need:
                why.append(f"抽样 {have}/{need} 仓")
            exp = str(c.get("expires") or "")
            if not exp:
                why.append("缺到期日")
            elif exp < today:
                why.append(f"已过期({exp})")
            else:
                import datetime as _d
                days = (_d.date.fromisoformat(exp) - _d.date.today()).days
                if days > 90:
                    why.append(f"到期日过远({days} 天 > 90)")
            used = cid in _referenced
            if why and used:
                class_issues.append(f"{cid}: " + "、".join(why))
            elif why:
                unused.append(cid)
            else:
                classes.add(cid)

    def explained(r) -> bool:
        if r.get("only_ref", 0) == 0:
            return True
        note = str(r.get("note") or "")
        if note.startswith("class:") and note[6:].strip() in classes:
            return True
        # 规则级声明：该规则的差异已整体归入某个差异类（附抽样证据）。
        # 逐条标注挡不住「每次全量跑都会把标注覆盖掉」的现实。
        entry = declared_map.get(str(r.get("rule") or ""))
        known = (entry or {}).get("known_miss_classes") or []
        return any(k in classes for k in known)

    # 同一仓看**最新一条**：台账是 append-only 的历史，重跑后新记录覆盖旧结论，
    # 否则一次旧的失败会永远拖住放行（而它可能早就被修好了）。
    # 老记录没有 control_ok 字段（默认 True），但记了 control.exit。
    # 不按退出码归一化，就会出现「同一条命令 exit 2，一半算 void、一半算有效」——
    # 实测 70 条这种记录全是 findings=0 的假分歧，白拉高 14 个百分点的分歧率。
    for r in records:
        # 以退出码为准，覆盖存下来的 control_ok：早期版本把 exit 2 记成「有效」，
        # 那 70 条全是 findings=0 的假分歧（调研实测）。
        r["control_ok"] = (r.get("control") or {}).get("exit") not in VOID_CODES

    stale = unknown = legacy = 0
    def _rd_version() -> int:
        from .shadow import RULE_DIGEST_VERSION
        return RULE_DIGEST_VERSION
    if getattr(args, "rules", None):
        from .shadow import rule_digest as _rd
        # 某条规则已经有「带摘要」的记录，说明它进入过摘要时代；
        # 那么它更早的、没有摘要的记录必然是旧版产物——按过期处理，否则
        # 这条规则永远无法被"改坏"（实测：新记录过期后，10 条老记录继续撑着放行）。
        rules_with_digest = {str(r.get("rule") or "") for r in records
                             if r.get("rule_digest")}
        cur_ver = _rd_version()
        for r in records:
            # 0 = 该字段存在之前写的记录，同属旧算法；不当作「规则改过」
            if int(r.get("digest_version") or 0) != cur_ver:
                legacy += 1
                r["_stale"] = True      # 旧算法的摘要无从比较，按过期处理，但计数单列
                continue
            rd = str(r.get("rule_digest") or "")
            if not rd:
                if str(r.get("rule") or "") in rules_with_digest:
                    stale += 1
                    r["_stale"] = True
                else:
                    unknown += 1
                continue
            cur = _rd(args.rules, str(r.get("rule") or ""))
            if cur and rd != cur:
                stale += 1
                r["_stale"] = True
        fresh = sum(1 for r in records if r.get("rule_digest") and not r.get("_stale"))
        if stale or unknown or legacy:
            print(f"   证据新鲜度：新鲜 {fresh} 条 / 过期 {stale} 条 / 旧算法 {legacy} 条 / 未知 {unknown} 条"
                  f"（过期=规则改过，旧证据不再作为放行依据）")

    latest: dict[tuple[str, str], dict] = {}
    for r in records:
        # 0.13.0 之前的记录没写 rule 字段，但它们全部是 g01 的运行——按事实归属
        rule = str(r.get("rule") or "g01.dead-root")
        r["rule"] = rule
        key = (str(r.get("root") or ""), rule)
        if r.get("_stale"):
            continue          # 规则改过：旧证据不再给当前版本背书
        if r.get("control_ok") is False:
            continue          # 作废记录没有结论，不能覆盖任何有结论的记录
        latest[key] = r
    partial_rules = {k for k, v in declared_map.items()
                     if isinstance(v, dict) and v.get("comparable") == "partial"}
    # 只有登记为「可比」或「部分可比」的规则才参与漏报判定：
    # 声明 comparable:false 的规则根本不该拿去做影子比对（参照管的是另一件事）。
    judged = {k for k, v in declared_map.items()
              if isinstance(v, dict) and v.get("comparable") in (True, "partial")}
    prev_miss = [r for r in latest.values()
                 if str(r.get("rule") or "") in judged and not explained(r)]
    miss = [r for r in prev_miss if str(r.get("rule") or "") not in partial_rules]
    partial_miss = [r for r in prev_miss if str(r.get("rule") or "") in partial_rules]
    streak = 0
    for r in reversed(records):
        # 与漏报计数同一口径：部分可比规则的漏报已单列（partial_miss），
        # 不应在此处再当作「未解释」把连续计数打断。
        # 实测：g19 重跑后它的 30 条部分漏报把连续数从 222 打到 0，而汇总仍报「未解释 0」。
        if str(r.get("rule") or "") in partial_rules:
            streak += 1
            continue
        if not explained(r):
            break
        streak += 1

    # 只有「两边都命中过」的记录才算证据；空跑（都没命中）不能证明任何事，
    # 这跟「零对象不等于零违规」是同一条原则。
    void = [r for r in records if r.get("control_ok") is False]
    hit_roots = []
    for r in latest.values():
        if r.get("control_ok") is False:
            continue                      # 参照侧没跑起来：这一格作废，不进分母
        if r.get("agree", 0) > 0 and explained(r):
            root = str(r.get("root") or "")
            if root and root not in hit_roots:
                hit_roots.append(root)
    empty = sum(1 for r in records if r.get("agree", 0) == 0)

    # 按规则汇总：哪条判据真的有实据、哪条根本没参照可比
    # 证据是**累积**的：后来一次空跑不能抹掉先前那次双方都对上的事实。
    by_rule: dict[str, dict] = {}
    for r in records:
        if r.get("control_ok") is False:
            continue
        if r.get("_stale"):
            continue          # 过期证据不参与「有实据的仓 / 干净仓」统计
        rule = str(r.get("rule") or "g01.dead-root")
        slot0 = by_rule.setdefault(rule, {"roots": set(), "clean": set(), "ref": 0, "empty": 0})
        if r.get("agree", 0) > 0:
            slot0["roots"].add(str(r.get("root") or ""))
        elif not r.get("only_dsl") and not (r.get("candidate") or {}).get("findings"):
            # 「干净」的判据是**我方没误报**（candidate findings 为 0）。
            # 原先要求两边都空——但参照多覆盖几类判据时它永远不空，
            # 于是 fixture 型证据的规则永远凑不齐干净仓（g05 实测卡在这里）。
            slot0["clean"].add(str(r.get("root") or ""))
    for (root, rule), r in latest.items():
        slot = by_rule.setdefault(rule, {"roots": set(), "ref": 0, "empty": 0})
        if r.get("agree", 0) > 0:
            slot["roots"].add(root)
        if r.get("only_ref", 0) > 0:
            slot["ref"] += 1
        if r.get("agree", 0) == 0:
            slot["empty"] += 1
    contradictions = []
    for rule, slot in by_rule.items():
        mapped = declared_map.get(rule) if declared_map else None
        if isinstance(mapped, dict) and str(mapped.get("ref")) in {"none", "None"}:
            if slot.get("roots") or slot.get("clean"):
                contradictions.append(rule)
    if contradictions:
        print("   参照声明矛盾：" + "、".join(sorted(contradictions))
              + "（映射表写 ref: none，台账却有比对记录）")
    print("-- 按规则 --")
    for rule, slot in sorted(by_rule.items()):
        mapped = declared_map.get(rule) if declared_map else None
        if isinstance(mapped, dict):
            tag = ("样本" if mapped.get("evidence") == "fixture"
                   else {True: "可比", "partial": "部分"}.get(mapped.get("comparable"), "无参照"))
        else:
            tag = "未声明"
        no_ref = isinstance(mapped, dict) and str(mapped.get("ref")) in {"none", "None"}
        if no_ref:
            # 声明「无参照」却有比对记录：这些记录不可能有意义（没有对照物）。
            # 把「两边都空 8 仓」读成「验证过 8 仓」是最容易发生的误读。
            print(f"  {rule:<22} {tag:<6} 无参照，{len(slot.get('clean', ())) + len(slot['roots'])}"
                  f" 条历史比对不计入证据")
            continue
        print(f"  {rule:<22} {tag:<6} 对上 {len(slot['roots']):>3} 仓"
              f"  我方零命中 {len(slot.get('clean', ())):>3} 仓"
              f"  漏报 {slot['ref']:>2}")
    by_reason: dict[str, int] = {}
    def _reason(r) -> str:
        # 老记录没有 void_reason 字段，但记了 control.exit——按退出码反推，不算臆测
        if r.get("void_reason"):
            return str(r["void_reason"])
        return VOID_CODES.get((r.get("control") or {}).get("exit"), "unknown")

    for r in void:
        k = _reason(r)
        by_reason[k] = by_reason.get(k, 0) + 1
    valid_rate = (len(records) - len(void)) / len(records) if records else 0.0
    from collections import Counter as _Counter
    uni = _Counter(str(r.get("universe") or "walk") for r in records)
    # 只对**判定域敏感**的规则报混用：其余规则的 scope 已排除未跟踪路径，
    # 天天报一条不痛的提示，等于训练读者忽略它（前面 `g15` 的 warn 就是这么变噪音的）。
    sensitive = {rid for rid, e in declared_map.items()
                 if isinstance(e, dict) and e.get("universe_sensitive") is True}
    mixed_sensitive = {}
    for rule in sensitive:
        per = _Counter(str(r.get("universe") or "walk") for r in records
                       if str(r.get("rule") or "") == rule)
        if len(per) > 1:
            mixed_sensitive[rule] = dict(per)
    from collections import Counter as _C2
    rep = _C2(str(r.get("replay") or ("replayable" if r.get("replayable") else "lost"))
              for r in records)
    if rep.get("replayable", 0) < len(records):
        # 三态分开报：把「重跑就能补」和「原理上救不了」混成一个数，会让人高估损失
        print(f"   可复算 {rep.get('replayable', 0)} 条 / 可补录 {rep.get('fixable', 0)} 条"
              f" / 已丢失 {rep.get('lost', 0)} 条"
              f"（共 {len(records)}；lost 为 walk 口径，依赖当时文件系统快照）")
    if mixed_sensitive:
        for rule, per in sorted(mixed_sensitive.items()):
            print(f"   判定域混用（敏感规则 {rule}）："
                  + "、".join(f"{k} {v} 条" for k, v in sorted(per.items()))
                  + "（0.46.0 起为 tracked，两代数字不可比）")
    print(f"== ledger | {len(records)} 条（双方零命中 {empty} / 作废 {len(void)}"
          f"{'：' + '、'.join(f'{k}={v}' for k, v in sorted(by_reason.items())) if by_reason else ''}）"
          f" | 有效率 {valid_rate:.0%}"
          f" | 未解释漏报 {len(miss)}（部分可比另 {len(partial_miss)}）"
          f" | 连续无未解释漏报 {streak} 条 | 有实据的仓 {len(hit_roots)}/{args.require}"
          f"（差异类 {len(classes)}）")
    print("  明细：对齐=双方同位置命中｜漏=参照有我方无（我方漏报）｜多=我方有参照无（我方多报）")
    for r in records[-args.show:]:
        mark = "ok  " if explained(r) else "MISS"
        print(f"  {mark} {r.get('at','')[:19]} {str(r.get('rule') or 'g01.dead-root'):<20} {r.get('root',''):<24} "
              f"找齐 {r.get('agree',0):>3} 漏 {r.get('only_ref',0):>3} 多 {r.get('only_dsl',0):>3}"
              f"  {r.get('note','')}")
    # 每条**可比**规则都要有自己的证据：g01 有 30 个仓有实据，不代表 g13 被验证过。
    # 这是「空跑不算证据」在规则维度的延伸（依据阈值与多判据调研）。
    starving = []
    if declared_map:
        for rule, entry in declared_map.items():
            if not isinstance(entry, dict) or entry.get("comparable") is not True:
                continue
            # 部分可比（covers 只覆盖参照的一部分）不进硬要求，见下方 partial 段
            slot = by_rule.get(rule, {})
            hit = len(slot.get("roots", set()))
            clean = len(slot.get("clean", set()))
            if entry.get("evidence") == "fixture":
                # 语料上不可能对齐的判据（如「仓里真有泄漏才报」）：
                # 用「样本能红 + 足够多仓无假阳性」代替对齐证据。
                if rule not in firing:
                    starving.append(f"{rule}(样本不能红)")
                elif clean < args.require_per_rule * 10:
                    starving.append(f"{rule}(干净仓{clean})")
                continue
            # 两种证据分开算，且分开报：
            #   「对上」= 两边都报了同一处（对齐证据）
            #   「两边都空」= 该仓两边都没报（无假阳性证据；只有配合自测「能红」才有意义）
            if hit == 0 and clean < args.require_per_rule * 10:
                starving.append(f"{rule}(对上{hit}/空{clean})")
    # 作废太多 = 证据基础被掏空。「配置错误」类尤其要盯：那是我们自己搞错的，
    # 不是环境问题，不能混在「作废」里悄悄消失。
    too_many_void = valid_rate < getattr(args, "min_valid_rate", 0.8)
    # 历史里的配置错误可以只提示（那时确实错了，也已经改了）；
    # 但**最近**的记录里还出现配置错误，说明现在这套 harness 是坏的，必须拦。
    recent = records[-getattr(args, "recent", 20):]
    recent_usage = sum(1 for r in recent
                       if r.get("control_ok") is False and _reason(r) == "usage")
    bad_usage = recent_usage
    ok = (len(miss) == 0 and len(hit_roots) >= args.require and not starving
          and not too_many_void and not bad_usage)
    print(f"--> {'放行' if ok else 'HOLD'}"
          f"（要求零未解释漏报 + 合计 ≥{args.require} 个有实据的仓"
          f" + 每条可比规则 ≥{args.require_per_rule} 个）")
    if starving:
        print("   缺证据的可比规则：" + "、".join(starving))
    partial = [f"{k}（缺 {'/'.join(v.get('missing') or [])}）"
               for k, v in declared_map.items()
               if isinstance(v, dict) and v.get("comparable") == "partial"]
    if partial:
        print("   部分可比（不计入硬要求）：" + "、".join(partial))
    if too_many_void:
        print(f"   有效率过低：{valid_rate:.0%} < {getattr(args, "min_valid_rate", 0.8):.0%}（作废 {len(void)} 条）")
    if bad_usage:
        print(f"   最近 {len(recent)} 条里有 {bad_usage} 条是「配置错误」类作废"
              f"（参照命令写错）——这是 harness 坏了，不是环境故障")
    elif by_reason.get("usage"):
        print(f"   历史上有 {by_reason['usage']} 条配置错误类作废（已修，不计入当前判定）")
    for cid in sorted(classes):
        print(f"   差异类生效：{cid}")
    for issue in class_issues:
        print("   差异类失效：" + issue)
    if getattr(args, "json", False):
        # 每个数字都带 definition：标签与定义绑在同一结构里，
        # 改定义时必须同时改这里，否则 diff 里看得见（而改标签不会）。
        # label 与 definition 分家：label 可以改（读起来更顺），
        # definition 是身份的一部分；definition_version 变了就是新指标（OTel schema 的做法）。
        metrics = {
            "records": {"label": "记录总数", "value": len(records),
                        "sum_of": ["replayable", "fixable", "lost"],
                        "definition": "台账里的记录总条数（含作废与历史记录）；必等于后三项之和"},
            "both_empty": {"label": "双方零命中", "value": empty,
                           "definition": "对照两侧都没有命中的记录数；不构成证据"},
            "void": {"label": "作废", "value": len(void),
                     "definition": "对照侧没跑成（ENV/超时/命令缺失/输出截断）的记录数"},
            "non_void": {"label": "有效记录", "value": len(records) - len(void),
                         "at_most": ["records"],
                         "definition": "未被作废的记录数；必 ≤ 记录总数"},
            "valid_rate": {"label": "有效率", "value": round(valid_rate, 9),
                           "ratio_of": ["non_void", "records"],
                           "definition": "非作废记录 / 记录总数（两项相除必须对得上）"},
            "unexplained_miss": {"label": "未解释漏报", "value": len(miss),
                                 "definition": "可比规则中「参照有我方无」且未归入任何差异类的记录数"},
            "partial_miss": {"label": "部分可比漏报", "value": len(partial_miss),
                             "definition": "部分可比规则中「参照有我方无」的记录数；单列，不计入未解释"},
            "streak": {"label": "连续已解释", "value": streak,
                       "at_most": ["records"],
                       "definition": "自末尾向前连续「已解释」的记录条数（数记录，不是放行次数）"},
            "evidence_roots": {"label": "有实据的仓", "value": len(hit_roots),
                               "at_most": ["compared_repos"],
                               "definition": "至少有一次双方同位置命中的仓数"},
            "compared_repos": {"label": "参与比对的仓", "value": len({(r.get("root") or "") for r in latest.values()}),
                               "definition": "台账里出现过结论的仓数（不算作废记录）"},
            "evidence_required": {"label": "所需证据仓数", "value": args.require,
                                  "definition": "放行门槛：至少多少个仓有实据"},
            "replayable": {"label": "可复算", "value": rep.get("replayable", 0),
                           "definition": "tracked 口径且记了 commit，可原样复算"},
            "fixable": {"label": "可补录", "value": rep.get("fixable", 0),
                        "definition": "tracked 但缺 commit；重跑一次即可补上"},
            "lost": {"label": "已丢失", "value": rep.get("lost", 0),
                     "definition": "walk 口径，依赖当时文件系统快照，原理上不可复现"},
        }
        sys.stdout = _saved_stdout
        from .metrics import all_violations as _iv
        for bad_id in _iv(metrics):
            print(f"METRIC-CONFLICT {bad_id}", file=sys.stderr)
        print(json.dumps({
            "definition_version": 1,
            "verdict": "pass" if ok else "hold",
            "exit": EXIT_OK if ok else EXIT_INCOMPLETE,
            "metrics": metrics,
        }, ensure_ascii=False, indent=2))
        return EXIT_OK if ok else EXIT_INCOMPLETE

    return EXIT_OK if ok else EXIT_INCOMPLETE


def _cmd_selftest(args) -> int:
    from .selftest import coverage_gap, load_manifest, run_case
    cases_path = Path(args.cases)
    if not cases_path.is_file():
        print(f"{cases_path}: 用例文件不存在", file=sys.stderr)
        return EXIT_TOOL_ERROR
    try:
        manifest = load_manifest(cases_path)
    except Exception as e:                       # noqa: BLE001
        print(f"{cases_path}: 无法载入用例：{e}", file=sys.stderr)
        return EXIT_TOOL_ERROR

    rules_root = Path(args.rules_root)
    dirs = {d: rules_root / d for d in sorted({c.rules_dir for c in manifest.cases})}
    gaps = coverage_gap(manifest, dirs) if args.require_all else []
    quiet = getattr(args, "json", False)
    for g in gaps:
        if not quiet:
            print(f"GAP  {g:<52} 没有用例，也未在 skip_rules 里说明理由")

    results = [run_case(c, rules_root) for c in manifest.cases]
    for r in results:
        if quiet:
            break
        flag = "ok  " if r.ok else "FAIL"
        cat = r.category if not r.ok else ""
        print(f"{flag} {r.case.case_id:<28} {r.case.rule:<26} {cat:<15} {r.detail}")
    bad = [r for r in results if not r.ok]
    valid = sum(1 for c in manifest.cases if c.is_valid_case)
    known = [c for c in manifest.cases if c.known_gap]
    if getattr(args, "json", False):
        import json as _json
        print(_json.dumps({
            "definition_version": 1,
            "verdict": "pass" if (not bad and not gaps) else "fail",
            "metrics": {
                "cases": {"label": "用例总数", "value": len(results),
                          "sum_of": ["invalid", "valid"],
                          "definition": "自测清单里的用例条数；必等于 invalid + valid"},
                "invalid": {"label": "应报错用例", "value": len(results) - valid,
                            "definition": "期望判据报出问题的用例数"},
                "valid": {"label": "应通过用例", "value": valid,
                          "definition": "期望判据放过的用例数"},
                "gaps": {"label": "覆盖缺口", "value": len(gaps),
                         "definition": "有规则但既无用例、也未在 skip_rules 写明理由的规则数"},
                "known_bounds": {"label": "已知边界", "value": len(known),
                                 "definition": "清单里标注 known_gap 的用例数：已知判不了，不算失败"},
                "failures": {"label": "失败", "value": len(bad),
                             "definition": "实际结果与期望不符的用例数"},
            },
        }, ensure_ascii=False, indent=2))
        return EXIT_OK if not bad and not gaps else EXIT_TOOL_ERROR

    print(f"== selftest | {len(results)} 例（invalid {len(results) - valid} / valid {valid}）"
          f" | 覆盖缺口 {len(gaps)} | 已知边界 {len(known)} | 失败 {len(bad)}")
    # 自测失败是 harness 的配置问题，不是被检仓的违规 → 2，与 run 的 1 区分
    return EXIT_OK if not bad and not gaps else EXIT_TOOL_ERROR


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        allow_abbrev=False, prog="govrule", description="治理规则 DSL（M0 子集）")
    # 版本从 _version 单一事实源读，不在 CLI 里再写一遍
    from ._version import __version__ as _v
    ap.add_argument("--version", action="version", version=f"govrule {_v}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", allow_abbrev=False, help="跑一个仓")
    run.add_argument("--rules", required=True, type=Path)
    run.add_argument("--root", required=True, type=Path)
    run.add_argument("--platform", default="nt", choices=["nt", "posix"])
    run.add_argument("--allow-exec", action="store_true",
                     help="允许规则执行命令（默认禁止；也可用环境变量 GOVRULE_ALLOW_EXEC=1）")
    run.add_argument("--json", action="store_true")
    run.add_argument("--quiet", action="store_true", help="只打汇总行")
    run.add_argument("--format", default="text", choices=["text", "json", "sarif"])
    run.add_argument("--max-findings", type=int, default=50, help="仅影响显示，不影响判定与退出码")
    run.add_argument("--baseline", type=Path, help="基线文件：命中的存量不阻断，新增即拦")
    run.add_argument("--pass-on-stale", action="store_true", help="允许过期账单通过（CI 下会被拒绝）")
    run.add_argument("--ci", action="store_true", help="CI 模式：人手开关一律 exit 2")
    run.add_argument("--order-id", default="", help="执行的是哪张单（work_order / production_order 的 id）")
    run.add_argument("--parent-run-id", default="", help="返工时指向上一张 run（可追溯的返工链）")
    run.add_argument("--material", action="append", default=[], help="本次**声明**用到的物料（可重复）")
    run.add_argument("--produce", action="append", default=[],
                     help="本次**产出**的制品路径（可重复；没有就是没产出，不拿报工单冒充）")
    run.add_argument("--sign", action="store_true",
                     help="用本地 Ed25519 私钥签记录（actor.verified 仅在签名后为 true）")
    run.add_argument("--identity-dir", type=Path, default=None, help="身份目录（默认 evidence/identity）")
    run.add_argument("--reason", default="", help="为什么执行本次判定/检查（进 run record 的 evidence）")
    run.add_argument("--reused", action="store_true",
                     help="复用既有结果（evidence.independent=false；默认独立执行）")
    run.add_argument("--record-dir", type=Path, default=None,
                     help="把本次判定写成执行记录（ERP 式可追溯：who/inputs/outputs/when）")
    run.add_argument("--rule", action="append", default=[],
                     help="只跑指定规则（可重复），用于单规则统计")
    run.add_argument("--include-experimental", action="store_true",
                     help="连 status=experimental 的规则一起跑（默认跳过）")
    run.add_argument("--hostname", default=None,
                     help="g20 SELF-IDENTITY 的显式 input：当前主机名（缺省取本机 platform.node()）")
    run.add_argument("--rev", default="HEAD", help="g08 删除留证：判哪个提交（缺省 HEAD）")
    run.add_argument("--range", default=None, help="g08 删除留证：判提交范围 A..B（覆盖 --rev）")

    ts = sub.add_parser("timestamp", allow_abbrev=False,
                        help="RFC3161 时间戳：request / verify（旁路文件，不改签名记录）")
    _tsub = ts.add_subparsers(dest="action", required=True)
    _tq = _tsub.add_parser("request")
    _tq.add_argument("--file", type=Path, required=True)
    _tq.add_argument("--tsa", default="http://timestamp.digicert.com")
    _tq.add_argument("--out-dir", type=Path, default=None)
    _tv = _tsub.add_parser("verify")
    _tv.add_argument("--file", type=Path, required=True)
    _tv.add_argument("--token", type=Path, required=True)
    _tv.add_argument("--cafile", type=Path, default=None)
    _tv.add_argument("--chain", type=Path, default=None)
    _tv.add_argument("--attime", default="auto")

    rs = sub.add_parser("receipt", allow_abbrev=False,
                        help="交付回执：record / list / verify（制品摘要 + 验证输出）")
    _rsub = rs.add_subparsers(dest="action", required=True)
    _rr = _rsub.add_parser("record")
    _rr.add_argument("--package", required=True)
    _rr.add_argument("--version", required=True)
    _rr.add_argument("--artifact", action="append", default=[], type=Path)
    _rr.add_argument("--index", default="pypi")
    _rr.add_argument("--url", default="")
    _rr.add_argument("--verify-cmd", default="")
    _rr.add_argument("--phase", default="publish", choices=["publish", "consume"])
    _rr.add_argument("--order-id", default="")
    _rr.add_argument("--run-id", default="")
    _rr.add_argument("--verdict", default="")
    _rr.add_argument("--no-fetch", action="store_true")
    _rr.add_argument("--orders-dir", type=Path, default=None)
    _rr.add_argument("--require-order", action="store_true")
    _rr.add_argument("--allow-verify-fail", action="store_true")
    _rr.add_argument("--tsa", default="")
    _rr.add_argument("--sign", action="store_true")
    _rr.add_argument("--identity-dir", type=Path, default=None)
    _rr.add_argument("--dir", type=Path, default=None)
    _rl = _rsub.add_parser("list")
    _rl.add_argument("--dir", type=Path, default=None)
    _rl.add_argument("--json", action="store_true")
    _rv = _rsub.add_parser("verify")
    _rv.add_argument("--receipt", type=Path, required=True)
    _rv.add_argument("--artifacts-dir", action="append", default=[], type=Path)
    _rv.add_argument("--trust", type=Path, default=None)
    _rv.add_argument("--phase", default="consume", choices=["publish", "consume"])
    _rcv = _rsub.add_parser("consume-verify")
    _rcv.add_argument("--receipt", type=Path, required=True)
    _rcv.add_argument("--python", default=None)
    _rcv.add_argument("--workdir", type=Path, default=None)
    _rcv.add_argument("--module", default="")
    _rcv.add_argument("--index-url", default="https://pypi.org/simple")
    _rcv.add_argument("--trust", type=Path, default=None)
    _rcv.add_argument("--token", type=Path, default=None)
    _rcv.add_argument("--cafile", type=Path, default=None)

    rel = sub.add_parser("release", allow_abbrev=False,
                         help="发版健康：audit（索引侧 yank/文件/回执）与 yank-recipe")
    _relsub = rel.add_subparsers(dest="action", required=True)
    _ra = _relsub.add_parser("audit", help="查索引侧的版本状态与 yank 缺口")
    _ra.add_argument("--package", required=True)
    _ra.add_argument("--index", default="pypi")
    _ra.add_argument("--expect-yanked", action="append", default=[],
                     help="声明应当已 yank 的版本；未生效即缺口（可重复，缺口时退出码 1）")
    _ra.add_argument("--repo", type=Path, default=None)
    _rm = _relsub.add_parser("manifest", help="制品清单（wheel/sdist + sha256 + METADATA）+ in-toto Statement")
    _rm.add_argument("--dist", type=Path, default=Path("dist"))
    _rm.add_argument("--json", action="store_true", help="JSON 输出（默认摘要）")
    _rm.add_argument("--check", action="store_true", help="跑 R1-R5 判据（失败 exit 1）")
    _ra.add_argument("--limit", type=int, default=15)
    _ra.add_argument("--json", action="store_true")
    _ry = _relsub.add_parser("yank-recipe", help="打印 yank 的精确操作与事后验证（没有 API）")
    _ry.add_argument("--package", required=True)
    _ry.add_argument("--version", required=True)
    _ry.add_argument("--index", default="pypi")
    _ry.add_argument("--reason", default="")

    idp = sub.add_parser("identity", allow_abbrev=False,
                         help="本地执行身份：init / show / verify（Ed25519）")
    idp.add_argument("action",
                     choices=["init", "show", "verify", "promote", "rotate", "audit-legacy"])
    idp.add_argument("--dir", type=Path, default=None)
    idp.add_argument("--name", default="")
    idp.add_argument("--init-purpose", default="record-signing")
    idp.add_argument("--record", type=Path, default=None)
    idp.add_argument("--token", type=Path, default=None)
    idp.add_argument("--cafile", type=Path, default=None)
    idp.add_argument("--chain", type=Path, default=None)
    idp.add_argument("--ca-index", type=Path, default=None)
    idp.add_argument("--trust", type=Path, default=None)
    idp.add_argument("--at", default=None)
    idp.add_argument("--check-chain", action="store_true")
    idp.add_argument("--expect-purpose", default=None, choices=None)
    idp.add_argument("--purpose", default="record-signing")
    idp.add_argument("--records-dir", action="append", default=[], type=Path)
    idp.add_argument("--strict", action="store_true")

    rl = sub.add_parser("run-list", allow_abbrev=False, help="执行记录列表（--json 供入口层消费）")
    rl.add_argument("--dir", type=Path, default=Path("evidence/runs"))
    rl.add_argument("--json", action="store_true")

    kb = sub.add_parser("kb", allow_abbrev=False, help="知识库：build / search / list（给 agent 用）")
    kb.add_argument("action", choices=["build", "search", "list"])
    kb.add_argument("--root", default=".")
    kb.add_argument("--query", default="")
    kb.add_argument("--budget", type=int, default=4000)
    kb.add_argument("--include-deprecated", action="store_true")
    kb.add_argument("--walk", action="store_true")
    kb.add_argument("--walk-dirs", default="")
    kb.add_argument("--index", type=Path, default=None)
    kb.add_argument("--json", action="store_true")

    dr = sub.add_parser("dual-run", allow_abbrev=False,
                        help="v1 内建 vs 域驱动逐规则比对（SPEC-002 P0 零分歧验收）")
    dr.add_argument("--rules", type=Path, default=Path("rules"))
    dr.add_argument("--root", type=Path, default=Path("."))
    dr.add_argument("--hostname", default="")
    dr.add_argument("--only", default="")
    dr.add_argument("--include-experimental", action="store_true")
    dr.add_argument("--json", action="store_true")

    ev = sub.add_parser("evidence-v2", allow_abbrev=False,
                        help="证据 v2：ObjectRef+facts+可复算指针（SPEC-002 P0，并行产物）")
    ev.add_argument("action", choices=["build", "verify"])
    ev.add_argument("--rules", type=Path, default=Path("rules"))
    ev.add_argument("--root", type=Path, default=Path("."))
    ev.add_argument("--pack", type=Path, default=None, help="verify 模式：证据包 JSON 路径")
    ev.add_argument("--only", default="", help="只跑规则 id 含该子串的规则")
    ev.add_argument("--json", action="store_true")

    tn = sub.add_parser("token", allow_abbrev=False,
                        help="tnt token：compute / verify / resolve（SPEC-003，v0）")
    _tnsub = tn.add_subparsers(dest="action", required=True)
    _tc = _tnsub.add_parser("compute", help="算一个文件（或目录集合）token：digest 按当前字节，commit 缺省取 HEAD")
    _tc.add_argument("path", help="文件或目录路径（相对/绝对皆可；目录走集合清单口径）")
    _tc.add_argument("--repo", required=True, help="仓本名（进 id 与 source，如 govrule）")
    _tc.add_argument("--domain", required=True, choices=list(tnt_mod.DOMAINS))
    _tc.add_argument("--kind", required=True, choices=list(tnt_mod.KINDS))
    _tc.add_argument("--commit", default=None,
                     help="source 里的 commit（缺省取 HEAD；传空串则 source 不带 commit，strict verify 将 exit 2）")
    _tc.add_argument("--revision", default="", help="data 类 token 的版本标记（可选）")
    _tc.add_argument("--json", action="store_true", help="机读：完整 token JSON")
    _tv = _tnsub.add_parser("verify", help="按 source 重算 digest/size 双闸（strict 必须从 git commit 取回）")
    _tv.add_argument("token_file", nargs="?", default=None,
                     help="token JSON 文件路径；- 从 stdin 读（--registry 模式可省略）")
    _tv.add_argument("--registry", default=None,
                     help="registry YAML 路径（agent 的 tnt-registry.yml）——全量复算所有 active token")
    _tv.add_argument("--repos-root", type=Path, default=None,
                     help="四仓锚点根（兄弟仓布局，其下按仓本名找 .git 目录）")
    _tv.add_argument("--repo-root", action="append", default=[], metavar="NAME=PATH",
                     help="显式指定某仓根（可多次，优先于 --repos-root）")
    _tv.add_argument("--strict", action="store_true",
                     help="必须 git show <commit>:<rel> 成功；失败 exit 2（复算历史证据用）")
    _tv.add_argument("--json", action="store_true")
    _tr = _tnsub.add_parser("resolve", help="在 registry（agent 仓 tnt-registry.yml，T1 落地）按 id 查条目")
    _tr.add_argument("id", help="token id（精确匹配）")
    _tr.add_argument("--registry", required=True, type=Path, help="registry 文件路径")

    fl = sub.add_parser("flow", allow_abbrev=False,
                        help="制品流水：从 run record 派生消费/产出事件（幂等）")
    fl.add_argument("action", choices=["build", "list"])
    fl.add_argument("--runs-dir", type=Path, default=Path("evidence/runs"))
    fl.add_argument("--out", type=Path, default=Path("evidence/flows.jsonl"))
    fl.add_argument("--receipts-dir", type=Path, default=Path("evidence/receipts"))
    fl.add_argument("--reason", default="", help="为什么重建流水（进 report 事件，可追溯）")
    fl.add_argument("--json", action="store_true")


    od = sub.add_parser("order", allow_abbrev=False,
                        help="订单状态机（意图）：open / move / list")
    od.add_argument("action", choices=["open", "move", "list"])
    od.add_argument("--dir", type=Path, default=None)
    od.add_argument("--title", default="")
    od.add_argument("--type", dest="order_type", default="work_order",
                    choices=["work_order", "production_order"])
    od.add_argument("--id", dest="order_id", default="")
    od.add_argument("--event", default="")
    od.add_argument("--note", default="")
    od.add_argument("--receipt", default="")
    od.add_argument("--receipt-dir", type=Path, default=None)
    od.add_argument("--json", action="store_true")

    bw = sub.add_parser("baseline-write", allow_abbrev=False, help="把当下命中写成基线（纯增长会被拒绝）")
    bw.add_argument("--rules", required=True, type=Path)
    bw.add_argument("--root", required=True, type=Path)
    bw.add_argument("--out", required=True, type=Path)
    bw.add_argument("--reason", required=True)
    bw.add_argument("--allow-growth", action="store_true")
    bw.add_argument("--allow-empty", action="store_true",
                    help="允许写入空基线（默认拒绝：0 个键多半是参数写错）")
    bw.add_argument("--ci", action="store_true")
    bw.add_argument("--platform", default="nt", choices=["nt", "posix"])
    bw.add_argument("--hostname", default=None, help="g20 显式 input：当前主机名（缺省取本机）")
    bw.add_argument("--rev", default="HEAD", help="g08 显式 input：判哪个提交")
    bw.add_argument("--range", default=None, help="g08 显式 input：判提交范围 A..B")

    sh = sub.add_parser("shadow", allow_abbrev=False, help="影子运行：与参照实现比对并记账（M2 切换判据）")
    sh.add_argument("--rules", required=True, type=Path)
    sh.add_argument("--root", required=True, type=Path)
    sh.add_argument("--reference-cmd", required=True, help="参照实现命令（在 --root 下执行）")
    sh.add_argument("--reference-regex", default=r"^\s*BLOCK (.+):(\d+):")
    sh.add_argument("--ledger", type=Path, required=True)
    sh.add_argument("--require", type=int, default=0, help="只查切换判据：最近 N 个连续正向零分歧单元格")
    sh.add_argument("--verbose", action="store_true", help="查判据时打印分母构成（有效/void/empty/分歧各多少）")
    sh.add_argument("--by-rule", action="store_true",
                    help="按 rule_id 分批判（每条规则独立 PROMOTE/HOLD，单规则摘要新鲜度生效）")
    sh.add_argument("--quartet", action="store_true",
                    help="四元组判据：追加「覆盖达标 + 噪声底已测」两道门槛（opt-in，收紧口径）")
    sh.add_argument("--need-rules", type=int, default=1,
                    help="--quartet 下至少多少条规则各达 --require 个正向单元格")
    sh.add_argument("--negative-control", action="store_true",
                    help="先跑一次负向对照（同参照两遍）验证比对器无分歧，再跑正式比对")
    sh.add_argument("--retry", action="store_true",
                    help="选择性重试：参照 ENV/TIMEOUT 最多重跑 2 次（FAIL/CONFIG 不重试）")
    sh.add_argument("--max-retries", type=int, default=shadow_mod.MAX_RETRIES)
    sh.add_argument("--timeout", type=int, default=0,
                    dest="ref_timeout_s",
                    help="参照超时秒数（0=沿用旧默认 300；>0 时记录 timeout_s/timeout_basis）")
    sh.add_argument("--timeout-category", default="medium",
                    choices=["small", "medium", "large"],
                    help="超时硬上限档位（small=60s / medium=300s / large=900s）")
    sh.add_argument("--timeout-window-days", type=int, default=0,
                    help="p95 只看最近 N 天的 PASS 样本（0=全历史，与旧版逐条等价）")
    sh.add_argument("--platform", default="nt", choices=["nt", "posix"])
    sh.add_argument("--rule", action="append", default=[], help="只比较这些规则（默认全部）")
    sh.add_argument("--note", default="", help="给这条台账记录加备注（差异类写作 class:<ID>）")
    sh.add_argument("--hostname", default=None, help="g20 显式 input：当前主机名（缺省取本机）")
    sh.add_argument("--rev", default="HEAD", help="g08 显式 input：判哪个提交")
    sh.add_argument("--range", default=None, help="g08 显式 input：判提交范围 A..B")

    chk = sub.add_parser("check", allow_abbrev=False, help="静态检查（不读仓，只判规则本身）")
    chk.add_argument("--rules", required=True, type=Path)
    chk.add_argument("--json", action="store_true")

    lst = sub.add_parser("list", allow_abbrev=False, help="列出规则与它们声称的判定域")
    lst.add_argument("--rules", required=True, type=Path)

    ex = sub.add_parser("exposure", allow_abbrev=False, help="跨仓汇总曝光量与命中率（转正/退场判据）")
    sm = sub.add_parser("smoke", allow_abbrev=False,
                        help="异构语料冒烟：每仓必须声明它覆盖哪条假设")
    sm.add_argument("--manifest", default="corpus/smoke.yml", type=Path)
    sm.add_argument("--rules", required=True, type=Path)
    sm.add_argument("--platform", default="nt", choices=["nt", "posix"])

    ow = sub.add_parser("owasp", allow_abbrev=False,
                        help="OWASP MCP Top10 判据族（4 条可机械判 + 6 条如实标不可判）")
    ow.add_argument("--root", type=Path, default=Path("."))
    ow.add_argument("--json", action="store_true", help="JSON 输出")
    ow.add_argument("--no-cred-scan", action="store_true", help="跳过 MCP01 凭据扫描")
    tg = sub.add_parser("triage", allow_abbrev=False,
                        help="按分层列出下一批待抽样（YAML 骨架，人填 outcome）")
    tg.add_argument("--rules", required=True, type=Path)
    tg.add_argument("--rule", required=True)
    tg.add_argument("--next", dest="next_n", type=int, default=10)
    tg.add_argument("--fleet", type=Path)
    tg.add_argument("--root", type=Path)
    tg.add_argument("--platform", default="nt", choices=["nt", "posix"])

    ex.add_argument("--rules", required=True, type=Path)
    ex.add_argument("--fleet", type=Path, help="发布区根目录（每个子目录一个仓）")
    ex.add_argument("--root", type=Path, help="只跑一个仓")
    ex.add_argument("--platform", default="nt", choices=["nt", "posix"])
    ex.add_argument("--include-experimental", action="store_true")
    ex.add_argument("--min-examined", dest="min_examined", type=int, default=0,
                    help="曝光量下限（与 --deprecate-n 取较大者，作为「样本不足」的门槛）")
    ex.add_argument("--timeout", type=int, default=120,
                    help="单仓超时秒数（超时计入未纳入）")
    ex.add_argument("--allow-partial", action="store_true",
                    help="有仓未纳入时仍返回 0（默认返回 2）")
    ex.add_argument("--deprecate-n", dest="deprecate_n", type=int, default=300,
                    help="零命中下支撑「发生率<1%%」所需曝光数（rule of three: 3/p0）")
    ex.add_argument("--min-hits", dest="min_hits", type=int, default=3)

    cf = sub.add_parser("conformance", allow_abbrev=False,
                        help="跑一致性用例（数据文件，期望值手写）")
    cf.add_argument("--suite", required=True, type=Path)
    cf.add_argument("--rules", required=True, type=Path)
    cf.add_argument("--platform", default="nt", choices=["nt", "posix"])
    cf.add_argument("--ref-cmd", default="",
                    help="参照命令模板，用 {gate} 占位（gate 取自 reference-map.yml 的 ref 字段）")
    cf.add_argument("--json", action="store_true",
                    help="机读输出：每个数值自带 label 与 definition")
    cf.add_argument("--ref-timeout", dest="ref_timeout", type=int, default=60)
    cf.add_argument("--ref-map", dest="ref_map", type=Path,
                    default=Path("evidence/reference-map.yml"))

    mp = sub.add_parser("map", allow_abbrev=False, help="校验规则与参照的映射/可比性/阈值一致性")
    mp.add_argument("--map", default="evidence/reference-map.yml", type=Path)
    mp.add_argument("--rules", default="rules", type=Path)

    lg = sub.add_parser("ledger", allow_abbrev=False, help="影子台账的放行判据：连续 N 次无漏报")
    lg.add_argument("--ledger", default="evidence/shadow-ledger.jsonl", type=Path)
    lg.add_argument("--require", type=int, default=10,
                    help="需要多少个「有实据」的仓（不是多少条记录）")
    lg.add_argument("--show", type=int, default=8)
    lg.add_argument("--json", action="store_true",
                    help="机读输出：每个数值自带 definition，避免标签与定义脱节")
    lg.add_argument("--rules", type=Path,
                    help="规则目录：给了就检查证据是否对应当前这版规则")
    lg.add_argument("--cases", default="selftest/cases.yml", type=Path,
                    help="自测用例（fixture 型证据用它判断「能不能红」）")
    lg.add_argument("--recent", type=int, default=20, help="「最近」窗口大小")
    lg.add_argument("--min-valid-rate", dest="min_valid_rate", type=float, default=0.8,
                    help="作废记录占比上限（有效率下限）")
    lg.add_argument("--require-per-rule", type=int, default=1,
                    help="每条可比规则至少要有的「对齐仓」数量；无对齐时按「我方零命中」的 10 倍计")

    pr = sub.add_parser("probe", allow_abbrev=False,
                        help="差分探针：同一份夹具喂给 Python 门禁，比红绿")
    pr.add_argument("--cases", type=Path, default=Path("selftest/cases.yml"))
    pr.add_argument("--rules-root", default=".", type=Path)
    pr.add_argument("--python", default="", help="跑门禁的解释器（默认 allin 的 venv）")
    pr.add_argument("--gate-prefix", default="", help="门禁模块前缀")
    pr.add_argument("--only", default="", help="只跑某个规则（子串）")
    pr.add_argument("--json", action="store_true")
    pr.add_argument("--strict", action="store_true", help="有分歧即 exit 1（默认只报告）")

    st = sub.add_parser("selftest", allow_abbrev=False, help="证明每条判据在坏输入下真的会红")
    pr = sub.add_parser("prose", allow_abbrev=False,
                        help="文本质量判据（T1-T6：无标点/叠字/行话/第X步/整句重复/碎句）")
    pr.add_argument("action", nargs="?", default="check", help="check（默认）")
    pr.add_argument("--file", default="", help="要检查的文件")
    pr.add_argument("--json", action="store_true", help="JSON 输出")
    st.add_argument("--json", action="store_true",
                    help="机读输出：每个数值自带 label 与 definition")
    st.add_argument("--cases", required=True, type=Path, help="用例文件（YAML）")
    st.add_argument("--rules-root", default=".", type=Path, help="规则目录的基准路径")
    st.add_argument("--require-all", action="store_true", default=True,
                    help="要求规则目录里每条规则都有用例（默认开）")
    st.add_argument("--no-require-all", dest="require_all", action="store_false")

    args = ap.parse_args(argv)

    try:
        if args.cmd == "dual-run":
            return _cmd_dual_run(args)

        if args.cmd == "evidence-v2":
            return _cmd_evidence_v2(args)

        if args.cmd == "token":
            return _cmd_token(args)

        if args.cmd == "smoke":
            return _cmd_smoke(args)

        if args.cmd == "owasp":
            import json as _json
            from .owasp import evaluate
            root = Path(args.root)
            if not root.is_dir():
                print(f"仓根不存在：{root}", file=sys.stderr)
                return 2
            report = evaluate(root, with_credentials=not args.no_cred_scan)
            if args.json:
                print(_json.dumps(report, ensure_ascii=False, indent=2))
            else:
                s = report["summary"]
                print(f"[owasp-mcp] {report['schema']} | covered {s['covered']} / "
                      f"partial {s['partial']} / gap {s['gap']} | 机械判 {s['mechanizable']} 条")
                for r in report["rows"]:
                    print(f"  {r['id']} {r['status']:<8} {r['title']}（{r['evidence']}）")
                for f in report["findings"]:
                    print(f"  !! {f['id']} {f['file']}:{f['line']} {f['detail']}")
            return 1 if report["findings"] else 0
        if args.cmd == "triage":
            return _cmd_triage(args)

        if args.cmd == "exposure":
            return _cmd_exposure(args)

        if args.cmd == "conformance":
            return _cmd_conformance(args)

        if args.cmd == "map":
            return _cmd_map(args)

        if args.cmd == "ledger":
            return _cmd_ledger(args)

        if args.cmd == "probe":
            from .probe import main as probe_main
            extra = ["--cases", str(args.cases), "--rules-root", str(args.rules_root)]
            if args.only:
                extra += ["--only", args.only]
            if args.python:
                extra += ["--python", args.python]
            if args.gate_prefix:
                extra += ["--gate-prefix", args.gate_prefix]
            extra += (["--json"] if args.json else []) + (["--strict"] if args.strict else [])
            return probe_main(extra)

        if args.cmd == "prose":
            from .prose import check_file
            f = args.file or ""
            if not f:
                print("需要 --file <路径>", file=sys.stderr)
                return 2
            findings = check_file(f)
            if args.json:
                print(__import__("json").dumps({"file": f, "verdict": "fail" if findings else "pass",
                                                "findings": findings}, ensure_ascii=False, indent=2))
            else:
                print(f"[prose] {f}: {'FAIL' if findings else 'PASS'}")
                for fd in findings:
                    print(f"  - {fd['code']}: {fd['detail']}")
            return 1 if findings else 0
        if args.cmd == "selftest":
            return _cmd_selftest(args)

        if args.cmd == "baseline-write":
            if args.ci and args.allow_growth:
                print("CI 下不允许 --allow-growth（人手开关不能进无人值守）", file=sys.stderr)
                return EXIT_TOOL_ERROR
            results = run_rules(args.rules, args.root, args.platform, _allow_exec(args),
                                getattr(args, "include_experimental", False),
                                getattr(args, "hostname", None),
                                getattr(args, "rev", None) or "HEAD",
                                getattr(args, "range", None) or "")
            cur = _keys(results, _granularity(args.rules))
            if not cur and not args.allow_empty:
                # 「写了 0 个键」几乎总是参数或路径出错（实测：--rule 被当成 --rules 的缩写，
                # 目录变成不存在的路径，于是静默写出空基线还返回 0）。
                print("拒绝写入：0 个键。规则目录是否为空/路径是否写错？"
                      "（确要写空基线请加 --allow-empty）", file=sys.stderr)
                return EXIT_TOOL_ERROR
            old = bl_mod.load(args.out)
            d = bl_mod.diff(old, cur)
            if d.pure_growth and not args.allow_growth:
                print(f"拒绝写入：纯增长（fixed=0, new={len(d.new)}）", file=sys.stderr)
                print("  「一条都没修，只是账单变长」——要写必须显式 --allow-growth", file=sys.stderr)
                print("  " + d.render(), file=sys.stderr)
                return EXIT_BLOCKING
            bl_mod.save(args.out, cur, args.reason)
            print(f"written {len(cur)} key(s) -> {args.out}")
            print("  " + d.render())
            return EXIT_OK

        if args.cmd == "shadow":
            digest = shadow_mod.rules_digest(args.rules)
            if args.require:
                if getattr(args, "by_rule", False):
                    per = shadow_mod.promotion_by_rule(args.ledger, args.require, args.rules)
                    promoted = [r for r, v in per.items() if v.ok]
                    print(f"== 分批切换判据 | {len(promoted)}/{len(per)} 条规则可掌权 "
                          f"（需每条连续 {args.require} 个正向零分歧单元格）")
                    for rule, v in per.items():
                        print(("  PROMOTE " if v.ok else "  HOLD    ") + f"{rule} · {v.reason}")
                        if getattr(args, "verbose", False):
                            print(v.render())
                    # 分批语义：只要有规则可掌权就给 OK；全 HOLD 才是阻塞。
                    # 逐条状态已打印， caller 自行决定放哪条（ROADMAP 建议 4）。
                    return EXIT_OK if promoted else EXIT_BLOCKING
                if getattr(args, "quartet", False):
                    verdict = shadow_mod.promotion_quartet(
                        args.ledger, args.require, digest,
                        rules_dir=args.rules, need_rules=getattr(args, "need_rules", 1))
                else:
                    verdict = shadow_mod.promotion_detail(args.ledger, args.require, digest)
                print(("PROMOTE " if verdict.ok else "HOLD    ") + verdict.reason)
                if getattr(args, "verbose", False):
                    print(verdict.render())
                return EXIT_OK if verdict.ok else EXIT_BLOCKING
            results = run_rules(args.rules, args.root, args.platform, _allow_exec(args),
                                getattr(args, "include_experimental", False),
                                getattr(args, "hostname", None),
                                getattr(args, "rev", None) or "HEAD",
                                getattr(args, "range", None) or "")
            if args.rule:
                results = [r for r in results if r.rule_id in args.rule]
            # 超时口径（失败记账 §5 建议 5）：显式 --timeout 时按类别/样本定阈值并落库；
            # 否则沿用旧默认，保证不传新 flag 时逐条等价。
            timeout_s = getattr(args, "ref_timeout_s", 0) or 300
            basis = ""
            if getattr(args, "ref_timeout_s", 0):
                # 成功样本从台账现取：只用 status=PASS（成功那次），不用失败样本。
                past = shadow_mod.load(args.ledger)
                ok_rows = [r for r in past if r.status == "PASS" and r.duration_ms > 0]
                durations = [r.duration_ms for r in ok_rows]
                timeout_s, basis = shadow_mod.resolve_timeout(
                    getattr(args, "timeout_category", "medium"), durations,
                    window_days=getattr(args, "timeout_window_days", 0),
                    samples=[(r.at, r.duration_ms) for r in ok_rows])
                print(f"shadow: timeout={timeout_s}s（{basis}）")
            attempt = 1
            passed_after_retry = False
            duration_ms = 0
            if getattr(args, "retry", False):
                import time as _time
                t0 = _time.monotonic()
                code, out, attempt, passed_after_retry, duration_ms = \
                    shadow_mod.run_reference_with_retry(
                        args.reference_cmd, args.root, timeout_s=timeout_s,
                        max_retries=getattr(args, "max_retries", shadow_mod.MAX_RETRIES))
            else:
                import time as _time
                t0 = _time.monotonic()
                code, out = shadow_mod.run_reference(args.reference_cmd, args.root, timeout_s)
                duration_ms = int((_time.monotonic() - t0) * 1000)
            truncated = shadow_mod.looks_truncated(out)
            if truncated:
                # 不静默少算：作废，并把「怎么修」写进 note（加 --list-all）
                code = 3
            import re as _re
            rx = _re.compile(args.reference_regex)
            ref = set()
            matched_lines = 0
            for line in out.splitlines():
                m = rx.match(line)
                if m:
                    matched_lines += 1
                    ref.add((m.group(1).replace("\\", "/"), int(m.group(2))))
            # 格式漂移自检：参照自己会打印 "blocking N"。解析出的条数与它对不上，
            # 说明输出格式变了（加一列、换分隔符），而 only_ref 会静默变成 0 ——
            # 那是最危险的情形：看起来「完全对齐」。
            import re as _re2
            m_rep = _re2.search(r"blocking (\d+)", out)
            reported = int(m_rep.group(1)) if m_rep else -1
            parse_mismatch = reported > 0 and matched_lines != reported
            # 与 run 共用 aggregate()：同一个模块里两套合成规则，
            # 会让 ledger 记的 cand_exit 与用户看到的退出码不一致（实测 PASS+SKIP：0 vs 3）。
            cand_code = aggregate(results)[1] if results else EXIT_INCOMPLETE
            rule_arg = ",".join(args.rule)
            # 负向对照（Scientist）：同一份参照跑两遍，第二遍当 candidate。
            # 若比对器连它都报分歧，说明 (path,line) 归一化自身有 bug。
            if getattr(args, "negative_control", False):
                nc_code, nc_out = shadow_mod.run_reference(
                    args.reference_cmd, args.root, timeout_s)
                nc_lines = set()
                for line in nc_out.splitlines():
                    m = rx.match(line)
                    if m:
                        nc_lines.add((m.group(1).replace("\\", "/"), int(m.group(2))))
                nc_rec = shadow_mod.negative_control_record(
                    ref, nc_lines, args.root, digest, rule="negative-control")
                shadow_mod.append(args.ledger, nc_rec)
                print(f"shadow: negative_control diverged={nc_rec.diverged}"
                      + ("  ← 比对器自身有分歧，整套证据作废" if nc_rec.diverged else ""))
            rec = shadow_mod.compare(
                results, code, ref, args.root, digest, cand_code,
                rule=rule_arg, reported=reported, parsed=matched_lines,
                timeout_s=timeout_s if getattr(args, "ref_timeout_s", 0) else 0,
                timeout_basis=basis, duration_ms=duration_ms)
            # 单规则摘要：用于判断「这条证据是否还对应当前这版规则」
            if args.rule:
                rec.rule_digest = shadow_mod.rule_digest(args.rules, rule_arg)
                rec.digest_version = shadow_mod.RULE_DIGEST_VERSION
            rec.attempt = attempt
            rec.passed_after_retry = passed_after_retry
            if parse_mismatch:
                rec.control_ok = False
                rec.void_reason = "parse_mismatch"
                rec.only_dsl = rec.only_ref = rec.agree = 0
                rec.diverged = False
                rec.note = (f"参照自称 blocking {reported} 条，实际解析出 {matched_lines} 条："
                            "输出格式可能已变，本次不作数")
                shadow_mod.sync_status(rec)
            if truncated:
                rec.control_ok = False
                rec.void_reason = "truncated"
                rec.only_dsl = rec.only_ref = rec.agree = 0
                rec.diverged = False
                rec.note = "参照输出被截断（渲染上限 20 行，--list-all 无效）：只能作废"
                shadow_mod.sync_status(rec)
            if getattr(args, "note", ""):
                rec.note = args.note
            shadow_mod.append(args.ledger, rec)
            print(f"shadow: agree={rec.agree} only_dsl={rec.only_dsl} only_ref={rec.only_ref} "
                  f"cand_exit={cand_code} ref_exit={code} diverged={rec.diverged} "
                  f"parsed={rec.parsed} suspect={rec.suspect} attempt={rec.attempt}"
                  + (" retry-pass" if rec.passed_after_retry else ""))
            print(f"ledger: {args.ledger}")
            return EXIT_OK

        if args.cmd == "timestamp":
            from . import timestamp as _timestamp
            argv = [args.action, "--file", str(args.file)]
            if args.action == "request":
                argv += ["--tsa", args.tsa]
                if args.out_dir:
                    argv += ["--out-dir", str(args.out_dir)]
            else:
                argv += ["--token", str(args.token), "--attime", str(args.attime)]
                if args.cafile:
                    argv += ["--cafile", str(args.cafile)]
                if getattr(args, "chain", None):
                    argv += ["--chain", str(args.chain)]
            return _timestamp.main(argv)

        if args.cmd == "receipt":
            from . import receipt as _receipt
            argv = [args.action]
            if args.action == "record":
                argv += ["--package", args.package, "--version", args.version,
                         "--index", args.index, "--url", args.url,
                         "--verify-cmd", args.verify_cmd, "--phase", args.phase,
                         "--order-id", args.order_id, "--run-id", args.run_id,
                         "--verdict", args.verdict]
                if args.no_fetch:
                    argv.append("--no-fetch")
                if getattr(args, "orders_dir", None):
                    argv += ["--orders-dir", str(args.orders_dir)]
                if getattr(args, "require_order", False):
                    argv.append("--require-order")
                if getattr(args, "allow_verify_fail", False):
                    argv.append("--allow-verify-fail")
                if getattr(args, "tsa", ""):
                    argv += ["--tsa", args.tsa]
                for a in args.artifact:
                    argv += ["--artifact", str(a)]
                if args.sign:
                    argv.append("--sign")
                if args.identity_dir:
                    argv += ["--identity-dir", str(args.identity_dir)]
                if args.dir:
                    argv += ["--dir", str(args.dir)]
            elif args.action == "list":
                if args.dir:
                    argv += ["--dir", str(args.dir)]
                if args.json:
                    argv.append("--json")
            elif args.action == "consume-verify":
                argv += ["--receipt", str(args.receipt)]
                if args.python:
                    argv += ["--python", args.python]
                if args.workdir:
                    argv += ["--workdir", str(args.workdir)]
                if args.module:
                    argv += ["--module", args.module]
                if args.index_url:
                    argv += ["--index-url", args.index_url]
                if getattr(args, "trust", None):
                    argv += ["--trust", str(args.trust)]
                if getattr(args, "token", None):
                    argv += ["--token", str(args.token)]
                if getattr(args, "cafile", None):
                    argv += ["--cafile", str(args.cafile)]
            else:
                argv += ["--receipt", str(args.receipt)]
                for d in args.artifacts_dir:
                    argv += ["--artifacts-dir", str(d)]
                if args.trust:
                    argv += ["--trust", str(args.trust)]
                argv += ["--phase", args.phase]
            return _receipt.main(argv)

        if args.cmd == "release" and getattr(args, "action", "") == "manifest":
            from .domains import release_domain as rd
            dist = args.dist
            if not dist.is_dir():
                print(f"dist 目录不存在：{dist}", file=sys.stderr)
                return 2
            mf = rd.manifest(dist)
            st = rd.statement(mf)
            if args.json:
                import json as _json
                print(_json.dumps(st, ensure_ascii=False, indent=2))
            else:
                print(f"[release] {dist}: {len(mf['artifacts'])} 个制品；METADATA "
                      f"{mf['metadata'].get('name', '?')} {mf['metadata'].get('version', '?')}")
                for a in mf["artifacts"]:
                    print(f"  {a['kind']:<6} {a['file']:<40} {a['bytes']:>9} B  {a['sha256'][:16]}…")
            if args.check:
                root = Path(args.root) if getattr(args, "root", None) else Path(".")
                findings = rd.checks(dist, root / "pyproject.toml", root / "govrule" / "_version.py")
                for fd in findings:
                    print(f"  - {fd['code']}: {fd['detail']}")
                print("[release] checks:", "PASS" if not findings else "FAIL")
                return 1 if findings else 0
            return 0
        if args.cmd == "release":
            from . import release_health as _release
            argv = [args.action, "--package", args.package]
            if args.action == "audit":
                argv += ["--index", args.index, "--limit", str(args.limit)]
                for v in args.expect_yanked:
                    argv += ["--expect-yanked", v]
                if args.repo:
                    argv += ["--repo", str(args.repo)]
                if args.json:
                    argv.append("--json")
            else:
                argv += ["--version", args.version, "--index", args.index]
                if args.reason:
                    argv += ["--reason", args.reason]
            return _release.main(argv)

        if args.cmd == "identity":
            from . import identity as _identity
            return _identity.main([args.action,
                                   *(["--dir", str(args.dir)] if args.dir else []),
                                   *(["--name", args.name] if args.name else []),
                                   *(["--init-purpose", args.init_purpose] if getattr(args, "init_purpose", None) else []),
                                   *(["--record", str(args.record)] if args.record else []),
                                   *(["--token", str(args.token)] if getattr(args, "token", None) else []),
                                   *(["--cafile", str(args.cafile)] if getattr(args, "cafile", None) else []),
                                   *(["--chain", str(args.chain)] if getattr(args, "chain", None) else []),
                                   *(["--ca-index", str(args.ca_index)] if getattr(args, "ca_index", None) else []),
                                   *(["--trust", str(args.trust)] if args.trust else []),
                                   *(["--at", args.at] if getattr(args, "at", None) else []),
                                   *(["--check-chain"] if getattr(args, "check_chain", False) else []),
                                   *(["--purpose", args.purpose] if getattr(args, "purpose", None) else []),
                                   *sum([["--records-dir", str(x)] for x in (getattr(args, "records_dir", None) or [])], []),
                                   *(["--strict"] if getattr(args, "strict", False) else [])])

        if args.cmd == "run-list":
            from . import runs as _runs
            rows = _runs.list_records(args.dir)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                for r in rows:
                    print(f"{r['run_id']:<24} {r['order_id']:<22} {r['verdict']:<8} {r['actor']}")
            return 0

        if args.cmd == "kb":
            from . import kb as _kb
            return _kb.main([args.action, "--root", args.root, "--budget", str(args.budget)]
                            + (["--query", args.query] if args.query else [])
                            + (["--include-deprecated"] if args.include_deprecated else [])
                            + (["--walk"] if getattr(args, "walk", False) else [])
                            + (["--walk-dirs", args.walk_dirs] if getattr(args, "walk_dirs", "") else [])
                            + (["--index", str(args.index)] if getattr(args, "index", None) else []))
        if args.cmd == "flow":
            from . import flow as _flow
            return _flow.main([args.action, "--runs-dir", str(args.runs_dir),
            "--out", str(args.out),
            "--receipts-dir", str(args.receipts_dir),
            "--reason", getattr(args, "reason", "") or ""] + (["--json"] if args.json else []))


        if args.cmd == "order":
            from . import orders as _orders
            return _orders.main([args.action, *(
                ["--dir", str(args.dir)] if args.dir else []),
                *(["--title", args.title] if args.title else []),
                *(["--type", args.order_type] if args.order_type else []),
                *(["--id", args.order_id] if getattr(args, "order_id", "") else []),
                *(["--event", args.event] if args.event else []),
                *(["--note", args.note] if args.note else []),
                *(["--receipt", args.receipt] if getattr(args, "receipt", "") else []),
                *(["--receipt-dir", str(args.receipt_dir)] if getattr(args, "receipt_dir", None) else []),
                *(["--json"] if getattr(args, "json", False) else [])])

        if args.cmd == "check":
            _require_rules(args.rules)
            rules = load_rules(args.rules)
            problems: list = []
            for r in rules:
                for d in tc.check(r):
                    problems.append(d)
            if args.json:
                print(json.dumps([{"code": d.code, "path": d.path, "line": d.line,
                                   "message": d.message, "expected": d.expected, "found": d.found}
                                  for d in problems], ensure_ascii=False, indent=2))
            else:
                for d in problems:
                    print(d.render())
                print(f"check: {len(rules)} rule(s), {len(problems)} problem(s)")
            return EXIT_TOOL_ERROR if problems else EXIT_OK

        if args.cmd in {"run", "shadow", "baseline-write"} and not args.root.is_dir():
            print(f"{args.root}: 不是目录（--root 指向的判定域不存在）", file=sys.stderr)
            return EXIT_TOOL_ERROR

        if args.cmd == "list":
            for r in load_rules(args.rules):
                print(f"{r.describe()}  platforms={','.join(r.platforms)}")
            return EXIT_OK
        started_at = __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds")
        read_log: list[str] = []
        results = run_rules(args.rules, args.root, args.platform, _allow_exec(args),
                            getattr(args, "include_experimental", False),
                            getattr(args, "hostname", None),
                            getattr(args, "rev", None) or "HEAD",
                            getattr(args, "range", None) or "",
                            read_log=read_log)
        if getattr(args, "rule", None):
            results = [r for r in results if r.rule_id in args.rule]
        if not getattr(args, "include_experimental", False):
            skipped = [r.rule_id for r in load_rules(args.rules)
                       if getattr(r, "status", "active") == "experimental"]
            if skipped:
                # 不静默跳过：读者看到「9 rule(s)」而目录里有 10 个文件时会以为漏了
                # 走 stderr：--json 是机器可读输出，混一行中文提示会让消费者解析失败
                print(f"  （跳过 experimental：{', '.join(skipped)}；"
                      f"需要时加 --include-experimental）", file=sys.stderr)
    except DiagnosticError as e:
        # 出错也要留机读信封：否则 CI 拿到的只有 stderr 文本和 exit 2，
        # 无法区分「规则写错」与「没问题」。SARIF 侧同时置 executionSuccessful=false。
        print(e.render_all(), file=sys.stderr)
        envelope = {
            "root": str(getattr(args, "root", "")),
            "platform": getattr(args, "platform", "nt"),
            "verdict": "unknown",
            "exit": EXIT_TOOL_ERROR,
            "exit_reason": "tool_error",
            "counts": {"pass": 0, "fail": 0, "unknown": 0, "skip": 0},
            "error": {"kind": "diagnostic", "count": len(getattr(e, "items", []) or [])},
            "rules": [],
        }
        if getattr(args, "format", "text") == "sarif":
            print(sarif_mod.dumps_error(str(e), root=getattr(args, "root", None)))
        elif getattr(args, "json", False):
            print(json.dumps(envelope, ensure_ascii=False, indent=2))
        return EXIT_TOOL_ERROR

    stale_note = ""
    if args.baseline:
        if args.ci and args.pass_on_stale:
            print("CI 下不允许 --pass-on-stale", file=sys.stderr)
            return EXIT_TOOL_ERROR
        base = bl_mod.load(args.baseline)
        cur = _keys(results, _granularity(args.rules))
        # warn 也要能封存：否则 600 条存量 warn 每次刷屏，等于没报。
        sealed = 0
        for r in results:
            keep = []
            for w in r.warned:
                if (r.rule_id, w.path, w.line) in base.keys:
                    sealed += 1
                else:
                    keep.append(w)
            r.warned = keep
        if sealed:
            print(f"baseline: {sealed} 条 warn 已封存（存量不计入报告）")
        # 只跟「本次真正跑过的规则」比：否则用 --rule 只跑一条时，
        # 基线里其它规则的键会被算成「已修复」，报出一堆假 stale。
        ran = {r.rule_id for r in results}
        scoped = bl_mod.Baseline(keys={k for k in base.keys if k[0] in ran},
                                 meta=base.meta)
        skipped_rules = {k[0] for k in base.keys} - ran
        d = bl_mod.diff(scoped, cur)
        if skipped_rules:
            print(f"baseline: {len(skipped_rules)} 条规则的基线未参与比较（本次未运行）")
        if d.fixed:
            print(f"baseline: -fixed {len(d.fixed)}")
        if d.new:
            print(f"baseline: +new {len(d.new)}")
        for r in results:
            r.findings = [f for f in r.findings if (r.rule_id, f.path, f.line) not in base.keys]
            if r.verdict is Verdict.FAIL and not r.findings:
                r.verdict = Verdict.PASS
        if d.fixed and not d.new:
            stale_note = "stale keys are fixed; rewrite the baseline to shrink it"
        if d.fixed and args.pass_on_stale and not args.ci:
            stale_note += " (pass-on-stale)"

    verdict, code = aggregate(results)

    if args.baseline and d.fixed and not args.pass_on_stale:
        print(f"baseline stale: {len(d.fixed)} key(s) no longer occur -> exit 1（过期账单必须销账）",
              file=sys.stderr)
        code = EXIT_BLOCKING

    record_dir = getattr(args, "record_dir", None)
    # 带订单号却没给记录目录 ⇒ 这次执行不会被留痕，订单永远停在 draft。
    # 实测踩过（2026-11-29 发 2.5.14）：`--order-id` 照收，run-list 里查不到，
    # 只能靠人事后对账发现。这里必须出声，且不改变退出码（判据本身没失败）。
    if getattr(args, "order_id", "") and not record_dir:
        print("warning: 传了 --order-id 但没给 --record-dir —— 本次执行不会被留痕，"
              "订单无法推进（交付链路要求可追溯）", file=sys.stderr)
    if record_dir:
        from . import runs as _runs
        rec = _runs.build("run", args.root, args.rules, results, code,
                          verdict.value, started_at,
                          order_id=getattr(args, "order_id", ""),
                          parent_run_id=getattr(args, "parent_run_id", ""),
                          materials=getattr(args, "material", []) or [],
                          read_paths=read_log,
                          produced=getattr(args, "produce", []) or [],
                          reason=getattr(args, "reason", "") or "",
                          reused=getattr(args, "reused", False))
        if getattr(args, "sign", False):
            from . import identity as _identity
            rec = _identity.sign(rec, getattr(args, "identity_dir", None))
        print(f"run-record: {_runs.write(record_dir, rec)}", file=sys.stderr)

    if getattr(args, "format", "text") == "sarif":
        print(sarif_mod.dumps(results, args.root))
        return code

    if args.json:
        counts = {"pass": 0, "fail": 0, "unknown": 0, "skip": 0}
        for r in results:
            counts[r.verdict.value] = counts.get(r.verdict.value, 0) + 1
        # 只在退出码上给一个数字，消费者得反推「为什么」：把原因显式写出来。
        reason = ("blocking" if any(r.verdict is Verdict.FAIL for r in results)
                  else "incomplete" if any(r.verdict is Verdict.UNKNOWN for r in results)
                  else "ok" if any(r.verdict is Verdict.PASS for r in results)
                  else "incomplete")
        print(json.dumps({
            "root": str(args.root),
            "platform": args.platform,
            "verdict": verdict.value,
            "exit": code,
            "exit_reason": reason,
            "counts": counts,
            "rules": [
                {
                    "rule": r.rule_id,
                    "verdict": r.verdict.value,
                    "scanned": r.scanned,
                    "matched": r.matched,
                    "examined": r.extracted,
                    "findings": [f.render() for f in r.findings],
                    # severity=warn 规则的命中：报告但不阻断。曝光统计要用到它——
                    # 「命中」是判据发出的信号，不该因 severity 分流而蒸发（2026-12-06）。
                    "warned": [f.render() for f in r.warned],
                    "note": r.note,
                }
                for r in results
            ],
        }, ensure_ascii=False, indent=2))
        return code

    for r in results:
        print(r.summary())
        if not args.quiet:
            for f in r.findings[:args.max_findings]:
                print("  " + f.render())
            if len(r.findings) > args.max_findings:
                print(f"  ... 另有 {len(r.findings) - args.max_findings} 条未显示（判定与退出码仍按全量）")
            if r.note:
                print("  note: " + r.note)
    total_scanned = sum(r.scanned for r in results)
    total_findings = sum(len(r.findings) for r in results)
    print(f"== {args.root} | {len(results)} rule(s) | scanned {total_scanned} | "
          f"blocking {total_findings} | verdict {verdict.value} | exit {code}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
