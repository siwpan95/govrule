"""`python -m govrule` 的入口。

## 为什么要在这里处理「命名空间遮蔽」（实测，不是理论）

`python -m` 把 cwd 放进 `sys.path[0]`。从发布区根目录调用时：

    cd <发布区根目录> && python -m govrule --version
    ImportError: cannot import name 'EXTRACTORS' from 'govrule.facts' (unknown location)

根因有两层：
1. `repos/govrule/`（**仓根**，不是包）被当成名为 `govrule` 的命名空间包；
2. 命名空间包的 `__path__` 是**所有**同名目录的合集，于是 `govrule.facts` 先命中
   `repos/govrule/facts/` 这个数据目录——它也被当成命名空间包，自然没有 `EXTRACTORS`。

第 2 条是最坑的地方：报错指向一个「看起来存在」的模块，读者会以为包坏了，
而不是 cwd 用错了。

（示例里的 cd 目标写成 `<发布区根目录>` 而不是具体盘符：这个文件会被 g01 扫，
写死盘符的注释在没这块盘的机器上就是一条死根 —— 1.31.10 就这么在 CI 上判红过。）所以这里不是给出「请 cd 到仓根」的提示，而是**让它能用**：
把 `__path__` 收窄到本文件所在的真包，再执行真包的 `__init__`，
后续所有相对导入就都落到真包上。

收窄而不是重新导入，是因为 `govrule` 已绑定在 `sys.modules` 里（命名空间模块），
重新 import 拿到的还是同一个对象；改 `__path__` 是唯一切实生效的入口。
"""

from __future__ import annotations

import sys
from pathlib import Path


def _unshadow() -> bool:
    """把被同名目录遮蔽的 `govrule` 收窄到真包。返回是否发生了遮蔽。"""
    pkg = sys.modules.get(__package__ or "govrule")
    if pkg is None or getattr(pkg, "__file__", None) is not None:
        return False                     # 真包：`__init__` 已执行，无需处理
    real = Path(__file__).resolve().parent        # <repo>/govrule/
    pkg.__path__ = [str(real)]           # 只留真包，数据目录不再参与子模块解析
    init = real / "__init__.py"
    if init.is_file():
        pkg.__file__ = str(init)
        # 执行的是本包自己的 __init__（不是外来代码）：不执行的话
        # `govrule.__version__` 等名字不存在，遮蔽会以另一种面目复发。
        exec(compile(init.read_text(encoding="utf-8"), str(init), "exec"), pkg.__dict__)
    return True


if not __package__:                      # `python govrule/__main__.py`：没有包上下文
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from govrule.cli import main         # noqa: E402
else:
    _SHADOWED = _unshadow()
    from .cli import main                # noqa: E402

raise SystemExit(main())
