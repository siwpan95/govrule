#!/usr/bin/env python
"""轮换演练：在生产密钥**副本**上跑完整轮换，不动真钥。

断言（缺一即失败）：
1. 旧钥签的记录在轮换后仍能验（靠旧公钥，不靠旧私钥）；
2. 新钥能签新记录，且旧钥不能再用（私钥已销毁）；
3. 轮换链可核（双签、摘要、用途一致）；
4. 旧私钥默认不落盘（keep_old_key=False）。

用法：
  python scripts/rehearse_rotation.py            # 默认用本仓 evidence/identity + agent/trust/keys
  python scripts/rehearse_rotation.py --json
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(cmd: list[str], cwd: Path) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main(argv: list[str] | None = None) -> int:
    # 用仓内源码，不用 site-packages 里的旧版本（否则演练的不是当前实现）
    sys.path.insert(0, str(ROOT))
    ap = argparse.ArgumentParser()
    ap.add_argument("--identity", type=Path, default=ROOT / "evidence" / "identity")
    ap.add_argument("--trust", type=Path, default=ROOT.parent / "agent" / "trust" / "keys")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})

    with tempfile.TemporaryDirectory(prefix="govrule-rotate-rehearsal-") as tmp:
        work = Path(tmp)
        ident = work / "identity"
        trust = work / "trust"
        if args.identity.is_dir():
            shutil.copytree(args.identity, ident)
        else:
            check("copy-identity", False, f"缺 {args.identity}")
        if args.trust.is_dir():
            shutil.copytree(args.trust, trust)
        else:
            check("copy-trust", False, f"缺 {args.trust}")
        if not ident.is_dir() or not trust.is_dir():
            return _report(checks, args.json, 2)

        # 1. 轮换前用旧钥签一条记录（CLI 没有 sign 子命令，直接走 API）
        rec = work / "old-record.json"
        from govrule import identity  # noqa: PLC0415
        old_rec = identity.sign({"run_id": "REHEARSAL-OLD", "outputs": {"verdict": "pass"}},
                                ident)
        rec.write_text(json.dumps(old_rec, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        old_fp = old_rec["signature"]["key_fingerprint"]

        # 2. 轮换到新钥（默认销毁旧私钥）
        res = identity.rotate(ident, trust, purpose="record-signing")
        check("rotate", res["new"] != old_fp, f"{old_fp} -> {res['new']}")
        check("old-key-destroyed", res["old_key_destroyed"] is True)

        # 3. 旧记录仍可验（含链）
        ok, reason = identity.verify(old_rec, trust=trust, check_chain=True)
        check("old-record-verifies", ok, reason)

        # 4. 新钥可签、新记录可验
        new_rec = identity.sign({"run_id": "REHEARSAL-NEW", "outputs": {"verdict": "pass"}},
                                ident)
        ok2, reason2 = identity.verify(new_rec, trust=trust, check_chain=True,
                                       expect_purpose="record-signing")
        check("new-record-verifies", ok2, reason2)

        # 5. 旧私钥确实不在了：用旧钥再签应失败或产生不同指纹
        archived = list((ident / "rotations").glob(f"{old_fp}.key.pem"))
        check("no-archived-old-key", not archived, str(archived[:1]))

    return _report(checks, args.json, 0 if all(c["ok"] for c in checks) else 1)


def _report(checks: list[dict], as_json: bool, code: int) -> int:
    if as_json:
        print(json.dumps(checks, ensure_ascii=False, indent=2))
    else:
        for c in checks:
            print(f"{'OK  ' if c['ok'] else 'FAIL'} {c['check']:<20} {c['detail']}")
        print(f"== rehearsal: {sum(1 for c in checks if c['ok'])}/{len(checks)} 通过")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
