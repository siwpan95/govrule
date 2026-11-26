"""引擎自测：证明四件事，缺一件这套东西就不可信。

1. 四值传播取最坏，且 `Unknown` 不能被 truthiness 吞掉；
2. 解析错误给的是诊断（带行列 + expected/found），不是异常栈；
3. 「扫到 0 个对象」判 Unknown，不判 Pass —— 这是全篇最贵的一条；
4. 端到端退出码符合词汇：有命中 1、空域 3、干净 0。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from govrule.cli import aggregate, run_rules
from govrule.diagnostics import DiagnosticError
from govrule.evaluator import evaluate
from govrule.facts import Repo
from govrule.lexer import tokenize
from govrule.parser import parse
from govrule.values import EXIT_BLOCKING, EXIT_INCOMPLETE, EXIT_OK, Verdict, combine, combine_all, exit_code

RULE = """\
rule t.demo
code    F-DEAD-ROOT
scope   repo "**/*"
select  each file
extract text-lines(comments)
where   matches(line, /(?<![A-Za-z0-9_])[A-Za-z]:[\\\\\\/]/)
assert  count == 0
evidence cite=line.span expected="相对路径" found=line.text
severity blocking
applies platforms=[nt, posix]
"""


class TestValues(unittest.TestCase):
    def test_worst_wins(self):
        self.assertIs(combine(Verdict.PASS, Verdict.SKIP), Verdict.SKIP)
        self.assertIs(combine(Verdict.SKIP, Verdict.UNKNOWN), Verdict.UNKNOWN)
        self.assertIs(combine(Verdict.UNKNOWN, Verdict.FAIL), Verdict.FAIL)

    def test_empty_is_not_pass(self):
        self.assertIs(combine_all([]), Verdict.SKIP)

    def test_bool_raises(self):
        with self.assertRaises(TypeError):
            bool(Verdict.UNKNOWN)

    def test_exit_codes(self):
        self.assertEqual(exit_code(Verdict.PASS), EXIT_OK)
        self.assertEqual(exit_code(Verdict.FAIL), EXIT_BLOCKING)
        self.assertEqual(exit_code(Verdict.UNKNOWN), EXIT_INCOMPLETE)


class TestLexer(unittest.TestCase):
    def test_regex_keeps_hash_and_slashes(self):
        toks = tokenize('where matches(line, /a#b\\/c/)', "t.rule")
        regexes = [t for t in toks if t.kind == "REGEX"]
        self.assertEqual(regexes[0].text, "a#b\\/c")

    def test_crlf_line_numbers(self):
        toks = tokenize("rule a\r\ncode F-DEAD-ROOT\r\n", "t.rule")
        code = [t for t in toks if t.text == "code"][0]
        self.assertEqual(code.line, 2)

    def test_unclosed_string(self):
        with self.assertRaises(DiagnosticError) as ctx:
            tokenize('rule a\nscope repo "abc', "t.rule")
        self.assertEqual(ctx.exception.diagnostics[0].code, "E-LEX-STRING")


class TestParser(unittest.TestCase):
    def test_minimal_rule(self):
        rules = parse(RULE, "t.rule")
        self.assertEqual(rules[0].rule_id, "t.demo")
        self.assertEqual(rules[0].assertion.op, "==")
        self.assertEqual(rules[0].assertion.value, 0)

    def test_missing_scope(self):
        with self.assertRaises(DiagnosticError) as ctx:
            parse("rule t.a\ncode F-DEAD-ROOT\nextract text-lines()\nassert count == 0\n", "t.rule")
        codes = {d.code for d in ctx.exception.diagnostics}
        self.assertIn("E-RULE-NOSCOPE", codes)

    def test_duplicate_clause(self):
        src = RULE + "assert  count == 1\n"
        with self.assertRaises(DiagnosticError) as ctx:
            parse(src, "t.rule")
        self.assertEqual(ctx.exception.diagnostics[0].code, "E-PARSE-DUP")

    def test_unknown_code_rejected(self):
        src = RULE.replace("F-DEAD-ROOT", "F-NOT-REGISTERED")
        with self.assertRaises(DiagnosticError) as ctx:
            parse(src, "t.rule")
        self.assertEqual(ctx.exception.diagnostics[0].code, "E-CODE-UNKNOWN")


class TestEvaluator(unittest.TestCase):
    def _repo(self, files: dict[str, str]) -> Repo:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return Repo(root)

    def test_clean_passes(self):
        repo = self._repo({"src/a.py": "x = 1\n"})
        res = evaluate(parse(RULE, "t.rule")[0], repo)
        self.assertIs(res.verdict, Verdict.PASS)
        self.assertEqual(res.scanned, 1)

    def test_hit_fails_with_evidence(self):
        repo = self._repo({"src/a.py": "p = 'D:/work/x'\n"})
        res = evaluate(parse(RULE, "t.rule")[0], repo)
        self.assertIs(res.verdict, Verdict.FAIL)
        f = res.findings[0]
        self.assertEqual((f.path, f.line), ("src/a.py", 1))
        self.assertEqual(f.code, "F-DEAD-ROOT")
        self.assertTrue(f.expected and f.found)

    def test_empty_scope_is_unknown_not_pass(self):
        repo = self._repo({"README.md": "hi\n"})
        rule = parse(RULE.replace('scope   repo "**/*"', 'scope   repo "docs/**/*"'), "t.rule")[0]
        res = evaluate(rule, repo)
        self.assertIs(res.verdict, Verdict.UNKNOWN)

    def test_platform_skip(self):
        repo = self._repo({"a.py": "x=1\n"})
        res = evaluate(parse(RULE, "t.rule")[0], repo, platform="posix-x")
        self.assertIs(res.verdict, Verdict.SKIP)


class TestEndToEnd(unittest.TestCase):
    def _dir(self, files: dict[str, str]) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        Path(root / "rules").mkdir(exist_ok=True)
        (root / "rules" / "t.rule").write_text(RULE, encoding="utf-8")
        return root

    def test_exit_blocking(self):
        root = self._dir({"a.py": "p = 'C:/tmp/x'\n"})
        results = run_rules(root / "rules", root)
        _, code = aggregate(results)
        self.assertEqual(code, EXIT_BLOCKING)

    def test_exit_incomplete_when_nothing_scanned(self):
        root = self._dir({"a.txt": "hello\n"})
        rule = (root / "rules" / "t.rule")
        rule.write_text(RULE.replace('"**/*"', '"docs/**/*"'), encoding="utf-8")
        results = run_rules(root / "rules", root)
        _, code = aggregate(results)
        self.assertEqual(code, EXIT_INCOMPLETE)

    def test_exit_ok_when_clean(self):
        root = self._dir({"a.py": "x = 1\n"})
        results = run_rules(root / "rules", root)
        _, code = aggregate(results)
        self.assertEqual(code, EXIT_OK)


if __name__ == "__main__":
    unittest.main()


class TestBaseline(unittest.TestCase):
    def test_initial_write_is_not_growth(self):
        from govrule import baseline as b
        d = b.diff(b.Baseline(), {("r", "a.py", 1), ("r", "b.py", 2)})
        self.assertFalse(d.pure_growth)

    def test_pure_growth_detected(self):
        from govrule import baseline as b
        old = b.Baseline(keys={("r", "a.py", 1)})
        d = b.diff(old, {("r", "a.py", 1), ("r", "b.py", 2)})
        self.assertTrue(d.pure_growth)
        self.assertEqual(len(d.new), 1)
        self.assertEqual(len(d.fixed), 0)

    def test_fix_and_add_is_mixed(self):
        from govrule import baseline as b
        old = b.Baseline(keys={("r", "a.py", 1), ("r", "b.py", 2)})
        d = b.diff(old, {("r", "b.py", 2), ("r", "c.py", 3)})
        self.assertFalse(d.pure_growth)
        self.assertEqual(d.fixed, {("r", "a.py", 1)})
        self.assertEqual(d.new, {("r", "c.py", 3)})

    def test_roundtrip_with_header(self):
        from govrule import baseline as b
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bl.txt"
            keys = {("g01.dead-root", "src/a.py", 7)}
            b.save(p, keys, reason="冻结存量")
            again = b.load(p)
            self.assertEqual(again.keys, keys)
            self.assertTrue(again.has_meta)
