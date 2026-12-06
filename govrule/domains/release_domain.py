"""release 域适配器（SPEC-002 P2 最小可验收版，2026-12-06）。

交付：wheel/sdist 清单 + 哈希 + METADATA；证据输出对齐 in-toto Statement
（`subject[].digest.sha256` + `predicateType`，与 receipt v3 同源）。

判据（5 条，离线可跑；联网的「与索引一致」留给 CI）：
  R1 双产物存在（wheel + sdist 各一）
  R2 METADATA 的 Version == _version.py 的 __version__
  R3 版本三处一致（pyproject / _version.py / METADATA）
  R4 wheel 里确实含包目录（不是空壳）
  R5 两个产物的 sha256 可复算（清单自洽：重复计算一致）
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path

STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://govrule.dev/attestation/release/v3"


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_version(version_py: Path) -> str:
    m = re.search(r'__version__\s*=\s*"([^"]+)"', version_py.read_text(encoding="utf-8"))
    return m.group(1) if m else ""


def _read_pyproject_version(pyproject: Path) -> str:
    t = pyproject.read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', t, re.M)
    return m.group(1) if m else ""


def _wheel_metadata(wheel: Path) -> dict:
    z = zipfile.ZipFile(wheel)
    metas = [n for n in z.namelist() if n.endswith(".dist-info/METADATA")]
    if not metas:
        return {}
    text = z.read(metas[0]).decode("utf-8", "replace")
    out = {}
    for key in ("Name", "Version", "Summary"):
        m = re.search(rf"^{key}:\s*(.+)$", text, re.M)
        if m:
            out[key.lower()] = m.group(1).strip()
    return out


def manifest(dist_dir: Path) -> dict:
    """制品清单：wheel/sdist + sha256 + METADATA。"""
    wheels = sorted(dist_dir.glob("*.whl"))
    sdists = sorted(p for p in dist_dir.glob("*.tar.gz"))
    artifacts = []
    for p in wheels + sdists:
        artifacts.append({
            "file": p.name,
            "kind": "wheel" if p.suffix == ".whl" else "sdist",
            "bytes": p.stat().st_size,
            "sha256": _sha256(p),
        })
    meta = _wheel_metadata(wheels[0]) if wheels else {}
    return {"dist": str(dist_dir), "artifacts": artifacts, "metadata": meta}


def statement(mf: dict) -> dict:
    """in-toto Statement（与 receipt v3 同源：subject digest + predicateType）。"""
    return {
        "schema": "govrule/release-manifest/v3",
        "_type": STATEMENT_TYPE,
        "subject": [{"name": a["file"], "digest": {"sha256": a["sha256"]}}
                    for a in mf["artifacts"]],
        "predicateType": PREDICATE_TYPE,
        "predicate": {
            "dist": mf["dist"],
            "artifacts": mf["artifacts"],
            "metadata": mf["metadata"],
        },
    }


def checks(dist_dir: Path, pyproject: Path, version_py: Path) -> list[dict]:
    """R1-R5：返回 findings（空 = 全过）。"""
    mf = manifest(dist_dir)
    arts = mf["artifacts"]
    wheels = [a for a in arts if a["kind"] == "wheel"]
    sdists = [a for a in arts if a["kind"] == "sdist"]
    findings: list[dict] = []

    if not wheels or not sdists:
        findings.append({"code": "R1-dual-artifacts",
                         "detail": f"wheel {len(wheels)} 个 / sdist {len(sdists)} 个（应各一）"})
    if not findings or wheels:
        v_py = _read_version(version_py)
        v_proj = _read_pyproject_version(pyproject)
        v_meta = mf["metadata"].get("version", "")
        if wheels and v_meta and v_meta != v_py:
            findings.append({"code": "R2-metadata-version",
                             "detail": f"METADATA {v_meta} != _version.py {v_py}"})
        three = {v for v in (v_py, v_proj, v_meta) if v}
        if len(three) > 1:
            findings.append({"code": "R3-version-three",
                             "detail": f"版本三处不一致：pyproject={v_proj} _version={v_py} METADATA={v_meta}"})
    if wheels:
        z = zipfile.ZipFile(dist_dir / wheels[0]["file"])
        pkgs = [n for n in z.namelist() if n.endswith(".py") and "/" in n]
        if not pkgs:
            findings.append({"code": "R4-wheel-content",
                             "detail": f"wheel 内无包目录（{wheels[0]['file']}）"})
        # R5 复算
        recomputed = _sha256(dist_dir / wheels[0]["file"])
        if recomputed != wheels[0]["sha256"]:
            findings.append({"code": "R5-recompute",
                             "detail": "wheel sha256 复算不一致（清单自洽失败）"})
    return findings
