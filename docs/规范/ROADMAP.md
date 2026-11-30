# 路线图：M0 → M3

> 编号 SPEC-001 ｜ 效力 规范 ｜ 状态 生效
> 生效 2026-11-26 ｜ 最后修订 2026-11-26 ｜ 适用面 本仓的实现进度与切换判据
> 承载体 `govrule check`（类型）、`govrule shadow --require`（切换判据）
> 引用格式 SPEC-001 §M1

> **2026-11-30 归属校准（不回改下方历史条目）**：
> 本仓契约 `forbids: 运行时事实状态`。灰度状态机**整体迁往 agent 仓**——
> 判定（档位 / 分桶 / 熔断线 / 方向）、状态真身 `agent/state/rollout.yml`、
> CLI `agent rollout show|advance|guard|reverse`、夜间编排 `agent/tools/ci/nightly.py`
> 全部内嵌在控制面，一处实现；本仓不再持有也不再提供状态机能力。
> 理由：一份停止演进的状态机若作为跨仓依赖引入，会锁死后续开发节奏。
> 下文 §2 第 6–7 项与 §4 历史表中的 `govrule/rollout.py`、`rules-exec/rollout.yml`、
> `govrule rollout ...` 均为**当时的实现记录**，现行口径以本段为准。
> `monthly draft` 原型已删除：月账草稿统一走 `allin-governance ledger draft`。

## 0. 一句话

**M0 是「能跑」，M1 是「能证明」，M2 是「能替换」，M3 是「能外发」。**
每一档的完成与否只看退出码，不看自评。

## 1. 阶段定义与当前状态

| 阶段 | 目标 | 退出判据（可机械判） | 状态 |
|---|---|---|---|
| **M0** | 五个部件跑通：Lexer / Parser / 诊断 / 四值求值 / CLI | 3 条规则 × N 仓，`scanned` 非 0，四值与退出码可复现 | ✅ 0.1.0 |
| **M1** | 类型检查 + 码表 + 结构化断言 + 覆盖率 | `check` 零问题；≥10 道门禁可用 DSL 表达且双跑一致 | ◐ 类型/码表/SARIF 已落（0.2.0）；断言与覆盖未完成 |
| **M2** | 权威切换 | `shadow --require 20` 返回 `PROMOTE` | ◐ 台账机制已落（0.2.0）；判据分母已修（0.87.1，REC-045）；可按 rule_id 分批判（0.88.0：`--by-rule`，REC-046）；运行分类地基五值 status + exit_owner 已落（0.89.0，REC-047）；SUSPECT / 连续 void 熔断 / 选择性重试 / 超时分层 / 比例灰度 / 四元组覆盖+负向对照已落（0.90.0，REC-048，全 opt-in）；比例状态持久化 + CI guarded 回滚、p95 滑动窗口已落（0.91.0，REC-049）；仍无 20 个连续正向零分歧单元格 |
| **M3** | 工具链与对外发布 | 陌生机器 `pip install` 后 `init` 跑通、`verify` 零 drift | ◐ PyPI 0.2.0 已发；LSP / formatter 未做 |

## 2. M1 明细

| 项 | 判据 | 状态 |
|---|---|---|
| 静态类型检查 | 域 / 名 / 型 / 码 四类错误均能被 `check` 抓出 | ✅ |
| 诊断码闭集 | `codes.toml` 是唯一事实源；未登记码判红；废弃码告警 | ✅ |
| SARIF 输出 | `ruleId` = 闭集码，不随实现变 | ✅ |
| 结构化断言 `bijection` | 两侧分别出码（仅左 / 仅右） | ✅ 0.3.0（含单射检查） |
| 结构化断言 `same_shape` | 按结构签名比较，且配对键显式声明 | ✅ 0.4.1（`paired_shape(".en.md")`；判据按 CommonMark 校正：编号非结构、分隔符是结构；仓内暂无配对语料，靠测试覆盖） |
| CST / join | 位置敏感 + ≤2 跳非递归 join | ◐ Markdown CST-lite 已成（0.4.0）；通用 CST 与 join 未做 |
| 覆盖率 | ≥10/14 道门禁可表达 | ✅ 13/20 完全可表达 + 6/20 部分覆盖（g00/g04/g06/g07/g09/g14，多为 examples/ 或单文件面）+ 1 项不适用（g11 已更正不计入）；按 §3.1 主表逐项重数，2026-11-28 本机时点 |

## 3. M2 切换判据（写死，不许口头放宽）

`govrule shadow --require N` 同时要求：

1. **同一份规则摘要**：改了规则，旧账作废（`rules_digest` 比对）；
2. **最近 N 个连续正向零分歧单元格**：只数 `control_ok && !empty && !diverged`；
   分歧定义 = `(path, line)` 集合差 或 退出码不同。真分歧打断连续段，必须重新攒；
   历史最大连续不算数（ROADMAP 写的是「最近」）；
3. **参照侧可执行**：参照命令超时 / 起不来记 void（带 `void_reason`），**不进分子分母**；
   有效率 `valid = control_ok / 同摘要全部记录 < 80%` 时整批作废（REC-009 VOID 20% 的补数）。
   `0/0` 空单元是 vacuous（两侧都没命中，证明不了判据会咬人），同样不进分母。
   `shadow --require 20 --verbose` 打印分母构成供机械核验。
4. **按 rule_id 分批**（0.88.0）：`shadow --require 20 --by-rule` 逐条给出 PROMOTE/HOLD，
   每条只吃自己的新鲜证据（单规则摘要 + 退出码归一化，口径同 `exposure`），
   一条规则改版不废别条的账；全局 `--require` 判据保留不变（防作弊）。
   「判据分批」≠「掌权分批」——后者需 flag 开关，是下一批。
5. **运行分类地基**（0.89.0，REC-047）：`ShadowRecord.status` 六态
   （PASS + FAIL/CONFIG/TIMEOUT/ENV/INTERNAL 五种失败）+ `exit_owner`（ref/dsl/runner），
   判据分母由 status 驱动，旧记录按 exit+void_reason 反推且逐条等价（不改判据口径）。
   根治「裸 exit 3 既当 ENV 又当截断」的双语义打补丁；执行 11-27 失败记账 §5 建议 1。
6. **判据收尾**（0.90.0，REC-048，**全 opt-in**）：以下门槛默认关，显式启用才生效，
   保证对 0.89.0 及更早台账逐条等价：
   - `"SUSPECT"`：`parsed==0 && candidate>0` 单列强制人工，不进分母且打断连续；
   - 末尾连续 void ≥ 3 → circuit breaker HOLD（Azure 一手：阈值→Open 立即失败）；
   - `shadow --retry`：只对 ENV/TIMEOUT 重试，上限 2 次、同一超时不放宽，
     重试通过标 `passed_after_retry` 而非新 status 态；
   - `shadow --timeout N --timeout-category`：类上限 60/300/900s + 软阈值
     `max(10s, ceil(1.25×p95_success))`，样本 <20 回落类上限；
   - `shadow --quartet`：四元组 `零分歧 ∧ 覆盖达标 ∧ 参照有效 ∧ 噪声底已测`，
     覆盖按 `(rule_id, 仓, 判定域)` 去重计格；`--negative-control` 先跑同参照两遍
     验证比对器无分歧（Scientist 一手）。
   - `govrule/rollout.py`：掌权比例阶梯 1→5→10→25→50→100%、sticky 分桶、
     指标触发 drop-to-0、切换后 reverse shadow（旧实现当 candidate）。
7. **状态持久化与窗口化**（0.91.0，REC-049，**仍保持默认等价**）：
   - `rules-exec/rollout.yml` 是比例状态的唯一真相：原子写 + 版本校验 +
     `guard_reason` / `updated_at` 审计；配置缺失 = 全员 0%（最保守）。
   - `govrule rollout show|advance|guard|reverse`：guard 触发写回 0% 并返回
     `EXIT_BLOCKING`，与「命令写错」的 `EXIT_TOOL_ERROR` 区分（Flagger 阈值口径）。
   - `shadow --timeout-window-days N`：p95 只看窗口内 PASS 样本，依据标
     `p95_window`；不传则仍走全历史 `p95`，旧调用逐条等价（Prometheus 窗口口径）。

三条主判据缺一即 `HOLD`。切换前还要走一次「删除留证」：旧实现退役必须有
「功能面 × 接任者」对照表（本仓沿用 allin 的 g08 口径）。

## 3.1 覆盖率明细（20 道门禁）

| 门禁 | 能否用 DSL 表达 | 依据 |
|---|---|---|
| g01 死根路径 | ✅ | `matches` + `is-dead` + 四类 exempt |
| g03 凭据 | ✅ | 供应商前缀 + allow/占位符豁免 |
| g05 卫生（大文件） | ✅ | `file-meta()` + `line.size` |
| g10 门禁必须响 | ✅ | `rules-exec/` 三条 `command_fails(...)`：缺规则目录 / 坏规则 / 缺根目录都必须非零 |
| g13 docs 扩展名 | ✅ | `filename()` + 白名单 |
| g15 索引契约 | ✅ | `bijection(md-links(), files(...))` |
| g19 文档引用 | ✅ | `all_resolve(md-links())`（仅存在性，不判锚点） |
| g00 门禁自检 | ◐ | `command_ok(...)`，需 `--allow-exec`（examples/） |
| g04 推送证据 | ◐ | `command_ok("git ls-remote origin ...")`，需网络（examples/） |
| g06 编号契约 | ◐ | `paired_shape(..., "numbering")`，本仓无双语料（examples/） |
| g07 事实源时点 | ◐ | `all_match(files(...), /日期/)`，本仓无事实台账（examples/） |
| g09 Python 卫生 | ◐ | `python_ok()`：语法错误判红、SyntaxWarning 告警；编码/控制台判据未做 |
| g11 未定义名 | ✗ | **更正**：`imports_resolve()` 属 pyright `reportMissingImports` / pylint E0401 一类，与 F821「名字有无绑定」正交，不计入 g11 覆盖（依据：AST 调研笔记） |
| g12 对象库完整性 | ✅ | `command_ok("git fsck --connectivity-only")`（rules-exec/） |
| g08 删除留证 | ✅ | `deletion_evidence(...)` 条件蕴含（有删除 ⇒ 功能面×接任者表格或显式 allow），删除事件做显式 input（CLI 只读 git 采集 / selftest 注入）；与参照逐提交对齐（0/1/1/2 findings，REC-044）|
| g18 例外台账 | ✅ | `yaml_fields(...)` + `yaml_expiry(...)`，对公共核真实台账跑通（6 条） |
| g14 preset 结构 | ◐ | `yaml_expect(...)` 路径查询：id 与 20 个插件 id 已判；与 bundle 的逐字一致性未做 |
| g17 登记完备 | ✅ | `covers(..., siblings())`：78 个工作树全覆盖，与公共核「78 已登记」一致 |
| g16 副本一致 | ✅ | `same_block(...)`：源 ⇄ bundle ⇄ 归档，68 行逐行一致 |
| g20 机器事实 | ✅ | PATH-EXISTS + COUNT 由 `capture_exists` / `capture_count` 覆盖（0.85.0）；SELF-IDENTITY 由 `self_identity` + 显式 `--hostname` 注入覆盖（0.86.0，REC-043）——anchor/ownership 双半与参照对齐，allin 实战 0 finding 一致 |

**结论**：13/20 完全可表达 + 6/20 部分覆盖，按 §3.1 主表逐项重数（2026-11-28 本机时点）。
g20 三判据（path-exists / count / self-identity）已全部可表达（0.85/0.86，REC-042 + REC-043）；
g08 删除留证以条件蕴含 + 显式 input 落地（0.87，REC-044），两者 DSL 规则均标 experimental，
待 M2 影子零分歧后进默认门禁。
YAML 子集解析器对三个仓的 **278 份真实 YAML 全部解析成功**；与 PyYAML 差分：
264 份取值完全一致，6 份差异**全部**是 PyYAML 按 YAML 1.1 把 `on:` 解成 `True`（我们按 1.2 保持字符串），
8 份 PyYAML 拒收（其中 5 份用了 `!!js` 自定义标签）。
**注意**：「解析成功」只证明没抛异常，不证明取值正确——0.8.0 就是这么虚报的，详见 CHANGELOG 0.8.1。
§6 分叉决议里 B 方向（g08）的前提「删除留证没有客观性定义」已由 REC-044 补上，不再是阻塞项。

## 4. 已知缺口（不要当成已解决）

- `same_shape` 的嵌套形状（子列表）尚未建模：只按同缩进合并，缩进变化即新列表。
- 编号判据（`"numbering"`）是**本项目约定**，不是规范；默认关闭。

- `is-dead` 只判本机父目录存在性；跨盘、UNC、符号链接未测。
- `repocheck --self` 在单仓根上失效（外部工具缺陷，已记录）。
- SARIF 只覆盖 finding，不覆盖规则自身的类型错误。
- 与 g01 的豁免分类尚未逐类对齐：域内漏报 0～1 条，多报集中在占位符与平台归属。

## 5. 记账

| 日期 | 版本 | 事项 |
|---|---|---|
| 2026-11-26 | 0.1.0 | 首版：九子句 + 四值 + 基线棘轮 + 双跑 |
| 2026-11-26 | 0.1.1 | 修版本号不一致（清单/源码） |
| 2026-11-26 | 0.2.0 | 类型检查 + codes.toml + SARIF + 影子运行；修转义吞噬 |
| 2026-11-26 | 0.3.0 | `bijection` 结构化断言（单射 + 双向差集，方向化诊断）；索引契约跑通自身仓 |
| 2026-11-27 | 0.4.0 | Markdown 结构解析（CST-lite）+ `paired_shape` 双语形状断言 |
| 2026-11-27 | 0.4.1 | 按 CommonMark 纠正：编号降为可选、分隔符升为结构、首项 start、UTF-16 列号 |
| 2026-11-27 | 0.5.0 | 嵌套列表、`all_resolve` / `all_match`、规则集扩到 6 条 |
| 2026-11-27 | 0.6.0 | 命令断言 `command_ok` / `command_fails`（默认禁执行）；覆盖率 8→11 |
| 2026-11-27 | 0.7.0 | Python AST 单文件面（语法/转义告警/导入解析）；g10 升为主规则；覆盖率 11→13 |
| 2026-11-27 | 0.7.1 | 扫描面扩到全仓；F-PY-WARN 降为告警；g12 完整性断言 |
| 2026-11-27 | 0.7.2 | 更正覆盖率虚报（g11 不计入）；按 bytes 解析 + PEP 263 编码码；find_spec 缓存 |
| 2026-11-27 | 0.8.0 | YAML 子集解析器 + 台账字段/到期断言；g18 落地 |
| 2026-11-27 | 0.8.1 | 按 YAML 调研修四个真缺陷（引号标量、同缩进序列、流式误判、多行引号）；差分口径替换「解析成功」 |
| 2026-11-27 | 0.9.0 | JSONPath 子集查询 `yaml_expect`；g14 结构面落地；覆盖率 14→15 |
| 2026-11-27 | 0.9.1 | `siblings()` + `covers()`；g17 落地（78/78）；覆盖率 15→16 |
| 2026-11-27 | 0.10.0 | `same_block` + `path_exists`；g16 落地；README 重写；覆盖率 16→17 |
| 2026-11-27 | 0.11.0 | `selftest` 反例harness：12 例证明判据会红；修 `siblings()` 误用隐患 |
| 2026-11-27 | 0.13.0 | 修影子比对两处自欺（ENV 记成零分歧、退出码恒 0）；加 `ledger` 判据与差异类登记 |
| 2026-11-28 | 0.85.0 | `capture_exists` / `capture_count` 逐捕获求值（g20 PATH-EXISTS + COUNT，极性门控） |
| 2026-11-28 | 0.86.0 | `self_identity` + 显式 `--hostname` 注入（g20 SELF-IDENTITY，anchor/ownership 双半；REC-043）|
| 2026-11-28 | 0.87.0 | `deletion_evidence` + 删除事件显式 input（g08 ✗→✅，条件蕴含 / `--rev`/`--range`；REC-044）|
| 2026-11-28 | 0.87.1 | 修 M2 判据分母：empty/void 不进分母、有效率 <80% 作废、真分歧打断连续、`promotion_detail` + `--verbose`（执行 11-27 已登记未落地的决议；REC-045）|
| 2026-11-28 | 0.88.0 | 按 rule_id 分批判据：`promotion_by_rule` + `shadow --require --by-rule`，单规则摘要新鲜度复用 exposure 口径、一条规则改版不废别条（执行 11-27 建议 4；REC-046）|
| 2026-11-28 | 0.89.0 | 五值地基：`ShadowRecord.status` 六态 + `exit_owner`，判据分母由 status 驱动、旧记录反推逐条等价（执行 11-27 失败记账建议 1；REC-047；漏账盘点 10 条建议）|
| 2026-11-28 | 0.90.0 | 判据收尾 5 项：SUSPECT + 连续 void 熔断、选择性重试、超时分层+p95、比例灰度+反向影子、四元组覆盖+负向对照（全 opt-in，默认等价；执行 REC-047 §6 清单；REC-048）|
| 2026-11-28 | 0.91.0 | 比例状态持久化到 `rules-exec/rollout.yml` + `rollout guard` CI 入口（Argo/Flagger 阈值→回 0 + 审计）；p95 滑动窗口（Prometheus 时间窗口径）；旧调用逐条等价（执行 REC-048 §6 可本机闭环 2 项；REC-049）|

## 6. 分叉决议（2026-11-27 选 A；2026-11-28 B 的前提已补齐）

剩余门禁分三类，各自要一个新原语，方向互斥程度不高但成本不同：

| 方向 | 解锁 | 新原语 | 状态 |
|---|---|---|---|
| A. 结构化台账（**已选**） | g18 已落地；g14/g16/g17 部分覆盖 | 自写 YAML 子集解析器（零依赖）+ 日期比较 | 已用 278 份真实 YAML 实测：100% 在子集内 |
| B. git 历史 | **g08 已落地（0.87）** | 删除事件显式 input + `deletion_evidence` 条件蕴含 | 前提「操作性定义」已由 REC-044 补齐；与参照逐提交对齐（0/1/1/2 findings）|
| C. 停在这里 | — | — | 单文件可判的门禁已覆盖；跨对象状态的两类（台账 / git 历史）均已有 DSL 表达 |

**A 与 B 的分歧点（2026-11-27 的历史判断）**：A 引入唯一的外部格式依赖（YAML），
B 不引入依赖但语义最模糊，须先给出「删除留证」的操作性定义才能写码。
**2026-11-28 更新**：REC-044 从 Conventional Commits（footer=git trailer）与
Nygard/MADR（`superseded by` 指向接任者）两条一手推出参照定义的业界同构性，
并确认参照 `g08_deletion_evidence.has_evidence` 本身就是可机械判的操作性定义
（两个标记词 + ≥2 行表格 + 显式 allow）。B 的阻塞项解除，g08 落地。
