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
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))
from govrule.receipt import body as _body, package_version  # noqa: E402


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
        if package_version(data)[1] != version:
            continue
        at = _body(data).get("at", "")
        if at >= best_at:
            best, best_at = p, at
    return best


def pick_token(receipt: Path, token_arg: str | None) -> Path | None:
    """给回执挑配对的时间戳 token——「目录里最新那个」是错的（会 imprint 不符）。

    命名有两代：
      <receipt_id>-<UTC时间>.tsr   （早期）
      <回执文件sha256>.tsr         （内容寻址）
    做法：按两种命名收候选，再逐个用 imprint 验证，取第一个真正对得上的。
    """
    if token_arg and token_arg != "auto":
        return Path(token_arg)
    if not Path(receipt).is_file():
        return None
    d = ROOT / "evidence" / "timestamps"
    if not d.is_dir():
        return None
    rid = _body(json.loads(receipt.read_text(encoding="utf-8"))).get("receipt_id", "")
    sha = hashlib.sha256(receipt.read_bytes()).hexdigest()
    cands = sorted(d.glob(f"{sha}.tsr")) + sorted(d.glob(f"{rid}-*.tsr"))
    for cand in cands:
        r = subprocess.run([sys.executable, "-m", "govrule", "timestamp", "verify",
                            "--file", str(receipt), "--token", str(cand)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        if r.returncode == 0:
            return cand
    return None


def latest_version() -> str | None:
    """定时任务用：按回执时间取最近发布版本，而不是拿分支名当版本。"""
    d = ROOT / "evidence" / "receipts"
    best, best_at = None, ""
    for p in sorted(d.glob("*.json")):
        if p.name.endswith(".consume.json"):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                               # noqa: BLE001
            continue
        at = _body(data).get("at", "")
        if at >= best_at:
            best, best_at = package_version(data)[1], at
    return best


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=None)
    ap.add_argument("--latest", action="store_true", help="用最近一张回执的版本（定时任务）")
    ap.add_argument("--trust", required=True, type=Path)
    ap.add_argument("--token", default=None, help="token 路径或 auto（按 imprint 配对）")
    ap.add_argument("--cafile", type=Path, default=None)
    ap.add_argument("--python", default=None)
    args = ap.parse_args(argv)

    version = args.version
    if args.latest:
        version = latest_version()
    if not version:
        print("[SKIP] 无版本可验（缺 --version 且没有回执）", file=sys.stderr)
        return 2

    rec = find_receipt(version)
    if rec is None:
        print(f"[SKIP] {version} 没有回执——发布后验证缺证据，不算通过", file=sys.stderr)
        return 2

    token = pick_token(rec, args.token)
    if args.token and not token:
        print("[SKIP] 没找到与回执 imprint 匹配的 token", file=sys.stderr)
        return 2

    cmd = [sys.executable, "-m", "govrule", "receipt", "consume-verify",
           "--receipt", str(rec), "--trust", str(args.trust)]
    if args.python:
        cmd += ["--python", args.python]
    if token:
        cmd += ["--token", str(token)]
    if args.cafile:
        cmd += ["--cafile", str(args.cafile)]
    print(f"[run] {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


if __name__ == "__main__":
    raise SystemExit(main())
