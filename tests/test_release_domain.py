"""P1-6：release 域适配器的测试（清单/statement/判据/独立复算）。"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path

from govrule.domains import release_domain as rd


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _make_dist(root: Path, version="1.2.3", with_sdist=True, with_pkg=True) -> Path:
    dist = root / "dist"
    dist.mkdir()
    wheel = dist / f"demo-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr(f"demo-{version}.dist-info/METADATA",
                   f"Name: demo\nVersion: {version}\nSummary: demo\n")
        if with_pkg:
            z.writestr("demo/__init__.py", "# demo\n")
    if with_sdist:
        sdist = dist / f"demo-{version}.tar.gz"
        sdist.write_bytes(b"fake sdist")
    # 版本文件
    (root / "pyproject.toml").write_text(f'[project]\nname = "demo"\nversion = "{version}"\n',
                                          encoding="utf-8")
    pkg = root / "demo"
    pkg.mkdir(exist_ok=True)
    (pkg / "_version.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    return dist


class TestReleaseManifest(unittest.TestCase):
    def test_manifest_artifacts_and_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dist = _make_dist(root)
            mf = rd.manifest(dist)
            kinds = sorted(a["kind"] for a in mf["artifacts"])
            self.assertEqual(kinds, ["sdist", "wheel"])
            self.assertEqual(mf["metadata"]["version"], "1.2.3")
            for a in mf["artifacts"]:
                self.assertEqual(a["sha256"], _sha(dist / a["file"]))

    def test_statement_matches_intoto(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mf = rd.manifest(_make_dist(root))
            st = rd.statement(mf)
            self.assertEqual(st["_type"], rd.STATEMENT_TYPE)
            self.assertEqual(st["predicateType"], rd.PREDICATE_TYPE)
            for subj in st["subject"]:
                self.assertRegex(subj["digest"]["sha256"], r"^[a-f0-9]{64}$")

    def test_statement_digest_independently_recomputable(self):
        """验收：产出的证据可被独立脚本复算。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dist = _make_dist(root)
            st = rd.statement(rd.manifest(dist))
            for subj in st["subject"]:
                self.assertEqual(subj["digest"]["sha256"], _sha(dist / subj["name"]))


class TestReleaseChecks(unittest.TestCase):
    def _checks(self, root: Path, dist: Path):
        return rd.checks(dist, root / "pyproject.toml", root / "demo" / "_version.py")

    def test_all_pass(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(self._checks(root, _make_dist(root)), [])

    def test_r1_missing_sdist(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codes = [f["code"] for f in self._checks(root, _make_dist(root, with_sdist=False))]
            self.assertIn("R1-dual-artifacts", codes)

    def test_r3_version_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dist = _make_dist(root)
            # 改 pyproject 版本 → 三处不一致
            (root / "pyproject.toml").write_text('[project]\nversion = "9.9.9"\n', encoding="utf-8")
            codes = [f["code"] for f in self._checks(root, dist)]
            self.assertIn("R3-version-three", codes)

    def test_r4_empty_wheel(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codes = [f["code"] for f in self._checks(root, _make_dist(root, with_pkg=False))]
            self.assertIn("R4-wheel-content", codes)


if __name__ == "__main__":
    unittest.main()
