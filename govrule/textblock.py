"""跨载体的文本块比对：同一段治理正文存在多份副本，缩进被重排过。

比对口径（三步，顺序不能换）：

1. **按标记截取**：`BEGIN` / `END` 之间的内容才是受管区，标记外的差异不判；
2. **dedent**：剥掉所有非空行共有的前导空白（`textwrap.dedent` 的语义），
   而不是「按固定层数重排」——重排会把 tab/空格混用的情况算错；
3. **逐行归一**：去行尾空白、统一换行、丢掉首尾空行。

为什么不先做全局空白折叠：中文段落里空格是语义（「仓 与 工作区」），
折叠会掩盖真差异，而 dedent 只动行首、不动行内。
"""

from __future__ import annotations

import re
import textwrap

# 标记常常**与正文同行**（`<!-- GOVERNANCE:BEGIN -->【铁律】…`），
# 所以按 token 搜索再取前后余量，而不是要求标记独占一行。
MARK_BEGIN = re.compile(r"(?:<!--|//|#)\s*([A-Z0-9_-]+)\s*:\s*BEGIN", re.IGNORECASE)
MARK_END = re.compile(r"(?:<!--|//|#)\s*([A-Z0-9_-]+)\s*:\s*END", re.IGNORECASE)
CLOSE_COMMENT = re.compile(r"^\s*-->")


class MarkerError(Exception):
    pass


def extract(text: str, marker: str = "GOVERNANCE") -> list[str]:
    """取标记块内的行。标记缺失、重复、嵌套都抛错——不猜。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for idx, line in enumerate(lines, start=1):
        mb = MARK_BEGIN.search(line)
        if mb and mb.group(1).upper() == marker.upper():
            if current is not None:
                raise MarkerError(f"第 {idx} 行：BEGIN 嵌套（上一个块未闭合）")
            current = []
            rest = CLOSE_COMMENT.sub("", line[mb.end():])
            if rest.strip():
                current.append(rest)
            continue
        me = MARK_END.search(line)
        if me and me.group(1).upper() == marker.upper():
            if current is None:
                raise MarkerError(f"第 {idx} 行：END 没有对应 BEGIN")
            head = line[:me.start()].rstrip()
            head = re.sub(r"<!--\s*$", "", head)
            if head.strip():
                current.append(head)
            blocks.append(current)
            current = None
            continue
        if current is not None:
            current.append(line)
    if current is not None:
        raise MarkerError("BEGIN 到文件末尾都没有 END")
    if not blocks:
        raise MarkerError(f"没有找到 {marker}:BEGIN/END 标记")
    if len(blocks) > 1:
        raise MarkerError(f"找到 {len(blocks)} 个 {marker} 块：重复标记，不知道该比哪一个")
    return blocks[0]


def normalize(lines: list[str], keep_indent: bool = False) -> list[str]:
    """默认**去掉每行缩进**再比。

    为什么不是只 dedent：这三份副本嵌在不同 YAML 层级里，同一段 Markdown 的
    **相对**缩进也会被重排（实测 allin.patch.yml 与归档副本同一行列号差 10）。
    保留缩进会把「重排」判成「内容不同」，这是误报；代价是**缩进变化不再被这条判据发现**——
    这个取舍写进 CHANGELOG，不藏着。
    """
    body = textwrap.dedent("\n".join(lines))
    out = [(ln if keep_indent else ln.strip()) for ln in body.split("\n")]
    while out and not out[0]:
        out.pop(0)
    while out and not out[-1]:
        out.pop()
    return out


def first_diff(left: list[str], right: list[str]) -> tuple[int, str, str]:
    for i in range(max(len(left), len(right))):
        a = left[i] if i < len(left) else "<缺>"
        b = right[i] if i < len(right) else "<缺>"
        if a != b:
            return i, a, b
    return -1, "", ""
