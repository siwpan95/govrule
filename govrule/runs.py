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

SCHEMA = "govrule/run-record/v2"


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


def _file_digest(path: Path) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]
    except OSError:
        return ""


def build(kind: str, root: Path, rules_dir: Path, results, code: int,
          verdict: str, started: str, actor: str = "",
          order_id: str = "", parent_run_id: str = "",
          materials: list[str] | None = None,
          read_paths: list[str] | None = None,
          produced: list[str] | None = None,
          reason: str = "", reused: bool = False) -> dict:
    findings = sum(len(r.findings) for r in results)
    materials_digest = [{"path": m, "digest": _file_digest(Path(root) / m)}
                        for m in (materials or [])]
    read_digest = [{"path": m, "digest": _file_digest(Path(root) / m)}
                   for m in (read_paths or [])]
    environment = {
        "python": _platform.python_version(),
        "platform": _platform.platform(),
        "hostname": _platform.node().lower(),
    }
    env_digest = "sha256:" + hashlib.sha256(
        json.dumps(environment, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "schema": SCHEMA,
        "run_id": _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                  + "-" + secrets.token_hex(3),
        "kind": kind,
        # v2：order 是**意图**（work_order/production_order），run 是**报工**（confirmation）。
        # 一次 run 必须能回答「我在执行哪张单」——没有 order_id 就只是日志。
        "order_id": order_id,
        "parent_run_id": parent_run_id,
        "actor": {"id": actor or os.environ.get("GOVRULE_ACTOR", "unknown"),
                  "version": os.environ.get("GOVRULE_ACTOR_VERSION", ""),
                  "verified": False},
        "started_at": started,
        "finished_at": _now(),
        "root": str(root),
        "inputs": {
            "rules_digest": rules_digest(rules_dir),
            "git_head": git_head(root),
            "rule_count": len(results),
            # 物料引用 = 被检的文档/规则文件 + 内容摘要；「用了什么」不能只留路径
            "materials": materials_digest,
            # 观测 vs 声明：materials 是命令行声明的，read 是判据真正读过的。
            # 流水只能拿 read 当「实际消费」，否则漏传即静默少记（调研实测缺口）。
            "read": read_digest,
        },
        "outputs": {
            "verdict": verdict,
            "exit": code,
            "findings": findings,
            "status": "confirmed" if verdict in {"pass", "fail"} else "incomplete",
            # 产出物只记 --produce 显式声明的制品；run record 自己是「报告」，不是产品。
            "produced": [{"path": m, "digest": _file_digest(Path(root) / m)}
                         for m in (produced or [])],
            "rules": [{"rule": r.rule_id, "verdict": r.verdict.value,
                       "scanned": r.scanned, "findings": len(r.findings)} for r in results],
        },
        "environment": environment,
        # Neutrino standard-checks 的可复算证据语义：声明输入 + 环境摘要 +
        # 独立/复用，避免“测试过了”却说不清用的是哪份输入、哪台机器。
        "evidence": {
            "schema": "govrule/check-evidence/v1",
            "inputs_declared": materials_digest,
            "inputs_observed": read_digest,
            "environment": environment,
            "environment_digest": env_digest,
            "independent": not reused,
            "reused": bool(reused),
            "reason": reason[:1000],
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


def list_records(record_dir: Path) -> list[dict]:
    """运行列表的稳定投影：只给入口层需要的字段，不外泄整条记录。"""
    rows = []
    for r in load_all(record_dir):
        rows.append({
            "run_id": r.get("run_id"),
            "order_id": r.get("order_id", ""),
            "at": r.get("finished_at"),
            "verdict": (r.get("outputs") or {}).get("verdict", ""),
            "status": (r.get("outputs") or {}).get("status", ""),
            # v1 记录的 actor 是字符串，v2 才是 {id,version,verified}——读侧兼容两种
            "actor": (r["actor"].get("id", "") if isinstance(r.get("actor"), dict)
                      else str(r.get("actor") or "")),
            "verified": bool(r["actor"].get("verified")) if isinstance(r.get("actor"), dict) else False,
        })
    return rows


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
