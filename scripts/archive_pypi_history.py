"""把 govrule 在 PyPI 上的全部历史版本归档到本地，并生成保留/删除清单。

为什么要先归档再删：PyPI 的删除**永久不可逆**，且「文件名（项目+版本+类型）永不复用」。
git tag 能重建源码，但 wheel 是构建产物——同一份源码在不同 setuptools / 打包环境下
不保证字节一致。要让「删了还能查」成立，只能先把字节拿下来。

输出：
  <archive>/<version>/<filename>     原始分发物
  <archive>/manifest.json            版本 / 文件 / sha256 / 上传时间 / yank 状态
  <archive>/keep-delete.json         保留与删除清单（三处共用同一份）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

#: 默认落在当前目录的 `archive/`（已在 .gitignore 里）：分发物是构建产物，
#: 不该进源码仓，也别写死某台机器的归档盘——换机就废的脚本等于没有脚本。
UA = "govrule-archive/1 (+https://gitee.com/siwpan/govrule)"


def vkey(version: str) -> tuple:
    parts = []
    for chunk in re.split(r"[.\-+]", version):
        parts.append((0, int(chunk)) if chunk.isdigit() else (1, chunk))
    return tuple(parts)


def plan(versions: list[str]) -> tuple[list[str], list[str]]:
    """保留：0.1.0 + 每 10 个 minor 的末版 + 1.0.0 + 1.31 全系。其余删。"""
    last_of_minor: dict[str, str] = {}
    for v in versions:
        last_of_minor[".".join(v.split(".")[:2])] = v

    keep = {"0.1.0", "1.0.0"}
    for minor, last in last_of_minor.items():
        try:
            micro = int(minor.split(".")[1])
        except (IndexError, ValueError):
            continue
        if micro % 10 == 0:                       # 0.10 / 0.20 / … / 1.10 / 1.20 / 1.30
            keep.add(last)
    keep |= {v for v in versions if v.startswith("1.31.")}

    kept = sorted((v for v in versions if v in keep), key=vkey)
    dropped = sorted((v for v in versions if v not in keep), key=vkey)
    return kept, dropped


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="归档 PyPI 全部分发物并生成保留/删除清单")
    ap.add_argument("--package", default=Path(__file__).resolve().parents[1].name)
    ap.add_argument("--index", default="pypi")
    ap.add_argument("--archive", type=Path, default=Path("archive/pypi-history"))
    args = ap.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from govrule.release_health import project_json

    archive = args.archive
    data = project_json(args.index, args.package)
    releases = {v: files for v, files in data["releases"].items() if files}
    versions = sorted(releases, key=vkey)
    kept, dropped = plan(versions)

    archive.mkdir(parents=True, exist_ok=True)
    manifest = {"package": args.package, "archived_at": None, "versions": []}

    total = sum(len(files) for files in releases.values())
    done = 0
    bad: list[str] = []
    for version in versions:
        folder = archive / version
        folder.mkdir(exist_ok=True)
        entry = {"version": version, "files": [],
                 "upload_time": releases[version][0].get("upload_time_iso_8601", ""),
                 "yanked": any(f.get("yanked") for f in releases[version])}
        for f in releases[version]:
            name, url = f["filename"], f["url"]
            # 老版本没有 sha256（PyPI 只对较晚上传的给 digest），只有 md5_digest。
            # 不校验就归档等于不归档：这里按「sha256 优先、回落 md5、都没有才放弃校验」处理，
            # 并在 manifest 里如实记下用的是哪一种。
            # 两种 JSON 结构：`releases` 里 digest 在顶层（sha256 / md5_digest），
            # `urls` 里在 `digests` 对象下。都认，否则新版本归档会 KeyError。
            digests = f.get("digests") or {}
            sha = f.get("sha256") or digests.get("sha256") or ""
            md5 = f.get("md5_digest") or digests.get("md5") or ""
            target = folder / name
            if target.is_file():
                blob = target.read_bytes()
                ok = (hashlib.sha256(blob).hexdigest() == sha) if sha else                      (hashlib.md5(blob).hexdigest() == md5 if md5 else True)   # noqa: S324
                if not ok:
                    blob = b""
            else:
                blob = b""
            if not blob:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=60) as resp:      # noqa: S310
                    blob = resp.read()
                if sha and hashlib.sha256(blob).hexdigest() != sha:
                    bad.append(f"{version}/{name}: sha256 不符")
                    continue
                if not sha and md5 and hashlib.md5(blob).hexdigest() != md5:   # noqa: S324
                    bad.append(f"{version}/{name}: md5 不符")
                    continue
                target.write_bytes(blob)
            entry["files"].append({
                "file": name, "bytes": len(blob),
                "sha256": hashlib.sha256(blob).hexdigest(),
                "digest_from_index": "sha256" if sha else ("md5" if md5 else "none"),
            })
            done += 1
            print(f"[{done}/{total}] {version}/{name}", flush=True)
        manifest["versions"].append(entry)

    from datetime import datetime, timezone
    manifest["archived_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (archive / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (archive / "keep-delete.json").write_text(json.dumps({
        "package": args.package,
        "policy": "锚点：0.1.0 + 每 10 个 minor 的末版 + 1.0.0 + 1.31 全系",
        "keep": kept,
        "delete": dropped,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"\n保留 {len(kept)}：{', '.join(kept)}")
    print(f"删除 {len(dropped)}；归档 {done}/{total} 个文件 → {archive}")
    if bad:
        print("校验失败：", *bad, sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
