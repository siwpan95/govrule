"""版本号单一事实源。

历史教训：pyproject.toml 与 `govrule/__init__.py` 各写一份，发版时漏同步过一次。
现在 pyproject 用 `dynamic = ["version"]` 从本文件读，`__init__` 也 import 它——
**只有一个地方改版本号**。
"""

__version__ = "1.31.10"
