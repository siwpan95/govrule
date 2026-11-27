"""一次性重建影子台账（单进程，避免并发写）。

用法（路径全部由参数传入，脚本本身不含任何机器路径）：

    python evidence/rebuild_ledger.py --fleet <发布区根> --ledger <台账> \
        --python <带 allin-governance 的解释器> --gate <g01 门禁脚本>

流程：对每个工作树跑一次 shadow；若该仓最新记录的 only_ref > 0，则带
`--note class:LIVE_MACHINE_PATH` 重跑一次（同一仓以最新记录为准）。
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def run(repo: Path, args, note: str = "") -> None:
    cmd = [args.python, "-m", "govrule", "shadow", "--rules", "rules", "--root", str(repo),
           "--rule", "g01.dead-root", "--reference-cmd", f"{args.python} {args.gate} --root .",
           "--ledger", args.ledger]
    if note:
        cmd += ["--note", note]
    subprocess.run(cmd, cwd=Path(__file__).resolve().parent.parent, capture_output=True, timeout=300)


def last_record(ledger: Path) -> dict:
    lines = ledger.read_text(encoding="utf-8").strip().splitlines()
    return json.loads(lines[-1]) if lines else {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fleet", required=True, type=Path, help="发布区根目录")
    ap.add_argument("--ledger", required=True, type=Path)
    ap.add_argument("--python", required=True, help="带 allin-governance 的解释器路径")
    ap.add_argument("--gate", required=True, help="参照门禁脚本路径")
    args = ap.parse_args(argv)

    if args.ledger.exists():
        # 绝不 unlink：整份重建会静默替换历史，事后无法从 diff 里看出「少了什么」。
        # 改为归档旧文件（带时间戳），新台账另起——历史留着，删除因此是**可见的**。
        import datetime as _dt
        stamp = _dt.datetime.now().strftime("%Y%m%dT%H%M%S")
        archive = args.ledger.with_name(f"{args.ledger.name}.{stamp}.bak")
        args.ledger.rename(archive)
        print(f"旧台账已归档：{archive.name}（未删除）", file=sys.stderr)
    repos = sorted(p for p in args.fleet.iterdir()
                   if (p / ".git").exists() and p.name != "govrule")
    for repo in repos:
        try:
            run(repo, args)
            if last_record(args.ledger).get("only_ref", 0) > 0:
                run(repo, args, "class:LIVE_MACHINE_PATH")
        except subprocess.TimeoutExpired:
            print(f"timeout {repo.name}", file=sys.stderr)
        print(".", end="", flush=True)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
