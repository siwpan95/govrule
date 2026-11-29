"""掌权比例灰度与反向影子（影子切换 §5 建议 5）。

背景：判据分批（0.88.0）解决的是「哪些规则可以掌权」，本模块解决的是
「**多大比例**的请求真正由新实现掌权，以及出问题怎么退回 0%」。

一手依据：
- LaunchDarkly 教程给出比例阶梯 1%→5%→10%→25%→50%→100%，并要求
  guarded rollout 在指标回归时自动回滚；
- Fowler "Feature Toggles"：canary cohort 用 user ID 取模，同一用户稳定落在同一档；
- Google CRE "dark launch"：异常时 "drop the dark launch traffic fraction back down to 0%"；
- Scientist：读行为切换后旧实现继续跑一段时间（本模块用 reverse shadow 表达）。

本模块是**纯函数 + 配置态**，不碰判据核心（`shadow.py`）。掌权比例只影响
「谁的回答被采纳」，不影响台账记账——影子证据无论比例如何都照常累积。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import contextlib
import errno
import os
import time as _time
from dataclasses import dataclass
from pathlib import Path

from .yamlite import parse_all

#: 比例阶梯（抄 LaunchDarkly）。顺序即推进顺序，不得跳档。
ROLLOUT_STEPS = (1, 5, 10, 25, 50, 100)

#: 配置 schema 版本。字段结构变了必须升版本，load 遇到未知版本直接报错——
#: 静默按旧格式读会把「比例 5%」读成 0%，等于悄悄关掉灰度却无人知晓。
ROLLOUT_CONFIG_VERSION = 1
DEFAULT_ROLLOUT_CONFIG = "rules-exec/rollout.yml"

#: 参照侧 void 率熔断线（与 guard_action 的 0.20 同一口径）。
#: Flagger 一手："if the failed checks threshold is reached, stops the analysis
#: and rolls back the canary"——阈值必须是显式配置/常量，不能临时口算。
VOID_GUARD_THRESHOLD = 0.20


def _bucket(rule: str, actor: str) -> int:
    """稳定分桶 0..99（抄 Fowler「user ID 取模」）。

    用 sha256 而非 Python 内置 hash：内置 hash 带随机种子，跨进程不稳定——
    同一 actor 两次运行会被分到不同桶，等于没有 sticky 会话，比例放量失去意义。
    """
    digest = hashlib.sha256(f"{rule}\x00{actor}".encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % 100


def in_rollout(rule: str, actor: str, percent: int) -> bool:
    """这个 actor 是否归新实现掌权。0% 全员影子 / 100% 全员掌权。"""
    if percent <= 0:
        return False
    if percent >= 100:
        return True
    return _bucket(rule, actor) < percent


#: 兼容别名：rollout_fraction 就是「当前比例」（百分数），保留给配置读取方。
def rollout_fraction(state: "RolloutState") -> int:
    return state.percent


@dataclass
class RolloutState:
    """单条规则的掌权状态。

    direction:
      - ``forward``  : 参照掌权，DSL 影子观察；
      - ``reverse``  : DSL 掌权，旧参照当 candidate 反向影子（切换后的过渡态）。
    """
    rule: str
    percent: int = 0                  # DSL 掌权比例（0=全影子，100=全掌权）
    direction: str = "forward"
    last_step_at: str = ""            # 上次升档时点（每档至少留一个完整扫描周期）
    #: 审计留痕：为什么回滚、什么时候改的。CI guarded 回滚必须能回答
    #: 「谁在什么时候把比例打回 0」——只有当前 percent 不足以复盘。
    guard_reason: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        if self.direction not in ("forward", "reverse"):
            raise ValueError(f"direction 必须是 forward/reverse，收到 {self.direction!r}")
        if not 0 <= self.percent <= 100:
            raise ValueError(f"percent 必须在 0..100，收到 {self.percent}")


def next_step(percent: int) -> int:
    """推进到下一档；已到 100% 则封顶不再升。"""
    for step in ROLLOUT_STEPS:
        if step > percent:
            return step
    return 100


def guard_action(state: RolloutState, *, new_divergence: bool = False,
                 void_rate: float = 0.0, ref_unavailable: bool = False) -> int:
    """指标触发的「降比例」动作（抄 Google drop-to-0% + LaunchDarkly guarded）。

    任何触发都**先降到 0 再诊断**，禁止「先看看再说」——这正是笔记 §4.1 写死的口径。
    返回值是新的 percent（调用方写回 state.percent）。无触发时保持当前比例。
    """
    if ref_unavailable or new_divergence or void_rate > VOID_GUARD_THRESHOLD:
        return 0
    return state.percent


def reverse_pair(state: RolloutState) -> dict[str, str] | None:
    """切换后是否要跑反向影子（旧实现当 candidate）。

    只有进入 reverse 态（DSL 已掌权）才跑；forward 态返回 None 表示不跑。
    产物明确写出谁是 control、谁是 candidate，避免「谁说了算」靠口头约定。
    """
    if state.direction != "reverse":
        return None
    return {"control": "dsl", "candidate": "ref", "rule": state.rule}


# ---------------------------------------------------------------------------
# 状态持久化与 CI guarded 回滚（REC-048 §6 第 2 项）
#
# 一手依据（Argo Rollouts / Flagger，2026-11-28 取）：
#   Argo: "The failed analysis causes the Rollout to abort, setting the canary
#          weight back to zero, and the Rollout would be considered in a `Degraded`."
#   Flagger: "if the failed checks threshold is reached, stops the analysis and
#            rolls back the canary."
# 两者共同点：阈值触发后**立即回 0**并留下状态，不靠人盯着仪表盘决定。
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _yaml_str(value: str) -> str:
    """写成 YAML 双引号标量（JSON 字符串是 YAML 1.2 的合法子集）。

    审计原因必须压成单行：换行会破坏块映射的缩进结构。用 json.dumps 转义
    引号与反斜杠，yamlite 的 `_unquote` 能读回来。
    """
    return json.dumps(str(value).replace("\n", " "), ensure_ascii=False)


def load_state(path: Path) -> dict[str, RolloutState]:
    """读 `rules-exec/rollout.yml`。文件不存在 = 全员 0%（最保守，默认影子）。

    报错而不是静默降级：配置版本不对、字段类型不对，都比「悄悄当成 0%」安全——
    后者会让 CI 以为没放量而实际上放了。
    """
    if not Path(path).exists():
        return {}
    docs = parse_all(Path(path).read_text(encoding="utf-8"))
    if not docs:
        return {}
    data = docs[0].data or {}
    version = int(data.get("version", 0))
    if version != ROLLOUT_CONFIG_VERSION:
        raise ValueError(f"rollout 配置版本 {version} 不受支持（当前 {ROLLOUT_CONFIG_VERSION}）")
    raw_rules = data.get("rules") or {}
    out: dict[str, RolloutState] = {}
    for rule, raw in raw_rules.items():
        if not isinstance(raw, dict):
            raise ValueError(f"rollout 配置 {rule!r} 不是映射")
        out[str(rule)] = RolloutState(
            rule=str(rule),
            percent=int(raw.get("percent", 0)),
            direction=str(raw.get("direction") or "forward"),
            last_step_at=str(raw.get("last_step_at") or ""),
            guard_reason=str(raw.get("guard_reason") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )
    return out


def save_state(path: Path, states: dict[str, RolloutState]) -> None:
    """原子写回（临时文件 + os.replace），按 rule 排序保证 diff 稳定。

    CI 可能在写完一半时被中断；非原子写会留下半份配置，下次 load 直接报错，
    把「回滚没生效」伪装成「配置坏了」。
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"version: {ROLLOUT_CONFIG_VERSION}", "rules:"]
    for rule in sorted(states):
        st = states[rule]
        lines.extend([
            f"  {_yaml_str(rule)}:",
            f"    percent: {st.percent}",
            f"    direction: {_yaml_str(st.direction)}",
            f"    last_step_at: {_yaml_str(st.last_step_at)}",
            f"    guard_reason: {_yaml_str(st.guard_reason)}",
            f"    updated_at: {_yaml_str(st.updated_at)}",
        ])
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, p)


# ---------------------------------------------------------------------------
# 并发写锁（REC-049 §5 第 2 项）
#
# save_state 的「临时文件 + os.replace」只保证**单次写**不撕裂，
# 不保证「读-改-写」不被并发穿插：两个 `rollout advance` 同时跑，
# 后者会用自己读到的那份旧状态把前者的升档**覆盖掉**（丢更新）。
# 因此整个「读-改-写」必须落在锁里。用 O_CREAT|O_EXCL 锁文件：
# 跨平台、无第三方依赖；持锁进程退出时总会释放（finally），
# 遗留锁按「超过 STALE_LOCK_SECONDS 且进程不在了」判定后接管。
# ---------------------------------------------------------------------------

STALE_LOCK_SECONDS = 30.0


class LockTimeout(RuntimeError):
    pass


@contextlib.contextmanager
def state_lock(path: Path, timeout: float = 10.0):
    """串行化对 `path` 的读-改-写。阻塞至多 `timeout` 秒，超时抛 LockTimeout。

    CI 里同一个 job 内串行跑多个 rollout 命令不会撞锁；真正的并发来自
    「人本地 advance」与「CI guard」同时发生——那正是要防的丢更新场景。
    """
    lock = Path(str(path) + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = _time.monotonic() + timeout
    def _try_create() -> int | None:
        """独占建锁文件；「已被占用」返回 None，其它错误继续抛。

        2026-11-29：Windows 上 `O_CREAT|O_EXCL` 撞到已存在的文件时抛的是
        **PermissionError(EACCES)**，不是 FileExistsError —— 只 catch 后者会让
        并发下的输家直接崩掉（CI 实测 1/4 概率）。EEXIST/EACCES 都按「有人持锁」处理。
        """
        try:
            return os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError as exc:
            if exc.errno in (errno.EEXIST, errno.EACCES):
                return None
            raise

    fd = None
    while True:
        fd = _try_create()
        if fd is not None:
            break
        try:
            age = _time.time() - lock.stat().st_mtime
        except OSError:
            age = 0.0
        if age > STALE_LOCK_SECONDS:
            # 遗留锁接管：持锁进程已不存在（崩溃/断电）。
            # 2026-11-29 两处修正：
            #  ① 原实现 `os.open(...)` 丢了返回值，接着 `os.write(None, ...)` 必炸；
            #  ② 更根本的是——陈旧锁文件还在，O_EXCL 永远建不出来，**接管不可能成功**。
            #     必须先删陈旧锁再抢建；两个等待者同时删也只有一个能建成，另一个照常等。
            try:
                os.unlink(lock)
            except OSError:
                pass
            fd = _try_create()
            if fd is not None:
                break
        if _time.monotonic() >= deadline:
            raise LockTimeout(f"等锁超时：{lock}")
        _time.sleep(0.05)
    try:
        os.write(fd, str(os.getpid()).encode())
        yield
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            lock.unlink()
        except OSError:
            pass


def update_state(path: Path, rule: str, mutate, *, now: str = "") -> RolloutState:
    """在锁内完成「读-改-写」；mutate(states) 返回改后的 RolloutState。

    advance / enable_reverse / apply_guard 的共同骨架。**所有**改状态的入口
    都必须走这里——绕过它等于把锁拆了。
    """
    with state_lock(path):
        states = load_state(path)
        st = mutate(states)
        states[rule] = st
        save_state(path, states)
        return st


def apply_guard(path: Path, rule: str, *, new_divergence: bool = False,
                void_rate: float = 0.0, ref_unavailable: bool = False,
                now: str = "") -> tuple[RolloutState, bool]:
    """CI 指标守卫入口：任一触发 → 落盘 0% + 留审计原因，返回 `(state, changed)`。

    `changed` 只表示**比例**是否变化（供 CI 决定退出码）；即使比例原本就是 0，
    触发原因也会写进 guard_reason，避免「回滚发生过但账上没痕迹」。
    不触发时只在规则尚未登记时补一条默认记录，不改动既有比例。
    """
    def _mutate(states: dict[str, RolloutState]) -> RolloutState:
        st = states.get(rule, RolloutState(rule=rule))
        reasons: list[str] = []
        if ref_unavailable:
            reasons.append("ref_unavailable")
        if new_divergence:
            reasons.append("new_divergence")
        if void_rate > VOID_GUARD_THRESHOLD:
            reasons.append(f"void_rate={void_rate:.2f}>{VOID_GUARD_THRESHOLD:.2f}")
        if reasons:
            before = st.percent
            st.percent = 0
            st.guard_reason = ";".join(reasons)
            st.updated_at = now or _now_iso()
            # changed 严格表示「比例发生变化」：本来就是 0% 时守卫虽触发，但不改变放量状态，
            # CI 不该因此整体阻塞（审计原因仍已落盘）。
            apply_guard.changed = before != st.percent
        else:
            apply_guard.changed = False
        return st

    st = update_state(path, rule, _mutate, now=now)
    return st, apply_guard.changed


def advance(path: Path, rule: str, *, now: str = "") -> RolloutState:
    """判据 PROMOTE 后升一档（1→5→10→25→50→100，不跳档、到顶封顶）。"""
    stamp = now or _now_iso()

    def _mutate(states: dict[str, RolloutState]) -> RolloutState:
        st = states.get(rule, RolloutState(rule=rule))
        st.percent = next_step(st.percent)
        st.last_step_at = stamp
        st.updated_at = stamp
        st.guard_reason = ""
        return st

    return update_state(path, rule, _mutate, now=now)


def enable_reverse(path: Path, rule: str, *, now: str = "") -> RolloutState:
    """切换完成后进入反向影子：旧实现当 candidate，继续观察一段时间。"""
    def _mutate(states: dict[str, RolloutState]) -> RolloutState:
        st = states.get(rule, RolloutState(rule=rule))
        st.direction = "reverse"
        st.updated_at = now or _now_iso()
        return st

    return update_state(path, rule, _mutate, now=now)
