"""govrule —— 治理规则 DSL 的 M0 子集实现。

不是编译器，是一根探针：用来验证「四值 + scanned + 证据」这套语义能不能落在
真实仓上，以及和已有 Python 门禁差多少。差多少比「跑通了」更有价值。
"""

from ._version import __version__  # noqa: F401  单一事实源
