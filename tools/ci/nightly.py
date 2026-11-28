#!/usr/bin/env python
"""夜间影子编排：夹具比对 → 按结果喂 guard（REC-049 §5 第 1 项「真 CI 接线」）。

rollout.yml 是 source of truth：这个脚本**不决定**比例，只把本轮观察
（有没有新分歧）交给 `rollout guard`，由守卫决定降不降。

为什么用 conformance 夹具而不是真实 fleet：CI 拿不到本地发布区；
「判据退步」这类触发信号在夹具上同样会出现。真实 fleet 的夜间扫描
仍留在本地（同一套 guard 入口，喂的是真实 void_rate / divergence）。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))   # 从仓外/CI 直跑时也能 import govrule

# 环境绑定用例：这些 valid 用例断言的路径只存在于特定机器的文件系统上
# （g20 ownership 半边要求「路径在本机存在」）。在别的机器上它们**必然**红，
# 那是换机差异，不是判据退步——与 shadow-classes 的差异类同一性质。
# 判定条件是「断言的根路径在本机不存在」，不是硬编码机器名。
ENV_BOUND_CASES = {"g20-self-anchor-ok-byname", "g20-self-anchor-ok-byhost"}
ENV_BOUND_ROOT = Path("D:/projects/repos")  # gov-paths: allow 描述他机布局的常量，非本机路径
STEPS: list[tuple[str, list[str]]] = [
    ("conformance", [sys.executable, "-m", "govrule", "conformance",
                     "--suite", "conformance", "--rules", "rules"]),
    ("selftest", [sys.executable, "-m", "govrule", "selftest",
                  "--cases", "selftest/cases.yml"]),
]


def main() -> int:
    failures: dict[str, int] = {}
    env_bound_only = False
    for name, cmd in STEPS:
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if name == "selftest" and proc.returncode not in (0,):
            failed_ids = set(re.findall(r"FAIL\s+(\S+)", proc.stdout or ""))
            if failed_ids and failed_ids <= ENV_BOUND_CASES                     and not ENV_BOUND_ROOT.exists():
                # 全部失败都落在环境绑定用例上，且本机确实没有那块盘：
                # 判「换机差异」，不算新分歧——否则夜里必红，守卫永远触发。
                print("== [env-bound] selftest 失败全部属于环境绑定用例"
                      f"（{ENV_BOUND_ROOT} 不在本机），不计入分歧")
                env_bound_only = True
                proc = subprocess.CompletedProcess(cmd, 0, stdout=proc.stdout,
                                                   stderr=proc.stderr)
        failures[name] = proc.returncode
        tail = (proc.stdout or "").strip().splitlines()[-3:]
        for line in tail:
            print(f"  [{name}] {line}")
        print(f"== {name}: exit {proc.returncode}")

    new_divergence = any(rc != 0 for rc in failures.values())
    if new_divergence:
        print("== 观察到分歧（夹具退出非 0）→ guard 输入 new_divergence=True")

    from govrule.yamlite import parse_all   # noqa: PLC0415
    data = parse_all((ROOT / "rules-exec" / "rollout.yml")
                     .read_text(encoding="utf-8"))[0].data
    active = [r for r, st in (data.get("rules") or {}).items()
              if int((st or {}).get("percent") or 0) > 0]
    if not active:
        print("== 全员 0%（影子态）：无需 guard")
        return 1 if new_divergence else 0

    rc = 0
    for rule in active:
        cmd = [sys.executable, "-m", "govrule", "rollout", "guard",
               "--config", "rules-exec/rollout.yml", "--rule", rule]
        if new_divergence:
            cmd.append("--new-divergence")
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        print((proc.stdout or proc.stderr or "").strip())
        if proc.returncode != 0:
            rc = proc.returncode
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
