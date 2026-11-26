# P0 执行结果：M0 预演（不是 M0 完成）

> 2026-11-26 ｜ 对应 `PLAN.md` 的 P0 + P1
> 结论先行：**召回 100%，精度是豁免模型的函数。缺口不在表达力，在「什么不该看」。**

## 一、做出了什么

| 件 | 文件 | 行数 | 说明 |
|---|---|---|---|
| 四值 | `govrule/values.py` | 74 | `Pass｜Fail｜Skip｜Unknown`，`bool()` 直接抛异常 |
| 词法 | `govrule/lexer.py` | 122 | CRLF 归一、正则字面量、中文进字符串 |
| 语法 | `govrule/parser.py` | 300 | 递归下降 + Pratt；行导向子句 |
| 诊断 | `govrule/diagnostics.py` | 82 | span + 闭集码 + expected/found |
| 事实源 | `govrule/facts.py` | 148 | 单一枚举入口、glob 翻译、二进制/超大跳过 |
| 求值 | `govrule/evaluator.py` | 175 | 四值 + scanned + 证据 |
| CLI | `govrule/cli.py` | 118 | `run` / `list`，退出码 0/1/2/3 |
| 引擎合计 | | **1,161** | 报告估算 M0 五部件 2,400–3,500 行，实做约 1/3 |
| 测试 | `tests/test_engine.py` | 175 | **18 例全绿** |
| 规则 | `rules/*.rule` | 45 | g01 子集 / g13 子集 / g05 子集 |

为什么只有估算的 1/3：没做 CST、Resolver、Typeck、基线、join、LSP——这些本来就不在 M0。
**少的部分是清单上的，不是偷偷省掉的。**

## 二、双跑测量（g01 死根，7 个仓）

| 仓 | DSL 命中 | Python 命中 | 交集 | 仅 DSL | 仅 Python |
|---|---:|---:|---:|---:|---:|
| allin | 9,372 | 19 | 19 | 9,353 | **0** |
| allin-governance | 39 | 6 | 6 | 33 | **0** |
| cordis-py | 8 | 5 | 5 | 3 | **0** |
| dsh-release-archiver | 12 | 1 | 1 | 11 | **0** |
| dev-toolkit | 32 | 12 | 12 | 20 | **0** |
| docx-converter | 1 | 1 | 1 | 0 | **0** |
| image-scraper | 14,097 | 1 | 1 | 14,096 | **0** |

**召回 7/7 = 100%。** Python 侧 45 条命中，DSL 一条不漏。

多报的分布说明它不是随机噪声：

| 仓 | 多报集中在 |
|---|---|
| allin | `tools/` 5,420（归档/备份里的路径示例）· `docs/` 3,711（文档正文） |
| image-scraper | `meta/` 12,887（数据文件）· `images/` 964 · `scraper.log` 201 |

**判断：多报 99% 落在「文档 / 归档 / 数据 / 日志」四类，而 Python g01 对这四类有 11 组具名豁免
（`documentation`、`vendored or generated tree`、`binary or asset extension`…）。所以缺的不是
表达力，是「什么不该看」——也就是报告 §5.1 的 `exempt` 抽象与文件分类器。**

一个正面信号：加上 `.venv*` / `.pytest_cache` 排除后，allin-governance 的 `scanned` 从 154 降到 **138**，
与 Python g01 的 138 **完全相等**。同一判定域能被复现，说明枚举语义是对齐的。

## 三、四个发现

### 1. 四值立刻抓到一个假绿（可量化）

`g13.docs-ext` 在 `allin-governance`（无 docs 树）上：Python g13 输出 `skipped 1 / exit 0`，
DSL 输出 `Unknown / exit 3`。**同一件事，一边报绿一边报不完整。** 这不是 DSL 更严，是
「没扫到」与「扫过且干净」在这门语言里根本不是同一个值。

### 2. 显示截断混进判定，把「截断」读成了「漏报」

第一版 `evaluate(max_findings=50)` 只保留前 50 条 finding。双跑时 allin 出现 **交集 0**，
看起来像 DSL 完全漏报——真实原因是那 19 条命中排在字母序 50 名之后，被截断吃掉了。
**修法：判定集合完整保留，截断只在渲染层**（`--max-findings` 现在只影响打印）。
这条值得记住：**任何「为了输出好看」的截断，只要进了判据，就会变成假绿或假红。**

### 3. 正则的负向后顾不是可选项

第一版 `/[A-Za-z]:[\\\/]/` 把 `https://` 里的 `s:/` 认成盘符，allin-governance 一次多报 136 条。
加上 `(?<![A-Za-z0-9_])` 后降到 39 条。g01 的原实现里也有这行，**这不是巧合，是这类判据的必需品**。

### 4. 规则语言能表达「排除」，但表达不了「分类豁免」

现在只能在 `scope` 里写 `exclude`（按路径排除），写不出「`docs/**` 里的命中只报告不阻断」
「`# gov-paths: allow` 所在行豁免」「URL 里的盘符不算路径」。这三件事都需要**命中项级别的
分类与计数**，是 M1 的第一优先。

## 四、M1 工单（按依赖排序）

| # | 事项 | 为什么在这个位置 | 验收判据 |
|---|---|---|---|
| 1 | `exempt` 子句 + 分类计数 | 多报 99% 的来源；不补它，双跑永远「召回 100%、精度 1%」 | 每类豁免数与 Python 版逐类相等 |
| 2 | 文件分类器（vendor / generated / binary / data） | 分类是豁免的前提；现在靠 `exclude` 手写 glob，必然漏 | allin 的 `tools/` 多报降到 <100 |
| 3 | 行内豁免标记（`gov-paths: allow`）**只能指向台账 id** | 直接抄 Python 的注释豁免会重演「把注释当台账」（报告 F11） | 无 id 的行内豁免判红 |
| 4 | `same_shape` 的配对键与剔除顺序 | §5.3 已标「未闭合」；g06 的双跑要用 | 20 份中英文档上零误报 |
| 5 | baseline 键 = `(规则, 文件, 计数)` | 需要 #1 的稳定分类做键 | 纯增长拒绝写入 |

## 五、这次没证明的事

- **只对了 1 条规则**（g01）。g05 / g13 没有 Python 对照，因为 g13 在多数仓里直接 skip。
- **没有测大仓的性能**：allin 9,372 条命中耗时未测，M0 不承诺性能。
- **没有 baseline、没有 join、没有 CST**：这三项都在 M1。
- **`scanned` 与 Python 相等只在一个仓上验证过**（138 = 138），不是普遍结论。

## 六、怎么复跑

```bash
cd G:/repos/govrule
python -m unittest discover -s tests                    # 18 例
python -m govrule run --rules rules --root G:/repos/allin-governance
python dualrun.py --gate G:/repos/allin-governance/src/allin_governance/_gatesuite/gates/g01_paths.py \
                  --root G:/repos/allin-governance --gate-arg=--include-docs
```

---

# 补记：P2 / P3 落地（2026-11-26 晚）

## 一、补了什么

| 件 | 内容 | 效果 |
|---|---|---|
| `exempt` 子句 | 命中后不计入阻断，**分类计数可见**；`severity warn` 表示报告不阻断 | allin-governance 阻断 39 → 5 |
| `and` / `or` / `not` | 布尔算子，优先级 `or < and < 比较` | 能写「形状匹配 **且** 父目录不存在」 |
| `is-dead(text)` 内建 | 取行内盘符路径，判**父目录是否存在** | allin 多报 2,451 → 430；g01 的核心语义落地 |
| 基线棘轮 | 纯增长拒绝写入 / stale 判红 / CI 禁人手开关 | 见下 |
| 打包 | wheel + sdist，双产物各装一次 | 见 `RELEASE.md` |

## 二、一个被自己踩中的判据陷阱

`is-dead` 之前的版本只比形状，于是**每一条真实存在的路径都被判成违规**——allin 仓 2,451 条。
这不是规则写错，是**判据少了一半**：g01 的原话是「判路径的父目录是否存在得出死路径」，
我只做了「像不像路径」。

**教训**：一条判据如果有「形状」和「存在性」两半，只实现一半不会得到「弱一点的结果」，
会得到**方向相反的结果**——把合法当违规。

## 三、基线棘轮的实测行为

| 场景 | 行为 | 退出码 |
|---|---|---|
| 首次写基线 | 允许（`old_count == 0` 不算增长） | 0 |
| 已有基线，新增命中后写 | **拒绝**，提示 `--allow-growth` | 1 |
| 带基线跑，无新增 | 阻断清零 | 0（若其他规则 Unknown 则 3） |
| 带基线跑，基线里有当下不再命中的键 | `stale` 判红，要求销账 | 1 |
| `--pass-on-stale` + `--ci` | 拒绝人手开关 | 2 |

## 四、M1 工单更新

| # | 事项 | 状态 |
|---|---|---|
| 1 | `exempt` 子句 + 分类计数 | ✅ |
| 2 | 文件分类器（vendor / generated / binary / data） | ◐ 靠 `scope exclude` + `exempt path` 近似，未做独立分类器 |
| 3 | 行内豁免标记只能指向台账 id | ◐ 已有 `exempt allow`，还没强制 id |
| 4 | `same_shape` 的配对键与剔除顺序 | ❌ |
| 5 | baseline 键 = `(规则, 文件, 计数)` | ◐ 已实现键集合形态，计数层未做 |
