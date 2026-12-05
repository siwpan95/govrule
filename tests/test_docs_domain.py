"""docs 域适配器测试（SPEC-002 §5 P1）。

验收三件事：
* universe 与 repo 域的 (pattern, exclude) 语义同构（dual-run 的可比性前提）；
* facts 的 md 结构事实是**可复算派生值**（同一字节 → 同一事实，含 fence 边界）；
* evidence 只给指针不存正文（cite 指向首个小节）。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from govrule.domains import DomainError, get, known
from govrule.domains.docs_domain import DocsAdapter
from govrule.facts import Repo


def _tree(files: dict[str, str]) -> Path:
    root = Path(tempfile.mkdtemp())
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return root


class TestDocsDomain(unittest.TestCase):
    def test_registered_and_known(self):
        self.assertIn("repo", known())
        self.assertIn("docs", known())
        self.assertIsInstance(get("docs"), DocsAdapter)

    def test_universe_md_only(self):
        root = _tree({"a.md": "# A\n", "b.txt": "x", "sub/c.md": "c\n"})
        got = sorted(o.locator for o in DocsAdapter().universe(root, {}))
        self.assertEqual(got, ["a.md", "sub/c.md"])

    def test_universe_pattern_exclude_parity(self):
        """与 repo 域同一 (pattern, exclude) 语义。"""
        root = _tree({"docs/a.md": "# A\n", "docs/b.md": "b\n", "src/c.md": "c\n"})
        ad = DocsAdapter()
        got = sorted(o.locator for o in ad.universe(root, {"pattern": "docs/**/*.md"}))
        self.assertEqual(got, ["docs/a.md", "docs/b.md"])
        got2 = sorted(o.locator for o in DocsAdapter().universe(
            root, {"exclude": ["src/**"]}))
        self.assertEqual(got2, ["docs/a.md", "docs/b.md"])

    def test_facts_structure(self):
        md = "# Title\n\nIntro [link](https://a.b).\n\n## Sec\n\n```py\nx = 1\n```\n\n[a](../b.md)\n"
        root = _tree({"d.md": md})
        ad = DocsAdapter()
        ref = next(ad.universe(root, {}))
        f = ad.facts(ref)
        inp = f["input"]
        self.assertEqual(inp["headings"], 2)
        self.assertEqual(inp["h1"], 1)
        self.assertEqual(inp["links"], 2)      # 两个链接（fence 内的不算）
        self.assertEqual(inp["code_blocks"], 1)
        self.assertEqual(f["data"], {})
        self.assertTrue(inp["digest"].startswith("sha256:"))

    def test_facts_deterministic(self):
        md = "# T\n\ntext\n"
        root = _tree({"d.md": md})
        a, b = DocsAdapter(), DocsAdapter()
        f1 = a.facts(next(a.universe(root, {})))
        f2 = b.facts(next(b.universe(root, {})))
        self.assertEqual(f1["input"]["digest"], f2["input"]["digest"])
        self.assertEqual(f1["input"]["links"], f2["input"]["links"])

    def test_evidence_pointer_only(self):
        root = _tree({"d.md": "# T\n\nbody\n"})
        ad = DocsAdapter()
        ref = next(ad.universe(root, {}))
        ev = ad.evidence(ref, ad.facts(ref))
        self.assertEqual(ev["cite"], "heading:1")
        self.assertIn("digest", ev)
        self.assertNotIn("body", str(ev))      # 不存正文

    def test_unknown_domain_raises(self):
        with self.assertRaises(DomainError):
            get("no-such-domain")


if __name__ == "__main__":
    unittest.main()
