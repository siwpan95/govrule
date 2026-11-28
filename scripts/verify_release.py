#!/usr/bin/env python
"""发布后自检：按版本挑回执，跑 consume-verify。

存在理由：调研结论是「独立 verify 命令会死，安装即验证才活」。
所以把验证放进发布流水，而不是等人想起来。

用法：
  python scripts/verify_release.py --version 1.14.0 --trust ../agent/trust/keys \
      --token evidence/timestamps/<sha>.tsr --cafile ../agent/trust/ca/digicert-root-g4.pem
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def find_receipt(version: str) -> Path | None:
    d = ROOT / "evidence" / "receipts"
    if not d.is_dir():
        return None
    best, best_at = None, ""
    for p in sorted(d.glob("*.json")):
        if p.name.endswith(".consume.json"):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                               # noqa: BLE001
            continue
        if (data.get("subject") or {}).get("version") != version:
            continue
        at = data.get("at", "")
        if at >= best_at:
            best, best_at = p, at
    return best


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--trust", required=True, type=Path)
    ap.add_argument("--token", type=Path, default=None)
    ap.add_argument("--cafile", type=Path, default=None)
    ap.add_argument("--python", default=None)
    args = ap.parse_args(argv)

    rec = find_receipt(args.version)
    if rec is None:
        print(f"[SKIP] {args.version} 没有回执——发布后验证缺证据，不算通过", file=sys.stderr)
        return 2

    cmd = [sys.executable, "-m", "govrule", "receipt", "consume-verify",
           "--receipt", str(rec), "--trust", str(args.trust)]
    if args.python:
        cmd += ["--python", args.python]
    if args.token:
        cmd += ["--token", str(args.token)]
    if args.cafile:
        cmd += ["--cafile", str(args.cafile)]
    print(f"[run] {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


if __name__ == "__main__":
    raise SystemExit(main())
