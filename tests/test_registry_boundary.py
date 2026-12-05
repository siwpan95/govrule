"""agent.registry-boundary 断言的结构契约测试（SPEC-003 §3）。

负向夹具按验收判据逐类覆盖：缺文件 / schema 漂移 / tokens 空 / 缺字段 /
digest 口径（前缀与长度）/ size 双闸 / kind 词表 / id 自洽 / id 重复 /
superseded 缺 superseded_by / source 格式。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from govrule.evaluator import evaluate
from govrule.facts import Repo
from govrule.parser import parse
from govrule.values import Verdict

RULE = """
rule t.registry
code    F-AGENT-REGISTRY
scope   repo "tnt-registry.yml"
assert  registry_boundary(files("tnt-registry.yml"))
evidence cite=line.span expected="结构契约" found=line.text
severity blocking
"""

GOOD_TOKEN = """
  - id: "govrule:rules/x.rule#32d88da8ec24"
    digest: "sha256:32d88da8ec24f3e82eec5b3d307baae5d3d92654ae7dc0a315f1a2decaa4858e"
    size: 597
    kind: rule
    domain: repo
    source: "govrule@1cf9110:rules/x.rule"
    status: active
"""


def _run(files: dict[str, str]):
    # TemporaryDirectory 对象若无人持有，函数返回即被 GC 删目录 —— Repo 拿到的
    # root 会变成空壳（实测 13 例全「缺文件」的根因）。mkdtemp + 显式清理。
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


def _registry(tokens_yaml: str, schema: str = "tnt/registry/v0") -> str:
    return f"schema: {schema}\ntokens:\n{tokens_yaml}"


class TestRegistryBoundary(unittest.TestCase):
    def test_valid_registry_passes(self):
        res = _run({"tnt-registry.yml": _registry(GOOD_TOKEN)})
        self.assertIs(res.verdict, Verdict.PASS, res.findings and res.findings[0].found)

    def test_missing_registry_is_skip_not_fail(self):
        # 空 scope = 判据不适用（observed_contract 同款）：只有 agent 声明持有
        # registry，别的仓没有这文件是常态。agent 侧缺失由执行面兜底（T1）。
        res = _run({})
        self.assertIs(res.verdict, Verdict.SKIP)

    def test_bad_schema_fails(self):
        res = _run({"tnt-registry.yml": _registry(GOOD_TOKEN, schema="tnt/registry/v9")})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("schema", res.findings[0].message)

    def test_empty_tokens_fails(self):
        res = _run({"tnt-registry.yml": _registry("")})
        self.assertIs(res.verdict, Verdict.FAIL)

    def test_missing_field_fails(self):
        bad = GOOD_TOKEN.replace('    size: 597\n', "")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("size", res.findings[0].message)

    def test_digest_without_algo_prefix_fails(self):
        bad = GOOD_TOKEN.replace("sha256:32d88da8ec24", "32d88da8ec24")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("sha256", res.findings[0].message)

    def test_digest_wrong_length_fails(self):
        bad = GOOD_TOKEN.replace("32d88da8ec24f3e82eec5b3d307baae5d3d92654ae7dc0a315f1a2decaa4858e",
                                 "32d88da8")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("64", res.findings[0].message)

    def test_bad_size_fails(self):
        bad = GOOD_TOKEN.replace("size: 597", "size: 0")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("size", res.findings[0].message)

    def test_kind_outside_vocabulary_fails(self):
        bad = GOOD_TOKEN.replace("kind: rule", "kind: no-such-kind")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("kind", res.findings[0].message)

    def test_domain_outside_vocabulary_fails(self):
        bad = GOOD_TOKEN.replace("domain: repo", "domain: no-such-domain")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("domain", res.findings[0].message)

    def test_id_digest_mismatch_fails(self):
        bad = GOOD_TOKEN.replace("#32d88da8ec24", "#000000000000")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("自洽", res.findings[0].message)

    def test_duplicate_id_fails(self):
        res = _run({"tnt-registry.yml": _registry(GOOD_TOKEN + GOOD_TOKEN)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("重复", res.findings[0].message)

    def test_source_bad_format_fails(self):
        bad = GOOD_TOKEN.replace("govrule@1cf9110:rules/x.rule", "govrule-rules-x.rule")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("source", res.findings[0].message)

    def test_superseded_without_by_fails(self):
        bad = GOOD_TOKEN.replace("status: active", "status: superseded")
        res = _run({"tnt-registry.yml": _registry(bad)})
        self.assertIs(res.verdict, Verdict.FAIL)
        self.assertIn("superseded_by", res.findings[0].message)

    def test_superseded_with_by_passes(self):
        good = GOOD_TOKEN.replace("status: active",
                                  "status: superseded\n    superseded_by: \"govrule:rules/y.rule#aaaaaaaaaaaa\"")
        res = _run({"tnt-registry.yml": _registry(good)})
        self.assertIs(res.verdict, Verdict.PASS, res.findings and res.findings[0].found)

    def test_unparseable_yaml_fails(self):
        res = _run({"tnt-registry.yml": "schema: [unclosed"})
        self.assertIs(res.verdict, Verdict.FAIL)


if __name__ == "__main__":
    unittest.main()
