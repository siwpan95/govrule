"""域适配器与 domain.yml 的 P0 测试（SPEC-002 §5 P0 切片）。

验收对齐 SPEC-002 §7 判据 1/5：
* universe 与现有 evaluator 的判定域**同源**（同一份 Repo.files）；
* facts 的 input/data 二分成立、digest 与 tnt 同口径；
* domain.yml 的坏输入逐类判红（负向夹具）。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from govrule import domains
from govrule.domains import DomainError, ObjectRef
from govrule.domains.domain_yaml import parse_domain
from govrule.domains.repo_domain import RepoAdapter
from govrule.facts import Repo
from govrule.tnt import digest_bytes


def _tree(files: dict[str, str]) -> Path:
    import shutil
    tmp = tempfile.mkdtemp()
    root = Path(tmp)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return root


class TestObjectRef(unittest.TestCase):
    def test_frozen(self):
        ref = ObjectRef(domain="repo", id="a", kind="file", locator="a")
        with self.assertRaises(Exception):
            ref.id = "b"  # type: ignore[misc]

    def test_digest_defaults_empty(self):
        self.assertEqual(ObjectRef("repo", "a", "file", "a").digest, "")


class TestRegistry(unittest.TestCase):
    def test_repo_registered(self):
        self.assertIn("repo", domains.known())
        self.assertEqual(domains.get("repo").domain, "repo")

    def test_unknown_domain_raises(self):
        with self.assertRaises(DomainError):
            domains.get("no-such-domain")

    def test_duplicate_register_raises(self):
        with self.assertRaises(DomainError):
            domains.register(RepoAdapter())

    def test_protocol_runtime_checkable(self):
        self.assertIsInstance(RepoAdapter(), domains.Adapter)


class TestRepoAdapter(unittest.TestCase):
    def test_universe_matches_repo_files(self):
        root = _tree({"a.txt": "A", "d/b.txt": "BB"})
        got = sorted(r.locator for r in RepoAdapter().universe(root, {}))
        # 与 evaluator 的判定域同源：同一份 Repo.files("**/*")
        self.assertEqual(got, Repo(root).files("**/*"))

    def test_universe_exclude_cfg(self):
        root = _tree({"a.txt": "A", "skip/big.bin": "X", "d/b.txt": "BB"})
        got = sorted(r.locator for r in RepoAdapter().universe(root, {"exclude": ["skip/**"]}))
        self.assertEqual(got, ["a.txt", "d/b.txt"])

    def test_facts_input_data_split_and_digest_parity(self):
        root = _tree({"a.txt": "hello\n"})
        ad = RepoAdapter()
        ref = next(iter(ad.universe(root, {})))
        f = ad.facts(ref)
        self.assertEqual(set(f), {"input", "data"})
        self.assertEqual(f["data"], {})
        raw = (root / "a.txt").read_bytes()
        want_digest, want_size = digest_bytes(raw)   # 与 tnt 同一口径
        self.assertEqual(f["input"]["digest"], want_digest)
        self.assertEqual(f["input"]["bytes"], want_size)
        self.assertEqual(f["input"]["lines"], 1)

    def test_facts_before_universe_fails_loud(self):
        with self.assertRaises(DomainError):
            RepoAdapter().facts(ObjectRef("repo", "a", "file", "a"))

    def test_missing_object_fails_loud(self):
        root = _tree({"a.txt": "A"})
        ad = RepoAdapter()
        ad.universe(root, {})
        with self.assertRaises(DomainError):
            ad.facts(ObjectRef("repo", "nope", "file", "nope"))

    def test_evidence_is_pointer_not_content(self):
        root = _tree({"a.txt": "hello\n"})
        ad = RepoAdapter()
        ref = next(iter(ad.universe(root, {})))
        ev = ad.evidence(ref, ad.facts(ref))
        self.assertEqual(ev["shape"], "file")
        self.assertTrue(ev["digest"].startswith("sha256:"))
        # 证据不存正文：值里不能出现文件内容
        self.assertNotIn("hello", str(ev))


class TestDomainYaml(unittest.TestCase):
    GOOD = "schema: govrule/domain/v1\nname: repo\nfacts_schema: govrule/facts/repo@1\n"

    def test_valid(self):
        data = parse_domain(self.GOOD, "d.yml")
        self.assertEqual(data["name"], "repo")

    def test_missing_required(self):
        with self.assertRaises(DomainError):
            parse_domain("schema: govrule/domain/v1\nname: repo\n", "d.yml")

    def test_bad_facts_schema_shape(self):
        with self.assertRaises(DomainError):
            parse_domain(self.GOOD.replace("govrule/facts/repo@1", "repo@1"), "d.yml")

    def test_bad_assertions_type(self):
        with self.assertRaises(DomainError):
            parse_domain(self.GOOD + "assertions: not-a-list\n", "d.yml")

    def test_assertions_allowlist_ok(self):
        data = parse_domain(self.GOOD + "assertions: [bijection, all_match]\n", "d.yml")
        self.assertEqual(data["assertions"], ["bijection", "all_match"])

    def test_wrong_schema_value(self):
        with self.assertRaises(DomainError):
            parse_domain(self.GOOD.replace("govrule/domain/v1", "govrule/domain/v9"), "d.yml")


if __name__ == "__main__":
    unittest.main()
