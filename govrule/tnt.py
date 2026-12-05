"""tnt —— 四仓 token 的最小寻址单元（v0，SPEC-003）。

tnt token = 四仓间流通数据的最小寻址单元。一个 token 承诺：给定 digest + size，
从 source 解引用得到的字节与摘要逐字节一致。

设计依据（详见 docs/规范/SPEC-003-tnt四仓token规范.md）：

* digest 从字节算，禁止手填（in-toto 按 digest 匹配；SPEC-007 BOM「机器现场读取」同款）；
* 算法显式进 digest 值（``sha256:``）—— Git OID「算法不在字符串里」是反面教材，
  事后补算法的迁移之痛在 git 的 hash-function-transition 文档里有完整记录；
* size 必填（OCI descriptor 三必填之一）：摘要对了但字节数不对的截断，双闸才拦得住；
* 内容本体永远留源仓 git（git 即内容寻址存储），token 是引用不是拷贝，
  副本只是缓存 —— 这就是「引用即 digest + 按需取回」的 v0 形态；
* 目录 token 用集合清单口径：排序后的 (path, digest, size) 逐行拼接再哈希，
  学 Git tree「父摘要由子摘要列表构造」；v0 的 verify 只支持单文件 token，
  目录 token 复算留给 T1（诚实优于假装）。

退出码沿用本包词汇：0 OK / 1 校验不一致 / 2 用法或环境错。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

SCHEMA = "tnt/token/v0"

#: 域词表：对齐 SPEC-002 §3.2，外加 control（agent 自身治理面）。
DOMAINS = ("repo", "docs", "release", "asset", "contract", "control")

#: 类别词表：跨仓流通的数据单元才发 token（粒度纪律）；datum 是兜底的数据类。
KINDS = ("rule", "fact", "evidence", "verdict", "contract",
         "capability", "kb-record", "baseline", "bom", "receipt", "datum")

EXIT_OK = 0
EXIT_MISMATCH = 1
EXIT_ENV = 2


class TntError(Exception):
    """带退出码的 tnt 错误：exit 0/1/2 词汇，CLI 层直接 SystemExit(code)。"""

    def __init__(self, exit_code: int, message: str):
        super().__init__(message)
        self.exit_code = exit_code
        self.message = message


# --------------------------------------------------------------------------- #
# 摘要原语
# --------------------------------------------------------------------------- #

def digest_bytes(data: bytes) -> tuple[str, int]:
    """(digest, size) 二元组：算法显式进值，size 进契约。"""
    return f"sha256:{hashlib.sha256(data).hexdigest()}", len(data)


def _digest_listing(entries: list[tuple[str, str, int]]) -> tuple[str, int]:
    """目录集合口径：count 头行 + 排序后的 path/digest/size 逐行，拼字节再哈希。

    头行带成员数：光看逐行拼接连拼边界都说不清，count 是防歧义的最低成本。
    """
    lines = [f"count:{len(entries)}"] + [f"{p} {d} {s}" for p, d, s in entries]
    return digest_bytes("\n".join(lines).encode("utf-8"))


# --------------------------------------------------------------------------- #
# 仓根与 git 取回
# --------------------------------------------------------------------------- #

def find_repo_root(start: Path) -> Path:
    """从 start 向上找 .git —— 找不到就 fail-closed（exit 2），绝不猜。

    教训来自 allin-governance govlib.repo_root 的旧实现：回落到包位置
    会「不报错地判另一棵树」。这里宁可 exit 2。
    """
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    raise TntError(EXIT_ENV, f"找不到仓根：{current} 及其祖先都没有 .git。"
                             "请 cd 进仓内再跑，或显式给 --root <仓根>。")


def git_bytes(repo_root: Path, commit: str, rel: str) -> bytes:
    """从 git 对象库取字节：`git show <commit>:<rel>`。

    任何失败（无 git / 无该对象 / 未 fetch）都抛 TntError(EXIT_ENV)——
    strict 模式下「拿不到 commit 里的字节」不是内容不一致（1），是环境不足（2）。
    """
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "show", f"{commit}:{rel}"],
        capture_output=True,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip() or "git show 失败"
        raise TntError(EXIT_ENV, f"git 取回失败（{repo_root} @ {commit}:{rel}）：{detail}")
    return proc.stdout


def git_head(repo_root: Path) -> str:
    """当前 HEAD（短柄不截，全 40/64 hex）；无 git / 空仓返回空串。"""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout.decode("utf-8", "replace").strip()


# --------------------------------------------------------------------------- #
# compute：算 token
# --------------------------------------------------------------------------- #

def _collect_dir(root: Path, rel_dir: str) -> list[tuple[str, str, int]]:
    """目录下全部文件的 (rel, digest, size)，rel 为 posix 斜杠、排序稳定。"""
    base = root / rel_dir
    entries: list[tuple[str, str, int]] = []
    for p in sorted(base.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            data = p.read_bytes()
            d, _s = digest_bytes(data)
            entries.append((rel, d, len(data)))
    if not entries:
        raise TntError(EXIT_ENV, f"目录为空（没有任何文件）：{base}")
    return entries


def compute(root: Path, rel: str, repo: str, domain: str, kind: str,
            commit: str | None = None, revision: str = "") -> dict:
    """算一个 token。root 是仓根；rel 是相对 root 的路径（posix 斜杠）。

    digest 永远按**当前字节**算；commit 缺省取 HEAD，显式传空串则 source 不带
    commit（此时 strict verify 会 exit 2 —— 这是特性不是缺陷：没有 commit
    锚点的 token 不该冒充可历史复算）。
    """
    if domain not in DOMAINS:
        raise TntError(EXIT_ENV, f"未知 domain：{domain}（合法值：{'/'.join(DOMAINS)}）")
    if kind not in KINDS:
        raise TntError(EXIT_ENV, f"未知 kind：{kind}（合法值：{'/'.join(KINDS)}）")
    repo_root = find_repo_root(root / rel)
    rel_norm = (root / rel).resolve().relative_to(repo_root).as_posix()
    target = repo_root / rel_norm

    if target.is_dir():
        entries = _collect_dir(repo_root, rel_norm)
        digest, size = _digest_listing(entries)
        token_kind = "bom" if kind == "bom" else kind  # 词表不变，只是口径提示
        shape = "dir-set"
    elif target.is_file():
        data = target.read_bytes()
        digest, size = digest_bytes(data)
        token_kind = kind
        shape = "file"
    else:
        raise TntError(EXIT_ENV, f"路径不存在：{target}")

    if commit is None:
        commit = git_head(repo_root)

    token: dict = {
        "schema": SCHEMA,
        "domain": domain,
        "kind": token_kind,
        "digest": digest,
        "size": size,
        "shape": shape,
        "id": f"{repo}:{rel_norm}#{digest.split(':', 1)[1][:12]}",
        "source": f"{repo}@{commit}:{rel_norm}" if commit else f"{repo}@:{rel_norm}",
    }
    if revision:
        token["revision"] = revision
    return token


# --------------------------------------------------------------------------- #
# verify：按 source 重算
# --------------------------------------------------------------------------- #

def parse_source(source: str) -> tuple[str, str, str]:
    """"<repo>@<commit>:<rel>" → (repo, commit, rel)。commit 可为空。"""
    if "@" not in source or ":" not in source:
        raise TntError(EXIT_ENV, f"source 格式非法（应为 <repo>@<commit>:<rel>）：{source}")
    repo, rest = source.split("@", 1)
    commit, rel = rest.split(":", 1)
    if not repo or not rel:
        raise TntError(EXIT_ENV, f"source 缺 repo 或 rel：{source}")
    return repo, commit, rel


def _repo_roots(args_names: list[str], repos_root: Path | None) -> dict[str, Path]:
    """显式 NAME=PATH 映射优先，其次 --repos-root/<NAME> 兄弟仓布局。"""
    out: dict[str, Path] = {}
    for item in args_names:
        if "=" not in item:
            raise TntError(EXIT_ENV, f"--repo-root 需要 NAME=PATH 形式：{item}")
        name, _, path = item.partition("=")
        out[name] = Path(path)
    if repos_root is not None:
        for child in repos_root.iterdir():
            if child.is_dir() and (child / ".git").exists() and child.name not in out:
                out[child.name] = child
    return out


def load_registry(path: Path) -> list[dict]:
    """读 tnt-registry.yml（YAML）→ 可 verify 的 token 列表。

    registry 的元素不带 ``schema``（顶层是 tnt/registry/v0）——
    tnt 的 verify 要求元素级 ``schema == tnt/token/v0``，这里统一补上。
    只返回 status=active 的条目（superseded 不参与执行面复算）。
    """
    from .yamlite import YamlError, parse_all

    p = Path(path)
    if not p.is_file():
        raise TntError(EXIT_ENV, f"registry 不存在：{p}")
    try:
        docs = parse_all(p.read_text(encoding="utf-8"))
    except YamlError as exc:
        raise TntError(EXIT_ENV, f"registry 解析失败：line {exc.line}: {exc.message}") from None
    if not docs or not isinstance(docs[0].data, dict):
        raise TntError(EXIT_ENV, f"registry 顶层不是 mapping：{p}")
    top = docs[0].data
    if top.get("schema") != "tnt/registry/v0":
        raise TntError(EXIT_ENV,
                       f"registry schema 不是 tnt/registry/v0：{top.get('schema')!r}")
    tokens = []
    for item in top.get("tokens") or ():
        if not isinstance(item, dict):
            continue
        if (item.get("status") or "active") != "active":
            continue
        tok = dict(item)
        tok.setdefault("schema", SCHEMA)   # 元素级 schema 由 registry 口径补齐
        tokens.append(tok)
    return tokens


def verify(token: dict, repo_roots: dict[str, Path], strict: bool = False) -> tuple[int, str, dict]:
    """按 source 重算 digest。返回 (exit_code, message, detail)。

    strict：必须从 git commit 取回字节 —— 用于复算历史证据；
    宽检（默认）：git 不可用或 source 无 commit 时读工作树，结果标注 resolved_from。
    两种模式下「字节与 token 不一致」都是 exit 1；「拿不到字节」都是 exit 2。
    """
    if token.get("schema") != SCHEMA:
        raise TntError(EXIT_ENV, f"schema 不是 {SCHEMA}：{token.get('schema')!r}")
    digest = token.get("digest", "")
    size = token.get("size")
    if not digest.startswith("sha256:") or not isinstance(size, int):
        raise TntError(EXIT_ENV, "token 缺合法的 digest（sha256: 前缀）或 size（int）")
    if token.get("shape") == "dir-set":
        raise TntError(EXIT_ENV, "v0 的 verify 只支持单文件 token；目录 token 复算属 T1（SPEC-003 §5）")

    repo, commit, rel = parse_source(token.get("source", ""))
    root = repo_roots.get(repo)
    if root is None:
        raise TntError(EXIT_ENV,
                       f"找不到仓 {repo!r} 的根：--repo-root {repo}=<路径> 或 --repos-root 二选一")
    if not (root / ".git").exists():
        raise TntError(EXIT_ENV, f"{root} 不是 git 仓（没有 .git）")

    resolved_from = ""
    git_note = ""
    if strict:
        if not commit:
            raise TntError(EXIT_ENV, "strict 模式需要 source 带 commit；该 token 的 source 没有")
        data = git_bytes(root, commit, rel)
        resolved_from = f"git-commit {commit}"
    else:
        data = None
        if commit:
            try:
                gdata = git_bytes(root, commit, rel)
                gd, gs = digest_bytes(gdata)
                if (gd, gs) == (digest, size):
                    data, resolved_from = gdata, f"git-commit {commit}"
                else:
                    # git 字节与 token 不一致（常见：autocrlf=true 的仓，工作树 CRLF、
                    # 仓内 LF）。宽检定位是「校验当前内容」，回落工作树再比；
                    # eol 漂移写进 note —— 修 core.autocrlf 是仓的独立行动项（SPEC-003 §2.1）。
                    git_note = (f"git {commit} 取回 {gs}B 与 token ({size}B) 不一致，"
                                "回落工作树；按 SPEC-003 §2.1 该仓 core.autocrlf 应为 false")
            except TntError:
                git_note = f"git {commit} 取回失败，回落工作树"
        if data is None:
            target = root / rel
            if not target.is_file():
                raise TntError(EXIT_ENV, f"工作树取不到文件（git 与磁盘都没有）：{target}")
            data = target.read_bytes()
            resolved_from = "worktree"

    got_digest, got_size = digest_bytes(data)
    detail = {
        "id": token.get("id", ""),
        "digest": digest,
        "size": size,
        "got_digest": got_digest,
        "got_size": got_size,
        "resolved_from": resolved_from,
        "strict": strict,
    }
    if git_note and resolved_from == "worktree":
        detail["git_note"] = git_note
    if got_digest != digest or got_size != size:
        msg = (f"不一致：token 说 {digest} ({size}B)，重算是 {got_digest} ({got_size}B)"
               f" [{resolved_from}]")
        return EXIT_MISMATCH, msg, detail
    msg = f"OK：{token.get('id', '')} digest/size 双闸一致 [{resolved_from}]"
    if git_note and resolved_from == "worktree":
        msg += f"（{git_note}）"
    return EXIT_OK, msg, detail


# --------------------------------------------------------------------------- #
# resolve：查 registry（agent 仓的 tnt-registry.yml，T1 落地）
# --------------------------------------------------------------------------- #

def resolve(token_id: str, registry: Path) -> dict:
    """在 registry 里按 id 精确查 token 条目。未命中/重复/文件缺失都 exit 2。"""
    if not registry.is_file():
        raise TntError(EXIT_ENV, f"registry 不存在：{registry}（T1 落地前这是预期状态）")
    from . import yamlite  # 局部导入：tnt 不想在被单独 import 时拖起 yaml 解析
    try:
        docs = yamlite.parse_all(registry.read_text(encoding="utf-8"))
    except yamlite.YamlError as exc:
        raise TntError(EXIT_ENV, f"registry 解析失败：{registry} line {exc.line}: {exc.message}") from None
    if not docs:
        raise TntError(EXIT_ENV, f"registry 是空文件：{registry}")
    data = docs[0].data
    if not isinstance(data, dict) or not isinstance(data.get("tokens"), list):
        raise TntError(EXIT_ENV, f"registry 缺 tokens 列表：{registry}")
    hits = [t for t in data["tokens"] if isinstance(t, dict) and t.get("id") == token_id]
    if not hits:
        raise TntError(EXIT_ENV, f"registry 里没有这个 id：{token_id}")
    if len(hits) > 1:
        raise TntError(EXIT_ENV, f"registry 内 id 重复（append-only 被破坏）：{token_id}")
    return hits[0]


def load_token(path_or_dash: str) -> dict:
    """从文件或 stdin 读 token JSON 并做最小结构校验。"""
    import sys
    raw = sys.stdin.read() if path_or_dash == "-" else Path(path_or_dash).read_text(encoding="utf-8")
    try:
        token = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise TntError(EXIT_ENV, f"token 文件不是合法 JSON：{exc}") from None
    if not isinstance(token, dict):
        raise TntError(EXIT_ENV, "token 文件顶层必须是 JSON object")
    return token
