"""事实源：把「仓」变成一个可枚举、可寻址的对象集合。

报告 §3.7 的要点在这里落地：**同一个事实只能有一种取法**。所以文件枚举只有
`Repo.files()` 一个入口，glob 语义只有 `glob_to_regex` 一份实现，读取只有
`read_text` 一处解码策略——规则里不允许各自 `open()`。

三条与 Windows 相关的既定事实（都是踩过的坑，不是洁癖）：
- `.git` 永不枚举（不是源码，且体量会把 scanned 撑成噪声）；
- 超过 `MAX_BYTES` 的文件只计 scanned、不读内容（二进制/超大文件读进来会污染判据）；
- 解码统一 `utf-8 / errors=replace`，不做 GBK 猜测——猜错比读错更危险。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024
BINARY_SNIFF = 8192


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """把 glob 翻成正则。只支持 `**` `*` `?`，不支持 `{a,b}`（用不到就别实现）。"""
    out: list[str] = []
    i, n = 0, len(pattern)
    while i < n:
        if pattern.startswith("**/", i):
            out.append("(?:[^/]+/)*")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$")


@dataclass(frozen=True)
class Item:
    """抽取出来的一条「事实」。字段少是刻意的：以后再加要能说清为什么。"""
    path: str          # 相对仓根，posix 分隔
    line: int
    col: int
    text: str
    size: int = 0
    name: str = ""
    data: dict = field(default_factory=dict)   # 结构化抽取（YAML/CSV）携带的列


@dataclass
class Repo:
    root: Path
    #: 当前主机名——g20 SELF-IDENTITY 的**显式 input**（OPA 教训：策略不读环境，
    #: 由调用方注入；CLI 用 --hostname 覆盖，缺省回落 platform.node().lower()）。
    #: 空串 = 未注入，ownership 半边跳过（他机文件在本机判路径属于「拿错盘」）。
    hostname: str = ""
    #: 删除事件——g08 DELETION-EVIDENCE 的**显式 input**，与 hostname 同构：
    #: 判据本身不读 git 历史，由调用方（CLI / selftest）注入。
    #: 每条 = {"rev": 短hash, "paths": [删除路径], "message": 完整提交信息}。
    #: None = 未注入 → 断言 SKIP（判不了不等于没违规）；空列表 = 注入了「无删除」。
    deletions: list[dict] | None = None
    _files: list[str] | None = field(default=None, repr=False)
    #: 实际读取过的文件（观测事实，不是调用方声明）。run record 用它填 inputs.read[]，
    #: 流水据此记 consume——「声明用了什么」和「真的读了什么」必须分开。
    read_log: list[str] = field(default_factory=list, repr=False)

    def files(self, pattern: str, exclude: tuple[str, ...] = ()) -> list[str]:
        rx = glob_to_regex(pattern)
        ex = [glob_to_regex(e) for e in exclude]
        out: list[str] = []
        for rel in self._all_files():
            if not rx.match(rel):
                continue
            if any(e.match(rel) for e in ex):
                continue
            out.append(rel)
        return sorted(out)

    def _all_files(self) -> list[str]:
        """判定域 = **被跟踪文件**（git ls-files），不是整个文件系统。

        这条改动的由来：`os.walk` 会把 `.venv/` 里 79 个 5 MiB 以上的 dll 当成
        「大文件入库」，而参照只数 index 里的 blob——同一仓实测我方 79 条、参照 1 条，
        而且多条规则的文案（「本仓只看被跟踪内容」）早就这么写了：错的是实现，不是文档。

        非 git 目录（如 conformance 的 fixture）退回文件系统遍历，否则判据无从下手。
        """
        if self._files is None:
            self._files = self._tracked_files() or self._walk_files()
        return self._files

    def _tracked_files(self) -> list[str]:
        if not (self.root / ".git").exists():
            return []
        try:
            out = __import__("subprocess").run(
                ["git", "ls-files", "-z"], cwd=str(self.root),
                capture_output=True, timeout=60)
        except (OSError, __import__("subprocess").TimeoutExpired):
            return []
        if out.returncode != 0:
            return []
        raw = out.stdout.decode("utf-8", "replace")
        return [rel for rel in raw.split("\x00") if rel]

    def _walk_files(self) -> list[str]:
        acc: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d != ".git"]
            for fn in filenames:
                full = Path(dirpath) / fn
                try:
                    rel = full.relative_to(self.root).as_posix()
                except ValueError:
                    continue
                acc.append(rel)
        return acc

    def read(self, rel: str) -> str | None:
        if rel not in self.read_log:
            self.read_log.append(rel)
        if rel not in self.read_log:
            self.read_log.append(rel)
        full = self.root / rel
        try:
            if full.stat().st_size > MAX_BYTES:
                return None
            raw = full.read_bytes()
        except OSError:
            return None
        if b"\x00" in raw[:BINARY_SNIFF]:
            return None
        try:
            # utf-8-sig：剥 BOM；严格解码：失败返回 None。
            # 绝不用 errors="replace" —— 两份都以 GBK 编码的文本会解成同样的乱码，
            # 于是「内容一致」被误判为真（假 PASS），比读不出来危险得多。
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            return None

    def read_bytes(self, rel: str) -> bytes | None:
        """按字节读：编码声明（PEP 263）只有把 bytes 喂给 ast.parse 才生效。

        `read()` 走的是 utf-8/replace，遇到 GBK 源码会静默变成一堆问号——
        那会让「语法检查」在错误的内容上通过。
        """
        full = self.root / rel
        try:
            if full.stat().st_size > MAX_BYTES:
                return None
            raw = full.read_bytes()
        except OSError:
            return None
        if b"\x00" in raw[:BINARY_SNIFF]:
            return None
        return raw

    def size(self, rel: str) -> int:
        try:
            return (self.root / rel).stat().st_size
        except OSError:
            return -1


# ------------------------------------------------------------------ extractors

def extract_text_lines(repo: Repo, files: list[str], strip: set[str]) -> tuple[list[Item], int]:
    """逐行抽取。返回 (条目, 实际读过的文件数)。

    `scanned` 是**文件数**不是行数：报告 §5.1 的「零输入」判据要的是「有没有扫到对象」，
    行数会让「读了一个空文件」看起来像扫过很多。
    """
    items: list[Item] = []
    scanned = 0
    for rel in files:
        text = repo.read(rel)
        if text is None:
            continue
        scanned += 1
        in_fence = False
        for lineno, raw in enumerate(text.splitlines(), start=1):
            line = raw.rstrip("\n")
            stripped = line.strip()
            if "fences" in strip and stripped.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if "comments" in strip and (stripped.startswith("#") or stripped.startswith("//")):
                continue
            if not stripped:
                continue
            col = len(line) - len(line.lstrip()) + 1
            if "base64" in strip:
                # 解码不引入新判据，只扩大原判据的输入面（gitleaks/trufflehog 同法）。
                # 只解一层：多层解码会把误报推高一个量级，而收益是边际的。
                for blob, decoded in _decode_b64(line):
                    items.append(Item(path=rel, line=lineno, col=col, text=decoded,
                                      data={"decoded": "base64", "blob": blob[:24]}))
                continue
            items.append(Item(path=rel, line=lineno, col=col, text=line))
    return items, scanned


_B64 = __import__("re").compile(r"[A-Za-z0-9+/]{24,}={0,2}")


def _decode_b64(line: str):
    """把行内看起来像 base64 的片段解出来（可打印才算），逐条产出。"""
    import base64 as _b64
    for m in _B64.finditer(line):
        blob = m.group(0)
        try:
            raw = _b64.b64decode(blob + "=" * (-len(blob) % 4), validate=True)
            text = raw.decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if all(32 <= ord(ch) < 127 or ch in " " for ch in text):
            yield blob, text


def extract_filenames(repo: Repo, files: list[str]) -> tuple[list[Item], int]:
    items = [Item(path=rel, line=1, col=1, text=os.path.basename(rel),
                  name=os.path.basename(rel), size=repo.size(rel)) for rel in files]
    return items, len(files)


def extract_file_meta(repo: Repo, files: list[str]) -> tuple[list[Item], int]:
    items = [Item(path=rel, line=1, col=1, text=rel,
                  name=os.path.basename(rel), size=repo.size(rel)) for rel in files]
    return items, len(files)


_CODE_SPAN = __import__("re").compile(r"`[^`]*`")


def extract_md_links(repo: Repo, files: list[str], only: tuple[str, ...] = (),
                     no_self: bool = False) -> tuple[list[Item], int]:
    """抽取 Markdown 链接目标（跳过外链/锚点/图片）。`text` 存**归一化后的仓内相对路径**，
    因为它就是双射要比的那个键。

    `only`：只保留这些扩展名。索引里同时链着 .yaml/.json/目录，而那些不是「文档」；
    不加过滤时，双射的右侧（只有 *.md）会把它们全判成死链——实测一半是这种假红。
    """
    import re as _re
    rx = _re.compile(r'(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
    items: list[Item] = []
    scanned = 0
    for rel in files:
        text = repo.read(rel)
        if text is None:
            continue
        scanned += 1
        base = rel.rsplit("/", 1)[0] if "/" in rel else ""
        in_fence = False
        for lineno, line in enumerate(text.splitlines(), start=1):
            if line.strip().startswith(("```", "~~~")):
                in_fence = not in_fence          # 围栏里的不是链接
                continue
            if in_fence:
                continue
            # 行内代码先抹掉：规范原文里 `[marker](@)` 这种不是链接
            probe = _CODE_SPAN.sub("", line)
            for m in rx.finditer(probe):
                target = m.group(1).strip()
                if target.startswith(("http://", "https://", "#", "mailto:", "tel:", "@")):
                    continue
                target = target.split("#", 1)[0]
                if only and not target.lower().endswith(tuple(only)):
                    continue
                if not target:
                    continue
                norm = _norm_join(base, target)
                # 自引用不是「索引条目」：索引指回自己只表示「回首页」，
                # 让它参与双射会把索引自身判成孤儿/死链（实测 allin 就剩这 1 条）。
                if no_self and norm == rel.replace("\\", "/"):
                    continue
                items.append(Item(path=rel, line=lineno, col=m.start(1) + 1, text=norm))
    return items, scanned


def _norm_join(base: str, target: str) -> str:
    parts = (base.split("/") if base else []) + target.split("/")
    out: list[str] = []
    for p in parts:
        if p in ("", "."):
            continue
        if p == "..":
            if out:
                out.pop()
            continue
        out.append(p)
    return "/".join(out)


def extract_siblings(repo: Repo, files: list[str] | None = None) -> tuple[list[Item], int]:
    """列出**发布区**里的兄弟目录（root 的父目录下的直接子目录）。

    这是本项目唯一允许越出仓根的读取，理由：g17 判的是「本地检出是否都已登记」，
    而被登记对象天然在仓外。它只读目录名，不读内容，也不递归。
    """
    base = repo.root.resolve().parent
    skip = {"node_modules", "__pycache__", ".git", ".venv"}
    #: 发布区不会有几百个仓。超过这个数说明 root 根本不在发布区里
    #: （实测：把它指向临时目录时，整个 %TEMP% 被当成发布区，报出 3 万条）。
    cap = 500
    out: list[Item] = []
    try:
        for p in sorted(base.iterdir()):
            if not p.is_dir() or p.name in skip or p.name.startswith("."):
                continue
            # 只算**工作树**：g17 判的是「本地 git 检出是否都已登记」，
            # 数据目录/归档目录不是登记对象（allin 的实际口径）。
            if not (p / ".git").exists():
                continue
            out.append(Item(path=p.name, line=1, col=1, text=p.name, name=p.name))
    except OSError:
        return [], 0
    if len(out) > cap:
        return [], 0
    return out, len(out)


def extract_yaml_query(pattern: str, expr: str, transform: str = "raw"):
    """按路径查询取值：一个命中值算一条 Item（text=值的字符串形式）。"""
    def _run(repo: Repo, files: list[str]) -> tuple[list[Item], int]:
        from .query import QueryError, select
        from .yamlite import YamlError, parse_all
        out: list[Item] = []
        scanned = 0
        for rel in repo.files(pattern):
            text = repo.read(rel)
            if text is None:
                continue
            scanned += 1
            try:
                docs = parse_all(text)
            except YamlError:
                continue
            for doc in docs:
                try:
                    hits = select(doc.data, expr)
                except QueryError:
                    continue
                for hit in hits:
                    text = str(hit)
                    if transform == "basename":
                        text = text.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                    out.append(Item(path=rel, line=1, col=1, text=text, data={"value": hit}))
        return out, scanned
    return _run


def _exists(repo: Repo, rel: str) -> bool:
    try:
        return (repo.root / rel).exists()
    except OSError:
        return False


def extract_md_commands(repo: Repo, files: list[str]) -> tuple[list[Item], int]:
    """文档代码段里的命令目标，解析成**仓内相对路径**。

    基准是**文档所在目录**（与链接同口径）。实测参照实现按仓根解析，
    但那样会把同一段的示例重复判成 N 条（bloodmusic：18 条 vs 6 条），
    且与「命令从仓根执行」的真实用法不符——两种口径都有真实依据，
    这里选与渲染器一致的那种，差异记在 shadow-classes 里。

    逃出仓根的（以 ../ 越界）直接跳过——那是「本机绝对布局」，不是仓内事实。
    """
    import posixpath as _pp
    from .mdcommands import extract_commands

    out: list[Item] = []
    scanned = 0
    for rel in files:
        if any(part.startswith(".") for part in rel.replace("\\", "/").split("/")[:-1]):
            continue                       # 隐藏目录（.pass/.git 等）参照不扫，我们也不扫
        text = repo.read(rel)
        if text is None:
            continue
        scanned += 1
        base = _pp.dirname(rel.replace("\\", "/"))
        lines = text.splitlines()
        for line, raw, target in extract_commands(text):
            # 行内标注：`gov-cmd: allow` 表示「这条命令是给**别的布局**写的示例」。
            # 实测 allin-governance 的 README 记录的是消费仓（init 铺出来的
            # tools/gate/ 布局）的用法，本仓当然没有那些文件——不是失效，是不同仓。
            if 1 <= line <= len(lines) and "gov-cmd: allow" in lines[line - 1]:
                continue
            as_doc = _pp.normpath(_pp.join(base, target)) if base else _pp.normpath(target)
            as_root = _pp.normpath(target)
            # 同一个仓里两种写法都有：`tools/gate/run.ts` 是从仓根写的，
            # `album_generator.py` 是相对文档目录的。**两种都试，都不存在才算错**，
            # 否则会把「基准猜错」当成「文件不存在」。
            pick = as_root if _exists(repo, as_root) else as_doc
            if pick.startswith("../") or pick == "..":
                continue
            out.append(Item(path=rel, line=line, col=1, text=pick,
                            data={"command": raw, "target": target}))
    return out, scanned


def extract_files(pattern: str, excludes: tuple[str, ...] = ()):
    def _run(repo: Repo, files: list[str]) -> tuple[list[Item], int]:
        picked = repo.files(pattern, excludes)
        return [Item(path=p, line=1, col=1, text=p, name=p.rsplit("/", 1)[-1]) for p in picked], len(picked)
    return _run


EXTRACTORS = {
    "text-lines": extract_text_lines,
    "filename": extract_filenames,
    "file-meta": extract_file_meta,
}


# ------------------------------------------------------------------ git 历史（g08 显式 input）

def collect_deletions(root: Path, revision: str = "HEAD", revision_range: str = "") -> list[dict] | None:
    """采集提交里的删除事件，作为 g08 断言的显式 input。

    判据（参照 tools/gate/governance/gates/g08_deletion_evidence.py）判的是提交历史，
    不是工作树文件——所以不能走 `Repo.files()`。按 OPA 教训，采集在调用方做、
    判据只读注入的事实，正好与 hostname 同构。

    - `revision_range`（A..B）覆盖 `revision`；空 range 时只判一个提交。
    - 只保留**有删除**的提交（无删除提交在参照里 exempt，不进判定域）。
    - 非 git 仓 / git 不可用 → 返回 None（未注入 → SKIP，不虚报 PASS）。
    """
    import subprocess

    if not (root / ".git").exists():
        return None

    def git(args: list[str]) -> subprocess.CompletedProcess | None:
        try:
            cp = subprocess.run(["git", *args], cwd=str(root),
                                capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return cp if cp.returncode == 0 else None

    if revision_range:
        cp = git(["rev-list", "--reverse", revision_range])
        if cp is None:
            return None
        revs = cp.stdout.decode("utf-8", "replace").split()
    else:
        revs = [revision]

    out: list[dict] = []
    for rev in revs:
        dt = git(["diff-tree", "--no-commit-id", "--name-status", "-r", "--no-renames", rev])
        if dt is None:
            return None                      # 任一提交读不出来 = 判不全，宁可 SKIP
        deleted = [f.split("\t", 1)[1] for f in dt.stdout.decode("utf-8", "replace").splitlines()
                   if "\t" in f and f.split("\t", 1)[0].strip() == "D"]
        if not deleted:
            continue
        cp = git(["log", "-1", "--format=%B", rev])
        if cp is None:
            return None
        short = git(["rev-parse", "--short", rev])
        rev_short = short.stdout.decode("utf-8", "replace").strip() if short else rev
        out.append({"rev": rev_short, "paths": deleted,
                    "message": cp.stdout.decode("utf-8", "replace")})
    return out
