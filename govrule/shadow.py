"""影子运行：新实现只观察、不掌权，直到有账可查。

这是 M2「权威切换」的判据发生器。机制抄 GitHub Scientist 的核心三条
（见 research/m1-notes.md）：

1. **control 与 candidate 都跑**，candidate 的异常一律吞掉，绝不影响结果；
2. **比的是结果集，不是日志**：`(path, line)` 集合 + 退出码；
3. **切换前必须有一段零分歧的历史**：把每次比对写进 ledger，切换判据是
   「最近 N 次全零分歧」，而不是「我觉得差不多了」。

`scientist` 的原始实现还会做随机放量与结果发布，这里只保留最小必要集：
记录、比较、给判据。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .evaluator import RuleResult


#: 参照实现的退出码 → 作废原因。
#:
#: 关键：参照（allin-governance 的 gates）把 **3 定义为 EXIT_ENV**——
#: 「环境无法支持判定」（govlib.py:48）。那是**没跑成**，不是「跑完没问题」。
#: 早先只认 2/124/125，于是参照的环境失败会被当成一次有效比对（findings=0），
#: DSL 侧的任何发现都会被记成 only_dsl —— 纯属编造的「分歧」。
#: 目前台账里还没有 exit 3 的记录，这是提前堵住的洞。
VOID_CODES = {2: "usage", 3: "env", 124: "timeout", 125: "env"}

#: 参照实现的输出会**截断**：默认只列 20 条，尾部写 "... and N more"。
#: 按 stdout 数行会把「25 条」记成「20 条」，only_ref 随之偏小——
#: 这类污染不报错，只是让账本安静地少算。见到标记就整条作废。
#: 注意：`--list-all` **不能**解除这个上限——实测 bloodmusic 加了它仍输出
#: "... and 32 more blocking finding(s)"。所以截断只能被检测，不能被规避。
TRUNCATION_MARKERS = ("more blocking finding", "and more", "… and ")


def looks_truncated(text: str) -> bool:
    return any(m in text for m in TRUNCATION_MARKERS)


@dataclass
class ShadowRecord:
    at: str
    root: str
    rules_digest: str
    candidate: dict
    control: dict
    only_dsl: int
    only_ref: int
    agree: int
    diverged: bool
    note: str = ""
    #: 参照侧是否真的跑起来了。跑不起来时这**一格是 void，不进分母**——
    #: 把 ENV 故障记成「零分歧」，正是这套机制最容易自欺的地方。
    #: 这一格属于哪条规则。多判据并行验证时，台账必须能分规则记账——
    #: 否则「g01 有 26 个仓有实据」会被误读成「引擎整体验证过 26 次」。
    rule: str = ""
    #: 失败原因：usage（配置错，如路径写错）/ timeout / env（依赖缺失）。
    #: 「没跑起来」和「跑完没发现问题」是两件事，不能都叫「没分歧」。
    void_reason: str = ""
    control_ok: bool = True
    #: 两边都没命中 = 空单元（EMPTY），只记录、不计入证据。
    empty: bool = False
    #: 这次比对用的**判定域**：tracked（git ls-files）或 walk（文件系统遍历）。
    #: 2026-11-27 起默认 tracked，历史记录是 walk——同一仓同一规则，两种口径数字不可比，
    #: 所以口径必须随记录落库，否则「这个数字是什么时候的」无从判断。
    universe: str = ""
    #: **单条规则**的摘要。全局 rules_digest 一改规则就全变，
    #: 加一条新规则会让所有历史证据同时「过期」——那样没法用。
    #: 旧记录没有这个字段，视为「新鲜度未知」，不当作过期。
    rule_digest: str = ""
    #: 摘要算法版本；与当前不同的记录记「旧算法」，不当作规则改过
    digest_version: int = 0
    #: 记录标识：没有它就只能靠行号指认，而整份重建会让行号全部失效。
    #: 有了 id，「哪条被冲销/替换」才说得清（uuid4 前 16 位足够）。
    rid: str = ""
    #: 这条记录能否**被复算**。
    #: tracked 由 commit 唯一确定 → 能；walk 依赖当时的文件系统快照，没存清单就无法复现。
    #: 不标这一位，将来有人想验证「这个数字对不对」会发现做不到，而记录本身不会告诉他。
    #: 三态（不是布尔）：
    #:   replayable — tracked 且记了 commit，能原样复算；
    #:   fixable    — tracked 但缺 commit，重跑一次就能补上；
    #:   lost       — walk 口径，依赖当时的文件系统快照，**原理上**不可复现。
    #: 压成一个 false 会让人误判「这些都救不了」，而 fixable 那类其实一跑就好。
    replay: str = "lost"
    replayable: bool = False
    #: tracked 口径下的 commit；缺它就是不可重放。
    commit: str = ""

    def to_json(self) -> str:
        return json.dumps(self.__dict__, ensure_ascii=False, sort_keys=True)


#: 摘要算法版本。改算法必须升这个数——否则「全部证据突然过期」看起来像规则改坏了，
#: 而不是「算法变过」。实测 0.76 改语义摘要时，588 条记录同时变“过期”，没有任何提示。
RULE_DIGEST_VERSION = 2


def _semantic_text(text: str) -> str:
    """摘要只看**语义行**：去掉注释与空行。

    否则「给规则加一行注释」就会让全部历史证据失效（实测：加 assumes 一行，
    g13 的证据仓从 29 掉到 0）。注释不改变判定，就不该改变证据的有效性。
    """
    keep = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        keep.append(line.rstrip())
    return chr(10).join(keep)


def rule_digest(rules_dir: Path, rule_id: str) -> str:
    """单条规则的摘要：找包含 `rule <id>` 的文件并 hash 它。

    支持组合键（`a,b`）：把每个成员的摘要拼起来再 hash。否则 g19 这种
    「两条规则合起来对一道参照门禁」的记录永远没有摘要，被计入"未知"。
    """
    ids = [x for x in rule_id.split(",") if x]
    parts = []
    for rid in ids:
        for p in sorted(rules_dir.glob("*.rule")):
            text = _semantic_text(p.read_text(encoding="utf-8"))
            if f"rule {rid}" in text:
                parts.append(hashlib.sha256(text.encode()).hexdigest()[:16])
                break
    if len(parts) != len(ids):
        return ""
    if len(parts) == 1:
        return parts[0]        # 单条规则：直接用它自己的摘要（二次哈希会让全台账瞬间过期）
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def rules_digest(rules_dir: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(rules_dir.glob("*.rule")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def run_reference(cmd: str, root: Path, timeout: int = 300) -> tuple[int, str]:
    try:
        proc = subprocess.run(cmd, shell=True, cwd=str(root), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"
    except OSError as e:  # 参照实现跑不起来 ≠ 通过
        return 125, f"ENV: {e}"


def _replay_state(root: Path | None) -> str:
    if root is None or not (Path(root) / ".git").exists():
        return "lost"
    return "replayable" if _head(Path(root)) else "fixable"


def _head(root: Path) -> str:
    """当前 commit。取不到就返回空串——空串即「不可重放」，不要用假值兜底。"""
    try:
        out = __import__("subprocess").run(
            ["git", "rev-parse", "HEAD"], cwd=str(root), capture_output=True, text=True,
            timeout=15)
    except (OSError, __import__("subprocess").TimeoutExpired):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def compare(candidate: list[RuleResult], ref_code: int, ref_lines: set[tuple[str, int]],
            root: Path | None = None, digest: str = "",
            candidate_code: int | None = None,
            rule: str = "") -> ShadowRecord:
    # 只比 (path, line)：参照侧没有稳定 code（g01 的 74 个 kind 是自由字面量），
    # 比 code 会把「同一问题换了个词」当成新问题。
    # 文件级命中两侧的行号习惯不同：参照写 0，本仓写 1。
    # 不归一化会让**所有**文件级判据看起来全部分歧（实测 bloodmusic g13：6 vs 6，
    # 位置一一对应，但 agree=0）。统一折到 >=1。
    cur = {(f.path, max(1, f.line)) for r in candidate for f in r.findings}
    ref = {(p, max(1, ln)) for p, ln in ref_lines}
    only_dsl = cur - ref
    only_ref = ref - cur
    # 参照实现跑不起来（ENV / 超时 / 未安装）时，分歧数没有意义
    # 2 = 参照侧用法错误（参数不对/依赖缺失），124/125 = 超时/起不来。
    # 这三种都不代表「参照跑完且没有发现问题」，一律作废。
    # 候选侧没给退出码时记 -1，不要默认 0：0 读起来是「通过」，
    # 而「不知道」和「通过」在比对里必须分开（0.36 之前默认值就是这么吞掉未知的）。
    if candidate_code is None:
        candidate_code = -1
        unknown_cand = True
    else:
        unknown_cand = False
    control_ok = ref_code not in VOID_CODES
    void_reason = VOID_CODES.get(ref_code, "")
    return ShadowRecord(
        at=_dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        root=Path(root).name if root else "",   # 只记仓名：台账要入库，不能带盘符
        rules_digest=digest,
        candidate={"exit": candidate_code, "findings": len(cur)},
        control={"exit": ref_code, "findings": len(ref)},
        # 作废记录里的集合差没有意义：参照根本没跑，它「没输出」不等于「没发现」。
        # 早先 only_dsl/only_ref 不受 control_ok 约束，于是参照 ENV 失败 + 我方有发现
        # 会被记成分歧——凭空造出的漏报。作废时一律清零，只留 void_reason。
        only_dsl=len(only_dsl) if control_ok else 0,
        only_ref=len(only_ref) if control_ok else 0,
        agree=len(cur & ref) if control_ok else 0,
        diverged=control_ok and (bool(only_dsl or only_ref) or candidate_code != ref_code),
        note="candidate_exit_unknown" if unknown_cand else "",
        rule=rule,
        void_reason=void_reason,
        control_ok=control_ok,
        empty=(not cur and not ref),
        universe=("tracked" if root is not None and (Path(root) / ".git").exists() else "walk"),
        rid=__import__("uuid").uuid4().hex[:16],
        commit=_head(root) if root is not None else "",
        replay=_replay_state(root),
        replayable=(_replay_state(root) == "replayable"),
    )


def append(ledger: Path, rec: ShadowRecord) -> None:
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as fh:
        fh.write(rec.to_json() + "\n")


def load(ledger: Path) -> list[ShadowRecord]:
    if not ledger.exists():
        return []
    out = []
    for line in ledger.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        out.append(ShadowRecord(**d))
    return out


#: 「参照跑起来且真比过」的最低比例。低于它，整批证据作废——
#: 不是「分歧多」，而是「分母本身不可信」：参照没跑成的格子不能算零分歧，
#: 也不该靠把 void 塞进分母把有效率高估（REC-009 §4.1 的 VOID 20% 口径取补数）。
MIN_VALID_RATE = 0.80


@dataclass
class PromotionVerdict:
    """切换判据的结构化结果：数字必须能被 mechanical 核验，不能只给一句结论。"""

    ok: bool
    reason: str
    need: int
    total: int = 0          # 同摘要下的全部记录
    valid: int = 0          # control_ok：参照真跑起来了
    void: int = 0           # 参照没跑起来（usage/env/timeout/parse_mismatch/truncated）
    empty: int = 0          # 两侧都 0 命中：vacuous，不进分母
    diverged: int = 0       # 真分歧：打断连续段
    real: int = 0           # 正向零分歧单元格（control_ok && !empty && !diverged）
    streak: int = 0         # 末尾连续正向零分歧单元格数
    valid_rate: float = 0.0
    #: 逐规则判据时标注是哪条规则（全局判据留空）
    rule: str = ""
    #: 单规则摘要新鲜度（仅逐规则模式）：新鲜/过期/旧算法/未知
    fresh: int = 0
    stale: int = 0
    legacy: int = 0
    unknown: int = 0

    def render(self) -> str:
        head = f"  [{self.rule}] " if self.rule else "  "
        fresh = ""
        if self.rule:
            fresh = (f"｜摘要 新鲜 {self.fresh}/过期 {self.stale}/旧算法 {self.legacy}"
                     f"/未知 {self.unknown}")
        return (f"{head}记录 {self.total}｜参照有效 {self.valid}｜void {self.void}｜"
                f"empty {self.empty}｜真分歧 {self.diverged}｜正向零分歧 {self.real}{fresh}\n"
                f"{head}有效率 {self.valid_rate:.0%}（阈值 {MIN_VALID_RATE:.0%}）｜"
                f"末尾连续 {self.streak}/{self.need}")


def _verdict_from_records(recs: list[ShadowRecord], need: int,
                          *, rule: str = "", scope: str = "同摘要") -> PromotionVerdict:
    """判定核心（0.88.0 抽出）：全局与逐规则判据共用这一份，口径不许分叉。

    - **有效率**：`control_ok` 占比 < 80% → 整批 HOLD，点名 void 原因分布。
      抄 Datadog status corrections「void 不进分母、必填 reason」，阈值取 REC-009
      VOID 20% 的补数；
    - **分母只数正向单元格**：`control_ok && !empty && !diverged` 才算一次零分歧。
      `empty`（两侧 0 命中）是 vacuous assertion（mutation testing 的假证据），
      `void`（参照没跑成）按 Scientist「control 异常永远算 mismatch」作废——
      两者都不进分子分母，也不打断连续段；
    - **真分歧打断连续**：`diverged` 不剔除，streak 归零，必须重新攒够 need 个。
    """
    total = len(recs)
    valid = sum(1 for r in recs if r.control_ok)
    void = total - valid
    empty = diverged = real = 0
    # 只看**末尾**连续段，不取历史最大值：中途攒够 20 之后又出现分歧，
    # 说明新实现仍会咬人，旧证据必须作废（ROADMAP「最近 N 次」的字面语义）。
    streak = 0
    rate = (valid / total) if total else 0.0

    v = PromotionVerdict(False, "", need, total, valid, void, valid_rate=rate, rule=rule)

    if total == 0:
        v.reason = f"证据不足：0/{need} 次运行（{scope}下无记录）"
        return v
    if rate < MIN_VALID_RATE:
        reasons: dict[str, int] = {}
        for r in recs:
            if not r.control_ok:
                k = r.void_reason or "unknown"
                reasons[k] = reasons.get(k, 0) + 1
        detail = "、".join(f"{k}×{n}" for k, n in sorted(reasons.items(), key=lambda x: -x[1]))
        v.empty = sum(1 for r in recs if r.control_ok and r.empty)
        v.diverged = sum(1 for r in recs if r.control_ok and not r.empty and r.diverged)
        v.reason = (f"有效率 {rate:.0%} < {MIN_VALID_RATE:.0%}：{void}/{total} 次参照未跑成"
                    f"（{detail}）——整批作废，不进分母")
        return v

    for r in recs:
        if not r.control_ok:
            continue
        if r.empty:
            empty += 1
            continue
        if r.diverged:
            diverged += 1
            streak = 0
            continue
        real += 1
        streak += 1

    v.empty, v.diverged, v.real, v.streak = empty, diverged, real, streak
    if streak >= need:
        v.ok = True
        v.reason = (f"最近 {need} 个连续正向零分歧单元格，可进入切换评审"
                    f"（分母外 empty {empty} / void {void}，真分歧 {diverged} 已打断过）")
    else:
        v.reason = (f"末尾连续正向零分歧 {streak}/{need}——"
                    f"empty {empty}、void {void} 不进分母，真分歧 {diverged} 次打断连续")
    return v


def promotion_detail(ledger: Path, need: int = 20, rules_digest_value: str = "") -> PromotionVerdict:
    """引擎整体判据（兼容入口）：同一份全局 rules_digest，全仓一个结论。

    全局摘要一改（哪怕是新增一条无关规则）全部历史证据作废——这是 ROADMAP §3.1
    刻意的防作弊。想要「按规则各自掌权」用 ``promotion_by_rule``。
    """
    recs = load(ledger)
    if rules_digest_value:
        recs = [r for r in recs if r.rules_digest == rules_digest_value]
    return _verdict_from_records(recs, need)


def _fresh_records(rule: str, rows: list[ShadowRecord], rules_dir: Path | None
                   ) -> tuple[list[ShadowRecord], dict[str, int]]:
    """单规则摘要新鲜度（口径抄 cli.py 的 exposure，0.13.0 已实战验证）：

    - `digest_version` 不等于当前 → 旧算法，无从比较，过期；
    - 有 `rule_digest` 但值与当前规则不符 → 规则改过，旧证据作废；
    - 无 `rule_digest` 但该规则已有带摘要的记录 → 摘要时代之前的产物，过期；
    - 无 `rule_digest` 且该规则从未有过摘要 → 未知（老记录，不当作过期）。
    """
    cur_ver = RULE_DIGEST_VERSION
    digests = {r.rule_digest for r in rows if r.rule_digest}
    fresh: list[ShadowRecord] = []
    counts = {"fresh": 0, "stale": 0, "legacy": 0, "unknown": 0}
    for r in rows:
        if int(r.digest_version or 0) != cur_ver:
            counts["legacy"] += 1
            continue
        rd = r.rule_digest
        if not rd:
            if digests:
                counts["stale"] += 1   # 已进入摘要时代，这条是旧产物
            else:
                counts["unknown"] += 1
                fresh.append(r)         # 该规则从未有摘要：计入但标未知
            continue
        cur = rule_digest(rules_dir, rule) if rules_dir else ""
        if cur and rd != cur:
            counts["stale"] += 1
            continue
        fresh.append(r)
        counts["fresh"] += 1
    return fresh, counts


def promotion_by_rule(ledger: Path, need: int = 20, rules_dir: Path | None = None
                      ) -> dict[str, PromotionVerdict]:
    """按 rule_id 分批掌权（执行 2026-11-27 影子切换笔记 §5 建议 4）。

    每条规则独立判：只吃自己那条规则的**新鲜**证据，一条规则改版不会废掉别条的账。
    理由串里报「哪条规则差几个」，而不是引擎整体一个 HOLD 掩盖进度。

    判定口径与 ``promotion_detail`` 完全同源（同一个 `_verdict_from_records`）；
    唯一增量是分组 + 新鲜度。control_ok 以退出码归一化——exposure 实测早期版本
    把 exit 2 记成「有效」，不看退出码会白拉高分母。
    """
    by_rule: dict[str, list[ShadowRecord]] = {}
    for r in load(ledger):
        # 以退出码为准，覆盖存下来的 control_ok（同 exposure 0.13.0 的修法）
        r.control_ok = (r.control or {}).get("exit") not in VOID_CODES
        rule = r.rule or "g01.dead-root"   # 0.13.0 前的记录无 rule 字段，全是 g01
        by_rule.setdefault(rule, []).append(r)

    out: dict[str, PromotionVerdict] = {}
    for rule, rows in by_rule.items():
        fresh, counts = _fresh_records(rule, rows, rules_dir)
        v = _verdict_from_records(fresh, need, rule=rule, scope=f"规则 {rule} 的新鲜证据")
        v.fresh, v.stale, v.legacy, v.unknown = (counts["fresh"], counts["stale"],
                                                  counts["legacy"], counts["unknown"])
        out[rule] = v
    return dict(sorted(out.items()))


def promotion_status(ledger: Path, need: int = 20, rules_digest_value: str = "") -> tuple[bool, str]:
    """`(ok, reason)` 兼容入口；完整数字用 ``promotion_detail``。"""
    v = promotion_detail(ledger, need, rules_digest_value)
    return v.ok, v.reason
