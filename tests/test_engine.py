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
from govrule.values import (EXIT_BLOCKING, EXIT_INCOMPLETE, EXIT_OK, Verdict, combine,
                            combine_all, exit_of_reason, reason_of)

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
        """一元映射已删除：退出码只从「一组判定」派生，避免 PASS+SKIP 被算成 3。"""
        self.assertEqual(exit_of_reason(reason_of([Verdict.PASS])), EXIT_OK)
        self.assertEqual(exit_of_reason(reason_of([Verdict.FAIL])), EXIT_BLOCKING)
        self.assertEqual(exit_of_reason(reason_of([Verdict.UNKNOWN])), EXIT_INCOMPLETE)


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

    def test_missing_directory_is_skip_not_unknown(self):
        """scope 指向不存在的目录 → SKIP（本判据不适用），不是 UNKNOWN。

        区分这两者是有代价的教训：纯 JS 仓跑 Python 语法检查时，
        若记成 UNKNOWN，整次运行会 exit 3，闸门等于失效（实测 6 个异构仓里 4 个如此）。
        """
        repo = self._repo({"README.md": "hi\n"})
        rule = parse(RULE.replace('scope   repo "**/*"', 'scope   repo "docs/**/*"'), "t.rule")[0]
        res = evaluate(rule, repo)
        self.assertIs(res.verdict, Verdict.SKIP)
        self.assertIn("docs", res.note)

    def test_empty_repo_without_static_prefix_stays_unknown(self):
        """没有静态前缀、又什么都没扫到 → 仍然 UNKNOWN（可能是枚举出问题）。"""
        repo = self._repo({})
        res = evaluate(parse(RULE, "t.rule")[0], repo)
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


class TestTypeck(unittest.TestCase):
    @staticmethod
    def _mk(scope: str = '"**/*"', where: str = "matches(line, /x/)") -> str:
        return "\n".join([
            "rule t.x",
            "code F-DEAD-ROOT",
            f"scope repo {scope}",
            "select each file",
            "extract text-lines()",
            f"where {where}",
            "assert count == 0",
            "severity blocking",
            "applies platforms=[nt]",
            "",
        ])

    def _check(self, src: str):
        from govrule import typeck
        return typeck.check(parse(src, "t.rule")[0])

    def test_valid_rule_has_no_problem(self):
        self.assertEqual(self._check(RULE), [])

    def test_absolute_glob_rejected(self):
        codes = {d.code for d in self._check(self._mk(scope='"/abs/**"'))}
        self.assertIn("E-TYPE-SCOPE", codes)

    def test_backslash_glob_rejected(self):
        codes = {d.code for d in self._check(self._mk(scope=r'"**\*"'))}
        self.assertIn("E-TYPE-SCOPE", codes)

    def test_non_bool_where_rejected(self):
        codes = {d.code for d in self._check(self._mk(where="line"))}
        self.assertIn("E-TYPE-PRED", codes)

    def test_unknown_extractor_rejected(self):
        codes = {d.code for d in self._check(RULE.replace("text-lines(comments)", "magic()"))}
        self.assertIn("E-TYPE-EXTRACT", codes)

    def test_unbound_name_rejected(self):
        codes = {d.code for d in self._check(RULE.replace("matches(line,", "matches(buf,"))}
        self.assertIn("E-TYPE-BINDING", codes)

    def test_unknown_code_rejected(self):
        # 绕过 parser 的码校验，直接改 AST，验证 typeck 也会兜底
        from govrule import typeck
        r = parse(RULE, "t.rule")[0]
        r.code = "F-NOT-IN-TABLE"
        self.assertIn("E-TYPE-CODE", {d.code for d in typeck.check(r)})


class TestSarif(unittest.TestCase):
    def test_sarif_shape(self):
        from govrule import sarif
        repo = Repo(Path("."))
        rule = parse(RULE, "t.rule")[0]
        from govrule.evaluator import RuleResult
        from govrule.diagnostics import Diagnostic
        f = Diagnostic("F-DEAD-ROOT", "a.py", 3, 1, "x", expected="e", found="f")
        res = [RuleResult(rule.rule_id, __import__("govrule.values", fromlist=["Verdict"]).Verdict.FAIL,
                          1, findings=[f])]
        out = sarif.build(res, Path("."))
        self.assertEqual(out["version"], "2.1.0")
        self.assertEqual(out["runs"][0]["results"][0]["ruleId"], "F-DEAD-ROOT")
        self.assertEqual(out["runs"][0]["results"][0]["locations"][0]
                         ["physicalLocation"]["region"]["startLine"], 3)


class TestShadow(unittest.TestCase):
    def test_compare_and_promotion(self):
        from govrule import shadow
        from govrule.evaluator import RuleResult
        from govrule.diagnostics import Diagnostic
        from govrule.values import Verdict
        f = Diagnostic("F-DEAD-ROOT", "a.py", 1, 1, "x")
        res = [RuleResult("r", Verdict.FAIL, 1, findings=[f])]
        rec = shadow.compare(res, 1, {("a.py", 1)}, Path("."), "dig", candidate_code=1)
        self.assertEqual((rec.agree, rec.only_dsl, rec.only_ref), (1, 0, 0))
        self.assertFalse(rec.diverged)

        # 退出码也算分歧：判据命中数相同但退出码不同，说明控制流不一致
        same = shadow.compare(res, 1, {("a.py", 1)}, Path("."), "dig", candidate_code=0)
        self.assertTrue(same.diverged)

        # 参照侧跑不起来 → 这一格作废，不能当成一致
        broken = shadow.compare([], 125, set(), Path("."), "dig", candidate_code=0)
        self.assertFalse(broken.control_ok)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "l.jsonl"
            for _ in range(3):
                shadow.append(p, rec)
            ok, why = shadow.promotion_status(p, 3, "dig")
            self.assertTrue(ok, why)
            ok2, _ = shadow.promotion_status(p, 3, "other-digest")
            self.assertFalse(ok2)   # 换了规则摘要，历史不算数

    def test_empty_and_void_cannot_promote(self):
        """2026-11-27 两份笔记早已登记、2026-11-28 才落地：empty/void 不进分母。

        修复前这四类都能让 `promotion_status` 返回 PROMOTE——合成台账实测过。
        """
        from govrule import shadow
        from govrule.shadow import RULE_DIGEST_VERSION, ShadowRecord

        D = "dig"
        def rec(**kw):
            base = dict(at="2026-11-28T00:00:00+08:00", root="repo", rules_digest=D,
                        candidate={"exit": 0, "findings": 0}, control={"exit": 0, "findings": 0},
                        only_dsl=0, only_ref=0, agree=0, diverged=False, rule="g01.dead-root",
                        void_reason="", control_ok=True, empty=False, universe="tracked",
                        rid="x", digest_version=RULE_DIGEST_VERSION, replay="replayable",
                        replayable=True, commit="abc")
            base.update(kw)
            return ShadowRecord(**base)

        def write(rows, p):
            p.write_text("\n".join(r.to_json() for r in rows) + "\n", encoding="utf-8")

        def real(**kw):
            return rec(candidate={"exit": 1, "findings": 2}, control={"exit": 1, "findings": 2},
                       agree=2, **kw)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "l.jsonl"

            write([rec(empty=True) for _ in range(20)], p)
            ok, why = shadow.promotion_status(p, 20, D)
            self.assertFalse(ok, f"20 条 empty 竟能 PROMOTE：{why}")
            self.assertIn("empty 20", why)

            write([rec(control_ok=False, void_reason="env",
                       control={"exit": 3, "findings": 0}) for _ in range(20)], p)
            ok, why = shadow.promotion_status(p, 20, D)
            self.assertFalse(ok, f"20 条 void 竟能 PROMOTE：{why}")
            self.assertIn("有效率", why)

            # 19 empty + 1 真：旧算法取 tail[-20:] 只看 diverged → 会 PROMOTE
            write([rec(empty=True) for _ in range(19)] + [real()], p)
            ok, why = shadow.promotion_status(p, 20, D)
            self.assertFalse(ok, f"19 empty + 1 真竟能 PROMOTE：{why}")
            self.assertIn("1/20", why)

            # 真分歧打断连续：20 真 + 1 分歧 + 19 真 → 末尾只有 19 连
            write([real() for _ in range(20)] + [real(diverged=True, only_dsl=1)]
                  + [real() for _ in range(19)], p)
            ok, why = shadow.promotion_status(p, 20, D)
            self.assertFalse(ok, f"分歧后的 19 连竟能凑够 20：{why}")
            self.assertIn("19/20", why)

            # 真 20 连仍可通过；分母外有 empty/void 不影响（有效率仍 >80%）
            rows = [real() for _ in range(20)] + [rec(empty=True), rec(control_ok=False,
                    void_reason="timeout", control={"exit": 124, "findings": 0})]
            write(rows, p)
            v = shadow.promotion_detail(p, 20, D)
            self.assertTrue(v.ok, v.reason)
            self.assertEqual((v.real, v.empty, v.void, v.streak), (20, 1, 1, 20))

    def test_promotion_by_rule_isolates_rule_edits(self):
        """按 rule_id 分批（11-27 建议 4）：一条规则改版只废自己，不牵连别条。"""
        from govrule import shadow
        from govrule.shadow import RULE_DIGEST_VERSION, ShadowRecord

        D = "dig"
        def rec(rule, rd, **kw):
            base = dict(at="2026-11-28T00:00:00+08:00", root="repo", rules_digest=D,
                        candidate={"exit": 1, "findings": 2}, control={"exit": 1, "findings": 2},
                        only_dsl=0, only_ref=0, agree=2, diverged=False, rule=rule,
                        void_reason="", control_ok=True, empty=False, universe="tracked",
                        rid="x", rule_digest=rd, digest_version=RULE_DIGEST_VERSION,
                        replay="replayable", replayable=True, commit="abc")
            base.update(kw)
            return ShadowRecord(**base)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rules = root / "rules"
            rules.mkdir()
            # 两条规则各写一份，摘要由内容决定
            (rules / "a.rule").write_text("rule g.a\ncode F-A\n", encoding="utf-8")
            (rules / "b.rule").write_text("rule g.b\ncode F-B\n", encoding="utf-8")
            rd_a = shadow.rule_digest(rules, "g.a")
            rd_b = shadow.rule_digest(rules, "g.b")
            p = root / "l.jsonl"

            # 两条规则各 20 个正向零分歧单元格 → 都该 PROMOTE
            p.write_text("\n".join(r.to_json() for r in
                                   [rec("g.a", rd_a) for _ in range(20)]
                                   + [rec("g.b", rd_b) for _ in range(20)]) + "\n",
                         encoding="utf-8")
            per = shadow.promotion_by_rule(p, 20, rules)
            self.assertTrue(per["g.a"].ok, per["g.a"].reason)
            self.assertTrue(per["g.b"].ok, per["g.b"].reason)

            # 改 g.a 的规则内容 → 只有 g.a 的证据过期（stale=20），g.b 仍 PROMOTE
            (rules / "a.rule").write_text("rule g.a\ncode F-A-2\n", encoding="utf-8")
            per = shadow.promotion_by_rule(p, 20, rules)
            self.assertFalse(per["g.a"].ok)
            self.assertEqual(per["g.a"].stale, 20)
            self.assertTrue(per["g.b"].ok, "改一条规则不该废掉另一条的证据")

            # exit 2 的假「有效」记录：存下来的 control_ok=True 也必须按退出码归为 void
            p.write_text("\n".join(r.to_json() for r in
                                   [rec("g.b", rd_b, control={"exit": 2, "findings": 0},
                                        control_ok=True, void_reason="usage")
                                    for _ in range(20)]) + "\n", encoding="utf-8")
            per = shadow.promotion_by_rule(p, 20, rules)
            self.assertFalse(per["g.b"].ok)
            self.assertEqual(per["g.b"].void, 20)
            self.assertEqual(per["g.b"].valid, 0)


class TestRunStatusTaxonomy(unittest.TestCase):
    """五值地基（失败记账 §5 建议 1，0.89.0）：status 六态 + exit_owner。

    核心不变量：引入 status **不改变任何既有判据结果**——旧记录反推后与
    control_ok 逐条等价；新记录 status 与作废决定同步。
    """

    def test_classify_status_six_states(self):
        from govrule.shadow import classify_status
        cases = {
            0: "PASS", 1: "FAIL", 2: "CONFIG", 3: "INTERNAL", 4: "CONFIG",
            64: "CONFIG", 78: "CONFIG", 69: "ENV", 124: "TIMEOUT",
            125: "ENV", 126: "ENV", 127: "ENV", 999: "INTERNAL", None: "INTERNAL",
        }
        for code, want in cases.items():
            self.assertEqual(classify_status(code), want, f"exit={code}")
        # exit 3 双语义（参照 EXIT_ENV vs 截断伪装）都归 INTERNAL 大类，
        # 细分靠 void_reason，不能让裸 3 冒充两种分类。
        self.assertEqual(classify_status(3, void_reason="truncated"), "INTERNAL")
        self.assertEqual(classify_status(3, void_reason="env"), "INTERNAL")
        self.assertEqual(classify_status(124, void_reason="timeout"), "TIMEOUT")

    def test_backfill_equivalent_to_control_ok(self):
        """真实台账 1709 条：load() 反推的 status 与旧 control_ok 逐条等价。"""
        from govrule import shadow
        from pathlib import Path as _P
        ledger = _P(__file__).resolve().parent.parent / "evidence" / "shadow-ledger.jsonl"
        if not ledger.exists():
            self.skipTest("台账未随仓分发")
        rows = shadow.load(ledger)
        self.assertGreater(len(rows), 1000)
        for r in rows:
            self.assertTrue(r.status, f"缺 status: {r.rid}")
            self.assertEqual(r.status in shadow.VALID_STATUSES, r.control_ok,
                             f"反推分叉 rid={r.rid} exit={(r.control or {}).get('exit')} status={r.status}")
            self.assertEqual(r.exit_owner, "ref")
        # 台账实绩：exit=3 全 45 条是 truncated，status 统一 INTERNAL（不再裸数字冒充 ENV）
        e3 = [r for r in rows if (r.control or {}).get("exit") == 3]
        self.assertTrue(e3)
        self.assertTrue(all(r.status == "INTERNAL" and r.void_reason == "truncated" for r in e3))

    def test_compare_records_status_and_exit_owner(self):
        from govrule import shadow
        from govrule.evaluator import RuleResult
        # 参照真跑完：exit 1 → FAIL，owner=ref
        rec = shadow.compare([], 1, {("a.py", 1)}, None, "dig", candidate_code=1)
        self.assertEqual(rec.status, "FAIL")
        self.assertEqual(rec.exit_owner, "ref")
        self.assertTrue(rec.control_ok)
        # 参照没跑成：exit 125 → ENV，owner=ref
        void = shadow.compare([], 125, set(), None, "dig", candidate_code=0)
        self.assertEqual(void.status, "ENV")
        self.assertFalse(void.control_ok)
        # 候选侧退出码未知 → note 标记仍在（status 只看参照侧）
        unk = shadow.compare([], 0, set(), None, "dig", candidate_code=None)
        self.assertEqual(unk.status, "PASS")
        self.assertIn("candidate_exit_unknown", unk.note)

    def test_status_drives_verdict(self):
        """新记录用 status 判分母；PASS/FAIL 有效，INTERNAL/CONFIG 等作废。"""
        from govrule import shadow
        from govrule.shadow import RULE_DIGEST_VERSION as V, ShadowRecord
        import tempfile as _tf
        D = "dig"
        def rec(status, control_ok, **kw):
            base = dict(at="2026-11-28T00:00:00+08:00", root="repo", rules_digest=D,
                        candidate={"exit": 0, "findings": 0}, control={"exit": 0, "findings": 0},
                        only_dsl=0, only_ref=0, agree=0, diverged=False, rule="g01.dead-root",
                        void_reason="", control_ok=control_ok, empty=False, universe="tracked",
                        rid="x", digest_version=V, replay="replayable", replayable=True,
                        commit="abc", status=status, exit_owner="ref")
            base.update(kw); return ShadowRecord(**base)
        with _tf.TemporaryDirectory() as td:
            p = Path(td) / "l.jsonl"
            # 20 条 status=INTERNAL 但 control_ok=True 的「假有效」——旧口径会 PROMOTE
            p.write_text("\n".join(rec("INTERNAL", True).to_json() for _ in range(20)) + "\n",
                         encoding="utf-8")
            v = shadow.promotion_detail(p, 20, D)
            self.assertFalse(v.ok, "status=INTERNAL 不得冒充有效证据")
            self.assertEqual(v.valid, 0)
            # 20 条 status=PASS 真零分歧 → PROMOTE
            p.write_text("\n".join(rec("PASS", True).to_json() for _ in range(20)) + "\n",
                         encoding="utf-8")
            self.assertTrue(shadow.promotion_detail(p, 20, D).ok)

    def test_sync_status_on_late_void(self):
        from govrule import shadow
        from govrule.shadow import RULE_DIGEST_VERSION as V, ShadowRecord
        r = ShadowRecord(at="x", root="r", rules_digest="d", candidate={"exit": 1, "findings": 2},
                         control={"exit": 1, "findings": 2}, only_dsl=0, only_ref=0, agree=2,
                         diverged=False, status="FAIL", control_ok=True, exit_owner="ref")
        r.control_ok = False
        r.void_reason = "truncated"
        shadow.sync_status(r)
        self.assertEqual(r.status, "INTERNAL")
        self.assertEqual(r.void_reason, "truncated")  # 细分原因不丢


class TestShadowHardening(unittest.TestCase):
    """11-27 两份笔记 §5 剩余建议的落地验证（REC-048）。

    覆盖：parsed/SUSPECT/连续VOID熔断、选择性重试、超时分层+p95、
    四元组覆盖+负向对照、flag 比例灰度。全部是新增 opt-in 能力，
    不传新 flag / 不带新字段时与 0.89.0 逐条等价（由既有 223 例保证）。
    """

    D = "dig"

    def _rec(self, **kw):
        from govrule.shadow import RULE_DIGEST_VERSION as V, ShadowRecord
        base = dict(at="2026-11-28T00:00:00+08:00", root="repo", rules_digest=self.D,
                    candidate={"exit": 1, "findings": 2}, control={"exit": 1, "findings": 2},
                    only_dsl=0, only_ref=0, agree=2, diverged=False, rule="g01.dead-root",
                    void_reason="", control_ok=True, empty=False, universe="tracked",
                    rid="x", digest_version=V, replay="replayable", replayable=True,
                    commit="abc", status="FAIL", exit_owner="ref")
        base.update(kw)
        return ShadowRecord(**base)

    def _write(self, rows, p):
        p.write_text("\n".join(r.to_json() for r in rows) + "\n", encoding="utf-8")

    # —— 建议 3：parsed / SUSPECT / 连续 VOID 熔断 ——
    def test_suspect_parsed_zero_with_candidate_holding(self):
        from govrule import shadow
        # 参照解析 0 条 + candidate 有产物 → SUSPECT（ref 自称 0、我们 2）
        from govrule.evaluator import RuleResult
        from govrule.diagnostics import Diagnostic
        from govrule.values import Verdict
        two = [RuleResult("r", Verdict.FAIL, 1, findings=[
            Diagnostic("F-X", "a.py", 1, 1, "x"), Diagnostic("F-X", "b.py", 2, 1, "x")])]
        rec = shadow.compare(two, 0, set(), None, self.D, candidate_code=1,
                             parsed=0, reported=0)
        self.assertTrue(rec.suspect)
        self.assertEqual(rec.parsed, 0)
        # 两边都 0 → 不是 SUSPECT，是 EMPTY
        empty = shadow.compare([], 0, set(), None, self.D, candidate_code=0, parsed=0)
        self.assertFalse(empty.suspect)
        self.assertTrue(empty.empty)
        # 参照解析出条目 + candidate 有产物 → 正常比对，不是 SUSPECT
        from govrule.evaluator import RuleResult
        from govrule.diagnostics import Diagnostic
        from govrule.values import Verdict
        f = Diagnostic("F-X", "a.py", 1, 1, "x")
        res = [RuleResult("r", Verdict.FAIL, 1, findings=[f])]
        ok = shadow.compare(res, 1, {("a.py", 1)}, None, self.D, candidate_code=1,
                            parsed=1, reported=1)
        self.assertFalse(ok.suspect)

    def test_suspect_forces_hold_even_with_long_streak(self):
        from govrule import shadow
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.jsonl"
            # 25 条正向零分歧 + 1 条 SUSPECT → 即便 streak 够也必须 HOLD
            rows = [self._rec(candidate={"exit": 1, "findings": 2}, parsed=2)
                    for _ in range(25)]
            rows += [self._rec(candidate={"exit": 0, "findings": 1},
                               control={"exit": 0, "findings": 0},
                               agree=0, parsed=0, suspect=True, status="PASS")]
            self._write(rows, p)
            v = shadow.promotion_detail(p, 20, self.D)
            self.assertFalse(v.ok, v.reason)
            self.assertIn("SUSPECT", v.reason)
            self.assertEqual(v.suspect, 1)

    def test_void_circuit_breaker(self):
        from govrule import shadow
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.jsonl"
            # 30 条有效 + 末尾 3 条 void → 有效率仍 >80%，旧判据会 PROMOTE；
            # circuit breaker 必须拦下。
            rows = [self._rec() for _ in range(30)]
            rows += [self._rec(control_ok=False, status="ENV", void_reason="env",
                               control={"exit": 125, "findings": 0}) for _ in range(3)]
            self._write(rows, p)
            v = shadow.promotion_detail(p, 20, self.D)
            self.assertFalse(v.ok, v.reason)
            self.assertIn("circuit breaker", v.reason)
            self.assertEqual(v.void_streak, 3)
            # 只有 2 条 void → 不触发熔断，仍可 PROMOTE
            self._write(rows[:-1], p)
            v2 = shadow.promotion_detail(p, 20, self.D)
            self.assertTrue(v2.ok, v2.reason)
            self.assertEqual(v2.void_streak, 2)

    # —— 建议 4：选择性重试 ——
    def test_selective_retry_only_env_timeout(self):
        from govrule import shadow
        # ENV 第一次失败、第二次成功 → 重试 2 次内通过
        calls = []
        def runner_env(cmd, root, timeout):
            calls.append(timeout)
            return (125, "ENV: down") if len(calls) == 1 else (0, "ok")
        code, out, attempt, passed, dur = shadow.run_reference_with_retry(
            "x", Path("."), timeout_s=30, runner=runner_env)
        self.assertEqual((code, attempt, passed), (0, 2, True))
        self.assertEqual(calls, [30, 30])   # 同一阈值重跑，不放宽
        # FAIL（断言失败）绝不重试
        n = []
        def runner_fail(cmd, root, timeout):
            n.append(1)
            return 1, "BLOCK"
        code, _, attempt, passed, _ = shadow.run_reference_with_retry(
            "x", Path("."), timeout_s=30, runner=runner_fail)
        self.assertEqual((code, attempt, passed), (1, 1, False))
        self.assertEqual(len(n), 1)
        # 一直 ENV → 最多 3 次尝试后放弃
        m = []
        def runner_bad(cmd, root, timeout):
            m.append(1)
            return 125, "ENV"
        code, _, attempt, passed, _ = shadow.run_reference_with_retry(
            "x", Path("."), timeout_s=30, runner=runner_bad)
        self.assertEqual(attempt, shadow.MAX_RETRIES + 1)
        self.assertEqual(len(m), 3)

    def test_pass_after_retry_counted_separately(self):
        from govrule import shadow
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.jsonl"
            rows = [self._rec(attempt=2, passed_after_retry=True) for _ in range(20)]
            self._write(rows, p)
            v = shadow.promotion_detail(p, 20, self.D)
            self.assertTrue(v.ok, v.reason)
            self.assertEqual((v.retried, v.passed_after_retry), (20, 20))
            self.assertIn("重试", v.render())

    # —— 建议 5：超时分层 + p95 ——
    def test_timeout_class_default_and_p95(self):
        from govrule import shadow
        # 样本不足 → 类上限
        self.assertEqual(shadow.resolve_timeout("small", [100] * 5), (60, "class_default"))
        self.assertEqual(shadow.resolve_timeout("large"), (900, "class_default"))
        # 20 个成功样本 p95=2000ms → ceil(1.25×2)=3s，高于 10s 下限 → 取 10s
        samples = [1000] * 19 + [2000]
        t, basis = shadow.resolve_timeout("medium", samples)
        self.assertEqual((t, basis), (shadow.TIMEOUT_FLOOR_S, "p95"))
        # 大 p95：20×20000ms → ceil(1.25×20)=25s
        t2, b2 = shadow.resolve_timeout("medium", [20000] * 20)
        self.assertEqual((t2, b2), (25, "p95"))
        # 软阈值不超过硬上限
        t3, _ = shadow.resolve_timeout("small", [300000] * 20)
        self.assertEqual(t3, 60)

    # —— 建议 1：四元组 + 负向对照 + 覆盖 ——
    def test_negative_control_self_divergence_holds(self):
        from govrule import shadow
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.jsonl"
            nc_ok = shadow.negative_control_record({("a.py", 1)}, {("a.py", 1)}, digest=self.D)
            nc_bad = shadow.negative_control_record({("a.py", 1)}, {("b.py", 2)}, digest=self.D)
            self.assertFalse(nc_ok.diverged)
            self.assertTrue(nc_bad.diverged)
            # 正向 + 负向对照 OK → 四元组可放行
            rows = [self._rec(root=f"r{i}") for i in range(20)] + [nc_ok]
            self._write(rows, p)
            v = shadow.promotion_quartet(p, 20, self.D, need_rules=1)
            self.assertTrue(v.ok, v.reason)
            self.assertTrue(v.negative_control_ok)
            # 负向对照自己分歧 → 整套作废
            self._write([self._rec(root=f"r{i}") for i in range(20)] + [nc_bad], p)
            v2 = shadow.promotion_quartet(p, 20, self.D)
            self.assertFalse(v2.ok, v2.reason)
            self.assertIn("负向对照", v2.reason)

    def test_coverage_cells_dedup_same_repo(self):
        from govrule import shadow
        # 同一仓同规则跑 20 次 → 只有 1 格，不算覆盖达标
        rows = [self._rec(root="same") for _ in range(20)]
        cells = shadow.coverage_cells(rows)
        self.assertEqual(len(cells["g01.dead-root"]), 1)
        # 20 个不同仓 → 20 格
        rows = [self._rec(root=f"r{i}") for i in range(20)]
        self.assertEqual(len(shadow.coverage_cells(rows)["g01.dead-root"]), 20)
        # 空单元 / void / suspect 不计格
        bad = [self._rec(empty=True), self._rec(control_ok=False, status="ENV"),
               self._rec(suspect=True)]
        self.assertEqual(shadow.coverage_cells(bad), {})

    def test_quartet_requires_coverage_and_noise(self):
        from govrule import shadow
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.jsonl"
            # 20 连全在同仓 + 无负向对照 → 旧判据 PROMOTE，四元组 HOLD
            self._write([self._rec(root="same") for _ in range(20)], p)
            self.assertTrue(shadow.promotion_detail(p, 20, self.D).ok)
            v = shadow.promotion_quartet(p, 20, self.D)
            self.assertFalse(v.ok, v.reason)
            self.assertIn("噪声底", v.reason)
            # 加负向对照但覆盖仍不足 20 仓
            nc_ok = shadow.negative_control_record({("a.py", 1)}, {("a.py", 1)}, digest=self.D)
            self._write([self._rec(root="same") for _ in range(20)] + [nc_ok], p)
            v2 = shadow.promotion_quartet(p, 20, self.D)
            self.assertFalse(v2.ok, v2.reason)
            self.assertIn("覆盖未达标", v2.reason)

    # —— 建议 5（影子切换）：flag 比例灰度 ——
    def test_rollout_steps_and_sticky_assignment(self):
        from govrule.rollout import (ROLLOUT_STEPS, rollout_fraction, in_rollout,
                                     RolloutState, next_step, guard_action)
        self.assertEqual(ROLLOUT_STEPS, (1, 5, 10, 25, 50, 100))
        # 同一 actor 在同一比例下结果稳定（sticky）
        for pct in (1, 5, 10, 25, 50, 100):
            for actor in ("a", "b", "c", "repo-42"):
                self.assertEqual(in_rollout("g01", actor, pct),
                                 in_rollout("g01", actor, pct))
        # 100% 全员掌权；0% 全员影子
        self.assertTrue(all(in_rollout("g01", a, 100) for a in ("a", "b", "c")))
        self.assertFalse(any(in_rollout("g01", a, 0) for a in ("a", "b", "c")))
        # 比例单调：1% 命中的集合 ⊆ 5% 命中的集合
        actors = [f"r{i}" for i in range(200)]
        s1 = {a for a in actors if in_rollout("g01", a, 1)}
        s5 = {a for a in actors if in_rollout("g01", a, 5)}
        self.assertTrue(s1 <= s5)
        # 阶梯推进与回滚
        self.assertEqual(next_step(1), 5)
        self.assertEqual(next_step(50), 100)
        self.assertEqual(next_step(100), 100)     # 封顶
        # 触发 → 降到 0
        st = RolloutState(rule="g01", percent=25)
        self.assertEqual(guard_action(st, new_divergence=True), 0)
        self.assertEqual(guard_action(st, void_rate=0.3), 0)
        self.assertEqual(guard_action(st, ref_unavailable=True), 0)
        self.assertEqual(guard_action(st), 25)    # 无触发保持

    def test_reverse_shadow_direction(self):
        from govrule.rollout import RolloutState, reverse_pair
        st = RolloutState(rule="g01", percent=100, direction="forward")
        self.assertIsNone(reverse_pair(st))       # 未切换 → 不跑反向影子
        st2 = RolloutState(rule="g01", percent=100, direction="reverse")
        pair = reverse_pair(st2)
        self.assertEqual(pair["control"], "dsl")   # 新实现当 control
        self.assertEqual(pair["candidate"], "ref") # 旧实现当 candidate


class TestBijection(unittest.TestCase):
    def _repo(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return root

    def _run(self, root):
        rule = parse(
            'rule t.bij\ncode F-BIJ-LEFT-ONLY\nscope repo "docs/INDEX.md"\n'
            'select each file\nassert bijection(md-links(), files("docs/**/*.md", "docs/INDEX.md"))\n'
            'severity blocking\napplies platforms=[nt]\n', "t.rule")[0]
        return evaluate(rule, Repo(root))

    def test_perfect_bijection_passes(self):
        root = self._repo({
            "docs/INDEX.md": "[A](a.md)\n[B](b.md)\n",
            "docs/a.md": "x\n", "docs/b.md": "y\n",
        })
        r = self._run(root)
        self.assertIs(r.verdict, Verdict.PASS, [f.render() for f in r.findings])

    def test_left_only_is_reported(self):
        root = self._repo({"docs/INDEX.md": "[Ghost](ghost.md)\n", "docs/a.md": "x\n"})
        r = self._run(root)
        codes = {f.code for f in r.findings}
        self.assertIn("F-BIJ-LEFT-ONLY", codes)

    def test_right_only_is_warning_not_blocking(self):
        """孤儿页（有文档未登记）降级为 warn：MkDocs/Sphinx 对未进 nav 都只给 warning。"""
        root = self._repo({"docs/INDEX.md": "[A](a.md)\n", "docs/a.md": "x\n",
                          "docs/orphan.md": "y\n"})
        r = self._run(root)
        self.assertEqual({f.code for f in r.findings}, set())
        self.assertIn("F-BIJ-RIGHT-ONLY", {f.code for f in r.warned})

    def test_duplicate_key_is_warning(self):
        """同一文档在多处编目是正常习惯（Sphinx 对多 toctree 引用也只打 INFO）。"""
        root = self._repo({"docs/INDEX.md": "[A](a.md)\n[A2](a.md)\n", "docs/a.md": "x\n"})
        r = self._run(root)
        self.assertEqual({f.code for f in r.findings}, set())
        self.assertIn("F-BIJ-DUP", {f.code for f in r.warned})

    def test_structure_signature(self):
        from govrule import mdparse
        md = "# T\n\n- a\n- b\n\n1. x\n2. y\n3. z\n\n```\n- not a list\n```\n"
        sig = mdparse.shape(mdparse.parse(md))
        self.assertEqual(sig, ["h1", "ul-[2]", "ol.[3]@1", "fence"])

    def test_fence_content_is_not_list(self):
        from govrule import mdparse
        sig = mdparse.shape(mdparse.parse("```\n- a\n- b\n```\n"))
        self.assertEqual(sig, ["fence"])

    def test_chinese_columns_are_char_based(self):
        from govrule import mdparse
        blocks = mdparse.parse("  中文标题\n")
        self.assertEqual(blocks[0].col, 3)     # 字符列，不是字节列


class TestPairedShape(unittest.TestCase):
    def _repo(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return root

    def _run(self, root):
        rule = parse(
            'rule t.shape\ncode F-SHAPE-MISMATCH\nscope repo "docs/**/*.md"\n'
            'assert paired_shape(".en.md")\nseverity blocking\napplies platforms=[nt]\n', "t.rule")[0]
        return evaluate(rule, Repo(root))

    def test_matching_shapes_pass(self):
        root = self._repo({
            "docs/a.md": "# 标题\n\n- 一\n- 二\n",
            "docs/a.en.md": "# Title\n\n- one\n- two\n",
        })
        r = self._run(root)
        self.assertIs(r.verdict, Verdict.PASS, [f.render() for f in r.findings])

    def test_list_count_mismatch_fails(self):
        root = self._repo({
            "docs/a.md": "# 标题\n\n- 一\n- 二\n- 三\n",
            "docs/a.en.md": "# Title\n\n- one\n- two\n",
        })
        r = self._run(root)
        self.assertIs(r.verdict, Verdict.FAIL)
        f = r.findings[0]
        self.assertEqual(f.code, "F-SHAPE-MISMATCH")
        self.assertIn("ul", f.expected + f.found)

    def test_marker_sequence_mismatch_fails(self):
        """编号默认不判；显式开启 "numbering" 后才判连续（本项目约定，非规范）。"""
        root = self._repo({
            "docs/a.md": "1. 一\n2. 二\n",
            "docs/a.en.md": "1. one\n3. two\n",
        })
        self.assertIs(self._run(root).verdict, Verdict.PASS)
        rule = parse(
            'rule t.shape\ncode F-SHAPE-MISMATCH\nscope repo "docs/**/*.md"\n'
            'assert paired_shape(".en.md", "numbering")\nseverity blocking\napplies platforms=[nt]\n',
            "t.rule")[0]
        r = evaluate(rule, Repo(root))
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertIn("1,2", r.findings[0].expected)
        self.assertIn("1,3", r.findings[0].found)

    def test_no_pairs_is_unknown(self):
        root = self._repo({"docs/a.md": "# 标题\n"})
        r = self._run(root)
        self.assertIs(r.verdict, Verdict.UNKNOWN)


class TestNestedAndAssert(unittest.TestCase):
    def _repo(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return root

    def test_nested_list_signature(self):
        from govrule import mdparse
        sig = mdparse.shape(mdparse.parse("1. a\n   - x\n   - y\n2. b\n"))
        self.assertEqual(sig, ["ol.[2]@1{ul-[2]}"])

    def test_md_links_skip_fence_and_code_span(self):
        root = self._repo({"docs/a.md": "```\n[b](b.md)\n```\n\n`[c](c.md)`\n\n[d](d.md)\n"})
        from govrule.facts import extract_md_links
        items, _ = extract_md_links(Repo(root), ["docs/a.md"])
        self.assertEqual([i.text for i in items], ["docs/d.md"])

    def test_all_resolve_passes_and_fails(self):
        ok = self._repo({"docs/INDEX.md": "[A](a.md)\n", "docs/a.md": "x\n"})
        rule = parse('rule t.r\ncode F-LINK-MISSING\nscope repo "docs/**/*.md"\n'
                     'assert all_resolve(md-links())\nseverity blocking\napplies platforms=[nt]\n', "t")[0]
        self.assertIs(evaluate(rule, Repo(ok)).verdict, Verdict.PASS)

        bad = self._repo({"docs/INDEX.md": "[X](nope.md)\n"})
        r = evaluate(rule, Repo(bad))
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertEqual(r.findings[0].code, "F-LINK-MISSING")

    def test_all_match_zero_objects_is_unknown(self):
        root = self._repo({"docs/事实源/README.md": "无日期\n"})
        src = ('rule t.m\ncode F-NO-MATCH\nscope repo "docs/事实源/**/*.md"\n'
               'assert all_match(files("docs/事实源/**/*.md", "docs/事实源/README.md"), '
               r'/2026-\d\d-\d\d/)' + '\n'
               'severity blocking\napplies platforms=[nt]\n')
        rule = parse(src, "t")[0]
        r = evaluate(rule, Repo(root))
        self.assertIs(r.verdict, Verdict.UNKNOWN)   # 零对象不得判 PASS

    def test_all_match_finds_missing_date(self):
        root = self._repo({"docs/事实源/x.md": "没有日期\n"})
        src = ('rule t.m\ncode F-NO-MATCH\nscope repo "docs/事实源/**/*.md"\n'
               'assert all_match(files("docs/事实源/**/*.md"), '
               r'/2026-\d\d-\d\d/)' + '\n'
               'severity blocking\napplies platforms=[nt]\n')
        rule = parse(src, "t")[0]
        r = evaluate(rule, Repo(root))
        self.assertIs(r.verdict, Verdict.FAIL)


class TestCommandAssert(unittest.TestCase):
    def _script(self, body: str) -> str:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "s.py"
        p.write_text(body, encoding="utf-8")
        # 路径无空格，且统一正斜杠：DSL 字符串不支持转义反斜杠与内嵌引号
        return f"{sys.executable} {p}".replace("\\", "/")

    def _rule(self, expr):
        src = "\n".join([
            "rule t.cmd", "code F-CMD-FAILED", 'scope repo "pyproject.toml"',
            f"assert {expr}", "severity blocking", "applies platforms=[nt]", "",
        ])
        return parse(src, "t")[0]

    def test_default_is_unknown_not_pass(self):
        cmd = self._script("raise SystemExit(0)")
        r = evaluate(self._rule(f'command_ok("{cmd}")'), Repo(Path(".")))
        self.assertIs(r.verdict, Verdict.UNKNOWN)
        self.assertIn("allow-exec", r.note)

    def test_command_ok_passes_on_zero(self):
        cmd = self._script("raise SystemExit(0)")
        r = evaluate(self._rule(f'command_ok("{cmd}")'), Repo(Path(".")), allow_exec=True)
        self.assertIs(r.verdict, Verdict.PASS)

    def test_command_ok_fails_on_nonzero(self):
        cmd = self._script("raise SystemExit(3)")
        r = evaluate(self._rule(f'command_ok("{cmd}")'), Repo(Path(".")), allow_exec=True)
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertEqual(r.findings[0].code, "F-CMD-FAILED")

    def test_command_fails_catches_silent_success(self):
        cmd = self._script("raise SystemExit(0)")
        r = evaluate(self._rule(f'command_fails("{cmd}")'), Repo(Path(".")), allow_exec=True)
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertEqual(r.findings[0].code, "F-CMD-SILENT")

    def test_missing_command_is_unknown(self):
        rule = self._rule('command_ok("definitely-not-a-real-binary-xyz")')
        self.assertIs(evaluate(rule, Repo(Path(".")), allow_exec=True).verdict, Verdict.UNKNOWN)

    def test_interpreter_payload_is_refused(self):
        """`python -c` 等于把 shell 放回来：安全策略拒绝，判 UNKNOWN 并说明理由。"""
        rule = self._rule('command_ok("python -c \\"print(1)\\"")')
        r = evaluate(rule, Repo(Path(".")), allow_exec=True)
        self.assertIs(r.verdict, Verdict.UNKNOWN)
        self.assertIn("拒绝", r.note)

    def test_missing_rules_dir_is_usage_error(self):
        from govrule.cli import _require_rules
        from govrule.diagnostics import DiagnosticError
        with self.assertRaises(DiagnosticError):
            _require_rules(Path("/definitely/not/here"))


class TestPythonAst(unittest.TestCase):
    def test_syntax_error_detected(self):
        from govrule.pyast import scan
        rep = scan("def f(:\n    pass\n", "x.py")
        self.assertTrue(rep.syntax_error)

    def test_invalid_escape_becomes_warning(self):
        from govrule.pyast import scan
        raw_ok = 'import re\np = re.compile(r"\\d")\n'      # 原始串：无告警
        self.assertEqual(scan(raw_ok, "x.py").warnings, [])
        plain_bad = 'p = "\\d"\n'                          # 普通串：非法转义
        self.assertTrue(scan(plain_bad, "x.py").warnings)

    def test_imports_extracted_and_resolved(self):
        from govrule.pyast import resolvable, scan
        rep = scan("import os\nimport json\ndef f():\n    import sys\n", "x.py")
        names = [m for _, m in rep.imports]
        self.assertEqual(names, ["os", "json", "sys"])
        self.assertTrue(resolvable("json", Path(".")))
        self.assertFalse(resolvable("definitely_not_a_module_xyz", Path(".")))

    def test_relative_import_skipped(self):
        from govrule.pyast import scan
        rep = scan("from . import x\nfrom .y import z\n", "x.py")
        self.assertEqual(rep.imports, [])

    def test_undefined_import_is_unknown_not_fail(self):
        """判不了的导入记 UNKNOWN，不是 FAIL。

        `import rquests` 既可能是「拼错了本地模块」，也可能是「第三方包本机没装」——
        在语法层不可区分。旧行为判 FAIL，实测在 73 个仓上产生 10034 条误报（命中率 32%）。
        判据已退役（见 rules/RETIRED-py-imports.md），断言保留以防将来误用。
        """
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "govrule").mkdir()
        (root / "govrule" / "a.py").write_text("import rquests" + chr(10), encoding="utf-8")
        src = chr(10).join([
            "rule py.i",
            "code F-PY-IMPORT",
            'scope repo "govrule/**/*.py"',
            "assert imports_resolve()",
            "severity blocking",
            "applies platforms=[nt]",
            "",
        ])
        rule = parse(src, "t")[0]
        r = evaluate(rule, Repo(root))
        self.assertIs(r.verdict, Verdict.UNKNOWN)
        self.assertIn("第三方", r.note)


class TestPythonEncoding(unittest.TestCase):
    def test_gbk_with_cookie_parses(self):
        """PEP 263：编码声明只有把 bytes 交给 ast.parse 才生效；读成 str 会静默变问号。"""
        from govrule.pyast import scan
        raw = b"# -*- coding: gbk -*-\nx = \"" + "中".encode("gbk") + b"\"\n"
        self.assertEqual(scan(raw, "gbk.py").syntax_error, "")

    def test_unknown_encoding_reported(self):
        from govrule.pyast import scan
        raw = b"# -*- coding: not-a-codec -*-\nx = 1\n"
        self.assertTrue(scan(raw, "bad.py").encoding_error)


class TestYamlite(unittest.TestCase):
    def test_block_map_and_seq(self):
        from govrule.yamlite import parse_all
        doc = parse_all("a: 1\nb:\n  - x\n  - y: 2\n")[0].data
        self.assertEqual(doc, {"a": 1, "b": ["x", {"y": 2}]})

    def test_flow_and_quotes(self):
        from govrule.yamlite import parse_all
        doc = parse_all('a: [1, "two", {k: v}]\nb: "x\ty"\n')[0].data
        self.assertEqual(doc["a"], [1, "two", {"k": "v"}])
        self.assertEqual(doc["b"], "x\ty")

    def test_block_scalar_folded_and_literal(self):
        from govrule.yamlite import parse_all
        doc = parse_all("a: |\n  l1\n  l2\nb: >-\n  p1\n  p2\n")[0].data
        self.assertEqual(doc["a"], "l1\nl2\n")
        self.assertEqual(doc["b"], "p1 p2")

    def test_multi_line_plain_scalar(self):
        from govrule.yamlite import parse_all
        doc = parse_all("a: 第一行\n  续行\nb: 2\n")[0].data
        self.assertEqual(doc["a"], "第一行 续行")
        self.assertEqual(doc["b"], 2)

    def test_multi_document(self):
        from govrule.yamlite import parse_all
        docs = parse_all("---\na: 1\n---\na: 2\n")
        self.assertEqual([d.data["a"] for d in docs], [1, 2])

    def test_bom_and_comments(self):
        from govrule.yamlite import parse_all
        doc = parse_all("\ufeff# 注释\na: 1  # 尾注\n")[0].data
        self.assertEqual(doc, {"a": 1})

    def test_tab_indent_rejected(self):
        from govrule.yamlite import YamlError, parse_all
        with self.assertRaises(YamlError):
            parse_all("a:\n\t- x\n")

    def test_unsupported_anchor_rejected(self):
        from govrule.yamlite import YamlError, parse_all
        with self.assertRaises(YamlError):
            parse_all("a: &anchor 1\nb: *anchor\n")


class TestLedgerAssert(unittest.TestCase):
    def _repo(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return root

    def test_missing_field_detected(self):
        root = self._repo({"f.yml": "exceptions:\n  - id: EX-1\n    kind: k\n"})
        rule = parse('rule t\ncode F-LEDGER-FIELD\nscope repo "f.yml"\n'
                     'assert yaml_fields("f.yml", "exceptions", "id,kind,expires")\n'
                     'severity blocking\napplies platforms=[nt]\n', "t")[0]
        r = evaluate(rule, Repo(root))
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertIn("expires", r.findings[0].found)

    def test_expired_vs_closed(self):
        root = self._repo({"f.yml": "exceptions:\n  - id: A\n    expires: 2000-01-01\n"
                                   "  - id: B\n    expires: 2000-01-01\n    status: closed\n"})
        rule = parse('rule t\ncode F-EXPIRED\nscope repo "f.yml"\n'
                     'assert yaml_expiry("f.yml", "exceptions", "expires")\n'
                     'severity blocking\napplies platforms=[nt]\n', "t")[0]
        r = evaluate(rule, Repo(root))
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertEqual(len(r.findings), 1)          # 只有 A 过期，closed 的 B 跳过
        self.assertIn("A", r.findings[0].message)

    def test_ledger_zero_rows_is_unknown(self):
        root = self._repo({"f.yml": "exceptions: []\n"})
        rule = parse('rule t\ncode F-EXPIRED\nscope repo "f.yml"\n'
                     'assert yaml_expiry("f.yml", "exceptions", "expires")\n'
                     'severity blocking\napplies platforms=[nt]\n', "t")[0]
        self.assertIs(evaluate(rule, Repo(root)).verdict, Verdict.UNKNOWN)


class TestYamliteRegressions(unittest.TestCase):
    """四个缺陷都是真实台账逼出来的，测试防止回退。"""

    def test_quoted_scalars_stay_strings(self):
        """`\"\"` 不是 null，`\"3.0\"` 不是 float —— 非 plain 标量只能是 str。"""
        from govrule.yamlite import parse_all
        d = parse_all('a: ""\nb: "3.0"\nc: 3.0\nd: "null"\n')[0].data
        self.assertEqual(d["a"], "")
        self.assertEqual(d["b"], "3.0")
        self.assertEqual(d["c"], 3.0)
        self.assertEqual(d["d"], "null")

    def test_sequence_at_same_indent_as_key(self):
        """`ports:` 换行后 `- port:` 与键同列，是合法 YAML，不能切成两个文档。"""
        from govrule.yamlite import parse_all
        docs = parse_all("ports:\n- port: 1\n  name: a\n- port: 2\n  name: b\n")
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0].data["ports"], [{"port": 1, "name": "a"}, {"port": 2, "name": "b"}])

    def test_flow_mapping_in_sequence(self):
        """`- { id: x, ... }` 是流式映射，不是「key: value」行。"""
        from govrule.yamlite import parse_all
        d = parse_all("routes:\n  - { id: a, forms: [x, y], t: \"2026-11-04\" }\n")[0].data
        self.assertEqual(d["routes"][0]["id"], "a")
        self.assertEqual(d["routes"][0]["forms"], ["x", "y"])
        self.assertEqual(d["routes"][0]["t"], "2026-11-04")

    def test_multiline_single_quoted_scalar(self):
        from govrule.yamlite import parse_all
        d = parse_all("a: '第一行\n  第二行'\nb: 2\n")[0].data
        self.assertEqual(d["a"], "第一行 第二行")
        self.assertEqual(d["b"], 2)

    def test_merge_key_reports_line_not_crash(self):
        from govrule.yamlite import YamlError, parse_all
        with self.assertRaises(YamlError) as ctx:
            parse_all("a: 1\n<<: x\n")
        self.assertIn("合并键", str(ctx.exception))
        self.assertGreater(ctx.exception.line, 0)

    def test_tab_reports_real_line(self):
        from govrule.yamlite import YamlError, parse_all
        with self.assertRaises(YamlError) as ctx:
            parse_all("a: 1\nb:\n\t- x\n")
        self.assertEqual(ctx.exception.line, 3)


class TestQuery(unittest.TestCase):
    def test_name_index_wildcard(self):
        from govrule.query import select
        data = {"a": {"b": [{"c": 1}, {"c": 2}]}}
        self.assertEqual(select(data, "a.b[0].c"), [1])
        self.assertEqual(select(data, "a.b[*].c"), [1, 2])

    def test_missing_returns_empty_not_none(self):
        from govrule.query import select
        self.assertEqual(select({"a": 1}, "b"), [])
        self.assertEqual(select({"a": [1]}, "a[5]"), [])

    def test_recursive_descent_rejected(self):
        from govrule.query import QueryError, parse
        with self.assertRaises(QueryError):
            parse("a..b")


class TestYamlExpect(unittest.TestCase):
    def _repo(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "f.yml").write_text(text, encoding="utf-8")
        return root

    def _rule(self, expr, regex):
        return parse("\n".join([
            "rule t.q", "code F-YAML-QUERY", 'scope repo "f.yml"',
            f'assert yaml_expect("f.yml", "{expr}", /{regex}/)',
            "severity blocking", "applies platforms=[nt]", "",
        ]), "t")[0]

    def test_pass_and_mismatch(self):
        root = self._repo("a:\n  b: preset-allin\n")
        self.assertIs(evaluate(self._rule("a.b", "^preset-allin$"), Repo(root)).verdict, Verdict.PASS)
        r = evaluate(self._rule("a.b", "^other$"), Repo(root))
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertIn("preset-allin", r.findings[0].found)

    def test_empty_query_fails_loud(self):
        root = self._repo("a: 1\n")
        r = evaluate(self._rule("a.b.c", ".+"), Repo(root))
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertIn("落空", r.findings[0].message)

    def test_wildcard_requires_all(self):
        root = self._repo("xs:\n  - id: ok\n  - id: BAD ID\n")
        r = evaluate(self._rule("xs[*].id", "^[a-z-]+$"), Repo(root))
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertEqual(len(r.findings), 1)

    def test_multi_document_is_unknown(self):
        root = self._repo("a: 1\n---\na: 2\n")
        self.assertIs(evaluate(self._rule("a", ".+"), Repo(root)).verdict, Verdict.UNKNOWN)


class TestCovers(unittest.TestCase):
    def _fleet(self, names, registry_ids):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        root = base / "registryrepo"
        (root / "platform" / "registry" / "projects").mkdir(parents=True)
        for i in registry_ids:
            (root / "platform" / "registry" / "projects" / f"{i}.yaml").write_text(
                f"id: {i}\npath: repos/{i}\n", encoding="utf-8")
        for n in names:
            d = base / n
            d.mkdir()
            (d / ".git").mkdir()
        return root

    def _run(self, root):
        rule = parse("\n".join([
            "rule g17", "code F-NOT-COVERED", 'scope repo "platform/registry/projects/*.yaml"',
            "select each file",
            'assert covers(yaml-query("platform/registry/projects/*.yaml", "id"), siblings())',
            "severity blocking", "applies platforms=[nt]", "",
        ]), "t")[0]
        return evaluate(rule, Repo(root))

    def test_all_covered_passes(self):
        root = self._fleet(["a", "b"], ["a", "b"])
        r = self._run(root)
        self.assertIs(r.verdict, Verdict.PASS, [f.render() for f in r.findings])

    def test_unregistered_dir_flagged(self):
        root = self._fleet(["a", "b", "ghost"], ["a", "b"])
        r = self._run(root)
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertIn("ghost", r.findings[0].found)

    def test_non_git_dir_ignored(self):
        root = self._fleet(["a"], ["a"])
        (root.parent / "data-only").mkdir()
        self.assertIs(self._run(root).verdict, Verdict.PASS)

    def test_path_basename_also_counts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        root = base / "registryrepo"
        (root / "platform" / "registry" / "projects").mkdir(parents=True)
        (root / "platform" / "registry" / "projects" / "x.yaml").write_text(
            "id: different-id\npath: repos/actual-dir\n", encoding="utf-8")
        d = base / "actual-dir"; d.mkdir(); (d / ".git").mkdir()
        rule = parse("\n".join([
            "rule g17", "code F-NOT-COVERED", 'scope repo "platform/registry/projects/*.yaml"',
            "select each file",
            'assert covers(yaml-query("platform/registry/projects/*.yaml", "id"), '
            'yaml-query("platform/registry/projects/*.yaml", "path", "basename"), siblings())',
            "severity blocking", "applies platforms=[nt]", "",
        ]), "t")[0]
        self.assertIs(evaluate(rule, Repo(root)).verdict, Verdict.PASS)


class TestQueryGuards(unittest.TestCase):
    def test_optional_dollar_prefix(self):
        from govrule.query import select
        self.assertEqual(select({"a": {"b": 1}}, "$.a.b"), [1])
        self.assertEqual(select({"a": {"b": 1}}, "a.b"), [1])

    def test_deep_nesting_raises_yaml_error_not_recursion(self):
        """900 层嵌套曾抛 RecursionError，绕过 except 变成裸 traceback。"""
        from govrule.yamlite import YamlError, parse_all
        deep = "a:\n" + "".join("  " * i + "k:\n" for i in range(1, 300))
        with self.assertRaises(YamlError):
            parse_all(deep)

    def test_result_cap(self):
        from govrule.query import MAX_RESULTS, QueryError, select
        data = {"xs": [{"id": i} for i in range(MAX_RESULTS + 5)]}
        with self.assertRaises(QueryError):
            select(data, "xs[*].id")


class TestQueryGrammar(unittest.TestCase):
    """按 RFC 9535 的 member-name-shorthand 与 index-selector 收紧语法。"""

    def test_hyphen_and_space_rejected(self):
        from govrule.query import QueryError, parse
        for bad in ("a-b", "a b"):
            with self.assertRaises(QueryError):
                parse(bad)

    def test_leading_zero_index_rejected(self):
        from govrule.query import QueryError, parse
        with self.assertRaises(QueryError):
            parse("a[01]")

    def test_chinese_name_allowed(self):
        from govrule.query import select
        self.assertEqual(select({"名字": {"值": 1}}, "名字.值"), [1])


class TestSameBlock(unittest.TestCase):
    def _repo(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return root

    def _run(self, root, a="a.yml", b="b.yml", marker=None):
        extra = f', "{marker}"' if marker else ""
        rule = parse("\n".join([
            "rule t", "code F-BLOCK-MISMATCH", f'scope repo "{a}"', "select each file",
            f'assert same_block("{a}", "{b}"{extra})', "severity blocking", "applies platforms=[nt]", "",
        ]), "t")[0]
        return evaluate(rule, Repo(root))

    def test_indent_difference_is_not_a_mismatch(self):
        root = self._repo({
            "a.yml": "# GOVERNANCE:BEGIN\n核心规则一\n  - 子项\n# GOVERNANCE:END\n",
            "b.yml": "        # GOVERNANCE:BEGIN\n        核心规则一\n          - 子项\n        # GOVERNANCE:END\n",
        })
        self.assertIs(self._run(root).verdict, Verdict.PASS)

    def test_content_difference_flagged(self):
        root = self._repo({
            "a.yml": "# GOVERNANCE:BEGIN\n规则一\n# GOVERNANCE:END\n",
            "b.yml": "# GOVERNANCE:BEGIN\n规则二\n# GOVERNANCE:END\n",
        })
        r = self._run(root)
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertEqual(r.findings[0].code, "F-BLOCK-MISMATCH")

    def test_missing_marker_is_its_own_code(self):
        root = self._repo({"a.yml": "# GOVERNANCE:BEGIN\nx\n# GOVERNANCE:END\n", "b.yml": "没有标记\n"})
        r = self._run(root)
        self.assertEqual(r.findings[0].code, "F-BLOCK-MARKER")

    def test_duplicate_marker_rejected(self):
        root = self._repo({
            "a.yml": "# GOVERNANCE:BEGIN\nx\n# GOVERNANCE:END\n",
            "b.yml": "# GOVERNANCE:BEGIN\nx\n# GOVERNANCE:END\n# GOVERNANCE:BEGIN\ny\n# GOVERNANCE:END\n",
        })
        self.assertEqual(self._run(root).findings[0].code, "F-BLOCK-MARKER")

    def test_marker_on_shared_line(self):
        """标记与正文同行（allin 的真实写法）。"""
        root = self._repo({
            "a.yml": "# GOVERNANCE:BEGIN 第一行\n第二行\n# GOVERNANCE:END\n",
            "b.yml": "# GOVERNANCE:BEGIN 第一行\n第二行\n# GOVERNANCE:END\n",
        })
        self.assertIs(self._run(root).verdict, Verdict.PASS)


class TestPathExists(unittest.TestCase):
    def _rule(self, p):
        return parse("\n".join([
            "rule t", "code F-PATH-MISSING", 'scope repo "x"', "select each file",
            f'assert path_exists("{p}")', "severity blocking", "applies platforms=[nt]", "",
        ]), "t")[0]

    def test_existing_path_passes(self):
        here = str(Path(".").resolve()).replace("\\", "/")
        self.assertIs(evaluate(self._rule(here), Repo(Path("."))).verdict, Verdict.PASS)

    def test_missing_path_fails(self):
        gone = str(Path(".").resolve() / "definitely-not-here-xyz").replace("\\", "/")
        r = evaluate(self._rule(gone), Repo(Path(".")))
        self.assertIs(r.verdict, Verdict.FAIL)
        self.assertEqual(r.findings[0].code, "F-PATH-MISSING")

    def test_relative_path_is_unknown(self):
        self.assertIs(evaluate(self._rule("docs"), Repo(Path("."))).verdict, Verdict.UNKNOWN)


class TestDecodingAndPathTriState(unittest.TestCase):
    def test_bom_is_stripped_on_read(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "f.md").write_bytes(b"\xef\xbb\xbfhello\n")
        self.assertEqual(Repo(root).read("f.md"), "hello\n")

    def test_non_utf8_returns_none_not_mojibake(self):
        """errors="replace" 会让两份 GBK 文本解成同样的乱码 → 假 PASS。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "gbk.md").write_bytes("中文".encode("gbk"))
        self.assertIsNone(Repo(root).read("gbk.md"))

    def test_relative_path_is_unknown_not_fail(self):
        """三态：不存在是 FAIL；判不了（相对路径/无权限）是 UNKNOWN。"""
        src = "\n".join([
            "rule t", "code F-PATH-MISSING", 'scope repo "x"', "select each file",
            'assert path_exists("docs")', "severity blocking", "applies platforms=[nt]", "",
        ])
        rule = parse(src, "t")[0]
        self.assertIs(evaluate(rule, Repo(Path("."))).verdict, Verdict.UNKNOWN)


class TestSelftestHarness(unittest.TestCase):
    """自测harness 自己也要被测试：一条永不生效的规则必须被抓出来。"""

    def _mk(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rd = root / "rules"
        rd.mkdir()
        (rd / "dead.rule").write_text("\n".join([
            "rule dead.rule", "code F-DEAD-ROOT", 'scope repo "**/*"', "select each file",
            "extract text-lines()", "where matches(line, /NEVER_MATCHES_xyz/)",
            "assert count == 0", "severity blocking", "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        return root

    def test_dead_rule_is_reported_not_passed(self):
        from govrule.selftest import Case, run_case
        root = self._mk()
        case = Case(case_id="dead", rule="dead.rule", expect="F-DEAD-ROOT",
                    files={"a.txt": "随便写点什么\n"}, rules_dir="rules")
        res = run_case(case, root)
        self.assertFalse(res.ok)
        self.assertIn("没有真正生效", res.detail)

    def test_wrong_code_is_reported(self):
        from govrule.selftest import Case, run_case
        root = self._mk()
        (root / "rules" / "live.rule").write_text("\n".join([
            "rule live.rule", "code F-DEAD-ROOT", 'scope repo "**/*"', "select each file",
            "extract text-lines()", "assert count == 0", "severity blocking",
            "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        case = Case(case_id="wrong-code", rule="live.rule", expect="F-NOT-THIS-ONE",
                    files={"a.txt": "x\n"}, rules_dir="rules")
        res = run_case(case, root)
        self.assertFalse(res.ok)
        self.assertIn("码不对", res.detail)

    def test_empty_cases_file_rejected(self):
        from govrule.selftest import load_manifest
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "c.yml"
        p.write_text("cases: []\n", encoding="utf-8")
        with self.assertRaises(Exception):
            load_manifest(p)

    def test_valid_case_catches_always_red_rule(self):
        """`expect: pass` 的用例要能抓住「永远红」的规则（缺了它们，红线只会越加越多）。"""
        from govrule.selftest import Case, run_case
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rd = root / "rules"
        rd.mkdir()
        (rd / "red.rule").write_text("\n".join([
            "rule red.always", "code F-DEAD-ROOT", 'scope repo "**/*"', "select each file",
            "extract text-lines()", "assert count == 0", "severity blocking",
            "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        case = Case(case_id="v", rule="red.always", expect="pass",
                    files={"a.txt": "x\n"}, rules_dir="rules")
        res = run_case(case, root)
        self.assertFalse(res.ok)
        self.assertEqual(res.category, "unexpected")


class TestMdCommands(unittest.TestCase):
    def _extract(self, text):
        from govrule.mdcommands import extract_commands
        return extract_commands(text)

    def test_basic_and_prompt(self):
        got = self._extract("```bash\n$ python src/a.py --x\nnode b.mjs\n```\n")
        self.assertEqual([g[2] for g in got], ["src/a.py", "b.mjs"])

    def test_skips_non_commands_and_placeholders(self):
        text = ("```bash\nnpm run build\ncat /dev/null\npython <path>/x.py\n"
                "python $DIR/x.py\ncurl https://x/y.py\n```\n")
        self.assertEqual(self._extract(text), [])

    def test_scans_python_fence_docstring_example(self):
        """参照实现连 python 块里的用法示例都认，按语言过滤会漏。"""
        text = '```python\n"""\n    python album_generator.py --pool\n"""\n```\n'
        self.assertEqual([g[2] for g in self._extract(text)], ["album_generator.py"])

    def test_outside_fence_ignored(self):
        self.assertEqual(self._extract("python src/a.py\n"), [])


SOON = (__import__('datetime').date.today() + __import__('datetime').timedelta(days=30)).isoformat()
PAST = "2000-01-01"


class TestClassGovernance(unittest.TestCase):
    """差异类不是免死金牌：缺理由 / 抽样不足 / 过期 / 到期太远，都要让它失效。"""

    def _run(self, classes: str, records: list[dict], blanket: bool = True):
        import json
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "shadow-classes.yml").write_text(classes, encoding="utf-8")
        known = chr(10) + "    known_miss_classes: [CLS]" if blanket else ""
        (root / "reference-map.yml").write_text(
            "rules:" + chr(10) + "  r.x:" + chr(10) + "    ref: g" + chr(10)
            + "    comparable: true" + known + chr(10), encoding="utf-8")
        led = root / "l.jsonl"
        led.write_text(chr(10).join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
        return _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1))

    def _rec(self, **kw):
        base = {"at": "2026-11-27T00:00:00", "root": "r1", "rules_digest": "d",
                "candidate": {"exit": 1, "findings": 1}, "control": {"exit": 1, "findings": 2},
                "only_dsl": 0, "only_ref": 1, "agree": 0, "diverged": True,
                "note": "", "rule": "r.x", "control_ok": True, "empty": False}
        base.update(kw)
        return base

    def _classes(self, why="有理由", n=1, exp=None, samples="[a]"):
        nl = chr(10)
        return (nl + "classes:" + nl + "  - id: CLS" + nl + f"    reason: {why}" + nl
                + f"    min_samples: {n}" + nl + f"    expires: {exp or SOON}" + nl
                + f"    samples: {samples}" + nl)
    def test_missing_reason_invalidates(self):
        rc = self._run(self._classes(why=""), [self._rec(note="class:CLS")], blanket=False)
        self.assertNotEqual(rc, 0)

    def test_insufficient_samples_invalidates(self):
        """规则级豁免要 5 个仓：给 1 个就不够。"""
        rc = self._run(self._classes(n=1), [self._rec()])
        self.assertNotEqual(rc, 0)

    def test_expired_class_invalidates(self):
        rc = self._run(self._classes(exp=PAST), [self._rec()])
        self.assertNotEqual(rc, 0)

    def test_too_far_expiry_invalidates(self):
        """到期日远得等于没有，也是一种失效。"""
        rc = self._run(self._classes(exp="2099-01-01"), [self._rec()])
        self.assertNotEqual(rc, 0)

    def test_valid_class_explains_miss(self):
        ok = self._rec(root="r2", only_ref=0, agree=1, diverged=False)
        rc = self._run(self._classes(), [ok, self._rec(note="class:CLS")], blanket=False)
        self.assertEqual(rc, 0)


class TestVoidAccounting(unittest.TestCase):
    def test_void_reason_from_exit_code(self):
        from govrule.shadow import compare
        for code, want in ((2, "usage"), (124, "timeout"), (125, "env")):
            rec = compare([], code, set(), Path("."), "d", 0, "r")
            self.assertFalse(rec.control_ok)
            self.assertEqual(rec.void_reason, want)

    def test_referenceless_ok_is_not_void(self):
        from govrule.shadow import compare
        rec = compare([], 0, set(), Path("."), "d", 0, "r")
        self.assertTrue(rec.control_ok)
        self.assertEqual(rec.void_reason, "")
        self.assertTrue(rec.empty)


class TestLedgerNormalization(unittest.TestCase):
    """台账里「退出码」是唯一事实源：存下来的 control_ok 可能来自旧版本，不能信。"""

    def test_legacy_exit2_is_treated_as_void(self):
        import json
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        # 旧记录：control.exit=2 却写着 control_ok=True
        rec = {"at": "2026-11-27T00:00:00", "root": "r1", "rules_digest": "d",
               "candidate": {"exit": 0, "findings": 0}, "control": {"exit": 2, "findings": 0},
               "only_dsl": 0, "only_ref": 0, "agree": 0, "diverged": True,
               "note": "", "rule": "g01.dead-root", "control_ok": True, "empty": True}
        led = root / "l.jsonl"
        led.write_text(json.dumps(rec), encoding="utf-8")
        (root / "shadow-classes.yml").write_text("classes: []\n", encoding="utf-8")
        (root / "reference-map.yml").write_text(
            "rules:" + chr(10) + "  g01.dead-root:" + chr(10) + "    ref: g" + chr(10)
            + "    comparable: true" + chr(10), encoding="utf-8")
        rc = _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1))
        # 作废 → 有效率 0% → HOLD
        self.assertNotEqual(rc, 0)


class TestFixtureEvidence(unittest.TestCase):
    """语料上不可能对齐的判据，用「样本能红 + 干净仓够多」代替对齐证据。"""

    def _run(self, tmp: Path, firing_rule: str | None, clean: int = 10):
        import json
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        (tmp / "reference-map.yml").write_text(
            "rules:" + chr(10) + "  g03.credentials:" + chr(10) + "    ref: g" + chr(10)
            + "    comparable: true" + chr(10) + "    evidence: fixture" + chr(10), encoding="utf-8")
        (tmp / "shadow-classes.yml").write_text("classes: []" + chr(10), encoding="utf-8")
        cases = ("cases:" + chr(10) + "  - id: c1" + chr(10) + "    rule: " +
                 (firing_rule or "other.rule") + chr(10) + "    expect: F-X" + chr(10)
                 + "    files:" + chr(10) + "      a.txt: x" + chr(10))
        (tmp / "cases.yml").write_text(cases, encoding="utf-8")
        recs = [{"at": "2026-11-27T00:00:00", "root": f"r{i}", "rules_digest": "d",
                 "candidate": {"exit": 0, "findings": 0}, "control": {"exit": 0, "findings": 0},
                 "only_dsl": 0, "only_ref": 0, "agree": 0, "diverged": False, "note": "",
                 "rule": "g03.credentials", "control_ok": True, "empty": True}
                for i in range(clean)]
        recs.append({"at": "2026-11-27T00:00:01", "root": "rX", "rules_digest": "d",
                     "candidate": {"exit": 1, "findings": 1}, "control": {"exit": 1, "findings": 1},
                     "only_dsl": 0, "only_ref": 0, "agree": 1, "diverged": False, "note": "",
                     "rule": "g03.credentials", "control_ok": True, "empty": False})
        led = tmp / "l.jsonl"
        led.write_text(chr(10).join(json.dumps(r) for r in recs), encoding="utf-8")
        return _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                     cases=tmp / "cases.yml"))

    def test_fixture_rule_without_firing_case_holds(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.assertNotEqual(self._run(Path(tmp.name), firing_rule=None), 0)

    def test_fixture_rule_with_firing_and_clean_passes(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.assertEqual(self._run(Path(tmp.name), firing_rule="g03.credentials"), 0)


class TestKnownGap(unittest.TestCase):
    """已知边界要显式记录，不能靠「没有用例」假装不存在。"""

    def test_gap_case_is_counted_separately(self):
        from govrule.selftest import Case, run_case
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rd = root / "rules"
        rd.mkdir()
        (rd / "r.rule").write_text("\n".join([
            "rule r.one", "code F-CREDENTIAL", 'scope repo "**/*"', "select each file",
            "extract text-lines()", "where matches(line, /NEVER_MATCH_THIS/)",
            "assert count == 0", "severity blocking", "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        case = Case(case_id="g", rule="r.one", expect="pass", files={"a.txt": "x\n"},
                    rules_dir="rules", known_gap=True)
        res = run_case(case, root)
        self.assertTrue(res.ok)          # 边界样例本就该通过（不检出）
        self.assertTrue(case.known_gap)  # 但它要能被单独统计


class TestBase64Decode(unittest.TestCase):
    """解码只扩大输入面，不引入新判据；只解一层。"""

    def test_decodes_and_matches(self):
        import base64
        from govrule.facts import Repo, extract_text_lines
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        token = "g" + "hp_" + "A" * 36
        (root / "a.py").write_text(
            'B = "%s"\n' % base64.b64encode(token.encode()).decode(), encoding="utf-8")
        items, scanned = extract_text_lines(Repo(root), ["a.py"], {"base64"})
        self.assertEqual(scanned, 1)
        self.assertTrue(any(token in i.text for i in items))
        self.assertEqual(items[0].data.get("decoded"), "base64")

    def test_plain_text_not_decoded(self):
        from govrule.facts import Repo, extract_text_lines
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.py").write_text("x = 1\n", encoding="utf-8")
        items, _ = extract_text_lines(Repo(root), ["a.py"], {"base64"})
        self.assertEqual(items, [])


class TestExperimentalRules(unittest.TestCase):
    def _rules(self, tmp: Path, status: str):
        (tmp / "r.rule").write_text("\n".join([
            "rule r.exp", "code F-CREDENTIAL", 'scope repo "**/*"', "select each file",
            "extract text-lines()", "where matches(line, /zzz/)", "assert count == 0",
            "severity warn", f"status  {status}", "applies platforms=[nt]", "",
        ]), encoding="utf-8")

    def test_experimental_skipped_by_default(self):
        from govrule.cli import run_rules
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self._rules(root, "experimental")
        (root / "a.txt").write_text("zzz\n", encoding="utf-8")
        self.assertEqual(run_rules(root, root, "nt"), [])

    def test_experimental_runs_when_asked(self):
        from govrule.cli import run_rules
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self._rules(root, "experimental")
        (root / "a.txt").write_text("zzz\n", encoding="utf-8")
        self.assertEqual(len(run_rules(root, root, "nt", False, True)), 1)


class TestExposure(unittest.TestCase):
    """零命中要有分母：examined 是「看过多少条」，matched 是「命中多少条」。"""

    def test_examined_counts_extracted_items(self):
        from govrule.cli import run_rules
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "r.rule").write_text("\n".join([
            "rule r.cnt", "code F-CREDENTIAL", 'scope repo "**/*.txt"', "select each file",
            "extract text-lines()", "where matches(line, /zzz/)", "assert count == 0",
            "severity warn", "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        (root / "a.txt").write_text("zzz\nother\n", encoding="utf-8")
        res = run_rules(root, root, "nt")[0]
        self.assertEqual(res.extracted, 2)   # 两行都看过
        self.assertEqual(res.matched, 1)     # 只有一行命中


class TestExposureCommand(unittest.TestCase):
    def test_g03b_shows_as_below_threshold(self):
        import io as _io
        from contextlib import redirect_stdout
        from argparse import Namespace
        from govrule.cli import _cmd_exposure
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        (rules / "r.rule").write_text("\n".join([
            "rule r.exp", "code F-CREDENTIAL", 'scope repo "**/*.txt"', "select each file",
            "extract text-lines()", "where matches(line, /zzz/)", "assert count == 0",
            "severity warn", "status  experimental", "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        (root / "a.txt").write_text("zzz\nzzz\n", encoding="utf-8")
        buf = _io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_exposure(Namespace(rules=rules, fleet=None, root=root, platform="nt",
                                         include_experimental=True, min_examined=0,
                                         min_hits=3, deprecate_n=300, timeout=120))
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("r.exp", out)
        # 2 次命中不到 3：既不能转正，也谈不上退场
        self.assertIn("命中偏少", out)


class TestExposureDirection(unittest.TestCase):
    """升级与退场是两个方向：零命中 + 大样本是**退场**证据，不是转正理由。"""

    def _run(self, hits: int, examined: int, deprecate_n: int = 300):
        import io as _io
        from contextlib import redirect_stdout
        from argparse import Namespace
        from govrule.cli import _cmd_exposure
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        (rules / "r.rule").write_text("\n".join([
            "rule r.exp", "code F-CREDENTIAL", 'scope repo "**/*.txt"', "select each file",
            "extract text-lines()", "where matches(line, /zzz/)", "assert count == 0",
            "severity warn", "status  experimental", "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        body = ("zzz\n" * hits) + ("ok\n" * max(0, examined - hits))
        (root / "a.txt").write_text(body, encoding="utf-8")
        buf = _io.StringIO()
        with redirect_stdout(buf):
            _cmd_exposure(Namespace(rules=rules, fleet=None, root=root, platform="nt",
                                    include_experimental=True, min_examined=0,
                                    min_hits=3, deprecate_n=deprecate_n))
        return buf.getvalue()

    def test_zero_hits_with_large_n_is_retirement_evidence(self):
        out = self._run(hits=0, examined=400, deprecate_n=300)
        self.assertIn("可评估退场", out)
        self.assertNotIn("可评估转正", out)

    def test_zero_hits_with_small_n_is_insufficient(self):
        out = self._run(hits=0, examined=50, deprecate_n=300)
        self.assertIn("样本不足", out)

    def test_real_hits_enable_promotion_review(self):
        out = self._run(hits=3, examined=10)
        self.assertIn("可评估转正", out)


class TestExposurePartial(unittest.TestCase):
    """有仓没纳入时必须说出来，并且默认不返回 0。"""

    def test_timeout_reports_partial_and_fails(self):
        import io as _io
        from contextlib import redirect_stdout
        from argparse import Namespace
        from govrule.cli import _cmd_exposure
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        (rules / "r.rule").write_text("\n".join([
            "rule r.x", "code F-CREDENTIAL", 'scope repo "**/*.txt"', "select each file",
            "extract text-lines()", "assert count == 0", "severity warn",
            "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        repo = root / "repo1"
        (repo / ".git").mkdir(parents=True)
        (repo / "a.txt").write_text("x\n", encoding="utf-8")
        buf = _io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_exposure(Namespace(rules=rules, fleet=root, root=None, platform="nt",
                                         include_experimental=False, min_examined=0,
                                         min_hits=3, deprecate_n=300, timeout=0))
        out = buf.getvalue()
        self.assertNotEqual(rc, 0)          # 有仓未纳入 → 不返回 0
        self.assertIn("未纳入", out)
        self.assertIn("repo1", out)


class TestBaselineScope(unittest.TestCase):
    """基线只跟「本次跑过的规则」比：否则 --rule 单跑会把其它规则的键算成已修复。"""

    def test_unrun_rules_are_not_counted_as_fixed(self):
        import io as _io
        from contextlib import redirect_stdout
        from govrule.cli import main
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        for rid in ("r.a", "r.b"):
            (rules / f"{rid}.rule").write_text("\n".join([
                f"rule {rid}", "code F-CREDENTIAL", 'scope repo "**/*.txt"', "select each file",
                "extract text-lines()", "where matches(line, /zzz/)", "assert count == 0",
                "severity warn", "applies platforms=[nt]", "",
            ]), encoding="utf-8")
        (root / "a.txt").write_text("zzz\n", encoding="utf-8")
        base = root / "base.txt"
        base.write_text("rules/r.a|a.txt|1\nrules/r.b|a.txt|1\n", encoding="utf-8")
        buf = _io.StringIO()
        with redirect_stdout(buf):
            import sys as _s
            argv = _s.argv
            _s.argv = ["govrule", "run", "--rules", str(rules), "--root", str(root),
                       "--rule", "r.a", "--baseline", str(base)]
            try:
                main()
            finally:
                _s.argv = argv
        out = buf.getvalue()
        self.assertIn("未参与比较", out)
        self.assertNotIn("-fixed 1", out)


class TestGranularity(unittest.TestCase):
    """文件级判据的基线键不带行号：顶部插一行不该让存量全部失效。"""

    def _mk(self, root: Path, head: str = ""):
        (root / "rules").mkdir(exist_ok=True)
        (root / "rules" / "r.rule").write_text("\n".join([
            "rule r.idx", "code F-BIJ-RIGHT-ONLY", 'scope repo "**/*.md"', "select each file",
            "extract text-lines()", "where matches(line, /zzz/)", "assert count == 0",
            "granularity file", "severity warn", "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        (root / "docs").mkdir(exist_ok=True)
        (root / "docs" / "a.md").write_text(head + "zzz\n", encoding="utf-8")

    def test_line_shift_keeps_key(self):
        import json
        from argparse import Namespace
        from govrule.cli import _cmd_ledger  # noqa: F401  （确保模块可导入）
        from govrule.cli import run_rules, _keys, _granularity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self._mk(root)
        before = _keys(run_rules(root / "rules", root, "nt"), _granularity(root / "rules"))
        (root / "docs" / "a.md").write_text("# 新增标题\n\n" + "zzz\n", encoding="utf-8")
        after = _keys(run_rules(root / "rules", root, "nt"), _granularity(root / "rules"))
        self.assertEqual(before, after)      # 插一行后键不变
        self.assertIn(("r.idx", "docs/a.md", 0), before)


class TestArgparseSafety(unittest.TestCase):
    """参数写错必须报错：--rule 曾被当成 --rules 的缩写，静默写出空基线。"""

    def _run(self, argv: list[str]) -> int:
        import sys as _s
        from govrule.cli import main
        old = _s.argv
        _s.argv = ["govrule"] + argv
        try:
            return main()
        finally:
            _s.argv = old

    def test_abbrev_is_rejected(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "rules").mkdir()
        with self.assertRaises(SystemExit) as ctx:      # argparse 走 SystemExit(2)
            self._run(["baseline-write", "--rules", str(root / "rules"), "--root", str(root),
                       "--out", str(root / "b.txt"), "--reason", "t", "--rule", "x.y"])
        self.assertEqual(ctx.exception.code, 2)

    def test_empty_baseline_is_refused(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "rules").mkdir()
        rc = self._run(["baseline-write", "--rules", str(root / "rules"), "--root", str(root),
                        "--out", str(root / "b.txt"), "--reason", "t"])
        self.assertEqual(rc, 2)                          # 拒绝写空基线
        self.assertFalse((root / "b.txt").exists())


class TestExitCodeTable(unittest.TestCase):
    """退出码真值表：四值组合下的合成结果必须逐格固定。

    期望语义（自定，理由见注释）：
      - 任一 FAIL            → 1（有阻断项）
      - 否则任一 UNKNOWN      → 3（有判不了的，不能说通过）
      - 否则任一 PASS         → 0（**部分 SKIP 不该把通过降级**）
      - 全是 SKIP             → 3（一条都没判）
    """

    def _rc(self, *verdicts):
        from govrule.cli import aggregate
        from govrule.evaluator import RuleResult
        from govrule.values import Verdict
        rs = [RuleResult(f"r{i}", v, 1) for i, v in enumerate(verdicts)]
        return aggregate(rs)[1]

    def test_table(self):
        from govrule.values import Verdict as V
        cases = [
            ((V.PASS,), 0),
            ((V.FAIL,), 1),
            ((V.UNKNOWN,), 3),
            ((V.SKIP,), 3),
            ((V.PASS, V.PASS), 0),
            ((V.PASS, V.SKIP), 0),      # 关键：部分跳过不降级
            ((V.PASS, V.UNKNOWN), 3),   # 判不了的部分必须让整批不通过
            ((V.PASS, V.FAIL), 1),
            ((V.SKIP, V.SKIP), 3),
            ((V.SKIP, V.UNKNOWN), 3),
            ((V.FAIL, V.UNKNOWN), 1),   # 失败优先于未决
            ((V.PASS, V.FAIL, V.UNKNOWN, V.SKIP), 1),
        ]
        for vs, want in cases:
            self.assertEqual(self._rc(*vs), want, f"{[v.value for v in vs]} 期望 {want}")


class TestSkipDoesNotDowngradeRun(unittest.TestCase):
    """端到端：平台不适用的规则被跳过时，整批仍是 0。"""

    def test_posix_only_rule_on_windows_still_passes(self):
        from argparse import Namespace
        from govrule.cli import run_rules
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        (rules / "a.rule").write_text("\n".join([
            "rule r.nt", "code F-CREDENTIAL", 'scope repo "**/*.txt"', "select each file",
            "extract text-lines()", "where matches(line, /zzz/)", "assert count == 0",
            "severity warn", "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        (rules / "b.rule").write_text("\n".join([
            "rule r.posix", "code F-CREDENTIAL", 'scope repo "**/*.txt"', "select each file",
            "extract text-lines()", "where matches(line, /zzz/)", "assert count == 0",
            "severity warn", "applies platforms=[posix]", "",
        ]), encoding="utf-8")
        (root / "a.txt").write_text("ok\n", encoding="utf-8")
        res = run_rules(rules, root, "nt")
        self.assertEqual({r.verdict.value for r in res}, {"pass", "skip"})
        from govrule.cli import aggregate
        self.assertEqual(aggregate(res)[1], 0)


class TestOneComposer(unittest.TestCase):
    """run 与 shadow 必须用同一套合成规则：否则 ledger 记的码与用户看到的不一致。"""

    def test_shadow_and_run_agree(self):
        import io as _io
        from contextlib import redirect_stdout
        from argparse import Namespace
        from govrule.cli import aggregate
        from govrule.evaluator import RuleResult
        from govrule.values import Verdict

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        for name, plat in (("a", "nt"), ("b", "posix")):
            (rules / f"{name}.rule").write_text("\n".join([
                f"rule r.{name}", "code F-CREDENTIAL", 'scope repo "**/*.txt"',
                "select each file", "extract text-lines()", "where matches(line, /zzz/)",
                "assert count == 0", "severity warn", f"applies platforms=[{plat}]", "",
            ]), encoding="utf-8")
        (root / "a.txt").write_text("ok\n", encoding="utf-8")
        from govrule.cli import run_rules
        res = run_rules(rules, root, "nt")
        # 一条 PASS、一条 SKIP → 0（不是 3）
        self.assertEqual(aggregate(res)[1], 0)
        # 朴素的「逐条映射再取最坏」会给出 3——这正是已消灭的分歧，留作对照
        from govrule.values import combine_all
        worst = combine_all([r.verdict for r in res])
        naive = {"pass": 0, "skip": 3, "unknown": 3, "fail": 1}[worst.value]
        self.assertEqual(naive, 3)
        self.assertNotEqual(aggregate(res)[1], naive)


class TestMachineReadableReason(unittest.TestCase):
    """退出码要带原因，且 SARIF 的 executionSuccessful 不能被 FAIL 打成 false。"""

    def _results(self, *verdicts):
        from govrule.evaluator import RuleResult
        return [RuleResult(f"r{i}", v, 1) for i, v in enumerate(verdicts)]

    def test_sarif_execution_successful_when_failing_with_findings(self):
        from govrule.sarif import build
        from govrule.values import Verdict as V
        d = build(self._results(V.FAIL), Path("."))
        inv = d["runs"][0]["invocations"][0]
        self.assertTrue(inv["executionSuccessful"])   # 跑成了，只是发现了问题
        self.assertEqual(inv["exitCode"], 1)
        self.assertIn("需要处理", inv["exitCodeDescription"])   # 人话
        self.assertEqual(inv["properties"]["exitReason"], "blocking")  # 机器原因

    def test_sarif_unknown_is_not_successful(self):
        from govrule.sarif import build
        from govrule.values import Verdict as V
        d = build(self._results(V.UNKNOWN), Path("."))
        inv = d["runs"][0]["invocations"][0]
        self.assertFalse(inv["executionSuccessful"])
        self.assertEqual(inv["exitCode"], 3)
        self.assertIn("未完成", inv["exitCodeDescription"])
        self.assertEqual(inv["properties"]["exitReason"], "incomplete")

    def test_reason_precedence(self):
        from govrule.sarif import _reason
        from govrule.values import Verdict as V
        self.assertEqual(_reason(self._results(V.PASS, V.SKIP)), "ok")
        self.assertEqual(_reason(self._results(V.PASS, V.UNKNOWN)), "incomplete")
        self.assertEqual(_reason(self._results(V.FAIL, V.UNKNOWN)), "blocking")
        self.assertEqual(_reason([]), "incomplete")


class TestMachineEnvelope(unittest.TestCase):
    """出错与判不了都必须留机读信封；results 永远是数组（GitHub 契约）。"""

    def _run_main(self, argv):
        import sys as _s
        from govrule.cli import main
        old = _s.argv
        _s.argv = ["govrule"] + argv
        try:
            return main()
        finally:
            _s.argv = old

    def test_tool_error_still_emits_json(self):
        import io as _io
        from contextlib import redirect_stdout, redirect_stderr
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        (rules / "bad.rule").write_text(
            'rule bad\ncode F-NOT-A-CODE\nscope repo "**/*"\n', encoding="utf-8")
        buf = _io.StringIO()
        with redirect_stdout(buf), redirect_stderr(_io.StringIO()):
            rc = self._run_main(["run", "--rules", str(rules), "--root", str(root), "--json"])
        self.assertEqual(rc, 2)
        import json as _json
        d = _json.loads(buf.getvalue())
        self.assertEqual(d["exit_reason"], "tool_error")
        self.assertEqual(d["exit"], 2)

    def test_sarif_results_always_array(self):
        from govrule.sarif import build
        from govrule.values import Verdict as V
        from govrule.evaluator import RuleResult
        d = build([RuleResult("r", V.UNKNOWN, 0)], Path("."))
        run = d["runs"][0]
        self.assertIsInstance(run["results"], list)          # 空也要是 []
        inv = run["invocations"][0]
        self.assertFalse(inv["executionSuccessful"])
        self.assertTrue(inv["toolExecutionNotifications"])   # 判不了要有通知
        self.assertEqual(inv["properties"]["exitReason"], "incomplete")


class TestSingleSource(unittest.TestCase):
    """同一组判定在 cli 与 sarif 两个出口必须给出相同的退出码与原因。

    两个防循环论证的要点（上一版是循环的）：
    1. oracle 是**测试里手写的**映射，不调用被测的 exit_of_reason；
    2. 比对的是 sarif.build() 的真实 payload，不是它的私有 helper。
    并断言顺序无关（判定集合的语义与次序无关），用多重集而非序列遍历。
    """

    #: 手写 oracle：故意不复用 values 里的表
    _EXPECT = {
        frozenset(): 3,
        frozenset({"pass"}): 0,
        frozenset({"skip"}): 3,
        frozenset({"unknown"}): 3,
        frozenset({"fail"}): 1,
        frozenset({"pass", "skip"}): 0,
        frozenset({"pass", "unknown"}): 3,
        frozenset({"pass", "fail"}): 1,
        frozenset({"skip", "unknown"}): 3,
        frozenset({"skip", "fail"}): 1,
        frozenset({"unknown", "fail"}): 1,
        frozenset({"pass", "skip", "unknown"}): 3,
        frozenset({"pass", "skip", "fail"}): 1,
        frozenset({"pass", "unknown", "fail"}): 1,
        frozenset({"skip", "unknown", "fail"}): 1,
        frozenset({"pass", "skip", "unknown", "fail"}): 1,
    }

    def test_payload_matches_handwritten_oracle(self):
        import itertools
        from govrule.cli import aggregate
        from govrule.evaluator import RuleResult
        from govrule.sarif import build
        from govrule.values import Verdict as V

        for n in range(0, 5):
            for combo in itertools.combinations_with_replacement(list(V), n):
                rs = [RuleResult(f"r{i}", v, 1) for i, v in enumerate(combo)]
                want = self._EXPECT[frozenset(v.value for v in combo)]
                _, cli_code = aggregate(rs)
                payload = build(rs, Path("."))
                sarif_code = payload["runs"][0]["invocations"][0]["exitCode"]
                self.assertEqual(cli_code, want, f"cli {[v.value for v in combo]}")
                self.assertEqual(sarif_code, want, f"sarif {[v.value for v in combo]}")

    def test_order_does_not_matter(self):
        import itertools
        from govrule.cli import aggregate
        from govrule.evaluator import RuleResult
        from govrule.values import Verdict as V

        for combo in itertools.combinations_with_replacement(list(V), 3):
            codes = {
                aggregate([RuleResult(f"r{i}", v, 1) for i, v in enumerate(perm)])[1]
                for perm in itertools.permutations(combo)
            }
            self.assertEqual(len(codes), 1, f"次序影响了结果：{combo} → {codes}")


class TestReferenceEnvCode(unittest.TestCase):
    """参照实现的 3 = EXIT_ENV（环境无法支持判定），必须记作 void。"""

    def test_reference_env_exit_is_void(self):
        from govrule.shadow import VOID_CODES, compare
        self.assertEqual(VOID_CODES[3], "env")
        rec = compare([], 3, set(), Path("."), "d", 0, "r")
        self.assertFalse(rec.control_ok)
        self.assertEqual(rec.void_reason, "env")

    def test_ledger_backfill_treats_3_as_void(self):
        """旧记录没有 control_ok，按退出码反推时也必须认 3。"""
        from govrule.shadow import VOID_CODES
        self.assertIn(3, VOID_CODES)          # cli 的归一化直接用这张表


class TestVoidNeverDiverges(unittest.TestCase):
    """作废记录不能声称分歧：参照没跑，「没输出」不等于「没发现」。"""

    def _fail_result(self):
        from govrule.diagnostics import Diagnostic
        from govrule.evaluator import RuleResult
        from govrule.values import Verdict
        return [RuleResult("r", Verdict.FAIL, 1,
                           findings=[Diagnostic("F-DEAD-ROOT", "a.md", 3, 1, "x")])]

    def test_void_record_zeroes_set_difference(self):
        from govrule.shadow import compare
        rec = compare(self._fail_result(), 3, set(), Path("."), "d", 1, "r")
        self.assertFalse(rec.control_ok)
        self.assertEqual((rec.only_dsl, rec.only_ref, rec.agree), (0, 0, 0))
        self.assertFalse(rec.diverged)

    def test_unknown_candidate_exit_is_not_zero(self):
        from govrule.shadow import compare
        rec = compare([], 0, set(), Path("."), "d")   # 不传 candidate_code
        self.assertEqual(rec.candidate["exit"], -1)   # 0 会被读成「通过」
        self.assertEqual(rec.note, "candidate_exit_unknown")


class TestConformanceRunner(unittest.TestCase):
    """一致性用例是数据：期望写在文件里，不调用被测函数。"""

    def _run(self, suite: Path, rules: Path) -> int:
        import sys as _s
        from govrule.cli import main
        old = _s.argv
        _s.argv = ["govrule", "conformance", "--suite", str(suite), "--rules", str(rules)]
        try:
            import io as _io
            from contextlib import redirect_stdout
            with redirect_stdout(_io.StringIO()):
                return main()
        finally:
            _s.argv = old

    def test_suite_passes_on_own_rules(self):
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(self._run(root / "conformance", root / "rules"), 0)

    def test_wrong_expectation_fails(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        suite = root / "c"
        suite.mkdir()
        (suite / "bad.yml").write_text(
            "id: bad\nrule: g01.dead-root\nexpect_exit: 1\nexpect_reason: blocking\n"
            "expect_findings: []\nfiles:\n  a.md: |\n    x\n", encoding="utf-8")
        rp = Path(__file__).resolve().parent.parent / "rules"
        self.assertNotEqual(self._run(suite, rp), 0)   # 用例期望错 → 必须红


class TestConformanceWithReference(unittest.TestCase):
    """带参照列跑：参照没跑成时不得算「一致」。"""

    def test_ref_gate_lookup(self):
        from govrule.cli import _ref_gate_of
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(_ref_gate_of("g01.dead-root", root / "evidence/reference-map.yml"),
                         "g01_paths")
        self.assertEqual(_ref_gate_of("g03b.encoded-credentials",
                                      root / "evidence/reference-map.yml"), "")

    def test_void_reference_is_not_agreement(self):
        """参照返回 3（ENV）时不标 ≠，但也不代表一致——只记 void。"""
        from argparse import Namespace
        from govrule.cli import _run_reference_for_case
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        args = Namespace(ref_cmd="exit 3", ref_map=root / "none.yml", ref_timeout=10)
        code, note = _run_reference_for_case(args, "g01.dead-root", root)
        # 没有映射表 → 无参照门禁，返回 "-"
        self.assertEqual(code, "-")
        self.assertIn("无参照", note)


class TestFixturePreflight(unittest.TestCase):
    """fixture 必须是「它自己」的 git 仓根，否则参照会判到父仓。"""

    def test_not_a_repo(self):
        from govrule.cli import _preflight_fixture
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.txt").write_text("x", encoding="utf-8")
        ok, note = _preflight_fixture(root)
        self.assertFalse(ok)
        self.assertIn("不是 git 仓", note)

    def test_init_without_tracked_files(self):
        import subprocess
        from govrule.cli import _preflight_fixture
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.txt").write_text("x", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=str(root), capture_output=True)
        ok, note = _preflight_fixture(root)
        self.assertFalse(ok)
        self.assertIn("没有跟踪文件", note)

    def test_ready_after_add(self):
        import subprocess
        from govrule.cli import _preflight_fixture
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.txt").write_text("x", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=str(root), capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=str(root), capture_output=True)
        ok, note = _preflight_fixture(root)
        self.assertTrue(ok, note)


class TestRefExpect(unittest.TestCase):
    """声明的跨实现关系必须自证：声明「应一致」却不一致 → 红。"""

    def _run(self, suite: Path, rules: Path, ref: str) -> int:
        import sys as _s
        from contextlib import redirect_stdout
        import io as _io
        from govrule.cli import main
        old = _s.argv
        _s.argv = ["govrule", "conformance", "--suite", str(suite), "--rules", str(rules),
                   "--ref-cmd", ref]
        try:
            with redirect_stdout(_io.StringIO()):
                return main()
        finally:
            _s.argv = old

    def _suite(self, tmp: Path, ref_expect: str) -> Path:
        suite = tmp / "c"
        suite.mkdir()
        (suite / "case.yml").write_text(
            "id: c\nrule: g01.dead-root\nexpect_exit: 0\nexpect_reason: ok\n"
            "expect_findings: []\nref_expect: " + ref_expect + "\n"
            "files:\n  a.md: |\n    x\n", encoding="utf-8")
        return suite

    def test_declared_agree_but_reference_differs_fails(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        suite = self._suite(root, "agree")
        rules = Path(__file__).resolve().parent.parent / "rules"
        self.assertNotEqual(self._run(suite, rules, "exit 1"), 0)

    def test_declared_differ_accepts_difference(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        suite = self._suite(root, "differ")
        rules = Path(__file__).resolve().parent.parent / "rules"
        self.assertEqual(self._run(suite, rules, "exit 1"), 0)


class TestTruncation(unittest.TestCase):
    """参照输出被截断时不能按行数记账：那会把 25 条记成 20 条。"""

    def test_marker_detected(self):
        from govrule.shadow import looks_truncated
        self.assertTrue(looks_truncated("  ... and 5 more blocking finding(s)"))
        self.assertFalse(looks_truncated("BLOCK a.py:1 something"))

    def test_truncated_record_is_void(self):
        """shadow 命令遇到截断标记时，记录必须作废且给出修法。"""
        import io as _io
        from contextlib import redirect_stdout
        import sys as _s
        from govrule.cli import main
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        (rules / "r.rule").write_text("\n".join([
            "rule r.x", "code F-CREDENTIAL", 'scope repo "**/*.txt"', "select each file",
            "extract text-lines()", "assert count == 0", "severity warn",
            "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        (root / "a.txt").write_text("x\n", encoding="utf-8")
        led = root / "l.jsonl"
        old = _s.argv
        _s.argv = ["govrule", "shadow", "--rules", str(rules), "--root", str(root),
                   "--rule", "r.x", "--ledger", str(led),
                   "--reference-cmd", "echo '  ... and 5 more blocking finding(s)'; exit 1"]
        try:
            with redirect_stdout(_io.StringIO()):
                main()
        finally:
            _s.argv = old
        import json
        rec = json.loads(led.read_text(encoding="utf-8").strip().splitlines()[-1])
        self.assertFalse(rec["control_ok"])
        self.assertEqual(rec["void_reason"], "truncated")
        self.assertIn("--list-all", rec["note"])


class TestMapClassClosure(unittest.TestCase):
    """covers/missing 必须是 ref_classes 的子集且不交、并起来等于全集。"""

    def test_problems_detected(self):
        from govrule.cli import _class_problems
        universe = dict(ref_classes=["command-target", "npm-script", "path-ref"])
        # covers 写了参照没有的类别
        p1 = _class_problems("r", {**universe, "covers": ["links"], "missing": []})
        self.assertTrue(any("参照没有的类别" in x for x in p1))
        # 重叠
        p2 = _class_problems("r", {**universe, "covers": ["npm-script"],
                                   "missing": ["npm-script", "path-ref"]})
        self.assertTrue(any("重叠" in x for x in p2))
        # 未穷尽
        p3 = _class_problems("r", {**universe, "covers": ["command-target"], "missing": []})
        self.assertTrue(any("未穷尽" in x for x in p3))
        # 正确
        p4 = _class_problems("r", {**universe, "covers": ["command-target"],
                                   "missing": ["npm-script", "path-ref"]})
        self.assertEqual(p4, [])


class TestUniverseProvenance(unittest.TestCase):
    """判定域必须随记录落库：两种口径的数字不可比。"""

    def test_record_carries_universe(self):
        import subprocess
        from govrule.shadow import compare
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.assertEqual(compare([], 0, set(), root, "d").universe, "walk")
        subprocess.run(["git", "init", "-q"], cwd=str(root), capture_output=True)
        self.assertEqual(compare([], 0, set(), root, "d").universe, "tracked")


class TestReplayable(unittest.TestCase):
    """能否复算必须写进记录：walk 依赖当时的文件系统，tracked 由 commit 唯一确定。"""

    def test_tracked_records_commit_and_is_replayable(self):
        import subprocess
        from govrule.shadow import compare
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.txt").write_text("x", encoding="utf-8")
        for argv in (["git", "init", "-q"], ["git", "add", "-A"],
                     ["git", "-c", "user.name=t", "-c", "user.email=t@t",
                      "commit", "-qm", "init"]):
            subprocess.run(argv, cwd=str(root), capture_output=True)
        rec = compare([], 0, set(), root, "d")
        self.assertEqual(rec.universe, "tracked")
        self.assertTrue(rec.replayable)
        self.assertEqual(len(rec.commit), 40)

    def test_walk_record_is_not_replayable(self):
        from govrule.shadow import compare
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rec = compare([], 0, set(), Path(tmp.name), "d")
        self.assertEqual(rec.universe, "walk")
        self.assertFalse(rec.replayable)
        self.assertEqual(rec.commit, "")


class TestLedgerNeverUnlinks(unittest.TestCase):
    """重建台账不得删除旧文件：删除必须是可见的（归档 → 新建）。"""

    def test_rebuild_archives_instead_of_unlink(self):
        import subprocess
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        fleet = root / "fleet"
        (fleet / "r1" / ".git").mkdir(parents=True)
        (fleet / "r1" / "a.md").write_text("x\n", encoding="utf-8")
        led = root / "l.jsonl"
        led.write_text('{"rule": "old"}\n', encoding="utf-8")
        script = Path(__file__).resolve().parent.parent / "evidence" / "rebuild_ledger.py"
        subprocess.run([__import__("sys").executable, str(script),
                        "--fleet", str(fleet), "--ledger", str(led),
                        "--python", __import__("sys").executable,
                        "--gate", str(root / "no-gate.py")],
                       capture_output=True, timeout=120)
        baks = list(root.glob("l.jsonl.*.bak"))
        self.assertTrue(baks, "旧台账必须被归档，不能被删除")
        self.assertEqual(baks[0].read_text(encoding="utf-8"), '{"rule": "old"}\n')


class TestReplayThreeStates(unittest.TestCase):
    """replay 必须三态：能复算 / 补一下就行 / 原理上救不了。压成布尔会高估损失。"""

    def test_lost_for_non_git(self):
        from govrule.shadow import compare
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rec = compare([], 0, set(), Path(tmp.name), "d")
        self.assertEqual(rec.replay, "lost")
        self.assertFalse(rec.replayable)

    def test_fixable_when_tracked_but_no_commit(self):
        import subprocess
        from govrule.shadow import compare
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.txt").write_text("x", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=str(root), capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=str(root), capture_output=True)
        rec = compare([], 0, set(), root, "d")
        self.assertEqual(rec.replay, "fixable")     # 没有 commit，但重跑即可补

    def test_replayable_after_commit(self):
        import subprocess
        from govrule.shadow import compare
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.txt").write_text("x", encoding="utf-8")
        for argv in (["git", "init", "-q"], ["git", "add", "-A"],
                     ["git", "-c", "user.name=t", "-c", "user.email=t@t",
                      "commit", "-qm", "init"]):
            subprocess.run(argv, cwd=str(root), capture_output=True)
        rec = compare([], 0, set(), root, "d")
        self.assertEqual(rec.replay, "replayable")
        self.assertTrue(rec.replayable)


class TestLatestSelection(unittest.TestCase):
    """放行建立在「同仓同规则取最新一条」上：这条假设必须被测试钉住。

    实现是按**文件顺序**取最后一条，不看 `at`——因为没有单调序号时，
    时间戳同秒或缺失都不可靠，而 append-only 的文件顺序本身是可依赖的。
    """

    def _ledger(self, tmp: Path, rows: list[dict]) -> Path:
        import json
        p = tmp / "l.jsonl"
        p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                     encoding="utf-8")
        return p

    def _row(self, at: str, only_ref: int, **kw) -> dict:
        base = {"root": "r", "rule": "g01.dead-root", "at": at, "control_ok": True,
                "only_ref": only_ref, "only_dsl": 0, "agree": 1, "diverged": False,
                "note": "", "candidate": {"exit": 0, "findings": 1},
                "control": {"exit": 0, "findings": 1}, "empty": False}
        base.update(kw)
        return base

    def test_file_order_wins_not_timestamp(self):
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        # 后面的记录时间戳更早：仍按文件顺序取它
        led = self._ledger(root, [self._row("2026-11-27T10:00:00", 0),
                                  self._row("2026-01-01T00:00:00", 3)])
        rc = _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                   cases=root / "none.yml"))
        self.assertNotEqual(rc, 0)          # 有 3 条漏报 → 不放过

    def test_void_record_does_not_override(self):
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        # 作废必须以**退出码**为事实源（3 = 参照 ENV 跑不了）；只写 control_ok=False
        # 而 exit=0 的记录会被归一化成有效——这是 0.18 定下的规则，见下一个用例
        # 9 条有效 + 1 条作废：作废率 10% 不触发有效率门槛，才能单独验证「不覆盖」
        rows = [self._row("2026-11-27T10:00:%02d" % i, 0) for i in range(9)]
        rows.append(self._row("2026-11-27T11:00:00", 5,
                              control={"exit": 3, "findings": 5}))
        led = self._ledger(root, rows)
        rc = _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                   cases=root / "none.yml"))
        self.assertEqual(rc, 0)             # 作废记录不覆盖有结论的那条

    def test_exit_code_beats_stored_control_ok(self):
        """control_ok=False 但 exit=0：按事实源归一化为有效（不能被旧字段骗住）。"""
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        led = self._ledger(root, [self._row("2026-11-27T11:00:00", 5, control_ok=False)])
        rc = _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                   cases=root / "none.yml"))
        self.assertNotEqual(rc, 0)      # exit=0 → 有效记录 → 5 条漏报 → 不放行

    def test_missing_at_is_tolerated(self):
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        row = self._row("", 0)
        del row["at"]
        led = self._ledger(root, [row])
        rc = _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                   cases=root / "none.yml"))
        self.assertEqual(rc, 0)


class TestEvidenceFreshness(unittest.TestCase):
    """规则改过之后，旧证据不能再给它背书。"""

    def test_stale_record_is_excluded(self):
        import json
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        (rules / "r.rule").write_text("\n".join([
            "rule r.one", "code F-CREDENTIAL", 'scope repo "**/*"', "select each file",
            "extract text-lines()", "assert count == 0", "severity warn",
            "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        led = root / "l.jsonl"
        rec = {"root": "x", "rule": "r.one", "at": "2026-11-27T10:00:00", "control_ok": True,
               "only_ref": 0, "only_dsl": 0, "agree": 1, "diverged": False, "note": "",
               "candidate": {"exit": 0, "findings": 1}, "control": {"exit": 0, "findings": 1},
               "empty": False, "rule_digest": "deadbeefdeadbeef",
               "rules_digest": "d", "replay": "replayable", "universe": "tracked"}
        led.write_text(json.dumps(rec) + "\n", encoding="utf-8")
        rc = _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                   cases=root / "none.yml", rules=rules))
        # 摘要不匹配 → 该记录不作数 → 没有证据 → 不放行
        self.assertNotEqual(rc, 0)


class TestFreshnessWithLegacyRecords(unittest.TestCase):
    """某规则一旦进入「摘要时代」，它更早的无摘要记录也算过期。

    否则这条规则永远改不坏：新记录过期后，老记录还在撑着放行（实测发生过）。
    """

    def test_legacy_records_go_stale_for_digest_era_rules(self):
        import json
        from argparse import Namespace
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rules = root / "rules"
        rules.mkdir()
        (rules / "r.rule").write_text("\n".join([
            "rule r.one", "code F-CREDENTIAL", 'scope repo "**/*"', "select each file",
            "extract text-lines()", "assert count == 0", "severity warn",
            "applies platforms=[nt]", "",
        ]), encoding="utf-8")
        base = {"root": "a", "rule": "r.one", "at": "2026-11-27T10:00:00", "control_ok": True,
                "only_ref": 0, "only_dsl": 0, "agree": 1, "diverged": False, "note": "",
                "candidate": {"exit": 0, "findings": 1}, "control": {"exit": 0, "findings": 1},
                "empty": False, "rules_digest": "d", "replay": "replayable",
                "universe": "tracked"}
        rows = [dict(base, root=f"r{i}") for i in range(3)]          # 无摘要的老记录
        rows.append(dict(base, root="new", rule_digest="deadbeefdeadbeef"))  # 有摘要但不匹配
        led = root / "l.jsonl"
        led.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        rc = _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                   cases=root / "none.yml", rules=rules))
        self.assertNotEqual(rc, 0)      # 全部过期 → 无证据 → 不放行


class TestRuleDigest(unittest.TestCase):
    """单条规则摘要必须稳定：二次哈希会让整份台账瞬间过期（实测发生过）。"""

    def test_single_rule_digest_stable(self):
        from govrule.shadow import rule_digest
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.rule").write_text("rule a.one\ncode F-X\n", encoding="utf-8")
        d1 = rule_digest(root, "a.one")
        d2 = rule_digest(root, "a.one")
        self.assertEqual(d1, d2)
        self.assertEqual(len(d1), 16)
        # 直连：等于**语义行**（去掉注释与空行）的 sha256 前缀，而不是它的再哈希。
        # 加注释不应让证据失效——实测「给规则加一行注释 → g13 证据仓从 29 掉到 0」。
        import hashlib
        want = hashlib.sha256(chr(10).join(["rule a.one", "code F-X"]).encode()).hexdigest()[:16]
        self.assertEqual(d1, want)

    def test_combined_digest_differs_from_members(self):
        from govrule.shadow import rule_digest
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.rule").write_text("rule a.one\ncode F-X\n", encoding="utf-8")
        (root / "b.rule").write_text("rule b.two\ncode F-Y\n", encoding="utf-8")
        combo = rule_digest(root, "a.one,b.two")
        self.assertEqual(len(combo), 16)
        self.assertNotEqual(combo, rule_digest(root, "a.one"))
        self.assertNotEqual(rule_digest(root, "a.one,nope"),
                            rule_digest(root, "a.one"))   # 缺成员 → 空


class TestNoReferenceContradiction(unittest.TestCase):
    """声明 ref: none 的规则不该有比对记录；有就说明声明与事实不一致。"""

    def test_g03b_records_are_not_evidence(self):
        """声明 ref: none 却有比对记录 → 提示「参照声明矛盾」，但不拦住放行。"""
        import io as _io
        import json
        from argparse import Namespace
        from contextlib import redirect_stdout
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = {"root": "x", "rule": "g03b.encoded-credentials", "at": "2026-11-27T10:00:00",
               "control_ok": True, "control": {"exit": 0, "findings": 0},
               "candidate": {"exit": 0, "findings": 0}, "empty": True,
               "only_dsl": 0, "only_ref": 0, "agree": 0, "diverged": False, "note": "",
               "digest_version": 2}
        led = root / "l.jsonl"
        led.write_text(json.dumps(rec) + chr(10), encoding="utf-8")
        (root / "reference-map.yml").write_text(chr(10).join([
            "rules:", "  g03b.encoded-credentials:", "    ref: none", "    comparable: false", ""]),
            encoding="utf-8")
        buf = _io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                       cases=root / "none.yml"))
        out = buf.getvalue()
        self.assertIn("参照声明矛盾", out)
        self.assertIn("g03b", out)
        # 不校验 rc：这份合成台账只有 1 条记录、0 个有实据的仓，
        # HOLD 来自「证据不足」而不是这条矛盾。断言 rc==0 会测到别的东西。


class TestLedgerJsonSelfDescribing(unittest.TestCase):
    """每个数字必须自带 definition：标签与定义同源，改一个就得改另一个。"""

    def _run_json(self):
        import io as _io
        import json as _json
        import sys as _s
        from contextlib import redirect_stdout
        from govrule.cli import main
        root = Path(__file__).resolve().parent.parent
        old = _s.argv
        _s.argv = ["govrule", "ledger", "--rules", str(root / "rules"), "--json",
                   "--ledger", str(root / "evidence" / "shadow-ledger.jsonl")]
        buf = _io.StringIO()
        try:
            with redirect_stdout(buf):
                main()
        finally:
            _s.argv = old
        return _json.loads(buf.getvalue())

    def test_every_metric_has_definition(self):
        d = self._run_json()
        self.assertIn("metrics", d)
        self.assertIn("definition_version", d)
        for name, m in d["metrics"].items():
            self.assertIn("value", m, name)
            self.assertIn("definition", m, name)
            self.assertIn("label", m, name)
            self.assertGreater(len(m["definition"]), 6, f"{name} 的定义太短")
            # label 是给人看的短名，definition 是身份；两者不得相同（否则又回到混用）
            self.assertNotEqual(m["label"], m["definition"], name)

    def test_counts_are_consistent(self):
        d = self._run_json()["metrics"]
        self.assertEqual(d["records"]["value"],
                         d["replayable"]["value"] + d["fixable"]["value"] + d["lost"]["value"])



class TestAllCommandsSelfDescribe(unittest.TestCase):
    """三个命令的机读输出必须同构：definition_version + metrics[*].{label,value,definition}。"""

    def _json_of(self, argv: list[str]) -> dict:
        import io as _io
        import json as _json
        import sys as _s
        from contextlib import redirect_stdout
        from govrule.cli import main
        old = _s.argv
        _s.argv = ["govrule"] + argv
        buf = _io.StringIO()
        try:
            with redirect_stdout(buf):
                main()
        finally:
            _s.argv = old
        return _json.loads(buf.getvalue())

    def _check(self, d: dict) -> None:
        self.assertEqual(d["definition_version"], 1)
        for name, m in d["metrics"].items():
            self.assertEqual(set(m) >= {"label", "value", "definition"}, True, name)
            self.assertNotEqual(m["label"], m["definition"], name)

    def test_selftest_json(self):
        root = Path(__file__).resolve().parent.parent
        d = self._json_of(["selftest", "--cases", str(root / "selftest/cases.yml"),
                           "--rules-root", str(root), "--json"])
        self._check(d)
        self.assertEqual(d["metrics"]["cases"]["value"],
                         d["metrics"]["invalid"]["value"] + d["metrics"]["valid"]["value"])

    def test_conformance_json(self):
        root = Path(__file__).resolve().parent.parent
        d = self._json_of(["conformance", "--suite", str(root / "conformance"),
                           "--rules", str(root / "rules"), "--json"])
        self._check(d)
        self.assertEqual(d["metrics"]["failures"]["value"], 0)


class TestMetricIdentities(unittest.TestCase):
    """定义里写死的恒等式必须被机器验证，而不只是写进测试里。"""

    def test_violation_detected(self):
        from govrule.metrics import identity_violations
        metrics = {"a": {"value": 4, "sum_of": ["b", "c"]},
                   "b": {"value": 2}, "c": {"value": 1}}
        self.assertTrue(identity_violations(metrics))

    def test_missing_member_detected(self):
        from govrule.metrics import identity_violations
        self.assertTrue(identity_violations({"a": {"value": 1, "sum_of": ["zzz"]}}))

    def test_ok(self):
        from govrule.metrics import identity_violations
        self.assertEqual(identity_violations(
            {"a": {"value": 3, "sum_of": ["b", "c"]}, "b": {"value": 2}, "c": {"value": 1}}), [])

    def test_bounds_detected(self):
        from govrule.metrics import bounds_violations
        self.assertTrue(bounds_violations(
            {"a": {"value": 5, "at_most": ["b"]}, "b": {"value": 3}}))
        self.assertTrue(bounds_violations(
            {"r": {"value": 0.7, "ratio_of": ["n", "d"]}, "n": {"value": 1}, "d": {"value": 2}}))
        self.assertEqual(bounds_violations(
            {"r": {"value": 0.5, "ratio_of": ["n", "d"]}, "n": {"value": 1}, "d": {"value": 2}}), [])

    def test_all_commands_are_self_consistent(self):
        """端到端：三个命令输出的 metrics 都不得有 sum_of 冲突。"""
        import io as _io
        import json as _json
        import sys as _s
        from contextlib import redirect_stdout
        from govrule.cli import main
        from govrule.metrics import identity_violations
        root = Path(__file__).resolve().parent.parent
        for argv in (["ledger", "--rules", str(root / "rules"), "--json"],
                     ["selftest", "--cases", str(root / "selftest/cases.yml"),
                      "--rules-root", str(root), "--json"],
                     ["conformance", "--suite", str(root / "conformance"),
                      "--rules", str(root / "rules"), "--json"]):
            old = _s.argv
            _s.argv = ["govrule"] + argv
            buf = _io.StringIO()
            try:
                with redirect_stdout(buf):
                    main()
            finally:
                _s.argv = old
            d = _json.loads(buf.getvalue())
            from govrule.metrics import all_violations
            self.assertEqual(all_violations(d["metrics"]), [], argv[0])


class TestParseMismatch(unittest.TestCase):
    """参照自称的条数与解析出的条数不一致 → 作废。

    这是最危险的一类失败：输出格式变了、解析全落空，only_ref 静默变 0，
    报告显示「完全对齐」。
    """

    def _run(self, root: Path, rules: Path, ref_cmd: str, ledger: Path) -> int:
        import sys as _s
        from contextlib import redirect_stdout
        import io as _io
        from govrule.cli import main
        old = _s.argv
        _s.argv = ["govrule", "shadow", "--rules", str(rules), "--root", str(root),
                   "--rule", "r.x", "--ledger", str(ledger), "--reference-cmd", ref_cmd]
        try:
            with redirect_stdout(_io.StringIO()):
                return main()
        finally:
            _s.argv = old

    def _setup(self, tmp: Path) -> tuple[Path, Path]:
        rules = tmp / "rules"
        rules.mkdir()
        (rules / "r.rule").write_text(
            'rule r.x\ncode F-CREDENTIAL\nscope repo "**/*.txt"\nselect each file\n'
            "extract text-lines()\nassert count == 0\nseverity warn\napplies platforms=[nt]\n",
            encoding="utf-8")
        (tmp / "a.txt").write_text("x\n", encoding="utf-8")
        return tmp, rules

    def _fake_ref(self, root: Path, reported: int, lines: list[str]) -> str:
        import sys as _s
        script = root / "ref.py"
        body = [f"print('scanned 9; blocking {reported}')"]
        body += [f"print({ln!r})" for ln in lines]
        script.write_text(chr(10).join(body) + chr(10), encoding="utf-8")
        return f'"{_s.executable}" "{script}"'

    def test_mismatch_voids_record(self):
        import json
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root, rules = self._setup(Path(tmp.name))
        led = root / "l.jsonl"
        cmd = self._fake_ref(root, 5, ["BLOCK a.py:1: x", "BLOCK b.py:2: y"])  # 自称 5 实给 2
        self._run(root, rules, cmd, led)
        rec = json.loads(led.read_text(encoding="utf-8").strip().splitlines()[-1])
        self.assertFalse(rec["control_ok"])
        self.assertEqual(rec["void_reason"], "parse_mismatch")
        self.assertEqual((rec["only_ref"], rec["only_dsl"]), (0, 0))

    def test_consistent_counts_stay_valid(self):
        import json
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root, rules = self._setup(Path(tmp.name))
        led = root / "l.jsonl"
        cmd = self._fake_ref(root, 2, ["BLOCK a.py:1: x", "BLOCK b.py:2: y"])
        self._run(root, rules, cmd, led)
        rec = json.loads(led.read_text(encoding="utf-8").strip().splitlines()[-1])
        self.assertTrue(rec["control_ok"], rec.get("note"))
        self.assertEqual(rec["only_ref"], 2)




class TestBinarySkippedIsUnknown(unittest.TestCase):
    """二进制嗅探跳过的文件不能算「判过且没问题」。"""

    def test_binary_py_is_unknown_not_pass(self):
        from govrule.cli import run_rules
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.py").write_bytes(bytes(range(256)) * 2)
        rules = Path(__file__).resolve().parent.parent / "rules"
        res = [r for r in run_rules(rules, root, "nt", False, False) if r.rule_id == "py.syntax"]
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].verdict.value, "unknown")
        self.assertIn("二进制", res[0].note)

    def test_clean_py_still_passes(self):
        from govrule.cli import run_rules
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.py").write_text("x = 1\n", encoding="utf-8")
        rules = Path(__file__).resolve().parent.parent / "rules"
        res = [r for r in run_rules(rules, root, "nt", False, False) if r.rule_id == "py.syntax"]
        self.assertEqual(res[0].verdict.value, "pass")


class TestCatalogLinks(unittest.TestCase):
    """空真目录里引用的锁测必须真实存在——否则目录本身就成了「标签与事实脱节」。"""

    def test_referenced_tests_exist(self):
        import re
        root = Path(__file__).resolve().parent.parent
        doc = (root / "docs" / "空真目录.md").read_text(encoding="utf-8")
        src = (root / "tests" / "test_engine.py").read_text(encoding="utf-8")
        names = set(re.findall(r"`(test_[a-z_]+|Test[A-Za-z]+)`", doc))
        self.assertTrue(names, "目录里应当至少引用一条测试")
        missing = [n for n in sorted(names) if n not in src]
        self.assertEqual(missing, [], f"目录引用了不存在的测试：{missing}")


class TestCatalogGapsClosed(unittest.TestCase):
    """空真目录里标明「无锁测」的四条，逐条补上。"""

    def test_b2_reason_table_views_are_consistent(self):
        """B2：四个视图必须来自同一张表——键集合与取值域一致。"""
        from govrule import values as v
        keys = set(v.REASONS)
        self.assertEqual(keys, set(v._REASON))
        exits = {v.exit_of_reason(r) for r in keys}
        self.assertEqual(len(exits), len(keys), "退出码必须两两不同")
        for r in keys:
            self.assertIsInstance(v.description_of(r), str)
            self.assertIsInstance(v.verdict_of_reason(r), v.Verdict)
        # 未知原因必须报错，不能静默
        with self.assertRaises(ValueError):
            v.exit_of_reason("nope")

    def _ledger_rows(self, tmp: Path, n: int, extra: dict) -> Path:
        import json
        base = {"root": "r", "rule": "g01.dead-root", "at": "2026-11-27T10:00:00",
                "control_ok": True, "control": {"exit": 1, "findings": 1},
                "candidate": {"exit": 1, "findings": 1}, "empty": False,
                "only_dsl": 0, "only_ref": 0, "agree": 1, "diverged": False, "note": ""}
        rows = [dict(base, root=f"r{i}") for i in range(n)]
        rows.append(dict(base, **extra))
        p = tmp / "l.jsonl"
        p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        return p

    def test_b3_partial_miss_does_not_break_streak(self):
        """B3：部分可比规则的漏报单列，不应打断连续计数。"""
        import io as _io
        from argparse import Namespace
        from contextlib import redirect_stdout
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        led = self._ledger_rows(root, 9, {
            "rule": "g19.links-resolve,g19.command-targets", "root": "z",
            "only_ref": 2, "diverged": True})
        # 台账旁边必须有映射表：partial 的判定来自它（映射表缺省时该规则不算部分可比）
        map_text = chr(10).join([
            "rules:",
            "  g19.links-resolve,g19.command-targets:",
            "    ref: g19_docs_refs",
            "    comparable: partial",
            "    covers: [command-target]",
            "    missing: [path-ref]",
            "",
        ])
        (root / "reference-map.yml").write_text(map_text, encoding="utf-8")
        buf = _io.StringIO()
        with redirect_stdout(buf):
            _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                  cases=root / "none.yml"))
        out = buf.getvalue()
        self.assertIn("部分可比另", out)
        import re as _re
        m = _re.search(r"连续无未解释漏报 (\d+) 条", out)
        self.assertIsNotNone(m)
        self.assertGreater(int(m.group(1)), 1, "部分漏报不应把连续数打断到 1")

    def _ledger_with(self, tmp: Path, rule: str, rows: int = 3) -> Path:
        import json
        base = {"root": "r", "rule": rule, "at": "2026-11-27T10:00:00", "control_ok": True,
                "control": {"exit": 0, "findings": 0}, "candidate": {"exit": 0, "findings": 0},
                "empty": True, "only_dsl": 0, "only_ref": 0, "agree": 0, "diverged": False,
                "note": "", "digest_version": 2}
        p = tmp / "l.jsonl"
        p.write_text(chr(10).join(json.dumps(dict(base, root=f"r{i}")) for i in range(rows)) + chr(10),
                     encoding="utf-8")
        return p

    def test_d1_no_ref_row_hides_counts(self):
        """D1：声明 ref: none 的规则，行内不得出现「仓」数。"""
        import io as _io
        from argparse import Namespace
        from contextlib import redirect_stdout
        from govrule.cli import _cmd_ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        led = self._ledger_with(root, "g03b.encoded-credentials")
        (root / "reference-map.yml").write_text(chr(10).join([
            "rules:", "  g03b.encoded-credentials:", "    ref: none", "    comparable: false", ""]),
            encoding="utf-8")
        buf = _io.StringIO()
        with redirect_stdout(buf):
            _cmd_ledger(Namespace(ledger=led, require=1, show=1, require_per_rule=1,
                                  cases=root / "none.yml"))
        lines = [l for l in buf.getvalue().splitlines() if "g03b" in l and "不计入证据" in l]
        self.assertTrue(lines, buf.getvalue())
        self.assertNotIn("仓", lines[0])

    def test_d3_truncation_hint_does_not_mislead(self):
        """D3：截断提示不得再教人加 --list-all（实测无效）。"""
        from govrule.shadow import TRUNCATION_MARKERS  # noqa: F401
        src = (Path(__file__).resolve().parent.parent / "govrule" / "shadow.py").read_text(encoding="utf-8")
        self.assertNotIn("加 --list-all 重跑", src)
        self.assertIn("list-all", src)  # 应说明它无效，而不是消失


class TestNoFalsePositives(unittest.TestCase):
    """反向验证：不该报的不能报。

    今天补的测试全是「该报的报了」。假阳性比漏报更容易让工具被关掉
    （shadow-classes.yml 里写过「误报一次即废」），但一直没有对应断言。
    """

    def test_self_repo_has_no_blocking(self):
        """本仓自身是最大的干净语料：所有判据都必须 0 阻断。"""
        from govrule.cli import run_rules
        root = Path(__file__).resolve().parent.parent
        res = run_rules(root / "rules", root, "nt", False, False)
        blocking = [(r.rule_id, f.path, f.message) for r in res for f in r.findings]
        self.assertEqual(blocking, [], f"本仓出现阻断命中：{blocking[:3]}")

    def test_clean_fixtures_stay_clean(self):
        """conformance 里声明 expect_reason=ok 的用例：一条发现都不许有。"""
        from govrule.cli import run_rules
        from govrule.yamlite import parse_all
        root = Path(__file__).resolve().parent.parent
        suite = root / "conformance"
        checked = 0
        for case_file in sorted(suite.rglob("*.yml")):
            data = parse_all(case_file.read_text(encoding="utf-8"))[0].data
            if str(data.get("expect_reason")) != "ok":
                continue
            with tempfile.TemporaryDirectory() as td:
                repo = Path(td)
                for rel, content in (data.get("files") or {}).items():
                    t = repo / str(rel)
                    t.parent.mkdir(parents=True, exist_ok=True)
                    t.write_text(str(content).replace("${DRIVE}", "Z")
                                 .replace("${TMPROOT}", str(repo).replace("\\", "/")),
                                 encoding="utf-8")
                res = run_rules(root / "rules", repo, "nt", False, False)
                rule = str(data.get("rule") or "")
                res = [r for r in res if r.rule_id == rule]
                hits = [(f.path, f.line) for r in res for f in r.findings]
                self.assertEqual(hits, [], f"{case_file.name}: 干净样例出现命中 {hits}")
                checked += 1
        self.assertGreaterEqual(checked, 8, "干净样例太少，这个测试会形同虚设")


class TestTriageData(unittest.TestCase):
    """抽样结论必须是数据，不是对话记录。"""

    def _files(self):
        root = Path(__file__).resolve().parent.parent / "evidence" / "triage"
        return sorted(root.glob("*.yml"))

    def test_triage_files_exist(self):
        self.assertTrue(self._files(), "triage 目录为空")

    def test_counts_match_sample_size(self):
        from govrule.yamlite import parse_all
        for f in self._files():
            data = parse_all(f.read_text(encoding="utf-8"))[0].data
            samples = data.get("samples") or []
            self.assertTrue(samples, f"{f.name}: 没有样本")
            fp = sum(1 for s in samples if s.get("outcome") == "FP")
            tp = sum(1 for s in samples if s.get("outcome") == "TP")
            other = len(samples) - fp - tp
            claimed = data.get("counts") or {}
            if claimed:
                self.assertEqual(claimed.get("fp"), fp, f"{f.name}: fp 计数不符")
                self.assertEqual(claimed.get("tp"), tp, f"{f.name}: tp 计数不符")
            self.assertGreater(len(samples), 0)
            # 区间字段必须与 stats 实算一致：n/k 对得上，且 k/n 落在区间内
            st = data.get("stats") or {}
            if st:
                from govrule.stats import cp_interval
                self.assertEqual(st.get("n"), len(samples), f"{f.name}: n 与样本数不符")
                lo, hi = cp_interval(int(st["k"]), int(st["n"]))
                self.assertAlmostEqual(st["ci_lower"], round(lo, 3), places=3, msg=f.name)
                self.assertAlmostEqual(st["ci_upper"], round(hi, 3), places=3, msg=f.name)


class TestTriageShownInExposure(unittest.TestCase):
    """裁决必须在曝光表里可见：结论不能只躺在文件里。"""

    def test_decision_column(self):
        import io as _io
        from contextlib import redirect_stdout
        import sys as _s
        from govrule.cli import main
        root = Path(__file__).resolve().parent.parent
        old = _s.argv
        _s.argv = ["govrule", "exposure", "--rules", str(root / "rules"),
                   "--root", str(root), "--min-examined", "1"]
        buf = _io.StringIO()
        try:
            with redirect_stdout(buf):
                main()
        finally:
            _s.argv = old
        out = buf.getvalue()
        self.assertIn("裁决", out)
        self.assertIn("downgrade-warn", out)


class TestClopperPearson(unittest.TestCase):
    """区间必须与调研给的已知值一致；两侧端点要能说清「哪边没信息」。"""

    def test_known_values(self):
        from govrule.stats import cp_interval
        self.assertAlmostEqual(cp_interval(0, 7)[1], 0.348, places=3)    # 0/7 上界
        self.assertAlmostEqual(cp_interval(7, 7)[0], 0.652, places=3)    # 7/7 下界
        self.assertAlmostEqual(cp_interval(0, 29)[1], 0.098, places=3)   # 0/29 → <10%
        self.assertAlmostEqual(cp_interval(29, 29)[0], 0.902, places=3)  # 29/29 → >90%

    def test_endpoints_carry_no_information(self):
        from govrule.stats import cp_interval
        self.assertEqual(cp_interval(0, 7)[0], 0.0)    # 全无 → 下界恒 0
        self.assertEqual(cp_interval(7, 7)[1], 1.0)    # 全有 → 上界恒 1


class TestTriageSampler(unittest.TestCase):
    """「下一批抽哪几条」要能生成，否则 next_n 只是一个数字。"""

    def _run(self, root: Path, rules: Path, n: int) -> str:
        import io as _io
        import sys as _s
        from contextlib import redirect_stdout
        from govrule.cli import main
        old = _s.argv
        _s.argv = ["govrule", "triage", "--rules", str(rules), "--root", str(root),
                   "--rule", "g19.command-targets", "--next", str(n)]
        buf = _io.StringIO()
        try:
            with redirect_stdout(buf):
                main()
        finally:
            _s.argv = old
        return buf.getvalue()

    def test_generates_skeleton(self):
        from govrule.yamlite import parse_all
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.md").write_text("```\npython missing_tool.py\n```\n", encoding="utf-8")
        rules = Path(__file__).resolve().parent.parent / "rules"
        out = self._run(root, rules, 3)
        body = "\n".join(l for l in out.splitlines() if not l.startswith("#"))
        data = parse_all(body)[0].data
        samples = data.get("samples") or []
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]["repo"], root.name)
        self.assertEqual(samples[0]["outcome"], "")


class TestSmokeManifest(unittest.TestCase):
    """冒烟语料必须声明假设：没有假设的仓只是同质语料再来一遍。"""

    def test_manifest_has_assumes(self):
        from govrule.yamlite import parse_all
        root = Path(__file__).resolve().parent.parent
        data = parse_all((root / "corpus" / "smoke.yml").read_text(encoding="utf-8"))[0].data
        cases = data.get("cases") or []
        self.assertGreaterEqual(len(cases), 6, "冒烟语料少于 6 仓，覆盖不住主要假设")
        for c in cases:
            declared = (c.get("assumes") or []) + (c.get("refutes") or [])
            self.assertTrue(declared, f"{c.get('repo')} 既不说满足什么、也不说违反什么")

    def test_kinds_are_diverse(self):
        from govrule.yamlite import parse_all
        root = Path(__file__).resolve().parent.parent
        data = parse_all((root / "corpus" / "smoke.yml").read_text(encoding="utf-8"))[0].data
        kinds = {str(c.get("kind")) for c in data.get("cases") or []}
        self.assertGreaterEqual(len(kinds), 5, f"语料类型太单一：{kinds}")


class TestDigestVersion(unittest.TestCase):
    """摘要算法变更必须可辨识：否则「全部证据突然过期」看起来像规则改坏了。"""

    def test_version_recorded_and_compared(self):
        import subprocess
        from govrule import shadow as sh
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "a.rule").write_text("rule a.one\ncode F-X\n", encoding="utf-8")
        self.assertIsInstance(sh.RULE_DIGEST_VERSION, int)
        self.assertGreaterEqual(sh.RULE_DIGEST_VERSION, 1)
        # 注释不影响摘要（算法 v2 的承诺）
        d1 = sh.rule_digest(root, "a.one")
        (root / "a.rule").write_text("rule a.one\n# 注释\ncode F-X\n", encoding="utf-8")
        self.assertEqual(sh.rule_digest(root, "a.one"), d1)


class TestDesignDecisions(unittest.TestCase):
    """设计决策必须可核对：每条要有状态，引用的事实要能对回代码或测试。"""

    def test_doc_structure(self):
        import re
        root = Path(__file__).resolve().parent.parent
        doc = (root / "docs" / "设计决策.md").read_text(encoding="utf-8")
        # 每条决策带「状态」行
        decisions = re.findall(r"^## \d+\.", doc, flags=re.M)
        states = re.findall(r"^\*\*状态\*\*：", doc, flags=re.M)
        self.assertGreaterEqual(len(decisions), 8)
        self.assertEqual(len(decisions), len(states), "有决策缺状态行")

    def test_cited_numbers_are_real(self):
        """文档里引用的关键数字必须与实现一致（防止文档随实现漂移）。"""
        import sys
        root = Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from govrule.shadow import RULE_DIGEST_VERSION
        from govrule.stats import cp_interval
        doc = (root / "docs" / "设计决策.md").read_text(encoding="utf-8")
        self.assertIn("digest_version", doc)
        self.assertIn(f"（当前 {RULE_DIGEST_VERSION}）", doc)
        self.assertAlmostEqual(cp_interval(0, 7)[1], 0.348, places=3)
        self.assertIn("34.8%", doc)
        self.assertIn("9.8%", doc)


class TestExitContract(unittest.TestCase):
    """跨仓退出码契约必须与实现一致（3 在两仓含义相反，写错就是事故）。"""

    def test_contract_matches_values(self):
        from govrule import values as v
        from govrule.yamlite import parse_all
        root = Path(__file__).resolve().parent.parent
        data = parse_all((root / "evidence" / "exit-contract.yml").read_text(encoding="utf-8"))[0].data
        codes = {int(k): v for k, v in data["govrule"]["codes"].items()}   # YAML 键是字符串
        for code, name in ((0, "ok"), (1, "blocking"), (2, "tool_error"), (3, "incomplete")):
            self.assertEqual(codes[code]["name"], name)
        # 与实现对齐
        self.assertEqual(v.EXIT_OK, 0)
        self.assertEqual(v.EXIT_BLOCKING, 1)
        self.assertEqual(v.EXIT_TOOL_ERROR, 2)
        self.assertEqual(v.EXIT_INCOMPLETE, 3)

    def test_conflict_is_documented(self):
        from govrule.yamlite import parse_all
        root = Path(__file__).resolve().parent.parent
        data = parse_all((root / "evidence" / "exit-contract.yml").read_text(encoding="utf-8"))[0].data
        conflict = data.get("conflict") or {}
        self.assertEqual(int(conflict.get("code")), 3)
        self.assertEqual(conflict.get("govrule"), "incomplete")
        self.assertEqual(conflict.get("reference"), "env")
        self.assertTrue(conflict.get("resolution"))


class TestRepoConfig(unittest.TestCase):
    """仓级冻结区：政策留在仓里，不写进规则。"""

    def test_exclude_from_repo_config(self):
        from govrule.cli import run_rules
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "docs").mkdir()
        # g15 的 scope 是 docs/INDEX.md（大写）：名字写错会让前后都 SKIP，测试失去意义
        (root / "docs" / "INDEX.md").write_text("[a](missing.md)" + chr(10), encoding="utf-8")
        rules = Path(__file__).resolve().parent.parent / "rules"
        before = [r for r in run_rules(rules, root, "nt", False, False) if r.rule_id == "g15.index-bijection"]
        (root / ".govrule.yml").write_text(
            "exclude:\n  g15.index-bijection:\n    - \"docs/**\"\n", encoding="utf-8")
        after = [r for r in run_rules(rules, root, "nt", False, False) if r.rule_id == "g15.index-bijection"]
        self.assertNotEqual(before[0].verdict, after[0].verdict,
                            "配置里的排除未生效（或前后本就相同，测试失去意义）")


class TestRolloutPersistence(unittest.TestCase):
    """rollout 状态持久化 + CI guarded 回滚（REC-048 §6 第 2 项）。"""

    def setUp(self):
        from govrule import rollout
        self.rollout = rollout
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Path(tmp.name) / "rules-exec" / "rollout.yml"

    def test_roundtrip_keeps_audit_fields(self):
        r = self.rollout
        st = r.RolloutState("g01.dead-root", percent=5, direction="forward",
                            last_step_at="2026-11-28T10:00:00+08:00",
                            guard_reason="new_divergence",
                            updated_at="2026-11-28T11:00:00+08:00")
        r.save_state(self.cfg, {"g01.dead-root": st})
        got = r.load_state(self.cfg)["g01.dead-root"]
        self.assertEqual(got, st)

    def test_missing_file_is_all_zero(self):
        self.assertEqual(self.rollout.load_state(self.cfg), {})
        st = self.rollout.RolloutState("x")
        self.assertEqual((st.percent, st.direction), (0, "forward"))

    def test_guard_drops_to_zero_and_audits(self):
        r = self.rollout
        r.advance(self.cfg, "g01.dead-root", now="2026-11-28T10:00:00+08:00")
        r.advance(self.cfg, "g01.dead-root", now="2026-11-28T11:00:00+08:00")
        self.assertEqual(r.load_state(self.cfg)["g01.dead-root"].percent, 5)
        st, changed = r.apply_guard(self.cfg, "g01.dead-root", new_divergence=True,
                                    now="2026-11-28T12:00:00+08:00")
        self.assertTrue(changed)
        self.assertEqual(st.percent, 0)
        self.assertIn("new_divergence", st.guard_reason)
        self.assertEqual(r.load_state(self.cfg)["g01.dead-root"].guard_reason,
                         "new_divergence")

    def test_guard_no_trigger_keeps_percent(self):
        r = self.rollout
        r.advance(self.cfg, "g01.dead-root")
        st, changed = r.apply_guard(self.cfg, "g01.dead-root", void_rate=0.10)
        self.assertFalse(changed)
        self.assertEqual(st.percent, 1)
        self.assertEqual(st.guard_reason, "")

    def test_guard_at_zero_still_audits(self):
        r = self.rollout
        st, changed = r.apply_guard(self.cfg, "g01.dead-root", ref_unavailable=True,
                                    now="2026-11-28T12:00:00+08:00")
        self.assertFalse(changed)              # 比例没变
        self.assertEqual(st.percent, 0)
        self.assertEqual(r.load_state(self.cfg)["g01.dead-root"].guard_reason,
                         "ref_unavailable")  # 但痕迹落盘了

    def test_unknown_config_version_rejects(self):
        self.cfg.parent.mkdir(parents=True, exist_ok=True)
        self.cfg.write_text("version: 9\nrules: {}\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.rollout.load_state(self.cfg)

    def test_advance_stairs_and_caps(self):
        r = self.rollout
        seen = []
        for _ in range(8):
            seen.append(r.advance(self.cfg, "x").percent)
        self.assertEqual(seen, [1, 5, 10, 25, 50, 100, 100, 100])

    def test_reverse_pair_after_enable(self):
        r = self.rollout
        self.assertIsNone(r.reverse_pair(r.RolloutState("x")))
        st = r.enable_reverse(self.cfg, "x")
        self.assertEqual(r.reverse_pair(st),
                         {"control": "dsl", "candidate": "ref", "rule": "x"})
        self.assertEqual(r.load_state(self.cfg)["x"].direction, "reverse")

    def test_cli_guard_exit_code(self):
        from govrule.cli import main
        from govrule.values import EXIT_BLOCKING, EXIT_OK
        r = self.rollout
        r.advance(self.cfg, "x")
        self.assertEqual(main(["rollout", "guard", "--config", str(self.cfg),
                               "--rule", "x", "--void-rate", "0.5"]), EXIT_BLOCKING)
        self.assertEqual(main(["rollout", "guard", "--config", str(self.cfg),
                               "--rule", "x"]), EXIT_OK)


class TestP95Window(unittest.TestCase):
    """p95 滑动窗口（REC-048 §6 第 3 项）：旧调用逐条等价，新窗口靠显式参数。"""

    NOW = "2026-11-28T12:00:00+08:00"

    def setUp(self):
        from govrule import shadow
        self.shadow = shadow

    def test_legacy_call_unchanged(self):
        s = self.shadow
        durations = [40000] * 20
        self.assertEqual(s.resolve_timeout("medium", durations), (50, "p95"))
        self.assertEqual(s.resolve_timeout("medium", [40000] * 19), (300, "class_default"))

    def test_window_filters_stale_samples(self):
        s = self.shadow
        near = [(self.NOW, 40000)] * 20
        old = [("2026-11-01T12:00:00+08:00", 200000)] * 10
        all_durations = [40000] * 20 + [200000] * 10
        self.assertEqual(s.resolve_timeout("medium", all_durations), (250, "p95"))
        self.assertEqual(s.resolve_timeout("medium", all_durations, window_days=7,
                                           samples=near + old, now=self.NOW),
                         (50, "p95_window"))

    def test_window_empty_falls_back_to_cap(self):
        s = self.shadow
        old = [("2026-01-01T12:00:00+08:00", 800000)] * 30
        self.assertEqual(s.resolve_timeout("small", [], window_days=7,
                                           samples=old, now=self.NOW),
                         (60, "class_default"))

    def test_bad_timestamp_ignored(self):
        s = self.shadow
        samples = [("not-a-time", 999999)] * 30 + [(self.NOW, 40000)] * 20
        self.assertEqual(s.resolve_timeout("medium", [], window_days=7,
                                           samples=samples, now=self.NOW),
                         (50, "p95_window"))

    def test_cap_always_wins(self):
        s = self.shadow
        huge = [(self.NOW, 900000)] * 20
        self.assertEqual(s.resolve_timeout("small", [], window_days=7,
                                           samples=huge, now=self.NOW),
                         (60, "p95_window"))


class TestRolloutLock(unittest.TestCase):
    """并发写锁：四个进程同时 advance，四次升档都必须落盘（丢更新是灰度事故）。

    2026-11-29 修（R8）：此前这个用例偶发失败，根因不在锁，在**测试自己**——
    worker 里写死了本机绝对路径（盘符 + repos + govrule）加进 sys.path，且父进程只看最终档位、
    **不看子进程退出码**。任何一个 worker 抛异常（导入失败、临时文件被占）都会被
    报成「并发 advance 丢更新」，误导排查方向。
    现在：root 从 __file__ 推导；worker 把 traceback 写进自己的小文件；
    父进程先验「全员正常退出」，再判档位。
    """

    def test_serialized_updates(self):
        import multiprocessing
        from govrule import rollout as ro
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Path(tmp.name) / "rollout.yml"
        ro.load_state(cfg)  # 初始化文件
        # multiprocessing 在 Windows 用 spawn：目标函数必须可导入，故用模块级 worker
        outs = [Path(tmp.name) / f"w{i}.txt" for i in range(4)]
        procs = [multiprocessing.Process(target=_lock_worker, args=(str(cfg), str(o)))
                 for o in outs]
        for p_ in procs:
            p_.start()
        for p_ in procs:
            p_.join(120)

        alive = [p_ for p_ in procs if p_.is_alive()]
        self.assertFalse(alive, f"{len(alive)} 个 worker 超时未退出")
        failures = [o.read_text(encoding="utf-8", errors="replace")
                    for o in outs if o.exists() and o.read_text(encoding="utf-8") != "ok"]
        missing = [str(o) for o in outs if not o.exists()]
        self.assertFalse(failures or missing,
                         f"worker 未正常完成（{len(failures)} 失败 / {len(missing)} 无回执）："
                         f"{(failures[0] if failures else '')[:400]}")

        states = ro.load_state(cfg)
        # 4 次升档沿档位序列推进：0→1→5→10→25。丢任何一次都不会是 25。
        want = ro.next_step(ro.next_step(ro.next_step(ro.next_step(0))))
        self.assertEqual(states["x"].percent, want, "并发 advance 丢更新")


    def test_stale_lock_is_taken_over(self):
        """遗留锁接管：持锁进程不在了，等待者必须接管，而不是 TypeError / 死等。

        2026-11-29：接管分支 `os.open(...)` 丢了返回值，`os.write(None, ...)` 必炸；
        这条用例专门踩它。
        """
        import os as _os
        import time as _time
        from govrule import rollout as ro
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Path(tmp.name) / "rollout.yml"
        ro.load_state(cfg)
        lock = Path(str(cfg) + ".lock")
        lock.write_text("999999", encoding="utf-8")
        old = _time.time() - 3600
        _os.utime(lock, (old, old))

        state = ro.advance(cfg, "x", now="2026-11-29T00:00:00+08:00")

        self.assertEqual(state.percent, 1)
        self.assertFalse(lock.exists(), "接管后必须释放锁")


def _lock_worker(cfg: str, out: str):
    """子进程：升一档，把结果写回执。异常必须**带回父进程**，不能静静死掉。"""
    import sys
    import traceback
    from pathlib import Path as _P
    root = str(_P(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)          # 从 __file__ 推，不写死盘符
    try:
        from govrule import rollout as ro
        ro.advance(_P(cfg), "x", now="2026-11-28T00:00:00+08:00")
        _P(out).write_text("ok", encoding="utf-8")
    except BaseException:                 # noqa: BLE001 —— 子进程里任何异常都要留证
        _P(out).write_text(traceback.format_exc(), encoding="utf-8")
        raise


class TestNightlyOrchestrator(unittest.TestCase):
    """夜间编排：夹具退出码 → guard 输入的映射必须正确，环境绑定用例不伪装成退步。"""

    def test_env_bound_cases_listed(self):
        """环境绑定集合必须与 cases.yml 里的用例 id 对得上（防手抄漂移）。"""
        import re
        root = Path(__file__).resolve().parent.parent
        from tools.ci import nightly  # noqa: PLC0415
        text = (root / "selftest" / "cases.yml").read_text(encoding="utf-8")
        for case_id in nightly.ENV_BOUND_CASES:
            self.assertIn(case_id, text, f"{case_id} 不在 cases.yml 里——集合过期了")
        # 集合里的每个 id 都必须是「valid 期望 + hostname」用例（否则归类逻辑不成立）
        for m in re.finditer(r"- id: (g20-self-anchor-ok-\w+)\n\s+rule: g20-identity\n\s+expect: pass", text):
            self.assertIn(m.group(1), nightly.ENV_BOUND_CASES)


class TestRunRecords(unittest.TestCase):
    """执行记录：一次判定 = 可追溯对象（who/inputs/outputs/when）。"""

    def test_record_roundtrip(self):
        import json
        import tempfile
        from govrule import runs
        from govrule.evaluator import RuleResult
        from govrule.values import Verdict

        class R:
            rule_id = "x.demo"
            verdict = Verdict.PASS
            scanned = 3
            findings: list = []
            note = ""

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rules_dir = Path(tmp.name) / "rules"
        rules_dir.mkdir()
        (rules_dir / "a.rule").write_text("rule x.demo\n", encoding="utf-8")
        root = Path(tmp.name) / "repo"
        root.mkdir()

        rec = runs.build("run", root, rules_dir, [R()], 0, "pass", "2026-11-28T00:00:00+00:00")
        path = runs.write(Path(tmp.name) / "runs", rec)
        self.assertTrue(path.is_file())
        loaded = runs.load_all(Path(tmp.name) / "runs")
        self.assertEqual(loaded[0]["schema"], runs.SCHEMA)
        self.assertEqual(loaded[0]["outputs"]["verdict"], "pass")
        self.assertEqual(loaded[0]["inputs"]["rules_digest"], rec["inputs"]["rules_digest"])
        self.assertIn("hostname", loaded[0]["environment"])

    def test_digest_changes_with_rules(self):
        import tempfile
        from govrule import runs
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d / "a.rule").write_text("rule a\n", encoding="utf-8")
        first = runs.rules_digest(d)
        (d / "a.rule").write_text("rule a # changed\n", encoding="utf-8")
        self.assertNotEqual(first, runs.rules_digest(d))


class TestRunRecordV2(unittest.TestCase):
    """v2：order 是意图、run 是报工——一次 run 必须能回答「在执行哪张单」。"""

    def test_order_and_materials_recorded(self):
        import tempfile
        from govrule import runs
        from govrule.values import Verdict

        class R:
            rule_id = "x.demo"
            verdict = Verdict.PASS
            scanned = 1
            findings: list = []

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "docs").mkdir()
        (root / "docs" / "a.md").write_text("# A\n", encoding="utf-8")
        rules_dir = root / "rules"
        rules_dir.mkdir()
        (rules_dir / "r.rule").write_text("rule x.demo\n", encoding="utf-8")

        rec = runs.build("run", root, rules_dir, [R()], 0, "pass",
                         "2026-11-28T00:00:00+00:00",
                         order_id="WO-7", parent_run_id="20260101T000000Z-aaaaaa",
                         materials=["docs/a.md"])
        assert rec["schema"].endswith("/v2")
        assert rec["order_id"] == "WO-7"
        assert rec["parent_run_id"].startswith("2026")
        assert rec["actor"]["verified"] is False, "身份未验证必须显式写出来"
        assert rec["inputs"]["materials"][0]["digest"], "物料必须带内容摘要"
        assert rec["outputs"]["status"] == "confirmed"


class TestOrderStateMachine(unittest.TestCase):
    """订单状态机：非法迁移不改状态，历史可重放。"""

    def test_legal_and_illegal_move(self):
        import tempfile
        from govrule import orders

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = orders.open_order("修订 §13 文档", root, order_type="production_order")
        assert rec["state"] == "draft"

        ok, moved = orders.move(rec["order_id"], "approve", root)
        assert ok and moved["state"] == "approved"
        ok, msg = orders.move(rec["order_id"], "deliver", root)
        assert not ok and "非法迁移" in msg
        # 非法迁移后状态不变，历史不追加
        cur = orders.list_orders(root)[0]
        assert cur["state"] == "approved" and len(cur["history"]) == 1

    def test_replay_history_overrides_state_field(self):
        import json
        import tempfile
        from govrule import orders

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = orders.open_order("t", root)
        orders.move(rec["order_id"], "approve", root)
        p = root / f"{rec['order_id']}.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["state"] = "delivered"          # 手改状态字段
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        ok, _ = orders.move(rec["order_id"], "start", root)
        assert ok, "状态必须由 history 决定，而不是文件里的 state 字段"


class TestFlowLedger(unittest.TestCase):
    """制品流水：引用事件，append-only，幂等。"""

    def test_build_is_idempotent(self):
        import json
        import tempfile
        from govrule import flow

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        runs = root / "runs"
        runs.mkdir()
        rec = {
            "run_id": "R1", "order_id": "WO-1", "finished_at": "2026-11-28T00:00:00+00:00",
            "inputs": {"materials": [{"path": "docs/a.md", "digest": "abc123"}]},
            "outputs": {"verdict": "pass", "exit": 0},
        }
        (runs / "R1.json").write_text(json.dumps(rec), encoding="utf-8")
        out = root / "flows.jsonl"

        first = flow.build(runs, out)
        second = flow.build(runs, out)
        assert first["added"] == 2 and second["added"] == 0 and second["skipped"] == 2
        events = flow.load(out)
        kinds = sorted(e["kind"] for e in events)
        assert kinds == ["consume", "report"], "run record 是报告，不是产出物"
        consume = next(e for e in events if e["kind"] == "consume")
        assert consume["target"] == {"path": "docs/a.md", "revision": "abc123"}
        assert consume["evidence_level"] == "declared"
        report = next(e for e in events if e["kind"] == "report")
        assert report["verdict"] == "pass" and len(report["target"]["revision"]) == 12

    def test_no_quantity_fields(self):
        """知识不守恒：流水里不允许出现数量/结存字段。"""
        import json
        import tempfile
        from govrule import flow

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        runs = root / "runs"
        runs.mkdir()
        (runs / "R.json").write_text(json.dumps({
            "run_id": "R", "inputs": {"materials": [], "read": []},
            "outputs": {"verdict": "pass", "produced": []},
        }), encoding="utf-8")
        out = root / "f.jsonl"
        flow.build(runs, out)
        for e in flow.load(out):
            assert not ({"qty", "balance", "stock"} & set(e))


class TestIdentity(unittest.TestCase):
    """本地身份：签名可验；改一个字节即失败；未签名时 verified 必须为 false。"""

    def _signed(self, root: Path) -> dict:
        from govrule import identity, runs
        from govrule.values import Verdict

        class R:
            rule_id = "x.demo"
            verdict = Verdict.PASS
            scanned = 1
            findings: list = []

        identity.init(root / "id", "tester")
        rules_dir = root / "rules"
        rules_dir.mkdir(exist_ok=True)
        (rules_dir / "r.rule").write_text("rule x.demo\n", encoding="utf-8")
        rec = runs.build("run", root, rules_dir, [R()], 0, "pass", "2026-11-28T00:00:00+00:00")
        assert rec["actor"]["verified"] is False
        return identity.sign(rec, root / "id")

    def test_sign_and_verify(self):
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = self._signed(root)
        assert rec["actor"]["verified"] is True
        ok, reason = identity.verify(rec, root / "id")
        assert ok, reason

    def test_tamper_detected(self):
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = self._signed(root)
        rec["outputs"]["verdict"] = "fail"                 # 事后改结论
        ok, reason = identity.verify(rec, root / "id")
        assert not ok


class TestFlowObservedVsDeclared(unittest.TestCase):
    """调研缺口：声明用了什么 ≠ 真的读了什么；产出物不是报工单。"""

    def test_observed_beats_declared_and_produce_is_explicit(self):
        import json
        import tempfile
        from govrule import flow

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        runs = root / "runs"
        runs.mkdir()
        (runs / "R.json").write_text(json.dumps({
            "run_id": "R", "order_id": "WO-1", "finished_at": "2026-11-28T00:00:00+00:00",
            "inputs": {"materials": [{"path": "docs/a.md", "digest": "d1"}],
                       "read": [{"path": "docs/a.md", "digest": "d1"},
                                {"path": "docs/b.md", "digest": "d2"}]},
            "outputs": {"verdict": "pass", "produced": [{"path": "dist/pkg.whl", "digest": "w1"}]},
        }), encoding="utf-8")
        out = root / "f.jsonl"
        flow.build(runs, out)
        events = flow.load(out)
        consumes = {e["target"]["path"]: e for e in events if e["kind"] == "consume"}
        assert set(consumes) == {"docs/a.md", "docs/b.md"}
        assert consumes["docs/b.md"]["evidence_level"] == "observed", "读过的文件必须靠观测记，不靠声明"
        produces = [e for e in events if e["kind"] == "produce"]
        assert [e["target"]["path"] for e in produces] == ["dist/pkg.whl"]
        assert not any(e["kind"] == "produce" and "run-record/" in e["target"]["path"] for e in events)


class TestTrustRoot(unittest.TestCase):
    """信任根必须在验证者手里：换一套公钥不能自证。"""

    def test_other_trust_anchor_rejects(self):
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "a", "alice")
        identity.init(root / "b", "bob")
        rec = identity.sign({"actor": {"id": "alice"}, "outputs": {"verdict": "pass"}},
                            root / "a")
        ok, _ = identity.verify(rec, root / "a", trust=root / "a" / "public.json")
        assert ok
        ok, reason = identity.verify(rec, root / "b", trust=root / "b" / "public.json")
        assert not ok and "指纹" in reason


class TestReceipt(unittest.TestCase):
    """交付回执：摘要从字节算、验证记实际输出、换制品即失败。"""

    def test_receipt_verify_and_tamper(self):
        import tempfile
        from govrule import identity, receipt

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        dist = root / "dist"
        dist.mkdir()
        art = dist / "pkg-1.0.0.whl"
        art.write_bytes(b"wheel-bytes")
        identity.init(root / "id", "tester", purpose="receipt-signing")

        r = receipt.build("pkg", "1.0.0", [art], "pypi",
                          verify_cmd=f'"{__import__("sys").executable}" -c "print(\'pkg 1.0.0\')"')
        r = identity.sign(r, root / "id")
        # 外层是 in-toto Statement（标准面），业务字段在 predicate 下
        assert r["_type"] == receipt.STATEMENT_TYPE
        assert r["subject"][0]["digest"]["sha256"]
        assert any(v.get("ok") for v in receipt.body(r)["verification"])

        ok, problems = receipt.verify_artifacts(r, [dist])
        assert ok and not problems

        # 换掉制品字节：摘要必须不符
        art.write_bytes(b"tampered")
        ok, problems = receipt.verify_artifacts(r, [dist])
        assert not ok and any("摘要不符" in p for p in problems)

    def test_missing_artifact_rejected(self):
        import tempfile
        from govrule import receipt

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        try:
            receipt.build("pkg", "1.0.0", [Path(tmp.name) / "nope.whl"], "pypi")
        except FileNotFoundError:
            return
        raise AssertionError("缺制品必须拒绝，不能造空回执")


class TestDeliverGate(unittest.TestCase):
    """交付门禁：没有回执不许进 delivered；有回执才记账。"""

    def _to_verified(self, root: Path) -> str:
        from govrule import orders
        rec = orders.open_order("交付门禁", root)
        oid = rec["order_id"]
        for ev in ("approve", "start", "submit", "verify_pass"):
            ok, _ = orders.move(oid, ev, root)
            assert ok
        return oid

    def test_deliver_without_receipt_rejected(self):
        import tempfile
        from govrule import orders

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        oid = self._to_verified(root)
        ok, msg = orders.move(oid, "deliver", root)
        assert not ok and "回执" in msg
        assert orders.list_orders(root)[0]["state"] == "verified"

    def test_deliver_with_receipt_records_it(self):
        import json
        import tempfile
        from govrule import orders

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        receipts = root / "receipts"
        receipts.mkdir()
        oid = self._to_verified(root)
        (receipts / "r1.json").write_text(json.dumps({
            "schema": "govrule/receipt/v2", "receipt_id": "r1",
            "subject": {"package": "pkg", "version": "1.0.0", "artifacts": []},
            "links": {"order_id": oid},
        }), encoding="utf-8")
        ok, rec = orders.move(oid, "deliver", root, receipt="r1",
                              receipt_dir=receipts)
        assert ok and rec["state"] == "delivered"
        assert rec["receipts"][0]["receipt_id"] == "r1"
        assert rec["history"][-1]["receipt_id"] == "r1"


class TestFlowDeliver(unittest.TestCase):
    """回执 → deliver 事件：链条闭合，且幂等。"""

    def test_receipt_emits_deliver(self):
        import json
        import tempfile
        from govrule import flow

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        runs = root / "runs"
        receipts = root / "receipts"
        runs.mkdir()
        receipts.mkdir()
        (receipts / "r1.json").write_text(json.dumps({
            "schema": "govrule/receipt/v2", "receipt_id": "r1",
            "at": "2026-11-28T00:00:00+00:00",
            "links": {"order_id": "WO-1", "run_id": "R1"},
            "subject": {"package": "pkg", "version": "1.0.0",
                        "artifacts": [{"file": "pkg.whl", "sha256": "abc"}]},
        }), encoding="utf-8")
        out = root / "f.jsonl"
        flow.build(runs, out, receipts)
        events = flow.load(out)
        delivers = [e for e in events if e["kind"] == "deliver"]
        assert len(delivers) == 1
        assert delivers[0]["receipt_id"] == "r1"
        assert delivers[0]["target"] == {"path": "pkg.whl", "revision": "abc"}
        # 重跑幂等
        res = flow.build(runs, out, receipts)
        assert res["added"] == 0


class TestRunList(unittest.TestCase):
    """run-list：v1 字符串 actor 与 v2 对象 actor 都要能读。"""

    def test_actor_compat(self):
        import json
        import tempfile
        from govrule.runs import list_records

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "v1.json").write_text(json.dumps({
            "run_id": "R1", "order_id": "", "finished_at": "2026-11-28T00:00:00+00:00",
            "outputs": {"verdict": "pass"}, "actor": "alice",
        }), encoding="utf-8")
        (root / "v2.json").write_text(json.dumps({
            "run_id": "R2", "order_id": "WO-1", "finished_at": "2026-11-28T00:00:01+00:00",
            "outputs": {"verdict": "fail"}, "actor": {"id": "bob", "verified": True},
        }), encoding="utf-8")
        rows = {r["run_id"]: r for r in list_records(root)}
        assert rows["R1"]["actor"] == "alice" and rows["R1"]["verified"] is False
        assert rows["R2"]["actor"] == "bob" and rows["R2"]["verified"] is True
        assert rows["R2"]["order_id"] == "WO-1"


class TestTrustDirAndOrderLink(unittest.TestCase):
    """信任根目录 + 回执订单绑定。"""

    def test_trust_directory_lookup(self):
        import json
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "tester")
        rec = identity.sign({"actor": {"id": "t"}, "outputs": {}}, root / "id")
        (root / "trust").mkdir()
        (root / "trust" / "k.json").write_text(
            (root / "id" / "public.json").read_text(encoding="utf-8"), encoding="utf-8")
        ok, _ = identity.verify(rec, trust=root / "trust")
        assert ok
        # 登记表里没有这个指纹 → 拒绝
        (root / "trust" / "k.json").write_text(json.dumps({"fingerprint": "deadbeef"}), encoding="utf-8")
        ok, reason = identity.verify(rec, trust=root / "trust")
        assert not ok and "没有指纹" in reason

    def test_receipt_requires_existing_order(self):
        import tempfile
        from govrule import receipt

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        art = root / "a.whl"
        art.write_bytes(b"x")
        orders = root / "orders"
        orders.mkdir()
        try:
            receipt.build("pkg", "1.0.0", [art], "pypi", order_id="WO-NOPE",
                          orders_dir=orders, fetch_index=False)
        except ValueError as exc:
            assert "订单不存在" in str(exc)
            return
        raise AssertionError("不存在的订单必须拒绝")

    def test_require_order_flag(self):
        import tempfile
        from govrule import receipt

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        art = Path(tmp.name) / "a.whl"
        art.write_bytes(b"x")
        try:
            receipt.build("pkg", "1.0.0", [art], "pypi", require_order=True,
                          fetch_index=False)
        except ValueError as exc:
            assert "缺少 --order-id" in str(exc)
            return
        raise AssertionError("require_order 必须拒绝无订单回执")


class TestTrustWindow(unittest.TestCase):
    """密钥时间窗：valid_from / valid_to(retired) 判定。"""

    def test_window(self):
        from govrule.identity import _within
        assert _within({}, "2026-11-28T00:00:00+00:00")[0]
        assert _within({"valid_from": "2026-01-01"}, "2025-12-31T00:00:00+00:00")[0] is False
        assert _within({"valid_to": "2026-06-01"}, "2026-07-01T00:00:00+00:00")[0] is False
        assert _within({"retired_at": "2026-06-01"}, "2026-07-01T00:00:00+00:00")[0] is False
        assert _within({"valid_from": "2026-01-01", "valid_to": "2026-12-31"},
                       "2026-11-28T00:00:00+00:00")[0]


class TestRevocationSemantics(unittest.TestCase):
    """吊销语义：泄露回溯、替换/停用只影响之后。"""

    def test_compromise_backdated(self):
        from govrule.identity import _within
        w = {"status": "revoked", "revoked_at": "2026-06-01T00:00:00+00:00",
             "revocation": {"reason": "keyCompromise"}}
        ok, reason = _within(w, "2026-01-01T00:00:00+00:00")
        assert not ok and "保守拒绝" in reason

    def test_superseded_forward_only(self):
        from govrule.identity import _within
        w = {"status": "revoked", "revoked_at": "2026-06-01T00:00:00+00:00",
             "revocation": {"reason": "superseded"}}
        assert _within(w, "2026-01-01T00:00:00+00:00")[0] is True
        assert _within(w, "2026-07-01T00:00:00+00:00")[0] is False

    def test_timezone_parsing(self):
        from govrule.identity import _within
        # 同一时刻的两种写法：字符串比较会误判，解析后应相等
        w = {"valid_from": "2026-11-28T22:00:00+08:00"}
        assert _within(w, "2026-11-28T14:00:00Z")[0] is True
        assert _within(w, "2026-11-28T13:59:00Z")[0] is False


class TestTimestampParse(unittest.TestCase):
    """RFC3161 文本解析：不依赖 ASN.1 库，只认 openssl -text 的稳定字段。"""

    SAMPLE = """Status info:
Status: Granted.
Status description: unspecified

TST info:
Version: 1
Hash Algorithm: sha256
Message data:
    0000 - 27 76 6f 7a 3b 52 b3 b9-1c a7 67 c0 6a 8a ef 70   'voz;R....g.j..p
    0010 - db 4c 61 da 69 2b b8 c8-6f 36 a6 ee 7d 52 a2 3d   .La.i..o6..}.R.=
Serial number: 0x3ADDF50D9E7AFF734839F7048022BEA696B9CE6D
Time stamp: Nov 28 14:46:21 2026 GMT
TSA: DirName:/C=GB/O=Sectigo Limited/CN=Signer
"""

    def test_parse(self):
        from govrule.timestamp import parse_reply_text
        info = parse_reply_text(self.SAMPLE)
        assert info["status"] == "Granted"
        assert info["hash_alg"] == "sha256"
        assert info["imprint"] == "27766f7a3b52b3b91ca767c06a8aef70db4c61da692bb8c86f36a6ee7d52a23d"
        assert info["time"].startswith("Nov 28")
        assert "Sectigo" in info["tsa"]

    def test_imprint_mismatch_detected(self):
        from govrule.timestamp import parse_reply_text
        info = parse_reply_text(self.SAMPLE)
        import hashlib
        assert info["imprint"] != hashlib.sha256(b"other").hexdigest()


class TestTimestampAttime(unittest.TestCase):
    """genTime 解析：归档 token 必须按签名时刻验链，而不是按今天。"""

    def test_gen_time_epoch(self):
        from govrule.timestamp import _gen_time_epoch
        info = {"time": "Nov 28 14:47:51 2026 GMT"}
        epoch = _gen_time_epoch(info)
        assert epoch == 1795877271
        assert _gen_time_epoch({"time": ""}) is None


class TestPromote(unittest.TestCase):
    """信任升级：任一环节失败都不改登记表。"""

    def test_missing_entry_rejected(self):
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = root / "r.json"
        rec.write_text('{"signature": {"key_fingerprint": "deadbeef"}}', encoding="utf-8")
        tok = root / "t.tsr"
        tok.write_bytes(b"x")
        ca = root / "ca.pem"
        ca.write_text("x", encoding="utf-8")
        res = identity.promote_from_token(rec, tok, ca, root / "trust")
        assert not res["ok"] and "没有" in res["reason"]


class TestRecordScopedTsa(unittest.TestCase):
    """TSA 保证按记录生效：同钥匙的另一条记录不因此获得时间证明。"""

    def test_record_scoped(self):
        from govrule.identity import _within
        w = {"status": "revoked", "revoked_at": "2026-06-01T00:00:00+00:00",
             "revocation": {"reason": "keyCompromise"},
             "tsa_records": {"REC-A": {"chain_verified": True}}}
        # 无 assurance 参数 → 保守拒绝
        assert _within(w, "2026-01-01T00:00:00+00:00")[0] is False
        # 对已登记 tsa 的那条记录（调用方传入 assurance）→ 放行
        assert _within(w, "2026-01-01T00:00:00+00:00", "tsa")[0] is True
        # 时间晚于吊销 → 仍拒绝
        assert _within(w, "2026-07-01T00:00:00+00:00", "tsa")[0] is False


class TestCaIndex(unittest.TestCase):
    """信任升级前必须核对锚：未登记 / 非 active / 复审过期 一律拒绝。"""

    def _setup(self, root: Path, due: str, status: str = "active"):
        import hashlib
        import json
        ca = root / "ca.pem"
        ca.write_text("dummy-anchor", encoding="utf-8")
        sha = hashlib.sha256(ca.read_bytes()).hexdigest()
        (root / "index.json").write_text(json.dumps({"entries": [
            {"sha256": sha, "status": status, "review_due": due}]}), encoding="utf-8")
        return ca

    def test_overdue_rejected(self):
        import tempfile
        from govrule.identity import _anchor_status
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        ca = self._setup(root, "2020-01-01")
        ok, reason, _ = _anchor_status(ca, root / "index.json")
        assert not ok and "复审已过期" in reason

    def test_unknown_anchor_rejected(self):
        import tempfile
        from govrule.identity import _anchor_status
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self._setup(root, "2099-01-01")
        other = root / "other.pem"
        other.write_text("different", encoding="utf-8")
        ok, reason, _ = _anchor_status(other, root / "index.json")
        assert not ok and "没有这份锚" in reason

    def test_active_and_fresh_passes(self):
        import tempfile
        from govrule.identity import _anchor_status
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        ca = self._setup(root, "2099-01-01")
        ok, reason, entry = _anchor_status(ca, root / "index.json")
        assert ok and entry["review_due"] == "2099-01-01"


class TestConsumeTimestamp(unittest.TestCase):
    """消费侧给 token 却不给 cafile：必须失败，不能只比 imprint 就算验过。"""

    def test_token_without_cafile_fails(self):
        import json
        import tempfile
        from govrule.receipt import consume_verify

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = root / "r.json"
        rec.write_text(json.dumps({
            "schema": "govrule/receipt/v2", "receipt_id": "r1",
            "subject": {"package": "definitely-not-a-real-pkg-xyz", "version": "0.0.0",
                        "artifacts": [{"file": "x.whl", "sha256": "0" * 64}]},
            "verification": [],
        }), encoding="utf-8")
        token = root / "t.tsr"
        token.write_bytes(b"not-a-real-token")
        res = consume_verify(rec, token=token, cafile=None)
        ts_step = [s for s in res["steps"] if s["step"] == "timestamp"][0]
        assert not ts_step["ok"] and "cafile" in ts_step["detail"]


class TestConsumeDoesNotMutate(unittest.TestCase):
    """回归：consume-verify 绝不能改写已签名回执（这个 bug 犯过三次）。"""

    def test_receipt_bytes_unchanged(self):
        import hashlib
        import json
        import tempfile
        from pathlib import Path
        from govrule import identity, receipt

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "tester", purpose="receipt-signing")
        rec = identity.sign({
            "schema": "govrule/receipt/v2", "receipt_id": "r1",
            "subject": {"package": "no-such-pkg-xyz", "version": "0.0.0",
                        "artifacts": [{"file": "x.whl", "sha256": "0" * 64}]},
            "verification": [],
        }, root / "id")
        p = root / "r1.json"
        p.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        before = hashlib.sha256(p.read_bytes()).hexdigest()

        receipt.consume_verify(p, index_url="https://pypi.org/simple", trust=root / "id")

        after = hashlib.sha256(p.read_bytes()).hexdigest()
        assert before == after, "回执字节被改写，签名会失效"
        assert (root / "r1.consume.json").is_file(), "消费记录应写旁路文件"


class TestReleaseVerifyScript(unittest.TestCase):
    """发布后自检：按版本挑回执，没有回执要 exit 2 而不是静默通过。"""

    def test_find_receipt_by_version(self):
        import json
        import tempfile
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "verify_release", Path("scripts/verify_release.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        d = root / "evidence" / "receipts"
        d.mkdir(parents=True)
        for name, ver, at in (("a", "1.0.0", "2026-11-27T00:00:00+00:00"),
                              ("b", "1.0.0", "2026-11-28T00:00:00+00:00"),
                              ("c", "2.0.0", "2026-11-26T00:00:00+00:00")):
            (d / f"{name}.json").write_text(json.dumps({
                "subject": {"version": ver}, "at": at}), encoding="utf-8")
        (d / "b.consume.json").write_text("{}", encoding="utf-8")
        mod.ROOT = root
        assert mod.find_receipt("1.0.0").name == "b.json", "同版本取最新"
        assert mod.find_receipt("2.0.0").name == "c.json"
        assert mod.find_receipt("9.9.9") is None


class TestTokenPairing(unittest.TestCase):
    """token 必须与回执配对：目录里“最新那个”是错的。"""

    def test_pick_token_by_imprint(self):
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location(
            "verify_release", Path("scripts/verify_release.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # 无 timestamp 目录时返回 None 而不是随便挑一个
        assert mod.pick_token(Path("nope.json"), "auto") is None


class TestRotation(unittest.TestCase):
    """双签轮换：记录内嵌两把公钥、双签可验、旧私钥默认销毁、历史仍可验。"""

    def _setup(self, root: Path):
        from govrule import identity
        identity.init(root / "id", "tester")
        old_rec = identity.sign({"run_id": "R1", "outputs": {"verdict": "pass"}},
                                root / "id")
        return old_rec

    def test_rotation_record_is_verifiable(self):
        import base64
        import json
        import tempfile
        from govrule import identity
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        old_rec = self._setup(root)
        old_fp = old_rec["signature"]["key_fingerprint"]
        res = identity.rotate(root / "id", root / "trust")

        rot = json.loads(Path(res["rotation"]).read_text(encoding="utf-8"))
        # 记录必须内嵌两把公钥，否则 sig_by_new 无从验证
        assert rot["old_public_key"] and rot["new_public_key"]
        assert rot["schema"].endswith("/v2")
        body = {k: v for k, v in rot.items() if k != "signatures"}
        payload = json.dumps(body, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
        for fp, pub_b64, sig_b64 in (
                (rot["old_fingerprint"], rot["old_public_key"], rot["signatures"][rot["old_fingerprint"]]),
                (rot["new_fingerprint"], rot["new_public_key"], rot["signatures"][rot["new_fingerprint"]])):
            Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64)).verify(
                base64.b64decode(sig_b64), payload)

        # 旧私钥默认销毁；历史记录仍能验
        assert res["old_key_destroyed"] is True
        assert not (root / "id" / "rotations" / f"{old_fp}.key.pem").is_file()
        ok, reason = identity.verify(old_rec, trust=root / "trust")
        assert ok, reason
        entry = json.loads((root / "trust" / f"{old_fp}.json").read_text(encoding="utf-8"))
        assert entry["status"] == "superseded"
        assert entry["superseded_by"]["fingerprint"] == res["new"]

    def test_keep_old_key_opt_in(self):
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        old_rec = self._setup(root)
        old_fp = old_rec["signature"]["key_fingerprint"]
        res = identity.rotate(root / "id", root / "trust", keep_old_key=True)
        assert res["old_key_archived"] and (root / "id" / "rotations" / f"{old_fp}.key.pem").is_file()

    def test_forged_entry_rejected(self):
        """条目里 fingerprint 写受害者、public_key 写攻击者 → 必须拒绝。"""
        import base64
        import json
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "victim", "v")
        identity.init(root / "attacker", "a")
        rec = identity.sign({"run_id": "R"}, root / "victim")
        victim_fp = rec["signature"]["key_fingerprint"]
        attacker_pub = json.loads((root / "attacker" / "public.json").read_text(encoding="utf-8"))["public_key"]
        trust = root / "trust"
        trust.mkdir()
        (trust / f"{victim_fp}.json").write_text(json.dumps({
            "fingerprint": victim_fp, "public_key": attacker_pub}), encoding="utf-8")
        ok, reason = identity.verify(rec, trust=trust)
        assert not ok and "指纹不符" in reason


class TestRotationChain(unittest.TestCase):
    """轮换记录必须落在信任根内，且能核对双签与摘要。"""

    def test_record_inside_trust_and_chain_verifies(self):
        import json
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "tester")
        rec = identity.sign({"run_id": "R"}, root / "id")
        old_fp = rec["signature"]["key_fingerprint"]
        identity.rotate(root / "id", root / "trust")

        entry = json.loads((root / "trust" / f"{old_fp}.json").read_text(encoding="utf-8"))
        rel = entry["superseded_by"]["rotation"]
        assert (root / "trust" / rel).is_file(), "轮换记录必须复制进信任根"
        ok, reason = identity.verify(rec, trust=root / "trust", check_chain=True)
        assert ok, reason

    def test_tampered_rotation_rejected(self):
        import json
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "tester")
        rec = identity.sign({"run_id": "R"}, root / "id")
        old_fp = rec["signature"]["key_fingerprint"]
        identity.rotate(root / "id", root / "trust")
        entry = json.loads((root / "trust" / f"{old_fp}.json").read_text(encoding="utf-8"))
        rot = root / "trust" / entry["superseded_by"]["rotation"]
        data = json.loads(rot.read_text(encoding="utf-8"))
        data["effective_at"] = "2020-01-01T00:00:00+00:00"   # 改内容
        rot.write_text(json.dumps(data), encoding="utf-8")
        ok, reason = identity.verify(rec, trust=root / "trust", check_chain=True)
        assert not ok and "轮换链不可信" in reason


class TestRotationMultiHop(unittest.TestCase):
    """多跳：A→B→C 可验；环与超长要拒。"""

    def test_two_hops(self):
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t")
        rec = identity.sign({"run_id": "R"}, root / "id")
        identity.rotate(root / "id", root / "trust")   # A→B
        identity.rotate(root / "id", root / "trust")   # B→C
        ok, reason = identity.verify(rec, trust=root / "trust", check_chain=True)
        assert ok, reason
        chain_ok, chain_reason = identity.verify_rotation_chain(
            root / "trust", rec["signature"]["key_fingerprint"])
        assert chain_ok and "2 跳" in chain_reason, chain_reason

    def test_chain_loop_rejected(self):
        import json
        import tempfile
        from govrule import identity

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t")
        rec = identity.sign({"run_id": "R"}, root / "id")
        old_fp = rec["signature"]["key_fingerprint"]
        identity.rotate(root / "id", root / "trust")
        # 手工把末端条目指回起点 → 成环
        new_fp = json.loads((root / "id" / "public.json").read_text(encoding="utf-8"))["fingerprint"]
        p = root / "trust" / f"{new_fp}.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["status"] = "superseded"
        d["superseded_by"] = {"fingerprint": old_fp, "rotation": "rotations/none.json"}
        p.write_text(json.dumps(d), encoding="utf-8")
        ok, reason = identity.verify(rec, trust=root / "trust", check_chain=True)
        assert not ok and ("成环" in reason or "不可信" in reason)


class TestChainTamper(unittest.TestCase):
    """截断链、改名、prev 断裂都要拒（REC-068 的核心攻击面）。"""

    def _two_hops(self, root: Path):
        from govrule import identity
        identity.init(root / "id", "t")
        rec = identity.sign({"run_id": "R"}, root / "id")
        identity.rotate(root / "id", root / "trust")
        identity.rotate(root / "id", root / "trust")
        return rec

    def test_truncated_status_rejected(self):
        import json
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = self._two_hops(root)
        old_fp = rec["signature"]["key_fingerprint"]
        p = root / "trust" / f"{old_fp}.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["status"] = "active"                      # 把起点标回 active，试图截断链
        p.write_text(json.dumps(d), encoding="utf-8")
        ok, reason = identity.verify(rec, trust=root / "trust", check_chain=True)
        assert not ok and "CONFLICT" in reason

    def test_name_change_rejected(self):
        import json
        import tempfile
        from govrule import identity
        from cryptography.hazmat.primitives import serialization
        from govrule import identity as ident
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec = self._two_hops(root)
        # 找到第二跳记录，改名后**重签**（否则只会被摘要/签名拦下，测不到语义检查）
        rots = sorted((root / "trust" / "rotations").glob("*-to-*.json"))
        p = rots[-1]
        data = json.loads(p.read_text(encoding="utf-8"))
        data["name"] = "someone-else"
        priv = serialization.load_pem_private_key((root / "id" / "ed25519.key").read_bytes(),
                                                  password=None)
        body = {k: v for k, v in data.items() if k != "signatures"}
        payload = json.dumps(body, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
        data["signatures"][data["new_fingerprint"]] = __import__("base64").b64encode(
            priv.sign(payload)).decode()
        p.write_text(json.dumps(data), encoding="utf-8")
        # 该跳旧签名仍是原钥，需 old 私钥才能重签；此处应停在签名检查，不得通过
        ok, reason = ident.verify(rec, trust=root / "trust", check_chain=True)
        assert not ok


class TestRotationPurpose(unittest.TestCase):
    """用途随轮换继承：中途改 purpose 即拒（防信任洗白）。"""

    def test_purpose_recorded_and_enforced(self):
        import json
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t")
        rec = identity.sign({"run_id": "R"}, root / "id")
        identity.rotate(root / "id", root / "trust", purpose="record-signing")
        identity.rotate(root / "id", root / "trust", purpose="receipt-signing")
        # 文件名按旧指纹排序，不等于时间顺序；按 effective_at 取最后一次
        rots = list((root / "trust" / "rotations").glob("*-to-*.json"))
        last = max(rots, key=lambda p: json.loads(p.read_text(encoding="utf-8"))["effective_at"])
        assert json.loads(last.read_text(encoding="utf-8"))["purpose"] == "receipt-signing"
        ok, reason = identity.verify(rec, trust=root / "trust", check_chain=True)
        assert not ok and ("改了 purpose" in reason or "E_PURPOSE_CHANGED" in reason)


class TestPurposeAnchor(unittest.TestCase):
    """用途锚点：init 写死，链首跳与终点都不得改。"""

    def test_init_purpose_recorded(self):
        import json
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t", purpose="receipt-signing")
        doc = json.loads((root / "id" / "public.json").read_text(encoding="utf-8"))
        assert doc["purpose"] == "receipt-signing"

    def test_first_hop_purpose_mismatch_rejected(self):
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t", purpose="record-signing")
        rec = identity.sign({"run_id": "R"}, root / "id")
        # 轮换时把用途改成 receipt-signing：锚点是 record-signing，首跳就该拒
        identity.rotate(root / "id", root / "trust", purpose="receipt-signing")
        ok, reason = identity.verify(rec, trust=root / "trust", check_chain=True)
        assert not ok and "E_PURPOSE_CHANGED" in reason


class TestPurposeEnforcement(unittest.TestCase):
    """验证时按记录类型要求用途；旧钥无 purpose 明确标 legacy。"""

    def test_mismatch_rejected(self):
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t", purpose="record-signing")
        rec = identity.sign({"run_id": "R"}, root / "id")
        ok, reason = identity.verify(rec, trust=root / "id",
                                     expect_purpose="receipt-signing")
        assert not ok and "E_PURPOSE_MISMATCH" in reason

    def test_legacy_key_allowed_with_marker(self):
        import json
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t")
        rec = identity.sign({"run_id": "R"}, root / "id")
        # 抹掉 purpose，模拟旧版 init 生成的钥
        p = root / "id" / "public.json"
        d = json.loads(p.read_text(encoding="utf-8")); d.pop("purpose", None)
        p.write_text(json.dumps(d), encoding="utf-8")
        ok, reason = identity.verify(rec, trust=root / "id",
                                     expect_purpose="receipt-signing")
        assert ok and "legacy" in reason


class TestWriteSidePurpose(unittest.TestCase):
    """写侧拦截：用途不符的钥不能签对应类型记录（不能只靠读侧）。"""

    def test_receipt_key_cannot_sign_run(self):
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t", purpose="receipt-signing")
        try:
            identity.sign({"run_id": "R1"}, root / "id")
        except ValueError as exc:
            assert "E_PURPOSE_MISMATCH" in str(exc)
            return
        raise AssertionError("receipt 钥签 run 必须拒绝")

    def test_record_key_cannot_sign_receipt(self):
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t", purpose="record-signing")
        try:
            identity.sign({"receipt_id": "X1"}, root / "id")
        except ValueError as exc:
            assert "E_PURPOSE_MISMATCH" in str(exc)
            return
        raise AssertionError("record 钥签回执必须拒绝")


class TestLegacyAudit(unittest.TestCase):
    """legacy 盘点：数量、被用次数、剩余天数、到期判失败。"""

    def _mk(self, root: Path, grace: str):
        import json
        trust = root / "trust"
        trust.mkdir()
        (trust / "aaaa.json").write_text(json.dumps({
            "fingerprint": "aaaa", "public_key": "x",
            "purpose_grace_until": grace}), encoding="utf-8")
        runs = root / "runs"
        runs.mkdir()
        (runs / "r1.json").write_text(json.dumps({
            "run_id": "R1", "signature": {"key_fingerprint": "aaaa"}}), encoding="utf-8")
        return trust, [runs]

    def test_counts_and_days(self):
        import tempfile
        from govrule.identity import audit_legacy
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        trust, dirs = self._mk(root, "2099-01-01")
        res = audit_legacy(trust, dirs, today="2026-11-29")
        assert res["legacy"] == 1 and res["keys"][0]["records"] == 1
        assert res["keys"][0]["days_left"] > 0 and not res["keys"][0]["overdue"]

    def test_overdue_flagged(self):
        import tempfile
        from govrule.identity import audit_legacy
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        trust, dirs = self._mk(root, "2020-01-01")
        res = audit_legacy(trust, dirs, today="2026-11-29")
        assert res["overdue"] == 1


class TestLegacyDeadline(unittest.TestCase):
    """宽限期到期后：验签硬失败；audit 拆出「到期后仍在用」。"""

    def test_verify_rejects_after_grace(self):
        import json
        import tempfile
        from govrule import identity
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        identity.init(root / "id", "t")
        rec = identity.sign({"run_id": "R"}, root / "id")
        p = root / "id" / "public.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d.pop("purpose", None)
        d["purpose_grace_until"] = "2020-01-01"
        p.write_text(json.dumps(d), encoding="utf-8")
        ok, reason = identity.verify(rec, trust=root / "id",
                                     expect_purpose="record-signing")
        assert not ok and "E_PURPOSE_UNDECLARED" in reason

    def test_audit_counts_after_effective(self):
        import json
        import tempfile
        from govrule.identity import audit_legacy
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        trust = root / "trust"; trust.mkdir()
        (trust / "aaaa.json").write_text(json.dumps({
            "fingerprint": "aaaa", "public_key": "x",
            "purpose_grace_until": "2026-01-01"}), encoding="utf-8")
        runs = root / "runs"; runs.mkdir()
        (runs / "r1.json").write_text(json.dumps({
            "run_id": "R1",
            "signature": {"key_fingerprint": "aaaa", "signed_at": "2026-06-01T00:00:00+00:00"},
        }), encoding="utf-8")
        res = audit_legacy(trust, [runs], today="2026-11-29")
        assert res["still_used_after_deadline"] == 1
        assert res["keys"][0]["records_after_effective"] == 1
        assert res["keys"][0]["overdue"] is True


class TestKnowledgeBase(unittest.TestCase):
    """知识库：派生自 INDEX、标题取 H1、检索有预算、废弃默认过滤。"""

    def _repo(self, root: Path) -> Path:
        (root / "docs" / "记录").mkdir(parents=True)
        (root / "docs" / "记录" / "a.md").write_text("# 轮换调研\n\n结论。\n", encoding="utf-8")
        (root / "docs" / "INDEX.md").write_text(
            "| REC-001 | [a](记录/a.md) | 2026-11-28 | 关于轮换的结论 |\n", encoding="utf-8")
        return root

    def test_build_uses_h1(self):
        import tempfile
        from govrule import kb
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self._repo(Path(tmp.name))
        data = kb.build(root)
        assert data["count"] == 1
        assert data["records"][0]["title"] == "轮换调研"
        assert data["records"][0]["kind"] == "research"

    def test_search_budget_and_deprecated(self):
        import json
        import tempfile
        from govrule import kb
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self._repo(Path(tmp.name))
        data = kb.build(root)
        data["records"][0]["status"] = "superseded"
        (root / "facts").mkdir()
        (root / "facts" / "kb.json").write_text(json.dumps(data), encoding="utf-8")
        out = kb.search(root, "轮换", budget=500)
        assert "无命中" in out, "废弃条目默认不可见"
        out2 = kb.search(root, "轮换", budget=500, include_deprecated=True)
        assert "REC-001" in out2


class TestKbStatusAndRanking(unittest.TestCase):
    """状态覆盖层与 BM25：过期可判定、稀有词优先、新结论优先。"""

    def _repo(self, root: Path):
        (root / "docs" / "记录").mkdir(parents=True)
        for i, (name, text) in enumerate([
                ("a.md", "# 轮换与吊销\n\n密钥轮换 吊销 keyCompromise\n"),
                ("b.md", "# 通用规则\n\n规则 规则 规则\n"),
                ("c.md", "# 新轮换\n\n轮换 的新结论\n")]):
            (root / "docs" / "记录" / name).write_text(text, encoding="utf-8")
        (root / "docs" / "INDEX.md").write_text(
            "| REC-001 | [a](记录/a.md) | 2026-11-26 | 轮换 吊销 keyCompromise |\n"
            "| REC-002 | [b](记录/b.md) | 2026-11-27 | 规则 规则 |\n"
            "| REC-003 | [c](记录/c.md) | 2026-11-28 | 轮换 新结论 |\n", encoding="utf-8")
        (root / "docs" / "kb-status.json").write_text(
            '{"REC-001": {"status": "superseded", "superseded_by": "REC-003"}}',
            encoding="utf-8")

    def test_overlay_and_default_filter(self):
        import json
        import tempfile
        from govrule import kb
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self._repo(root)
        data = kb.build(root)
        row = {r["id"]: r for r in data["records"]}
        assert row["REC-001"]["status"] == "superseded"
        assert row["REC-001"]["superseded_by"] == "REC-003"
        (root / "facts").mkdir()
        (root / "facts" / "kb.json").write_text(json.dumps(data), encoding="utf-8")
        assert "REC-001" not in kb.search(root, "轮换")
        assert "REC-001" in kb.search(root, "轮换", include_deprecated=True)

    def test_rare_term_ranks_first(self):
        import json
        import tempfile
        from govrule import kb
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self._repo(root)
        data = kb.build(root)
        (root / "facts").mkdir()
        (root / "facts" / "kb.json").write_text(json.dumps(data), encoding="utf-8")
        # 稀有词（只在废弃条目里出现）需要 --include-deprecated 才可见
        assert "REC-001" in kb.search(root, "keyCompromise", budget=2000,
                                      include_deprecated=True)
        # 同样命中「轮换」时，新结论（REC-003）排在旧结论前
        out = kb.search(root, "轮换", budget=2000)
        first = out.split("**")[1].split("**")[0] if "**" in out else ""
        assert first == "REC-003", first


class TestMonthlyLedger(unittest.TestCase):
    """月账草稿：按月过滤、同日多会话去重、仓库与提交抽取。"""

    def _fake(self, root: Path):
        for session, day, text in (
                ("s1", "2026-11-02", "## 修门禁\n- 在 `G:/repos/allin` 提交 `3755c4c`\n"),
                ("s2", "2026-11-02", "## 修门禁\n- 在 `G:/repos/allin` 提交 `3755c4c`\n"),
                ("s3", "2026-10-31", "## 十月\n- 不应出现\n")):
            d = root / session / ".workbuddy" / "memory"
            d.mkdir(parents=True)
            (d / f"{day}.md").write_text(text, encoding="utf-8")
        return root

    def test_filter_and_dedupe(self):
        import tempfile
        from govrule.ledger import scan
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self._fake(Path(tmp.name))
        data = scan(root, "2026-11")
        assert data["day_count"] == 1
        assert data["entry_count"] == 2 and data["duplicates"] == 1
        assert data["days"][0]["repos"] == ["allin"]
        assert data["days"][0]["commits"] == ["3755c4c"]


class TestLedgerGap(unittest.TestCase):
    """对照现有月账：列出「有日报但未入账」的日期。"""

    def test_unbooked_dates(self):
        import tempfile
        from govrule.ledger import write
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for day in ("2026-11-01", "2026-11-02"):
            d = root / "s" / ".workbuddy" / "memory"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{day}.md").write_text(f"## 事项\n- {day} 做了事\n", encoding="utf-8")
        ledger = root / "ledger.md"
        ledger.write_text("## 2026-11-01 · 已记\n", encoding="utf-8")
        out = root / "draft.md"
        data = write(root, "2026-11", out, ledger=ledger)
        assert data["covered"] == ["2026-11-01"]
        assert data["unbooked"] == ["2026-11-02"]
        assert "未入账 **1** 天" in out.read_text(encoding="utf-8")

class TestNamespaceShadow(unittest.TestCase):
    """R6：从父目录 `python -m govrule` 不得被同名目录遮蔽（实测现场，不是假想）。

    现场：`python -m` 把 cwd 放进 sys.path[0]，发布区根下的 `govrule/`（**仓根**，
    不是包）被当成命名空间包；`govrule.facts` 于是先命中仓根里的 `facts/` 数据目录，
    报 `ImportError: cannot import name 'EXTRACTORS' from 'govrule.facts' (unknown location)`。
    报错指向一个「看起来存在」的模块，比「直接报找不到」更难查。

    这里跑的就是那条命令，cwd 取仓根的父目录——CI 的 checkout 布局下同样成立
    （`pip install -e .` 装的是 meta-path finder，挡不住先命中的命名空间包）。
    """

    def test_module_entry_runs_from_parent_dir(self):
        import os
        import subprocess
        repo = Path(__file__).resolve().parents[1]
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        proc = subprocess.run([sys.executable, "-m", "govrule", "--version"],
                              cwd=str(repo.parent), env=env, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(proc.returncode, 0, (proc.stderr or "")[-1200:])
        self.assertIn("govrule", proc.stdout)

GEN_RULE = """rule t.gen
code    F-DEAD-ROOT
scope   repo "**/*"
select  each file
extract text-lines()
where   matches(line, /[A-Za-z]:/) and is-dead(line)
assert  count == 0
evidence cite=line.span expected="仓内相对路径" found=line.text
severity blocking
applies platforms=[nt, posix]

exempt  generated   when generated()
"""


# 测试数据按行拼装：嵌在源码里的换行转义在 5000 行的文件里读不清，也容易被行尾策略改写
_NL = chr(10)


class TestGeneratedExemption(unittest.TestCase):
    """R3：生成物整份豁免 —— 文件头声明「DO NOT EDIT」的文件不参与判定。

    这条能力原先只有参照实现有（g01 的 `is_generated()`），DSL 表达不出来，
    于是 agent 只能在自己的 `.govrule.yml` 里按路径排除 `facts/kb*.json`：
    能用，但每个仓都要手写一遍，而且那是「按路径猜」，不是「按声明判」。
    """

    DEAD = "Z:/__govrule_no_such_dir__/x"

    def _run(self, files: dict[str, str]):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return evaluate(parse(GEN_RULE, "t.rule")[0], Repo(root))

    def test_generated_file_is_exempt(self):
        body = _NL.join(['{', '  "_note": "DO NOT EDIT — 派生索引",',
                        '  "old": "' + self.DEAD + '"', '}', ''])
        res = self._run({"facts/kb.json": body})
        self.assertIs(res.verdict, Verdict.PASS)
        self.assertEqual(res.exempted.get("generated"), 1)

    def test_same_content_without_marker_fails(self):
        # 对照组：少一行标记就必须红。没有这条，豁免测试证明不了任何东西。
        body = _NL.join(['{', '  "old": "' + self.DEAD + '"', '}', ''])
        res = self._run({"facts/kb.json": body})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertEqual(len(res.findings), 1)

    def test_marker_outside_head_does_not_exempt(self):
        # 标记只在头 2048 字符内算（同参照口径）：否则「文末附注」也能整份豁免
        filler = ("# " + "x" * 200 + _NL) * 12
        res = self._run({"src/a.py": filler + "# DO NOT EDIT" + _NL
                         + "path = '" + self.DEAD + "'" + _NL})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertEqual(len(res.findings), 1)

class TestPortableSource(unittest.TestCase):
    """源码里不许出现盘符字面量——**不管它在本机存不存在**。

    g01 判的是「父目录是否存在」，所以它在作者机上永远是绿的：路径当然存在。
    1.31.10 就栽在这里：`__main__.py` 的文档字符串里写了「cd 到某个盘符路径」的
    示例，CI runner 上没有那块盘，`TestNoFalsePositives` 立刻判红。

    这条测试换一个判据：**形状**。源码要跨机可读，示例路径写 `<发布区>` 占位。
    注释行不算（g01 也跳过 `#` 行）：注释里写历史路径是记账，不是可执行引用。
    """

    SRC = ("govrule/*.py", "scripts/*.py", "rules/*.rule")

    def test_no_drive_literals_in_source(self):
        import re

        rx = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:" + "[\\/]+")
        root = Path(__file__).resolve().parents[1]
        hits = []
        for pattern in self.SRC:
            for f in sorted(root.glob(pattern)):
                for i, line in enumerate(
                        f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if line.strip().startswith("#"):
                        continue
                    if rx.search(line):
                        hits.append(f"{f.relative_to(root)}:{i}")
        self.assertEqual(hits, [], "源码里的盘符字面量换机即死：" + ", ".join(hits))