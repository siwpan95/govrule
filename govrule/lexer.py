"""词法分析：把 .rule 文本切成 token，带行列号。

几个非平凡点，都在报告里点过名：
1. **CRLF**：Windows 上 `\r\n` 会让行号偏 1 —— 统一在读取时归一化，词法层只见 `\n`；
2. **正则字面量**：`/.../` 里的 `#` `(` `"` 都不该被当成注释或括号，必须先认斜杠；
3. **中文**：规则里会出现中文（expected 文案、正则里的中文），标识符只认 ASCII，
   其余一律进字符串/正则，避免「中文标识符要不要支持」这种语义分歧。
"""

from __future__ import annotations

from dataclasses import dataclass

from .diagnostics import Diagnostic, DiagnosticError


@dataclass(frozen=True)
class Token:
    kind: str      # IDENT STRING REGEX INT OP PUNCT NL EOF
    text: str
    line: int
    col: int


PUNCT = set("()[],.")
OPS = ("==", "!=", "<=", ">=", "<", ">", "=")


def tokenize(source: str, path: str = "<rule>") -> list[Token]:
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    toks: list[Token] = []
    i, line, col, n = 0, 1, 1, len(source)

    def adv(k: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(k):
            if i < n and source[i] == "\n":
                line, col = line + 1, 1
            else:
                col += 1
            i += 1

    while i < n:
        ch = source[i]
        if ch == "\n":
            toks.append(Token("NL", "\n", line, col))
            adv()
            continue
        if ch in " \t":
            adv()
            continue
        if ch == "#":                      # 注释到行尾
            while i < n and source[i] != "\n":
                adv()
            continue
        if ch == '"':
            start_line, start_col = line, col
            adv()
            buf = []
            while i < n and source[i] != '"':
                if source[i] == "\\" and i + 1 < n:
                    nxt = source[i + 1]
                    mapped = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt)
                    if mapped is None:
                        # 未识别的转义保留反斜杠：吃掉它会让 `**\*` 变成 `***`，
                        # 于是「glob 里不该有反斜杠」这条判据永远看不到证据。
                        buf.append("\\")
                        buf.append(nxt)
                    else:
                        buf.append(mapped)
                    adv(2)
                    continue
                buf.append(source[i])
                adv()
            if i >= n:
                raise DiagnosticError(
                    Diagnostic("E-LEX-STRING", path, start_line, start_col,
                               "字符串没有闭合引号", expected='以 " 结尾', found="文件结束")
                )
            adv()
            toks.append(Token("STRING", "".join(buf), start_line, start_col))
            continue
        if ch == "/":                      # 正则字面量
            start_line, start_col = line, col
            adv()
            buf = []
            while i < n and source[i] != "/":
                if source[i] == "\\" and i + 1 < n:
                    buf.append(source[i])
                    buf.append(source[i + 1])
                    adv(2)
                    continue
                buf.append(source[i])
                adv()
            if i >= n:
                raise DiagnosticError(
                    Diagnostic("E-LEX-REGEX", path, start_line, start_col,
                               "正则没有闭合斜杠", expected="以 / 结尾", found="文件结束")
                )
            adv()
            pattern = "".join(buf)
            if i < n and source[i] == "i":   # 允许 /.../i 大小写不敏感
                pattern = "(?i)" + pattern
                adv()
            toks.append(Token("REGEX", pattern, start_line, start_col))
            continue
        if ch.isdigit():
            start_line, start_col, start = line, col, i
            while i < n and (source[i].isdigit() or source[i] == "_"):
                adv()
            toks.append(Token("INT", source[start:i].replace("_", ""), start_line, start_col))
            continue
        if ch.isalpha() or ch == "_":
            start_line, start_col, start = line, col, i
            while i < n and (source[i].isalnum() or source[i] in "_-"):
                adv()
            toks.append(Token("IDENT", source[start:i], start_line, start_col))
            continue
        for op in OPS:
            if source.startswith(op, i):
                toks.append(Token("OP", op, line, col))
                adv(len(op))
                break
        else:
            if ch in PUNCT:
                toks.append(Token("PUNCT", ch, line, col))
                adv()
                continue
            raise DiagnosticError(
                Diagnostic("E-LEX-CHAR", path, line, col,
                           f"无法识别的字符 {ch!r}", expected="标识符 / 数字 / 字符串 / 正则", found=ch)
            )
    toks.append(Token("EOF", "", line, col))
    return toks
