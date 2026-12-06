"""双通道补丁 1 收口：action.gate 判据测试（能红能绿）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from govrule.action_gate import ALLOWED_ACTIONS, RISKS, SCHEMA, check
from govrule.astnodes import Rule, StructuredAssert
from govrule.evaluator import RuleResult

GOOD = {
    "schema": SCHEMA, "id": "run-001-step", "action": "govrule.run",
    "args": {"cmd": "check"}, "target": "govrule", "risk": "read",
    "evidence": [{"source": "spec-004", "digest": "sha256:abc"}],
    "stop": "wait-approval",
}


def _run(proposals: dict[str, dict]) -> RuleResult:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for name, data in proposals.items():
            (root / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        files = sorted(str(p.relative_to(root)) for p in root.glob("*.proposal.json"))
        from govrule.astnodes import Call
        rule = Rule(rule_id="action.gate", line=1,
                    assertion=StructuredAssert("action_gate",
                                               (Call("files", ("**/*.proposal.json",)),)))
        class Repo:
            read = staticmethod(lambda f: (root / f).read_text(encoding="utf-8"))
        return check(rule, Repo(), files)


class TestActionGate(unittest.TestCase):
    def test_good_proposal_passes(self):
        r = _run({"good.proposal.json": GOOD})
        self.assertEqual(r.verdict.value, "pass")
        self.assertEqual(r.scanned, 1)

    def test_unknown_action_fails(self):
        bad = dict(GOOD, action="rm_everything")
        r = _run({"bad.proposal.json": bad})
        self.assertEqual(r.verdict.value, "fail")
        self.assertIn("allowlist", r.findings[0].message)

    def test_unknown_risk_fails(self):
        r = _run({"bad.proposal.json": dict(GOOD, risk="lol")})
        self.assertEqual(r.verdict.value, "fail")

    def test_wild_pointer_target_fails(self):
        r = _run({"bad.proposal.json": dict(GOOD, target="")})
        self.assertEqual(r.verdict.value, "fail")

    def test_stop_execute_fails(self):
        r = _run({"bad.proposal.json": dict(GOOD, stop="execute-now")})
        self.assertEqual(r.verdict.value, "fail")

    def test_evidence_missing_digest_fails(self):
        r = _run({"bad.proposal.json": dict(GOOD, evidence=[{"source": "x"}])})
        self.assertEqual(r.verdict.value, "fail")

    def test_no_proposal_skips(self):
        r = _run({})
        self.assertEqual(r.scanned, 0)
        self.assertEqual(r.verdict.value, "pass")


if __name__ == "__main__":
    unittest.main()
