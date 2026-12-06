"""OWASP MCP Top10 判据族测试（立项落地 v0）：状态如实 + 能红能绿。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from govrule.owasp import STATUS, evaluate


class TestOwaspMcp(unittest.TestCase):
    def test_status_honest(self):
        # 4 covered / 5 partial / 1 gap —— 与映射草案一一对应，不虚报
        from collections import Counter
        c = Counter(v[1] for v in STATUS.values())
        self.assertEqual(c, {"covered": 4, "partial": 5, "gap": 1})
        self.assertEqual(len(STATUS), 10)

    def test_clean_repo_no_findings(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "agent").mkdir()
            (root / "agent" / "plan_approval.py").write_text("# ok\n", encoding="utf-8")
            (root / "agent.contract.yml").write_text("schema: x\n", encoding="utf-8")
            (root.parent / "govrule" / "evidence" / "receipts").mkdir(parents=True, exist_ok=True)
            r = evaluate(root, with_credentials=False)
            self.assertEqual(r["findings"], [])
            self.assertEqual(r["summary"]["mechanizable"], 4)

    def test_missing_audit_surface_is_found(self):
        with tempfile.TemporaryDirectory() as td:
            r = evaluate(Path(td), with_credentials=False)
            codes = [f["id"] for f in r["findings"]]
            self.assertTrue(all(c == "MCP08" for c in codes))
            self.assertGreaterEqual(len(codes), 2)

    def test_credential_detected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "agent").mkdir()
            (root / "agent" / "plan_approval.py").write_text("# ok\n", encoding="utf-8")
            (root / "agent.contract.yml").write_text("schema: x\n", encoding="utf-8")
            (root.parent / "govrule" / "evidence" / "receipts").mkdir(parents=True, exist_ok=True)
            (root / "leak.py").write_text('TOKEN = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"\n',
                                          encoding="utf-8")
            r = evaluate(root)
            self.assertTrue(any(f["id"] == "MCP01" for f in r["findings"]))

    def test_allow_marker_suppresses_fixture(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "agent").mkdir()
            (root / "agent" / "plan_approval.py").write_text("# ok\n", encoding="utf-8")
            (root / "agent.contract.yml").write_text("schema: x\n", encoding="utf-8")
            (root.parent / "govrule" / "evidence" / "receipts").mkdir(parents=True, exist_ok=True)
            (root / "fixture.py").write_text(
                'TOKEN = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"  # gov-credentials: allow\n',
                encoding="utf-8")
            r = evaluate(root)
            self.assertEqual(r["findings"], [])


if __name__ == "__main__":
    unittest.main()
