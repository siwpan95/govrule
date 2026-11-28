"""交付回执（receipt）：发布之后，「谁在何时收到了什么」。

对象链最后一环。与 run/flow 的区别：
- run 记录**判定**（我检查了什么、结论是什么）；
- flow 记录**引用与产出事件**（用了哪个 revision、产出了什么）；
- receipt 记录**交付事实**（制品摘要、交付目标、时间、验证方式）——回执不是自吹，
  它必须能被第三方拿制品重算摘要。

三条纪律：
1. subject 的 digest **从制品字节算**，不接受手填；
2. 验证动作（如安装后打印版本）记录**实际输出**，不记录「已验证」这四个字；
3. 回执可签名；信任根由验证者提供（与 identity 同一模型）。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import secrets
import subprocess
from pathlib import Path

SCHEMA = "govrule/receipt/v1"


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build(package: str, version: str, artifacts: list[Path], index: str,
          url: str = "", verify_cmd: str = "", actor: str = "") -> dict:
    arts = []
    for a in artifacts:
        p = Path(a)
        if not p.is_file():
            raise FileNotFoundError(f"制品不存在：{p}")
        arts.append({"file": p.name, "bytes": p.stat().st_size, "sha256": _digest(p)})
    if not arts:
        raise ValueError("至少一个制品：没有制品就没有交付")

    verification: dict = {"cmd": verify_cmd, "observed": "", "ok": False}
    if verify_cmd:
        proc = subprocess.run(verify_cmd, shell=True, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
        observed = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
        verification = {
            "cmd": verify_cmd,
            "observed": observed[0] if observed else "",
            "ok": proc.returncode == 0,
            "exit": proc.returncode,
        }

    return {
        "schema": SCHEMA,
        "receipt_id": _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                      + "-" + secrets.token_hex(3),
        "at": _now(),
        "subject": {"package": package, "version": version, "artifacts": arts},
        "delivery": {"index": index, "url": url},
        "verification": verification,
        "actor": {"id": actor or os.environ.get("GOVRULE_ACTOR", "unknown"),
                  "verified": False},
    }


def write(receipt: dict, base: Path | None = None) -> Path:
    d = Path(base) if base else Path("evidence/receipts")
    d.mkdir(parents=True, exist_ok=True)
    target = d / f"{receipt['receipt_id']}.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return target


def load_all(base: Path | None = None) -> list[dict]:
    d = Path(base) if base else Path("evidence/receipts")
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:                               # noqa: BLE001
            continue
    return out


def verify_artifacts(receipt: dict, search_dirs: list[Path]) -> tuple[bool, list[str]]:
    """拿本地制品字节重算摘要——回执能不能站住，靠这个，不靠签字。"""
    problems = []
    for art in receipt.get("subject", {}).get("artifacts", []):
        found = None
        for d in search_dirs:
            cand = Path(d) / art.get("file", "")
            if cand.is_file():
                found = cand
                break
        if found is None:
            problems.append(f"{art.get('file')}: 本地找不到制品，无法复算")
        elif _digest(found) != art.get("sha256"):
            problems.append(f"{art.get('file')}: 摘要不符（制品被替换或回执被改）")
    return (not problems), problems


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="receipt", description="交付回执：制品摘要 + 交付目标 + 验证输出")
    sub = ap.add_subparsers(dest="action", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("--package", required=True)
    rec.add_argument("--version", required=True)
    rec.add_argument("--artifact", action="append", default=[], type=Path)
    rec.add_argument("--index", default="pypi")
    rec.add_argument("--url", default="")
    rec.add_argument("--verify-cmd", default="")
    rec.add_argument("--sign", action="store_true")
    rec.add_argument("--identity-dir", type=Path, default=None)
    rec.add_argument("--dir", type=Path, default=None)
    lst = sub.add_parser("list")
    lst.add_argument("--dir", type=Path, default=None)
    ver = sub.add_parser("verify")
    ver.add_argument("--receipt", type=Path, required=True)
    ver.add_argument("--artifacts-dir", action="append", default=[], type=Path)
    ver.add_argument("--trust", type=Path, default=None)
    args = ap.parse_args(argv)

    if args.action == "record":
        r = build(args.package, args.version, args.artifact, args.index,
                  args.url, args.verify_cmd)
        if args.sign:
            from . import identity
            r = identity.sign(r, args.identity_dir)
        print(f"receipt: {write(r, args.dir)}")
        return 0
    if args.action == "list":
        for r in load_all(args.dir):
            s = r.get("subject", {})
            v = r.get("verification", {})
            print(f"{r['receipt_id']:<26} {s.get('package')}=={s.get('version'):<10} "
                  f"{len(s.get('artifacts', []))} art. "
                  f"verify={'ok' if v.get('ok') else ('失败' if v.get('cmd') else '未验')}")
        return 0

    data = json.loads(args.receipt.read_text(encoding="utf-8"))
    dirs = args.artifacts_dir or [args.receipt.parent, Path("dist")]
    ok, problems = verify_artifacts(data, dirs)
    sig_ok, sig_reason = (True, "未签名（跳过）")
    if data.get("signature"):
        from . import identity
        sig_ok, sig_reason = identity.verify(data, trust=args.trust)
    for p in problems:
        print("FAIL " + p)
    print(f"artifacts: {'OK' if ok else 'FAIL'}；signature: {sig_reason}")
    return 0 if (ok and sig_ok) else 1
