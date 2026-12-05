"""docs 域适配器（SPEC-002 §5 P1）—— 文档资产的对象/事实/证据。

与 repo 域的分工：
* repo 域 = 全仓文件的**载体事实**（字节/行数/摘要），判定面最宽；
* docs 域 = **文档资产的结构事实**（标题、链接、代码块、正文字数）——
  服务 g13（扩展名）/g19（链接解析）与将来的文档判据（KB 域断言）。

同一条纪律：适配器只做 I/O；断言是纯函数；证据只存指针不存正文。
``universe`` 与 repo 域的 (pattern, exclude) 语义同构，``facts`` 的 input
字段是 repo 域的**超集**（同样的 locator/bytes/lines/digest，外加 md 结构）。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from ..facts import Repo
from ..tnt import digest_bytes
from . import Adapter, DomainError, ObjectRef

_MD_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)")
_H1 = re.compile(r"^#\s")


class DocsAdapter:
    domain = "docs"
    facts_schema = "govrule/domain/docs/v1"

    def __init__(self) -> None:
        self._root: Path | None = None
        self._repo: Repo | None = None
        self._facts_cache: dict[str, dict] = {}

    def universe(self, root: Path, cfg: dict) -> Iterable[ObjectRef]:
        """枚举文档对象。cfg: ``pattern``（默认 ``**/*.md``）、``exclude``。

        与 repo 域同一 (pattern, exclude) 语义——两域可对同一文件给出
        不同的事实面，但对象枚举的可比性（dual-run）靠这条对齐保证。
        """
        self._root = Path(root)
        self._repo = Repo(self._root)
        self._facts_cache = {}
        if not self._root.is_dir():
            raise DomainError(f"根不是目录：{self._root}")
        pattern = str(cfg.get("pattern") or "**/*.md")
        excludes = tuple(str(x) for x in (cfg.get("exclude") or ()))
        for rel in self._repo.files(pattern, excludes):
            yield ObjectRef(domain=self.domain, id=rel, kind="doc", locator=rel)

    def facts(self, ref: ObjectRef) -> dict:
        cached = self._facts_cache.get(ref.locator)
        if cached is not None:
            return cached
        if self._repo is None:
            raise DomainError("facts() 前必须先 universe()（适配器绑定根目录）")
        text = self._repo.read(ref.locator)
        if text is None:
            raise DomainError(f"文档不可读：{ref.locator}")
        raw = text.encode("utf-8")
        digest, size = digest_bytes(raw)
        lines = text.splitlines()
        headings = 0
        h1 = 0
        in_fence = False
        links = 0
        code_blocks = 0
        chars = 0
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("```"):
                in_fence = not in_fence
                if in_fence:
                    code_blocks += 1
                continue
            if in_fence:
                chars += len(stripped)
                continue
            if stripped.startswith("#"):
                headings += 1
                if _H1.match(line):
                    h1 += 1
            links += len(_MD_LINK.findall(line))
            chars += len(stripped)
        facts = {
            "input": {
                "locator": ref.locator,
                "bytes": size,
                "lines": len(lines),
                "digest": digest,
                # 文档结构事实（全部可从字节复算，不引入外部状态）
                "headings": headings,
                "h1": h1,
                "links": links,
                "code_blocks": code_blocks,
                "text_chars": chars,
            },
            "data": {},   # 文档域暂无跨运行参照表
        }
        self._facts_cache[ref.locator] = facts
        return facts

    def evidence(self, ref: ObjectRef, facts: dict) -> dict:
        """指向源仓对象位置 + 摘要；文档域以首个小节为锚（无标题回退文件头）。"""
        inp = facts["input"]
        return {
            "source": f"{ref.locator}",
            "digest": inp["digest"],
            "size": inp["bytes"],
            "cite": "heading:1" if inp["h1"] else "file:1",
        }
