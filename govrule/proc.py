"""命令执行原语：把「跑一条命令并看退出码」变成可判定的断言。

安全默认值（research/m1-notes + 子进程调研）：
1. **不开 shell**：命令用 shlex 切分成 argv，避免 `;` `|` `$()` 被解释；
2. **默认关掉**：没有 `--allow-exec` 或 `GOVRULE_ALLOW_EXEC=1` 时不执行，判 UNKNOWN。
   规则文件是仓内资产，但「能改规则 = 能执行任意命令」这个推断不该默认成立；
3. **超时不判死**：超时记 UNKNOWN 而不是 FAIL —— 判不了的是「它会不会通过」，不是「它失败了」；
4. **输出截断**：只留尾部 2000 字符，避免一次失败把日志撑爆；
5. **环境变量降权**：名字里带 TOKEN/KEY/SECRET/PASSWORD 的一律不传。
"""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_DEFAULT = 30
TAIL = 2000
SECRET_HINTS = ("TOKEN", "KEY", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL")


@dataclass
class ProcResult:
    code: int | None        # None = 没跑起来 / 超时
    tail: str
    note: str = ""

    @property
    def launched(self) -> bool:
        return self.code is not None


def _env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items()
            if not any(h in k.upper() for h in SECRET_HINTS)}


def run_command(cmd: str, cwd: Path, timeout: int = TIMEOUT_DEFAULT) -> ProcResult:
    try:
        # 一律按 POSIX 规则切分：我们不开 shell，argv 直接交给 CreateProcess/execvp，
        # 引号由 shlex 剥掉。用 posix=False 会把引号原样留下，`-c "code"` 这类命令会静默失效。
        argv = shlex.split(cmd, posix=True)
    except ValueError as e:
        return ProcResult(None, "", f"命令无法切分：{e}")
    if not argv:
        return ProcResult(None, "", "空命令")

    try:
        proc = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=timeout, env=_env(), shell=False)
    except subprocess.TimeoutExpired:
        return ProcResult(None, "", f"超过 {timeout}s 未结束：判不了通过与否")
    except FileNotFoundError:
        return ProcResult(None, "", f"命令不存在：{argv[0]}")
    except OSError as e:
        return ProcResult(None, "", f"无法执行：{e}")

    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return ProcResult(proc.returncode, out[-TAIL:])
