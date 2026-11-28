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

#: 运行结果的六态（PASS + 失败记账笔记 §5 建议 1 的五值失败枚举）。
#:
#: 为什么非要显式枚举、不能拿裸 exit 当分类（2026-11-28 本仓实证 + 联网一手）：
#:   - 同一个 exit 3：参照 allin-governance 的 govlib.py 定义成 EXIT_ENV，本仓 CLI
#:     把「参照输出被截断」也强行改写成 3 借道作废，台账 45 条 exit=3 全是 truncated。
#:     裸数字 3 同时表示「环境失败」和「输出截断」两种语义，靠 void_reason 事后打补丁。
#:   - pytest ExitCode：0=OK / 1=TESTS_FAILED / 2=INTERRUPTED / 3=INTERNAL_ERROR /
#:     4=USAGE_ERROR / 5=NO_TESTS；本仓参照把 3 定义成 ENV，与 pytest 的 INTERNAL 撞车。
#:   - sysexits(3) 官方明写 "This interface has been deprecated... Its use is discouraged"、
#:     BUGS 段 "The choice of an appropriate exit value is often ambiguous"——
#:     数字到语义的映射本来就不唯一，必须有显式 status + exit_owner。
#:
#: 五值失败口径抄失败记账笔记 §5 建议 1（sysexits + GitLab retry:when + pytest ExitCode）：
#: FAIL=被测对象真报错；CONFIG=调用方/配置错；TIMEOUT=超时；ENV=依赖不可用；
#: INTERNAL=内部兜底（含 exit 3、输出截断）。PASS 是成功态，与前五者互斥。
VALID_STATUSES = frozenset({"PASS", "FAIL"})
VOID_STATUSES = frozenset({"CONFIG", "TIMEOUT", "ENV", "INTERNAL"})
STATUSES = VALID_STATUSES | VOID_STATUSES

#: 谁产生的退出码（笔记建议 1 的 exit_owner）：
#: ref=参照实现；dsl=本仓候选实现；runner=跑参照的外壳（CLI/subprocess）。
EXIT_OWNERS = frozenset({"ref", "dsl", "runner"})

#: 连续 VOID 的熔断阈值。抄 Azure Architecture Center "Circuit Breaker pattern"：
#: "If the number of recent failures exceeds a specified threshold within a given
#: time period, the proxy is placed into the Open state"——参照侧连着若干次没跑成，
#: 说明 harness 现在坏了，即使历史证据再多也必须停止放行（ fail fast）。
#: 3 次阈值沿用失败记账笔记 §5 建议 4 的「3 次尝试」量级，属本项目自定。
VOID_CIRCUIT_THRESHOLD = 3

#: 选择性重试：只对「瞬时故障」开放，上限 2 次（共 3 次尝试）。
#: 抄 Azure "Retry pattern"："If the fault indicates that the failure isn't transient
#: or is unlikely to be successful if repeated, the application should cancel the
#: operation and report an exception." —— FAIL（被测对象真报错）绝不重试。
#: 上限 2 抄 Bazel flaky / GitLab retry:max。
RETRYABLE_STATUSES = frozenset({"ENV", "TIMEOUT"})
MAX_RETRIES = 2

#: 超时分层：硬上限按类别（抄 Bazel size→timeout，缩到本仓秒级三档）；
#: 软阈值 = max(10s, ceil(1.25 × p95_success))，只用成功样本（抄 kserve PR #5933
#: "Only successful job durations are used for timeout calculation"）。
#: 样本 < P95_MIN_SAMPLES 时回落类上限，标 timeout_basis=class_default。
TIMEOUT_CLASS_LIMITS_S = {"small": 60, "medium": 300, "large": 900}
TIMEOUT_FLOOR_S = 10
P95_FACTOR = 1.25
P95_MIN_SAMPLES = 20
P95_QUANTILE = 0.95

#: 掌权比例阶梯（抄 LaunchDarkly 教程 1%→5%→10%→25%→50%→100%）。
ROLLOUT_STEPS = (1, 5, 10, 25, 50, 100)


def classify_status(exit_code: int | None, *, void_reason: str = "") -> str:
    """退出码 → 六态 status。数值口径集中在此，不许各处散落 if exit==N。

    `void_reason` 只做细分消歧，不改变大类：exit 3 无论 env 还是 truncated 都归
    INTERNAL（笔记 §5 建议 1 明定 exit 3 = INTERNAL 兜底），细分原因留在 void_reason。
    未知非 0 码一律 INTERNAL——「不知道」不能塞进 PASS/FAIL 冒充有效证据。
    """
    if exit_code is None:
        return "INTERNAL"
    if exit_code == 0:
        return "PASS"
    if exit_code == 1:
        return "FAIL"
    # exit 3 必须在 void_reason 判定之前拦截：笔记 §5 建议 1 明定 exit 3 = INTERNAL
    # 兜底，参照 ENV 与截断伪装两种语义都归它，大类不让 void_reason 改写（细分留 reason）。
    if exit_code == 3:
        return "INTERNAL"
    if exit_code in {2, 4, 64, 78}:        # CPython usage / pytest USAGE / sysexits USAGE+CONFIG
        return "CONFIG"
    if exit_code == 124 or void_reason == "timeout":
        return "TIMEOUT"
    if exit_code in {125, 126, 127, 69} or void_reason == "env":  # sysexits UNAVAILABLE
        return "ENV"
    return "INTERNAL"                      # 未知非 0 码兜底，绝不冒充 PASS/FAIL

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
    #: 这次运行到底发生了什么（六态枚举，失败记账 §5 建议 1）。
    #: 旧台账无此字段 → load() 时从 control.exit + void_reason 反推，判据不变。
    status: str = ""
    #: 退出码是谁产生的：ref / dsl / runner（禁止只存裸数字）。
    exit_owner: str = ""
    #: 从参照输出里解析出的 finding 条数（0 = 格式漂移的典型信号）。
    #: 旧记录无此字段 → load() 回落到 control.findings，保持判据不变。
    #: 与 `agree` 的区别：agree 是与 candidate 的**交集**，parsed 是参照单侧解析总数；
    #: parsed==0 而 candidate>0 必须标 SUSPECT 强制人工，不能静默当「零分歧」。
    parsed: int = -1
    #: 参照自称报了 N 条、正则却解析出 0 条，且 candidate 有 finding ——
    #: 「参照没报」与「正则失配」在数据上一样，必须单列强制人工（见影子切换笔记 §3.1）。
    suspect: bool = False
    #: 重试信息（失败记账 §5 建议 4）：总尝试次数、是否重试后通过。
    #: 只有 ENV/TIMEOUT 才允许重试；status 仍是 PASS/FAIL 六态之一，
    #: 「重试后通过」用独立字段标注，不新增第七态污染 status 闭集。
    attempt: int = 1
    passed_after_retry: bool = False
    #: 超时口径（失败记账 §5 建议 5）：实际阈值(秒)、阈值依据、本次耗时(毫秒)。
    timeout_s: int = 0
    timeout_basis: str = ""      # class_default / p95 / ""
    duration_ms: int = 0
    #: 负向对照（Scientist negative control）：两条观测都调用 control 时，
    #: 比对器本应给出零分歧。若它自己也报分歧，说明比对器有 bug。
    negative_control: bool = False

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


def _at_timestamp(value: str) -> float | None:
    """ISO 时点 → Unix 秒；解析失败返回 None（不猜、不静默当「现在」）。"""
    try:
        dt = _dt.datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()          # 旧账无时区的时点按本机本地时间解释
    return dt.timestamp()


def _window_durations(samples: list[tuple[str, int]], window_days: int,
                      now: str = "") -> list[int]:
    """只保留 `[now-window_days, now]` 内的成功耗时（p95 滑动窗口）。

    一手依据：Prometheus `histogram_quantile` 文档明写
    "Use the `rate()` function to specify the time window for the quantile
    calculation"——分位数必须绑定时间窗，不能用全历史把陈旧样本当现状。
    窗口内 0 观测时文档返回 NaN；这里回落类上限（不猜阈值）。
    """
    now_ts = _at_timestamp(now) if now else _dt.datetime.now().astimezone().timestamp()
    if now_ts is None:
        now_ts = _dt.datetime.now().astimezone().timestamp()
    lo = now_ts - window_days * 86400
    out: list[int] = []
    for at, ms in samples:
        ts = _at_timestamp(at)
        if ts is None or not (lo <= ts <= now_ts):
            continue
        if isinstance(ms, int) and ms > 0:
            out.append(ms)
    return sorted(out)


def resolve_timeout(category: str = "medium",
                    success_durations_ms: list[int] | None = None, *,
                    window_days: int = 0,
                    samples: list[tuple[str, int]] | None = None,
                    now: str = "") -> tuple[int, str]:
    """超时分层：按类别给硬上限，按成功样本 p95 给软阈值（失败记账 §5 建议 5）。

    返回 `(timeout_s, basis)`。样本不足 20 条时用类上限（`class_default`），
    绝不拿失败样本算 p95——失败样本可能提前超时/报错，会把阈值拉歪
    （kserve PR #5933："Only successful job durations are used"）。

    滑动窗口（REC-048 §6 第 3 项）：显式传 `window_days>0` 且给 `samples`
    `[(ISO时点, 耗时ms)]` 时，只取窗口内样本，依据标记为 `p95_window`；
    **不传则完全走旧全历史口径，依据仍为 `p95`，旧调用逐条等价**。
    """
    cap = TIMEOUT_CLASS_LIMITS_S.get(category, TIMEOUT_CLASS_LIMITS_S["medium"])
    if window_days > 0 and samples is not None:
        good = _window_durations(samples, window_days, now)
        basis = "p95_window"
    else:
        good = sorted(d for d in (success_durations_ms or []) if d and d > 0)
        basis = "p95"
    if len(good) < P95_MIN_SAMPLES:
        return cap, "class_default"
    # nearest-rank p95：索引 = ceil(q*n) - 1，不需要第三方统计库。
    import math
    idx = max(0, min(math.ceil(P95_QUANTILE * len(good)) - 1, len(good) - 1))
    p95 = good[idx]
    soft = max(TIMEOUT_FLOOR_S, math.ceil(P95_FACTOR * p95 / 1000))
    return min(soft, cap), basis


def run_reference_with_retry(cmd: str, root: Path, *, timeout_s: int,
                             max_retries: int = MAX_RETRIES,
                             runner=None) -> tuple[int, str, int, bool, int]:
    """带选择性重试的参照执行（失败记账 §5 建议 4）。

    只对 ENV/TIMEOUT 重试；FAIL（被测对象真报错）与 CONFIG（调用方写错）
    一律立即返回——抄 Azure Retry「非瞬时故障应 cancel」与 GitLab
    `retry:when` 的白名单语义。返回 `(code, out, attempt, passed_after_retry, duration_ms)`。
    `duration_ms` 是**最后一次**尝试的耗时，只有成功那次才该进 p95 样本。
    重试使用同一个 timeout_s，不放宽阈值（笔记明令「不允许重跑时把超时调大」）。
    """
    import time
    if runner is None:
        runner = run_reference
    attempt = 0
    while True:
        attempt += 1
        t0 = time.monotonic()
        code, out = runner(cmd, root, timeout_s)
        duration_ms = int((time.monotonic() - t0) * 1000)
        status = classify_status(code, void_reason=VOID_CODES.get(code, ""))
        can_retry = status in RETRYABLE_STATUSES and attempt <= max_retries
        if not can_retry:
            return code, out, attempt, (attempt > 1 and status == "PASS"), duration_ms


def negative_control_record(control_lines: set[tuple[str, int]],
                            candidate_lines: set[tuple[str, int]],
                            root: Path | None = None, digest: str = "",
                            rule: str = "negative-control") -> ShadowRecord:
    """Scientist negative control：两侧都调用 control，比对器本应零分歧。

    这里把「同一份参照跑两遍」的第二遍当 candidate 喂进 `compare`。
    若连它都 diverged，说明 (path,line) 比对器自身有 bug（如行号归一化错误），
    整套影子证据作废——抄 Scientist README："consider starting with an
    experiment in which both the `try` and `use` blocks invoke the control method"。
    """
    from .evaluator import RuleResult
    from .values import Verdict
    from .diagnostics import Diagnostic

    cand = [RuleResult("negative-control", Verdict.PASS, 0,
                       findings=[Diagnostic("F-NEG-CTRL", p, ln, 1, "negative control")
                                 for p, ln in sorted(candidate_lines)])]
    rec = compare(cand, 0, control_lines, root, digest, candidate_code=0,
                  rule=rule, negative_control=True)
    return rec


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
            rule: str = "", *,
            reported: int = -1,
            parsed: int | None = None,
            timeout_s: int = 0, timeout_basis: str = "", duration_ms: int = 0,
            negative_control: bool = False) -> ShadowRecord:
    """构造一条影子记录。新增参数全部是**关键字**且带默认值——
    旧调用点（位置参数到 rule 为止）逐条等价，不受影响。

    `reported` 是参照自称的 finding 条数（从输出 `blocking N` 解析），
    `parsed` 是正则实际解析出的条数（缺省取 ref_lines 长度）。
    两者背离是「参照没报 vs 正则失配」的判别信号，见 `suspect`。
    """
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
    n_parsed = len(ref) if parsed is None else parsed
    # SUSPECT：参照解析出 0 条而 candidate 有产物。这时「参照真的没报」与
    # 「参照输出格式变了、正则没匹配上」在数据上完全一样，既不能记 agree（放过失配），
    # 也不能记真分歧（冤枉 candidate）——单列强制人工（影子切换笔记 §3.1 最后一行）。
    # CLI 侧 reported>0 且 parsed 对不上会先走 parse_mismatch 作废；
    # 这里判的是「参照 exit=0、解析 0 条、我方有产物」这类静默失配。
    suspect = bool(control_ok and n_parsed == 0 and cur)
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
        # 五值地基：status 独立按六态分类，不再靠裸 exit / control_ok 布尔。
        # exit_owner=ref：这里的 ref_code 是参照侧退出码；候选侧另记在 candidate.exit。
        status=classify_status(ref_code, void_reason=void_reason),
        exit_owner="ref",
        empty=(not cur and not ref),
        universe=("tracked" if root is not None and (Path(root) / ".git").exists() else "walk"),
        rid=__import__("uuid").uuid4().hex[:16],
        commit=_head(root) if root is not None else "",
        replay=_replay_state(root),
        replayable=(_replay_state(root) == "replayable"),
        parsed=n_parsed,
        suspect=suspect,
        timeout_s=timeout_s,
        timeout_basis=timeout_basis,
        duration_ms=duration_ms,
        negative_control=negative_control,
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
        # 向后兼容：0.89.0 前的记录没有 status/exit_owner，按 control.exit + void_reason
        # 反推。关键是**不改变判据结果**：旧 control_ok 的真实含意就是 exit 不在 VOID_CODES
        # （即 {0,1} 有效），而 classify_status 把 {0,1} 判成 {PASS,FAIL}⊆VALID_STATUSES，
        # 其余全部 VOID——两个口径逐条等价（见 test_status_backfill_equivalent_to_control_ok）。
        if not d.get("status"):
            exit_code = (d.get("control") or {}).get("exit")
            d["status"] = classify_status(exit_code, void_reason=d.get("void_reason", ""))
        if not d.get("exit_owner"):
            d["exit_owner"] = "ref"     # 旧台账的 control.exit 全部来自参照侧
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
    #: SUSPECT：参照自称有 finding、正则解析出 0 条且 candidate 有产物——
    #: 「参照没报」与「正则失配」无法区分，必须人工看，不进分母且打断连续。
    suspect: int = 0
    #: 末尾连续 VOID 条数（circuit breaker）：≥ VOID_CIRCUIT_THRESHOLD 直接 HOLD。
    void_streak: int = 0
    #: 重试统计（失败记账 §5 建议 4）：重试过的记录数 / 重试后通过数。
    retried: int = 0
    passed_after_retry: int = 0
    #: 负向对照是否通过（Scientist）：True=已测且零分歧；False=比对器自身报分歧 → HOLD。
    negative_control_ok: bool | None = None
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
        extra = ""
        if self.suspect:
            extra += f"｜SUSPECT {self.suspect}（需人工）"
        if self.void_streak:
            extra += f"｜末尾连续 void {self.void_streak}/{VOID_CIRCUIT_THRESHOLD}"
        if self.retried:
            extra += f"｜重试 {self.retried}（重试后通过 {self.passed_after_retry}）"
        if self.negative_control_ok is False:
            extra += "｜负向对照 FAIL（比对器自身有分歧）"
        return (f"{head}记录 {self.total}｜参照有效 {self.valid}｜void {self.void}｜"
                f"empty {self.empty}｜真分歧 {self.diverged}｜正向零分歧 {self.real}{fresh}{extra}\n"
                f"{head}有效率 {self.valid_rate:.0%}（阈值 {MIN_VALID_RATE:.0%}）｜"
                f"末尾连续 {self.streak}/{self.need}")


def sync_status(rec: ShadowRecord) -> ShadowRecord:
    """改了 control_ok / void_reason 之后同步 status（CLI 事后作废时用）。

    作废时大类取 INTERNAL，细分原因留在 void_reason（truncated/parse_mismatch），
    这样「为什么作废」可机读、「哪一类失败」不丢。
    """
    if not rec.control_ok and rec.status in VALID_STATUSES:
        rec.status = "INTERNAL"
    elif rec.control_ok and rec.status in VOID_STATUSES:
        rec.status = classify_status((rec.control or {}).get("exit"), void_reason=rec.void_reason)
    return rec


def _is_valid(rec: ShadowRecord) -> bool:
    """这条参照是否真跑成了。status 优先（0.89.0 五值地基）；
    旧式合成记录只有 control_ok 没有 status 时回落到布尔，保持向后兼容。"""
    if rec.status:
        return rec.status in VALID_STATUSES
    return rec.control_ok


def _is_void(rec: ShadowRecord) -> bool:
    if rec.status:
        return rec.status in VOID_STATUSES
    return not rec.control_ok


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
    # 负向对照单列：它检验的是「比对器本身」，不是被测规则。
    # 任何一条负向对照自己 diverged → 比对器有 bug，整套证据作废（Scientist）。
    # 负向对照既不进正向分母，也不进有效率分母。
    controls = [r for r in recs if r.negative_control]
    recs = [r for r in recs if not r.negative_control]

    total = len(recs)
    valid = sum(1 for r in recs if _is_valid(r))
    void = total - valid
    empty = diverged = real = 0
    # 只看**末尾**连续段，不取历史最大值：中途攒够 20 之后又出现分歧，
    # 说明新实现仍会咬人，旧证据必须作废（ROADMAP「最近 N 次」的字面语义）。
    streak = 0
    rate = (valid / total) if total else 0.0

    v = PromotionVerdict(False, "", need, total, valid, void, valid_rate=rate, rule=rule)
    if controls:
        v.negative_control_ok = all(not r.diverged for r in controls)
    # 末尾连续 void（circuit breaker）：从后往前数，遇到第一条非 void 即停。
    # 抄 Azure Circuit Breaker「失败次数超过阈值 → Open 立即失败」——
    # 最近连着若干条参照没跑成，说明 harness 现在坏了，历史证据再多也不能放行。
    v.void_streak = 0
    for r in reversed(recs):
        if not _is_void(r):
            break
        v.void_streak += 1

    if controls and not v.negative_control_ok:
        v.reason = ("负向对照 FAIL：同一份参照跑两遍，比对器却报了分歧——"
                    "(path,line) 归一化或退出码比对自身有 bug，整套证据作废")
        return v
    if total == 0:
        v.reason = f"证据不足：0/{need} 次运行（{scope}下无记录）"
        return v
    if rate < MIN_VALID_RATE:
        reasons: dict[str, int] = {}
        for r in recs:
            if _is_void(r):
                # status 是分类（为什么作废），void_reason 是细分（哪一类失败）。
                # 两者都点名：status 让分母构成可机读，void_reason 保留历史口径。
                k = f"{r.status}/{r.void_reason}" if r.status else (r.void_reason or "unknown")
                reasons[k] = reasons.get(k, 0) + 1
        detail = "、".join(f"{k}×{n}" for k, n in sorted(reasons.items(), key=lambda x: -x[1]))
        v.empty = sum(1 for r in recs if _is_valid(r) and r.empty)
        v.diverged = sum(1 for r in recs if _is_valid(r) and not r.empty and r.diverged)
        v.reason = (f"有效率 {rate:.0%} < {MIN_VALID_RATE:.0%}：{void}/{total} 次参照未跑成"
                    f"（{detail}）——整批作废，不进分母")
        return v

    suspect = retried = passed_after_retry = 0
    for r in recs:
        if not _is_valid(r):
            continue
        if r.attempt > 1:
            retried += 1
            if r.passed_after_retry:
                passed_after_retry += 1
        # SUSPECT 必须人工看：既不算真分歧也不算零分歧，但同样打断连续段——
        # 在人工裁决前不敢把它当有效证据，否则正则失配会静默放过去。
        if r.suspect:
            suspect += 1
            streak = 0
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
    v.suspect, v.retried, v.passed_after_retry = suspect, retried, passed_after_retry

    # 两个硬 HOLD：比 streak 优先级更高，因为它们说明「分母本身不可信 / harness 坏了」。
    if suspect:
        v.reason = (f"SUSPECT {suspect} 条需人工裁决（参照自称有 finding、正则解析出 0 条"
                    f"且我方有产物——参照没报与正则失配无法区分），裁决前不放行")
        return v
    if v.void_streak >= VOID_CIRCUIT_THRESHOLD:
        v.reason = (f"末尾连续 {v.void_streak} 条参照未跑成（≥{VOID_CIRCUIT_THRESHOLD}）——"
                    f"circuit breaker 跳闸：harness 当前不可用，即使历史有 {streak} 连也不放行")
        return v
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
        # status 与归一化后的 control_ok 强制同口径：VOID_CODES={2,3,124,125} 比
        # classify_status 的 VOID 集小（后者还含 4/69/126/127），边界码上会分叉。
        # 真实台账 exit 仅 {0,1,2,3,125} 本就一致；此同步只在边界码生效，
        # 保证引入五值地基后判据结果与 0.88.0 逐条等价（不借机改口径）。
        if r.status and _is_valid(r) != r.control_ok:
            r.status = classify_status((r.control or {}).get("exit"), void_reason=r.void_reason)
            if (r.status in VALID_STATUSES) != r.control_ok:
                r.status = "PASS" if r.control_ok else "INTERNAL"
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


def coverage_cells(recs: list[ShadowRecord]) -> dict[str, set[tuple[str, str]]]:
    """四元组之「覆盖达标」：按 (rule_id → {(仓, 判定域)}) 数正向零分歧单元格。

    抄 McKeeman 的覆盖率口径 + rule of three 的独立性要求：计数单元是
    「(rule_id, 仓, 输入形态)」，不是「运行次数」。同一个仓同一条规则重复跑
    20 次只算 1 格——否则同一批语料刷 20 遍就能伪造「覆盖达标」。
    只有 valid && !empty && !diverged && !suspect 的记录才算一格。
    """
    out: dict[str, set[tuple[str, str]]] = {}
    for r in recs:
        if r.negative_control or not _is_valid(r) or r.empty or r.diverged or r.suspect:
            continue
        rule = r.rule or "g01.dead-root"
        out.setdefault(rule, set()).add((r.root, r.universe or "walk"))
    return out


def promotion_quartet(ledger: Path, need: int = 20, rules_digest_value: str = "",
                      *, rules_dir: Path | None = None,
                      need_rules: int = 1) -> PromotionVerdict:
    """四元组判据（影子切换 §5 建议 1）：

    `PROMOTE = 零未解释分歧 ∧ 覆盖达标 ∧ 参照侧有效 ∧ 噪声底已测`

    - 前两条来自 `_verdict_from_records`（streak ≥ need）+ `coverage_cells`；
    - 第三条是有效率阈值（已在核心里）；
    - 第四条是 negative control（已在核心里，无对照记录时 `None`，视为「未测」）。

    这是**显式 opt-in 的收紧入口**：默认 `promotion_status` / `promotion_detail`
    口径不变，调用本函数才启用覆盖 + 噪声底两道新门槛——保证旧账逐条等价。
    """
    recs = load(ledger)
    if rules_digest_value:
        recs = [r for r in recs if r.rules_digest == rules_digest_value]
    v = _verdict_from_records(recs, need)
    if not v.ok:
        return v
    if v.negative_control_ok is not True:
        v.ok = False
        v.reason = "噪声底未测：缺少 negative control 记录（同参照跑两遍应零分歧），不予放行"
        return v
    cells = coverage_cells(recs)
    covered = sum(1 for k, vset in cells.items() if len(vset) >= need)
    if len(cells) < need_rules or covered < need_rules:
        v.ok = False
        v.reason = (f"覆盖未达标：{len(cells)} 条规则有正向单元格，"
                    f"其中 {covered} 条各达 {need} 个不同(仓,判定域)单元格"
                    f"（要求 ≥{need_rules} 条规则达标）")
        return v
    v.reason = (f"四元组通过：{need} 连正向零分歧 + 覆盖 {covered} 条规则×{need} 单元格"
                f" + 有效率 {v.valid_rate:.0%} + 噪声底已测")
    return v


def promotion_status(ledger: Path, need: int = 20, rules_digest_value: str = "") -> tuple[bool, str]:
    """`(ok, reason)` 兼容入口；完整数字用 ``promotion_detail``。"""
    v = promotion_detail(ledger, need, rules_digest_value)
    return v.ok, v.reason
