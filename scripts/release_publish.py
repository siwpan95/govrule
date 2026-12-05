#!/usr/bin/env python3
"""一键发版：build → twine check → TestPyPI（重试）→ 装包验证 → PyPI（重试）。

为什么有这份脚本（2026-12-06，2.2.0/2.2.1/2.2.2 三次实发之后）：
* **TestPyPI 先行**是纪律，但流程靠人记：今天 2.2.0 的发布包缺 govrule.domains
  子包，正是「先上 TestPyPI 并装包验证」抓出来的——手工作业漏一步就是事故；
* TestPyPI 网络会抖（实测 ConnectionResetError 10054），需要**重试**而不是手点；
* 「装包验证」不能听 pip 的（索引延迟/环境污染），要**直接下载 wheel 解包查关键模块**；
* BOM 坑：PowerShell 5.1 写配置文件带 BOM，Python json 解析器拒绝——脚本全程
  UTF-8 无 BOM 写文件（本脚本自身不写配置，只读）。

用法（在仓根）：
    python scripts/release_publish.py                       # 全流程
    python scripts/release_publish.py --skip-testpypi       # 跳过测试仓（紧急）
    python scripts/release_publish.py --verify govrule.domains  # 指定要验的模块前缀
    python scripts/release_publish.py --dry-run             # 只做到装包验证，不上正式
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
import urllib.request
import zipfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIMPLE = "https://test.pypi.org/simple/{name}/"
OFFICIAL = "https://pypi.org/simple/{name}/"


def run(cmd: list[str], allow_fail: bool = False) -> int:
    print(f"\n==> {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode != 0 and not allow_fail:
        sys.exit(proc.returncode)
    return proc.returncode


def project_info() -> tuple[str, str]:
    """从 pyproject 读发行名与版本（版本走 _version.py 的动态 attr 时留给 build 判）。"""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^name\s*=\s*"([^"]+)"', text, re.M)
    if not m:
        sys.exit("pyproject.toml 缺 name")
    name = m.group(1)
    vm = (ROOT / "govrule" / "_version.py")
    ver = ""
    if vm.is_file():
        mv = re.search(r'__version__\s*=\s*"([^"]+)"', vm.read_text(encoding="utf-8"))
        ver = mv.group(1) if mv else ""
    return name, ver


def upload(dist: Path, repo: str | None, attempts: int = 3) -> None:
    for i in range(1, attempts + 1):
        cmd = ["python", "-m", "twine", "upload", *[str(p) for p in dist.iterdir()],
               "--disable-progress-bar"]
        if repo:
            cmd += ["-r", repo]
        rc = run(cmd, allow_fail=True)
        if rc == 0:
            print(f"[upload:{repo or 'pypi'}] ok（第 {i} 次）")
            return
        print(f"[upload:{repo or 'pypi'}] 第 {i} 次失败，5s 后重试…", file=sys.stderr)
        time.sleep(5)
    sys.exit(f"[upload:{repo or 'pypi'}] {attempts} 次均失败")


def fetch_wheel_url(name: str, version: str, attempts: int = 10, wait: int = 6) -> str:
    """TestPyPI simple 页按版本抓 wheel（新上传有索引延迟，重试等待）。"""
    pat = re.compile(rf'href="([^"]*{re.escape(name)}-{re.escape(version)}-py3-none-any\.whl[^"]*)"')
    for i in range(1, attempts + 1):
        try:
            html = urllib.request.urlopen(SIMPLE.format(name=name), timeout=30).read().decode("utf-8", "replace")
            m = pat.search(html)
            if m:
                url = m.group(1)
                if not url.startswith("http"):
                    url = "https://test.pypi.org" + (url if url.startswith("/") else "/" + url)
                return url
        except OSError as exc:
            print(f"[verify] 索引读取失败（{i}/{attempts}）：{exc}", file=sys.stderr)
        print(f"[verify] 等待索引（{i}/{attempts}）…")
        time.sleep(wait)
    sys.exit("[verify] TestPyPI 索引里等不到 wheel")


def verify_wheel(name: str, version: str, verify_prefix: str) -> None:
    url = fetch_wheel_url(name, version)
    print(f"\n==> 下载 wheel：{url[:80]}…")
    raw = urllib.request.urlopen(url, timeout=120).read()
    z = zipfile.ZipFile(BytesIO(raw))
    names = z.namelist()
    hits = [n for n in names if n.startswith(verify_prefix.replace(".", "/") + "/")]
    print(f"[verify] wheel {len(raw)} 字节，{len(names)} 个文件；{verify_prefix} 命中 {len(hits)} 个")
    if not hits:
        sys.exit(f"[verify] 失败：wheel 里没有 {verify_prefix}/ —— 发布包缺模块")
    # 版本一致性（dist-info/METADATA）
    meta = [n for n in names if n.endswith(".dist-info/METADATA")]
    if meta:
        head = z.read(meta[0]).decode("utf-8", "replace")[:400]
        print("[verify] METADATA 头：", head.splitlines()[1] if len(head.splitlines()) > 1 else "")


def main() -> int:
    ap = argparse.ArgumentParser(description="一键发版（TestPyPI 先行 + 装包验证）")
    ap.add_argument("--skip-testpypi", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="做到装包验证即停（不上正式）")
    ap.add_argument("--verify", default="govrule.domains", help="必须要存在于 wheel 的模块前缀")
    ap.add_argument("--attempts", type=int, default=3)
    args = ap.parse_args()

    name, version = project_info()
    print(f"[release] {name} {version}（{ROOT}）")

    dist = ROOT / "dist"
    run(["python", "-m", "build"])
    run(["python", "-m", "twine", "check", *[str(p) for p in dist.iterdir()]])

    if not args.skip_testpypi:
        upload(dist, "testpypi", args.attempts)
        verify_wheel(name, version, args.verify)
        if args.dry_run:
            print("\n[release] dry-run：装包验证通过，未上正式 PyPI。")
            return 0
    upload(dist, None, args.attempts)
    print(f"\n[release] 完成：{name} {version} 已上 PyPI。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
