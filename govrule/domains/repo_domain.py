"""``repo`` 域适配器 —— P0 的「包装现有行为」那一半（SPEC-002 §3.1）。

语义零改动：universe 走 ``Repo.files("**/*")``（git ls-files 口径，非 git 目录
回落文件系统遍历），与现有 evaluator 的判定域**同源**；facts 只收可复算派生值
（字节数/行数/摘要）；evidence 是指针 + 摘要，绝不存正文。

与 tnt 的分工（SPEC-003 §1）：适配器出 ObjectRef（带 digest 字段）；token 是
ObjectRef 的序列化形态。两边摘要口径必须同一处实现——本模块直接复用
``tnt.digest_bytes``，不另写一份哈希。

状态纪律：``universe()`` 绑定 root，``facts()/evidence()`` 单参数靠它。
先 universe 再 facts 是调用顺序契约，违反时 fail-loud（不猜 cwd ——
2026-11-29 的教训：猜位置的门禁会「不报错地判错树」）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from ..facts import Repo
from ..tnt import digest_bytes
from . import DomainError, ObjectRef

#: 事实模型版本（SPEC-002 §3.3：``govrule/facts/<domain>@<n>``）。
FACTS_SCHEMA = "govrule/facts/repo@1"


class RepoAdapter:
    """单仓文件域的适配器。"""

    domain = "repo"
    facts_schema = FACTS_SCHEMA

    def __init__(self) -> None:
        self._root: Path | None = None
        self._repo: Repo | None = None

    # -- 内部 ---------------------------------------------------------- #

    def _bound(self) -> Repo:
        if self._repo is None:
            raise DomainError("facts()/evidence() 前必须先在 universe() 绑定仓根"
                              "（适配器不猜 cwd）")
        return self._repo

    # -- 接口 ---------------------------------------------------------- #

    def universe(self, root: Path, cfg: dict) -> Iterable[ObjectRef]:
        """枚举对象。cfg 支持 ``pattern``（scope 的 glob）与 ``exclude``（glob 列表）——
        与 evaluator.scope_files 的 (pattern, exclude) 语义**逐字节同构**，
        这是 GOVRULE_DOMAIN_V2 双跑零分歧的前提（dual-run 逐规则验证）。

        digest 留空（惰性）：万级文件的仓在枚举阶段全量哈希，会把「列对象」
        变成「算全仓」，不是 P0 该付的代价。facts() 负责按需算出。
        """
        self._root = Path(root)
        self._repo = Repo(self._root)
        if not self._root.is_dir():
            raise DomainError(f"根不是目录：{self._root}")
        pattern = str(cfg.get("pattern") or "**/*")
        excludes = tuple(str(x) for x in (cfg.get("exclude") or ()))
        for rel in self._repo.files(pattern, excludes):
            yield ObjectRef(domain=self.domain, id=rel, kind="file", locator=rel)

    def facts(self, ref: ObjectRef) -> dict:
        """``{"input": {...}, "data": {}}``。

        input 只收**可复算**派生值：bytes / lines / digest。
        禁止放「当时观察到的系统状态」（进程、网络等）——
        那类只能进证据的 observed 段并标 not_recomputable（SPEC-002 §3.3）。
        """
        repo = self._bound()
        raw = repo.read_bytes(ref.locator)
        if raw is None:
            raise DomainError(f"对象不可读（缺失/二进制/超限）：{ref.locator}")
        digest, size = digest_bytes(raw)
        text = repo.read(ref.locator)
        lines = len(text.splitlines()) if text is not None else None
        return {
            "input": {
                "locator": ref.locator,
                "bytes": size,
                "lines": lines,
                "digest": digest,
            },
            "data": {},   # repo 域无跨运行参照表；docs 域接 registry 时才用
        }

    def evidence(self, ref: ObjectRef, facts: dict) -> dict:
        """证据指针：``{shape, locator, digest, bytes}`` —— 不存正文，复算靠源仓。"""
        f = facts.get("input") or {}
        return {
            "shape": "file",
            "locator": ref.locator,
            "digest": f.get("digest", ref.digest),
            "bytes": f.get("bytes"),
        }
