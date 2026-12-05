"""P1-2 artifact envelope：receipt 的 status / failure_modes 行为测试。

铁律：status 由 verification **自动汇总**（不手填）；failure_modes 只记**实际观测到**的
失败模式。这两个字段让回执自带「交付到了什么程度、哪一环出过问题」，
而不是一句「已验证」。
"""

from __future__ import annotations

import unittest

from govrule import receipt


def _ver(ok=True, phase="publish", verifier="index", detail=None):
    v = {"phase": phase, "verifier": verifier, "cmd": "x", "observed": "y", "ok": ok}
    if detail:
        v["detail"] = detail
    return v


class TestDeliveryStatus(unittest.TestCase):
    def test_no_verifications_is_published(self):
        self.assertEqual(receipt._delivery_status([]), "published")

    def test_all_ok_is_verified(self):
        self.assertEqual(receipt._delivery_status([_ver(), _ver()]), "verified")

    def test_some_bad_is_degraded(self):
        self.assertEqual(receipt._delivery_status([_ver(), _ver(ok=False)]), "degraded")

    def test_all_bad_is_failed(self):
        self.assertEqual(receipt._delivery_status([_ver(ok=False)]), "failed")


class TestFailureModes(unittest.TestCase):
    def test_clean_has_empty_modes(self):
        self.assertEqual(receipt._failure_modes([_ver()]), [])

    def test_index_lag_detected(self):
        modes = receipt._failure_modes([
            _ver(ok=False, detail={"not_on_index": ["a.whl"]}),
        ])
        self.assertEqual(modes[0]["mode"], "index-lag")
        self.assertEqual(modes[0]["evidence"], {"not_on_index": ["a.whl"]})

    def test_digest_mismatch_detected(self):
        modes = receipt._failure_modes([
            _ver(ok=False, detail={"digest_mismatch": ["b.whl"]}),
        ])
        self.assertIn("digest-mismatch", [m["mode"] for m in modes])

    def test_both_modes_in_one_failure(self):
        modes = receipt._failure_modes([
            _ver(ok=False, detail={"not_on_index": ["x"], "digest_mismatch": ["y"]}),
        ])
        self.assertEqual(sorted(m["mode"] for m in modes), ["digest-mismatch", "index-lag"])

    def test_ok_verification_contributes_nothing(self):
        modes = receipt._failure_modes([
            _ver(ok=True, detail={"not_on_index": ["ignored"]}),
        ])
        self.assertEqual(modes, [])


if __name__ == "__main__":
    unittest.main()
