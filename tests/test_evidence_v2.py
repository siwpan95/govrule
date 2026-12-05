"""证据 v2（ObjectRef+facts+可复算指针）的 P0 测试。

覆盖：转换的对象/去重/伪路径语义、复算闸（digest/size/缺文件）、
与 tnt 摘要口径一致性、以及端到端（真规则 → 真证据包 → 复算）。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from govrule import evidence_v2 as ev2
from govrule.diagnostics import Diagnostic
from govrule.evaluator import RuleResult
from govrule.values import Verdict


def _tree(files: dict[str, bytes | str]) -> Path:
    import shutil
    root = Path(tempfile.mkdtemp())
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data, encoding="utf-8", newline="\n")
    return root


def _res(rule_id: str, *diagnostics: Diagnostic) -> RuleResult:
    return RuleResult(rule_id, Verdict.FAIL, 1, findings=list(diagnostics))


def _diag(path: str, line: int = 1, code: str = "F-DEAD-ROOT") -> Diagnostic:
    return Diagnostic(code, path, line, 1, "命中", expected="无死根", found=path)


class TestBuild(unittest.TestCase):
    def test_object_and_finding_linked(self):
        root = _tree({"a.txt": "hello\n"})
        pack = ev2.build([_res("r1", _diag("a.txt", 3))], root)
        self.assertEqual(pack["schema"], ev2.SCHEMA)
        self.assertEqual(len(pack["objects"]), 1)
        self.assertEqual(len(pack["findings"]), 1)
        f = pack["findings"][0]
        self.assertEqual(f["object_id"], "a.txt")
        self.assertEqual(f["rule"], "r1")
        self.assertEqual(f["line"], 3)
        obj = pack["objects"][0]
        self.assertTrue(obj["ref"]["digest"].startswith("sha256:"))
        self.assertEqual(obj["facts"]["input"]["bytes"], len(b"hello\n"))

    def test_dedupe_across_rules(self):
        root = _tree({"a.txt": "x"})
        pack = ev2.build([_res("r1", _diag("a.txt")), _res("r2", _diag("a.txt", 2))], root)
        self.assertEqual(len(pack["objects"]), 1)      # 同 locator 共享一个对象
        self.assertEqual(len(pack["findings"]), 2)     # findings 各归各规则
        self.assertEqual({f["rule"] for f in pack["findings"]}, {"r1", "r2"})

    def test_pseudo_path_gets_empty_digest(self):
        root = _tree({"a.txt": "x"})
        pack = ev2.build([_res("r1", _diag("Call(files(...))"))], root)
        obj = pack["objects"][0]
        self.assertEqual(obj["ref"]["digest"], "")     # 不冒充可复算
        self.assertEqual(obj["facts"]["input"]["bytes"], None)

    def test_digest_matches_tnt(self):
        from govrule.tnt import digest_bytes
        raw = b"same bytes\n"
        root = _tree({"a.bin": raw})
        pack = ev2.build([_res("r1", _diag("a.bin"))], root)
        self.assertEqual(pack["objects"][0]["ref"]["digest"], digest_bytes(raw)[0])


class TestVerifyPack(unittest.TestCase):
    def _pack(self) -> tuple[dict, Path]:
        root = _tree({"a.txt": "hello\n"})
        return ev2.build([_res("r1", _diag("a.txt"))], root), root

    def test_clean_passes(self):
        pack, root = self._pack()
        self.assertEqual(ev2.verify_pack(pack, root), [])

    def test_tampered_file_fails(self):
        pack, root = self._pack()
        (root / "a.txt").write_bytes(b"tampered\n")
        problems = ev2.verify_pack(pack, root)
        self.assertEqual(len(problems), 1)
        self.assertIn("digest 不一致", problems[0])

    def test_missing_file_fails(self):
        pack, root = self._pack()
        (root / "a.txt").unlink()
        problems = ev2.verify_pack(pack, root)
        self.assertTrue(any("不可读" in p for p in problems))

    def test_empty_digest_is_reported_not_silent(self):
        root = _tree({"a.txt": "x"})
        pack = ev2.build([_res("r1", _diag("no-such-file"))], root)
        problems = ev2.verify_pack(pack, root)
        self.assertEqual(len(problems), 1)
        self.assertIn("不可复算", problems[0])

    def test_wrong_size_fails(self):
        pack, root = self._pack()
        pack["objects"][0]["facts"]["input"]["bytes"] = 999
        problems = ev2.verify_pack(pack, root)
        self.assertTrue(any("size 不一致" in p for p in problems))

    def test_bad_schema(self):
        problems = ev2.verify_pack({"schema": "nope"}, _tree({}))
        self.assertTrue(problems)


class TestEndToEnd(unittest.TestCase):
    def test_real_rule_to_pack_to_verify(self):
        """真规则（g01 死根）→ 证据包 → 复算全绿：P0 的『证据可升 v2 且可复算』。"""
        from govrule.cli import load_rules
        from govrule.evaluator import evaluate
        from govrule.facts import Repo

        # comments 模式是**剥掉**注释行（不是只取注释）——夹具用代码行；
        # .md 会被 doc 豁免降成 warn，用 .js 才触发真阻断。
        root = _tree({"bad.js": "const p = \"D:/no-such-dir-tnt/x\";\n"})
        rules = [r for r in load_rules(Path("rules")) if r.rule_id == "g01.dead-root"]
        self.assertTrue(rules, "规则目录里应有 g01.dead-root")
        results = [evaluate(r, Repo(root), "nt", False) for r in rules]
        self.assertTrue(any(r.findings for r in results), "夹具应触发 g01 命中")
        pack = ev2.build(results, root)
        self.assertTrue(pack["findings"], "证据包应有 findings")
        self.assertEqual(ev2.verify_pack(pack, root), [], "自造证据包应复算全绿")


if __name__ == "__main__":
    unittest.main()
