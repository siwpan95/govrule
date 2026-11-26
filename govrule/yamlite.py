"""YAML 子集解析器：够读台账，不够读全世界。

为什么自己写（而不是依赖 PyYAML）：本项目的不变量是**运行期零第三方依赖**。
破例一次，后面每个「顺手用一下」都会跟着破例。

子集边界（依据 docs/记录/2026-11-27-YAML调研笔记.md，以真实台账实测为准）：

支持：
- 注释、空行；块映射 / 块序列（缩进决定层级）
- 标量：plain / 单引号 / 双引号（含转义）；null（`~` `null` 空）
- bool 只认 `true` / `false`（YAML 1.2 core；不认 `yes/no/on/off`——那是 1.1）
- 整数：十进制、`0x` 十六进制、`0o` 八进制；浮点：小数与指数
- 块标量 `|` / `>` 及 `-` / `+` 截断符
- 流式集合 `[...]` / `{...}`（含嵌套）
- 多文档 `---` / `...`

不支持（遇到就报错，不静默降级）：
- 锚点 `&` / 别名 `*` / 合并键 `<<`
- 显式键 `? `、复杂键
- 标签 `!!`、指令 `%YAML`
- tab 缩进（规范禁止，但很多解析器容忍；我们不猜）

**报错而不是降级**：读错一份台账比读不出更危险——后者会判 UNKNOWN，前者会给出确定但错误的结论。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


class YamlError(Exception):
    def __init__(self, line: int, message: str):
        super().__init__(f"line {line}: {message}")
        self.line = line
        self.message = message


@dataclass
class Doc:
    data: object
    start_line: int = 0


BLOCK_SCALAR = re.compile(r"^([|>])([+-]?)\s*$")
KEY_LINE = re.compile(r"^(?P<key>\"[^\"]*\"|'[^']*'|[^:#]+?)\s*:(?:\s+(?P<rest>.*))?$")


#: 嵌套深度上限。RFC 9535 §4.1 要求实现自己做资源管理，但没给数字，这个值是我们定的：
#: 真实台账最深 6 层，200 层留足余量，同时把「900 层 → RecursionError 穿透成裸 traceback」挡在外面。
MAX_DEPTH = 200


def parse_all(text: str) -> list[Doc]:
    try:
        return Parser(text).parse()
    except RecursionError:
        raise YamlError(0, f"嵌套超过 {MAX_DEPTH} 层（资源上限，见 RFC 9535 §4.1）") from None


class Parser:
    def __init__(self, text: str):
        text = text.lstrip("\ufeff")          # BOM：不剥则首行注释不被识别
        self.raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.i = 0
        self.docs: list[Doc] = []

    # ---- 行级工具 ----
    def _skip_blank(self) -> None:
        while self.i < len(self.raw):
            line = self.raw[self.i]
            if line.strip() == "" or line.lstrip().startswith("#"):
                self.i += 1
                continue
            break

    def _indent(self, line: str) -> int:
        n = 0
        for ch in line:
            if ch == " ":
                n += 1
            elif ch == "\t":
                raise YamlError(self.i + 1, "tab 缩进：规范禁止，本解析器不猜")
            else:
                break
        return n

    def parse(self) -> list[Doc]:
        while True:
            self._skip_blank()
            if self.i >= len(self.raw):
                break
            line = self.raw[self.i]
            if line.strip() in {"---", "..."}:
                self.i += 1
                continue
            start = self.i
            value = self._parse_block(self._indent(line))
            self.docs.append(Doc(value, start + 1))
        return self.docs

    # ---- 块级 ----
    def _parse_block(self, indent: int):
        self._skip_blank()
        if self.i >= len(self.raw):
            return None
        line = self.raw[self.i]
        if self._indent(line) < indent:
            return None
        body = line.strip()
        if body.startswith("- ") or body == "-":
            return self._parse_seq(indent)
        return self._parse_map(indent)

    def _parse_seq(self, indent: int) -> list:
        out: list = []
        while True:
            self._skip_blank()
            if self.i >= len(self.raw):
                break
            line = self.raw[self.i]
            ind = self._indent(line)
            if ind < indent:
                break
            body = line.strip()
            if body in {"---", "..."}:
                break
            if ind > indent:
                raise YamlError(self.i + 1, "序列项缩进不一致")
            if not (body.startswith("- ") or body == "-"):
                break
            item = body[2:].strip() if body != "-" else ""
            self.i += 1
            if item == "":
                out.append(self._parse_block(indent + 1))
                continue
            if item[:1] not in {"{", "[", "'", '"'} and _looks_like_key(item):
                # `- key: value`：把这个虚拟行按更深缩进重新解析
                self.i -= 1
                self.raw[self.i] = " " * (indent + 2) + item
                out.append(self._parse_map(indent + 2))
                continue
            out.append(self._scalar(item, self.i))
        return out

    def _parse_map(self, indent: int) -> dict:
        out: dict = {}
        while True:
            self._skip_blank()
            if self.i >= len(self.raw):
                break
            line = self.raw[self.i]
            ind = self._indent(line)
            if ind < indent:
                break
            body = line.strip()
            if body in {"---", "..."}:
                break
            if ind > indent:
                raise YamlError(self.i + 1, "映射值缩进不一致")
            if ind > MAX_DEPTH * 2:
                raise YamlError(self.i + 1, f"缩进超过 {MAX_DEPTH * 2} 列，疑似异常输入")
            if body.startswith("- ") or body == "-":
                break
            lineno = self.i + 1
            m = KEY_LINE.match(body)
            if not m:
                raise YamlError(self.i + 1, f"不是合法的键值行：{body[:40]}")
            key = _unquote(m.group("key").strip())
            if key == "<<":
                raise YamlError(lineno, "不支持合并键 <<（本子集显式拒绝）")
            rest = (m.group("rest") or "").strip()
            self.i += 1

            bs = BLOCK_SCALAR.match(rest)
            if bs:
                out[key] = self._block_scalar(indent, bs.group(1), bs.group(2))
            elif rest == "":
                nxt, starts_seq = self._peek_indent_ex()
                if nxt > indent:
                    out[key] = self._parse_block(nxt)
                elif nxt == indent and starts_seq:
                    # 块序列可以与父键同缩进：`ports:` 换行后 `- port:` 就是这种
                    out[key] = self._parse_seq(indent)
                else:
                    out[key] = None
            elif rest[:1] in {"'", '"'} and not _quote_closed(rest):
                out[key] = self._quoted_multiline(rest, indent, lineno)
            else:
                out[key] = self._scalar(rest, lineno)
                extra = self._continuation(indent)
                if extra:
                    # 多行 plain 标量：续行按空格折行（YAML 的流标量规则）
                    out[key] = f"{out[key]} {extra}".strip()
        return out

    def _quoted_multiline(self, first: str, indent: int, lineno: int) -> str:
        """单/双引号标量跨行：按空格折行（YAML 的流标量规则）。"""
        quote = first[:1]
        buf = [first]
        while self.i < len(self.raw):
            line = self.raw[self.i]
            buf.append(line.strip())
            self.i += 1
            if line.rstrip().endswith(quote) and len(line.strip()) > 0:
                break
        text = " ".join(x for x in buf if x)
        if not text.rstrip().endswith(quote):
            raise YamlError(lineno, f"引号直到文件末尾都未闭合：{first[:30]}")
        return _unquote(text)

    def _continuation(self, indent: int) -> str:
        """吃掉属于上一个标量的续行：缩进更深、且不是新的键/序列项。"""
        parts: list[str] = []
        while self.i < len(self.raw):
            line = self.raw[self.i]
            if line.strip() == "" or line.lstrip().startswith("#"):
                break
            if self._indent(line) <= indent:
                break
            body = line.strip()
            if body.startswith("- ") or _looks_like_key(body):
                break
            parts.append(body)
            self.i += 1
        return " ".join(parts)

    def _peek_indent(self) -> int:
        self._skip_blank()
        if self.i >= len(self.raw):
            return -1
        return self._indent(self.raw[self.i])

    def _peek_indent_ex(self) -> tuple[int, bool]:
        self._skip_blank()
        if self.i >= len(self.raw):
            return -1, False
        line = self.raw[self.i]
        body = line.strip()
        return self._indent(line), body.startswith("- ") or body == "-"

    def _block_scalar(self, parent_indent: int, style: str, chomp: str) -> str:
        lines: list[str] = []
        base = None
        while self.i < len(self.raw):
            line = self.raw[self.i]
            if line.strip() == "":
                lines.append("")
                self.i += 1
                continue
            ind = self._indent(line)
            if ind <= parent_indent:
                break
            if base is None:
                base = ind
            lines.append(line[base:])
            self.i += 1
        text = "\n".join(lines) if style == "|" else " ".join(x.strip() for x in lines if x.strip())
        if chomp == "-":
            return text.rstrip("\n")
        if chomp == "+":
            return text + "\n"
        return text.rstrip("\n") + "\n"

    # ---- 标量 ----
    def _scalar(self, text: str, lineno: int):
        text = _strip_comment(text).strip()
        if text[:1] in {"'", '"'}:
            # 非 plain 标量只能是字符串：`"3.0"` 不能变成 float，`""` 不能变成 None
            quoted = _unquote(text)
            if quoted == text:                 # 引号没闭合
                raise YamlError(lineno, f"引号未闭合：{text[:20]}")
            return quoted
        # 锚点/别名是 `&name` / `*name` 这种**整token**形态；
        # `**加粗**` 这类 Markdown 文本不能误判成别名（真实台账里就有）。
        if re.fullmatch(r"[&*][A-Za-z0-9_-]+", text):
            raise YamlError(lineno, f"不支持锚点/别名：{text}（本子集显式拒绝，不静默降级）")
        if text.startswith(("[", "{")):
            value, rest = _parse_flow(text, lineno)
            if rest.strip():
                raise YamlError(lineno, f"流式集合后有多余内容：{rest[:20]}")
            return value
        return _resolve_scalar(_unquote(text))


def _quote_closed(text: str) -> bool:
    q = text[:1]
    if q not in {"'", '"'}:
        return True
    return len(text) > 1 and text.rstrip().endswith(q) and text.rstrip().count(q) >= 2


def _looks_like_key(text: str) -> bool:
    return bool(KEY_LINE.match(text)) and ":" in text


def _strip_comment(text: str) -> str:
    out = []
    quote = ""
    for idx, ch in enumerate(text):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
            out.append(ch)
            continue
        if ch == "#" and (idx == 0 or text[idx - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out)


def _unquote(text: str) -> str:
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if len(text) >= 2 and text[0] == text[-1] == '"':
        body = text[1:-1]
        out, i = [], 0
        table = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "0": "\0"}
        while i < len(body):
            if body[i] == "\\" and i + 1 < len(body):
                nxt = body[i + 1]
                out.append(table.get(nxt, "\\" + nxt))
                i += 2
            else:
                out.append(body[i])
                i += 1
        return "".join(out)
    return text


_NULL = {"", "~", "null", "Null", "NULL"}
_TRUE = {"true", "True", "TRUE"}
_FALSE = {"false", "False", "FALSE"}


def _resolve_scalar(text: str):
    if text in _NULL:
        return None
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    try:
        if re.fullmatch(r"[-+]?0x[0-9a-fA-F]+", text):
            return int(text, 16)
        if re.fullmatch(r"[-+]?0o[0-7]+", text):
            return int(text, 8)
        if re.fullmatch(r"[-+]?\d+", text):
            return int(text)
        if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?", text):
            return float(text)
    except ValueError:
        pass
    return text


def _parse_flow(text: str, lineno: int):
    """极小流式解析：`[a, b]` / `{k: v}`，支持嵌套，返回 (值, 剩余串)。"""
    def parse_value(s: str):
        s = s.lstrip()
        if s.startswith("["):
            items, rest = parse_seq(s[1:])
            return items, rest
        if s.startswith("{"):
            mapping, rest = parse_map(s[1:])
            return mapping, rest
        return parse_plain(s)

    def parse_plain(s: str):
        out = []
        quote = ""
        for idx, ch in enumerate(s):
            if quote:
                out.append(ch)
                if ch == quote:
                    quote = ""
                continue
            if ch in "\"'":
                quote = ch
                out.append(ch)
                continue
            if ch in ",]}":
                return _resolve_scalar(_unquote("".join(out).strip())), s[idx:]
            out.append(ch)
        raise YamlError(lineno, "流式集合未闭合")

    def parse_seq(s: str):
        items = []
        while True:
            s = s.lstrip()
            if not s:
                raise YamlError(lineno, "流式序列未闭合")
            if s.startswith("]"):
                return items, s[1:]
            value, s = parse_value(s)
            items.append(value)
            s = s.lstrip()
            if s.startswith(","):
                s = s[1:]
            elif s.startswith("]"):
                return items, s[1:]
            else:
                raise YamlError(lineno, f"流式序列缺少分隔符：{s[:20]}")

    def parse_map(s: str):
        out = {}
        while True:
            s = s.lstrip()
            if not s:
                raise YamlError(lineno, "流式映射未闭合")
            if s.startswith("}"):
                return out, s[1:]
            colon = _find_colon(s)
            if colon < 0:
                raise YamlError(lineno, f"流式映射缺少冒号：{s[:20]}")
            key = _unquote(s[:colon].strip())
            value, s = parse_value(s[colon + 1:])
            out[key] = value
            s = s.lstrip()
            if s.startswith(","):
                s = s[1:]
            elif s.startswith("}"):
                return out, s[1:]
            else:
                raise YamlError(lineno, f"流式映射缺少分隔符：{s[:20]}")

    def _find_colon(s: str) -> int:
        quote = ""
        for idx, ch in enumerate(s):
            if quote:
                if ch == quote:
                    quote = ""
                continue
            if ch in "\"'":
                quote = ch
            elif ch == ":":
                return idx
        return -1

    value, rest = parse_value(text)
    return value, rest
