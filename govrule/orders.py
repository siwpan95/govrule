"""订单（意图）状态机：work_order / production_order 共用一张表。

语义来自 REC-055/056 的更正：
- **order 是意图**（谁想在何时产出/变更什么），**run 是报工**（实际发生了什么）；
- 状态迁移用 `zhuangtaiji` 的配置驱动 FSM（"吃掉"该包：只依赖 PyPI，不自研状态机）；
- 合法迁移表是判据的一部分：非法事件返回失败，**状态不变**（不静默吞掉）。

存储：每个订单一个 JSON，只追加 history；不改写历史行。
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import secrets
from pathlib import Path

from zhuangtaiji.core.state_machine import GenericStateMachine

SCHEMA = "govrule/order/v1"

#: 状态表：意图 → 生产 → 质检 → 交付 → 关闭；拒绝/取消是旁路
TRANSITIONS = {
    "draft": {"approve": "approved", "reject": "rejected", "cancel": "cancelled"},
    "approved": {"start": "in_progress", "cancel": "cancelled"},
    "in_progress": {"submit": "submitted", "cancel": "cancelled"},
    "submitted": {"verify_pass": "verified", "verify_fail": "in_progress"},
    "verified": {"deliver": "delivered"},
    "delivered": {"close": "closed"},
    "rejected": {},
    "cancelled": {},
    "closed": {},
}
_STATES = {s: {"transitions": t} for s, t in TRANSITIONS.items()}
_MACHINE = {"state_machines": {"order": {"initial": "draft", "states": _STATES}}}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _dir(base: Path | None) -> Path:
    return Path(base) if base else Path("evidence/orders")


def _path(base: Path | None, order_id: str) -> Path:
    return _dir(base) / f"{order_id}.json"


def open_order(title: str, base: Path | None = None, order_type: str = "work_order",
               actor: str = "") -> dict:
    if order_type not in {"work_order", "production_order"}:
        raise ValueError("order_type 只能是 work_order / production_order")
    oid = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    rec = {
        "schema": SCHEMA,
        "order_id": oid,
        "order_type": order_type,
        "title": title,
        "state": "draft",
        "created_at": _now(),
        "updated_at": _now(),
        "actor": actor or os.environ.get("GOVRULE_ACTOR", "unknown"),
        "history": [],
    }
    p = _path(base, oid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rec


def move(order_id: str, event: str, base: Path | None = None, actor: str = "",
         note: str = "") -> tuple[bool, dict | str]:
    p = _path(base, order_id)
    if not p.is_file():
        return False, f"订单不存在：{p}"
    rec = json.loads(p.read_text(encoding="utf-8"))
    m = GenericStateMachine("order", _MACHINE)
    # 重放历史到当前状态：状态从事实（history）推出，而不是信任文件里的 state 字段
    for h in rec.get("history", []):
        m.trigger(h["event"])
    before = m.current_state_id
    new_state, detail = m.trigger(event)
    if new_state is None:
        return False, f"非法迁移：{before} -[{event}]-> ?（{detail}）"
    rec["state"] = new_state
    rec["updated_at"] = _now()
    rec["history"].append({"event": event, "from": before, "to": new_state,
                           "at": _now(), "actor": actor or os.environ.get("GOVRULE_ACTOR", "unknown"),
                           "note": note})
    p.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return True, rec


def list_orders(base: Path | None = None) -> list[dict]:
    d = _dir(base)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:                               # noqa: BLE001
            continue
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="order", description="订单状态机（意图）：work_order / production_order")
    ap.add_argument("action", choices=["open", "move", "list"])
    ap.add_argument("--dir", type=Path, default=None, help="订单目录（默认 evidence/orders）")
    ap.add_argument("--title", default="", help="open 时必填")
    ap.add_argument("--type", dest="order_type", default="work_order",
                    choices=["work_order", "production_order"])
    ap.add_argument("--id", dest="order_id", default="", help="move 的订单号")
    ap.add_argument("--event", default="", help="move 的事件名")
    ap.add_argument("--note", default="")
    args = ap.parse_args(argv)

    if args.action == "open":
        if not args.title:
            print("open 需要 --title", file=__import__("sys").stderr)
            return 2
        rec = open_order(args.title, args.dir, args.order_type)
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0
    if args.action == "move":
        ok, res = move(args.order_id, args.event, args.dir, note=args.note)
        print(json.dumps(res, ensure_ascii=False, indent=2) if ok else res,
              file=None if ok else __import__("sys").stderr)
        return 0 if ok else 1
    for r in list_orders(args.dir):
        print(f"{r['order_id']:<22} {r['state']:<12} {r['order_type']:<16} {r['title']}")
    return 0
