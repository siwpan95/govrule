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


def _identity(e: dict) -> tuple:
    return (e["run_id"], e["kind"], e["target"]["path"])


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


def events_from_run(record: dict, reason: str = "") -> list[dict]:
    """run record → 事件。三类：

    - consume（observed）：inputs.read[]——判据真的读过的文件；
    - consume（declared）：inputs.materials[]——命令行声明用到的；
    - report：run record 自身（报工单），**不是** produce；
    - produce：outputs.produced[]——显式声明的制品。
    """
    run_id = str(record.get("run_id") or "")
    if not run_id:
        return []
    at = str(record.get("finished_at") or "")
    order_id = str(record.get("order_id") or "")
    evs = []
    seen_paths: set[str] = set()
    for level, key in (("observed", "read"), ("declared", "materials")):
        for m in (record.get("inputs") or {}).get(key) or []:
            path = m.get("path", "")
            if not path or path in seen_paths:
                continue
            seen_paths.add(path)
            evs.append({
                "schema": SCHEMA, "kind": "consume", "run_id": run_id, "order_id": order_id,
                "target": {"path": path, "revision": m.get("digest", "")},
                "evidence_level": level, "emitter": "govrule", "at": at,
            })
    for m in (record.get("outputs") or {}).get("produced") or []:
        evs.append({
            "schema": SCHEMA, "kind": "produce", "run_id": run_id, "order_id": order_id,
            "target": {"path": m.get("path", ""), "revision": m.get("digest", "")},
            "evidence_level": "observed", "emitter": "govrule", "at": at,
        })
    payload = json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8")
    evs.append({
        "schema": SCHEMA, "kind": "report", "run_id": run_id, "order_id": order_id,
        "target": {"path": f"run-record/{run_id}.json",
                   "revision": hashlib.sha256(payload).hexdigest()[:12]},
        "evidence_level": "observed", "emitter": "govrule", "at": at,
        "verdict": (record.get("outputs") or {}).get("verdict", ""),
        "reason": reason[:1000],
    })
    for e in evs:
        e["event_id"] = hashlib.sha256(
            json.dumps([e["run_id"], e["kind"], e["target"]["path"], e["target"]["revision"],
                        e.get("reason", "")])
            .encode("utf-8")).hexdigest()[:16]
    return evs


def events_from_receipt(receipt: dict) -> list[dict]:
    """回执 → deliver 事件：交付事实也进流水，链条才闭合。

    字段取法统一走 `receipt` 的读侧助手（v3 在 predicate 下，v2 在顶层）：
    流水是派生事实，不该因为回执换了外层格式就断链。
    """
    from . import receipt as _rc

    rid = _rc.receipt_id(receipt)
    if not rid:
        return []
    lk = _rc.links(receipt)
    at = str(_rc.body(receipt).get("at") or "")
    evs = []
    for a in _rc.artifacts(receipt):
        evs.append({
            "schema": SCHEMA, "kind": "deliver",
            "run_id": str(lk.get("run_id") or ""),
            "order_id": str(lk.get("order_id") or ""),
            "receipt_id": rid,
            "target": {"path": a.get("file", ""), "revision": a.get("sha256", "")},
            "evidence_level": "observed", "emitter": "govrule",
            "at": at,
        })
    for e in evs:
        e["event_id"] = hashlib.sha256(
            json.dumps([rid, e["kind"], e["target"]["path"], e["target"]["revision"]])
            .encode("utf-8")).hexdigest()[:16]
    return evs


def build(runs_dir: Path, out: Path, receipts_dir: Path | None = None,
          reason: str = "") -> dict:
    existing = load(out)
    seen = {e.get("event_id") for e in existing}
    current = {_identity(e): e for e in existing if not e.get("invalidated_by")}
    added = skipped = 0
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        for run_file in sorted(Path(runs_dir).glob("*.json")):
            try:
                rec = json.loads(run_file.read_text(encoding="utf-8"))
            except Exception:                           # noqa: BLE001
                continue
            for e in events_from_run(rec, reason=reason):
                if e["event_id"] in seen:
                    skipped += 1
                    continue
                prev = current.get(_identity(e))
                if prev is not None and prev.get("target", {}).get("revision") != e["target"]["revision"]:
                    # 同一 run 同一目标的旧版本：追加失效指针，不改旧事件（append-only）
                    e["invalidates"] = prev["event_id"]
                current[_identity(e)] = e
                seen.add(e["event_id"])
                fh.write(json.dumps(e, ensure_ascii=False) + "\n")
                added += 1
        if receipts_dir and Path(receipts_dir).is_dir():
            for rf in sorted(Path(receipts_dir).glob("*.json")):
                if rf.name.endswith(".consume.json"):
                    continue
                try:
                    rec = json.loads(rf.read_text(encoding="utf-8"))
                except Exception:                       # noqa: BLE001
                    continue
                for e in events_from_receipt(rec):
                    if e["event_id"] in seen:
                        skipped += 1
                        continue
                    seen.add(e["event_id"])
                    fh.write(json.dumps(e, ensure_ascii=False) + chr(10))
                    added += 1
    return {"added": added, "skipped": skipped, "out": str(p)}


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="flow", description="制品流水：消费/产出事件（引用，不是库存）")
    ap.add_argument("action", choices=["build", "list"])
    ap.add_argument("--runs-dir", type=Path, default=Path("evidence/runs"))
    ap.add_argument("--out", type=Path, default=Path("evidence/flows.jsonl"))
    ap.add_argument("--receipts-dir", type=Path, default=Path("evidence/receipts"))
    ap.add_argument("--reason", default="", help="为什么重建流水（写进 report 事件）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.action == "build":
        res = build(args.runs_dir, args.out, args.receipts_dir, reason=args.reason)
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
