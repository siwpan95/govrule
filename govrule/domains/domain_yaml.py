"""``domain.yml`` —— 域配置（**策略**，不是普通数据；SPEC-002 §3.1 的警告）。

它决定「哪些断言可用、严重度怎么映射」，必须进规则摘要、走评审，并在证据里
留 digest——把它当配置随手改，等于绕过判据评审（SPEC-002 原文）。

本模块只做**读取与结构校验**（P0 范围）；「进摘要/走评审」随 P1 的
dsl_version 2 与证据 v2 一起接。schema: ``govrule/domain/v1``。
"""

from __future__ import annotations

from pathlib import Path

from . import DomainError
from ..yamlite import YamlError, parse_all

SCHEMA = "govrule/domain/v1"

#: 必填字段。assertions 白名单/severity 映射可选（缺省 = 内核白名单全集）。
REQUIRED = ("name", "facts_schema")


def parse_domain(text: str, path: str = "<domain.yml>") -> dict:
    """解析并校验 domain.yml；不合法一律 DomainError（fail-closed，不猜）。"""
    try:
        docs = parse_all(text)
    except YamlError as exc:
        raise DomainError(f"{path} 解析失败：line {exc.line}: {exc.message}") from None
    if not docs or not isinstance(docs[0].data, dict):
        raise DomainError(f"{path} 顶层不是 mapping（期望 schema: {SCHEMA}）")
    data = docs[0].data
    missing = [k for k in REQUIRED if not data.get(k)]
    if missing:
        raise DomainError(f"{path} 缺必填字段：{'、'.join(missing)}"
                          f"（必填：{' / '.join(REQUIRED)}）")
    schema = data.get("schema")
    if schema is not None and schema != SCHEMA:
        raise DomainError(f"{path} schema 不是 {SCHEMA}：{schema!r}")
    facts_schema = str(data["facts_schema"])
    if not facts_schema.startswith("govrule/facts/") or "@" not in facts_schema:
        raise DomainError(
            f"{path} facts_schema 口径非法：{facts_schema!r}"
            "（期望 govrule/facts/<domain>@<n>，SPEC-002 §3.3）")
    assertions = data.get("assertions")
    if assertions is not None and not (
            isinstance(assertions, list) and all(isinstance(a, str) for a in assertions)):
        raise DomainError(f"{path} assertions 必须是字符串列表（断言白名单）")
    return data


def load_domain(path: Path) -> dict:
    p = Path(path)
    if not p.is_file():
        raise DomainError(f"domain.yml 不存在：{p}")
    return parse_domain(p.read_text(encoding="utf-8"), str(p))
