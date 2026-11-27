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


def promotion_status(ledger: Path, need: int = 20, rules_digest_value: str = "") -> tuple[bool, str]:
    """切换判据：最近 need 次、同一份规则摘要、全部零分歧。

    「同一份规则摘要」是防作弊：改了规则之后的历史不能算数，
    否则可以靠不断放宽规则把分歧清零。
    """
    recs = load(ledger)
    if rules_digest_value:
        recs = [r for r in recs if r.rules_digest == rules_digest_value]
    tail = recs[-need:]
    if len(tail) < need:
        return False, f"证据不足：{len(tail)}/{need} 次同规则运行"
    bad = [r for r in tail if r.diverged]
    if bad:
        return False, f"最近 {need} 次里有 {len(bad)} 次分歧（最后 {bad[-1].at}）"
    return True, f"最近 {need} 次零分歧，可进入切换评审"
