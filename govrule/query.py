"""结构化查询：在已解析的台账里取深层值。

语法是 JSONPath（RFC 9535）的一个**极小子集**，不自己发明：

    a.b          名字选择器（name selector）
    [0]          下标选择器（index selector）
    [*]          通配（wildcard selector）
    a[*].expires 组合

不支持（显式报错）：
- 递归下降 `..`（RFC 里有，语义最容易写错，而且在大文档上开销不设上限）
- 过滤表达式 `[?(...)]`、切片 `[1:3]`、联合 `[0,1]`（RFC 之外的脚本能力一律不进）
- 引号名与转义

语义约定（判据视角，与「取值工具」不同）：
- **缺失键 = 空结果**，不是 None。取不到东西时，判据要能说「前提不成立」，
  而不是把 None 当作「值就是空」。
- **通配 = 全部满足**（all），不是「存在一个满足」。判据关心的是「有没有一个不合规」。
  注意：all 在空集上为真（jq 明文），但我们把「查不到」单列为 FAIL ——
  判据要区分「没有不合规」和「根本没查到东西」，后者是前提不成立。
- **通配对对象展开时的顺序不作保证**（RFC 9535 §2.3.2.2：对象无序）。判据不得依赖顺序。
"""

from __future__ import annotations

import re

#: RFC 9535 的 member-name-shorthand：name-first = ALPHA / "_" / %x80-D7FF / %xE000-10FFFF
#: 所以 `a-b`、`a b` 不是合法名字；`[01]` 也不是合法下标（RFC 禁前导零）。
NAME = r"[A-Za-z_-퟿-￿][A-Za-z0-9_-퟿-￿]*"
TOKEN = re.compile(rf"^\[(\*|0|[1-9]\d*)\]|^({NAME})")


class QueryError(Exception):
    pass


def parse(expr: str) -> list[tuple[str, object]]:
    """把 `a[0].b[*]` 解析成 [(name,'a'), (index,0), (name,'b'), (wildcard,None)]。"""
    path: list[tuple[str, object]] = []
    i = 0
    expr = expr.strip()
    if expr.startswith("$"):          # `$` 可省（kubectl 的先例），省略时按根处理
        expr = expr[1:]
    if not expr:
        raise QueryError("空查询")
    while i < len(expr):
        if expr[i] == ".":
            if i + 1 < len(expr) and expr[i + 1] == ".":
                raise QueryError("不支持递归下降 `..`")
            i += 1
            continue
        m = TOKEN.match(expr[i:])
        if not m:
            raise QueryError(f"第 {i} 个字符处无法解析：{expr[i:i + 12]}"
                             "（名字只允许字母/数字/下划线/非 ASCII；下标不允许前导零）")
        if m.group(1) is not None:
            path.append(("wildcard", None) if m.group(1) == "*" else ("index", int(m.group(1))))
        else:
            name = m.group(2)
            if ".." in name:
                raise QueryError("不支持递归下降 `..`")
            path.append(("name", name))
        i += m.end()
    return path


#: 结果数上限：真实台账的查询最多几十项；上万项说明查询写得太宽或文档异常。
MAX_RESULTS = 10000


def select(data, expr: str) -> list:
    """返回所有命中值；空列表表示「查不到」。"""
    nodes = [data]
    for kind, arg in parse(expr):
        nxt: list = []
        for node in nodes:
            if kind == "name":
                if isinstance(node, dict) and arg in node:
                    nxt.append(node[arg])
            elif kind == "index":
                if isinstance(node, list) and 0 <= arg < len(node):
                    nxt.append(node[arg])
            else:  # wildcard
                if isinstance(node, list):
                    nxt.extend(node)
                elif isinstance(node, dict):
                    nxt.extend(node.values())
        if len(nxt) > MAX_RESULTS:
            raise QueryError(f"命中超过 {MAX_RESULTS} 项：查询过宽或文档异常")
        nodes = nxt
        if not nodes:
            return []
    return nodes
