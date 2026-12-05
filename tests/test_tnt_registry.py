"""token verify --registry 的测试（tnt 对接：registry 全量复算）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from govrule import tnt


def _tree(files: dict[str, str]) -> Path:
    import shutil
    root = Path(tempfile.mkdtemp())
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return root


REGISTRY_OK = """schema: tnt/registry/v0
generated_at: "2026-12-06"
tokens:
  - id: "demo:a.txt#aaaa"
    digest: "sha256:{d}"
    size: 2
    kind: fact
    domain: repo
    source: "demo@{c}:a.txt"
    status: active
  - id: "demo:gone.txt#bbbb"
    digest: "sha256:0000"
    size: 2
    kind: fact
    domain: repo
    source: "demo@{c}:gone.txt"
    status: superseded
    superseded_by: "demo:a.txt#aaaa"
"""


class TestLoadRegistry(unittest.TestCase):
    def test_load_active_only_and_fill_schema(self):
        import hashlib
        root = _tree({"r/demo/a.txt": "hi", "r/demo/.keep": ""})
        demo = root / "r" / "demo"
        (demo / ".git").mkdir()
        raw = b"hi"
        d = hashlib.sha256(raw).hexdigest()
        c = "0" * 40
        reg = demo / "tnt-registry.yml"
        reg.write_text(REGISTRY_OK.format(d=d, c=c), encoding="utf-8", newline="\n")
        toks = tnt.load_registry(reg)
        self.assertEqual(len(toks), 1, "superseded 不应参与复算")
        self.assertEqual(toks[0]["schema"], tnt.SCHEMA)

    def test_bad_top_schema(self):
        root = _tree({})
        reg = root / "r.yml"
        reg.write_text("schema: wrong/v1\ntokens: []\n", encoding="utf-8")
        with self.assertRaises(tnt.TntError):
            tnt.load_registry(reg)

    def test_missing_registry(self):
        with self.assertRaises(tnt.TntError):
            tnt.load_registry(Path(tempfile.gettempdir()) / "no-such-registry.yml")


class TestVerifyRegistryEnd(unittest.TestCase):
    def test_verify_all_and_catch_drift(self):
        """全量复算：一致退出 0；改一个字节 → 退出 1。"""
        import hashlib
        import io
        import sys
        from contextlib import redirect_stdout

        from govrule.cli import main as cli_main

        root = _tree({"d/a.txt": "hi"})
        d = hashlib.sha256(b"hi").hexdigest()
        (root / "d" / ".git").mkdir()
        reg = root / "d" / "tnt-registry.yml"
        reg.write_text(f"""schema: tnt/registry/v0
tokens:
  - id: "d:a.txt#x"
    digest: "sha256:{d}"
    size: 2
    kind: fact
    domain: repo
    source: "d@{'0'*40}:a.txt"
    status: active
""", encoding="utf-8", newline="\n")

        def run():
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["token", "verify", "--registry", str(reg),
                               "--repos-root", str(root)])
            return rc, buf.getvalue()

        rc, out = run()
        self.assertEqual(rc, 0, out)
        self.assertIn("ok 1", out)
        (root / "d" / "a.txt").write_bytes(b"HI")   # 篡改
        rc, out = run()
        self.assertEqual(rc, 1, out)
        self.assertIn("mismatch 1", out)


if __name__ == "__main__":
    unittest.main()
