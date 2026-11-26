"""命令执行原语：把「跑一条命令并看退出码」变成可判定的断言。

这一版按 `docs/记录/2026-11-27-子进程调研笔记.md` 重写，六条默认值：

1. **不开 shell**：argv 由 shlex 切分，`;` `|` `$()` 不被解释（OWASP / pre-commit 同款）。
2. **拒绝解释器入口**：`sh -c` / `bash -c` / `cmd /c` / `python -c` / `pwsh -Command`。
   允许 `-c` 等于把 shell 从后门放回来；三家策略引擎对本地执行都无先例，这条是本项目自定红线。
3. **超时=120s，上限 900s**；先 SIGTERM，5s 后 SIGKILL；**POSIX 杀进程组、Windows `taskkill /T`**。
   `subprocess.run(timeout=)` 只 kill 直接子进程，孙进程会变孤儿——这是 Python 文档没写的坑。
4. **输出取头尾各 64 KiB 并标注省略量**，同时记 sha256 与字节数，便于事后对账。
5. **环境变量不透传**：只给白名单基线（PATH / TEMP / HOME 等），密钥类变量一律不进。
6. **默认禁执行**：须 `--allow-exec` 或 `GOVRULE_ALLOW_EXEC=1`，否则判 UNKNOWN 而不是通过。
"""

from __future__ import annotations

import hashlib
import os
import shlex
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_DEFAULT = 120
TIMEOUT_MAX = 900
GRACE = 5
KEEP = 64 * 1024

INTERPRETER_ENTRY = {
    "sh", "bash", "zsh", "dash", "cmd", "cmd.exe",
    "powershell", "powershell.exe", "pwsh", "pwsh.exe",
    # Python/Node 的 `-c` / `-e` 与 `sh -c` 等价：同一段内联代码可以再起 shell
    "python", "python.exe", "python3", "python3.exe", "py", "py.exe",
    "node", "node.exe", "perl", "perl.exe", "ruby", "ruby.exe",
}
PAYLOAD_FLAGS = {"-c", "/c", "-command", "-encodedcommand", "-e"}

#: 只传这些，别的都不传（最小权限）
ENV_ALLOW = (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
    "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LANG", "LC_ALL",
    "PYTHONIOENCODING", "PYTHONUTF8",
)


@dataclass
class ProcResult:
    code: int | None        # None = 没跑起来 / 超时 / 被拒
    output: str = ""        # 头尾截断后的输出
    note: str = ""
    digest: str = ""
    size: int = 0
    refused: str = ""       # 非空 = 被安全策略拒绝

    @property
    def launched(self) -> bool:
        return self.code is not None


def _env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in ENV_ALLOW}


def check_command(cmd: str) -> str:
    """返回拒绝理由；空串表示可以执行。"""
    try:
        argv = shlex.split(cmd, posix=True)
    except ValueError as e:
        return f"命令无法切分：{e}"
    if not argv:
        return "空命令"

    prog = Path(argv[0]).name.lower()
    if prog in INTERPRETER_ENTRY:
        for a in argv[1:]:
            if a.lower() in PAYLOAD_FLAGS:
                return (f"拒绝解释器入口 {prog} {a}：等价于开 shell，"
                        f"请写成脚本文件或用 -m 模块")
    if Path(argv[0]).suffix.lower() in {".bat", ".cmd", ".ps1"}:
        return f"拒绝 {Path(argv[0]).suffix} 脚本：会被系统 shell 解析"
    return ""


def _truncate(data: str) -> tuple[str, int, str]:
    raw = data.encode("utf-8", errors="replace")
    size = len(raw)
    if size <= 2 * KEEP:
        return data, size, hashlib.sha256(raw).hexdigest()
    head = raw[:KEEP].decode("utf-8", errors="replace")
    tail = raw[-KEEP:].decode("utf-8", errors="replace")
    omitted = size - 2 * KEEP
    return f"{head}\n… [省略 {omitted} 字节] …\n{tail}", size, hashlib.sha256(raw).hexdigest()


def run_command(cmd: str, cwd: Path, timeout: int = TIMEOUT_DEFAULT) -> ProcResult:
    reason = check_command(cmd)
    if reason:
        return ProcResult(None, refused=reason, note=reason)

    timeout = max(1, min(timeout, TIMEOUT_MAX))
    argv = shlex.split(cmd, posix=True)
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True      # 自成进程组，便于整组回收

    try:
        proc = subprocess.Popen(argv, cwd=str(cwd), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", env=_env(), shell=False, **kwargs)
    except FileNotFoundError:
        return ProcResult(None, note=f"命令不存在：{argv[0]}")
    except OSError as e:
        return ProcResult(None, note=f"无法执行：{e}")

    try:
        out, _ = proc.communicate(timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            out, _ = proc.communicate(timeout=GRACE)
        except subprocess.TimeoutExpired:
            out = ""
        text, size, digest = _truncate(out or "")
        return ProcResult(None, text, note=f"超过 {timeout}s 未结束（已终止进程组）：判不了通过与否",
                          digest=digest, size=size)

    text, size, digest = _truncate(out or "")
    return ProcResult(code, text, digest=digest, size=size)


def _kill_tree(proc: subprocess.Popen) -> None:
    """先礼后兵：SIGTERM → 5s → SIGKILL；Windows 用 taskkill /T 回收整棵树。"""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       capture_output=True, shell=False)
        return
    try:
        pgid = os.getpgid(proc.pid)
    except OSError:
        pgid = None
    for sig, wait in ((signal.SIGTERM, GRACE), (signal.SIGKILL, 0)):
        try:
            if pgid is not None:
                os.killpg(pgid, sig)
            else:
                proc.send_signal(sig)
        except OSError:
            return
        if wait:
            time.sleep(wait)
