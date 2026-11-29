"""回执外层改为 in-toto Statement v1（R15）：标准面给工具，业务面给自己。

为什么值得改：回执是这条链上唯一「要给第三方看」的产物。自定格式再自洽，
别人也得先读我们的文档；Statement v1 只有四个规定字段，任何 SLSA / in-toto 工具
都能直接读出「这是什么制品、摘要是什么」。我们自己的字段全部退进 `predicate`，
标准面不再有私货。

规范依据（2026-11-29 直读 spec/v1/statement.md）：
`_type` 恒为 `https://in-toto.io/Statement/v1`；`subject` 每项 **MUST** 带 `digest`，
且「按 digest 匹配，与内容类型无关」；`predicateType` 是 URI；`predicate` 可省。
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from govrule import flow, identity, orders, receipt


def _to_verified(root: Path) -> str:
    """把一张订单推到 verified（deliver 的前一态），返回 order_id。"""
    rec = orders.open_order("交付门禁", root)
    oid = rec["order_id"]
    for event in ("approve", "start", "submit", "verify_pass"):
        ok, detail = orders.move(oid, event, root)
        assert ok, detail
    return oid


class TestInTotoStatement(unittest.TestCase):
    def _receipt(self, root: Path):
        dist = root / "dist"
        dist.mkdir()
        art = dist / "pkg-1.0.0.whl"
        art.write_bytes(b"wheel-bytes")
        rec = receipt.build("pkg", "1.0.0", [art], "pypi", fetch_index=False)
        return rec, hashlib.sha256(b"wheel-bytes").hexdigest()

    def test_statement_shape(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rec, sha = self._receipt(Path(tmp.name))
        # 顶层只允许这五个键：四个是规范规定的，schema 是我们自己的路由/版本标记
        self.assertEqual(set(rec), {"schema", "_type", "subject", "predicateType", "predicate"})
        self.assertEqual(rec["_type"], receipt.STATEMENT_TYPE)
        self.assertEqual(rec["predicateType"], receipt.PREDICATE_TYPE)
        self.assertEqual(rec["subject"],
                         [{"name": "pkg-1.0.0.whl", "digest": {"sha256": sha}}])
        self.assertEqual(rec["predicate"]["package"], "pkg")
        self.assertEqual(rec["predicate"]["artifacts"][0]["bytes"], 11)

    def test_write_uses_predicate_receipt_id(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec, _ = self._receipt(root)
        out = receipt.write(rec, root / "evidence")
        # 文件名曾经直接下标 receipt['receipt_id']，换格式即 KeyError——这条锁住它
        self.assertEqual(out.stem, rec["predicate"]["receipt_id"])
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["schema"], receipt.SCHEMA)

    def test_v2_receipts_still_readable(self):
        v2 = {"schema": "govrule/receipt/v2", "receipt_id": "old",
              "subject": {"package": "pkg", "version": "0.9.0",
                          "artifacts": [{"file": "a.whl", "sha256": "0" * 64}]}}
        self.assertEqual(receipt.receipt_id(v2), "old")
        self.assertEqual(receipt.package_version(v2), ("pkg", "0.9.0"))
        self.assertEqual(len(receipt.artifacts(v2)), 1)
        self.assertEqual(receipt.body(v2), v2)

    def test_flow_reads_v3_receipt(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rec, sha = self._receipt(Path(tmp.name))
        rec["predicate"]["links"] = {"run_id": "r-1", "order_id": "o-1"}
        evs = flow.events_from_receipt(rec)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["kind"], "deliver")
        self.assertEqual(evs[0]["target"], {"path": "pkg-1.0.0.whl", "revision": sha})
        self.assertEqual(evs[0]["receipt_id"], rec["predicate"]["receipt_id"])

    def test_orders_accepts_v3_receipt(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        receipts = root / "receipts"
        receipts.mkdir()
        oid = _to_verified(root)
        (receipts / "r9.json").write_text(json.dumps({
            "schema": "govrule/receipt/v3", "_type": receipt.STATEMENT_TYPE,
            "subject": [{"name": "pkg-1.0.0.whl", "digest": {"sha256": "0" * 64}}],
            "predicateType": receipt.PREDICATE_TYPE,
            "predicate": {"receipt_id": "r9", "package": "pkg", "version": "1.0.0",
                          "links": {"order_id": oid}, "artifacts": []},
        }), encoding="utf-8")
        ok, rec = orders.move(oid, "deliver", root, receipt="r9", receipt_dir=receipts)
        self.assertTrue(ok, rec)
        self.assertEqual(rec["receipts"][0]["receipt_id"], "r9")
        self.assertEqual(rec["receipts"][0]["package"], "pkg")

    def test_signature_lands_in_predicate(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rec, _ = self._receipt(root)
        identity.init(root / "id", "tester", purpose="receipt-signing")
        signed = identity.sign(rec, root / "id")
        # actor 必须在 predicate 里（顶层留给 Statement），且签名能验过
        self.assertNotIn("actor", signed)
        self.assertTrue(signed["predicate"]["actor"]["verified"])
        ok, why = identity.verify(signed, trust=root / "id" / "public.json",
                                  expect_purpose="receipt-signing")
        self.assertTrue(ok, why)
