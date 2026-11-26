"""基线棘轮：把「存量」冻结成文件，新增即拦，修好要销账。

抄的是三处工业实践里被验证过的同一条纪律（报告 §6.4）：
- **双向拦截**（Go 的 API 文件）：加了不记账要红，改了删了也要红；
- **纯增长拒绝**（g19 的双向棘轮）：`旧 ⊂ 新` 说明一条都没修，文件只是胖了 —— 拒绝写入；
- **stale 判红**（同上）：基线里有、当下不再命中的键，是「过期账单」，必须销账。

键只用 `规则|路径|行号`，不用内容摘要：**摘要键会让一次无害的格式化把全部存量判成新增**
（报告 §6.4 的「计数键 vs 摘要键」陷阱）。
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path

Key = tuple[str, str, int]

HEADER_PREFIX = "# "


@dataclass
class Baseline:
    keys: set[Key] = field(default_factory=set)
    meta: dict[str, str] = field(default_factory=dict)

    @property
    def has_meta(self) -> bool:
        return bool(self.meta.get("written") and self.meta.get("reason"))


def load(path: Path) -> Baseline:
    if not path.exists():
        return Baseline()
    keys: set[Key] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) != 3:
            continue
        rule, p, ln = parts
        try:
            keys.add((rule, p, int(ln)))
        except ValueError:
            continue
    return Baseline(keys=keys, meta=_parse_header(path))


def _parse_header(path: Path) -> dict[str, str]:
    """头部按 `key: value` 逐行解析（同一行多字段也支持）。"""
    meta: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.startswith("#"):
            continue
        body = raw[1:].strip()
        for field_name in ("written", "commit", "reason"):
            idx = body.find(field_name + ":")
            if idx < 0:
                continue
            rest = body[idx + len(field_name) + 1:].strip()
            for stop in ("written:", "commit:", "reason:"):
                cut = rest.find(" " + stop)
                if cut > 0:
                    rest = rest[:cut]
            meta[field_name] = rest.strip()
    return meta


def save(path: Path, keys: set[Key], reason: str, commit: str = "none") -> None:
    stamp = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    lines = [
        f"# written: {stamp} commit: {commit} reason: {reason or '未填写'}",
        f"# keys: {len(keys)}",
    ]
    lines += [f"{r}|{p}|{ln}" for r, p, ln in sorted(keys)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@dataclass
class Diff:
    new: set[Key] = field(default_factory=set)      # 当下有、基线没有
    fixed: set[Key] = field(default_factory=set)    # 基线有、当下没有
    common: set[Key] = field(default_factory=set)
    old_count: int = 0

    @property
    def pure_growth(self) -> bool:
        """旧 ⊂ 新 且确实有新增：一条都没修，只是账单变长。

        首次建立基线（old_count == 0）不算增长 —— 否则新仓第一天就写不进基线。
        这是边界条件，不是特例：纯增长禁的是「扩张」，不是「建立」。
        """
        return self.old_count > 0 and not self.fixed and bool(self.new)

    def render(self) -> str:
        return f"counts: fixed={len(self.fixed)} new={len(self.new)} common={len(self.common)}"


def diff(baseline: Baseline, current: set[Key]) -> Diff:
    return Diff(new=current - baseline.keys, fixed=baseline.keys - current,
                common=current & baseline.keys, old_count=len(baseline.keys))
