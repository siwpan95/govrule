# 发布清单（0.1.0）

> 状态：**已全部发行** —— Gitee 仓 + v0.1.0 发行版 + PyPI 双产物 + 治理骨架（14/14 绿）。
> 生成时间：2026-11-26 ｜ 更新：2026-11-26 21:11

## 一、这次发行了什么

| 产物 | 路径 | 大小 | 验证 |
|---|---|---|---|
| wheel | `G:/repos/govrule/dist/govrule-0.1.0-py3-none-any.whl`（已上 PyPI） | 26.7 KB | 干净 venv **离线**装，`govrule list` 正常 |
| sdist | `G:/repos/govrule/dist/govrule-0.1.0.tar.gz` | 26.5 KB | 干净 venv **源码构建**装，`govrule list` 正常 |
| 源码 | `G:/repos/govrule/` | 引擎 1,161 行 + 基线 128 行 + 测试 240 行 | 22 例全绿 |

两个产物**各装一次**，不是只测源码路径——这是 `release_preflight.py` 在 1.0.0 事故后定的纪律。

## 二、能力边界（写清楚比写漂亮重要）

**有**：九子句语法、四值判据、闭集诊断码、span + expected/found、三种 extractor、
`matches` / `is-dead` / `and` / `or` / `not`、基线棘轮（纯增长拒绝 + stale 判红 + CI 守卫）、双跑对照器。

**没有**：CST / Resolver / Typeck / join / LSP / 包管理器。`same_shape` 只有语法位，配对语义未闭合。

**与 g01 的差距**：域内漏报 0～1 条；多报主要来自「本机存在性」以外的豁免类别（占位符、平台归属、
裸锚点）。逐类对齐需要读 g01 的 11 组豁免实现，是 M1 的活，不是这版能声称的。

## 三、验证证据

```
python -m unittest discover -s tests     # 22 passed
python -m govrule run --rules rules --root G:/repos/allin-governance
python dualrun.py --gate .../g01_paths.py --root G:/repos/<repo> --rule g01.dead-root
```

七仓双跑（g01 子集）：域内漏报 **0**（allin / allin-governance / cordis-py / dsh-release-archiver /
docx-converter / image-scraper），dev-toolkit **1** 例语义分歧（占位符内的路径 + 本机存在性判定顺序）。

精度变化：allin 多报 9,353 → **430**（加入 `is-dead` 后），allin-governance 39 → **2**。

## 四、发布动作（需你放行，逐项）

| # | 动作 | 前置 | 风险 |
|---|---|---|---|
| 1 | 建仓 `gitee.com/siwpan/govrule` | ✅ 2026-11-26 21:09 | 先建私有 → push → PATCH `private:false`；匿名 GET 返回 200 |
| 2 | 首次 push | ✅ `32f77e7` | `git ls-remote` 与本地 HEAD 一致，**IN_SYNC** |
| 3 | 标签与发行版 | ✅ `v0.1.0`（id 1372258） | https://gitee.com/siwpan/govrule/releases/tag/v0.1.0 |
| 4 | PyPI 上传 `govrule 0.1.0` | ✅ 2026-11-26 21:14 | twine + keyring（`upload.pypi.org/legacy/`）；双端点 200，两个文件均已上 CDN |
| 5 | `init` 起治理骨架 | ✅ 提交 `42d3e92` | 14 道门禁**首次运行全绿**（无豁免、无基线），docs 三分区 + GENERATED.json |

**PyPI 配额提醒（来自你的历史记录）**：`PROJECT_CREATE_ATTEMPT` 是每次上传尝试都计数（含失败），
密集重试会打满配额。正确做法是**一次尝试、失败就等到下一个窗口**，不要循环重试。
**名字已查**：`govrule` 与 `allin-govrule` 在 PyPI 均为 404（未占用）。

## 五、未验证项（不要当成通过）

- 大仓性能未测（allin 9 千级命中时的耗时没记录）。
- 只有 g01 做了双跑；g05 / g13 没有 Python 对照。
- `is-dead` 的「父目录」判定在跨盘、UNC、符号链接下未测。
- `repocheck --self` 在单仓根上失效（`allin-governance` 同样复现，13 项被判 skip），
  是工具侧问题，未修；影响面 = 无法给单仓出健康分。

## 六、如果要我继续

给我一句「建仓」，我按顺序做 1→2，并在 push 后跑 `git ls-remote` 核对；
PyPI 需要你确认 token 来源（`~/.dsvault` 或环境变量），我不猜凭据。
