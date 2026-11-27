"""Python 源码的静态检查：语法、转义告警、导入可解析。

只做三件**单文件**能做完的事，不做作用域分析：

1. `ast.parse` 报语法错误；
2. 捕获 `SyntaxWarning`（典型是非法转义 `"\\d"`——本项目自己在测试里踩过一次）；
3. 顶层 import 的名字能否解析。

为什么故意不做「未定义名字」（g11 的完整形态）：那需要跨文件符号表、`__all__`、
`TYPE_CHECKING`、条件导入、`from x import *` 的取舍，任一项判错都会制造大量误报。
误报一次的门禁会被关掉，这比漏报代价大。所以这里只承诺「拼写错误级别」的导入检查，
名字层面的检查留给下一层（依据见 docs/记录 的 AST 调研笔记）。
"""

from __future__ import annotations

import ast
import sys
import importlib.util
import warnings
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


@dataclass
class PyReport:
    syntax_error: str = ""
    encoding_error: str = ""
    line: int = 1
    warnings: list[tuple[int, str]] = field(default_factory=list)
    imports: list[tuple[int, str]] = field(default_factory=list)


def scan(text: str | bytes, filename: str = "<src>") -> PyReport:
    rep = PyReport()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            tree = ast.parse(text, filename=filename)
        except SyntaxError as e:
            msg = f"{e.msg}"
            rep.syntax_error = msg
            if "encoding" in msg.lower():
                rep.encoding_error = msg       # 与语法错误分开：这是文件encoding声明的问题
            rep.line = e.lineno or 1
            return rep
        except (ValueError, MemoryError) as e:   # 含 NUL 字节等
            rep.syntax_error = f"无法解析：{e}"
            return rep
        for w in caught:
            if issubclass(w.category, SyntaxWarning):
                rep.warnings.append((getattr(w, "lineno", 1) or 1, str(w.message)))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                rep.imports.append((node.lineno, a.name.split(".")[0]))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:        # 相对导入不判
                rep.imports.append((node.lineno, node.module.split(".")[0]))
    return rep


@lru_cache(maxsize=4096)
def _spec_ok(name: str) -> bool:
    """只对**顶层**名字调用：find_spec 对含点号的名字会自动 import 父包（官方文档明说），
    那等于执行用户代码。缓存是因为实测 find_spec 约 0.14 ms/名。"""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def resolvable(name: str, root: Path) -> bool | None:
    """三态：True=可解析 / False=确定不可解析 / None=判不了（第三方包）。

    为什么必须有 None：我们只能用**自己**的解释器去探测，而目标仓的依赖装没装、
    装在哪，与本机无关。实测 an-engine 上 `numpy`/`pygame`/`scipy` 全被判「无法解析」，
    全仓 10034 条命中、命中率 32%——那是误报，不是问题。

    能确定判的只有两类：
    - 标准库（`sys.stdlib_module_names` 是解释器自带的清单，与环境无关）；
    - 仓内模块（仓根下有同名 .py 或 包目录）。
    其余一律 None，由调用方跳过——「判不了」不能写成「有问题」。
    """
    if name in sys.stdlib_module_names:
        return True
    base = root / name
    if any((base.with_suffix(".py").is_file(), (base / "__init__.py").is_file())):
        return True
    if _spec_ok(name):
        return True          # 本机装了就信；但不装不等于对方没装 → 见下面的 None
    return None
