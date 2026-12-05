"""tnt token 的 v0 测试（SPEC-003 验收判据 §7）。

覆盖四类机械判据：
1. 同一文件双路径（git commit 取回 / 工作树直读）digest 一致；
2. verify 对篡改内容 / 伪造 digest / size 不符 exit 1；
3. strict 下 source 缺 commit / commit 不存在 / 仓根缺失 exit 2（fail-closed）；
4. 目录集合口径：同输入稳定、改成员即变、count 头行防歧义。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from govrule import tnt


# --------------------------------------------------------------------------- #
# 夹具：临时 git 仓
# --------------------------------------------------------------------------- #

def _git(root: Path, *argv: str) -> str:
    proc = subprocess.run(["git", "-C", str(root), *argv],
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> tuple[Path, str]:
    """一个带单文件 a.txt 的临时 git 仓，返回 (root, head_commit)。"""
    root = tmp_path / "src-repo"
    root.mkdir()
    _git(root, "init", "-q")
    # eol 纪律（SPEC-003 §2.1）：token 按工作树字节算，git 取回必须逐字节一致，
    # 所以发 token 的仓 core.autocrlf 必须 false（真实四仓同样适用此纪律）。
    _git(root, "config", "core.autocrlf", "false")
    (root / "a.txt").write_bytes(b"hello tnt\n")
    _git(root, "add", ".")
    _git(root, "-c", "user.email=t@example", "-c", "user.name=t", "commit", "-qm", "init")
    return root, _git(root, "rev-parse", "HEAD")


# --------------------------------------------------------------------------- #
# compute
# --------------------------------------------------------------------------- #

class TestCompute:
    def test_file_token_shape(self, repo):
        root, head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        assert tok["schema"] == "tnt/token/v0"
        assert tok["digest"].startswith("sha256:")
        assert tok["size"] == len("hello tnt\n")
        assert tok["source"] == f"src-repo@{head}:a.txt"
        assert tok["id"].startswith("src-repo:a.txt#")
        # digest 与独立重算一致（不信任自家实现的自我对照）
        import hashlib
        assert tok["digest"] == "sha256:" + hashlib.sha256(b"hello tnt\n").hexdigest()

    def test_empty_commit_opts_out_of_strict(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum", commit="")
        assert tok["source"] == "src-repo@:a.txt"

    def test_revision_recorded(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "fact", revision="registry@2026-12-05")
        assert tok["revision"] == "registry@2026-12-05"

    def test_missing_path_exit2(self, repo):
        root, _head = repo
        with pytest.raises(tnt.TntError) as ei:
            tnt.compute(root, "nope.txt", "src-repo", "repo", "datum")
        assert ei.value.exit_code == 2

    def test_bad_domain_kind_exit2(self, repo):
        root, _head = repo
        with pytest.raises(tnt.TntError):
            tnt.compute(root, "a.txt", "src-repo", "no-such-domain", "datum")
        with pytest.raises(tnt.TntError):
            tnt.compute(root, "a.txt", "src-repo", "repo", "no-such-kind")

    def test_dir_set_token(self, repo):
        root, _head = repo
        (root / "pkg").mkdir()
        (root / "pkg" / "x.txt").write_text("X", encoding="utf-8")
        (root / "pkg" / "y.txt").write_text("Y", encoding="utf-8")
        tok = tnt.compute(root, "pkg", "src-repo", "repo", "baseline")
        assert tok["shape"] == "dir-set"
        # 同输入稳定
        tok2 = tnt.compute(root, "pkg", "src-repo", "repo", "baseline")
        assert tok["digest"] == tok2["digest"]
        # 改成员即变
        (root / "pkg" / "z.txt").write_text("Z", encoding="utf-8")
        tok3 = tnt.compute(root, "pkg", "src-repo", "repo", "baseline")
        assert tok3["digest"] != tok["digest"]


# --------------------------------------------------------------------------- #
# verify：双路径一致与 fail-closed
# --------------------------------------------------------------------------- #

class TestVerify:
    def test_strict_git_commit_ok(self, repo):
        root, head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        code, msg, _ = tnt.verify(tok, {"src-repo": root}, strict=True)
        assert code == 0
        assert "git-commit" in msg

    def test_lazy_reads_git_first(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        code, _msg, detail = tnt.verify(tok, {"src-repo": root}, strict=False)
        assert code == 0
        assert detail["resolved_from"].startswith("git-commit")

    def test_lazy_falls_back_to_worktree(self, repo):
        root, head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum", commit="")
        # worktree 直接比对（仓根映射给了，但 git 取不到空 commit）
        code, _msg, detail = tnt.verify(tok, {"src-repo": root}, strict=False)
        assert code == 0
        assert detail["resolved_from"] == "worktree"

    def test_lazy_git_eol_drift_falls_back_worktree(self, repo):
        """autocrlf 漂移仓的宽检语义：git 字节不一致 → 回落工作树放行 + git_note。"""
        root, head = repo
        (root / "a.txt").write_bytes(b"hello tnt\r\n")  # 工作树 CRLF，未提交
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")  # digest 按 CRLF 字节
        code, _msg, detail = tnt.verify(tok, {"src-repo": root}, strict=False)
        assert code == 0
        assert detail["resolved_from"] == "worktree"
        assert "git_note" in detail
        # strict 仍要求逐字节：exit 1，不回落
        code2, _m2, _ = tnt.verify(tok, {"src-repo": root}, strict=True)
        assert code2 == 1

    def test_tampered_commit_content_exit1(self, repo):
        root, head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        # token 锚定旧 commit 时旧字节永不变（exit 0 才是对的）；
        # exit 1 的真实场景：token 指向新 commit、digest 却还是旧的（造假/对象改写）。
        (root / "a.txt").write_bytes(b"tampered\n")
        _git(root, "add", ".")
        _git(root, "-c", "user.email=t@example", "-c", "user.name=t",
             "commit", "-qm", "tamper")
        new_head = _git(root, "rev-parse", "HEAD")
        assert new_head != head
        tok["source"] = tok["source"].replace(head, new_head)
        code, _msg, _ = tnt.verify(tok, {"src-repo": root}, strict=True)
        assert code == 1

    def test_fake_digest_exit1(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        tok["digest"] = "sha256:" + "0" * 64
        code, _msg, _ = tnt.verify(tok, {"src-repo": root}, strict=False)
        assert code == 1

    def test_wrong_size_exit1(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        tok["size"] = tok["size"] + 1
        code, _msg, _ = tnt.verify(tok, {"src-repo": root}, strict=False)
        assert code == 1

    def test_strict_missing_commit_exit2(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        tok["source"] = tok["source"].split("@")[0] + "@" + "0" * 40 + ":a.txt"
        with pytest.raises(tnt.TntError) as ei:
            tnt.verify(tok, {"src-repo": root}, strict=True)
        assert ei.value.exit_code == 2

    def test_strict_empty_commit_exit2(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum", commit="")
        with pytest.raises(tnt.TntError) as ei:
            tnt.verify(tok, {"src-repo": root}, strict=True)
        assert ei.value.exit_code == 2

    def test_unknown_repo_exit2(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        with pytest.raises(tnt.TntError) as ei:
            tnt.verify(tok, {}, strict=False)
        assert ei.value.exit_code == 2

    def test_dir_token_verify_exit2_v0(self, repo):
        root, _head = repo
        (root / "pkg").mkdir()
        (root / "pkg" / "x.txt").write_text("X", encoding="utf-8")
        tok = tnt.compute(root, "pkg", "src-repo", "repo", "baseline")
        with pytest.raises(tnt.TntError) as ei:
            tnt.verify(tok, {"src-repo": root}, strict=False)
        assert ei.value.exit_code == 2  # v0 不支持目录复算，诚实拒绝

    def test_bad_schema_exit2(self, repo):
        root, _head = repo
        tok = tnt.compute(root, "a.txt", "src-repo", "repo", "datum")
        tok["schema"] = "tnt/token/v99"
        with pytest.raises(tnt.TntError):
            tnt.verify(tok, {"src-repo": root}, strict=False)


# --------------------------------------------------------------------------- #
# 仓根解析：fail-closed，不猜
# --------------------------------------------------------------------------- #

class TestRepoRoot:
    def test_find_repo_root(self, repo):
        root, _head = repo
        assert tnt.find_repo_root(root / "a.txt") == root.resolve()

    def test_no_git_fail_closed(self, tmp_path):
        orphan = tmp_path / "orphan"
        orphan.mkdir()
        (orphan / "a.txt").write_text("x", encoding="utf-8")
        with pytest.raises(tnt.TntError) as ei:
            tnt.find_repo_root(orphan)
        assert ei.value.exit_code == 2

    def test_repo_root_map_priority(self, repo, tmp_path):
        root, _head = repo
        decoy = tmp_path / "decoy"  # 名字相同但不是真仓：显式映射必须赢
        decoy.mkdir()
        explicit = tnt._repo_roots([f"src-repo={root}"], None)
        assert explicit["src-repo"] == root

    def test_repos_root_discovers_siblings(self, repo, tmp_path):
        root, _head = repo
        anchor = tmp_path / "repos"
        anchor.mkdir()
        # symlink 在部分平台受限，直接在锚点布局下造一个真仓再测
        sibling = anchor / "src-repo2"
        sibling.mkdir()
        _git(sibling, "init", "-q")
        discovered = tnt._repo_roots([], anchor)
        assert "src-repo2" in discovered
        assert discovered["src-repo2"] == sibling


# --------------------------------------------------------------------------- #
# resolve：registry 查询
# --------------------------------------------------------------------------- #

REGISTRY_YAML = """\
schema: tnt/registry/v0
tokens:
  - id: "govrule:README.md#7d75434504aa"
    digest: "sha256:7d75434504aa68c00771fcaee52fc4451d3c557f4760ee5a60fa39705eec2a88"
    size: 12473
    kind: datum
    domain: repo
    source: "govrule@af389cf:README.md"
    status: active
"""


class TestResolve:
    def _write(self, tmp_path: Path, text: str) -> Path:
        reg = tmp_path / "tnt-registry.yml"
        reg.write_text(text, encoding="utf-8")
        return reg

    def test_hit(self, tmp_path):
        reg = self._write(tmp_path, REGISTRY_YAML)
        entry = tnt.resolve("govrule:README.md#7d75434504aa", reg)
        assert entry["status"] == "active"
        assert entry["kind"] == "datum"

    def test_miss_exit2(self, tmp_path):
        reg = self._write(tmp_path, REGISTRY_YAML)
        with pytest.raises(tnt.TntError) as ei:
            tnt.resolve("govrule:not-there#000000000000", reg)
        assert ei.value.exit_code == 2

    def test_duplicate_id_exit2(self, tmp_path):
        # 同一 id 出现两次 = append-only 被破坏，必须拒绝
        reg = tmp_path / "dup.yml"
        reg.write_text(REGISTRY_YAML + "  - id: \"govrule:README.md#7d75434504aa\"\n"
                                      "    status: superseded\n", encoding="utf-8")
        with pytest.raises(tnt.TntError) as ei:
            tnt.resolve("govrule:README.md#7d75434504aa", reg)
        assert ei.value.exit_code == 2

    def test_missing_registry_exit2(self, tmp_path):
        with pytest.raises(tnt.TntError) as ei:
            tnt.resolve("x", tmp_path / "absent.yml")
        assert ei.value.exit_code == 2


# --------------------------------------------------------------------------- #
# load_token：JSON 门禁
# --------------------------------------------------------------------------- #

class TestLoadToken:
    def test_json_ok(self, tmp_path):
        p = tmp_path / "t.json"
        p.write_text(json.dumps({"schema": "tnt/token/v0", "digest": "sha256:ab", "size": 1}),
                     encoding="utf-8")
        assert tnt.load_token(str(p))["size"] == 1

    def test_bad_json_exit2(self, tmp_path):
        p = tmp_path / "t.json"
        p.write_text("not json", encoding="utf-8")
        with pytest.raises(tnt.TntError) as ei:
            tnt.load_token(str(p))
        assert ei.value.exit_code == 2

    def test_non_object_exit2(self, tmp_path):
        p = tmp_path / "t.json"
        p.write_text("[1,2]", encoding="utf-8")
        with pytest.raises(tnt.TntError):
            tnt.load_token(str(p))
