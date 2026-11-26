"""Markdown 结构解析（CST-lite）：只保留判据需要的那部分结构。

为什么不用 mdast（决定见 docs/记录/2026-11-27-CST调研笔记.md）：
1. mdast 的 List 节点只有 `start`，**没有逐项编号**——判「1./2./3. 是否连续」拿不到证据；
2. 引入 unist 生态等于引入依赖，违反运行期零依赖；
3. 我们需要的是「块序列 + 编号序列」，不是完整 AST。

两条位置纪律：
- **内部用字符列**（1-based），不是字节列。中文行里字节列会让「第 12 列」指到半个字；
  tree-sitter 给的是字节列，我们不用它——这是刻意的取舍，代价是不能与 ts 的位置直接互认。
- 围栏（```）里的内容不参与结构判定：代码块里的 `- ` 不是列表。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
LIST_ITEM = re.compile(r"^(\s*)([-*+]|(\d{1,9})[.)])\s+")

BLOCK_KINDS = {"heading", "list", "fence", "paragraph"}


@dataclass
class Block:
    kind: str
    line: int                 # 1-based 行号
    col: int                  # 1-based 字符列
    level: int = 0            # heading 的 # 数
    ordered: bool = False
    start: int = 0            # 有序列表首项编号
    markers: list[str] = field(default_factory=list)   # 有序列表逐项编号（原样字符串）
    items: int = 0            # 列表项数
    text: str = ""

    def signature(self, keys: tuple[str, ...]) -> str:
        """结构签名。只暴露被 keys 选中的维度，避免把正文差异当成形状差异。"""
        parts: list[str] = []
        if self.kind == "heading":
            parts.append("h" if "headings" not in keys else f"h{self.level}")
        elif self.kind == "list":
            mark = "ol" if self.ordered else "ul"
            if "list_count" in keys:
                mark += f"[{self.items}]"
            if self.ordered and "markers" in keys:
                mark += "(" + ",".join(self.markers) + ")"
            parts.append(mark)
        else:
            parts.append(self.kind)
        return "".join(parts)


def parse(text: str) -> list[Block]:
    blocks: list[Block] = []
    in_fence = False
    cur_list: Block | None = None
    cur_para: Block | None = None

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\n")
        stripped = line.strip()

        if FENCE.match(line):
            in_fence = not in_fence
            if in_fence:
                blocks.append(Block("fence", lineno, _col(line), text=stripped))
            cur_list = cur_para = None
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
            indent = len(m_l.group(1).expandtabs(4))
            marker = m_l.group(2)
            ordered = m_l.group(3) is not None
            # 同一列表：同级 + 同类；缩进变化或有序/无序切换视为新列表
            if cur_list and cur_list.level == indent and cur_list.ordered == ordered:
                cur_list.items += 1
                # 只记编号本身，不记分隔符（`1.` 与 `1)` 是排版风格，不是形状）
                cur_list.markers.append(m_l.group(3) if ordered else "-")
            else:
                cur_list = Block("list", lineno, indent + 1, ordered=ordered,
                                 start=int(m_l.group(3)) if ordered else 0,
                                 markers=[m_l.group(3) if ordered else "-"], items=1,
                                 level=indent)
                blocks.append(cur_list)
            cur_para = None
            continue

        if cur_para is None:
            cur_para = Block("paragraph", lineno, _col(line), text=stripped)
            blocks.append(cur_para)
        else:
            cur_para.items += 1
        cur_list = None

    return blocks


def _col(line: str) -> int:
    return len(line) - len(line.lstrip()) + 1


def shape(blocks: list[Block], keys: tuple[str, ...] = ("headings", "list_count", "markers")) -> list[str]:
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
