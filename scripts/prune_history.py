"""按保留清单清理历史：Gitee releases + git tag（本地与双远端）。

**PyPI 不在这里删**：它没有删除 API（yank 也没有），只能网页操作。本脚本只做能脚本化的两面，
并保证与 PyPI 用同一份清单（`keep-delete.json`），避免三处留下不同的历史边界。

安全设计：
* 默认 `--dry-run`：只打印，不动；
* `--yes` 才真删；
* 保留清单里的绝不动（每次操作前断言，不是靠人记得）；
* Gitee token 走 `git credential fill`（本机凭据管理器），不落盘、不进日志。

可逆性：删 release 不删 tag 本身，但本脚本会连着删 tag。tag 只是指针，
commit 仍在历史里——重建 tag 随时可做（`git tag v1.2.3 <sha>`）。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

GITEE_API = "https://gitee.com/api/v5"


def _credential(host: str) -> tuple[str, str]:
    """从 git credential 取凭据（Windows 下走 credential manager）。"""
    out = subprocess.run(["git", "credential", "fill"], input=f"protocol=https\nhost={host}\n\n",
                         capture_output=True, text=True, encoding="utf-8")
    fields = dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)
    return fields.get("username", ""), fields.get("password", "")


def _gitee_delete(repo: str, release_id: int, token: str) -> tuple[bool, str]:
    url = f"{GITEE_API}/repos/{repo}/releases/{release_id}?access_token={urllib.parse.quote(token)}"
    req = urllib.request.Request(url, method="DELETE")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:          # noqa: S310
            return resp.status in (200, 204), f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code} {exc.read()[:120].decode('utf-8', 'replace')}"
    except OSError as exc:
        return False, str(exc)[:120]


def _run(*args: str) -> tuple[int, str]:
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="按 keep-delete.json 清理 Gitee releases 与 git tag")
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--repo", default="siwpan/govrule", help="Gitee owner/name")
    ap.add_argument("--git-dir", type=Path, default=Path("."))
    ap.add_argument("--remotes", default="origin,github")
    ap.add_argument("--yes", action="store_true", help="真删；不给就只打印")
    args = ap.parse_args(argv)

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    keep = set(plan["keep"])
    drop = [v for v in plan["delete"] if v not in keep]
    if len(drop) != len(plan["delete"]):
        print("计划自相矛盾：delete 与 keep 有交集", file=sys.stderr)
        return 2

    print(f"保留 {len(keep)} 个；待删 {len(drop)} 个版本")
    print("保留：", ", ".join(plan["keep"]))
    if not args.yes:
        print("\n（dry-run）前 10 个待删：", ", ".join(drop[:10]))
        print("（dry-run）不动任何东西。加 --yes 执行。")
        return 0

    # 1) Gitee releases
    _, token = _credential("gitee.com")
    if not token:
        print("取不到 Gitee 凭据，跳过 releases", file=sys.stderr)
        return 2
    releases: list[dict] = []
    page = 1
    while True:
        url = f"{GITEE_API}/repos/{args.repo}/releases?per_page=100&page={page}"
        with urllib.request.urlopen(url, timeout=30) as resp:          # noqa: S310
            batch = json.load(resp)
        if not batch:
            break
        releases.extend(batch)
        page += 1

    ok = bad = 0
    for rel in releases:
        version = rel["tag_name"].removeprefix("v")
        if version in keep:
            continue
        assert version in drop, f"{version} 不在删除清单里，拒绝动手"
        done, detail = _gitee_delete(args.repo, rel["id"], token)
        ok, bad = (ok + 1, bad) if done else (ok, bad + 1)
        print(f"  release {rel['tag_name']:<12} {'deleted' if done else 'FAIL ' + detail}")
    print(f"Gitee releases：删 {ok}，失败 {bad}")

    # 2) git tag：远端先删，再删本地。分批是因为一次传 130+ 个 ref，
    #    任一 ref 在远端不存在就会整批失败——分批能把失败面缩小到 40 个。
    tags = [f"v{v}" for v in drop]
    for remote in [r.strip() for r in args.remotes.split(",") if r.strip()]:
        removed = failed = 0
        for start in range(0, len(tags), 40):
            batch = tags[start:start + 40]
            code, _out = _run("git", "-C", str(args.git_dir), "push", remote, "--delete", *batch)
            if code == 0:
                removed += len(batch)
                continue
            for tag in batch:                      # 整批失败就逐条试，找出到底是哪一个
                one, _ = _run("git", "-C", str(args.git_dir), "push", remote, "--delete", tag)
                removed, failed = (removed + 1, failed) if one == 0 else (removed, failed + 1)
        print(f"远端 {remote}：删 {removed}，失败 {failed}")
    code, out = _run("git", "-C", str(args.git_dir), "tag", "-d", *tags)
    print(f"本地 tag：exit {code}；删 {len([l for l in out.splitlines() if 'deleted' in l])} 个")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
