"""知识库：把 docs 里的调研/决策/手册变成 agent 可检索的结构化记录。

为什么需要：70+ 篇记录只对人可读，agent 每次靠人贴上下文。
本模块**不搬原文**，只建索引：id/标题/路径/日期/摘要/kind/状态，检索时回原文。

三条纪律：
- 派生而非另写：条目来自 `docs/INDEX.md` 与文档本身，不维护第二份事实；
- 过期可判定：`status` 明确（active/superseded/deprecated），被推翻的条目标 `superseded_by`；
- 检索给证据：每条命中都带路径与摘要，agent 可回读原文，不靠摘要下结论。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
from pathlib import Path

SCHEMA = "govrule/kb/v1"
#: 状态覆盖层（人工判断，不派生）：id → {status, superseded_by, review_by}
STATUS_FILE = "docs/kb-status.json"
INDEX_ROW = re.compile(r"^\|\s*(REC-[0-9A-Za-z-]+)\s*\|\s*\[([^\]]+)\]\(([^)]+)\)\s*\|\s*([^|]*)\|\s*([^|]*)\|")
RUNBOOKS = ("docs/轮换演练手册.md", "docs/版本策略.md", "docs/三仓对齐.md", "docs/设计决策.md")


def _strip(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("**", "")).strip()


def _h1(path: Path) -> str:
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("# "):
                return _strip(line[2:])
    except OSError:
        pass
    return ""


def _kind(path: str, title: str) -> str:
    if "调研" in title or "调研" in path:
        return "research"
    if "手册" in title or "runbook" in path.lower():
        return "runbook"
    if "对齐" in title or "策略" in title:
        return "policy"
    return "decision"


def _status_overlay(root: Path) -> dict:
    p = Path(root) / STATUS_FILE
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:                                   # noqa: BLE001
        return {}


def _walk_docs(root: Path, limit: int = 2000,
               dirs: list[str] | None = None) -> list[dict]:
    """没有 INDEX 的仓：遍历指定目录（缺省 docs/** + 顶层 *.md），标题取 H1。

    allin 的 `docs/md`、`docs/records` 是中文目录的 ASCII 别名——不排掉就会把
    同一篇文档数两遍（实测 366 篇变 732 条）。
    """
    rows: list[dict] = []
    if dirs:
        cands = []
        for d in dirs:
            p = root / d
            if p.is_dir():
                cands.extend(sorted(p.rglob("*.md")))
            elif p.is_file():
                cands.append(p)
    else:
        cands = sorted((root / "docs").rglob("*.md")) if (root / "docs").is_dir() else []
        cands += sorted(root.glob("*.md"))
    cands = sorted({p.resolve(): p for p in cands}.values())
    for p in cands[:limit]:
        rel = str(p.relative_to(root)).replace("\\", "/")
        title = _h1(p) or p.stem
        text = p.read_text(encoding="utf-8", errors="replace")
        para = ""
        for line in text.splitlines()[1:]:
            if line.strip() and not line.startswith("#"):
                para = _strip(line)
                break
        rows.append({
            "id": f"{root.name}:{rel}", "title": title, "path": rel,
            "digest": hashlib.sha1(p.read_bytes()).hexdigest()[:16],
            "date": _dt.date.fromtimestamp(p.stat().st_mtime).isoformat(),
            "summary": para[:300], "kind": _kind(rel, title),
            "status": "active", "superseded_by": "", "review_by": "", "tags": [],
        })
    return rows


def build(root: Path, walk: bool = False, dirs: list[str] | None = None) -> dict:
    root = Path(root)
    overlay = _status_overlay(root)
    idx = root / "docs" / "INDEX.md"
    rows: list[dict] = []
    if idx.is_file():
        for line in idx.read_text(encoding="utf-8", errors="replace").splitlines():
            m = INDEX_ROW.match(line)
            if not m:
                continue
            rid, title, rel, date, summary = m.groups()
            path = (idx.parent / rel).resolve()
            try:
                relpath = str(path.relative_to(root.resolve())).replace("\\", "/")
            except ValueError:
                continue
            real_title = _h1(path) or _strip(title)
            rows.append({
                "id": rid, "title": real_title, "path": relpath,
                "date": _strip(date), "summary": _strip(summary),
                "kind": _kind(relpath, real_title),
                "status": (overlay.get(rid) or {}).get("status", "active"),
                "superseded_by": (overlay.get(rid) or {}).get("superseded_by", ""),
                "review_by": (overlay.get(rid) or {}).get("review_by", ""),
                "tags": [],
            })

    for rel in RUNBOOKS:
        p = root / rel
        if not p.is_file():
            continue
        if any(r["path"] == rel for r in rows):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        title = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")),
                     Path(rel).stem)
        rows.append({
            "id": f"DOC-{Path(rel).stem}", "title": title, "path": rel,
            "date": _dt.date.fromtimestamp(p.stat().st_mtime).isoformat(),
            "summary": _strip(text.splitlines()[0] if text else ""),
            "kind": _kind(rel, title), "status": "active",
            "superseded_by": "", "tags": [],
        })

    if walk or not rows:
        rows = _walk_docs(root, dirs=dirs)

    # `_note` 排第一：g01 的生成物判据只扫前 2048 字符（含 "do not edit" 即豁免）。
    # 放末尾时索引一旦超过 2 KB 就等价于没写——实测 agent 的 kb-*.json 因此报了 8 条盘符误报。
    return {
        "_note": "DO NOT EDIT — generated by `govrule kb build`. 派生自 docs/INDEX.md 与手册，不另存事实。",
        "schema": SCHEMA,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "count": len(rows),
        "records": rows,
    }


def write(root: Path, out: Path) -> dict:
    data = build(root)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    return data


def _grams(text: str) -> list[str]:
    """英文按整词、中文按 2-gram。混用一套切法会把 keyCompromise 切碎，搜不到。"""
    import re as _re
    text = (text or "").lower()
    out: list[str] = []
    for chunk in _re.findall(r"[a-z0-9_]+|[一-鿿]+", text):
        if chunk[0].isascii():
            out.append(chunk)
        else:
            out.extend(chunk[i:i + 2] for i in range(max(1, len(chunk) - 1)))
    return out


def _tokens(rec: dict) -> list[str]:
    """字段权重：标题 3、摘要 2、id 2、路径 1。"""
    weighted: list[str] = []
    for field, weight in (("title", 3), ("summary", 2), ("id", 2), ("path", 1)):
        weighted.extend(_grams(str(rec.get(field, ""))) * weight)
    return weighted


def _bm25(records: list[dict], terms: list[str]) -> list[tuple[float, dict]]:
    """BM25（k1=1.2, b=0.75）+ IDF：不用 embedding，个人规模够且可解释。"""
    import math
    docs = [(r, _tokens(r)) for r in records]
    n = len(docs)
    avgdl = sum(len(t) for _, t in docs) / n if n else 1
    qterms = [g for t in terms for g in _grams(t)] or [t.lower() for t in terms]
    df: dict[str, int] = {}
    for _, toks in docs:
        tokset = set(toks)
        for term in set(qterms):
            if term in tokset:
                df[term] = df.get(term, 0) + 1
    scored = []
    for rec, toks in docs:
        score = 0.0
        tokset = set(toks)
        for t in qterms:
            tf = sum(1 for x in toks if x == t)
            if not tf:
                continue
            idf = math.log(1 + (n - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
            score += idf * (tf * 2.2) / (tf + 1.2 * (1 - 0.75 + 0.75 * len(toks) / avgdl))
        if score:
            scored.append((score, rec))
    return scored


def search(root: Path, query: str, *, budget: int = 4000,
           include_deprecated: bool = False, index: Path | None = None) -> str:
    src = Path(index) if index else Path(root) / "facts" / "kb.json"
    if not src.is_file():
        write(root, src)
    data = json.loads(src.read_text(encoding="utf-8"))
    terms = [t for t in re.split(r"[\s,，]+", query) if t]
    pool = [r for r in data["records"]
            if include_deprecated or r.get("status") in ("active", "")]
    hits = _bm25(pool, terms)
    # 同分时新结论优先：先按日期降序，再稳定按分数排序
    hits.sort(key=lambda x: x[1].get("date", ""), reverse=True)
    hits.sort(key=lambda x: -x[0])
    lines = [f"# KB hits: {query}（{len(hits)} 条，budget {budget}）"]
    used = len(lines[0])
    for score, r in hits:
        block = (f"\n- **{r['id']}** {r['title']}（{r['kind']}, {r['date']}）\n"
                 f"  {r['summary'][:300]}\n  → {r['path']}")
        if used + len(block) > budget:
            lines.append(f"\n…（预算用尽，还有 {len(hits) - len(lines) + 1} 条未列）")
            break
        lines.append(block)
        used += len(block)
    if not hits:
        lines.append("\n（无命中：换关键词，或先跑 `govrule kb build`）")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="kb", description="知识库：build / search / list")
    ap.add_argument("action", choices=["build", "search", "list"])
    ap.add_argument("--root", default=".")
    ap.add_argument("--query", default="")
    ap.add_argument("--budget", type=int, default=4000)
    ap.add_argument("--include-deprecated", action="store_true")
    ap.add_argument("--walk", action="store_true", help="不走 INDEX，直接遍历 docs")
    ap.add_argument("--walk-dirs", default="", help="逗号分隔的遍历目录（排除别名/历史）")
    ap.add_argument("--index", type=Path, default=None, help="从指定索引检索（跨仓聚合）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()

    if args.action == "build":
        dirs = [d for d in (args.walk_dirs or "").split(",") if d] or None
        data = build(root, walk=args.walk, dirs=dirs)
        out = Path(args.index) if args.index else root / "facts" / "kb.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + chr(10),
                       encoding="utf-8")
        print(f"kb -> {out}（{data['count']} 条）")
        return 0
    if args.action == "search":
        print(search(root, args.query, budget=args.budget,
                     include_deprecated=args.include_deprecated, index=args.index))
        return 0
    src = root / "facts" / "kb.json"
    if not src.is_file():
        write(root, src)
    data = json.loads(src.read_text(encoding="utf-8"))
    for r in data["records"]:
        print(f"{r['id']:<12} {r['kind']:<9} {r['date']:<12} {r['title']}")
    return 0
