"""执行记录（run record）：把「一次判定」变成第一类对象。

ERP 视角的核心不是多几个概念，而是**每一次生产动作都可追溯**：
谁（actor）、在什么输入上（inputs）、用什么规则（rules_digest）、得到了什么（outputs）、
何时（started/finished）。此前 govrule 的 `run` 只打印结果，进程结束就没了 ——
复盘只能靠人记得当时跑了什么。

本模块只做两件事：**写一条记录**、**列出记录**。不引入数据库、不联网、不做清理策略
（记录多了该怎么轮转是运维问题，等有量再说）。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import platform as _platform
import secrets
import subprocess
from pathlib import Path

SCHEMA = "govrule/run-record/v1"


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def rules_digest(rules_dir: Path) -> str:
    """规则目录的内容摘要：判定所依据的**版本**，而不是路径。"""
    h = hashlib.sha256()
    for p in sorted(Path(rules_dir).rglob("*.rule")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def git_head(root: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=8).stdout.strip()
        return out
    except Exception:                                   # noqa: BLE001
        return ""


def build(kind: str, root: Path, rules_dir: Path, results, code: int,
          verdict: str, started: str, actor: str = "") -> dict:
    findings = sum(len(r.findings) for r in results)
    return {
        "schema": SCHEMA,
        "run_id": _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                  + "-" + secrets.token_hex(3),
        "kind": kind,
        "actor": actor or os.environ.get("GOVRULE_ACTOR", "unknown"),
        "started_at": started,
        "finished_at": _now(),
        "root": str(root),
        "inputs": {
            "rules_digest": rules_digest(rules_dir),
            "git_head": git_head(root),
            "rule_count": len(results),
        },
        "outputs": {
            "verdict": verdict,
            "exit": code,
            "findings": findings,
            "rules": [{"rule": r.rule_id, "verdict": r.verdict.value,
                       "scanned": r.scanned, "findings": len(r.findings)} for r in results],
        },
        "environment": {
            "python": _platform.python_version(),
            "platform": _platform.platform(),
            "hostname": _platform.node().lower(),
        },
    }


def write(record_dir: Path, record: dict) -> Path:
    d = Path(record_dir)
    d.mkdir(parents=True, exist_ok=True)
    target = d / f"{record['run_id']}.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)                            # 原子写：半份记录比没记录更坏
    return target


def load_all(record_dir: Path) -> list[dict]:
    d = Path(record_dir)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:                               # noqa: BLE001
            continue
    return sorted(out, key=lambda r: str(r.get("finished_at", "")))
