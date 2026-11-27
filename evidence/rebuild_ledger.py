"""一次性重建影子台账（单进程，避免并发写）。

流程：对每个工作树跑一次 shadow；若该仓最新记录的 only_ref > 0，则带
`--note class:LIVE_MACHINE_PATH` 重跑一次（同一仓以最新记录为准）。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"G:\repos")
LEDGER = Path(r"G:\repos\govrule\evidence\shadow-ledger.jsonl")
PY = r"G:\repos\allin\.venv\Scripts\python.exe"
GATE = r"G:\repos\allin-governance\src\allin_governance\_gatesuite\gates\g01_paths.py"


def run(root: Path, note: str = "") -> None:
    cmd = [PY, "-m", "govrule", "shadow", "--rules", "rules", "--root", str(root),
           "--rule", "g01.dead-root", "--reference-cmd", f"{PY} {GATE} --root .",
           "--ledger", str(LEDGER)]
    if note:
        cmd += ["--note", note]
    subprocess.run(cmd, cwd=r"G:\repos\govrule", capture_output=True, timeout=300)


def last_record() -> dict:
    lines = LEDGER.read_text(encoding="utf-8").strip().splitlines()
    return json.loads(lines[-1]) if lines else {}


def main() -> int:
    if LEDGER.exists():
        LEDGER.unlink()
    repos = sorted(p for p in ROOT.iterdir() if (p / ".git").exists() and p.name != "govrule")
    for repo in repos:
        try:
            run(repo)
            if last_record().get("only_ref", 0) > 0:
                run(repo, "class:LIVE_MACHINE_PATH")
        except subprocess.TimeoutExpired:
            print(f"timeout {repo.name}", file=sys.stderr)
        print(".", end="", flush=True)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
