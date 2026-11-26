# CHANGELOG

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
