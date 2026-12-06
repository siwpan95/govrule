"""P1-4：prose 判据的单元测试 + gold 集成验收。

验收口径（2026-12-06 实测定档）：
* bad 召回 >= 15/16（94%）——g010 是「50 字 3 句读」的边界拖沓，判据不为一棵树放弃森林；
* good 误报 == 0/16——「一下一下」这类量词叠用必须放过。
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from govrule.prose import check_text

GOLD = Path(__file__).resolve().parents[2] / "ai-dacao" / "eval" / "gold.jsonl"


class TestProseRules(unittest.TestCase):
    def test_t1_no_punct(self):
        codes = [f["code"] for f in check_text("天黑了灯亮了人走了屋子空了桌子还在椅子还在杯子还在")]
        self.assertIn("T1-no-punct", codes)

    def test_t2_dup_char(self):
        codes = [f["code"] for f in check_text("他他他走进走进屋里屋里，看看看见桌上上上有一封封封信。")]
        self.assertIn("T2-dup-char", codes)

    def test_t2_allows_liangci_repeat(self):
        # 「一下一下」是正常修辞，只出现 2 次
        self.assertEqual(check_text("绳子打在地上，一下一下。"), [])

    def test_t3_jargon(self):
        codes = [f["code"] for f in check_text(
            "这个方案我们需要拉齐一下颗粒度，打通底层逻辑，形成闭环，赋能业务，沉淀方法论。")]
        self.assertIn("T3-jargon", codes)

    def test_t4_step_list(self):
        codes = [f["code"] for f in check_text(
            "第一步调研第二步分析第三步设计第四步开发第五步测试第六步上线。")]
        self.assertIn("T4-step-list", codes)

    def test_t5_dup_sentence(self):
        codes = [f["code"] for f in check_text("今天天气不错。今天天气不错。今天天气不错。今天天气不错。")]
        self.assertIn("T5-dup-sentence", codes)

    def test_t6_choppy(self):
        codes = [f["code"] for f in check_text("她走了。他坐下。天黑了。灯亮了。饭凉了。")]
        self.assertIn("T6-choppy", codes)

    def test_t7_connector(self):
        codes = [f["code"] for f in check_text(
            "他走进屋里然后坐下然后拿起杯子然后喝了一口然后放下然后看向窗外。")]
        self.assertIn("T7-connector", codes)

    def test_t8_net_slang(self):
        codes = [f["code"] for f in check_text("打工人为什么还在茶水间？因为产品经理又加了两个字。不用 token，真香。")]
        self.assertIn("T8-net-slang", codes)

    def test_clean_text_passes(self):
        self.assertEqual(check_text(
            "雨停在傍晚，屋檐还在滴水。他把伞收拢，靠在门边，听见屋里有人翻动书页。"), [])


class TestGoldIntegration(unittest.TestCase):
    @unittest.skipUnless(GOLD.is_file(), "gold.jsonl 不在场")
    def test_gold_recall_and_precision(self):
        rows = [json.loads(l) for l in GOLD.read_text(encoding="utf-8").splitlines() if l.strip()]
        bad_hit = sum(1 for r in rows if r["label"] == "bad" and check_text(r["text"]))
        good_fp = sum(1 for r in rows if r["label"] == "good" and check_text(r["text"]))
        n_bad = sum(1 for r in rows if r["label"] == "bad")
        n_good = sum(1 for r in rows if r["label"] == "good")
        self.assertGreaterEqual(bad_hit, 15, f"bad 召回不足：{bad_hit}/{n_bad}")
        self.assertEqual(good_fp, 0, f"good 误报：{good_fp}/{n_good}")


if __name__ == "__main__":
    unittest.main()
