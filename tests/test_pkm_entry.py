"""pkm.entry-boundary 断言测试（PKM 拆解 S1）。

负向夹具按判据逐类覆盖：缺字段 / 资产不存在 / kind 词表 / freshness·expires 口径 /
toolkit 缺失 / 无声明=SKIP。核心一条：**声明了不存在的资产必须被抓**——
否则「声明自持」就成了又一份不管用的说法。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from govrule.domains import ObjectRef  # noqa: F401  (保持导入一致性检查)
from govrule.evaluator import evaluate
from govrule.facts import Repo
from govrule.parser import parse
from govrule.values import Verdict

RULE = """
rule t.pkm
code    F-PKM-ENTRY
scope   repo "pkm.entry.yml"
assert  pkm_entry(files("pkm.entry.yml"))
evidence cite=line.span expected="结构契约" found=line.text
severity blocking
"""

GOOD = """schema: pkm/entry/v0
repo: demo
role: 演示仓
owner: SIWPAN
assets:
  - path: docs/INDEX.md
    kind: index
    freshness: generated
    expires: never
knowledge:
  toolkit: none
"""


def _run(files: dict[str, str]):
    import shutil
    tmp = tempfile.mkdtemp()
    try:
        root = Path(tmp)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
        rule = parse(RULE, "t.rule")[0]
        return evaluate(rule, Repo(root))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _files(entry: str | None) -> dict[str, str]:
    base = {"docs/INDEX.md": "# idx\n"}
    if entry is not None:
        base["pkm.entry.yml"] = entry
    return base


class TestPkmEntry(unittest.TestCase):
    def test_valid_passes(self):
        res = _run(_files(GOOD))
        self.assertIs(res.verdict, Verdict.PASS, res.findings and res.findings[0].message)

    def test_no_entry_is_skip(self):
        res = _run(_files(None))
        self.assertIs(res.verdict, Verdict.SKIP)

    def test_missing_required_field(self):
        bad = GOOD.replace("owner: SIWPAN\n", "")
        res = _run(_files(bad))
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("owner", res.findings[0].message)

    def test_bad_schema(self):
        res = _run(_files(GOOD.replace("pkm/entry/v0", "pkm/entry/v9")))
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("schema", res.findings[0].message)

    def test_asset_must_exist(self):
        # 核心负向：声明了仓内不存在的资产 —— 必须抓
        bad = GOOD.replace("docs/INDEX.md", "docs/NO-SUCH-FILE.md")
        res = _run(_files(bad))
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("不存在", res.findings[0].message)

    def test_bad_kind(self):
        res = _run(_files(GOOD.replace("kind: index", "kind: no-such")))
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("kind", res.findings[0].message)

    def test_bad_freshness(self):
        res = _run(_files(GOOD.replace("freshness: generated", "freshness: weekly")))
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("freshness", res.findings[0].message)

    def test_bad_expires(self):
        res = _run(_files(GOOD.replace("expires: never", "expires: someday")))
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("expires", res.findings[0].message)

    def test_missing_toolkit(self):
        bad = GOOD.replace("knowledge:\n  toolkit: none\n", "")
        res = _run(_files(bad))
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("toolkit", res.findings[0].message)

    def test_external_toolkit_accepted(self):
        good = GOOD.replace("toolkit: none", "toolkit: external:/d/projects/repos/kb")
        res = _run(_files(good))
        self.assertIs(res.verdict, Verdict.PASS, res.findings and res.findings[0].message)

    def test_glob_asset_accepted(self):
        good = GOOD.replace("- path: docs/INDEX.md", "- path: docs/**/*.md")
        res = _run(_files(good))
        self.assertIs(res.verdict, Verdict.PASS, res.findings and res.findings[0].message)


if __name__ == "__main__":
    unittest.main()
