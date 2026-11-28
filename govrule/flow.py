"""制品流水（Consumption / Output）：引用事件，不是数量扣减。

用户定稿：知识库不守恒——文档被引用不减损。所以「库存流水」只能是
**谁在哪个 run 里用了哪个 revision、产出了什么**。本模块从 run record 派生：
- consume：run.inputs.materials[]（path + digest）→ 一条引用事件；
- produce：run 本身作为一个产出物（run_id + digest + verdict）。

纪律：
- **append-only**：同一 (run_id, kind, target) 只写一次，重跑 build 不重复；
- **可重算**：事件是 run record 的派生，不是独立事实；run record 才是源头；
- 不做数量、不做结存——知识没有「余额」。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

SCHEMA = "govrule/flow/v1"


def _key(e: dict) -> tuple:
    return (e["run_id"], e["kind"], e["target"]["path"], e["target"].get("revision", ""))


def load(path: Path) -> list[dict]:
    p = Path(path)
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:                               # noqa: BLE001
            continue
    return out


def events_from_run(record: dict) -> list[dict]:
    run_id = str(record.get("run_id") or "")
    if not run_id:
        return []
    at = str(record.get("finished_at") or "")
    order_id = str(record.get("order_id") or "")
    evs = []
    for m in (record.get("inputs") or {}).get("materials") or []:
        evs.append({
            "schema": SCHEMA, "kind": "consume", "run_id": run_id, "order_id": order_id,
            "target": {"path": m.get("path", ""), "revision": m.get("digest", "")},
            "at": at, "source": "run.inputs.materials",
        })
    payload = json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8")
    evs.append({
        "schema": SCHEMA, "kind": "produce", "run_id": run_id, "order_id": order_id,
        "target": {"path": f"run-record/{run_id}.json",
                   "revision": hashlib.sha256(payload).hexdigest()[:12]},
        "at": at, "source": "run-record",
        "verdict": (record.get("outputs") or {}).get("verdict", ""),
    })
    return evs


def build(runs_dir: Path, out: Path) -> dict:
    seen = {_key(e) for e in load(out)}
    added = skipped = 0
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        for run_file in sorted(Path(runs_dir).glob("*.json")):
            try:
                rec = json.loads(run_file.read_text(encoding="utf-8"))
            except Exception:                           # noqa: BLE001
                continue
            for e in events_from_run(rec):
                k = _key(e)
                if k in seen:
                    skipped += 1
                    continue
                seen.add(k)
                fh.write(json.dumps(e, ensure_ascii=False) + "\n")
                added += 1
    return {"added": added, "skipped": skipped, "out": str(p)}


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="flow", description="制品流水：消费/产出事件（引用，不是库存）")
    ap.add_argument("action", choices=["build", "list"])
    ap.add_argument("--runs-dir", type=Path, default=Path("evidence/runs"))
    ap.add_argument("--out", type=Path, default=Path("evidence/flows.jsonl"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.action == "build":
        res = build(args.runs_dir, args.out)
        print(f"flow: +{res['added']} / 跳过 {res['skipped']} -> {res['out']}")
        return 0
    rows = load(args.out)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for e in rows:
        print(f"{e.get('at','')[:19]:<20} {e['kind']:<8} run={e['run_id']:<24} "
              f"{e['target']['path']}@{e['target'].get('revision','')}")
    return 0
