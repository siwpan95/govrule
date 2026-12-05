"""GOVRULE_DOMAIN_V2 开关与 dual-run 零分歧的 P0 验收测试（SPEC-002 §5/§7）。

两层保证：
* 正向：v1 内建与域驱动两路，真实规则上逐条一致（findings/verdict/scanned）；
* 反向：**故障注入**——把适配器的对象面故意弄少一个文件，dual-run 必须报分歧。
  没有反向用例，「零分歧」就只是「两个空列表相等」。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from govrule import cli, domains
from govrule.domains import ObjectRef
from govrule.domains.repo_domain import RepoAdapter
from govrule.evaluator import evaluate
from govrule.facts import Repo
from govrule.cli import load_rules


def _tree(files: dict[str, str]) -> Path:
    root = Path(tempfile.mkdtemp())
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return root


class TestDomainFnParity(unittest.TestCase):
    def test_domain_fn_matches_scope_files(self):
        """域枚举与 evaluator.scope_files 在同一规则上逐字节一致。"""
        from govrule.evaluator import scope_files
        root = _tree({"a.txt": "x", "docs/b.md": "y", "skip/c.txt": "z"})
        rules = [r for r in load_rules(Path("rules")) if r.rule_id in ("g01.dead-root", "g03.credentials")]
        self.assertTrue(rules)
        fn = cli._make_domain_fn()
        repo = Repo(root)
        for rule in rules:
            self.assertEqual(fn(rule, repo), scope_files(rule, repo), rule.rule_id)


class TestSwitch(unittest.TestCase):
    def test_switch_zero_falls_back(self):
        """GOVRULE_DOMAIN_V2=0 → run_rules 走 v1（scope_files_fn=None 等价）。"""
        root = _tree({"bad.js": "const p = \"D:/no-such-dir-tnt/x\";\n"})
        with mock.patch.dict(os.environ, {"GOVRULE_DOMAIN_V2": "0"}):
            self.assertIsNone(cli._domain_scope_fn())
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GOVRULE_DOMAIN_V2", None)
            self.assertIsNotNone(cli._domain_scope_fn())   # 默认开

    def test_run_rules_same_results_both_ways(self):
        root = _tree({"bad.js": "const p = \"D:/no-such-dir-tnt/x\";\n"})
        rules = [r for r in load_rules(Path("rules")) if r.rule_id == "g01.dead-root"]
        repo = Repo(root)
        with mock.patch.dict(os.environ, {"GOVRULE_DOMAIN_V2": "0"}):
            r0 = [evaluate(x, repo, "nt", False, scope_files_fn=cli._domain_scope_fn())
                  for x in rules][0]
        r1 = [evaluate(x, repo, "nt", False, scope_files_fn=cli._make_domain_fn())
              for x in rules][0]
        self.assertEqual(r0.verdict, r1.verdict)
        self.assertEqual([f.render() for f in r0.findings],
                         [f.render() for f in r1.findings])


class TestDualRunCatchesDivergence(unittest.TestCase):
    def test_injected_missing_file_is_caught(self):
        """故障注入：适配器少返回一个文件 → dual-run 必须报分歧（咬合证明）。"""
        root = _tree({"bad.js": "const p = \"D:/no-such-dir-tnt/x\";\n"})

        class DroppingAdapter(RepoAdapter):
            def universe(self, root, cfg):  # noqa: A002 - 与协议签名一致
                for ref in super().universe(root, cfg):
                    if ref.locator != "bad.js":
                        yield ref
                # bad.js 故意丢弃：v2 路将看不到唯一命中

        ads = DroppingAdapter()
        real_fn = cli._make_domain_fn()

        def broken_fn(rule, repo):
            from govrule.evaluator import repo_excludes
            excl = tuple(rule.scope.exclude) + repo_excludes(repo, rule.rule_id)
            return [o.locator for o in ads.universe(
                repo.root, {"pattern": rule.scope.pattern, "exclude": list(excl)})]

        rules = [r for r in load_rules(Path("rules")) if r.rule_id == "g01.dead-root"]
        repo = Repo(root)
        v1 = evaluate(rules[0], repo, "nt", False, scope_files_fn=None)
        v2 = evaluate(rules[0], repo, "nt", False, scope_files_fn=broken_fn)
        self.assertTrue(v1.findings, "v1 路应有命中")
        self.assertFalse(v2.findings, "注入后 v2 路应丢命中")
        self.assertNotEqual(
            [(f.code, f.path) for f in v1.findings],
            [(f.code, f.path) for f in v2.findings],
            "两条路径的对比必须能暴露差异")


class TestAdapterPatternCfg(unittest.TestCase):
    def test_pattern_cfg_matches_repo_files(self):
        root = _tree({"a.txt": "x", "docs/b.md": "y"})
        got = sorted(o.locator for o in RepoAdapter().universe(root, {"pattern": "docs/**/*.md"}))
        self.assertEqual(got, Repo(root).files("docs/**/*.md"))


if __name__ == "__main__":
    unittest.main()
