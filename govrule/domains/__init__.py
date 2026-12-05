"""域适配器骨架（SPEC-002 §3 的 P0 内核抽取第一刀）。

**域只提供「有哪些对象、怎么取事实、证据长什么样」，不碰内核。**
本模块只放三样东西:

* ``ObjectRef`` —— 域无关的对象引用（SPEC-002 §3.2 + SPEC-003 tnt 的融合形态：
  digest 字段与 token 同一口径，``sha256:`` 前缀算法显式）；
* ``Adapter`` Protocol —— 适配器的唯一接口契约；
* 注册表 —— 域名字 → 适配器实例。新域 = 新适配器 + 注册一行，内核不改。

事实模型二分（SPEC-002 §3.3，与 OPA 的 input/base-data 同向）：

* ``input`` —— 本次判定依赖的对象事实（字节数/行数/摘要），进摘要、随判定走；
* ``data`` —— 跨运行的参照表（registry/词表/机器分区），记 revision、不并入
  ``input_digest``。

已交付：``repo`` 域（P0，包装现有行为语义零改动）、``docs`` 域（P1，文档结构事实）；
release/asset/contract 域按 SPEC-002 §5 的 P2–P3 落地。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Protocol, runtime_checkable


@dataclass(frozen=True)
class ObjectRef:
    """域内唯一对象引用。``id`` 域内唯一、跨域不保证唯一（证据必须带 domain）。

    ``digest`` 是**对象内容摘要**，不是路径摘要：改名不改内容时 ``id`` 变、
    ``digest`` 不变，可用于追改名（SPEC-002 §3.2）。
    口径与 tnt token 一致（``sha256:<64hex>``，算法显式进值）——
    universe 阶段允许为空（惰性），facts/evidence 阶段必须算出。
    """

    domain: str
    id: str
    kind: str
    locator: str
    digest: str = ""


@runtime_checkable
class Adapter(Protocol):
    """域适配器接口（SPEC-002 §3.1）。

    适配器只做 I/O：读盘、跑 git、解 wheel、读合同元数据。
    **断言是纯函数**（``assertion(facts, params)``），禁止读文件。
    """

    domain: str
    facts_schema: str

    def universe(self, root: Path, cfg: dict) -> Iterable[ObjectRef]:
        """枚举域内对象。cfg 来自 domain.yml（策略面），适配器不得私藏配置。"""
        ...

    def facts(self, ref: ObjectRef) -> dict:
        """取事实：``{"input": {...}, "data": {...}}`` 二分，只收可复算派生值。"""
        ...

    def evidence(self, ref: ObjectRef, facts: dict) -> dict:
        """证据指针：指向源仓 git 的对象位置 + 摘要，**不存正文**。"""
        ...


class DomainError(Exception):
    """未知域 / domain.yml 不合法 —— 调用方按环境错处理（exit 2）。"""


_ADAPTERS: dict[str, Adapter] = {}


def register(adapter: Adapter) -> None:
    if adapter.domain in _ADAPTERS:
        raise DomainError(f"域已注册，拒绝覆盖：{adapter.domain}")
    _ADAPTERS[adapter.domain] = adapter


def get(domain: str) -> Adapter:
    try:
        return _ADAPTERS[domain]
    except KeyError:
        raise DomainError(
            f"未知域：{domain!r}（已注册：{'/'.join(sorted(_ADAPTERS)) or '无'}）") from None


def known() -> tuple[str, ...]:
    return tuple(sorted(_ADAPTERS))


def _bootstrap() -> None:
    # 延迟导入避免环：repo_domain 依赖 facts.Repo，facts 不依赖 domains。
    from .docs_domain import DocsAdapter
    from .repo_domain import RepoAdapter

    register(RepoAdapter())
    register(DocsAdapter())      # SPEC-002 §5 P1：文档资产域


_bootstrap()
