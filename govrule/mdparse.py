"""Markdown 结构解析（CST-lite）：只保留判据需要的那部分结构。

为什么不用 mdast（决定见 docs/记录/2026-11-27-CST调研笔记.md）：
1. mdast 的 List 节点只有 `start`，**没有逐项编号**——判「1./2./3. 是否连续」拿不到证据；
2. 引入 unist 生态等于引入依赖，违反运行期零依赖；
3. 我们需要的是「块序列 + 编号序列」，不是完整 AST。

两条位置纪律：
- **列号是 UTF-16 code unit（1-based）**，不是字节列。tree-sitter 给 0-based 字节列，
  unist 给 1-based UTF-16；我们选后者以对齐 LSP，代价是不能与 ts 的位置直接互认。
- 围栏（```）里的内容不参与结构判定：代码块里的 `- ` 不是列表。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
LIST_ITEM = re.compile(r"^(\s*)([-*+]|(\d{1,9})([.)]))\s+")

BLOCK_KINDS = {"heading", "list", "fence", "paragraph"}


@dataclass
class Block:
    kind: str
    line: int                 # 1-based 行号
    col: int                  # 1-based 字符列
    level: int = 0            # heading 的 # 数
    ordered: bool = False
    delim: str = ""           # 列表分隔符：`.` / `)`（有序）或 `-` / `*` / `+`（无序）
    start: int = 0            # 有序列表首项编号
    markers: list[str] = field(default_factory=list)   # 有序列表逐项编号（原样字符串）
    items: int = 0            # 列表项数
    text: str = ""
    children: list["Block"] = field(default_factory=list)   # 嵌套子列表（缩进更深）

    def signature(self, keys: tuple[str, ...]) -> str:
        """结构签名。只暴露被 keys 选中的维度，避免把正文差异当成形状差异。"""
        parts: list[str] = []
        if self.kind == "heading":
            parts.append("h" if "headings" not in keys else f"h{self.level}")
        elif self.kind == "list":
            mark = "ol" if self.ordered else "ul"
            # 分隔符是**结构**：CommonMark「换分隔符即新列表」（§5.2）
            if "delim" in keys:
                mark += self.delim
            if "list_count" in keys:
                mark += f"[{self.items}]"
            # 首项 start 是结构：CommonMark 只用它决定 <ol start="N">
            if "start" in keys and self.ordered:
                mark += f"@{self.start}"
            # 编号不是结构：规范明说 subsequent numbers are disregarded；
            # 判它等于判「本项目约定」，必须显式开启（MD029 的 style 同理）。
            if "markers" in keys and self.ordered:
                mark += "(" + ",".join(self.markers) + ")"
            if self.children and "nesting" in keys:
                mark += "{" + ",".join(c.signature(keys) for c in self.children) + "}"
            parts.append(mark)
        else:
            parts.append(self.kind)
        return "".join(parts)


def parse(text: str) -> list[Block]:
    blocks: list[Block] = []
    in_fence = False
    stack: list[Block] = []          # 当前打开的列表（按缩进递增）
    cur_para: Block | None = None

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\n")
        stripped = line.strip()

        if FENCE.match(line):
            in_fence = not in_fence
            if in_fence:
                blocks.append(Block("fence", lineno, _col(line), text=stripped))
            stack.clear()
            cur_para = None
            continue
        if in_fence:
            continue

        if not stripped:
            cur_list = cur_para = None
            continue

        m_h = HEADING.match(line)
        if m_h:
            blocks.append(Block("heading", lineno, 1, level=len(m_h.group(1)), text=m_h.group(2)))
            cur_list = cur_para = None
            continue

        m_l = LIST_ITEM.match(line)
        if m_l:
            prefix = m_l.group(1).expandtabs(4)
            indent = len(prefix)
            ordered = m_l.group(3) is not None
            delim = m_l.group(4) if ordered else m_l.group(2)
            marker = m_l.group(3) if ordered else "-"

            while stack and indent < stack[-1].level:
                stack.pop()

            same = (stack and indent == stack[-1].level
                    and stack[-1].ordered == ordered and stack[-1].delim == delim)
            if same:
                cur = stack[-1]
                cur.items += 1
                cur.markers.append(marker)
            else:
                cur = Block("list", lineno, _u16_col(prefix), ordered=ordered,
                            start=int(m_l.group(3)) if ordered else 0,
                            delim=delim, markers=[marker], items=1, level=indent)
                if stack and indent > stack[-1].level:
                    stack[-1].children.append(cur)     # 缩进更深 = 子列表
                else:
                    blocks.append(cur)
                stack.append(cur)
            cur_para = None
            continue

        if cur_para is None:
            cur_para = Block("paragraph", lineno, _col(line), text=stripped)
            blocks.append(cur_para)
        else:
            cur_para.items += 1
        stack.clear()

    return blocks


def _col(line: str) -> int:
    """1-based **UTF-16 code unit** 列号（与 LSP / unist 对齐）。

    不用 Python 的字符下标：BMP 内两者相同，emoji 等星平面字符会差 1，
    而 M3 要接 LSP，现在就用同一套坐标能省一次全量迁移。
    """
    return _u16_col(line[: len(line) - len(line.lstrip())])


def _u16_col(prefix: str) -> int:
    return len(prefix.encode("utf-16-le")) // 2 + 1


DEFAULT_KEYS = ("headings", "list_count", "delim", "start", "nesting")


def shape(blocks: list[Block], keys: tuple[str, ...] = DEFAULT_KEYS) -> list[str]:
    """整篇文档的结构签名序列（逐块，保序）。"""
    return [b.signature(keys) for b in blocks]


def first_mismatch(left: list[Block], right: list[Block], keys: tuple[str, ...]) -> tuple[int, Block | None, str, str]:
    """返回 (位置下标, 定位用的块, 左签名, 右签名)。长度不等时用空串表示缺失侧。"""
    lshape, rshape = shape(left, keys), shape(right, keys)
    for i in range(max(len(lshape), len(rshape))):
        a = lshape[i] if i < len(lshape) else "<缺>"
        b = rshape[i] if i < len(rshape) else "<缺>"
        if a != b:
            probe = left[i] if i < len(left) else (right[i] if i < len(right) else None)
            return i, probe, a, b
    return -1, None, "", ""
