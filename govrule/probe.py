"""差分探针：用 Python 门禁当「第二实现」，校验声明式规则没跑偏。

为什么要它
----------
govrule 的规则是声明式重写，Python 门禁（`allin-governance._gatesuite.gates`）是参照实现。
两边各自有自测，但**同一份夹具喂给两个实现**这件事此前没人做：规则漂移时，
两边的自测都可能绿——因为它们各测各的样例。

方法：差分测试（differential testing / back-to-back）。把 govrule 自测用例的夹具
原样落盘、`git init` 后交给 Python 门禁跑，比较「红/绿」是否一致。第二实现是
**伪预言机**（pseudo-oracle）：一致不代表都对，但分歧一定有一边错，且给出了具体输入。

口径
----
* 只用**同一份**夹具：落盘逻辑共用 `selftest.materialize`，不复制第二份；
* 门禁 exit 3（环境错）或规则无对应实现 ⇒ `n/a`，不计入分母 —— 没跑不等于通过；
* 两类分歧分开报：
  - `gate-miss`：govrule 判红、门禁判绿 —— **门禁漏了**（或规则过严）；
  - `gate-extra`：govrule 判绿、门禁判红 —— 门禁更严（或规则漏了）。
* 默认只报告（exit 0）；`--strict` 才把分歧当失败 —— 夹具是为 govrule 设计的，
  拿它审门禁属「借来的样例」，先看清分歧再决定谁该改。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .evaluator import evaluate
from .facts import Repo
from .selftest import _load_rules, load_manifest, materialize
from .values import Verdict

#: 规则 → Python 门禁模块。**显式列，不按前缀猜**：`g15.index-bijection` 与
#: Python 的 `g15_docs_contract` 不是同一件事，按前缀猜会造出假分歧。
GATE_MODULES = {
    "g01.dead-root": "g01_paths",
    "g03.credentials": "g03_credentials",
    "g03b.encoded-credentials": "g03_credentials",
    "g05.big-file": "g05_hygiene",
    "g19.command-targets": "g19_docs_refs",
}

#: 没有对照实现的规则：不是「漏测」，而是**另一边根本没有这条判据**。
#: 如实列出来，比让它们从报告里消失更有信息量。
NO_COUNTERPART = {
    "g19.links-resolve": "门禁只判带顶层前缀的 path-ref；裸相对链接（`[A](missing.md)`）不在其判定面",
    "g08-deletion-evidence": "门禁要读 git 提交历史；夹具是无历史的临时仓，不可比",
}

DEFAULT_PREFIX = "allin_governance._gatesuite.gates"

#: 夹具是临时目录，某些门禁默认还会扫「机器本地明文源」（父目录/家目录），
#: 那部分与夹具无关。这里按模块声明「只判 root」的开关，而不是统一加参数。
EXTRA_ARGS = {"g03_credentials": ["--no-machine-plaintext"]}


def _default_python() -> str:
    env = os.environ.get("ALLIN_PYTHON")
    if env:
        return env
    repos = Path(__file__).resolve().parents[2]
    for rel in ("allin/.venv/Scripts/python.exe", "allin/.venv/bin/python"):
        cand = repos / rel
        if cand.exists():
            return str(cand)
    return sys.executable


def _gate(python: str, prefix: str, module: str, root: Path) -> dict:
    """跑一道 Python 门禁，区分**发现**与**阻断**。

    `warned` 是门禁里与 govrule `severity=warn` 对齐的通道：只出现 WARN 不算阻断。
    差分必须分两层比——只比退出码会把「两边都看见、都不拦」误判成「都没看见」。
    """
    try:
        proc = subprocess.run(
            [python, "-m", f"{prefix}.{module}", "--root", str(root), "--quiet",
             *EXTRA_ARGS.get(module, [])],
            capture_output=True, text=True, timeout=300,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"state": "error", "detail": f"{type(exc).__name__}: {exc}",
                "detected": False, "blocked": False}
    out = (proc.stdout or "") + (proc.stderr or "")
    lines = [ln for ln in out.splitlines() if ln.strip()]
    detail = lines[0][:90] if lines else ""
    blocked = any(ln.strip().startswith("BLOCK ") for ln in lines) or proc.returncode == 1
    # `--quiet` 只打汇总行，WARN 明细被吞掉；所以在**整段输出**里认 `warned N`。
    # 只认 WARN 行、或只搜被截断的 detail，都会把「有告警」判成「没看见」——差分结论直接反了。
    m = re.search(r"warned (\d+)", out)
    warned = any(ln.strip().startswith("WARN ") for ln in lines) or bool(m and int(m.group(1)))
    if proc.returncode not in (0, 1):
        return {"state": "env", "detail": f"exit {proc.returncode}：{detail}",
                "detected": False, "blocked": False}
    return {"state": "fail" if blocked else ("warn" if warned else "pass"),
            "detail": detail, "detected": blocked or warned, "blocked": blocked}


def _git_init(root: Path) -> str:
    """门禁走 `git ls-files` 取判定面；不 init 会直接 exit 3（ENV），不是判据结论。"""
    try:
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True,
                       capture_output=True, text=True, timeout=60)
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True,
                       capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{type(exc).__name__}: {exc}"
    return ""


def run(cases_path: Path, rules_root: Path, *, python: str, prefix: str,
        only: str = "") -> dict:
    manifest = load_manifest(cases_path)
    rows = []
    for case in manifest.cases:
        module = GATE_MODULES.get(case.rule)
        if not module or (only and only not in case.rule):
            continue
        rules_dir = (rules_root / case.rules_dir).resolve()
        try:
            rules = _load_rules(rules_dir)
        except Exception as exc:                     # noqa: BLE001
            rows.append({"case": case.case_id, "rule": case.rule, "gate": module,
                         "govrule": "load-error", "gate_verdict": "n/a",
                         "kind": "n/a", "detail": str(exc)[:100]})
            continue
        target = next((r for r in rules if r.rule_id == case.rule), None)
        if target is None:
            rows.append({"case": case.case_id, "rule": case.rule, "gate": module,
                         "govrule": "missing", "gate_verdict": "n/a",
                         "kind": "n/a", "detail": "规则未找到"})
            continue
        with tempfile.TemporaryDirectory(prefix="govrule-probe-") as tmp:
            root = Path(tmp)
            materialize(case, root)
            err = _git_init(root)
            if err:
                rows.append({"case": case.case_id, "rule": case.rule, "gate": module,
                             "govrule": evaluate(target, Repo(root, hostname=case.hostname,
                                                             deletions=case.deletions),
                                                 case.platform).verdict.value,
                             "gate_verdict": "n/a", "kind": "n/a",
                             "detail": f"git init 失败：{err}"})
                continue
            result = evaluate(target, Repo(root, hostname=case.hostname,
                                           deletions=case.deletions), case.platform)
            gate = _gate(python, prefix, module, root)

        # govrule 的 `severity warn` 让诊断进 `findings` 但带 `severity='warning'`；
        # 判「是否阻断」要看 severity，不能看列表非空（否则 warn 规则会被算成阻断）。
        gov_blocked = any(getattr(f, "severity", "error") == "error" for f in result.findings)
        gov_detected = bool(result.findings or result.warned)
        gov_state = "fail" if gov_blocked else ("warn" if gov_detected else "pass")
        if gate["state"] in ("env", "error"):
            kind, why = "n/a", gate["detail"]
        elif gov_detected != gate["detected"]:
            kind = "detect-miss" if gov_detected else "detect-extra"
            why = ("govrule 看见了，门禁没看见" if gov_detected
                   else "门禁看见了，govrule 没看见")
        elif gov_blocked != gate["blocked"]:
            kind, why = "block-mismatch", "发现一致，但一个拦一个不拦"
        elif gov_state == gate["state"] == "warn":
            kind, why = "agree", "两边都只告警（非阻断）"
        elif gov_blocked:
            kind, why = "agree", "两边都阻断"
        else:
            kind, why = "agree", "两边都干净"
        rows.append({"case": case.case_id, "rule": case.rule, "gate": module,
                     "govrule": gov_state, "gate_verdict": gate["state"],
                     "kind": kind, "detail": f"{why}｜{gate['detail']}"[:160]})
    skipped = []
    for case in manifest.cases:
        why = NO_COUNTERPART.get(case.rule)
        if why and (not only or only in case.rule) and case.rule not in {x["rule"] for x in skipped}:
            skipped.append({"rule": case.rule, "why": why, "cases": 0})
    for item in skipped:
        item["cases"] = sum(1 for c in manifest.cases if c.rule == item["rule"])
    return {"cases": str(cases_path), "rules": str(rules_root), "python": python,
            "gate_prefix": prefix, "rows": rows, "no_counterpart": skipped}


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="govrule probe",
                                 description="差分探针：同一份夹具喂给 Python 门禁，比红绿")
    ap.add_argument("--cases", type=Path, default=Path("selftest/cases.yml"))
    ap.add_argument("--rules-root", default=".", type=Path)
    ap.add_argument("--python", default=_default_python(), help="跑门禁的解释器（默认 allin 的 venv）")
    ap.add_argument("--gate-prefix", default=DEFAULT_PREFIX)
    ap.add_argument("--only", default="", help="只跑某个规则（子串）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="有分歧即 exit 1（默认只报告）")
    args = ap.parse_args(argv)

    if not args.cases.is_file():
        print(f"{args.cases}: 用例文件不存在", file=sys.stderr)
        return 2
    data = run(args.cases, args.rules_root, python=args.python,
               prefix=args.gate_prefix, only=args.only)
    rows = data["rows"]
    miss = [r for r in rows if r["kind"] in ("gate-miss", "detect-miss")]
    extra = [r for r in rows
             if r["kind"] in ("gate-extra", "detect-extra", "block-mismatch")]
    na = [r for r in rows if r["kind"] == "n/a"]
    agree = [r for r in rows if r["kind"] == "agree"]

    if args.json:
        data["summary"] = {"compared": len(rows) - len(na), "agree": len(agree),
                           "gate_miss": len(miss), "gate_extra": len(extra), "n/a": len(na)}
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 1 if (args.strict and (miss or extra)) else 0

    print(f"差分探针：{len(rows)} 例 · 可比 {len(rows) - len(na)} · 一致 {len(agree)} · "
          f"门禁漏 {len(miss)} · 门禁严 {len(extra)} · n/a {len(na)}")
    for row in rows:
        flag = {"agree": "ok  ", "gate-miss": "MISS", "detect-miss": "MISS",
                "gate-extra": "EXTRA", "detect-extra": "EXTRA",
                "block-mismatch": "BLOCK", "n/a": "n/a "}[row["kind"]]
        print(f"{flag} {row['case']:<34}{row['rule']:<26}"
              f"{row['govrule']:<7}→{row['gate_verdict']:<6}{row['detail'][:70]}")
    for item in data.get("no_counterpart", []):
        print(f"无对照 {item['rule']:<26}{item['why']}（{item['cases']} 例）")
    if miss or extra:
        print("\n分歧要先判「谁对」：夹具是按 govrule 语义写的，门禁那边可能只是口径不同。")
        print("确认是判据缺口再改门禁；确认是规则过严则改规则。别为了让探针绿而放宽任何一边。")
    return 1 if (args.strict and (miss or extra)) else 0
