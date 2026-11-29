"""发版健康：PyPI 索引侧的版本事实（yank / 文件 / 与本地回执对照）。

为什么单开一个模块：**yank 是 PyPI 只能网页点的动作**。PEP 592 只规范了索引侧的
`data-yanked`，没规定写接口；Warehouse 的实现是登录态表单
（`POST /manage/project/<pkg>/release/<ver>/`，要 session + CSRF + Origin）。
`pypi/warehouse#12708` 开着、PR #16912 未合并，实测 `GET /api/projects/<pkg>/<ver>`
返回 404。所以「该 yank 的版本」不能靠脚本执行，只能靠在索引侧**查得出来**。

这个模块把「索引侧的事实」变成账单：
* 每个版本的 yank 状态与理由（JSON API + simple index 两处交叉核对）；
* 声明了要 yank 却没 yank 的缺口（`--expect-yanked`，可进例行检查）；
* 与本地 `evidence/receipts/` 的对照（发过的版本有没有回执）。

一条容易误解的规范细节（PEP 592「Installers」）：yank **保护不了精确 pin**——
`pip install govrule==1.31.0` 在 yank 之后照样装得上，只有不带 pin 的解析才会跳过。
把这条写在这里，是因为它决定了「yank 值不值得做」：它的收益是「新装不会误选」
与「页面上有理由」，不是「没人能装」。
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

INDEXES = {
    "pypi": "https://pypi.org",
    "testpypi": "https://test.pypi.org",
}

#: 用户代理带上包名：PyPI 的 API 政策要求「大量请求要能被识别」。
UA = "govrule-release-health/1 (+https://gitee.com/siwpan/govrule)"


def _normalize(name: str) -> str:
    """PEP 503 归一化：大小写、`.` `_` `-` 视为同一字符。"""
    return re.sub(r"[-_.]+", "-", name).lower()


def _get(url: str, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json, text/html"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:      # noqa: S310（只取 https）
        return resp.read()


class _SimpleIndex(HTMLParser):
    """抽 simple index 的锚点：文件名 + `data-yanked`（PEP 592 的权威面）。

    `None` 与 `""` 必须分开：前者是「没这个属性」，后者是「有属性、没写理由」。
    两者都当「未 yank」的话，索引里所有 yank 都会被静默读成正常版本 —— 而这正是
    这个模块存在的理由。
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str | None]] = []
        self._pending: tuple[bool, str | None] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        data = dict(attrs)
        self._pending = ("data-yanked" in data, data.get("data-yanked"))

    def handle_data(self, data: str) -> None:
        if self._pending is None:
            return
        has_attr, reason = self._pending
        self._pending = None
        self.links.append((data.strip(), (reason or "") if has_attr else None))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._pending = None


def _version_from_filename(filename: str, package: str) -> str:
    stem = filename
    for suffix in (".tar.gz", ".zip", ".whl"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    if not stem.lower().startswith(package.lower() + "-"):
        return ""
    # 只用原始大小写前缀切一刀：归一化会把版本里的 `-`（1.0.0-rc1）也吃掉。
    return stem[len(package) + 1:].split("-")[0]


def project_json(index: str, package: str) -> dict:
    base = INDEXES.get(index, index).rstrip("/")
    return json.loads(_get(f"{base}/pypi/{package}/json").decode("utf-8"))


def simple_index(index: str, package: str) -> dict[str, dict]:
    """simple index → {version: {"yanked": bool, "reason": str, "files": int}}。"""
    base = INDEXES.get(index, index).rstrip("/")
    html = _get(f"{base}/simple/{package}/").decode("utf-8", "replace")
    parser = _SimpleIndex()
    parser.feed(html)
    out: dict[str, dict] = {}
    for filename, yanked in parser.links:
        version = _version_from_filename(filename, package)
        if not version:
            continue
        row = out.setdefault(version, {"yanked": False, "reason": "", "files": 0})
        row["files"] += 1
        if yanked is not None:
            row["yanked"] = True
            row["reason"] = yanked or row["reason"]
    return out


def _version_key(version: str) -> tuple:
    """够用就好的排序键：数字段按数值，其余按字符串。"""
    parts: list[tuple[int, object]] = []
    for chunk in re.split(r"[.\-+]", version):
        parts.append((0, int(chunk)) if chunk.isdigit() else (1, chunk))
    return tuple(parts)


def _receipt_versions(repo: Path) -> set[str]:
    """本地回执覆盖的版本（读不出来就当空集：审计不该因为回执目录缺失而失败）。"""
    try:
        from . import receipt as _receipt
    except Exception:                                                # noqa: BLE001
        return set()
    out: set[str] = set()
    for item in _receipt.load_all(repo / "evidence" / "receipts"):
        _pkg, version = _receipt.package_version(item)
        if version:
            out.add(_normalize(version))
    return out


def audit(package: str, index: str = "pypi", *, expect_yanked: list[str] | None = None,
          repo: Path | None = None) -> dict:
    data = project_json(index, package)
    simple = simple_index(index, package)
    releases = {v: files for v, files in (data.get("releases") or {}).items() if files}

    rows = []
    for version in sorted(releases, key=_version_key, reverse=True):
        files = releases[version]
        from_json = any(f.get("yanked") for f in files)
        reason = next((f.get("yanked_reason") or "" for f in files if f.get("yanked")), "")
        from_simple = bool((simple.get(version) or {}).get("yanked"))
        rows.append({
            "version": version,
            "files": len(files),
            "upload_date": (files[0].get("upload_time_iso_8601") or "")[:10],
            "yanked": from_json,
            "reason": reason,
            "simple_yanked": from_simple,
            # 两处不一致不是「谁错了」，而是缓存/登记滞后的信号，要能看到而不是被抹平。
            "stale": from_json != from_simple,
        })

    wanted = [w.strip() for w in (expect_yanked or []) if w.strip()]
    gaps = [w for w in wanted if not any(r["version"] == w and r["yanked"] for r in rows)]

    # 发布密度：一天发十几个版本不是勤奋，是把版本号当草稿纸。
    # PyPI 的版本号永不复用，发出去的号就是烧掉的号——这条只在事后看得见，
    # 所以让它每次 audit 都摆出来（阈值 3：正常一天一两版，超过就是连发）。
    per_day: dict[str, int] = {}
    for row in rows:
        if row["upload_date"]:
            per_day[row["upload_date"]] = per_day.get(row["upload_date"], 0) + 1

    receipts = _receipt_versions(repo) if repo else set()
    return {
        "package": package,
        "index": index,
        "latest": (data.get("info") or {}).get("version", ""),
        "rows": rows,
        "expect_yanked": wanted,
        "gaps": gaps,
        "stale": [r["version"] for r in rows if r["stale"]],
        "busy_days": {d: c for d, c in sorted(per_day.items()) if c > 3},
        "without_receipt": [r["version"] for r in rows
                            if receipts and _normalize(r["version"]) not in receipts],
    }


def _print_audit(result: dict, limit: int) -> None:
    package = result["package"]
    print(f"{package}  index={result['index']}  latest={result['latest']}  "
          f"versions={len(result['rows'])}")
    print(f"{'版本':<16}{'文件':<6}{'yank':<8}理由")
    shown = result["rows"][:limit] if limit else result["rows"]
    for row in shown:
        mark = "YANKED" if row["yanked"] else "-"
        note = row["reason"] or "-"
        if row["stale"]:
            note += "  (simple index 状态不一致)"
        print(f"{row['version']:<16}{row['files']:<6}{mark:<8}{note}")
    if limit and len(result["rows"]) > limit:
        print(f"… 另有 {len(result['rows']) - limit} 个版本未显示（--limit 0 看全部）")

    if result["expect_yanked"]:
        if result["gaps"]:
            print(f"缺口：声明要 yank 但索引里仍是正常版本 → {', '.join(result['gaps'])}")
        else:
            print("核对：声明的 yank 全部已在索引生效")
    if result["busy_days"]:
        days = ", ".join(f"{d}×{c}" for d, c in result["busy_days"].items())
        print(f"发布密度：{days}（同日 >3 版；版本号在 PyPI 上永不复用，能攒就攒）")
    if result["without_receipt"]:
        head = ", ".join(result["without_receipt"][:6])
        more = "" if len(result["without_receipt"]) <= 6 else " …"
        print(f"无本地回执：{head}{more}（共 {len(result['without_receipt'])} 版）")


YANK_STEPS = """\
yank 没有 API —— PyPI 至今只提供网页操作。全部动作是这三步：

  1) 打开  {manage}
  2) 找到 {version} 那行 → Options → Yank，理由填：
       {reason}
  3) 回来验证（生效后这里应显示 YANKED）：
       govrule release audit --package {package}{index_arg} --expect-yanked {version}

为什么不能脚本（2026-11-29 实测，不是"没查"）：
  * PEP 592 只规定索引侧的 `data-yanked`，没有写接口；
  * Warehouse 的 yank 是登录态表单 POST /manage/project/<pkg>/release/<ver>/，
    要 session + CSRF token + Origin/Referer 三者齐全（pypa/packaging-problems#633 实测
    `400 Bad CSRF Origin`）；
  * pypi/warehouse#12708（Make it possible to programmatically yank）仍 open，
    PR #16912（`PATCH /api/projects/<pkg>/<ver>`）未合并，实测该端点 404；
  * API token 是 upload-only，换不来会话；把它升级成"存密码"只为省三次点击，不值得。

一条容易被误解的规范细节：yank **拦不住精确 pin**（PEP 592 允许 `==` / `===` 仍装），
所以 yank 的收益是「不带 pin 的解析会跳过」+「页面与索引里留下理由」。
真正能拦住自己人的是消费者侧的 `!=`（见 README「发版」）。
"""


def yank_recipe(package: str, version: str, index: str = "pypi", reason: str = "") -> str:
    base = INDEXES.get(index, index).rstrip("/")
    return YANK_STEPS.format(
        manage=f"{base}/manage/project/{package}/releases/",
        version=version,
        reason=reason or "（写清为什么：使用者要据此判断该不该继续用）",
        package=package,
        index_arg="" if index == "pypi" else f" --index {index}",
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="release",
                                 description="发版健康：PyPI 索引侧的版本事实（yank / 文件 / 回执对照）")
    sub = ap.add_subparsers(dest="action", required=True)

    au = sub.add_parser("audit", help="查索引侧的版本状态与 yank 缺口")
    au.add_argument("--package", required=True)
    au.add_argument("--index", default="pypi")
    au.add_argument("--expect-yanked", action="append", default=[],
                    help="声明应当已 yank 的版本；未生效则列出缺口（可重复）")
    au.add_argument("--check-receipts", action="store_true",
                    help="与本地 evidence/receipts 对照（默认不查：历史版本没有回执是既成事实）")
    au.add_argument("--repo", type=Path, default=None,
                    help="--check-receipts 时读哪个仓（默认当前目录）")
    au.add_argument("--limit", type=int, default=15, help="显示前 N 个版本（0 = 全部）")
    au.add_argument("--json", action="store_true")

    rc = sub.add_parser("yank-recipe", help="打印 yank 的精确操作与事后验证（没有 API）")
    rc.add_argument("--package", required=True)
    rc.add_argument("--version", required=True)
    rc.add_argument("--index", default="pypi")
    rc.add_argument("--reason", default="")

    args = ap.parse_args(argv)

    if args.action == "yank-recipe":
        print(yank_recipe(args.package, args.version, args.index, args.reason))
        return 0

    result = audit(args.package, args.index,
                   expect_yanked=args.expect_yanked,
                   repo=(args.repo or Path.cwd()) if args.check_receipts else None)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_audit(result, args.limit)
    # 缺口是「声明了却没做到」，属于可执行的不一致：退出码非 0，能被例行检查接住。
    return 1 if result["gaps"] else 0
