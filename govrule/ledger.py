"""月账草稿：把 WorkBuddy 的每日工作日志聚合成一个月的草稿。

来源形态（2026-11 实测）：`C:/Users/psw/WorkBuddy/<会话目录>/.workbuddy/memory/YYYY-MM-DD.md`，
192 个会话目录、跨 3 个月，同一日期可能出现在多个会话里（重复记录）。

纪律：
- **只出草稿**：月账是 allin 的事实源，晋升要人审；本模块不改事实源；
- **保留来源指针**：每条都带 `会话目录/日期`，便于回读；
- **去重按内容哈希**：同一天同一段文字出现在多个会话，只留一条并记来源数。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import os
import json
import re
from pathlib import Path

MEMORY_GLOB = "**/.workbuddy/memory/*.md"
LEDGER_DATE = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})", re.M)
# 同时接受反斜杠与正斜杠：日志里两种写法都出现过
REPO_PAT = re.compile(r"[A-Za-z]:[\\/]repos[\\/]([A-Za-z0-9_.-]+)")
COMMIT_PAT = re.compile(r"\b[0-9a-f]{7,40}\b")
DATE_IN_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})")


def _sections(text: str) -> list[dict]:
    """按 `## ` 切段，保留标题与首个要点。"""
    out: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            cur = {"title": line[3:].strip(), "points": []}
            out.append(cur)
        elif cur is not None and line.strip().startswith(("- ", "* ")):
            cur["points"].append(line.strip()[2:].strip())
    return out


def scan(source: Path, month: str, host: str = "") -> dict:
    files = [f for f in sorted(Path(source).glob(MEMORY_GLOB))
             if f.name != "MEMORY.md"]
    by_date: dict[str, list[dict]] = {}
    for f in files:
        m = DATE_IN_NAME.search(f.name)
        if not m or not m.group(1).startswith(month):
            continue
        date = m.group(1)
        text = f.read_text(encoding="utf-8", errors="replace")
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
        by_date.setdefault(date, []).append({
            "date": date, "digest": digest, "file": str(f),
            "host": host or os.environ.get("COMPUTERNAME", "local"),
            "session": f.parent.parent.parent.name,
            "sections": _sections(text),
        })

    days = []
    for date in sorted(by_date):
        entries = by_date[date]
        seen: set[str] = set()
        merged = []
        for e in entries:
            if e["digest"] in seen:
                continue
            seen.add(e["digest"])
            merged.append(e)
        repos: list[str] = []
        commits: set[str] = set()
        for e in merged:
            blob = "\n".join(p for s in e["sections"] for p in s["points"])
            repos += REPO_PAT.findall(blob)
            commits.update(h for h in COMMIT_PAT.findall(blob)
                           if any(c.isdigit() for c in h) and any(c.isalpha() for c in h))
        days.append({
            "date": date,
            "host": entries[0].get("host", "") if entries else "",
            "sources": len(entries),
            "duplicates": len(entries) - len(merged),
            "repos": sorted(set(repos)),
            "commits": sorted(commits),
            "sections": [{"title": s["title"], "point": (s["points"] or [""])[0]}
                         for e in merged for s in e["sections"]],
            "files": [e["file"] for e in merged],
        })

    repos_count: dict[str, int] = {}
    for d in days:
        for r in d["repos"]:
            repos_count[r] = repos_count.get(r, 0) + 1
    return {
        "month": month, "source": str(source),
        "days": days, "day_count": len(days),
        "entry_count": sum(d["sources"] for d in days),
        "duplicates": sum(d["duplicates"] for d in days),  # 重复的**章节**数
        "commits": len({c for d in days for c in d["commits"]}),
        "repos": sorted(repos_count.items(), key=lambda x: -x[1]),
    }


def render(data: dict) -> str:
    title = f"# 月账草稿 · {data['month']}"
    if data.get("host"):
        title = f"# {data['host']} 月账草稿 · {data['month']}"
    lines = [title, ""]
    lines.append(f"> 来源：`{data['source']}`（`*/.workbuddy/memory/*.md`）")
    lines.append(f"> 覆盖 {data['day_count']} 天、{data['entry_count']} 条日志"
                 f"（去重 {data['duplicates']} 条）、涉及 {len(data['repos'])} 个仓库、"
                 f"{data['commits']} 个哈希引用")
    lines.append("")
    if data["repos"]:
        lines += ["## 涉及仓库", ""]
        for r, n in data["repos"]:
            lines.append(f"- `{r}`：{n} 天有记录")
        lines.append("")
    lines += ["## 逐日", ""]
    for d in data["days"]:
        head = f"### {d['date']}"
        if d["duplicates"]:
            head += f"（{d['sources']} 条日志，{d['duplicates']} 条重复）"
        lines.append(head)
        for s in d["sections"]:
            prefix = f"[{s['host']}] " if s.get("host") and len(d.get("hosts", [])) > 1 else ""
            lines.append(f"- {prefix}**{s['title']}**：{s['point'][:160]}")
        if d["repos"]:
            lines.append(f"- 仓库：{', '.join('`'+r+'`' for r in d['repos'])}")
        if d["commits"]:
            shown = "、".join(f"`{c}`" for c in d["commits"][:6])
            more = f" 等 {len(d['commits'])} 个" if len(d["commits"]) > 6 else ""
            lines.append(f"- 提交：{shown}{more}")
        lines.append("")
    if data.get("sources") and len(data["sources"]) > 1:
        lines += ["## 来源机器", ""]
        for h, p in data["sources"].items():
            lines.append(f"- `{h}`：`{p}`")
        lines.append("")
    if data.get("ledger"):
        lines += ["## 与现有月账的差", "",
                  f"> 对照：`{data['ledger']}`",
                  f"> 已入账 {len(data.get('covered', []))} 天；"
                  f"有日报但未入账 **{len(data.get('unbooked', []))}** 天", ""]
        if data.get("unbooked"):
            lines.append("- 未入账日期：" + "、".join(data["unbooked"]))
            lines.append("")
    lines += ["## 待补（草稿不代替判断）", "",
              "- [ ] 本月的阻塞与决策（日报里通常只有结果，没有取舍）",
              "- [ ] 跨日任务的归并（同一任务连续多天出现）",
              "- [ ] 与上月对比：完成/未完成/延期",
              ""]
    return "\n".join(lines)


def ledger_dates(ledger: Path) -> set[str]:
    if not Path(ledger).is_file():
        return set()
    text = Path(ledger).read_text(encoding="utf-8", errors="replace")
    return set(LEDGER_DATE.findall(text))


def merge(sources: dict[str, Path], month: str) -> dict:
    """多机合并：**不跨机去重**——同一天两台机器做的是不同的事。

    去重只在同一 host 内按章节做；不同 host 的同日记录并列。
    """
    by_date: dict[str, list[dict]] = {}
    for host, path in sources.items():
        one = scan(path, month, host=host)
        for d in one["days"]:
            by_date.setdefault(d["date"], []).append(d)
    days = []
    for date in sorted(by_date):
        per_host = by_date[date]
        days.append({
            "date": date,
            "hosts": [d["host"] for d in per_host],
            "sources": sum(d["sources"] for d in per_host),
            "duplicates": sum(d["duplicates"] for d in per_host),
            "repos": sorted({r for d in per_host for r in d["repos"]}),
            "commits": sorted({c for d in per_host for c in d["commits"]}),
            "sections": [{"host": d["host"], **sec}
                         for d in per_host for sec in d["sections"]],
            "files": [f for d in per_host for f in d["files"]],
        })
    repos_count: dict[str, int] = {}
    for d in days:
        for r in d["repos"]:
            repos_count[r] = repos_count.get(r, 0) + 1
    return {
        "month": month, "sources": {h: str(p) for h, p in sources.items()},
        "days": days, "day_count": len(days),
        "entry_count": sum(d["sources"] for d in days),
        "duplicates": sum(d["duplicates"] for d in days),
        "commits": len({c for d in days for c in d["commits"]}),
        "repos": sorted(repos_count.items(), key=lambda x: -x[1]),
    }


def write(source: Path, month: str, out: Path, ledger: Path | None = None,
          host: str = "") -> dict:
    data = scan(source, month, host=host)
    if ledger:
        covered = ledger_dates(ledger)
        data["ledger"] = str(ledger)
        data["covered"] = sorted(d for d in covered if d.startswith(month))
        data["unbooked"] = [d["date"] for d in data["days"]
                            if d["date"] not in covered]
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data) + "\n", encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="ledger", description="月账草稿（从 WorkBuddy 日报聚合）")
    sub = ap.add_subparsers(dest="action", required=True)
    dr = sub.add_parser("draft")
    dr.add_argument("--month", required=True)
    dr.add_argument("--source", action="append", default=None,
                    help="host=path 或 path；可重复（多机合并，不跨机去重）")
    dr.add_argument("--out", type=Path, required=True)
    dr.add_argument("--ledger", type=Path, default=None, help="现有月账，用于对照未入账日期")
    dr.add_argument("--host", default="")
    dr.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.action == "draft":
        raw = args.source or [str(Path.home() / "WorkBuddy")]
        sources: dict[str, Path] = {}
        for item in raw:
            if "=" in item:
                h, p = item.split("=", 1)
                sources[h] = Path(p)
            else:
                sources[args.host or "local"] = Path(item)
        if len(sources) > 1:
            data = merge(sources, args.month)
            if args.ledger:
                covered = ledger_dates(args.ledger)
                data["ledger"] = str(args.ledger)
                data["covered"] = sorted(d for d in covered if d.startswith(args.month))
                data["unbooked"] = [d["date"] for d in data["days"] if d["date"] not in covered]
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(render(data) + chr(10), encoding="utf-8")
        else:
            data = write(next(iter(sources.values())), args.month, args.out,
                         args.ledger, next(iter(sources)))
        if args.json:
            print(json.dumps({k: v for k, v in data.items() if k != "days"},
                             ensure_ascii=False, indent=2))
        else:
            print(f"ledger -> {args.out}")
            print(f"  {data['day_count']} 天 / {data['entry_count']} 条 / "
                  f"去重 {data['duplicates']} / {data['commits']} 个哈希引用")
        return 0
    return 2
