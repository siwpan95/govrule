"""从 Markdown 代码段里抽「命令目标」：`node src/index.mjs` 里的 `src/index.mjs`。

为什么需要它：文档里的命令是**可执行的承诺**。链接检查只能发现 `[x](y)` 断了，
发现不了「README 让你跑 `node src/cli.mjs`，而那个文件早就改名了」。
参照实现（g19）把这类命令当引用解析，实测某仓一次 20 条。

抽取口径（窄，宁可漏也不误报）：
- 只看围栏代码块，语言标注为 bash / sh / shell / zsh / console / text（或无标注）；
- 行首可有 `$ ` / `> ` 提示符；
- 只认白名单命令：node / python / python3 / bash / sh / deno / bun / powershell / pwsh，
  以及以 `./` 开头的脚本；
- 第二个 token 必须是**像路径**的（含 `/` 或点扩展名），且不含变量、尖括号、通配符。

一律不抽：`npm|yarn|pnpm run <script>`（script 不是文件）、`-`、`/dev/null`、
`$VAR`、`<placeholder>`、`*.py`、URL、以及带 `...` 省略号的示例。
"""

from __future__ import annotations

import re

FENCE = re.compile(r"^\s*(```+|~~~+)\s*([A-Za-z0-9_+-]*)")
PROMPT = re.compile(r"^\s*[$>]\s+")
COMMANDS = {
    "node", "python", "python3", "py", "bash", "sh", "zsh",
    "deno", "bun", "powershell", "pwsh", "ruby", "perl", "php",
}
# 不按语言过滤：参照实现扫**所有**围栏（实测它在 ```python 块里的 docstring 示例中
# 也认 `python album_generator.py`）。语言过滤会漏掉这类「文档里的用法示例」。
# 误报风险靠「命令白名单 + 第二个 token 必须像路径」压住，而不是靠语言标注。
# 一律跳过的形态：变量、占位符、通配、网址、重定向、glob/brace 展开、
# 以及反斜杠（Windows 绝对路径不属于「仓内相对路径」这一层）。
BAD_ARG = ("$", "<", ">", "*", "...", "://", "|", "&&", ";", "\\",
           "~", "[", "]", "{", "}", "?", "=")


def _looks_like_path(tok: str) -> bool:
    if not tok or tok.startswith("-") or tok in {"-", "/dev/null"}:
        return False
    if any(b in tok for b in BAD_ARG):
        return False
    return "/" in tok or bool(re.search(r"\.[A-Za-z0-9]{1,6}$", tok))


def extract_commands(text: str) -> list[tuple[int, str, str]]:
    """返回 [(行号, 命令原文, 目标路径)]，路径相对**文档所在目录**（与渲染器一致）。"""
    out: list[tuple[int, str, str]] = []
    in_fence = False
    lang = ""
    for idx, line in enumerate(text.split("\n"), start=1):
        m = FENCE.match(line)
        if m:
            if not in_fence:
                in_fence, lang = True, (m.group(2) or "").lower()
            else:
                in_fence, lang = False, ""
            continue
        if not in_fence:
            continue
        body = PROMPT.sub("", line.strip())
        toks = body.split()
        if len(toks) < 2:
            continue
        cmd, arg = toks[0], toks[1]
        if cmd.startswith("./"):
            target = cmd[2:]
        elif cmd in COMMANDS and _looks_like_path(arg):
            target = arg
        else:
            continue
        out.append((idx, body.strip(), target.replace("\\", "/")))
    return out
