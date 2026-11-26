# CHANGELOG

## 0.4.0 —— 2026-11-27

### 新增
- **Markdown 结构解析**（`govrule/mdparse.py`，CST-lite）：标题层级、有序/无序列表、
  列表项数、**逐项编号序列**、围栏块。围栏内容不参与结构判定。
  位置一律用**字符列（1-based）**，不用字节列——中文行里字节列会指到半个字。
- **`paired_shape(".en.md")` 断言**：按后缀配对双语文档，逐块比较结构签名；
  不一致出 `F-SHAPE-MISMATCH`，并给出第几个结构块、期望与实得。

### 说明
- 编号判据是我们**自己定的约定**（编号连续），不是 CommonMark 的结构语义——
  规范只保证「是不是列表」，不保证「编号连不连续」。依据见 CST 调研笔记。
- 42 个测试（新增 7 个：结构签名、围栏隔离、中文列号、配对形状四例）。

## 0.3.0 —— 2026-11-26

### 新增
- **结构化断言 `bijection(left, right)`**：先查单射（`F-BIJ-DUP`），再做双向差集，
  两侧**分别出码**（`F-BIJ-LEFT-ONLY` / `F-BIJ-RIGHT-ONLY`）。合成一个 DIFF 码会丢掉
  诊断价值：删索引项与补索引项是两个动作。
- 抽取器 `md-links()`（Markdown 链接归一化为仓内相对路径）与 `files(pattern, *exclude)`。
- 新规则 `g15.index-bijection`：索引条目 ⇄ 磁盘文档双射，跑在本仓自身。

### 说明
- 为什么不做成「一个 mismatched 集合」：见 `docs/记录/2026-11-26-M1调研笔记.md`
  对 JSON Schema / dbt / SQL EXCEPT 的对照——双射在工业界就是「单射 + 双向差集」，
  没有现成原语。
- 35 个测试（新增 4 个双射方向用例）。

## 0.2.0 —— 2026-11-26

M1 的工程件 + M2 的切换判据。

### 新增
- **静态类型检查**（`govrule check`）：scope glob 形状、取值函数签名、绑定名、
  布尔谓词、assert 阈值、诊断码登记与废弃状态。能静态拒的绝不留给运行期。
- **诊断码闭集外置**为 `codes.toml`（唯一事实源，随包分发；缺文件时退回内建表）。
- **SARIF 2.1.0 输出**（`run --format sarif`），`ruleId` 用闭集码而不是规则 id——
  换实现时码不变，历史基线才不会全废。
- **影子运行**（`govrule shadow`）：与参照实现比对 `(path, line)` 与退出码，
  写 JSONL 台账；`--require N` 给出切换判据（最近 N 次、同一规则摘要、零分歧）。

### 修复
- **词法层吃掉未识别转义**：`"**\*"` 曾变成 `"***"`，导致「glob 不许反斜杠」
  这条判据永远看不到证据。现在未识别转义保留反斜杠。
- SARIF 的 `originalUriBaseIds` 对相对路径取 URI 会抛错，改用 `resolve()`。

### 测试
31 个（新增 9 个：typeck 6、SARIF 1、shadow 2）。

## 0.1.1 —— 2026-11-26

修两处缺陷（均由 `publish_area_gate` 判出）：

- **版本号不一致**：`pyproject.toml` 0.1.0 / `govrule/__init__.py` 0.0.1。0.1.0 已发布不可变，
  按版本线递增修到 0.1.1。
- 骨架内的凭据扫描器自检夹具被外部扫描判为 `security.hardcoded_secret`：属合成样本，
  已在 `allin` 的发布区豁免台账登记（不修改夹具本身——改夹具等于让门禁失去自证用例）。

## 0.1.0 —— 2026-11-26

首个可用版本（M0 预演，非 M0 完成）。

### 有
- 九子句规则语法：scope / select / extract / where / assert / evidence / severity / applies / exempt
- 四值判据 `Pass | Fail | Skip | Unknown`，`bool()` 拒绝真值判断
- 闭集诊断码 + span + expected/found
- 三种 extractor：text-lines / filename / file-meta
- 内建：matches / is-dead / and / or / not
- 基线棘轮：纯增长拒绝、stale 判红、CI 禁人手开关
- 双跑对照器（`dualrun.py`）：与 Python 门禁比 `(path, line)` 集合与退出码
- 22 个单元测试

### 已知不做
- 无 CST、无 Resolver、无 Typeck、无 join、无 LSP
- g06 的 `same_shape` 只有语法位，配对语义未闭合
- 与 g01 的豁免分类尚未逐类对齐（见 `../SPIKE-RESULT.md`）
