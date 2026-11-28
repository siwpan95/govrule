#!/usr/bin/env python
"""轮换演练：用**合成密钥**跑完整轮换，绝不复制生产私钥。

REC-072 纠正：上一版把 `evidence/identity` 整目录复制到临时目录，
里面含 `ed25519.key`——「不碰生产密钥」是假的。现在：

- 合成旧钥 → 建信任条目 → 签旧记录 → 轮换 → 验旧/新记录；
- 生产材料只读一次（算哈希证明未被改动），不复制、不写入；
- 断言覆盖 A0–A10 的核心子集（见 docs/轮换演练手册.md）。

用法：
  python scripts/rehearse_rotation.py [--json] [--guard <生产trust目录>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _tree_hash(p: Path) -> str:
    h = hashlib.sha256()
    if not p.exists():
        return "missing"
    for f in sorted(x for x in p.rglob("*") if x.is_file()):
        h.update(str(f.relative_to(p)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(ROOT))          # 用仓内源码，不用 site-packages 旧版
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--guard", type=Path, default=ROOT.parent / "agent" / "trust" / "keys",
                    help="只读守卫：演练前后哈希必须一致（证明没碰生产信任根）")
    args = ap.parse_args(argv)

    from govrule import identity  # noqa: PLC0415

    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})

    guard_before = _tree_hash(args.guard)

    with tempfile.TemporaryDirectory(prefix="govrule-rotate-rehearsal-") as tmp:
        work = Path(tmp)
        ident = work / "identity"            # 合成钥，不是生产钥副本
        trust = work / "trust"

        identity.init(ident, "rehearsal", purpose="record-signing")
        old_pub = json.loads((ident / "public.json").read_text(encoding="utf-8"))
        trust.mkdir()
        (trust / f"{old_pub['fingerprint']}.json").write_text(
            json.dumps(old_pub, ensure_ascii=False), encoding="utf-8")
        old_fp = old_pub["fingerprint"]

        old_rec = identity.sign({"run_id": "REHEARSAL-OLD",
                                 "outputs": {"verdict": "pass"}}, ident)
        ok0, reason0 = identity.verify(old_rec, trust=trust, check_chain=True,
                                       expect_purpose="record-signing")
        check("A1-old-record-before", ok0, reason0)

        res = identity.rotate(ident, trust, purpose="record-signing")
        check("A2-rotate", res["new"] != old_fp, f"{old_fp} -> {res['new']}")
        check("A3-old-key-destroyed", res["old_key_destroyed"] is True)
        check("A4-no-archived-old-key",
              not list((ident / "rotations").glob(f"{old_fp}.key.pem")))

        # 旧公钥必须还在信任根里（否则历史不可验）
        check("A5-old-pub-retained", (trust / f"{old_fp}.json").is_file())

        ok1, reason1 = identity.verify(old_rec, trust=trust, check_chain=True)
        check("A6-old-record-after", ok1, reason1)

        new_rec = identity.sign({"run_id": "REHEARSAL-NEW",
                                 "outputs": {"verdict": "pass"}}, ident)
        ok2, reason2 = identity.verify(new_rec, trust=trust, check_chain=True,
                                       expect_purpose="record-signing")
        check("A7-new-record", ok2, reason2)

        entry = json.loads((trust / f"{old_fp}.json").read_text(encoding="utf-8"))
        check("A8-superseded-link",
              entry.get("status") == "superseded"
              and (entry.get("superseded_by") or {}).get("fingerprint") == res["new"])

        rot = trust / "rotations"
        check("A9-rotation-in-trust", rot.is_dir() and any(rot.glob("*-to-*.json")))

        # 负向：把轮换记录改一个字节，链必须拒
        rots = list(rot.glob("*-to-*.json"))
        if rots:
            data = json.loads(rots[0].read_text(encoding="utf-8"))
            data["effective_at"] = "2000-01-01T00:00:00+00:00"
            rots[0].write_text(json.dumps(data), encoding="utf-8")
            bad_ok, _ = identity.verify(old_rec, trust=trust, check_chain=True)
            check("A10-tamper-rejected", not bad_ok)

    check("A0-production-untouched", _tree_hash(args.guard) == guard_before,
          f"guard={args.guard}")

    return _report(checks, args.json)


def _report(checks: list[dict], as_json: bool) -> int:
    if as_json:
        print(json.dumps(checks, ensure_ascii=False, indent=2))
    else:
        for c in checks:
            print(f"{'OK  ' if c['ok'] else 'FAIL'} {c['check']:<24} {c['detail']}")
        print(f"== rehearsal: {sum(1 for c in checks if c['ok'])}/{len(checks)} 通过")
    return 0 if all(c["ok"] for c in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
