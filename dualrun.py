"""双跑对照器：DSL 规则 ⇄ Python 门禁，比 `(path, line)` 集合与退出码。

这是迁移期唯一可信的判据（报告 §6.3）：不看“看起来对不对”，只比两次运行的结果集。
**分歧不是失败，是需求单**——每一处分歧要么归到「DSL 缺抽象」，要么判定为
「Python 侧的特例」，两者都要留痕。

M0 的已知限制（必须写在输出里，不能让人自己去发现）：
    `code` 在 Python 侧是 74 个自由字面量，没有稳定标识，所以只能比 `(path, line)`。
    这能抓漏报与错位，抓不住「同类问题被归到不同 kind」。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from govrule.cli import run_rules  # noqa: E402

BLOCK_RE = re.compile(r"^  BLOCK (.+):(\d+): ")
SUMMARY_RE = re.compile(r"scanned (\d+) file\(s\); blocking (\d+)")


@dataclass
class Side:
    name: str
    exit_code: int
    scanned: int
    findings: set[tuple[str, int]] = field(default_factory=set)


def run_python_gate(gate: Path, root: Path, extra: list[str]) -> Side:
    proc = subprocess.run(
        [sys.executable, str(gate), "--root", str(root), *extra],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    findings: set[tuple[str, int]] = set()
    scanned = -1
    for line in proc.stdout.splitlines():
        m = BLOCK_RE.match(line)
        if m:
            findings.add((m.group(1).replace("\\", "/"), int(m.group(2))))
            continue
        s = SUMMARY_RE.search(line)
        if s:
            scanned = int(s.group(1))
    return Side("python", proc.returncode, scanned, findings)


DOC_EXT = (".md", ".csv", ".yml", ".yaml", ".txt", ".rst", ".json")


def classify(path: str, text: str) -> str:
    """把「DSL 多报」粗分几类。用途是分工单，不是下结论。"""
    if "://" in text:
        return "URL 里的 ://"
    if path.lower().endswith(DOC_EXT):
        return "文档/数据文件正文"
    if text.strip().startswith("#") or text.strip().startswith("//"):
        return "注释"
    if "\\n" in text or "\\\\" in text:
        return "字符串里的转义伪影"
    return "代码里的真实路径"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rules", type=Path, default=Path(__file__).parent / "rules")
    ap.add_argument("--gate", type=Path, required=True, help="对应的 Python 门禁脚本")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--gate-arg", action="append", default=[], help="传给 Python 门禁的额外参数")
    ap.add_argument("--platform", default="nt")
    ap.add_argument("--rule", action="append", default=[], help="只比较这些规则（默认全部）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    results = run_rules(args.rules, args.root, args.platform)
    if args.rule:
        results = [r for r in results if r.rule_id in args.rule]
    dsl = Side("dsl", 0 if all(r.verdict.value == "pass" for r in results) else 1,
               sum(r.scanned for r in results),
               {(f.path, f.line) for r in results for f in r.findings})
    py = run_python_gate(args.gate, args.root, args.gate_arg)

    only_dsl = dsl.findings - py.findings
    only_py = py.findings - dsl.findings

    # 域外命中单列：Python 判了、但落在本规则声明域之外 —— 这是 scope 差异，不是漏报。
    in_scope = _scope_paths(args.rules, args.root, args.rule, args.platform)
    out_of_scope = {p for p in only_py if p[0] not in in_scope}
    missed = only_py - out_of_scope
    both = dsl.findings & py.findings

    payload = {
        "root": str(args.root),
        "dsl": {"exit": dsl.exit_code, "scanned": dsl.scanned, "findings": len(dsl.findings)},
        "python": {"exit": py.exit_code, "scanned": py.scanned, "findings": len(py.findings)},
        "agree": len(both),
        "only_dsl": len(only_dsl),
        "only_python": len(only_py),
        "out_of_scope": len(out_of_scope),
        "missed_in_scope": len(missed),
        "agreement_rate": round(len(both) / max(1, len(both | py.findings | dsl.findings)), 3),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"root          {args.root}")
    print(f"dsl           exit={dsl.exit_code} scanned={dsl.scanned} findings={len(dsl.findings)}")
    print(f"python        exit={py.exit_code} scanned={py.scanned} findings={len(py.findings)}")
    print(f"agree         {len(both)}")
    print(f"only dsl      {len(only_dsl)}")
    print(f"only python   {len(only_py)}  (域外 {len(out_of_scope)} / 域内漏报 {len(missed)})")
    print(f"agreement     {payload['agreement_rate']:.1%}")
    print("\n# M0 限制：只能比 (path, line)，不能比 code —— Python 侧没有稳定 code")

    if only_dsl:
        buckets: dict[str, int] = {}
        for path, line in sorted(only_dsl, key=lambda x: (x[0], x[1])):
            text = _text_at(args.root / path, line)
            buckets[classify(path, text)] = buckets.get(classify(path, text), 0) + 1
        print("\n## only dsl（DSL 多报）按形态归类")
        for k, v in sorted(buckets.items(), key=lambda kv: -kv[1]):
            print(f"  {v:4d}  {k}")
        print("  样例：")
        for path, line in sorted(only_dsl, key=lambda x: (x[0], x[1]))[:5]:
            print(f"    {path}:{line}  {_text_at(args.root / path, line)[:80]}")

    if only_py:
        print("\n## only python（DSL 漏报）")
        for path, line in sorted(only_py, key=lambda x: (x[0], x[1]))[:10]:
            print(f"    {path}:{line}  {_text_at(args.root / path, line)[:80]}")

    return 0


def _scope_paths(rules_dir: Path, root: Path, rule_ids: list[str], platform: str) -> set[str]:
    """取规则声明的判定域（文件名集合）。未声明 = 空集，不是全部。"""
    from govrule.cli import load_rules
    from govrule.facts import Repo
    repo = Repo(root)
    acc: set[str] = set()
    for r in load_rules(rules_dir):
        if rule_ids and r.rule_id not in rule_ids:
            continue
        if r.scope:
            acc.update(repo.files(r.scope.pattern, r.scope.exclude))
    return acc


def _text_at(path: Path, line: int) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[line - 1].strip() if 0 < line <= len(lines) else ""
    except OSError:
        return ""


if __name__ == "__main__":
    raise SystemExit(main())
