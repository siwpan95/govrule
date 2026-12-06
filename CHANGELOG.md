# CHANGELOG

## 2.2.2 — 2026-12-06

### fix：索引里的符号链接/子模块不再当「内容文件」枚举（g13 F-DOCS-EXT 误报根因）

- `Repo._tracked_files` 改用 `git ls-files -s`，过滤 **mode 120000（symlink）与
  160000（gitlink/子模块）**：判「文件扩展名/字节数」对「引用」无意义，其指向的
  真实文件会以真实路径独立出现在枚举里。
- 触发场景（VM @DESKTOP-8RSV60V 实测）：allin 的 `docs/md` 改为相对符号链接入库后，
  `git ls-files` 将其列为文件 → g13.docs-ext 的 filename() 得到 "md" → `F-DOCS-EXT`。
  本机此前 pass 是**断链巧合**（链接指向 Git Bash 绝对路径），不是正确性。
- 回归：allin 本机 `12 rule(s) | scanned 3905 | blocking 0 | pass`；全量 **415 passed**。


## 2.2.1 — 2026-12-06

### fix（严重）：发布包缺 govrule.domains 子包 —— 装态验证抓到的

- ``pyproject.toml`` 的 ``packages = ["govrule"]`` 只打主包，**未包含 ``govrule.domains``**
  ——2.0.0 起的 PyPI 包里域内核（Adapter/证据 v2/dual-run）实际不存在；
  本机测试全绿是因为跑的是源码。**「发版必须先上 TestPyPI 并装包验证」的第一次实战价值**：
  TestPyPI 装包后 ``import govrule.domains`` 直接 ModuleNotFoundError。
- 修：``packages = ["govrule", "govrule.domains"]``；wheel 内容清单纳入发布检查。
- 验证：新 wheel 解包含 4 个域模块（__init__/repo_domain/docs_domain）；TestPyPI 装包验证通过。

## 2.2.0 — 2026-12-06（TestPyPI 预览：包缺 domains，未上正式，由 2.2.1 取代）

## 2.2.0 — 2026-12-06

### docs 域适配器（SPEC-002 §5 P1）

- 新增 `govrule/domains/docs_domain.py`：文档资产的对象/事实/证据三件套。
  universe 与 repo 域同一 (pattern, exclude) 语义（dual-run 可比性前提）；
  facts 在 repo 的超集上增**文档结构事实**（headings/h1/links/code_blocks/
  text_chars——全部从字节复算，fence 内的链接不计数）；
  evidence 只给指针（cite=heading:1 或 file:1），不存正文。
- 注册表已含 `repo`/`docs` 两域；release/asset/contract 域按 P2–P3 后续。
- 7 例新测试（含 pattern/exclude 同构、fence 边界、确定性、不存正文）；
  全量 **415 passed**。
- 发版流程按新纪律执行：**TestPyPI 先行 → 装包验证 → 正式 PyPI**。

## 2.1.2 — 2026-12-06

### tnt 对接 token：registry 全量复算（`token verify --registry`）

- `token verify --registry <yaml>`：读 agent 的 `tnt-registry.yml`（schema
  `tnt/registry/v0`），对全部 active token 逐条重算 digest/size；
  superseded 条目自动跳过（作废不参与执行面）。exit 0 全一致 / 1 有漂移 / 2 环境错。
- 首次全量复算即抓到真实漂移：`catalog/repos.md` 的 token 是 S3 改头之前的旧内容
  （5781B→6002B）——按 append-only 纪律旧条 superseded、新条落地，72/72 全绿。
- 元素级 `schema` 由 registry 口径统一补齐（`tnt/token/v0`），调用方不需要逐条写。
- 4 例新测试（superseded 过滤 / 坏 schema / 缺失 registry / 篡改捕获）。

## 2.1.1 — 2026-12-06

### fix：规则级 severity=warn 真正生效（两条路径都补齐）

- **修复**：规则文件的 `severity warn`（如 g19.command-targets）此前形同虚设——
  ① extract/where 型规则的分流没看 rule.severity，命中一律进 blocking；
  ② 结构化断言（all_resolve 等）整个绕过 evaluator 分流，更无 severity 概念。
  实测代价：g19 的命中在 peer 仓被误计 blocking（peasy-ai 43→37 / ai-dacao 151→23）。
- 语义落定：warn 规则命中 → warned（报告不阻断），verdict=PASS；
  matched=曝光量（findings+warned）；`run --json` 补 `warned` 字段；
  exposure / triage 的「命中」= findings + warned（信号不因分级蒸发）。
- 全量 **404 passed**；dual-run 20 规则 0 分歧；五仓判定零变化。

## 2.1.0 — 2026-12-06

### pkm.entry-boundary：知识资产声明判据（PKM 拆解 S1）

- 新判据 `pkm.entry-boundary` + 断言 `pkm_entry(files("pkm.entry.yml"))`：
  每仓自持知识资产声明（schema `pkm/entry/v0`），联邦视图只引用、不复制
  （Backstage Location 纪律：「re-authoring forks the data, guarantees drift」）。
- 校验：四必填（schema/repo/role/owner）/ assets 非空且**每条 path 在仓内真实可匹配**
  （声明不存在的资产 = 又一份「两个说法」）/ kind 词表 / freshness（generated·Nd·never）/
  expires（never·日期·on:条件）/ knowledge.toolkit 明确（none·self·external）。
- `freshness`/`expires` 承载「时点 + 失效条件」——复盘 P4/P5 的落地位，不另开一套。
- 五仓声明实测全 pass（agent/allin/allin-governance/govrule/allin-PKM）；
  11 例新测试；全量 **404 passed**；dual-run 20 规则 0 分歧。

## 2.0.0 — 2026-12-06

### 主版本里程碑：域内核收口（SPEC-002 P0 全五件套）

**为什么是 2.0.0**：1.x 执行的是「六件事骨架」（extractor → predicate → assertion）
同一套代码路径；2.x 的默认路径已换成**域驱动内核**——Adapter Protocol（universe/
facts/evidence）+ 证据 v2 三件套。对 CLI 使用者向后兼容（run 输出格式不变），
但内部架构换了代，且 `GOVRULE_DOMAIN_V2=0` 只能回退到 1.x 的**行为**、不能回退
到 1.x 的**架构**——按 SemVer 该走 major。

五件套（1.36.0 – 1.38.0 五次 minor 的累积，在此标记为 2.x 基线）：

| 件 | 版本 | 内容 |
|---|---|---|
| Adapter Protocol | 1.36.0 | `govrule/domains/`：ObjectRef + 三接口 + 域注册表 |
| domain.yml | 1.36.0 | `govrule/domain/v1` 结构校验（策略面，不进普通数据） |
| repo 适配器 | 1.36.0 | universe 与 evaluator 判定域同源；facts input/data 二分；evidence 指针化 |
| 证据 v2 | 1.37.0 | `govrule evidence-v2 build|verify`：object_id 外键 + 复算复用 digest_bytes |
| 回退开关 + dual-run | 1.38.0 | `GOVRULE_DOMAIN_V2`（默认开）+ `govrule dual-run` 逐规则零分歧验收 |

**验收基线**（2.x 全仓生效）：19 条规则 × 三仓 0 分歧；开关两态逐字一致；
全量 393 passed；五仓 `agent check` 全绿。

**2.x 的已知边界**：非 repo 域（docs/release/asset/contract）仍按 SPEC-002 §5 的
P1–P3 逐域落地；`domain.yml` 的「进摘要/走评审」随 P1 的 dsl_version 2 接。


## 1.38.0 — 2026-12-06

### P0 收口：GOVRULE_DOMAIN_V2 开关 + dual-run 零分歧验收（SPEC-002 §5）

- `GOVRULE_DOMAIN_V2` 环境变量（**默认开**）：run 的对象枚举走域适配器
  （Adapter.universe），`=0` 回退 v1 内建——回退开关是 P0 判据之一。
- 新增 `govrule dual-run`：v1 内建 vs 域驱动**逐规则比对**（findings/verdict/
  scanned/warned），有分歧即 exit 1。等价性从此**被验证**而不是被假设。
- evaluator 暴露 `scope_files()` / `repo_excludes()` 公用函数——两路共用同一
  (pattern, exclude + .govrule.yml) 合成语义；私有函数转公有不改行为。
- 实测：**19 条规则（含全部 experimental）× 三仓（govrule/allin/allin-PKM）
  0 分歧**；GOVRULE_DOMAIN_V2=0/1 两态结论逐字一致；全量 **393 passed**。
- 至此 P0 五件套齐备：Adapter Protocol / domain.yml / repo 适配器 / 证据 v2 /
  回退开关——「包装而非重写」的内核抽取第一段收口。

## 1.37.0 — 2026-12-06

### 证据 v2：ObjectRef + facts + 可复算指针（SPEC-002 §5 P0 第二切片）

- 新增 `govrule evidence-v2 build|verify`：v1 判定 → 三件套证据包
  （`schema: govrule/evidence/v2`），findings 以 `object_id` 外键引用对象，
  同一 locator 跨规则共享一个对象（dedupe）。
- 证据不存正文：对象只有引用（含 digest）与事实（input/data 二分）；
  `verify` 逐对象重算 digest/size，复算与 tnt 同口径（复用 digest_bytes）。
- 伪路径/缺失文件不冒充可复算：digest 留空、verify 显式列出（不静默吞）。
- 并行产物：run 的 v1 输出零改动（零分歧前提）。11 例新测试，
  全量 **388 passed**；端到端实测（真规则→证据包→复算+篡改检测）通过。

## 1.36.0 — 2026-12-06

### P0 内核抽取第一刀：域适配器骨架（SPEC-002 §3）

- 新增 `govrule/domains/`：`ObjectRef`（域无关对象引用，digest 与 tnt 同口径）、
  `Adapter` Protocol（universe/facts/evidence 三接口）、域注册表（新域 = 新适配器 +
  注册一行，内核不改）。
- `repo` 域适配器：universe 走 `Repo.files("**/*")`（与 evaluator 判定域**同源**，
  非 git 目录回落文件系统）；facts 严格 input/data 二分、只收可复算派生值
  （bytes/lines/digest，摘要复用 `tnt.digest_bytes` 单实现）；evidence 是指针
  + 摘要，不存正文。
- `domain.yml` 读取与结构校验（schema `govrule/domain/v1`，P0 只做读取；
  进摘要/走评审随 P1 的 dsl_version 2 与证据 v2 接）。
- 状态纪律：facts/evidence 前必须 universe 绑定仓根，违反 fail-loud 不猜 cwd。
- 18 例新测试（含负向夹具）；全量 **377 passed**；18 条存量规则与自跑零变化。

## 1.35.0 — 2026-12-05

### agent.registry-boundary：tnt registry 结构契约（T1 / 取消特权）

- 新增结构化断言 `registry_boundary(files("tnt-registry.yml"))`：schema v0、tokens
  非空、每条五字段（id/digest/size/kind/source）齐备、digest `sha256:` 前缀与 64hex、
  size 正整数、kind/domain 词表、id 的 digest12 与 digest 自洽、superseded 必带
  superseded_by（append-only 的作废不是删除）。
- 空 scope = SKIP（observed_contract 同款）：判据只对声明持有 registry 的仓（agent）
  适用，其余仓自跑不受影响。
- `rules/agent-registry-boundary.rule` + `F-AGENT-REGISTRY` 诊断码登记；
  typeck / assertions 双清单同步；16 例新测试，全量 **359 passed**。
- 对 agent 实测 11 规则 blocking 0 —— 「registry 宿主」进入被审判据覆盖（取消特权）。

## 1.34.0 — 2026-12-05

### tnt token：跨仓引用的最小寻址单元（SPEC-003）

- 新增 `govrule token` 子命令三动词：`compute`（文件 / 目录集合清单口径，digest 按当前字节、
  commit 缺省取 HEAD）、`verify`（digest+size 双闸；strict 锚定 git commit，
  宽检回落工作树并标注 eol 漂移）、`resolve`（registry 按 id 查询）。
- 新增 `govrule/tnt.py`（零第三方依赖）；退出码 0 一致 / 1 双闸不一致 / 2 用法或环境错，fail-closed 不猜路径。
- 规范入库：`docs/规范/SPEC-003-tnt四仓token规范.md`（格式 v0、digest 口径、eol 纪律、
  commit 锚定语义、registry 归 agent 与 agent 自受检条款）。
- 四仓试点 5 token 实测；跨仓 strict verify 抓到 agent 仓 `core.autocrlf=true` 的 eol 漂移
  （13405B vs 13300B），归一后 strict 通过——详见 `docs/记录/2026-12-05-tnt-token-T0实测.md`。
- 29 例新增测试（含 10 类负向夹具）；全量 **343 tests passed**；自家门禁 blocking 0。

## 1.33.0 — 2026-12-02

### run / flow 增加可复算证据与 reason

- `python -m govrule run` 新增 `--reason` 与 `--reused`；run record 的 `evidence.check`
  记录声明/观测输入摘要、环境摘要、`independent/reused` 与 reason。
- `python -m govrule flow build` 新增 `--reason`，report 事件带 reason 并进入 event_id。
- 借鉴 Neutrino `standard-checks` 的输入快照/环境哈希/复用语义，保持 govrule 四值与离线纪律。
- 314 tests passed。

## 1.32.1 — 2026-12-02

### 文档与 CI 收尾

- 移除内嵌状态机文档中的盘符路径，修复 `g01.dead-root` 对本仓的误报。
- CI 增加失败测试注解，失败的 `FAILED` / `ERROR` 行直接进入匿名可读 annotation。
- 功能与 1.32.0 一致，仅文档与 CI 差异。

## 1.32.0 — 2026-12-02

### 状态机内嵌：移除 `zhuangtaiji` 运行时依赖

- `govrule/orders.py` 改为从 `govrule/_vendor_zhuangtaiji.py` 导入平面 FSM；
  内嵌源码取自归档的 `zhuangtaiji` 1.1.1（MIT，退役前 HEAD `c796809`），
  只保留 govrule 实际使用的平面 FSM 核心。
- `pyproject.toml` 删除 `zhuangtaiji>=1.1`，运行期只保留 `cryptography>=49.0.0`。
  该下限避开 CVE-2026-69248（影响 45.0.0–48.0.0，49.0.0 修复）。
- README 的「零运行期依赖」不变量改为「运行期依赖收敛」，避免文档与元数据继续矛盾。

### CI 安全基线

- `govrule.yml` 增加 `permissions: contents: read`、`timeout-minutes` 与
  完整 SHA 固定的 checkout/setup-python。
- 增加 `pip-audit` 依赖审计步骤；`dev` extras 固定 `pip-audit==2.10.1`。
- `release-verify.yml` 的 checkout/setup-python 同步改为完整 SHA，并增加 job 超时。

## 1.31.16 — 2026-12-01

### Trusted Publishing 端到端验证版

无功能变更。v1.31.15 及此前版本均为本地令牌上传，publish.yml（tag v* 唯一闸门、
OIDC 零令牌、PEP 740 attestation）从未被 Actions 真正跑通过——本次在 PyPI 侧
trusted publisher 注册完成后，以新版本 tag 触发，验证 OIDC 链路端到端可用。

## 1.31.15 — 2026-11-30

### 状态机整体出仓：从跨仓依赖改为代码内嵌

1.31.14 把状态真身迁到 agent，却留下 `govrule rollout-plan` 作为无状态判定出口——
agent 每次 advance/guard 都要 subprocess 回本仓。一份**不再演进的状态机**被当成
运行时依赖，本仓不更新就锁死控制面的后续开发。

本次把判定也一并迁走：`govrule/rollout.py`、`rollout-plan` CLI、两条纯函数测试、
CI 里 `rollout.yml 合法性` 与 `nightly-shadow` 两个 job/step 全部删除。
agent 侧判定/状态/锁/CLI 全内嵌，一处实现、零跨仓依赖、零两份漂移。
本仓回归纯判据仓：312 passed，自身门禁 exit 0。

## 1.31.14 — 2026-11-30

### 按契约校准分工：状态出仓，判据留仓

本仓 `agent.contract.yml` 的 `forbids` 明写「运行时事实状态」，但上一轮灰度工作把
`RolloutState` + `load_state/save_state/state_lock` + `rules-exec/rollout.yml` +
`rollout show|advance|guard|reverse` 整条状态链长进了本仓——判据仓持有装配状态，
边界一旦破了就再也说不清「谁改了放量比例」。本次按 README 校准实现（不是反过来改
README 给越界补票）：

- **迁出**：状态文件、并发锁、CLI 状态机、夜间编排全部移到 `agent` 仓
  （`agent/state/rollout.yml`、`agent rollout ...`、`agent/tools/ci/nightly.py`）。
- **整体迁出（2026-11-30 二次校准）**：状态机判定也随状态一起迁走，agent 侧**全内嵌**
  （档位 / sha256 分桶 / drop-to-0 熔断 / 反向影子 + 状态 + 锁 + CLI）。
  中途曾短暂保留 `govrule rollout-plan` 作为无状态判定出口，但那就把一份不再演进的
  状态机变成了跨仓运行时依赖——agent 每次 advance/guard 都要 subprocess 调本仓，
  本仓不更新就推不动。Fowler「Publish as little as you can as late as you can」正是此理，
  故连判定出口一并删除：一处实现，零依赖，零漂移。
- CI 同步：删除已迁走的 `rollout.yml 合法性` 与 `nightly-shadow` 两个 job/step。
- **删除退役原型**：`govrule/ledger.py` 与 `monthly draft` CLI 一并移除；
  `agent/HANDOFF.md` 早已判定它是原型、不再扩展，正牌能力在 `allin-governance ledger draft`。

`docs/规范/ROADMAP.md` 顶部加归属校准横幅；历史条目按写作铁律保留当时事实、不回改。
测试同步：纯判定测试留本仓，状态持久化 / 并发锁 / CLI / nightly 测试迁 agent。

## 1.31.13 — 2026-11-29

### 发版节奏：4 天 165 个版本，清到 28 个——并把「连发」做成可查的

`release audit` 新增发布密度：按上传日聚合，同日 >3 版直接列出：

```text
发布密度：2026-11-26×19, 2026-11-27×82, 2026-11-28×54, 2026-11-29×10
         （同日 >3 版；版本号在 PyPI 上永不复用，能攒就攒）
```

这不是为了好看：PyPI 的版本号**永不复用**，删了也不还。四天烧掉 165 个号的直接后果是
项目页挤满历史草稿，而真正的里程碑被埋掉。

配套两个脚本（`scripts/`，可复用，默认只读）：

- `archive_pypi_history.py`：把全部分发物拉回本地并校验（sha256 优先、老版本回落 md5），
  产出 `manifest.json` 与 `keep-delete.json`。**先归档再删**——git tag 能重建源码，
  但 wheel 是构建产物，换打包环境不保证字节一致；
- `prune_history.py`：按清单删 Gitee releases 与 git tag（本地 + 双远端），默认 dry-run。

保留策略（锚点 28 个）：`0.1.0` + 每 10 个 minor 的末版（0.10 ~ 0.100、1.10 ~ 1.30）+
`1.0.0` + `1.31` 全系 + 本版。其余 138 个从 PyPI 删除（网页操作，无 API）。

**PyPI 删除不可逆，且文件名永不复用**（`项目名-版本-类型` 一旦用过就永久占用）。
所以清单是三处共用的：PyPI / Gitee releases / git tag 边界一致，不留「三份不同的历史」。

README 补「发版节奏」三条纪律：一个工作单元一版、同一天不连发、拿不准走 TestPyPI。

333 测试通过（+1）；selftest 56/0；conformance 18/0；四仓 `run` 全 pass。
## 1.31.12 — 2026-11-29

### yank 没有 API（实测确认），所以做「查得出来」：`release audit` / `yank-recipe`

1.31.0 把三机月账合了（违反归属铁律 6），1.31.1 撤回能力，但 1.31.0 一直在索引里挂着，
靠「记得去网页点 yank」。这轮把「能不能绕过」查清并落地：

- PEP 592 只规范索引侧 `data-yanked`，没有写接口；
- Warehouse 的 yank 是登录态表单（session + CSRF + Origin，`400 Bad CSRF Origin` 是实测报错）；
- `pypi/warehouse#12708` 仍 open，PR #16912（`PATCH /api/projects/<pkg>/<ver>`）未合并，
  生产 `GET /api/projects/govrule/1.31.0` 实测 **404**；
- API token upload-only，换不来会话。

新增 `govrule release`：

- `audit --package X [--expect-yanked V ...]`：JSON API 与 simple index **两处**读 yank 状态
  （只读一处会被 CDN 滞后骗），交叉不一致单独标出；声明的 yank 未生效即报缺口并退出 1；
  `--check-receipts` 时才与 `evidence/receipts/` 对照（历史版本没回执是既成事实，默认不刷屏）；
- `yank-recipe --package X --version V`：打印精确三步操作 + 事后验证命令 + 为什么不能脚本。

**记一条容易误解的规范细节**：yank **拦不住精确 pin**（PEP 592 允许 `==` / `===` 仍装）。
它的收益是「新装不误选」与「索引里留理由」；真正拦自己人的是消费者侧 `!=1.31.0`。

依据：PEP 592（直读）、PyPI API 文档（端点清单无写操作）、warehouse issue #12708 / PR #16912、
packaging-problems #633（CSRF 实测）。取舍记 `docs/设计决策.md` #11。

332 测试通过（+7）；四仓 `run` 全 pass。
## 1.31.11 — 2026-11-29

### 修 1.31.10 在 CI 判红：源码注释里的盘符示例（判据没错，写法错了）

1.31.10 的 `__main__.py` 文档字符串里写了「cd 到某块盘」的示例。本机有那块盘，
g01 判「父目录是否存在」→ 绿；CI runner 上没有 → 死根 → `TestNoFalsePositives` 判红。
判据没有问题，是**本仓源码不该出现盘符字面量**：那是示例，不是引用。

- 示例改成 `<发布区根目录>` 占位，教训写在紧邻的注释里；
- 新增 `TestPortableSource`：`govrule/`、`scripts/`、`rules/` 里不许出现盘符字面量，
  **不管它在本机存不存在**。g01 判存在性，天生在作者机上全绿；这条判**形状**，才拦得住这类改动。
  注释行不算（g01 也跳过 `#` 行）：注释里写历史路径是记账，不是可执行引用。

324 测试通过（+1）。

## 1.31.10 — 2026-11-29

### 回执改成 in-toto Statement v1（R15）：标准面给工具，业务面给自己

回执是这条链上唯一「要给第三方看」的产物，却一直是自定格式：别人要读先读我们的文档，
SLSA / in-toto 的工具链一个也用不上。现在外层就是 Statement v1：

```json
{"schema": "govrule/receipt/v3",
 "_type": "https://in-toto.io/Statement/v1",
 "subject": [{"name": "govrule-1.31.10-py3-none-any.whl",
              "digest": {"sha256": "..."}}],
 "predicateType": "https://govrule.dev/attestation/receipt/v3",
 "predicate": {"receipt_id": "...", "package": "...", "version": "...",
               "artifacts": [...], "links": {...}, "delivery": {...},
               "verification": [...], "actor": {...}}}
```

- `subject` 只放 `name` + `digest.sha256`：规范限定「按 digest 匹配，与内容类型无关」，
  字节数这类私货留在 `predicate.artifacts`，不拿它去为难严格校验的实现；
- 读侧五个助手（`body/artifacts/package_version/links/receipt_id`）同时认 v2 与 v3——
  目录里已有的回执是既成事实，不该因为升级就失忆；写侧只写 v3；
- **签名位置跟着走**：`actor` 在 `predicate` 里，`identity.sign/verify` 按同一层取字段。
  这一处最容易漏：一处在顶层找 actor、另一处在 predicate 里签，结果是「签了但永远验不过」。

换格式时暴露并修掉两个**既有** bug（与本次改动无关，是这条路走一遍才踩到的）：

- `receipt.write` 直接下标 `receipt['receipt_id']` → 格式一变就 KeyError；
- `receipt list` 把 `evidence/receipts/` 里所有 JSON 当回执，而该目录还躺着时间戳记录
  （`<sha256>.json`，字段是 tsa/serial/imprint）→ 早已会 TypeError。现在按 schema 认回执。

依据：in-toto Attestation Framework `spec/v1/statement.md`（2026-11-29 直读）。
设计取舍与代价记在 `docs/设计决策.md` #10。

323 测试通过（+6）；四仓 `run` 全 pass。

## 1.31.9 — 2026-11-29

### 一处「能表达」一处「能用」：生成物整份豁免（R3）+ 父目录调用不再被遮蔽（R6）

**R3 `generated()`：DSL 终于能表达「整份文件豁免」。**
参照实现（allin-governance g01）一直有 `is_generated()`：文件头含生成标记就整份不判。
DSL 表达不出来，agent 只能在 `.govrule.yml` 里按路径排除 `facts/kb*.json`——
能用，但每个仓都得手写，而且是「按路径猜」，不是「按声明判」。

- `Item.generated`：抽取时按文件算一次（头 2048 字符、小写包含标记）；标记集合与参照
  `GENERATED_MARKERS` **逐字相同**（差一个词，shadow 就会把标记差异记成判定差异）；
- `generated()` 是**谓词**不是抽取器：它答的是「这份文件归谁维护」，与 `line` 无关；
- g01 把 `exempt generated when generated()` 放在豁免列表首位（整份结论优先于逐行分类）；
- 效果：agent 删掉 `.govrule.yml` 后 g01 仍 pass，并如实报 `exempted [generated=8]`
  ——豁免可见，不是「悄悄少了 8 条」；
- conformance 增 `generated-exempt`（18 例）；单测 3 条，含「少一行标记就必须红」的对照组
  和「标记在头 2048 字符之外不算」。

**R6 从父目录 `python -m govrule` 不再被同名目录遮蔽。**
`cd repos && python -m govrule` 报 `ImportError: cannot import name 'EXTRACTORS'
from 'govrule.facts' (unknown location)`。根因两层：仓根目录（不是包）被当成命名空间包，
而命名空间包的 `__path__` 是所有同名目录的合集，`govrule.facts` 于是先命中仓根里的
`facts/` **数据目录**。报错指向一个「看起来存在」的模块，比「找不到」更难查。

- `__main__.py` 检测到遮蔽后把 `__path__` 收窄到真包并执行真包 `__init__`——
  不是给一句「请 cd 到仓根」，而是让它直接能用；
- 回归测试跑的就是那条命令，cwd 取仓根的父目录（CI 的 checkout 布局下同样成立）。

**顺带修掉一条与机器相关的自测误报（不是本次改动引入，是换机后暴露的）。**

`selftest` 的 g20 两条 valid 用例把发布区写成作者机器的 `<REPOS_ROOT>`，

换台机器就没有这个目录，ownership 半边必然误报 `F-SELF-OWNERSHIP`——用例本身在判「跑测的机器」。

新增 `${TMPROOT}` 占位符（临时仓自己的绝对路径，只在建临时仓时展开），三条用例改用它。



317 测试通过（+4）；conformance 18 例；selftest 56 例**失败 0**（原 2）；四仓 `run` 全 pass。

## 1.31.8 — 2026-11-29

### 状态锁修两处真 bug（Windows EACCES + 陈旧锁接管不可能成功）

CI 日志把「偶发」变成确定：并发时约 1/4 概率
`PermissionError: [Errno 13] ... rollout.yml.lock`。根因是 Windows 上
`os.open(O_CREAT|O_EXCL)` 撞到已存在文件抛 **EACCES** 而不是 `FileExistsError`。

- `_try_create()`：EEXIST / EACCES 都按「有人持锁」回到等待，其它 errno 继续抛；
- 陈旧锁接管：原实现 `os.open(...)` 丢了返回值（`os.write(None, ...)` 必炸），
  而且**陈旧文件还在就永远建不出来**——改为先 `unlink` 再抢建；
- 新增 `test_stale_lock_is_taken_over`（造 1 小时前的锁，要求接管成功且释放）。

313 测试通过（+1）。

## 1.31.7 — 2026-11-29

### probe 分「发现 / 阻断」两层，g03b 进入对照表

初版只比退出码，把「两边都看见、都不拦」误判成「都没看见」：g03b 是 `severity warn`，
门禁警告不阻断，退出码 0。差分必须分两层。

- govrule 侧按 `Diagnostic.severity` 判阻断（warn 规则不算阻断）；
- 门禁侧读 `--quiet` 汇总里的 `warned N`（WARN 明细被 quiet 吞掉，只认 WARN 行会反判）；
- 结果分 `detect-miss / detect-extra / block-mismatch` 三类，不再混成一个「不一致」；
- g03b 进对照表：19 例可比、19 例一致（其中 base64 两条**两边都只告警**）。

配套：`allin-governance 2.5.19` 给 g03 补上 base64 面（warn 通道），参照实现不再缺这条。

## 1.31.6 — 2026-11-29

### `probe`：用 Python 门禁当第二实现，差分校验声明式规则

规则是重写，参照实现是 allin 的 20 道 Python 门禁。两边各自有自测，但「同一份夹具喂给
两个实现」此前没人做——规则漂移时两边都可能绿，因为它们各测各的样例。

- `govrule probe --cases selftest/cases.yml`：用例夹具原样落盘、`git init` 后交给门禁，
  比较红绿；落盘逻辑共用 `selftest.materialize`，不复制第二份（否则会出现「夹具悄悄不同」的假分歧）；
- 只列**真有对照**的规则（g01 / g03 / g05 / g19.command-targets，17 例，全部一致）；
  其余如实标「无对照」并给理由：`g03b` 是 govrule 独有、`g19.links-resolve` 门禁只判
  带顶层前缀的 path-ref、`g08` 要读 git 提交历史而夹具是无历史临时仓；
- 默认只报告，`--strict` 才把分歧当失败——夹具按 govrule 语义写，先看清再改，不为绿而放宽。

首次跑抓到一个**环境级**问题：g03 的「机器本地明文源」会把夹具的父目录（`%TEMP%`）
当工作区浅扫，报出 213 条与夹具无关的命中。`allin-governance 2.5.18` 已加
`--no-machine-plaintext`（只判 root，tracked 面照判），探针按模块声明该参数。

## 1.31.5 — 2026-11-29

### 回执拒绝失败证据 + 可选 RFC3161 时间戳

- `receipt record` 默认拒绝「验证命令非 0」的回执（上传后索引未刷新时踩到过，
  失败证据被当成交付凭证、订单照样 delivered）；确需留档加 `--allow-verify-fail`；
- `receipt record --tsa <url>`：写入后向 TSA 申请 RFC3161 时间戳，旁路存 `<sha256>.tsr`，
  不改回执本体；申请失败只告警，不让网络抖动变成交付失败；
- CLI 之前没转发 `--allow-verify-fail` / `--tsa`，一并补上（参数表与转发白名单两处）。

实测：DigiCert TSA 时间戳 `chain_verified=True`；
`consume-verify` 六项全过（download/digest/install/version/signature/timestamp）→ pass。
312 单测通过。

## 1.31.4 — 2026-11-29

### `run --order-id` 不带 `--record-dir` 会出声

首次真正把发布链跑通时踩到：`run --order-id ...` 照收，但没有 `--record-dir` 就不写
run record，`run-list` 查不到、订单永远停在 draft，只能靠人事后对账发现。

- 现在：带订单号却没给记录目录 ⇒ stderr 告警「本次执行不会被留痕」；
- 退出码不变（判据本身没失败），不把流程问题伪装成判据失败；
- 实测：`order 20261129-012818-6c27` 走完 approve→start→submit→verify_pass→deliver，
  `agent status` 显示 delivered、gaps 为空。

## 1.31.3 — 2026-11-29

### `controlled_by` 按角色判：agent 自己由用户控制

旧判据要求所有契约 `controlled_by=agent`，于是 **agent 自己的契约被判红**——它写的
`controlled_by: 用户` 才是事实（总入口不能被自己控制）。

- `repo == agent` ⇒ 期望 `用户`；其余 ⇒ 期望 `agent`；
- 四仓复判：allin / allin-governance / govrule / agent **全部 pass**（agent 此前 1 条阻断）；
- 自测 +2 例（self-user 通过 / self-self-control 判红），56 例。

### 顺带记录：`kb` 产物的生成物标记位置
`_note` 原先排在 JSON 末尾，而 g01 的生成物判据只扫**前 2048 字符**（含 `do not edit` 才豁免）
⇒ 索引一旦超过 2 KB，标记等于没写。已把 `_note` 提到首位。

## 1.31.2 — 2026-11-29

### 契约判据改为「边界自洽」，不再逐字匹配固定短语

旧版要求每份 `agent.contract.yml` 的 `forbids` 逐字包含「会话总控 / 判据 DSL / 运行时事实状态」。
在单消费者体系里这是错的：各仓禁止面本就不同，而 `allin` **就是**运行时事实的持有者，
要求它声明「我不持有运行时事实」等于把边界写反。实测 allin 与 allin-governance 双双判红，
而两份契约本身没有矛盾。

新判据只问三件事：字段齐全、`controlled_by=agent`、**`owns` 与 `forbids` 非空且不相交**。
措辞归各仓，解释权单点在本仓。

- 三仓复判：allin / allin-governance / govrule 全部 pass（此前 2/3 红）；
- 新增 3 条自测用例（自洽 / 重叠 / 禁止面为空），覆盖缺口 5 → 4；
- 自测 54 例（invalid 31 / valid 23），312 单测不变。

## 1.31.1 —— 2026-11-29

### 撤回 1.31.0 的跨机月账合并（违反归属铁律）
1.31.0 加了 `--source host=path` 可重复与 `merge()`，把三机月账并成一份。
这是错的：allin `机器分区索引.md` §「月账与交接的归属」写明**各机只写自己那份（铁律 6）**，
三机事实源是归属结构，不是待合并的数据集。

- `merge()` 删除；
- `monthly draft` 只接受一个 `--source`，多源直接退出 2 并说明原因；
- 月账能力归 `allin-governance ledger`（公共核）；本仓的 `monthly` 降级为原型，
  不再扩展。

313 测试（多源测试已删）。

## 1.31.0 —— 2026-11-29

### `monthly draft` 支持多机：`--source host=path`（可重复）
三台机器各有 WorkBuddy 目录，月账在 allin 按 `<HOST>/月账/` 分机存放。

**合并规则：不跨机去重**——同一天两台机器做的是不同的事，去重只在同一 host 内按章节做。
`merge()` 输出每天 `hosts[]` 与带 `host` 前缀的章节；渲染时多机才加前缀，单机保持原样。

```bash
govrule monthly draft --month 2026-11   --source DESKTOP-8RSV60V=<HOME>/WorkBuddy   --source DESKTOP-KQABATS=D:/workbuddy   --ledger <本机月账> --out <草稿>
```

312 → 313 测试（同日两机并列）。

## 1.30.1 —— 2026-11-29

### 月账草稿对齐调研口径（REC-075）
1. **递归扫描**：`**/.workbuddy/memory/*.md`（原来只扫一层，漏深层会话）；排除 `MEMORY.md`；
2. **按章节去重**，不按文件：实测文件 md5 全唯一，按文件去重等于没做；同日同标题+同首点的章节才归并；
3. **`--ledger` 对照**：解析现有月账的 `## YYYY-MM-DD`，输出「已入账 N 天 / 有日报未入账 M 天」。
   实测本机 2026-11：已入账 7 天、**未入账 21 天**；
4. 统计文案改为「哈希引用」，不谎称提交数。

311 → 312 测试。

## 1.30.0 —— 2026-11-29

### `monthly draft`：从 WorkBuddy 日报生成月账草稿
`WorkBuddy/<会话>/.workbuddy/memory/YYYY-MM-DD.md` 是三台机器都有的日报习惯，但一直没有月账。

```
govrule monthly draft --month 2026-11 --out <path>
```

- 扫描 `*/.workbuddy/memory/*.md`，按文件名日期过滤月份；
- **同日多会话按内容哈希去重**（实测 11 月 76 条、0 重复）；
- 仓库用「盘符:/repos/名称」或反斜杠写法都能识别；哈希只认反引号包裹且含数字+字母的；
- 输出「涉及仓库 / 逐日要点 / 待补」，每条保留来源会话路径。

**只出草稿**：allin 的月账是事实源，晋升要人审；本命令不改任何仓。

实测 2026-11：28 天 / 76 条 / 8 个仓库 / 308 个哈希引用（每日展示前 6）。

310 → 311 测试。

## 1.29.1 —— 2026-11-29

### 两个计数错误
1. `receipt list` 把 `.consume.json` 旁路文件也当成回执（实测 6 张，实际 4 张）；
2. `kb search` 的「还有 N 条未列」按输出行数算，而不是已列条数。

另：`govrule/agent.contract.yml` 的 `owns` 与 `forbids` 同时出现「判据 DSL」，自相矛盾；
已改为 `forbids: 判据的执行实现/运行时事实状态`，DSL 归本仓、解释权单点。

310 测试。

## 1.29.0 —— 2026-11-29

### kb 支持跨仓：`--walk` 与 `--index`
总入口要把四仓文档收成一个「大脑」，但 allin 的 INDEX 是**分类表**（规范/事实源/记录/…），
不是逐篇条目，按 REC 行解析只能得到 0 条。

- `kb build --walk`：没有逐篇索引的仓，直接遍历 `docs/**/*.md` + 顶层 `*.md`，
  标题取 H1、摘要取首个非标题段落、日期取 mtime；
- `kb search --index <file>`：从外部聚合索引检索，供 agent 总入口使用；
- 遍历上限从 600 提到 2000（allin 实际 732 篇，之前的 600 是静默截断）。

govrule 只提供**单仓**索引能力；跨仓合并与检索入口归 agent——入口只编排，不解释文档。

310 测试。

## 1.28.0 —— 2026-11-29

### kb 修四条实测缺陷（REC-073）
1. **status 是硬编码的**：schema 有 `status/superseded_by`，数据永远是 `active/""`——
   加 `docs/kb-status.json` 覆盖层（人工判断，不派生），过期条目默认不可见；
2. **打分无 IDF**：`count(term)` 让「规则」这类常见词压过稀有词。改 BM25（k1=1.2, b=0.75）
   + 字段权重（标题 3/摘要 2/id 2/路径 1）；
3. **同分按日期升序**：最旧优先，与「新结论优先」相反。改两段排序（先日期降序，再稳定按分）；
4. **分词把英文切碎**：英文整词 + 中文 2-gram，`keyCompromise` 不再搜不到。

另补登 5 篇漏索引文档（RFC3161、信任根分发、定期复验、密钥双签、到期监控）——
此前 g15 只给 warn，索引不全却判绿。

308 → 310 测试。

## 1.27.0 —— 2026-11-29

### `kb`：给 agent 用的知识库（先做索引与检索，不搬原文）
70+ 篇调研/决策只对人可读，agent 每次靠人贴上下文。新增：

```
govrule kb build                 # docs/INDEX.md + 手册 → facts/kb.json（71 条）
govrule kb search --query "轮换 吊销" --budget 900
govrule kb list
```

字段：`id / title（取 H1）/ path / date / summary / kind（research/decision/policy/runbook）/
status / superseded_by / tags`。

三条纪律：
1. **派生而非另写**：条目来自 INDEX 与文档本身，不维护第二份事实；
2. **过期可判定**：`status=superseded` 默认过滤，`--include-deprecated` 才显示；
3. **检索给证据**：每条命中带路径与摘要，agent 可回读原文，不靠摘要下结论。

检索用关键词打分（个人规模几百条，BM25/embedding 的收益不抵成本），带 `--budget` 截断。

306 → 308 测试。

## 1.26.0 —— 2026-11-29

### 弃用起点 + agent 例行盘点
- 信任条目支持 `purpose_deprecated_at`，`audit-legacy` 输出 `deprecated_at`
  （此前只能靠 `grace_until` 反推弃用起点）；
- `agent audit --legacy`：委派 govrule 盘点并打印
  「几把 legacy / 被多少条用过 / 剩几天 / 到期后还在用几条」；退出码沿用 govrule 的 0/1/3。

实测：`LEGACY 1 把（到期后仍在用 0）`，`847a…` 用 5/8 条、剩 122 天。

306 测试（govrule）；agent 侧为手工实测。

## 1.25.0 —— 2026-11-29

### legacy 判据补分母与期限（REC-071）
`audit-legacy` 此前只报「终身用了几次」——没分母、没窗口、没期限，等于不可判。

- 新增 `records_scanned`（分母）、`records_after_effective`（到期后仍在用）、
  `last_used_at`、`used_by`（前 5 条）、`no_deadline`；
- 退出码分三档：**1 = 到期后仍在用**（阻断）、**3 = 已到期但无到期后使用/无期限**、
  0 = 未到期或无 legacy；`--strict` 把「无期限」也算 3；
- `verify` 在宽限期过后对「无用途旧钥」**硬失败**：`E_PURPOSE_UNDECLARED`。

本仓实测：`records_scanned=8`、`after_effective=0`、剩 122 天 → 退出码 0。
「观测到的 0」现在有分母支撑，不再是一句空话。

304 → 306 测试。

## 1.24.0 —— 2026-11-29

### legacy 钥盘点：还剩几把、被用几次、几天到期
`identity audit-legacy --trust <登记表>`：

- 列出所有**无 `purpose`** 的条目，统计被多少 run/receipt 用过（按 `signature.key_fingerprint`）；
- 读 `purpose_grace_until` 算剩余天数；已过期 → 退出码 1；
- 输出 `legacy / overdue / in_use` 三个汇总数。

实测本仓：1 把 legacy 钥（`847a…`），被 6 条记录用过，`grace_until=2027-03-31`，剩 122 天。

为什么要它：调研说「弃用指标长期为 0 才敢删」，但 **0 必须是观测到的 0**——
没查过的 0 什么都证明不了。

302 → 304 测试。

## 1.23.0 —— 2026-11-28

### 写侧用途校验：不能只靠读侧
REC-070 指出：`sign()` 完全不读 `purpose`，用回执钥签 run 照样成功，唯一拦截在读侧，
而 `verify --expect-purpose` 默认不查。

- `sign()` 现在按记录类型判定（有 `receipt_id` → receipt-signing，有 `run_id` → record-signing），
  钥声明了不同用途 → `E_PURPOSE_MISMATCH` 当场拒绝；
- `verify --expect-purpose auto`：按记录类型推断，不用调用方每次手写；
- 旧钥（无 `purpose` 字段）不拦——它们本来就是 legacy，读侧仍标 `legacy key` 放行。

两个旧测试因此暴露并修正：它们用默认 `record-signing` 钥签回执——正是该拦的行为。

300 → 302 测试。

## 1.22.1 —— 2026-11-28

### 1.22.0 带红测试发布，补发
`1.22.0` 打包时有一个测试是红的：`TestRotationPurpose` 取「最后一条轮换记录」用的是
文件名排序，而文件名以旧指纹开头——两次轮换后顺序与时间无关，恰好取错。
功能本身没问题（`rotate --purpose` 正确写入），是**测试断言方法错**，已改为按 `effective_at` 取最后。

纪律问题：**红测试不该进发布**。这个版本补发，并把「发布前必须 `pytest -q` 全绿」再强调一次。

300 测试全绿。

## 1.22.0 —— 2026-11-28

### 按记录类型强制用途（旧钥标 legacy 放行）
- `identity verify --expect-purpose record-signing|receipt-signing`：
  钥声明了用途且不符 → `E_PURPOSE_MISMATCH`；
- `receipt verify` 自动要求 `receipt-signing`；
- **旧钥无 `purpose` 字段**：放行但明确返回
  `ok（legacy key：未声明 purpose，按 receipt-signing 放行）`——不假装它有用途，
  也不因为历史遗留把整条链判死。

这是「不强制分钥、但让混用可见」的落地：新钥必须声明用途，旧钥带标记过渡。

298 → 300 测试。

## 1.21.0 —— 2026-11-28

### 用途锚点：首跳改用途也拦得住
REC-069 指出：`purpose` 只进了轮换记录，**`init` 与信任条目都没有**，首跳改用途拦不住。

- `identity init --init-purpose`：用途写进 `public.json`（锚点）；
- 轮换时旧条目补 `purpose`，新条目沿用；`rotate --purpose` 与锚点不符时，
  链校验报 `E_PURPOSE_CHANGED`；
- 终点条目用途与锚点不符也拒。

测试：init 记录用途、首跳改用途被拒（2 条）。296 → 298 测试。

## 1.20.0 —— 2026-11-28

### 用途随轮换继承：改 `purpose` 即拒
轮换记录新增 `purpose`（默认 `record-signing`，可选 `receipt-signing` / `timestamp`）。
链校验要求**全程一致**：中途把「记录签名钥」换成「回执签名钥」即报
`改了 purpose：... （用途不可随轮换变更）`——这是信任洗白的一种，靠链本身拦掉。

按用途分钥是建议不是强制：个人环境强制分钥会立刻退化成「到处贴同一条命令」，
但**至少让混用可被发现**（记录里写清楚它是什么钥）。

295 → 296 测试。

## 1.19.0 —— 2026-11-28

### 轮换链加固：截断、拼接、改名、倒签都拒（REC-068 八条）
1. **下一跳取自已签名记录**的 `new_fingerprint`，不取条目里的 `superseded_by`；
   两者不一致 → `E_CHAIN_STATUS_CONFLICT`；
2. **`prev_rotation_sha256` 真正校验**（此前只写不查）→ 拼接/回滚被拒；
3. **`revoked` 不再算合法终点**（此前被当成功终止）；
4. **状态截断检测**：条目标 `active` 但目录里仍有从它出发的轮换记录 → 冲突；
5. **条目 `public_key` 重算指纹**（`E_ENTRY_KEY_MISMATCH`）；
6. **`effective_at` 严格递增**，且 `rotate` 在同一秒连转时自动顺延 1 秒；
7. **`name` 全程一致**（防信任洗白）；
8. 环与超限错误带出**完整路径/跳数/停点**，不再只给一个指纹。

293 → 295 测试（截断链、改名重签）。

## 1.18.0 —— 2026-11-28

### 多跳轮换链：A→B→C 可验，防环限长
`verify_rotation_chain`：沿 `superseded_by` 逐跳核到 active 条目。

- 每跳都核：记录在信任根内、摘要一致、双签可验、指纹实算一致；
- **成环即拒**（`set` 记录已访问指纹）；
- **超过 8 跳即拒**（`max_hops`）；
- 一跳坏 = 整链不可信——信任不能靠“大部分跳是对的”。

`verify --check-chain` 改为调链校验（此前只核一跳）。291 → 293 测试。

## 1.17.0 —— 2026-11-28

### 轮换记录进信任根 + 可核链
此前 `superseded_by.rotation` 指向签名者仓里的相对路径——验证者手里根本没有那份文件，
所谓「可回溯」是空的。现在：

- `rotate` 把轮换记录**复制进信任根** `rotations/`，摘要按复制后的字节算；
- 新增 `identity verify --check-chain`：记录由 `superseded` 密钥签名时，
  核对轮换记录的双签、指纹（实算）、摘要，任一不符即判「轮换链不可信」；
- 篡改轮换记录（改 `effective_at`）会被摘要检查拦下。

289 → 291 测试。

## 1.16.0 —— 2026-11-28

### 轮换记录 v2：修掉 REC-067 指出的三处致命缺陷
1. **记录内嵌两把公钥**：原版只写指纹，验证者无法验 `sig_by_new`，双签是装饰；
   现在 `old_public_key/new_public_key` 都在记录里，落盘前自验两把签名，缺一即抛错；
2. **验签重算指纹**：原版只比条目里的 `fingerprint` 字段，
   `{fingerprint: 受害者, public_key: 攻击者}` 能过；现在用 `public_key` 实算，
   不符即拒（有伪造测试）；
3. **新钥带 `valid_from`**：否则新钥能把 `signed_at` 倒签到轮换前；旧钥 `retired_at`
   仍作上界，两侧时间窗夹紧。

另：旧私钥**默认销毁**（`--keep-old-key` 才归档）——验历史只需旧公钥，留私钥只是留下滥用面；
`superseded_by` 改为 `{fingerprint, rotation, rotation_sha256}`，可回溯到具体轮换记录。

287 → 289 测试（记录自验、伪造条目、保留旧钥三例）。

## 1.15.0 —— 2026-11-28

### 密钥轮换：双签记录，旧钥归档
`identity rotate --dir <id目录> [--trust <登记表>]`：

- 新钥接管 `ed25519.key`，旧私钥移到 `rotations/<旧指纹>.key.pem`（**不删除**，删了历史永久验不了）；
- 生成 `rotations/<旧>-><新>.json`，**新旧各签一次**（TUF root rotation 同款要求）；
- 信任表：旧条目标 `status=superseded` + `superseded_by` + `retired_at`，
  **不标 revoked**——轮换不是泄露；
- 若登记表里没有旧公钥，先补写（否则轮换即断历史）。

实测：旧记录在轮换后仍验签通过，旧条目正确标记为 superseded。

286 → 287 测试。

## 1.14.0 —— 2026-11-28

### consume-verify 改三态：skipped 不算通过
调研指出：回执有签名但没给 `--trust`、或声明了 TSA 但没给 `--token` 时，
旧实现是**静默跳过**，`all(ok)` 仍可能为真——等于把「没验」报成「验过」。

现在每步 `status ∈ {pass, fail, skipped}`：
- 有 `fail` → `fail`，exit 1；
- 无 fail 但有 skipped → `incomplete`，**exit 2**；
- 全 pass → `pass`，exit 0。

实测：完整六步 pass；缺 `--trust` 或 `--cafile` 分别得到 SKIP / FAIL，不会再伪装成通过。

### 顺序规则：先签、后取时间戳
`b7a4e8` 重签后旧 token 立即失效（imprint 对不上）——这是**正确行为**，
也说明时间戳必须在记录最终定稿之后取。已按 签→时间戳→升级 重跑，
`attested_time = Nov 28 15:14:51 2026 GMT`，六步全 pass。

284 测试（三态改造未新增用例，原有断言兼容）。

## 1.13.1 —— 2026-11-28

### 同一个 bug 犯了第三次：consume-verify 仍在改写已签名回执
1.13.0 里「改成旁路」的替换**没有生效**（源码还留着 `data["verification"].append(...)` + 写回文件），
于是又一条回执的签名被写坏。已改净，并加了**字节级回归测试**：
`consume_verify` 前后回执 sha256 必须相同，且必须生成 `.consume.json`。

前两次（`7d007d`、`b7a4e8`）都是同一个原因。教训：**改「写回」这类副作用，要用字节哈希断言，
不能只看“我改了代码”**。`b7a4e8` 已清理重签，验签通过。

283 → 284 测试。

## 1.13.0 —— 2026-11-28

### 消费侧也看时间证明
`receipt consume-verify` 新增 `--token` / `--cafile`：

- 给了 token 但没给 cafile → **直接失败**（只比 imprint 等于没验链）；
- 给了两者 → 用根证书 + token 内抽链、按 genTime 验，结果作为 `timestamp` 步骤计入总判定。

实测 1.4.0 回执：download / digest / install / version / signature / timestamp **六步全 OK**，
attested_time = `Nov 28 14:47:51 2026 GMT`，chain_verified = true。

282 → 283 测试（token 无 cafile 必须失败）。

## 1.12.0 —— 2026-11-28

### CA 锚要能被复审，不然会冻结腐烂
REC-063 指出：certifi 只读快照、Python ssl 找不到证书也不报错、Debian 只做合并——
**信任材料不会自己更新**，个人仓更不会。

- `agent/trust/ca/index.json`：每份锚记 `sha256 / subject / issuer / self_signed / source /
  fetched_at / review_due / status`；换根=新增文件，不覆盖；
- `identity promote --ca-index`：锚未登记、非 active、`review_due` 过期 → **拒绝升级**，
  错误信息直说原因；证据里写 `anchor_review_due` 与 `schema=govrule/trust/tsa-record/v1`；
- 实测两份锚：root `self_signed=true`，TSA 链 `self_signed=false`（交叉签名，正是
  `-partial_chain` 的原因），review_due 均 2027-05-27。

279 → 282 测试（未登记 / 过期 / 正常三例）。

## 1.11.0 —— 2026-11-28

### 信任升级按记录，不按密钥（改掉一个语义错误）
首版 `identity promote` 把 `time_assurance=tsa` 写在**密钥条目**上——等于说「这把钥匙以后
签的东西都有第三方时间证明」。错。一条 token 只证明**那一份记录**。

现在登记表按 `tsa_records[record_id]` 存证据；`verify` 只有当前记录命中且 `chain_verified`
才把 assurance 提到 tsa。同一把钥匙签的另一份记录不受影响。

### 中间证书自动抽取
`timestamp verify` 没给 `--chain` 时，从 TSR 里抽 TSA 证书链（`-cert` 请求时 TSA 会放进来）。
验证者只需 root + token。

实测：DigiCert root + `1.2.0` 回执 token → `Verification: OK`，升级后登记表
`tsa_records.[20261128T142631Z-b7a4e8].attested_time = Nov 28 14:47:51 2026 GMT`。

277 → 278 测试。

## 1.10.0 —— 2026-11-28

### 时间戳按「签名当时」验，而不是按今天（REC-062 实测）
调研实测：`openssl ts -verify` 默认用当前时间验 TSA 证书链——证书一过期，归档 token 全部失败。
四条修正：

1. **`--attime auto`**：默认取 token 的 genTime 判链，问的是「当时 TSA 证书是否有效」；
2. **`--chain` + `-partial_chain`**：DigiCert 公布的 root 是交叉签名证书，不加就报
   `unable to get issuer certificate`；
3. **改用 `-in <TSR> -data <file>`**：`-token_in` 对本仓保存的格式报 `Field=type, Type=PKCS7`；
4. **内容寻址存储**：`evidence/timestamps/<sha256>.{tsr,tsq,json}`，meta 增加 `record_id`。

实测：1.2.0 回执 + DigiCert root + chain，`--attime genTime` → `Verification: OK`。

### 吊销语义补一条
登记表标 `time_assurance=tsa` 且 `genTime < revoked_at` 时，`keyCompromise` 的旧签名放行
（调用方须先验过 token 链）。此前即使 tsa 也一律拒绝，字段升级后行为不变——这是 bug。

276 → 277 测试。

## 1.9.0 —— 2026-11-28

### RFC 3161 时间戳：把自报时间升级为第三方见证
`govrule timestamp request|verify`：

```
timestamp request --file <receipt|run>.json [--tsa http://timestamp.digicert.com]
timestamp verify  --file <same> --token <tsr> [--cafile <ca.pem>]
```

- 用 `openssl ts -query` 生成 TSQ，POST 给 TSA，保存 `.tsq/.tsr/.json`；
- 解析 `openssl ts -reply -text` 的 Status / Time stamp / Message data，**比对 imprint 与文件 sha256**；
- 时间戳是**旁路文件**，绝不写回已签名记录（改写即破坏签名）；
- 默认只证「TSA 在 T 时刻见过这串哈希」；要证书链验证请传 `--cafile`；
- TSA 不可达**不阻塞**：返回失败原因，调用方保持 `self_reported`。

实测：DigiCert 与 Sectigo 均 Granted；对 1.2.0 回执取时间戳，imprint 与本地 sha256 一致。

274 → 276 测试（解析与 mismatch，离线可跑）。

## 1.8.0 —— 2026-11-28

### 吊销语义与时间解析（REC-061 指出的两个硬 bug）
1. **字符串比较时间**：`2026-11-28T22:00:00+08:00` 与 `2026-11-28T14:00:00Z` 是同一时刻，
   字符串比较会判错。现在一律 `fromisoformat` → UTC 比较；只有日期时按 UTC 解释，
   不用本机时区。
2. **只写 `status: revoked` 仍会通过**：现在读 `revocation.reason`：
   - `keyCompromise` → **回溯**：无第三方时间证明（`time_assurance=tsa/transparency_log`）一律拒绝；
   - `superseded` / `cessationOfOperation` → **前向**：`at < revoked_at` 仍有效。

### 时间保证必须显式
`signature.time_assurance = "self_reported"`：没有 TSA/透明日志时，签名时间只能防「事后改记录」，
不能防「签名者一开始就写错」。这一点写进字段，不再靠注释。

### 回执验签带上时间
`receipt verify` 现在把 `signature.signed_at` 传给 `identity.verify(... at=)`——
此前密钥轮换/吊销后旧回执仍会放行。`consume-verify` 增加可选 `--trust` 一并验签。

271 → 274 测试。

## 1.7.0 —— 2026-11-28

### `verify --at`：按时间点判密钥有效性
登记表条目可带 `valid_from` / `valid_to` / `retired_at`；`identity verify --at <time>`
（缺省用记录里的 `signature.signed_at`）落在窗外即拒绝。

诚实边界：没有可信时间戳时 `signed_at` 是签名者自报的——
它防「事后改记录」，不防「签名者一开始就把时间写错」。这点写进代码注释，不假装是 TSA。

### 修掉一处旧污染
`7d007d` 回执在 1.3.0 之前被旧代码追加过 consume 记录，1.4.0 前又跑过一次，
导致签名与实际内容不符。已清为发布阶段 2 条并重签（带 signed_at），audit 通过。

270 → 271 测试。

## 1.6.0 —— 2026-11-28

### 信任根可以交给验证者：`--trust` 支持目录
`identity verify` / `receipt verify` 的 `--trust` 现在既接受单个 JSON，也接受登记表目录
（一个指纹一个文件，按 `signature.key_fingerprint` 匹配）。登记表落在 `agent/trust/keys/`——
契约层持有「谁被信任」，签名者仓里的 public.json 只用于自证。

### 回执必须指向真实订单
`receipt record --order-id` 会核对该订单文件是否存在；新增 `--require-order` 要求必填。
实测 3 张历史回执里 2 张 join 不上（一张空、一张指向不存在的 WO），
这就是「手填链接必然漂移」的证据——现在录错直接拒绝。

267 → 270 测试。

## 1.5.0 —— 2026-11-28

### `run-list`：入口层需要的稳定投影
`govrule run-list [--json]`：run_id / order_id / verdict / actor / verified。
只给入口层要的字段，不外泄整条记录。读侧兼容 v1 字符串 actor 与 v2 对象 actor。

### 签名时间
`signature.signed_at`：轮换或吊销后判「当时是否有效」要用它。
（TUF 双签轮换与 Sigstore「valid at time of signing」的共同要求；
真正的时间点验证待信任根登记表落地后实现。）

267 测试。

## 1.4.0 —— 2026-11-28

### 交付进入流水：链条闭合
`flow build` 现在也扫 `evidence/receipts/`，把每张回执的制品转成 `deliver` 事件
（`receipt_id` + 制品路径 + sha256），`--receipts-dir` 可指定目录。

至此链条上的五类对象都能在**同一份流水**里查到：
consume（run 读了什么）→ produce（run 产出了什么）→ report（报工单）→ deliver（交付了什么）。

`order list` / `receipt list` 增加 `--json`，供 agent 总入口消费。

另：`evidence/flows.jsonl` 存在 v1 时代的事件（无 `event_id`），新增事件无法去重 → 重复。
流水本就声明「可重算」，已按 runs+receipts 整体重建（9 条，0 重复）。

266 测试。

## 1.3.0 —— 2026-11-28

### 交付门禁：没有回执不许 delivered
`order move --event deliver` 现在必须带 `--receipt`（id 或路径）：

- 缺回执 → 拒绝，状态停在 verified，错误信息明说「不能口头声明已交付」；
- 回执不存在 / 不是回执文件 → 拒绝；
- 通过后把 `receipt_id / package / version` 记进订单的 `receipts[]` 与 history，
  **交付事实可反查**。

### 消费侧复验：不信发布者，自己重下
`receipt consume-verify`：`pip download` 重取 → 重算 sha256 → `--require-hashes` 装进临时 venv →
`-I -m govrule --version` 核对版本。

调研复核后又改了三处（都成立）：

- **缺制品仍判 OK**：`bool(matched)` 让「只下到 wheel」蒙混过关。现在 wheel 与 sdist 各下一次，
  声明几个就必须验到几个，缺一个即失败；
- **装包二次联网**：`pip install --index-url` 等于「验完再取一份」。改 `--no-index --find-links`，
  只装刚验过的字节；
- **改写已签名回执**：追加 verification 会直接破坏签名。改写成旁路 `<receipt>.consume.json`。

另外交付门禁补了 `links.order_id` 绑定：回执不指向本订单 → 拒绝，防止拿别人的凭证过关。

首轮实测踩到并修掉的三个坑：
1. 本机 pip 配了镜像，镜像滞后被误读成「包不存在」→ 复验一律显式 `--index-url https://pypi.org/simple`；
2. `-m govrule` 在源码树 cwd 下会命中本地包，**版本核对假通过** → 加 `-I` 且 cwd 切到临时目录；
3. requirements 里 `--hash` 用缩进换行会被 pip 当成独立需求行 → 同一行内联；
   另 `--require-hashes` 要求传递依赖也有哈希，回执只覆盖本项目制品 → `--no-deps`，边界写进注释。

`pip download` 默认只取 wheel：未下载的 sdist 记 `not_downloaded`，不冒充「摘要不符」。

263 → 265 测试。

## 1.2.0 —— 2026-11-28

### 回执 v2：把「自说自话」的三处补上
REC-058 读码后指出：回执已存在，但缺**索引观测**、缺**阶段**、`actor.verified=true` 却 `id=unknown`。

- **delivery.observed**：录制时 GET 索引 JSON，把 `filename → sha256` 与本地制品比对。
  对不上 → `digest_mismatch`；索引上没有 → `not_on_index`。这是回执里唯一不由发布者填写的一段；
- **verification 改为数组**，每条带 `phase`（publish/consume）、`verifier`（local/index）、`target`；
- **links**：`order_id / run_id / verdict`，为「order deliver 必须带回执」留位；
- **actor**：签名时把登记名补进 `id`（`unknown` + `verified=true` 是自相矛盾），并加 `identity_kind`；
- **`receipt verify` 无 `--trust` 直接失败**，不再 WARN 后继续——自带信任根只证自洽；
- 命令里的解释器绝对路径写成 `<python>`：跨机可读，也避免 g01 盘符判据。

实测 1.1.0 回执：索引 2 个文件摘要与本地一致；`<python> -m govrule --version` 输出 `govrule 1.1.0`。

263 测试。

## 1.1.0 —— 2026-11-28

### 交付回执：对象链最后一环
`govrule receipt record|list|verify`：

- **subject**：包名/版本 + 每个制品的字节数与 sha256（**从字节算，不接受手填**）；
- **delivery**：index（pypi/gitee）、url；
- **verification**：验证命令 + 实际输出首行 + 退出码（记录"实际跑了什么"，不是"已验证"四个字）；
- **actor**：签名后 `verified=true`，信任根仍由验证者提供（`--trust`）。

`receipt verify` 会拿本地制品**重算摘要**——回执能不能站住靠这个，不靠签字。
换掉制品字节 → `摘要不符`；找不到制品 → 明确报"无法复算"，不默认通过。

首次录制就遇到一次真实失败：验证命令用了 `.venv/Scripts/python.exe`，在 cmd.exe 下解析失败，
回执如实记 `ok:false` + 乱码输出——这正是要记实际输出的理由。

按版本纪律：新增能力 → MINOR（1.0.2 → 1.1.0）。263 测试。

## 1.0.2 —— 2026-11-28

### 1.0.1 + Alpha 自相矛盾
`pyproject.toml` 的 classifier 仍是 `Development Status :: 3 - Alpha`——版本说 1.0，
元数据说「早期」。PyPI 页面会继续挂 Alpha。改为 `5 - Production/Stable`。

按新纪律这是 PATCH（元数据修正，不改代码行为）。另：1.0.1 本应并入 1.0.0
（一次发布 = 一次对外承诺），已发就不再回收，记在版本策略的遗留项里。

## 1.0.1 —— 2026-11-28

### `govrule --version`
1.0.0 忘了给顶层加版本开关。补上，值从 `_version.py` 读，不在 CLI 里再写一遍。
按新纪律这是 PATCH：修遗漏，不加能力、不改稳定面。

## 1.0.0 —— 2026-11-28

### 版本号收敛：116 个 0.x 发布到此为止
用户指出「零点一百多点零太夸张」。核对 PyPI：govrule 共 **116 个发布，全在 0.x**。
SemVer 对 0.x 的定义是「initial development，anything MAY change at any time」——
把预发布号当日常版本用，等于永远宣称自己不可依赖。

从本版起：

- SemVer 2.0.0 正式生效：破坏兼容 → MAJOR，新能力 → MINOR，修复 → PATCH；
- **发版次数不再变成版本号**（一天三个补丁就是 1.0.1/1.0.2/1.0.3，不许拿 minor 当计数器）；
- 预发布用 PEP 440 后缀（`1.1.0rc1`），不再用 0.x 表达「还没稳定」；
- 版本号单一事实源：`govrule/_version.py`，pyproject 用 `dynamic = ["version"]` 读取
  （此前两处各写一份，发版漏同步过一次）。

稳定性承诺与「不承诺稳定」的清单见 `docs/版本策略.md`（规则 DSL、CLI、记录 schema 为稳定面；
`experimental` 规则与内部模块路径不承诺）。

### 为什么现在可以叫 1.0
261 测试、17 例 conformance、四仓在用、CLI/DSL/记录 schema 已有下游消费者。
不是因为「功能够了」，而是因为**承诺得起**：改稳定面就进 2.0。

## 0.102.0 —— 2026-11-28

### 调研实测出的三处缺陷，逐个修
REC-056 读了代码并实测，指出上一版三处问题——全成立。

1. **produce 产出的是报工单，不是制品**：`flow` 把 run record 自身当 produce，
   等于「报工产出的是报工单」。现拆为 `report`（run 自身）与 `produce`（`--produce` 显式声明的制品）；
2. **consume 只记声明、不记实际**：`--material` 是命令行声明的，漏传即静默少记且事后无法补。
   `Repo.read()` 现在记录真实读过的文件，run record 增加 `inputs.read[]`；
   flow 的 consume 优先用 `evidence_level=observed`（read），声明值才退回 `declared`；
3. **验签信任根在签名者手里**：`identity verify` 新增 `--trust`（验证者持有的公钥登记表），
   不传则用签名者目录并显式 WARN「只证明自洽，不证明可信」。换一套公钥验旧签名会因指纹不符被拒。

另：flow 事件加 `event_id`/`emitter`/`evidence_level`；同一 run 同一目标换 revision 时
新事件带 `invalidates` 指向旧事件（append-only，不改旧行）。

259 → 261 测试。

## 0.101.0 —— 2026-11-28

### 本地执行身份：actor.verified 不再恒为 false
`govrule identity init|show|verify` + `run --sign`：Ed25519 本地密钥（`cryptography`），
签名覆盖规范化后的整条记录（除 signature 自身）。

- 签名前先把 `actor.verified` 置为最终值再签——**首版顺序写反了，验签必失败**，已修；
- 改一个字节（例如把 verdict 从 pass 改成 fail）验签即失败，测试守着；
- 威胁模型写进模块注释：**能防事后篡改，不能防私钥泄露/签名者撒谎/时间戳伪造**。
  `verified=true` 只表示「由该公钥对应私钥签过」，不等于「这个人是谁」。

依赖新增 `cryptography>=41`（第二个非标准库依赖，代价记账）。

257 → 259 测试。

## 0.100.0 —— 2026-11-28

### 制品流水：引用事件，不是库存
对象链的最后一环补上。`govrule flow build` 从 run record 派生：

- **consume**：`run.inputs.materials[]` → (path, revision/digest) 的引用事件；
- **produce**：run record 自身作为产出物（run_id + 内容摘要 + verdict）。

三条纪律：
1. **append-only**：同一 `(run_id, kind, target, revision)` 只写一次，重跑 build 幂等；
2. **可重算**：流水是 run record 的派生，源头是 record——record 变了流水可重建；
3. **无数量**：不记 qty/结存/余额（知识被引用不减损），测试守着这条。

CLI：`govrule flow build|list --runs-dir --out`。

255 → 257 测试。

## 0.99.0 —— 2026-11-28

### 订单状态机：吃掉 zhuangtaiji，不自研
「发布区有状态机项目，有用就吃掉，只保留 PyPI」——照做：
`govrule order open|move|list` 直接依赖 **zhuangtaiji 1.1.1** 的配置驱动 FSM
（零第三方依赖、装配期 fail-loud 校验非法 target）。

状态表：draft →(approve)→ approved →(start)→ in_progress →(submit)→ submitted
→(verify_pass / verify_fail 退回)→ verified →(deliver)→ delivered →(close)→ closed；
reject / cancel 为旁路。

两条纪律：状态从 history 推出（不信任文件里的 state 字段）；非法迁移状态不变、exit 1。

依赖变化：`dependencies = ["zhuangtaiji>=1.1"]`——不再是零依赖，这是「吃掉」的代价。

## 0.98.0 —— 2026-11-28

### 修正 REC-054 的错误：文档不是物料库存，是物料**定义**
上一轮说「BOM/库存没有对应物」，用户纠正「知识库对应的就是工单/生产订单/物料」。
调研（REC-055）站在用户这边，而且指得更细：

- **material master = 定义记录，不是库存**（SAP：material master 是「views of material data」）；
  库存是 `MARD/MSKA` 另一套表；
- **文档 = material definition，修订 = material lot**（唯一可标识的一批，带 revision/digest）；
- **order ≠ run**（Runst 研究：production order 是「what should be produced」，
  production run 是「confirmation / 报工」）；
- 维护（digest 未变）走 **work_order**，修订（digest 变了）走 **production_order**。

### run record v2
`run --record-dir` 升级 `govrule/run-record/v2`：
- `order_id` / `parent_run_id`：一次 run 必须能回答「在执行哪张单、是否返工」；
- `actor` 从字符串变为 `{id, version, verified}`——**未验证就显式写 false**，不假装有身份；
- `inputs.materials[]`：物料路径 + 内容摘要（`--material` 可重复）；
- `outputs.status`：confirmed / incomplete。

252 → 253 测试。

## 0.97.0 —— 2026-11-28

### 执行记录（run record）：把「一次判定」变成第一类对象
ERP 视角调研的结论很直接：四仓里**没有任何东西回答「这次判定是谁、在什么输入上、
用哪版规则、得到了什么」**——`run` 打印完就没了，复盘只能靠人记得。

新增 `run --record-dir DIR`：每次判定写一条 `govrule/run-record/v1`：
- **who**：`actor`（显式 `GOVRULE_ACTOR` 或 unknown，不伪造身份）
- **inputs**：规则目录内容摘要（不是路径）、被检仓 git HEAD、规则条数
- **outputs**：verdict / exit / findings 计数 / 逐规则结论
- **when**：started_at / finished_at；**environment**：python/platform/hostname

原子写（临时文件 + replace）；`govrule/runs.py` 只负责写与列，不做数据库、不做轮转。

### 为什么不默认开
记录写进哪个仓是消费方的决定（写 `evidence/runs/` 还是 CI artifact），
默认落盘会让只读仓变脏。先把「能记」做出来，默认值等消费方定。

250 → 252 测试。

## 0.96.0 —— 2026-11-28

### agent 独立建仓（用户提案 + 调研指正），govrule 桥接半边落地
四仓分工：`agent` 总控/总入口 → `allin` 各机事实源 → `allin-governance` 能力层 → `govrule` 桥接（审批+交付）。

新增启用态判据 `agent.entrypoint`：各仓 `agent.contract.yml` 必须字段齐全、
`controlled_by=agent`、禁止面明确；无契约的仓 SKIP（不冒充受控）。
本仓自己的契约第一次就被自己的判据拦下（forbids 漏写「判据 DSL」）——补上后才绿。

### 调研的直接指正（REC-052）
1. **控制面独立 ≠ 必须独立建仓**：这是类比过度。成立条件是契约先冻结、依赖方向先修正、
   身份可验证。本轮先做契约 + CLI + 判据再建仓，顺序对；但**签名身份仍未做**；
2. 总入口最小形态 = 可版本化 CLI + 身份（`python -m agent entry`，不是单靠约定文件）；
3. 拆仓反模式：agent 仓若继续持有机器事实或判据，只是把污染搬家——manifest 的 forbids 明确排除；
4. g16 门禁**留在 allin**，不随 agent 迁走。

### 新仓进入发布区的真实连锁（已逐项修完）
allin 曾一次红了六处：硬编码 `<REPOS_ROOT>`（g01/g09）、未登记（g17）、仓数 78→79（g20）、
LICENSE/依赖清单（publish_area_gate / repo_hygiene）、facts.json.projects 投影缺条目。
全部修完才恢复 20/20——这就是「拉动三仓」的实际成本。

250 测试；conformance 17 例（新增 agent.entrypoint）。
## 0.95.0 —— 2026-11-28

### 三仓职责分工落地：审批半边（用户草案 + 调研验证）
`allin` 消费方提需求（`platform/requirements/scan.fixture.json` 是消费者写的字段假设），
`allin-governance 2.5.2` 解决需求（`scan --catalog`），本仓负责**审批与交付**。

新增启用态判据 `registry.observed`：观测态 `platform/registry/observed/*.json`
必须机器字段齐全、人工字段零混入、`_origin` 明确（scan / snapshot-restore）、≤7 天。
在 allin 上实测 9 条规则 0 阻断（观测目录空 → SKIP，不误报）。

### 调研订正（REC-051）
1. 消费方写 fixture 契约，provider 验证——不是靠口头约定，也不读对方工作树；
2. 未知项目默认 `observe|warn`（写候选 + 列人工），绝不伪造 launch 命令；
3. 审批与交付同仓的最低隔离：判决与发版已分命令，但**签名身份分离 / fail-closed 与 publish 流程隔离仍未做**——如实登记，不假装。

250 测试；conformance 16 例（新增 registry.observed 2 例）。
## 0.94.0 —— 2026-11-28

### 三仓联动：registry 整批丢失的恢复链
推演「把 platform 的 83 条项目条目全删了」后，与 allin 联动补上三块：

- **allin 快照升级**：`rows.human_values` 现在存**值** + source + captured_at。
  旧快照只存字段名清单，删除后 name/category/verify/note 无处恢复（K8s managedFields 同款纪律）；
- **allin 观测态恢复器**：`restore_observed_from_snapshot.mjs` 只写 `registry/observed/`，
  **永不写 `registry/projects/`**——本轮一度写了直接写人工目录的脚本，发现后删除：
  `--apply` 早就存在且写观测态，重造会把「观测」伪装成「已确认」；
- **govrule 快照判据**：`registry.snapshot`（experimental）检查每机都有 ≤7 天的扫描快照。

实测 allin：2 台机器没快照、SIWPAN 快照 15 天过期——**过期比没有更危险**：
旧快照在 11-13 的基线上与现行 registry 有 69/83 对不上号，认真恢复会把旧貌当现行。

### 调研订正（REC-039）
- 人属字段「只存字段名不存值」是反模式；正确形态是 值 + source + captured_at + 恢复时人工复核；
- 跨仓最小联动 = reusable workflow + artifact + digest，**不读对方工作树**；
  `govrule.yml` 已加 `workflow_call`，消费方可直接复用。
- 新鲜度：写侧 fail-closed、读侧 fail-open 打 STALE 标签；本判据当前 experimental（读侧），转正由 allin 决策。

250 测试；conformance 14 例（新增 registry.snapshot）。
## 0.93.0 —— 2026-11-28

### 「杜绝往公共月账写本机内容」：政策终于有了判据
政策在 2026-11-25 就写下了（机器分区索引.md「月账与交接的归属」）：
月账划归各机、共持月账冻结。**但它是纯散文**——没有任何判据执行它。
铁律 6 只管分区文件，月账的归属至今靠自觉。

自觉的实测结果（2026-11-28，`--include-experimental` 对 allin）：
- 各机月账里 **24 行他机签名**（SIWPAN 10 / 8RSV60V 9 / KQABATS 6）；
- 共持月账 `docs/记录/记忆/2026-11.md` 冻结后**仍有 6 次提交**，且含机器签名行。

### 新增判据（experimental，默认不跑；是否转正是 allin 的决策）
`ledger.ownership` + `ledger.frozen` 两条规则，共用断言 `ledger_ownership`：
- 各机月账出现**他机**签名 → F-LEDGER-CROSS（逐行）；
- 共持月账冻结日后有提交且仍含签名 → F-LEDGER-FROZEN（按文件，git log 判定）。

机器名单从**路径**推导（`机器/<机>/月账/`）——加一台新机器不用改判据；
代价：未建目录的机器不在检测集内（夹具里踩过，已留用例防回归）。

### 杜绝的三层（判据只是第一层）
1. **判据**（本轮）：越界可机检、可复算；
2. **让正确动作便宜**：留痕格式已是现成指针（§卷+节），补一个生成命令即可；
3. **激励**：显眼包行为的动机是被看见——交接卷的「按机索引」已把注意力分流到本机月账，
   判据把违规成本加上后，写错地方不再有任何收益。

## 0.92.0 —— 2026-11-28（接 0.91.0 的 REC-049 §5 待办前两项）

### 1. 并发写锁：两个 `rollout advance` 不再互相覆盖
`save_state` 的「临时文件 + os.replace」只保证单次写不撕裂；
「读-改-写」仍会被并发穿插——两个 advance 同时跑，后者会用旧状态把前者的升档覆盖掉（丢更新）。

新增 `state_lock`（O_CREAT|O_EXCL 锁文件，遗留锁 30s 接管）与 `update_state`（锁内读-改-写），
advance / enable_reverse / apply_guard 全部改走它。
测试：4 个进程并发 advance，档位必须沿 0→1→5→10→25 全部落盘（丢任何一次都不是 25）。

### 2. 真 CI 接线：rollout.yml 成为唯一事实源
- `.github/workflows/govrule.yml`：PR 跑单测 + `rollout validate`；夜间跑夹具影子 → 按观察喂 guard；
- 新增 `govrule rollout validate`（也是默认动作）：比例不在档位、direction 拼错，在放量前拦在 CI 里；
- 编排在 `tools/ci/nightly.py`：conformance/selftest 退出码决定 guard 的输入，脚本不决定比例。

### 夜间在本地跑出的真发现
`g20-identity` 两条 valid 用例（`ok-byname/ok-byhost`）**绑定 SIWPAN 的文件系统**
（ownership 半边要求 `D:\projects
epos` 在本机存在），换机必红。
nightly 把这类失败归类为「环境绑定」，不计入新分歧——判定条件是
「断言的根路径在本机不存在」，不是硬编码机器名；集合与 cases.yml 的一致性有测试守着。

**仍是真问题**：这两条用例要跨机稳定，最终得靠固定 fixture 文件系统（REC-048 研究同款结论）。此处只做识别，不做修复。

250 测试（+1 并发 +1 环境绑定）。

## 0.91.0 —— 2026-11-28

### 灰度状态持久化与 p95 滑动窗口（REC-049）

承接 REC-048 §6，做其中本机可闭环的 2 项；`--quartet` 转默认与
`PASS_AFTER_RETRY` 独立 status 档刻意不做。**旧调用逐条等价**：真实台账 1709 条
状态分布与 0.90.0 完全一致。

- **状态持久化**：`govrule/rollout.py` 增 `load_state` / `save_state`（复用零依赖
  `yamlite` 读、临时文件 + `os.replace` 原子写、按 rule 排序、版本不符报错）、
  `apply_guard` / `advance` / `enable_reverse`；`RolloutState` 增
  `guard_reason` / `updated_at` 审计字段。空配置 = 全员 0%。
- **CI guarded 回滚**：新子命令 `govrule rollout show|advance|guard|reverse`；
  guard 触发写回 0% 并返回 `EXIT_BLOCKING`（策略拦截），与 `EXIT_TOOL_ERROR`
  区分。一手：Argo "setting the canary weight back to zero"、Flagger
  "if the failed checks threshold is reached ... rolls back the canary"。
- **p95 滑动窗口**：`resolve_timeout(..., window_days, samples, now)` 只取
  `[now-N天, now]` 内 PASS 样本，依据标 `p95_window`；样本不足回落类上限；
  `shadow --timeout-window-days N` 接线。不传则仍走全历史 `p95`。
  一手：Prometheus "Use the `rate()` function to specify the time window for
  the quantile calculation"、"If `b` has 0 observations, `NaN` is returned"。
- 验证（本机 @SIWPAN）：248 passed（+14）/ selftest 51 / conformance 11 /
  `check` 13 规则 0 problem / 全规则 run 8 条 0 blocking。本机历史账无
  `duration_ms`，窗口与旧路径均回落类上限，窗口生效由合成样本测试证明。

## 0.90.0 —— 2026-11-28

### 判据收尾：补齐 REC-047 §6 清单 5 项（REC-048）

按用户清单一次补齐 11-27 两份调研笔记 §5 的全部剩余建议。设计原则：**新门槛一律
opt-in，默认判据对旧账逐条等价**——真实台账 1709 条状态分布与 0.89.0 完全一致。

- **SUSPECT + 连续 VOID 熔断**（影子切换建议 3）：`ShadowRecord` 加 `parsed`/`suspect`，
  `parsed==0 && candidate>0` 单列强制人工、不进分母且打断连续；末尾连续 void ≥3
  circuit breaker HOLD。一手：Azure Architecture Center "Circuit Breaker pattern"
  「失败超过阈值 → Open 立即失败」。
- **选择性重试 + PASS_AFTER_RETRY**（失败记账建议 4）：`run_reference_with_retry()` 只对
  ENV/TIMEOUT 重跑、上限 2 次、同一超时不放宽；重试通过标 `passed_after_retry` 布尔
  （不新增第七 status 态）；台账加 `attempt`/`passed_after_retry`，verdict 报 retry_rate。
  一手：Azure "Retry pattern"「非瞬时故障应 cancel」+ GitLab `retry:when` + Bazel flaky。
- **超时分层 + p95**（失败记账建议 5）：`resolve_timeout()` 类上限 60/300/900s +
  `max(10s, ceil(1.25×p95_success))`，样本 <20 回落类上限、只用成功样本；
  台账加 `timeout_s`/`timeout_basis`/`duration_ms`。一手：Bazel size→timeout、kserve
  PR #5933「只用成功样本算 p95」。
- **四元组覆盖 + negative control**（影子切换建议 1）：`promotion_quartet()` opt-in 入口，
  `PROMOTE = 零分歧 ∧ 覆盖达标 ∧ 参照有效 ∧ 噪声底已测`；`coverage_cells()` 按
  `(rule_id, 仓, 判定域)` set 去重（同仓刷 20 遍算 1 格）；`negative_control_record()`
  同参照跑两遍，比对器自分歧则整套作废。一手：Scientist negative control + McKeeman。
- **flag 比例灰度 + 反向影子**（影子切换建议 5）：新模块 `govrule/rollout.py`——
  1%→5%→10%→25%→50%→100% 阶梯、sha256 稳定分桶（内置 hash 随机种子不可用）、
  `guard_action()` 任何触发 drop-to-0、`reverse_pair()` 切换后旧实现当 candidate。
  一手：LaunchDarkly 比例阶梯、Fowler sticky cohort、Google drop-to-0。
- CLI 新增 `shadow --quartet --need-rules / --negative-control / --retry --max-retries /
  --timeout N --timeout-category`，全部默认关。
- 验证（本机 @SIWPAN）：引擎测试 **234 passed**（+11）/ selftest 51 / conformance 11 /
  自家门禁 13 规则 0 problem；默认判据与四元组对当前摘要均 HOLD 0/20。

## 0.89.0 —— 2026-11-28

### 运行分类地基：五值 status + exit_owner（REC-047）

- **漏账盘点**：逐条核对 11-27 影子切换 / 失败记账两份笔记 §5 共 10 条建议的落地状态，
  确认根因欠账是失败记账建议 1「五值枚举 + exit_owner」——REC-045（分母）/ REC-046
  （分批）反复打补丁却始终没补的地基。
- **显式分类**：`ShadowRecord` 加 `status`（PASS + FAIL/CONFIG/TIMEOUT/ENV/INTERNAL 六态）
  与 `exit_owner`（ref/dsl/runner）；分类集中 `classify_status()`，不许散落裸 `if exit==N`。
  根治台账里 exit 3 既当参照 EXIT_ENV、又被 CLI 改写成「输出截断」的双语义打补丁。
- **判据分母由 status 驱动**：`_is_valid()` 取 `status∈{PASS,FAIL}`；`load()` 对 1709 条
  旧记录按 exit+void_reason 反推，测试断言与旧 `control_ok` 逐条等价；`promotion_by_rule`
  同步 status/control_ok 口径（边界码 4/69/126 分叉处强制归一，判据零变化）。
- **事后作废同步**：`sync_status()` 供 CLI 的 truncated / parse_mismatch 分支调用，
  作废转 INTERNAL、细分原因留 void_reason；verbose 分母点名升级为 `ENV/env×66、
  INTERNAL/truncated×5`（大类 + 细分）。
- **一手依据**：pytest ExitCode 官方枚举（2=INTERRUPTED / 3=INTERNAL，与参照 3=ENV 撞车）、
  sysexits(3) 官方「deprecated / ambiguous」、GitLab `retry:when` 按失败原因分类。
- 验证（本机 @SIWPAN）：引擎测试 223 passed（+5）/ selftest 51 / conformance 11 /
  自家门禁 0 blocking；测试自抓 exit 3+env 误归 ENV 的 bug 并修（前置 exit 3 判 INTERNAL）。

## 0.88.0 —— 2026-11-28

### M2 判据按 rule_id 分批（REC-046）

全局 `rules_digest` 一个摘要管全部：本机加 g20/g08 规则后当前摘要在 1709 行台账里
0 条记录，全部历史证据同时过期；而 `ShadowRecord.rule_digest` 已有 1392 条覆盖多规则
多版本，判据却不读它。全局一个 HOLD 也说不出「哪条规则差几个」。

执行 2026-11-27 影子切换笔记 §5 建议 4（**两天未落地**），联网一手补据：
Stripe「isolate each code path into the smallest possible unit / evidence gates between
phases / mismatch rate per read path」、GitHub「1%→100% 采样、全量 24h 零分歧后切换」。

- 抽出 `_verdict_from_records()` 为唯一判定核心——全局与逐规则共用，口径不分叉
  （REC-045 的分母规则、有效率、真分歧打断全部继承）。
- 新增 `promotion_by_rule(ledger, need, rules_dir)`：按 `rule_id` 分组，每条只吃自己的
  **新鲜**证据。`_fresh_records()` 复用 `exposure` 0.13.0 已验证口径：旧算法 / 规则改过 /
  无摘要的旧产物一律作废，control_ok 以退出码归一化（exit 2 的假「有效」不作数）。
- CLI `shadow --require --by-rule [--verbose]` 输出逐规则 PROMOTE/HOLD 与差几个；
  全 HOLD 才阻塞，有规则可掌权即 OK（逐条状态已打印）。
- 全局 `promotion_status` / `promotion_detail` 签名不变。引擎测试 218 passed（+1）。

**边界**：本批只做「判据分批」，没做「掌权分批」——默认门禁仍全有或全无；
真正让某条规则先掌权需建议 5 的 flag 开关（下一批）。全局摘要设计债保留（刻意的防作弊）。
本机 @SIWPAN 真实台账 `--by-rule`：0/7 可掌权，但进度可核验——g13.docs-ext 2/20、
g19.links-resolve 有效率 65% 整批作废（env×66 / truncated×5）、g03b 无证据。

## 0.87.1 —— 2026-11-28

### M2 切换判据：empty/void 不再充数（REC-045）

`shadow --require` 的"最近 N 次零分歧"此前会拿两类空转充数：`0/0` 空单元（`empty=True`，
两侧都没命中）与参照没跑起来（`control_ok=False`）。合成台账实测：20 条 empty、20 条 void、
19 empty + 1 真、以及"中途攒够 20 后又分歧"四种输入**全部返回 PROMOTE**——而 `ShadowRecord`
注释早已承诺 empty「只记录不计入证据」、void「不进分母」。这是判据自欺，不是证据不足。

执行 2026-11-27 两份笔记（`影子切换调研笔记` §5 建议 2/3、`失败记账调研笔记` §5 建议 2/3）
**已登记但两天未落地**的决议，联网一手补据（Scientist「control 异常永远算 mismatch、
ignored 不进 matched」；mutation testing「vacuous assertion 是假证据」）：

- 分母改为 **末尾连续正向零分歧单元格** `control_ok && !empty && !diverged`；
  真分歧打断连续（必须重新攒），历史最大连续不算数（ROADMAP 写的是「最近」）。
- void 带 `void_reason` 剔除且不记功不记过；有效率 `control_ok / 同摘要全部 < 80%`
  整批作废并在理由串点名 void 类别（阈值沿用 REC-009 VOID 20% 的补数）。
- 新增 `promotion_detail()` 结构化判据 + `shadow --require --verbose` 打印分母构成；
  `promotion_status()` 保留 `(bool, str)` 兼容签名。
- 新增 5 组合成台账回归；引擎测试 217 passed。

**边界**：全局 `rules_digest` 的设计债仍在（新增 experimental 规则会让历史证据全过期，
本机实测当前摘要 `54003d264f37e6bb` 在台账 0 条）——按 ROADMAP §3.1 这是刻意的防作弊，
本轮不动，登记为后续待办。五值枚举/重试/超时分层/比例灰度仍是既定待办。

## 0.87.0 —— 2026-11-28

### 删除留证：deletion_evidence 条件蕴含（g08 ✗ → ✅）

ROADMAP §6 的 B 方向（git 历史）落地（REC-044），最后一道 ✗ 门禁转为可表达：

- **操作性定义**（参照 `g08_deletion_evidence` 的 DSL 化）：提交删除了路径 ⇒ 提交信息须带
  「功能面 × 接任者」表格（两标记词 + ≥2 行表格行），或显式 git trailer `gov-deletion: allow`；
  无删除提交不判。定义与 Conventional Commits（footer=git trailer）及 Nygard/MADR
  （`superseded by` 指向接任者）两条一手同构。
- **删除事件做显式 input**（与 hostname 同构，OPA 教训）：`Repo.deletions` 是判据唯一入口，
  CLI 用只读 `git diff-tree --name-status` + `git log -1` 懒采集（仅当规则集含
  `deletion_evidence` 断言时才起 git 子进程，默认路径零开销），`--rev` / `--range` 控制范围；
  selftest 用 `deletions:` 字段声明式注入（临时目录非 git 仓）。未注入 → SKIP，不虚报 PASS。
- 新断言 `deletion_evidence(/功能面/, /接任者/, 最少表格行, /豁免注解/)`：四参数全写在规则里，
  改口径改规则不改引擎；新码 `F-DELETION-NO-EVIDENCE` 入闭集。
- **对照参照逐提交实测对齐**：HEAD 0 / b5523ed 1 / 26fd5ed 1 / range `26fd5ed^..b5523ed` 2 findings，
  双方 finding 集合一致（扫描面口径不同：DSL 只留删除提交，参照计入无删除提交后 exempt）。
- selftest +4 例（51 例全绿）；216 引擎测试通过。g08 规则标 experimental，待 M2 影子零分歧后进默认门禁。

## 0.86.0 —— 2026-11-28

### 主机名注入：self_identity 补齐 g20 最后半边（g20 ◐ → ✅）

机器事实的最后半边 SELF-IDENTITY（本机行须带机器名 + 主机名作用域）落地（REC-043）：

- **主机名做成显式 input**（对齐 OPA 官方对 `opa.runtime()` 的 danger 警告：策略不读环境，
  用显式 input）：`Repo.hostname` 是判据唯一入口，CLI `--hostname` 显式给值、
  selftest 用例 `hostname` 字段注入假设身份，不给时 CLI 层回落 `platform.node().lower()`。
- 新断言 `self_identity(files(...), /本机正则/, /机器名正则/, /路径捕获正则/)` 两半：
  **anchor**——含「本机/这台机/该机」的行须有机器名（通用模式或注入的 hostname）；
  **ownership**——只判 `stem == hostname` 的同名主文档，其本机行绝对路径须在本机存在，
  他机文件/README/月账/附属一概不判。新码 `F-SELF-ANCHOR` / `F-SELF-OWNERSHIP` 入闭集。
- **时点块作用域**：镜像参照 `header_scope` 只判最新 `> **时点**` 块——allin `SIWPAN.md`
  全文 23 处「本机」全在旧块，判全文会把历史卷进来。
- **实战对齐**：allin 仓 DSL（hostname=siwpan）与参照 `g20_facts.scan()` 同为 0 finding；
  scanned 口径（13 扫描面 vs 4 判定对象）不同如实登记，不影响 (path,line) 比对。
- g20-identity 标 **experimental**（与 g20-facts/counts 同批），待 M2 影子零分歧后进场。

selftest 47 例（+6 self-identity 红绿用例）/ 216 引擎测试 / 本仓门禁全绿。

## 0.85.0 —— 2026-11-28

### 逐捕获求值：capture_exists / capture_count（g20 ✗ → ◐）

M1 覆盖率再进一步：新增两个泛化断言，机器事实的**可机械判定面**（PATH-EXISTS + COUNT）首次可用 DSL 表达（REC-042）：

- `capture_exists(files(...), /捕获/, /否定标记/, /肯定标记/)`——**极性标记必须显式**：行带「现已存在」→ 路径必须存在；行带「已不存在/已删」→ 必须**不存在**；两不带 =
  叙事行跳过。实测 allin SIWPAN 分区：无门控 287 条，有门控 65 条（差值全是历史叙事与他机文件——后者待主机名注入，ROADMAP 已留 ✗）。
- `capture_count(files(...), /目录捕获/, /条数捕获/, "dirs|all")`——声称条数 vs 实数条目。
- 新码 `F-PATH-CONTRADICTS` / `F-CAPTURE-COUNT` 入闭集。
- **实战首秀**：allin `docs/事实源/机器/SIWPAN/SIWPAN.md` 一条真漂移当场抓出并订正（`D:\projects\allin\...` → `<REPOS_ROOT>\allin\...`，发布区迁移未同步事实源）；订正文案「已不存在」撞否定标记二次判红，改「废止」——极性标记词是受控词汇，写事实源时须避开非极性用途。
- g20 DSL 规则（g20-facts / g20-counts）标 **experimental**：他机分区的机器盲扫（hostname 作用域缺口）未解决前不进默认门禁。

selftest 41 例（+6 g20 用例）/ 216 引擎测试 / conformance 11 例 / 本仓门禁全绿。

## 0.84.0 —— 2026-11-28

### g19.command-targets 新增「最近包根」解析基准（判据能力，非放宽）

all_resolve 的存在性判定从三基准扩到四基准：仓根 → 文档目录 → **最近包根（新）** → 后缀匹配。
从文档所在目录向上找最近的包清单（pyproject / package.json / Cargo.toml / setup.py /
setup.cfg / go.mod），目标相对该包根解析——文档常以「包根为 cwd」写命令
（`cd localapp && python server.py`），与 ESLint/TS 对最近 package.json 解析的业界惯例同向。

- **实测修正两类误报**：dev-toolkit `src/pom.mjs`（实际在 pomodmer/src/，8→1）、
  selftest 双例（包根布局 ok/missing 各一，35 例全绿）。
- **设计保守处**：包根以包清单为准——players-unified 这类无清单仓不触发该基准，
  裸名歧义仍在（warn 级，DSL_CMD_TARGET_BARENAME 类覆盖）。不为消灭 warn 引入新噪声。
- **selftest 抓到实现 bug 一个**：rel 是文档目录相对形态，直接拼包根会双重前缀；
  需先 relpath 还原原始目标再试探——自测机制再次在自家提交前拦住自己。

216 测试 + selftest 35 例全绿。


## 0.83.3 —— 2026-11-28

### 9 条真死根 + DSL_DATAFILE_PATHS 类 + REC-041

g01 的 3 条 only_dsl 分歧逐条人工核实，**全部是真缺陷**（G 盘 2026-09-24 已物理移除、
`C:\chrome_profiles` 实测不存在）：

- radio_special_instruments ×7（demo yaml sample_path ×5、download_all.py 模板 ×1、
  sfx_to_pool.py env 缺省 ×1，全指向 `<G_DRIVE>/music`、`<G_DRIVE>/tools`）
- image-scraper ×2（browser.py chrome profile 目录、vendor/cordis.lock provenance 指向 <REPOS_ROOT>）
- d20-table-link ×1（注释惯例描述「通常是 <REPOS_ROOT>」）

参照漏判机制：`.lock` 在其 SKIP_EXTENSIONS、yaml 样例行按 report-only 豁免、注释行豁免。
**处理**：判据不放宽（收窄等于把漏网制度化）；按 gitleaks 惯例（宽扫 + 仓级 allowlist，
REC-041），修复责任在受影响仓——用自己的 `.govrule.yml` 豁免或改路径（env 化/迁盘是
运行时决策，须仓主拍板，不代修）。台账新类 **DSL_DATAFILE_PATHS**（方向"本仓更宽"），
同步进 reference-map g01 的 known_over_classes。

**归因终态**：130 条分歧 → **129 已解释**；write-agent 复跑遇参照 ENV 瞬态挂（记 void
待干净复跑）、weor 空单元注记待落。**M2 仍 HOLD**。216 测试；本仓 0 阻断。

## 0.83.2 —— 2026-11-28

### g19 分歧归因闭合 + 两个差异类登记 + REC-040

全舰队批次（见 0.83.1）的 130 条分歧经「最新记录归因」后 **125 条已解释 / 5 条未解释**：

- **REF_G19_PATH_REFS**（新类，33 仓）：参照 g19 的 path-ref 判据（正文裸路径提及必须存在）
  本仓不做——命中高度集中在 CHANGELOG/问题记录的历史文件指涉（实测 3dworld 19 条全是此类），
  判它等于逼人改写历史记录。业界对照见 REC-040：主流链接检查器（lychee 官方 README）
  只判超链接语法；宽口径有一手先例（rustdoc `broken_intra_doc_links`，默认 warn、判 API 项）。
  reference-map.yml 组合条目的 `missing: [path-ref, npm-script]` 声明由此在台账层闭合。
- **EMPTY_SCOPE_VERDICT**（新类，67+ 仓）：g13/g19 空单元分歧——两侧发现都是 0，
  只有判词不同（候选「判定域为空→判不了」exit 3，参照「跑完没有」exit 0）。
  按 ESLint 官方口径（unmatched pattern 默认错、豁免须显式旗标），本仓 exit 3 保留不放宽；
  登记本类只做台账归因，**不改变 promotion 判据**（SPEC-001 §3 不动）。
  流程瑕疵如实留痕：该类先用于注记、同日补登记，后续新类必须先登记再注记。
- **LIVE_MACHINE_PATH 补注**（26 仓，既有类）：按 rebuild_ledger.py 既定惯例补齐类注。
- **5 条仍未解释**（下一轮真活）：g01 only_dsl × 3（d20-table-link 1 / image-scraper 2 /
  radio_special_instruments 6——**本仓判出参照漏判的死根，疑似真缺陷**）、
  g01 write-agent（only_ref 2，复跑未落注）、g19 weor（空单元注记未落）。

**M2 仍 HOLD**（零分歧连续计数自本批次起算）。216 测试；本仓 0 阻断。

## 0.83.1 —— 2026-11-28

### 全舰队影子批次（当前摘要下的第一批新鲜账）+ REC-039

发布区 `<REPOS_ROOT>\` 全部 76 个工作树 × 3 规则（g01/g13/g19，参照 =
allin-governance `_gatesuite/gates/` 对应脚本），**tracked 口径 + 当前规则摘要**，
230 条新鲜记录入台账（先前 1135 条全部产生于旧摘要，按 SPEC-001 §3 不计入切换判据）：

| 规则 | 总 | 零分歧 | 分歧 | void |
|---|---|---|---|---|
| g01.dead-root | 78 | 44 | 28 | 6 |
| g13.docs-ext | 76 | 34 | 42 | 0 |
| g19.links-resolve | 76 | 17 | 59 | 5 |

**M2 判 HOLD（9/20 零分歧）**，分歧三态归因：

- **g13 全部 42 条 = 空单元分歧**（候选 exit 3 / 参照 exit 0，两侧 0 发现）——判定域
  差异（参照 universe 恒非空、候选 tracked 可空），不是谁判错；治本 = 判定域对齐，
  业界对照见 REC-039（ESLint 把「模式没匹配到文件」默认判错、豁免须显式旗标，
  空扫描默认不可信与本项目同向，判据不放宽）。
- **g01 的 25 条 only_ref** = LIVE_MACHINE_PATH 已声明方向（实测抽样：
  `allin-governance/src/allin_governance/_publish/pypi.py:86` 的
  `<TOOLS>/Python314\python.exe`，参照判 machine_bound、本仓不判）。
- **g19 的 33 条 only_ref** = 参照能解析出断链、本仓不能的方向，**未登记**，
  是下一轮要逐仓取样的真缺口。

台账 `evidence/shadow-ledger.jsonl` 同步更新（追加，不重写历史）；
「最近 20 次零分歧」的连续计数从本批次起算。

### REC-039 空单元与切换判据调研

一手来源：ESLint 官方 CLI 文档（unmatched pattern 默认错、两种「空」分档）；
Envoy 镜像机制文档抓取失败（404）如实登记；业界切换判据公开可查的均为
「一致率阈值 + 时间窗」二手口径，SPEC-001 §3 的「零分歧连续 N 次 + 同摘要」
无一手先例——是本项目的自主选择，更严、更难、证据更强。

## 0.83.0 —— 2026-11-28

### 完整跑一遍流程，抓到公共核一个崩溃
按新人路线走：`npm run check`（71s，20/20）→ `repocheck`（2s，9.4 分）→
**`facts verify` 直接崩**：

```
AttributeError: module 'allin_governance._gatesuite.gates.g20_facts' has no attribute 'current_machine'
```

`current_machine()` 早先搬到了 `_gatesuite/runtime/govlib.py`（g19 也要用），
但 `_facts/verify_facts.py` 三处仍调 `gate.current_machine()`。已随 **allin-governance 2.5.1** 修复并发版。

**这条命令不在 20 道门禁里，也不在 pre-commit 里**——只有「按新人的路线真走一遍」才会碰到。
判据覆盖不到的地方，只能靠走一遍。

### 顺带发现的版本同步缺口
发版入口拦下「三处版本不一致」：`pyproject=2.5.1 / init=2.5.0 / VERSION=2.5.1`。
机制是对的、也真的拦住了，但这说明**版本号仍靠人记三处**。

### allin 的新人指南重写成教程
- 9 步，每步一个可见结果，不给选项（Diátaxis：tutorial 的责任在作者）；
- 命令块带 `verify` 标记，`tools/tutorial/verify_guide.py` 逐条执行；
- `npm run check:guide` 默认跳过 70s 的门禁步，`--full` 全跑；实测 9 条全过。

写「会被跑的命令」而不是「看起来对的命令」——这是这轮唯一真正的防腐手段。

216 测试；本仓 0 阻断。

## 0.82.0 —— 2026-11-28

### 新增仓级配置 `.govrule.yml`
同一套判据在不同仓里要有不同的冻结区。以前只能改规则——**那等于让一个仓的政策污染所有仓**。

```yaml
exclude:
  g19.links-resolve:
    - "docs/记录/**"
```

`allin` 用它声明历史冻结区：`docs/记录/README.md` 写死「只增不改」，
那些坏链**不可修**，修它就违反该仓自己的契约。

顺带修掉一个真 bug：配置缓存只按仓根存，改了文件不生效。
现在缓存键带 `mtime`——**同一进程里改了配置却不生效，是最难发现的错觉之一**。

### 三仓实测（本轮收尾）
| 仓 | 修前 | 现在 | 说明 |
|---|---|---|---|
| `allin` | 62 | **1** | 余 1 条是已声明的 `DOCSTRING_SAMPLE` |
| `allin-governance` | 26 | **3** | 1 条与参照一致、2 条已声明 |
| `govrule` | 0 | **0** | — |

`allin` 侧还修了一条**真断链**：`docs/新人开发上手指南.md` 里 `packages/...`
在 `docs/` 下会解析成 `docs/packages/...`（GitHub 上同样 404）。

两仓均已提交推送；`allin` 的 `npm run check` 回到 **20/20 clean**（此前因归档文件
与事实计数红了两天）。

216 测试。

## 0.81.0 —— 2026-11-28

### 拉动 allin：35 → 30，但提交被它自己的门禁挡住
修了两处：SPEC-104 的外部脚本加 `gov-cmd: allow`（3 条）、豁免台账 CSV 的列数错位（2 条）。
复测 35 → 30。

提交时 pre-commit 报三项失败。逐一核实，**与本次改动无关**（暂存我的改动后同样失败）：

| 门禁 | 报什么 | 何时引入 |
|---|---|---|
| g01-paths | `tools/archive/prototype-01/*.bak` 16 条写死路径 | 2026-11-26 入库 |
| g05-hygiene | 归档子目录缺 MANIFEST | 同上 |
| g20-facts | 声称 77 仓、实际 78（多的是 govrule） | 本次 |

前两项的基线快照停在 **2026-11-25**，而归档文件 **2026-11-26** 入库——
**该仓从那天起就是红的**，只是没人注意。

### 我差点又造一个「本地绿」
试 `--write-baseline`，它把 16 条写进 `.venv/Lib/site-packages/.../baseline/g01-paths.txt`：
本机变绿、仓库没变，还带着「未提供 --reason」。立刻用包内原件复原。

基线存在 site-packages 里，就永远没法当仓库的可信状态——这条写进 `docs/三仓对齐.md` 第七节。

### 改动留在工作区，未提交
`allin` 的两个文件（SPEC-104、CSV）是正确修复，但过不了钩子。
不绕过钩子（那是把「红」改成「看不见」），改用实测列出阻塞项与三条处方，等该仓决策。

215 测试；本仓 0 阻断。

## 0.80.0 —— 2026-11-28

### govrule 挣到第一笔实际收益
`allin-governance` 的 22 条 `F-CMD-TARGET` **全是真的**：2.x 把 `tools/gate/**`、`tools/facts/**`
迁到了 `src/allin_governance/`，三份 README 没跟着改。

该仓已修正并提交（`2f9fb0c`）：命令改模块式调用或 CLI 子命令，README 版本号 2.4.2 → 2.5.0。
govrule 侧复测：**26 → 3**（剩下 1 条与参照一致、2 条是已声明的示例类）。

### 新增行内标注 `gov-cmd: allow`
那 4 条 `node tools/gate/...` 记录的是**消费仓**布局（`init` 铺出来的），本仓当然没有——
不是失效引用，是不同仓。加行内标注而非放宽规则：**规则不需要知道这是个什么仓，标注的人需要。**

### allin 的 35 条：多数不能靠改文档解决
`docs/记录/README.md` 写死「只增不改」，27 条坏链落在那里——**修它就违反该仓自己的契约**。
处置建议写进 `docs/三仓对齐.md`（纳入历史漂移豁免 / CSV 台账用 allow / SPEC-104 应当修），
但**不代为决定**：这是 allin 的政策，不是 govrule 的。

### 退出码冲突有了活证据
在 `allin-governance` 仓根跑参照 g15：`ENV ERROR: 找不到 docs/`、exit 3；
govrule 同情形判 `SKIP`。按码读都是 3，按 verdict 读是两件事。已写入 `exit-contract.yml` 的 `observed`。

215 测试；本仓 0 阻断；台账放行。

## 0.79.0 —— 2026-11-28

### 三仓对齐：先承认没对齐，再逐条量差异
新增 `docs/三仓对齐.md` + `evidence/exit-contract.yml`。

覆盖矩阵：21 道参照门禁里我们只覆盖 **8 条**（4 完全可比 / 1 部分 / 3 无参照），
**13 道没有对应规则**。这不是「已对齐」，是「能说清哪几道对齐了」。

### 实测两个真实仓，我们多报
| 仓 | 修前 | 修后 | 参照 |
|---|---|---|---|
| allin | 62 | **35** | 0 |
| allin-governance | 26 | **25** | 1 |

修掉的都是**我们判错**：`baseline/**`（生成的数据）、`.txt` 当源码、`tools/archive/**`、`docs/md/**` 冻结树。
剩下的不是误报，是需要逐条裁决的真实差异——文档里没把它们算作已对齐。

两类不修、只声明：文档字符串示例（`X:\foo`）、门禁自测样例内的路径字面量。
理由：豁免要靠语义判断，行级正则判不准；宁可多报，让人用 `gov-paths: allow` 标注。

### 最要命的一条：退出码 3 含义相反
- `allin-governance`：`EXIT_ENV = 3` → 环境坏了，CI 该重试
- `govrule`：`EXIT_INCOMPLETE = 3` → 判不了，人该补证据

两边都对，混用就出事：把「判不了」当「环境坏了」，会一直重试而没人看。
契约写明：**不统一数字，统一读取方式**——消费方读 verdict，不读退出码；
适配层做映射并标明 `unknown → 3` 的信息损失。

215 测试；台账 1058 条放行；冒烟 6 仓异常 0。

## 0.78.0 —— 2026-11-28

### 把 48 个版本里的判断依据收成一页
`docs/设计决策.md`：9 条决策，每条写背景 / 选项 / 决定 / **代价** / 状态。

收的都不是功能，是「为什么」：
- 退出码为什么是 FAIL > UNKNOWN > PASS > 全 SKIP；
- `SKIP` 与 `UNKNOWN` 的边界在哪（异构仓那次 4/6 exit 3）；
- 摘要为什么只看语义行，以及为此付的 9 分 40 秒；
- 抽样区间为什么单侧，`0/7` 与 `7/7` 各只有一端有信息；
- `py.imports` 为什么退役而不是修；
- 冒烟为什么**不判** verdict。

末尾单列「被取代 / 已废弃」：`误报一次即废`、`py.imports`、`摘要覆盖全文`——
每条都写了为什么不再成立。

### 测试守住两件事
`TestDesignDecisions`：① 每条决策都有「状态」行（防止写成散文）；② 文档引用的数字必须与实现一致
（`当前 2` 取自 `RULE_DIGEST_VERSION`，`34.8%`/`9.8%` 取自 `cp_interval` 实算）。

文档里的数字手抄会漂移——今天已经栽过一次（自己手写「25%–84%」，实算 22.5%–87.1%）。

213 测试；冒烟 6 仓异常 0；骨架 14 道全绿。

## 0.77.0 —— 2026-11-28

### 上一轮把「算法变了」记成了「规则改坏了」
0.76 换了摘要算法，588 条记录同时变「过期」——**没有任何提示说明原因**。
读者只会以为规则被大改，而不是我们换了算法。

新增 `digest_version`（当前 2）随记录落库：
- 版本不符 → 记「旧算法」，单列计数，不混进「过期」；
- 台账汇总多一栏：`新鲜 308 / 过期 0 / 旧算法 596 / 未知 0`。

回填时只给「摘要与当前算法算出来完全一致」的记录标版本（308 条），
其余 596 条保持旧算法——**不做推断，只标可验证的**。

### 又一处测试依赖真实数据
两条测试读真实台账，重建后立刻红。改为合成台账——测逻辑就别依赖语料。

211 测试；冒烟 6 仓异常 0；本仓 0 阻断。

## 0.76.0 —— 2026-11-28

### 假设进了规则本身
`.rule` 新增可选 `assumes` 行：

```
rule py.syntax
assumes has_python_files
```

现有 5 条规则声明了假设（has_python_files / has_docs_dir / has_markdown）。

### 冒烟要校验两件事
1. 清单里的假设名**有出处**（某条规则声明过），否则判「未知假设」；
2. 该仓**确实满足**这条假设；另有 `refutes` 表示「本仓故意违反」——
   此时声明了该假设的规则必须给 `SKIP`，给 pass/unknown 都算失败。

写中文描述不会被当成假设名——这是故意的：两处各写各的，迟早对不上。

### 加一行注释不该让证据失效
加 `assumes` 后 g13 的证据仓从 29 掉到 0：摘要覆盖了整份文件，注释也算。
改为只摘要**语义行**（去注释与空行）。

代价是摘要算法变了，旧摘要全部失效 → 全量重建（9 分 40 秒）。台账 596 → 904 条，
新鲜 308 / 过期 588，放行。

210 测试；冒烟 6 仓异常 0；骨架 14 道全绿。

## 0.75.1 —— 2026-11-28

### 冒烟清单里写了 `<REPOS_ROOT>`，被自己的 g01 拦下
```
BLOCK corpus/smoke.yml:6: windows: - repo: <REPOS_ROOT>/cordis-snake
```

冒烟清单把机器路径写死在仓库里——这正是 g01 禁止的形态，只是这次犯错的是**语料文件**。

改为 `${FLEET}` 占位，由 `GOVRULE_FLEET` 环境变量展开；未设置时明确报错退出，
不做「猜一个默认值」（猜出来的默认值会在别人机器上静默指向不存在的目录）。

骨架 14 道复绿。210 测试。

这条有点意思：判据抓到了给判据准备语料的人。**机制在自己的输入上也成立**，才算真的成立。

## 0.75.0 —— 2026-11-28

### 冒烟语料按「假设」选仓
新增 `corpus/smoke.yml` + `govrule smoke`。每个仓必须写 `assumes`：

```
- repo: <REPOS_ROOT>/cordis-text-game
  kind: typescript
  assumes: [无 .py 文件时 py.syntax 应不适用, 无 docs 目录时 g19 应不适用]
```

实测 6 仓：

```
cordis-snake   javascript  fail   205  假设 2
cordis-text-game typescript pass   133  假设 2
board-replay   mjs         fail   279  假设 1
dsh-release-archiver shell pass    76  假设 1
csmusic        text        pass    44  假设 1
bloodmusic     python+js   fail  1865  假设 2
```

### smoke 判什么、不判什么
- 判：能跑完、不崩溃、**扫描非零**、每个仓有假设声明；
- 不判：verdict 是 fail 还是 pass——那是被检仓的问题，不是冒烟失败。

这条区分很重要：把「被检仓有问题」当成「工具坏了」，会让人去修工具，
而真正该修的是仓。

210 测试（两个新测试：每个仓必须有 assumes、语料类型 ≥5 种）。

## 0.74.0 —— 2026-11-28

### 换 6 个异构仓，4 个直接 exit 3
语料一直是 77 个风格相近的仓。挑了 6 个纯前端 / shell / 文本仓试跑：

| 仓 | 主类型 | 修前 | 修后 |
|---|---|---|---|
| cordis-snake | .js | fail 2 | fail 2 |
| board-replay | .mjs | fail 3 | fail 3 |
| cordis-text-game | .ts | **unknown 3** | pass |
| d20-table-link | .mjs | **unknown 3** | pass |
| dsh-release-archiver | .sh | **unknown 3** | pass |
| csmusic | .txt | **unknown 3** | pass |

原因：这些仓没有 `.py` 文件，`py.syntax` 的 scope 命中 0 → 记 `UNKNOWN` → 整体 `unknown`。
**「仓库里没有这类文件」和「判不了」是两件事**，前者是「本判据不适用」。

现在区分：
- scope 的**静态前缀目录**不存在（如 `docs/**/*.md` 而无 `docs/`）→ `SKIP`；
- 后缀在仓里一个都没有（如无 `.py`）→ `SKIP`；
- 两者都不成立却仍扫到 0 → 仍是 `UNKNOWN`（可能枚举出问题）。

这正是「样本偏差」的具体形态：77 个仓里都有 `.py`，所以这个分支从未被触发过。
**判据的假设不是写在规则里，是藏在语料里。**

208 测试（新增两条：缺目录→SKIP、空仓→UNKNOWN）。

## 0.73.0 —— 2026-11-28

### `next_n: 29` 从数字变成待办
新增 `govrule triage --rule <id> --fleet <dir> --next N`：按**分层**给出下一批该抽哪几条，
输出 YAML 骨架等人填 `outcome`。

```
# g19.command-targets: 命中 303 条（19 仓），本轮抽 10 条
samples:
  - repo: write
    path: horror-motif-lab/README.md
    line: 48
    target: horror-motif-lab/gen.py
    outcome: ""
```

分层规则：单仓命中多则配额多，每层至少 2 条（1 条算不出区间），等距取样而非随手挑。
10 条的分配实测为 4 / 3 / 2 / 1，跨 4 个仓。

### 为什么值得做
之前的抽样是「我随手挑了几条」——复核不可重复，也无法交给别人。
现在抽样是**确定性**的：同样的输入给出同样的清单。

207 测试。

## 0.72.0 —— 2026-11-28

### 我写的置信区间是错的
triage 文件里写「95% 区间约 25%–84%」。用 Clopper-Pearson 重算 4/7：**22.5%–87.1%**。
差得不远，但方向错了——而且我**没算就用了一组看起来像统计结果的数字**。

### 更该记住的是两端的语义
- `0/7` 的**上界** 34.8%（有信息），下界恒 0；`rule of three` 给 42.9%，高估 8.1 个百分点。
- `7/7` 的**下界** 65.2%（有信息），上界恒 1。

所以「7 条全是误报」只能推出「误报率 ≥65%」，推不出「≥90%」——**要 29 条**（`0/29` 上界 9.8%，`29/29` 下界 90.2%）。

### 新增 `govrule.stats`
单侧 Clopper-Pearson（裁决是单向问题，双侧白宽一截），二分反解二项 CDF，不引入 scipy。
已知值全部进测试：0/7、7/7、0/29、29/29。

triage 文件加 `stats: {n, k, method, ci_lower, ci_upper, next_n}`，测试断言其与实算一致——
**区间不能是手抄的**。

206 测试；补登记两条调研笔记（REC-034/035）。

## 0.71.0 —— 2026-11-28

### 抽样结论从对话里搬进仓库
「抽了 7 条，5 条是误报」这句话此前只存在于我的回复里。现在它是数据：

```
evidence/triage/g19.command-targets.yml
  rule / reviewed_at / decision / method / counts / samples[]
evidence/triage/py.imports.yml
```

`samples` 每条带 `repo` / `target` / `outcome`（FP·TP·unsure）/ `why`。
测试校验 `counts` 与 `samples` 一致——**结论与依据必须同时在场**。

### 曝光表多了一列「裁决」
```
g19.command-targets  50  1186  303  25.55%  抽样  downgrade-warn
```
结论不再只躺在文件里，也不只躺在对话里。

### 一句实话
7 个样本的置信区间很宽（约 25%–84%），**不足以精确估计误报率**。
它只够支撑一个决策：不能作为阻断。这一点写进 triage 文件的「未做」段，
不假装样本量足够。

204 测试。

## 0.70.0 —— 2026-11-28

### 规则头写着「基准=文档目录」，实现只用了仓根
`g19.command-targets` 的问题不是精度不够，是**文档与实现不一致**：
头部写「解析基准 = 文档所在目录」，代码只按仓根解析。

抽样 7 条，5 条的**文件其实就在仓里**：

```
bloodmusic  src/index.mjs   → host-js/src/index.mjs   （README 先 cd host-js）
particlefx  fireworks.py    → examples/fireworks.py
```

改成三个基准逐个试：仓根 / 文档目录 / **后缀匹配**。命中率 29.35% → 25.55%。

### 剩下的仍然不够准，所以降级
再抽样：仍有「同名不同目录」的歧义（`tournament/reports/ml/import_human.mjs` vs `tools/import_human.mjs`）。
阻断级误报会直接卡住别人的仓，因此：

- `severity blocking` → **`warn`**；
- 理由与复核数据写进规则头与 `reference-map.yml`；
- 与参照仍不可比（它按 blocking 算）。

这不是「修好了」，是「承认它还不可靠，先降级」。`exposure` 的「抽样」标记继续挂着。

201 测试；本仓 0 阻断。

## 0.69.1 —— 2026-11-28

### 删一个规则文件，触发了「删除需留证」
0.69.0 直接 `rm rules/py-imports.rule`，参照的 g08 立刻拦下：

```
deletion-without-evidence: deletes 1 path(s) without a capability-surface x successor table
```

它的要求是：**删除必须在提交信息里给出「功能面 × 接任者」对照表**（至少两行）。
我们的提交只写了理由，没有这张表。

没有回改历史，改为在新提交里把原文放回 `rules/retired/py-imports.rule.disabled`：
不参与加载（loader 只认 `*.rule`），内容保留，供将来能读目标仓依赖清单时恢复。
新提交不含删除，g08 随即通过。

**这条判据比我原来的做法更对**：删除一个判据等于移除一项能力，
「为什么删」和「谁来接」必须同时写下来——只写在 CHANGELOG 里不够，
因为 CHANGELOG 不是提交信息的一部分。

201 测试；骨架 14 道全绿。

## 0.69.0 —— 2026-11-28

### 退役 `py.imports`：它修不好，只能关掉
曝光量统计（73 仓 / 31304 个导入）显示命中率 **32.05%**，抽查看全是 `numpy`/`pygame`/`scipy`——
**我们用自己的解释器判断别人仓库的依赖装没装**。

试图修：把判定缩到「标准库 + 仓内模块」，其余记「判不了」。
结果它再也报不出任何东西——本地模块拼错与第三方包没装在语法层不可区分。
一个永远返回「判不了」的判据不是判据。已退役，理由写在 `rules/RETIRED-py-imports.md`。

### 顺手证伪了我自己的一句老话
`shadow-classes.yml` 里写着「误报一次即废」。调研找不到出处；
Google 的实测口径是「开发者未采取任何正向行动的比例」，警告类 <10%、阻断类接近 0；
Coverity 的经验是 >30% 被整体忽略。改成了**量级**表述（145 条/仓),不再说「一次」。

### 命中率高不等于误报率高
`g19.command-targets` 29%，与已退役的 `py.imports` 同量级，一度可疑。抽样三仓 5 条：**全是真的**
（README 引用了不存在的 `src/index.mjs` 等）。所以 `exposure` 新增「抽样」列——
它是**复核触发线**，不是判决。本仓没有人工标注，命中率只能提示去看，不能断言有问题。

顺带修了一个真误报：`docs/md/**` 是冻结历史树，g19 之前照判；已加排除（与参照实现一致）。

### 反向验证
新增两个测试：本仓自身 0 阻断、conformance 里所有 `expect_reason=ok` 的样例必须 0 命中。
今天补的测试原本全是「该报的报了」，这两条补上「不该报的没报」。

201 测试；规则 9 → 8 条。

## 0.68.0 —— 2026-11-28

### 四个「修完没再验证」的缺口补上了
上一版目录里 `B2`/`B3`/`D1`/`D3` 标着「无锁测」。补完四类断言：原因表四视图一致、
部分漏报不打断连续数、无参照规则不显示仓数、截断提示不再教人加 `--list-all`。

15 条全有锁测。

### 但要说清它们钉的是什么
`D1`/`D3` 钉的是**表述**（不许出现「仓」、不许出现某句话），不是行为。
这类断言只能防回退，不能证明功能正确——要证明仍得实跑。
把它们标成「有锁测」容易让人高估保障程度，已写进目录。

### 写测试时的两个坑
1. `partial` 的判定来自映射表；测试台账旁边没有 `reference-map.yml` 时，
   规则不算部分可比，连续数当然被打断——**测到的不是想测的东西**。
2. 又一次踩到 Windows 下的转义：多行字符串在 heredoc 里被还原成真换行，
   改用 `chr(10).join(...)` 才稳定。

199 测试。

## 0.67.0 —— 2026-11-28

### 目录按根因重排，并挂上锁测
调研指出「按现象归类会让目录变长而不变厚」。重排为 5 组：

| 组 | 含义 | 条数 |
|---|---|---|
| A UNKNOWN_AS_ZERO | 「不知道」被写成 0 | 3 |
| B DUP_SEMANTICS | 同一语义多处各写一遍 | 5 |
| C SELF_ORACLE | 测试拿被测代码当判据 | 2 |
| D STALE_LABEL | 话比代码老 | 3 |
| E WRONG_DOMAIN/VOID_LEAK | 判定域或作废语义错位 | 5 |

每组一行一条，新增「锁测」列指向真实测试函数。18 条 → 15 条，但每条更厚。

### 目录自己也要被检查
写「锁测」列时差点又造一个脱节的标签：我引用了 `test_cli_and_sarif_agree_on_every_combo`，
而实际函数名是 `test_payload_matches_handwritten_oracle`。
新增测试 `TestCatalogLinks`：扫目录里所有 `test_*` / `Test*` 引用，必须都能在测试文件里找到。

### 缺口明写
`B2`/`B3`/`D1`/`D3` 四条**没有锁测**——修完就没再验证过。已写在「缺口」一节，
不假装 15 条都钉住了。

195 测试。

## 0.66.0 —— 2026-11-28

### 把这一天的「空真」整理成一页
18 条缺陷散落在 12 个版本记录里，半年后改代码的人不会去翻。新增 `docs/空真目录.md`：
现象 / 根因 / 为什么难发现 / 修法 / 版本，一张表看完。

三条共性值得单独说：
1. **「0」和「不知道」共用一个值**（`candidate_code` 默认 0、二进制跳过记 pass、解析失败归零）；
2. **同一语义多处各写一遍**（run/shadow、四份原因字符串、连续数与漏报数）；
3. **标签比逻辑更容易过期**（定义改了，话没改）。

顺带一个发现：新文档没登记进 INDEX 时，g15 只报 **warning** 不阻断——
所以「少登记」可以长期存在而不被注意到。这一版把它登记了，但**这条规则本身的口径值得改**：
契约说「双射」，实际是「左边必须存在，右边多出只提醒」。

194 测试。

## 0.65.0 —— 2026-11-27

### 扫到文件、却一个都没判，结果是 pass
`py.syntax` 遇见二进制内容（前若干字节含 NUL）会跳过——`read_bytes` 返回 `None`，
断言里 `continue`。于是：`scanned 1 / blocking 0 / verdict pass`，
**看起来检查过，实际一个文件都没解析**。

这是同一天里第三个「空真」：`scope 命中 0` 早就返回 unknown，
`read_bytes` 跳过这条路径却没人管。

修法：跳过计数；若没有任何 finding 且存在跳过 → `unknown` + note
`N 个文件因二进制内容跳过判定`。

### 途中还犯了个错
第一次改把 verdict 逻辑插进了**另一个函数**（同样有 `blocking/warned/verdict` 三行），
导致 5 个测试 `NameError: skipped_binary`。测试立刻抓住了——这也说明那段代码本身该抽公共函数，
只是现在还没到非抽不可的时候。

194 测试。

## 0.64.0 —— 2026-11-27

### 解析全落空时，报告会显示「完全对齐」
`only_ref` 来自对参照 stdout 的逐行正则。参照一旦改格式（加一列、换分隔符），
解析会**静默变成 0**——而 0 的意思是「参照没报任何问题」，恰好等于「我们完全对齐」。

这是比漏报更糟的失败：它长得像成功。

现在加自检：参照自己会打印 `blocking N`，解析出的行数必须等于 N，否则整条作废：

```
参照自称 blocking 5 条，实际解析出 2 条：输出格式可能已变，本次不作数
```

作废原因单列 `parse_mismatch`，与 `truncated` 区分——一个是「没给全」，一个是「看不懂」。

192 测试（含「计数一致时不得误作废」）。

## 0.63.0 —— 2026-11-27

### 不是所有关系都能写成加法
`sum_of` 只能表达 `a = b + c`。台账里还有两类关系一直没人验：

| 关系 | 例子 | 约束 |
|---|---|---|
| 上限 | 连续数不可能超过记录总数 | `at_most: [records]` |
| 比例 | 有效率 = 有效记录 / 记录总数 | `ratio_of: [non_void, records]` |

新增 `bounds_violations()`，只支持这两种形式，仍然不做表达式求值。
接入后立刻多出两个指标：`non_void`（有效记录）与 `compared_repos`（参与比对的仓），
都是为了让上面两条约束有可比的分母。

190 测试（含「比例写错会被抓到」）。

## 0.62.0 —— 2026-11-27

### 定义里的恒等式交给机器
上一版只保证了「每个指标都有定义」，但定义是中文——改口径时它不会自己跟着变。
现在把其中最硬的那类关系写成结构：

```json
"records": {"value": 596, "sum_of": ["replayable", "fixable", "lost"], ...}
"cases":   {"value": 34,  "sum_of": ["invalid", "valid"], ...}
```

`govrule.metrics.identity_violations()` 逐条校验，命令输出前自检并打 `METRIC-CONFLICT` 到 stderr；
测试端到端跑三个命令，确认没有冲突。

刻意只支持「等于若干项之和」。更复杂的算式（加权、差值、比例）宁可写成显式测试，
也不在这里造一套表达式求值器——**判据越通用，越容易被写出它本不支持的用法**。

189 测试。

## 0.61.0 —— 2026-11-27

### 「已知边界 2」终于有定义了
`selftest` 的两个数一直没有定义：`覆盖缺口` 与 `已知边界`。前者还算能猜，后者完全靠上下文。

现在三个命令（`ledger` / `selftest` / `conformance`）输出同一套结构：

```json
{"definition_version": 1,
 "metrics": {"known_bounds": {"label": "已知边界", "value": 2,
                              "definition": "清单里标注 known_gap 的用例数：已知判不了，不算失败"}}}
```

其中 `已知边界` 的定义值得单独说：**它不是「有 2 个问题」，是「有 2 处我们承认判不了」**——
这两个数在报告里长得一样，意思相反。

`--json` 时会静音明细行（同 ledger 的做法），机读消费者不会先吃到一堆中文。

185 测试（新增：三个命令的结构同构、`用例数 = invalid + valid`）。

## 0.60.0 —— 2026-11-27

### label 与 definition 分家
调研里最有用的一条：所有指标工具都把 `label`（短名）与 `description`（定义）当**两个字段**。
我们上一版只有定义，于是“改个词让它读起来顺一点”与“改定义”在 diff 里长得一样。

现在每个指标三个字段：

```json
"streak": {"label": "连续已解释",
           "value": 376,
           "definition": "自末尾向前连续「已解释」的记录条数（数记录，不是放行次数）"}
```

顶层加 `definition_version: 1`——按 OTel schema 的做法，定义集合整体变了就升版本，
而不是让同名指标悄悄改变含义。测试断言 `label != definition`，防止有人图省事写成一样。

### 没做的
调研建议里还有「`metrics/ledger.yaml` 生成定义+计算+文档三样」「定义快照目录」
「消费端声明 expects 版本」——本轮都没做。理由同前：先把结构立住，
等真有第二个消费者（比如报告模板）再上生成，否则是为假想需求造脚手架。

183 测试；补登记两条调研笔记（REC-031/032）。

## 0.59.0 —— 2026-11-27

### 数字自带定义，标签就没法和定义分家
上一轮的措辞问题是靠人眼读出来的。`ledger --json` 现在把每个数值与它的定义绑在同一结构里：

```json
"streak": {"value": 376,
           "definition": "自末尾向前连续「已解释」的记录条数（数记录，不是放行次数）"}
```

这样改定义就必须改同一个对象，diff 里看得见；而改标签是看不见的——**这正是上一轮那四处脱节的成因**。

12 个指标全部带 definition，另有两条断言：每个指标都得有定义（且长度合理）、
`可复算 + 可补录 + 已丢失` 必须等于总记录数。

`--json` 时会静音人类输出，机读消费者不会在 stdout 里先吃到一堆中文。

183 测试。

## 0.58.0 —— 2026-11-27

### 措辞审计：四处标签与代码实际含义不符
逐行核对台账输出的每个数字，问题都在**标签**，不在逻辑：

| 旧标签 | 实际含义 | 新标签 |
|---|---|---|
| `两边都空 N 仓` | 0.46 起改成了「**我方**零命中」，参照可能仍有命中 | `我方零命中` |
| `连续可放行 376` | 数的是**记录条数**，不是放行次数 | `连续无未解释漏报 376 条` |
| `空跑 501` | 双方都没命中，易被读成「这次没干活」 | `双方零命中` |
| `找齐/漏/多` | 三个字没有说明，读者只能猜 | 加一行表头释义 |

另修一处**事实错误**：截断提示原写「加 --list-all 重跑」，
但实测 `--list-all` 无法解除渲染上限——那条提示在教人做无用功。

181 测试。

## 0.57.0 —— 2026-11-27

### 「两边都空 8 仓」是最容易被读成证据的数
`g03b` 声明 `ref: none`（没有参照实现），但台账里有 8 条它的比对记录——
全是 `cand 0 / ctrl 0 / agree 0`，空单元。按规则表却显示「两边都空 8 仓」，
读者很容易当成「验证过 8 个仓」。

两处改动：
1. 该规则的行改为「无参照，8 条历史比对不计入证据」，不再给仓数；
2. 台账顶部加一行**声明矛盾**提示——映射表说没有参照，台账却有比对记录。
   矛盾要报出来，但不据此拦住放行（它说明的是记录来历不清，不是结论错误）。

181 测试。

## 0.56.0 —— 2026-11-27

### 重建 g19 时连撞三件事
**一、连续计数与漏报计数口径不一致**
g19 重跑后 `连续可放行` 从 222 掉到 0，而汇总同时报「未解释漏报 0（部分可比另 29）」。
同一个事实在两处得出相反结论：部分可比规则的漏报已单列容忍，却仍打断连续计数。
已统一口径，连续数回到 376。

**二、组合规则没有摘要**
`g19.links-resolve,g19.command-targets` 是两条规则合成一个键，原先只在"单规则"时算摘要，
于是它的记录永远「未知」。改为支持组合键：成员摘要拼接后再哈希。

**三、修这个时又踩了个自伤**
新实现对单条规则也做了「拼接后再哈希」——等于**二次哈希**，
所有老记录的摘要瞬间失配，证据从 31 仓掉到 4 仓、直接 HOLD。
真实数据一眼看出不对（HOLD 的理由是"有实据的仓 4/10"），合成测试看不出来。
已加测试钉住：单条规则的摘要必须等于**文件内容**的 sha256 前缀。

台账 596 条（新鲜 279 / 过期 309 / 未知 8），放行（连续 376）。180 测试。

## 0.55.0 —— 2026-11-27

### 用 tracked 口径重建了 220 条历史记录
`g01` / `g03` / `g13` 在全部仓上重跑（7 分 39 秒），台账 253 → 442 条：

| 指标 | 重建前 | 重建后 |
|---|---|---|
| 可复算 | 13 | **212** |
| 已丢失 | 220 | 220（历史留档，不再参与判定） |
| 新鲜 | 13 | **202** |

试点时的一个发现值得记：`allin` 的 `only_dsl` 从 11 降到 6——减少的 5 条都在**未跟踪文件**里。
旧口径不只是"不可复现"，它还**系统性高估了我们多报的数量**。

### --list-all 并不能解除截断
7 条记录被记为 `truncated` 作废，我一开始以为是自己加错了参数。实际跑了才确认：
即使带 `--list-all`，参照仍输出 `... and 32 more blocking finding(s)`——
渲染上限是硬编码的。所以截断只能被**检测**，不能被规避；这 7 条确实无法做位置级比对。

作废率 7/442 = 1.6%，有效率 98%，仍高于 80% 门槛。

178 测试；台账 442 条放行（连续 222）。

## 0.54.0 —— 2026-11-27

### 用真实数据变异了一次，机制露了两个洞
合成测试全绿，于是拿真数据试：给 `g05` 重跑 3 条带摘要的记录，然后**往规则文件里加一行注释**。

第一洞：3 条确实过期了，但台账**照样放行**——因为更早的 10 条 `g05` 记录没有摘要，
被当作「未知」继续撑着。结果是：这条规则永远不会因为改动而失去证据。

修法：某规则一旦有带摘要的记录，说明它进入过摘要时代；它更早的**无摘要记录一律按过期算**。

第二洞：过期标记只影响「最新一条」的选取，没影响「有实据的仓/干净仓」的统计。
于是证据计数仍把过期记录算进去。补上跳过。

### 现在的三联报告
```
证据新鲜度：新鲜 13 条 / 过期 20 条 / 未知 220 条
```

改规则 → 新鲜清零、过期涨到 23 → HOLD；还原 → 重跑 10 仓 → 新鲜 13、放行。
**这条链路是真的通的，不是只有测试通。**

178 测试。

## 0.53.0 —— 2026-11-27

### 旧证据一直在给新规则背书
台账只算「分母够不够」，从不看证据对应的是哪版规则。`rules_digest` 写了却没人读。

现在：`ledger --rules` 会为每条记录比对**单规则摘要**，不匹配的标记过期、**不再参与放行**。

### 为什么不用全局 rules_digest
全局摘要是整个目录的 hash——**加一条新规则会让所有历史证据同时"过期"**，
那样这个判据第一天就废了。所以新增 `rule_digest`（单条规则文件的 hash），
只在该规则自身改动时失效。

旧记录没有这个字段，记为「新鲜度未知」而不是「过期」——未知不等于有罪。

```
证据新鲜度：过期 0 条 / 未知 240 条（过期=规则改过，旧证据不再作为放行依据）
```

240 条全是「未知」，因为字段是这一版才加的。下次重跑就会有真数据。

177 测试。

## 0.52.0 —— 2026-11-27

### 放行的核心假设原来没被测过
整个判定建立在「同仓同规则取**最新一条**」上。这一版把它钉住：

- 选的是**文件最后一行**，不看 `at`。同秒、缺失、时间戳回退都不影响结论——
  因为 append-only 的文件顺序本身可依赖，而时间戳不是。
- 作废记录不覆盖有结论的记录（但作废率超 20% 会触发有效率门槛，两回事）。
- `control_ok=False` 而 `exit=0` 的旧记录会被归一化成**有效**——
  退出码是事实源，旧字段骗不了它。

三条都有测试。写测试时我还犯了个错：用「1 条有效 + 1 条作废」验证「不覆盖」，
结果先撞上 50% 作废率门槛——**前置条件没算清，测试会测到别的东西**。

176 测试。

## 0.51.0 —— 2026-11-27

### 一个布尔值把两种损失压成了一样
上一版 `replayable: false` 同时表示两件事：
- `walk` 口径**原理上**不可复现（缺文件清单）；
- `tracked` 但当时没记 commit——重跑一次就补上了。

全报 `false` 会让人以为「这些都救不了」，而后者其实是十分钟的事。

改为三态：

```
可复算 10 条 / 可补录 10 条 / 已丢失 220 条（共 240；lost 为 walk 口径，依赖当时文件系统快照）
```

`replay`（replayable / fixable / lost）落库，`replayable` 保留为派生布尔以兼容旧读者。

172 测试。

## 0.50.0 —— 2026-11-27

### 我删过台账记录，而且这个删除从 diff 上根本看不出来
上一轮说要「冲销而不是删」。调研把前提改了：`git show --numstat` 显示这份台账
既有过 `240 230`（整份替换）也有过 `10 0`（纯追加）——**两种提交口径并存**，
所以「这次为什么少 4 条」从历史里判不出来。

根因不在我的手工操作，在脚本：`evidence/rebuild_ledger.py:42` 是
`args.ledger.unlink()`。**只要这句还在，写多少冲销记录都会被下次重建带走。**

改动：
- 重建不再 `unlink`：旧台账**归档**成 `<name>.<时间戳>.bak`，新台账另起。
  删除从此是可见的（有归档文件、有 stderr 提示）；
- 记录加 `id`（uuid4 前 16 位）。没有它只能靠行号指认，而整份重建会让行号全部失效。

### 没做的
调研建议里还有「retraction 冲销行」「哈希链让删除可发现」「replay.level 三态」，
本轮都没做——先堵住 `unlink` 这个源头，其余等有第二次真实需求再上。

169 测试；台账 240 条放行。

## 0.49.0 —— 2026-11-27

### 「这个数字能不能复算」必须写进记录
`walk` 口径的结果依赖当时的文件系统快照——没存文件清单，就**永远无法复现**；
`tracked` 由 commit 唯一确定，可复算。这两类混在一份台账里，读者无从判断。

记录新增 `replayable` 与 `commit`。台账汇总：

```
可重放 10/240 条（其余为 walk 口径：依赖当时的文件系统快照，未存清单则无法复现）
```

g05 的 10 条已重跑，带上 commit 与 `replayable: true`；其余 220 条按事实标 `false`。

### 这个数不好看，但它是对的
如果只报「240 条，放行」，会让人以为整份台账都可复核。实际能复算的只有 4%。
把这句话印在汇总里，比藏在文档里有用——**将来有人想验证某个数字，第一眼就知道能不能验**。

168 测试；台账 240 条放行。

## 0.48.0 —— 2026-11-27

### 混用提示会变成噪音，所以只对敏感规则说
上一版只要台账里有两个 `universe` 就打一行提示。但多数规则的 scope 早已排除
`.venv` 等未跟踪路径，口径变更对它们没有影响——**天天报一条不痛的提示，等于训练读者忽略它**。

改为：`reference-map.yml` 里标 `universe_sensitive: true` 的规则才检查混用。
目前两条：`g05.big-file`（遍历会把 .venv 的 dll 算进来，实测 79 vs 0）、
`g13.docs-ext`（白名单判据看的是"扫到哪些文件"）。

### 存在性 ≠ 被跟踪
改成 `git ls-files` 后立刻遇到副作用：刚写好的新笔记还没 `git add`，
`g19` 报「目标不存在」、`g15` 报「索引里有、磁盘没有」——而文件明明在。

区分开：
- **枚举**（扫哪些文件）用 tracked —— 这是判定域；
- **存在性**（链接目标在不在）用文件系统 —— 未跟踪但真实存在的文件不是断链。

`g15` 的双射仍按 tracked 枚举（索引承诺的是入库文件），已在规则头写明
「新文档先 git add 再跑」。

### 溯源笔记入库
`测量溯源`（REC-029）：最小 9 字段、口径进身份、walk 不可重放而 tracked 可重放。

166 测试；台账 230 条放行。

## 0.47.0 —— 2026-11-27

### 口径变了，数字就不该被当成同源
0.46 把判定域从 `os.walk` 改成 `git ls-files`。台账里 230 条记录因此分成两代，
而之前**看不出来**哪条是哪代跑的——「230 条」会被当成一个同质集合。

记录新增 `universe` 字段（`tracked` / `walk`），由 `compare()` 按「root 是否有 `.git`」判定。
历史 220 条回填为 `walk`，g05 的 10 条是改动后重跑的，标 `tracked`。

台账汇总多一行：

```
判定域混用：tracked 10 条、walk 220 条（0.46.0 起为 tracked）
```

### 为什么选择标注而不是重跑
重跑 20 分钟能换来数字一致，但会抹掉「口径何时变过」这件事——而那本身就是证据。
标注的代价是读者要多看一行；重跑的代价是**以后再也没法回答「这个数是哪代口径的」**。

166 测试。

## 0.46.0 —— 2026-11-27

### 判定域一直是「整个文件系统」，而所有文案都写着「被跟踪内容」
把 g05 声明为可比之后台账立刻 HOLD——因为可比规则必须有证据。去补证据时发现：
bloodmusic 上我方报 **79 条**大文件、参照只报 1 条，且 `agree=0`。

根因：`Repo._all_files()` 用 `os.walk` 扫全盘，把 `.venv/` 里 79 个 5 MiB 以上的 dll
全算成「大文件入库」。而 g03 的 note 早就写着「本仓只看被跟踪内容」——
**错的是实现，不是文档**。

改为优先 `git ls-files`（非 git 目录退回遍历，conformance 的 fixture 依赖这点）。
效果：bloodmusic 79 → **0**，三个仓上 `only_dsl` 全部归零，只剩 `only_ref=1`。

### 剩下的 1 条不是大文件
跑参照看原始输出：3 条全是 `gitignore` 类（`.env`/`*.pem`/`*.key` 未被覆盖）。
我方 g05 只实现 six 类里的一类（big-blob），所以参照必然多报——已登记
`ref_classes` / `covers: [big-blob]` / `missing` 其余五类，并加差异类
`REF_G05_OTHER_CLASSES`（附抽样）。

### 顺带修的两处判定口径
- 「干净仓」原先要求两边都空；参照多覆盖几类判据时它永远不空，
  fixture 型证据的规则于是永远凑不齐。改为**我方未误报**即算干净。
- 组合条目（无对应规则文件）此前从未被 `map` 校验，现单独校验。

台账：230 条，作废 0，未解释漏报 0，放行。165 测试。

## 0.45.0 —— 2026-11-27

### 映射表 10 条里 5 条不实
逐条把 `reference-map.yml` 与参照源码对照，结果：

| 规则 | 问题 |
|---|---|
| `g05.big-file` | 声明「ref: none，判据不同」——**参照 g05 里就有 big-blob，同一阈值 5 MiB**，应为 `comparable: true` |
| `g13.docs-ext` | 拿 `.json` 当「参照更宽」的例子，而两边都有；白名单其实是**双向**差异；漏了参照的「可执行位」判据 |
| `g15.index-bijection` | 「本仓没有 baseline 机制」为假（`baseline.py` 与 `--baseline` 都在）；实测数字 9 与当前 8 不符 |
| `g19.links-resolve` | 「参照同时覆盖链接与命令目标」——参照**不解析链接**；「30+」与台账最大值 20 冲突 |
| `g19.command-targets` | 「参照只扫了根 README」被实跑证伪；「20 条」是渲染截断（实际 25）；「多 6 条」应为 5 |

全部按源码与实跑改写。

### 让这类错误自动暴露
新增 `ref_classes`：把「参照有哪些判据类别」写成闭集，`map` 校验
`covers ⊆ 全集`、`covers ∩ missing = ∅`、`covers ∪ missing = 全集`。
实测把 `covers` 塞进一个 `links` 立刻报错——**这正是人读三遍也没看出来的那处矛盾**。

顺带补了个洞：组合条目（`g19.links-resolve,g19.command-targets`）没有对应规则文件，
原先**从未被校验过**，现在单独校验。

### 参照输出截断会污染台账
`shadow` 按 stdout 数命中行，而参照默认只列 20 条、尾部写 `... and N more`。
于是「25 条」被记成「20 条」，`only_ref` 偏小且不报错。
现在见到截断标记就整条作废，`note` 写明加 `--list-all`。

165 测试。

## 0.44.0 —— 2026-11-27

### 归因描述照抄旧 note，两处都不准
分歧归因调研读了参照源码，指出我写在 map 里的描述是错的：

| 位置 | 旧说法 | 实际（读源码） |
|---|---|---|
| `g01` note | 参照判「任何机器绝对路径」 | `parent_missing ∪ machine_bound`（非 C 盘，或具体用户目录） |
| `g19` 组合条目 | 参照有三类：**链接**、命令目标、裸路径 | `command-target / npm-script / path-ref`，**没有链接解析** |

第二条尤其糟：我把**自己的判据记到了参照头上**，还写进了 map。两处都已按源码改写，
并在 `shadow-classes.yml` 的差异类上加了一行精确表述（防止再被简写成「任何绝对路径」）。

### 两个 ≠ 的归因确定
`exists-abs` 与 `relative-missing` 都归 `OUT_OF_SCOPE`（判据覆盖范围不同），
不是 `REF_BUG` 也不是 `IMPL_BUG`。用例里加了 `cause` 字段。

调研还给了可复现反证：把 `[Gone](./gone.md)` 改成裸路径 `docs/gone.md`，参照立刻 block——
证明它的 `exit 0` 是「没解析该语法」的空真，不是「判过且没问题」。

162 测试。

## 0.43.0 —— 2026-11-27

### 那两格 ≠ 现在有名字了
用例新增 `ref_expect: agree | differ | ignore`，把「跨实现关系」写成断言：

- `agree`：两边必须一致，不一致就红；
- `differ`：设计如此，一致反而红（说明差异消失了，得更新认识）；
- 默认 `ignore`：只观察。

11 例里 9 例声明 `agree`（当前确实一致），2 例声明 `differ`。

### 两处差异的归因
| 用例 | 归因 | 依据 |
|---|---|---|
| `exists-abs` | 已登记差异类 `LIVE_MACHINE_PATH` | 参照判「任何机器绝对路径」，我们只判死根 |
| `relative-missing` | **抽取范围不同** | 参照 g19 判命令目标/npm 脚本/路径提及，不解析 Markdown 链接 |

第二条读源码确认（`g19_docs_refs.py` 头部列了它检查的三类声明），已写进 `reference-map.yml`
的 `ref_note_scope`——以后有人问「为什么这条参照不报」，不必再读一遍源码。

162 测试。

## 0.42.0 —— 2026-11-27

### fixture 可能被父仓吞掉
双跑调研指出：git 查仓库是**从 cwd 逐级向上找 `.git`**。fixture 若落在别的仓的子树里，
父仓会把它认作自己的判定域——参照实现于是扫了另一个仓，还给出「结果」。
这类污染最隐蔽：输出完全正常，结论无效。

新增 `_preflight_fixture()`，三道断言：
1. `git rev-parse --show-toplevel` 必须成功；
2. 它必须**等于 fixture 自身**（否则报「被父仓捕获」）；
3. `git ls-files` 非空（空语料参照会拒绝判定）。

不满足时参照列记 `-` 并打印原因，而不是给出一个假的比对结果。

### 参照码表核对完毕
逐 gate 看过：`g01`/`g13` 只 import `EXIT_OK`/`EXIT_BLOCKING`，`3` 只在 govlib 的前置失败时出现。
所以「0/1 可比、2/3/124/125 作废」的映射成立，不是猜的。

160 测试。

## 0.41.0 —— 2026-11-27

### 一致性套件现在能喂给参照实现
`conformance --ref-cmd "<模板>"`：用 `{gate}` 占位，门禁名取自 `reference-map.yml` 的 `ref` 字段。
同一份 fixture 跑两遍，矩阵里多一列 `ref=`，方向不同标 `≠`。

### 参照一开始 11/11 全是 3
第一次跑，参照列全是 `3`（EXIT_ENV）。两个原因，都与「fixture 前置条件」有关：
1. 临时目录**不是 git 仓** → 参照拒绝判定；
2. 光 `git init` 也不够，它要求**有被跟踪文件**（原话：`lists no tracked files;
   refusing to judge an empty corpus`）→ 还要 `git add -A`。

这两条如果不修，矩阵看起来有参照列，实际一次比对都没发生——和前面几次的
「看起来跑了、其实没比」是同一类失败。

### 修好后立刻看出两处真分歧
| 用例 | DSL | 参照 | 含义 |
|---|---|---|---|
| `exists-abs` | 0 | **1** | 参照把「任何机器绝对路径」都算违规，我们只判死根（`LIVE_MACHINE_PATH` 差异类） |
| `relative-missing` | 1 | **0** | 我们判出断链，参照没判——方向相反 |

第一条正是 `reference-map.yml` 里早登记过的差异类，现在有**用例级证据**；
第二条是新发现，需要单独查参照的 g19 覆盖范围。

157 测试。

## 0.40.0 —— 2026-11-27

### 相对路径的边界：先查清归谁，再决定写不写
调研指出「相对路径基准」是这类检查最大的歧义点（markdown-link-check 写死按文件目录，
lychee 要显式 `--base-url`）。查下去发现本仓已有答案：**g19.links-resolve 按文件所在目录解析**
（`_norm_join` 的 base 就是 dirname），与 markdown-link-check 一致。

所以 g01 不该重复实现，但**必须把边界写出来**：规则头原先只字未提相对路径，
读者会以为 `./gone.md` 也会被 g01 拦下。已加说明 + 用例 `relative-ignored`。

### g19 补三条用例
`relative-ok`（同目录）、`relative-missing`（断链应红）、`updir-ok`（`..` 回退）。
基准现在被用例固定，而不是靠读实现猜。

套件 7 例 → **11 例**（g01 8 例 / g19 3 例）。155 测试。

## 0.39.0 —— 2026-11-27

### 同一条判据，仓里有四种说法
路径引用调研核出矛盾：

| 出处 | 说法 |
|---|---|
| `rules/g01-dead-root.rule` 头部 | 「没有父目录判定，只做形状匹配」 |
| `govrule/evaluator.py:_is_dead` | **按父目录是否存在**判定 |
| `evidence/reference-map.yml` | 「本仓只判死根（父目录不存在）」 |
| g01 单测 | 存在性判定 |

规则头那句是**旧版残留**，实现一直是存在性判定。已改成事实描述，并注明为什么不能用形状匹配（会把每条真实路径都算违规，实测 allin 2451 条）。

### 补了能区分两种语义的用例
之前的 `absolute-root` 期望 1，但形状匹配与存在性判定**都会给这个结果**——用例不判别。
新增 `exists-abs`：路径指向用例自己建出的文件（`${TMPROOT}` 展开），父目录存在 → 必须通过。
只做形状匹配的实现会在这里红。

另加 `inline-code` / `code-fence`（示例路径不判）。套件 4 例 → **7 例**。

155 测试。

## 0.38.0 —— 2026-11-27

### 一致性用例变成数据文件
新增 `conformance/<rule>/<case>.yml` 与 `govrule conformance --suite --rules`。

与自测的区别在 **oracle 的来源**：自测的期望写在 Python 里，容易顺手调用被测函数；
一致性用例的期望写在数据文件里，跑之前就固定了。同一批 fixture 因此可以分别喂给
DSL 与参照实现，产出对照矩阵。

首批 4 例（g01）：干净、盘符死根、反斜杠死根、URL 不误判。

### 写这批用例时踩到的三件事
1. **fixture 不能依赖本机文件系统**：最初用了 `<REPOS_ROOT>/demo`，而本机 `<REPOS_ROOT>` 真实存在，
   判据按「活路径」放行——用例假绿。改用不存在的 `Z:`。
2. **用例目录会被本仓判据自己扫到**：fixture 里的坏样本让 `govrule run` 报 2 条 red。
   与当初 `selftest/**` 同一处理：加入 g01 的 exclude。
3. **行号是 1 不是 2**：YAML 的 `|` 块首行就是第 1 行，期望值按实际写。
4. **参照门禁不认我们的排除**：`conformance/**` 加进 g01 的 exclude 后，
   本仓自己的规则过了，但参照的 `g01_paths.py` 照样把 fixture 里的 `Z:/` 当真违规
   —— 与之前「引用语境豁免只有我们认」完全同型。改法：fixture 里不写字面量，
   用 `${DRIVE}` 占位，建临时仓时才展开。

155 测试（新增 2 个：套件自身必须全绿、期望写错必须红）。

## 0.37.0 —— 2026-11-27

### 上一轮只堵了一半：作废记录仍在声称分歧
0.36 把参照的 `EXIT_ENV=3` 纳入作废，但 `compare()` 里还有一句没受约束：

```python
diverged = bool(only_dsl or only_ref) or (control_ok and candidate_code != ref_code)
```

前半句**不看 `control_ok`**。于是参照因环境失败、零输出时，DSL 侧任何发现都会被记成
`only_dsl`——作废记录照样制造「分歧」，并可能计入未解释漏报。

现在作废时 `only_dsl/only_ref/agree` 一律清零，`diverged` 也强制 false：
没跑成的比对没有差集可言。

### 候选侧默认值也是坑
`candidate_code: int = 0` 让「没传」变成「通过」。改为 `None`，落库记 **-1** 并在 `note`
写 `candidate_exit_unknown`——「不知道」与「通过」必须能分开。

153 测试（新增：作废不产生分歧、未知退出码不为 0）。

## 0.36.0 —— 2026-11-27

### 参照实现把 3 定义成「环境跑不了」，我们却当成有效比对
扫 `tools/gate/governance/` 时在 `runtime/govlib.py:48` 发现第二套码表：

```
EXIT_OK = 0 / EXIT_BLOCKING = 1 / EXIT_USAGE = 2 / EXIT_ENV = 3
```

关键在 3：参照的 3 是 **EXIT_ENV**——「环境无法支持判定」，即**没跑成**。
而我们 shadow 的作废码只有 `{2, 124, 125}`，**3 会被当成一次有效比对**（findings=0）。
后果：参照环境失败时，DSL 侧的任何发现都会被记成 `only_dsl`——编造出来的「分歧」。

台账里目前还没有 exit 3 的记录（查过：只有 0 和 1），所以这是**提前堵洞**，
不是历史数据已脏。已把 `VOID_CODES = {2: usage, 3: env, 124: timeout, 125: env}`
提到模块级，`shadow` 与台账归一化共用同一张表。

### 两份码表不是错，不合并
它们是**两个实现各自的契约**：我们的 3 是「判不了」，参照的 3 是「环境不行」。
要做的不是统一码值，而是**在比对时按语义翻译**——这正是 shadow 该干的事。

151 测试。

## 0.35.0 —— 2026-11-27

### 单源调研拆穿了我上一版的三处「假收敛」
0.34.0 把映射收到 `values.py`，但调研逐行审计后指出：

1. **不是一处字面量，是四处**：`REASONS`、`_EXIT_OF`、`_DESCRIPTION_OF`、
   `verdict_of_reason` 的内联 dict 各写了一遍；加一个原因要改四处，Python 不会报错。
   → 合并为单张 `_REASON: dict[str, (exit, description, Verdict)]`，四个视图全部派生，
   并在 import 时 `_self_check()` 检查「退出码互不重复」。
2. **我的测试是循环论证**：拿 `exit_of_reason` 当 oracle，而它就是被测的一部分——
   `_EXIT_OF` 写错时两边一起错、测试全绿。而且比的是私有 helper，不是 SARIF payload。
   → 改为：oracle 在测试里**手写**，比对 `sarif.build()` 的真实 payload，
   覆盖长度 0–4 的全部重复组合，并断言**次序无关**。
3. **`combine_all` 留在公开 API**：它与 `reason_of` 在 `PASS+SKIP` 上结论相反（SKIP vs ok）。
   没删，等于把诱因留着。→ 包一层 `worst()` 并写明「禁止用它出退出码」。

顺带补齐 `docs/INDEX.md` 里缺的 3 条记录（REC-021..023）——索引是双射判据，
缺登记会让 g15 报孤儿。

149 测试。

## 0.34.0 —— 2026-11-27

### 漂移修了两次，这次修根因
`verdict → 退出码 → 原因` 这段映射原先有三份实现：`cli.aggregate`、`sarif._exit_reason`、
`values.exit_code`。已经漂移过两次（`cand_exit` 记成 3、`executionSuccessful` 用反）。

现在收敛到 `values.py` 一个入口：

```python
aggregate_verdicts(vs) -> (Verdict, exit_code, reason)
```

`cli` 与 `sarif` 都从它派生，**不再暴露 `exit_code(单个 verdict)`**——
那个一元映射正是能给出「PASS+SKIP → 3」的元凶。

### 一致性用全组合锁死
新增测试枚举 `PASS/FAIL/UNKNOWN/SKIP` 长度 0–3 的**全部 85 种组合**，
逐格断言 `cli` 与 `sarif` 的退出码一致。漂移过一次的地方，用穷举而不是抽样。

148 测试。

## 0.33.0 —— 2026-11-27

### 出错时什么都不留，是最后一个盲区
`DiagnosticError`（规则写错、参数非法）原先只打印 stderr 并返回 2——**没有 JSON、没有 SARIF**。
CI 侧拿到的只有一段文本，无法区分「工具坏了」与「没问题」。

现在两种格式都会产出信封：

```json
{"verdict": "unknown", "exit": 2, "exit_reason": "tool_error", "counts": {...}, "rules": []}
```

SARIF 侧：`executionSuccessful: false` + `exitCodeDescription` + 一条 `level: "error"` 的通知。

### 按 SARIF 规范调整三处
- `exitCodeDescription` 改成人话（「检查完成，发现需要处理的问题」），机器原因放
  `properties.exitReason` —— 枚举不该塞进给人看的字段；
- UNKNOWN 现在进 `toolExecutionNotifications`（通知放工具/执行问题，`results` 放被检对象问题）；
- 全部 SKIP 时补一条 `warning` 通知「所有判据均不适用于本平台」。

147 测试（新增：出错仍有 JSON、results 永远是数组）。

## 0.32.0 —— 2026-11-27

### SARIF 的 executionSuccessful 被用反了
原实现：`executionSuccessful = all(verdict in {pass, skip})`。一旦有 FAIL 就变 false。

但 SARIF 里这个字段说的是**工具跑成了没有**，不是**有没有发现问题**。
按原写法，有违规的仓会被消费方当成「工具崩了」——恰好把 `results` 里真实的违规丢掉。
正确判据是：只有判不了（UNKNOWN）才算没跑成。

同时补 `exitCode` / `exitCodeDescription` / `properties.counts`。

### `--json` 也带上原因
```json
{"verdict": "pass", "exit": 0, "exit_reason": "ok",
 "counts": {"pass": 9, "fail": 0, "unknown": 0, "skip": 0}}
```

`exit_reason` 取值 `ok|blocking|incomplete`，优先级与 `aggregate()` 一致（三处必须同源，
否则又会出现 run 与 sarif 各说各话）。

145 测试（新增 3 个：FAIL 仍算执行成功、UNKNOWN 不算、原因优先级）。

## 0.31.0 —— 2026-11-27

### 上一轮的修复只覆盖了一半
`aggregate()` 改对了（`PASS + SKIP → 0`），但 `shadow` 走的是另一条路：
`cand_code = exit_code(combine_all(...))` —— 仍是一元映射，同一批规则记进台账的
`cand_exit` 是 **3**，而用户从 `run` 看到的是 **0**。

调研的原话是「同一个模块里两个函数对同一输入给相反的码」。已统一到 `aggregate()`，
`combine_all` / `exit_code` 从 cli 的导入里删除。

### 顺带清掉死代码
`_cmd_ledger` 的 `return` 之后还有一段重复粘贴的分支（含一处把「有结论且为否」
错标成 3），不可达且语义错，删除。

### 退出码 2 改名
`EXIT_USAGE` → `EXIT_TOOL_ERROR`（旧名保留为别名）。2 不只在「用法错」时出现，
叫 usage 会让人以为「重试就好」——调研里三家工具对 2 的用法也都不叫 usage。

142 测试（新增：run 与旧映射必须给出不同结论，证明分歧真实存在且已消除）。

## 0.30.0 —— 2026-11-27

### 退出码真值表：`PASS + SKIP` 曾返回 3
四值合成用的是 worst-of 排名（pass<skip<unknown<fail）。于是只要有一条规则
「平台不适用」（SKIP），整批就会被合成 SKIP → 退出码 3（未完成）。

但「不适用的规则被跳过、适用的都过了」不是「没做完」。真值表测试立刻抓到了这一格。

改成显式优先级，不靠 rank 比较：

```
FAIL（有阻断）> UNKNOWN（有判不了）> PASS（其余都过）> 全 SKIP（一条没判）
```

12 格组合全部固定成断言，其中包括：
- `PASS + SKIP → 0`（本轮修的）
- `PASS + UNKNOWN → 3`（判不了的部分必须让整批不通过）
- `FAIL + UNKNOWN → 1`（失败优先于未决）

141 测试。

## 0.29.0 —— 2026-11-27

### `--rule` 被 argparse 当成了 `--rules` 的缩写
上一轮我执行 `baseline-write ... --rule g15.index-bijection`，它成功退出、写出 0 个键。
查下去不是「参数没校验」，而是 **argparse 的长参数缩写**：`--rule` 是 `--rules` 的合法前缀，
于是 `--rules` 的值被设成 `g15.index-bijection`——一个不存在的目录，规则集为空，
基线自然是空的，而退出码仍是 0。

两处修改：
- 主解析器与**每个**子解析器都关掉 `allow_abbrev`（父级设置不会继承给子解析器）；
  现在同样的命令直接 `error: unrecognized arguments` + exit 2。
- `baseline-write` 拒绝写入 0 个键（`--allow-empty` 才放行）：
  空基线几乎总是参数或路径写错，不该算成功。

139 测试（新增 2 个：缩写必须报错、空基线必须拒绝）。

## 0.28.0 —— 2026-11-27

### 行号不该进文件级判据的基线键
昨天刚给 warn 加了封存，键是 `规则|路径|行号`。存量封存调研指出这是**最脆的一种**键：
顶部插一行，606 条 warn 的键全失效。而「文档是否登记进索引」本质是**文件级布尔事实**，
用行号建模属粒度错误。

新增规则子句 `granularity line|file`（默认 line）。`file` 时基线键为 `规则|路径|0`：

```
g15.index-bijection|docs/INDEX.md|0          ← 不带行号
```

实测 allin：606 条 warn → 595 个文件级键（同一文件的多条合并）。
测试直接在仓库顶部插一行，断言键集不变。

### 已知缺口（调研给的，本轮未做）
- 行级判据仍用行号键，SonarQube 那套「行内容哈希 + 五级回退」没实现；
- warn 封存还没有计数上限（ESLint 的 `path→rule→count`）与到期字段。

137 测试。

## 0.27.0 —— 2026-11-27

### warn 也能封存了
`--baseline` 原先只封存 blocking 发现。g15 在 allin 上有 606 条存量 warn，
每次跑都刷屏——**等于没报**。现在基线键同时覆盖 findings 与 warned：

```
baseline: 606 条 warn 已封存（存量不计入报告）
```

### 顺带修掉一个假信号
用 `--rule` 只跑一条规则时，基线里其它规则的键被算成「已修复」，报出 `-fixed 1679`。
基线比较现在只覆盖**本次实际运行的规则**，未参与的规则数与条数分开打印。

键仍是 `规则|路径|行号`，有意不用内容摘要——一次格式化会让所有存量变「新增」。
代价是「同一条问题上移几行」会被当新增，这个缺陷已知且写在 `baseline.py` 顶部。

135 测试（新增：未运行的规则不得计入已修复）。

## 0.26.0 —— 2026-11-27

### allin 的 624 条里，只有 0 条是真的
上一轮把 allin 的分级改完还剩 30 条阻断。逐条看，**没有一条是真实死链**：

| 原因 | 数量 | 处理 |
|---|---|---|
| 索引链的是 `.yaml/.json/.html`（非文档） | 16 | `md-links(md)`：只比 `.md` 目标 |
| 索引链的是目录（`docs/记录`） | 若干 | 同上，被扩展名过滤掉 |
| 同一文档列在两个分区 | 13 | `F-BIJ-DUP` 降为 warning（Sphinx 对多 toctree 只打 INFO） |
| 索引指回自身 | 1 | `md-links(md, noself)` 忽略自引用 |

最终 allin：**blocking 0**，全部转为 warn 或不再计入。

### 值得记的
问题不在「判据太严」，而在**右集合的口径错了**：右侧只有 `*.md`，左侧却是全部链接，
两边根本不是同一个集合。这种错误的表现是「命中率 85.8%」，看起来像数据脏，
实际是**分母定义不一致**。

135 测试 / 34 例自测。

## 0.25.0 —— 2026-11-27

### 624 条命中全来自一个仓
上一轮 `exposure` 报 g15 命中率 85.8%（624/727）。逐仓拆开看：**727 个可配对项全在 `allin` 一个仓**，
其余 34 个有 docs 的仓 examined 为 0（它们没有 `docs/INDEX.md`）。

也就是说那个 85.8% 不是「普遍欠账」，是**一个仓的欠账被汇总成了全局比率**。
汇总数字掩盖了样本分布——这是同一个坑的第三次（前两次是 void 与部分结果）。

### 按方向分级
`g15.index-bijection` 的两个方向原来都阻断。依据文档索引检查调研：
- MkDocs 对「文件未进 nav」只给 warning，Sphinx 对不可达文件也是 warning（`orphan` 可豁免）；
- 而**断链**（索引指向不存在的文件）默认就是 error。

改后：右侧多出（孤儿页）= warning；左侧多出（断链）= blocking。
allin 上从「624 条全红」变成「30 条阻断 + 约 594 条 warn」，阻断项正好是需要动手删索引的那批。

自测与单测都立刻发现了这次行为变化（期望 FAIL 的用例变成 pass）——用例起了作用。

135 测试 / 34 例自测（invalid 22 / valid 12）。

## 0.24.0 —— 2026-11-27

### 部分结果必须说出来
上一版 `exposure --fleet` 有 7 个仓跑超时，被**直接丢弃**，汇总里看不出来——
「曝光 38」于是变成虚假精确：读者无从判断它是全量还是残缺的。

现在：
- 每仓走子进程 + `--timeout`（默认 120s），超时/崩溃/输出无法解析都记入「未纳入」；
- 汇总首行写 `纳入 X/Y 个仓`，下面列出被丢弃的仓及原因；
- 有仓未纳入时**默认返回 2**（结论不覆盖整批），确要放行用 `--allow-partial`；
- 单仓失败不再拖垮整次统计（原来一个异常就整批 return）。

### 分母单位必须与命中单位一致
首轮全量统计出现 **py.imports 命中率 263%**——分母按「文件数」、命中按「导入条数」。
现改为：导入判据按导入条数、语法判据按行数。这类错误不会报错，只会给出荒谬的比率。

顺带修：`--json` 输出里混进了一行中文提示（跳过 experimental），导致机器解析失败。
提示改走 stderr。

135 个测试（新增：超时仓必须出现在「未纳入」里且退出码非 0）。

## 0.23.0 —— 2026-11-27

### `govrule exposure`：给「零命中」配分母
跨仓汇总每条规则的 `examined`（看过多少条）与命中数，输出转正/退场判定。

顺带补齐了结构化断言的曝光量（`all_resolve` / `all_match` / `python_ok` 原先不报），
现在 10 条规则都有分母。

### 我写的转正判据方向是反的
上一版规则头写：「曝光 ≥1000 或命中 ≥3 → 升 active」。调研指出这是错的：

- 1000 次零命中证明的是「发生率 < 0.3%」，那是**退场**证据；
- 按这个 OR 逻辑，越证明它不命中，越应该默认跑——完全反了。

改成两个方向分开：
- **升 active 只由真实命中触发**（≥1 真阳 + ≥2 独立来源）；
- **退场由「零命中 + 足够样本」触发**：n ≥ 3/p0（warn 假定 p0=1% ⇒ n≥300）；
- 曝光量只决定「能不能下结论」，**不是转正理由**。

`speed`：这条错误的代价是零——规则还没升过 active；但它会被记住，因为
它属于「机制看起来完备、方向却是反的」那类问题，比缺功能更难发现。

### 实测：g03b 的曝光量只有 38
78 个仓跑下来，累计可解码片段 **38**、命中 0。零命中要支撑「发生率 <1%」需要 300 次曝光，
**差近 8 倍**——所以它现在的结论只能是「样本不足」，不是「无害」。

顺带发现：`run --json` 原先不含 `examined`，统计全是 0（已补）；并加了 `run --rule X`
按规则过滤，单规则统计不必跑全部。

134 个测试（新增 4 个：曝光统计、退场证据、样本不足、真实命中）。

## 0.22.1 —— 2026-11-27

### 调研纠正了我给 g03b 的理由
原先写「解码会放大误报」，把它降成 warn 并设为 experimental。规则存废调研实算后：
- 全语料只有 **97** 个片段能解码成含 `ghp_`/`AKIA` 的文本，候选分母 899365，**零命中**；
- 零命中下误报率的 95% 上界约 **3%**——风险其实很小。

所以真实理由不是「会误报」，而是**还没观测到价值 + 要付 +2.2% 代价**。规则头已改写，
并补上退出条件：曝光 ≥1000 片段或命中 ≥3 次真实事件 → 升 active；
连续两个发布周期零真命中 → 标 deprecated（保留能力、不删规则）。

### 新增曝光量（examined）
零命中没有分母就没有意义。`RuleResult.extracted` 记录「看过多少条」，
汇总行输出 `examined N`——**即使是 0 也打**：「0 次曝光」和「10 万次曝光零命中」是两件事。

130 个测试。

## 0.22.0 —— 2026-11-27

### 回答一个反向问题：要不要删掉一条规则
`g03b.encoded-credentials`（base64 凭据）实测数据：

| 指标 | 值 |
|---|---|
| 78 个仓命中 | **0** |
| 耗时代价 | +0.10s / +2.2%（allin 仓） |
| 自测 | 1 正例 + 1 反例，都能过 |

删掉会丢掉能力（base64 是真实存在的绕过手法），常驻又要付代价。选了第三条路：
新增 `status experimental` —— **默认不跑，需要时 `--include-experimental`**。

不静默跳过：汇总前会打一行「跳过 experimental：g03b…」，否则读者看到「9 rule(s)」
而目录里有 10 个文件，会以为漏了。

129 个测试（新增 2 个：默认跳过 / 显式开启）。

## 0.21.1 —— 2026-11-27

`govrule map` 抓到新规则 `g03b.encoded-credentials` 没有可比性声明——自己的门禁先发现了自己的疏漏。
已补：`ref: none` / `comparable: false`，并写明它是**超出参照**的补充（参照实现不解 base64）。

## 0.21.0 —— 2026-11-27

### base64 编码的凭据：能力常备、默认 warn
`text-lines(base64)` 先解码再走原正则；新规则 `g03b.encoded-credentials`（`F-CREDENTIAL-B64`, **warn**）。

取舍依据（混淆凭据调研）：
- gitleaks 的 `--max-decode-depth` **默认 0（关）**；
- trufflehog 的解码**默认开、无开关**；
- 误报控制逻辑一致：**解码不引入新判据，只扩大原判据的输入面**。
我们取中间：能常备，但降级 warn——解码会放大误报，不该直接阻断。

只解一层：多层解码收益边际，误报陡增。

### 边界收敛
| 形态 | 结论 |
|---|---|
| 注释 | 能检出（正例，锁行为） |
| 拼接 | **三家都不抓 → 记为边界** |
| 跨行 | 同为边界（gitleaks 靠多行正则，我们按设计不做） |
| base64 | **已实现**（原为边界） |

已知边界从 3 条降到 2 条。33 例自测（invalid 22 / valid 11）、127 测试。

## 0.20.0 —— 2026-11-27

### 把「检不出」写成条目，而不是留白
自测新增 `known_gap: true`：期望**不**被检出的样例，单独统计、单独列。

为什么需要它：没有用例的地方，看起来和「没想到」一样。写下来之后边界是可见的，
而且一旦哪天真的检出了，这条会变成 `unexpected` 报错——边界移动也会被记录。

g03 的四个上下文形态，实测结果：

| 形态 | 结果 |
|---|---|
| 出现在注释里 | **能检出**（改成正例，与 gitleaks 一致） |
| 拆段拼接 `PREFIX + "..."` | 检不出（已知边界） |
| 跨行断开 | 检不出（已知边界） |
| base64 编码 | 检不出（已知边界） |

注释那条我原以为是缺口，实测能抓到——所以它现在是第 21 条正例，不是边界。

32 例自测：invalid 21 / valid 11 / 已知边界 3。

## 0.19.2 —— 2026-11-27

### 引用语境这条豁免，参照实现不认
0.19.1 给 g03 加了 `quotation` 豁免（docs/记录、CHANGELOG 里的命中降级为 warn），
但我们自己的规则豁免，不代表参照门禁也豁免——它照拦不误。

结论：该改的不是规则，是**文档本身**。调研笔记里 14 处完整形态的合成密钥
（`AKIA…`、`xoxb-…`）已截断成 `AKIA…XXXX` 形式。引文的价值不依赖那几位字符。

这条也说明：`quotation` 豁免有存在价值（真凭据贴进记录仍看得见 warn），
但**不能指望它让仓库通过参照门禁**。

## 0.19.1 —— 2026-11-27

按检测器验证调研把 g03 的样本补齐到**形态矩阵**：每种供应商前缀各一条正例，
外加两条反例。正例从 20 个变 20+4，反例 6→8。

### 矩阵立刻抓到一条误报
反例 `AWS_KEY=AKIA…MPLE`（AWS 官方示例密钥）原先被我们判成真泄漏。
gitleaks 的白名单正是 `.+EXAMPLE$`。已补进 `placeholder` 豁免。

这条正是调研说的：**正例是硬门槛，反例只是惯例**——而惯例缺失时，误报没人发现。

### 引用语境
调研笔记引用了 gitleaks 的合成 key（`AKIA…OLIB`），被我们自己判红。
新增 `quotation` 豁免：`docs/记录/`、`docs/历史/`、`CHANGELOG.md` 里的命中降级为 warn
（**不是豁免**：真凭据贴进这些文件仍然看得见）。

28 例自测（invalid 20 / valid 8）。

## 0.19.0 —— 2026-11-27

### 承认一类判据在语料上不可能对齐
g03（凭据扫描）的「两边都报同一处」永远是 0——那要求仓里**真的**有泄漏凭据。
让它一直挂着「未解释漏报」是自欺，改成 `evidence: fixture`：

- 必须有一条能红的自测样例（证明判据真的会报）；
- 必须有足够多的「两边都空」的仓（证明不误报）；
- 不再要求对齐。

映射表里 g03 现在显示为「样本」，与「可比/部分」并列——三种证据强度分开写，
不混成一个「已验证」。

124 个测试（新增 2 个：fixture 规则无样例必须 HOLD / 有样例且干净仓够则放行）。

## 0.18.0 —— 2026-11-27

### 调研发现的真问题：分类不稳定，不是缺字段
失败记账调研直接查了台账，发现比「void 没写原因」更糟的事：

- `control.exit==2` 共 144 条，其中 **70 条被记成「有效」**（旧版本写入时默认 True）。
- 那 70 条全是 `findings=0` 却 `diverged=true` 的记录——**纯假分歧**。
- 剔掉后整体分歧率从 67.2% 降到 52.8%，**14.4 个百分点是记账错误贡献的**。

修法：`control.exit` 是唯一事实源，载入时**覆盖**存下来的 `control_ok`，不再信任旧字段。

### 修完立刻变成 HOLD
作废从 74 涨到 144，有效率 87% → **74%**，跌破 80% 门槛。
这不是回归，是把原先藏起来的坏账认了出来。**被拦下的是证据本身，不是程序。**

### 因此重建台账
旧台账里 26% 的记录来自一条写错的参照命令（MSYS 路径传给 Windows 解释器），
它们不能算证据。用正确命令重跑全部 78 个工作树（g01/g03 全量，g13/g19 限有 docs 的仓）。

### 重建结果（212 条）
| 规则 | 可比 | 对上 | 两边都空 | 漏报 |
|---|---|---|---|---|
| g01.dead-root | 是 | 31 | 20 | 22（差异类已登记） |
| g03.credentials | 是 | 0 | 61 | 11（同上） |
| g13.docs-ext | 是 | 1 | 27 | 0 |
| g19（合并） | 部分 | 8 | 10 | 16（path-ref，已声明不覆盖） |

作废 **0**、有效率 **100%**。修好参照命令后，作废从 144 掉到 0——
这反过来证明那 144 条确实全是命令写错，与判据无关。

122 个测试（新增：旧记录 exit 2 必须按作废处理）。

## 0.17.0 —— 2026-11-27

### 作废记录不再是黑箱
`void` 现在带原因：`usage`（配置错）/ `timeout` / `env`（依赖缺失）。
老记录没有该字段，按 `control.exit` 反推（记了退出码，不算臆测）。

实测 559 条里 74 条作废，**全部是 `usage`**——我把 MSYS 路径传给了 Windows 解释器。
不是环境故障，是我自己写错了命令。

### 两档处理
- **历史**的配置错误只提示（那时确实错了，也已经改了）；不会永远拖着放行。
- **最近 20 条**里若再出现配置错误 → 直接 HOLD：那说明现在的 harness 是坏的。
- 新增 `有效率`（默认要求 ≥80%）：作废太多等于证据基础被掏空。

121 个测试（新增 2 个：退出码→原因映射、正常跑完不算作废）。

## 0.16.1 —— 2026-11-27

按 `docs/记录/2026-11-27-豁免治理调研笔记.md` 收紧差异类，三条都不是我原来那样的：

- **到期日上限 90 天**。原来我写 `2027-06-30`（215 天后）——等于没有。新规则立刻把它判红。
- **抽样从台账里数，不用手写清单**。手写清单不会随记录增长，等于「写一次永久达标」。
- **规则级豁免要 5 个不同仓**（AICPA/FRC 对周频控制的样本下限是 5–9）；
  逐条标注的类仍只要 `min_samples`。

### 调研的关键否证
**静态分析工具侧「抑制项按时间过期」零先例**：SonarQube / ESLint / Semgrep / GitHub code scanning
都没有有效期字段。ESLint 的 `reportUnusedDisableDirectives` 是**因果失效**（问题没了才报），
不是**时间失效**。所以这个洞业界没有现成机制可抄，只能自己堵——这也是我把 90 天上限写死的原因。

另：NIST 800-37r2 允许「无到期日 + 持续监控」作为并列路径（`ongoing authorization`）。
本仓暂不做 continuous 模式（影子比对还不是每次全量跑），留作二期。

119 个测试（差异类用例扩到 5 个：缺理由 / 抽样不足 / 过期 / 到期太远 / 有效）。

## 0.16.0 —— 2026-11-27

### 差异类不再是免死金牌
`shadow-classes.yml` 的每个类现在必须写齐三样，缺任一项该类即失效，
挂在它名下的漏报重新变回「未解释」：

- `reason`：为什么这个方向的差异可接受；
- `min_samples` + `samples`：至少被几个不同仓印证过；
- `expires`：到期日。过期即失效，逼着复核。

只有**被引用**的类才需要满足这些（未被引用的只提示「未使用」，不参与判定）。

### 这条规则立刻抓到了我自己的一个错误
之前把 allin-governance / pluginplayer 的 g03 漏报标成 `REF_SCANS_MACHINE`
（"参照扫本机明文"），但复核发现那 12+1 条其实是**参照在报自己的测试夹具**。
正确的类是 `REF_SELF_TEST_FIXTURES`。已重新标注并删除那个被误用的类。

### 现状
差异类 2 个（各有 3 / 2 个抽样），未解释漏报 0，有实据的仓 34，放行。
117 个测试（新增 3 个：抽样不足 / 过期 / 有效类）。

## 0.15.1 —— 2026-11-27

把影子台账的判定从「逐条标注」改成「按规则声明差异类」——逐条标注挡不住
「每次全量跑都会把标注覆盖掉」，这是被现实教育的一课。

- 映射表新增 `known_miss_classes`：该规则的差异整体归入已登记的差异类（附抽样证据）。
- 新增 `comparable: partial` + `covers` / `missing`：参照一条门禁管三件事时，
  精确声明我们覆盖了哪几类。实测参照 g19 除链接与命令目标，还判**裸路径引用**
  （正文提到的 `scripts/x.py`），且多在 CHANGELOG 里指历史文件——噪声极高，本仓不做。
- 只有登记为 `comparable: true|partial` 的规则参与漏报判定；其余（如 g05）
  根本不该拿去做影子比对。

### 台账（556 条）
未解释漏报 **0**；有实据的仓 **34**；部分可比规则另有 32 条漏报（属 path-ref，已声明不覆盖）。
g03 的对齐证据来自「62 个仓两边都没报 + 自测证明它能红」——这是**无假阳性证据**，
不是「等价性证明」，台账里分开统计，不混为一谈。

## 0.15.0 —— 2026-11-27

### 新增：`md-commands()` + `g19.command-targets`
文档里的命令是**可执行的承诺**。链接检查只能发现 `[x](y)` 断了，发现不了
「README 让你跑 `node src/cli.mjs`，而那个文件早改名了」。

抽取口径（窄）：围栏代码块里、以白名单命令开头（node/python/bash/…）或 `./script`，
第二个 token 必须像路径；`$VAR`、`<placeholder>`、`npm run <script>`、`/dev/null`、URL 一律跳过。

**不按语言标注过滤**：参照实现连 ```python 块里的 docstring 示例都认
（实测 bloodmusic `python album_generator.py` 就在 python 块里），按语言过滤会漏。

### 解析基准：两种都试，都不存在才算错
同一个仓里两种写法并存：`tools/gate/run.ts` 从仓根写，`album_generator.py` 相对文档目录写。
基准猜错就会把「猜错」当成「文件不存在」（实测本仓一次冒出 7 条假红）。

### 实测（bloodmusic）
参照找到的 20 条**全部**命中（`only_ref=0`），本仓另多 5 条：其中 2 条是嵌套 README 里
指向不存在的测试脚本，参照只扫了根 README。方向是我们更严。

### 台账现状（516 条）
| 规则（口径） | 可比 | 对上 | 两边都空 | 未解释漏报 |
|---|---|---|---|---|
| g01.dead-root | 是 | 32 | 20 | 23（已登记差异类） |
| g03.credentials | 是 | 0 | 60 | 8 |
| g13.docs-ext | 是 | 1 | 28 | 0 |
| g19 两条合并 | 是 | 8 | 18 | 20 |
| g15.index-bijection | 否 | — | — | — |

`ledger` 仍 HOLD：g03 无对齐证据（只在有真实泄漏的仓上才可能对齐），
g19 合并口径还有 20 条未解释漏报。**这两条都不该现在放行。**

### 顺带修
`all_resolve` 的诊断码写死为 `F-LINK-MISSING`，导致新规则声明 `F-CMD-TARGET` 却输出旧码。
现在诊断码取规则声明——同一条断言服务多条规则时，码不能由断言决定。

## 0.14.0 —— 2026-11-27

把影子比对从「只跑 g01」扩到多判据，途中修掉三个会让比对失真的缺陷。

### 修：比对器三处失真
- **文件级行号两侧习惯不同**：参照写 `line 0`，本仓写 `line 1`。
  实测 bloodmusic g13：两边各 6 条、位置一一对应，却算出 `agree=0 / only_dsl=6 / only_ref=6`。
  现在统一折到 `>=1`。
- **参照侧以 2 退出（用法错误/依赖缺失）被当成有效运行**：现在记 `void`。
- **输出把参照退出码打成 candidate**：`candidate_exit=2` 实际是参照的码，一直看错。

### 新增：`govrule map`（规则 ↔ 参照的可比性声明）
`evidence/reference-map.yml` 给每条规则声明 `ref` / `comparable` / 阈值。
静态校验，不等观测到分歧才发现不一致：声明了 `threshold` 就必须与规则正文一致
（阈值单点定义，不能两处各写一份）。

**首个结论：`g05.big-file` 不可比。** 参照 g05 是仓库卫生（root 文件 / gitignore 覆盖 /
被跟踪产物），我们的是大文件阈值（5242880 字节）。编号相同，判据不同——
拿它们比对得到的"分歧"全是假信号。

### 台账现状（260 条记录，这才是真话）
| 规则 | 可比 | 有实据仓 | 说明 |
|---|---|---|---|
| g01.dead-root | 是 | **32** | 唯一真正验证过的判据 |
| g03.credentials | 是 | **0** | 只在 3 个仓上比过，**零重合**：我方 2 条、参照 12 条，位置无一相同 |
| g13.docs-ext | 是 | 1 | bloodmusic 上 6 条完全对齐（修好行号归一后） |
| g15.index-bijection | 否 | — | 参照用 baseline 冻结全部既有命中，无从对齐 |
| g19.links-resolve | 是 | **0** | 参照还检查代码段里的命令目标（bloodmusic 一次 20 条），我方只解析链接 |

**结论：`ledger` 现在会 HOLD**，因为它要求每条可比规则都有实据，而 g03 / g19 没有。
这不是缺陷没修完，是**它们确实还没被验证过**——之前的「32/10 放行」被 g01 一条撑起来了。

### 新增：按规则记账与「每条可比规则都要有证据」
- 台账记录增加 `rule` 字段，旧的 g01 记录按事实归属回填。
- `ledger` 输出按规则汇总，并要求**每条可比规则**至少有 N 个「有实据的仓」：
  g01 有 30 个仓有实据，不代表 g13 被验证过。

## 0.13.0 —— 2026-11-27

### 修：影子比对抓到的一个真漏报
g01 的正则是 `[A-Za-z]:[\/]`（分隔符只认一个），JS 里 `<F_DRIVE>/Libre\program` 这类
**双反斜杠**路径匹配不到；更糟的是当时还有一条 `exempt escape` 把含 `\` 的行整条放过。
两处叠加，这类路径从来没被看见过。现在：正则改 `[\/]+`，删掉 `escape` 豁免，
并按参照实现补了 `fixture` 豁免（测试夹具降级为 warn）。

### 新增：`govrule ledger`
影子台账的放行判据。两条硬约束：
- **零未解释漏报**：漏报（`only_ref>0`）必须对应 `evidence/shadow-classes.yml` 里登记过的差异类；
- **按仓计数，不按次数**：只有「两边都命中过」的仓才算证据。空跑记录再多也不能凑数——
  这和「零对象不等于零违规」是同一条原则。

`shadow --note class:<ID>` 用于在台账里标注差异类。首版登记两类：
`LIVE_MACHINE_PATH`（参照判所有机器路径，本仓只判死根——按参照口径 allin 会有 145 条命中，
那种判据会被直接关掉）与 `REF_COUNTS_MARKDOWN`（文档类计入口径差异）。

### 修：`is-dead` 两处会让结论反过来
- **路径抽取贪婪**：`[^\s...]` 一口气吃到中文标点后，`<G_DRIVE>/local\D20，D&D）` 的父目录算成
  `G:`，活路径被判「不dead」。
- **分隔符没折叠**：`<G_DRIVE>/local` 归一化成 `<G_DRIVE>//local`，`isdir` 返回 False，**活路径被判死根**
  （假阳性方向，比漏报更伤——它会凭空造出违规）。
两处都在本次影子比对里暴露。现改为只吃路径形状字符 + 折叠连续分隔符。

### 台账结果（79 条记录，单进程重建）
- 未解释漏报 **0**；有实据的仓 **26**（要求 ≥10）；空跑 45 条（只入账、不进分母）。
- 漏报全部落在 `LIVE_MACHINE_PATH`：**基于 5 个仓抽样确认 + 规则口径差异**（本仓只判死根），
  不是逐条人工核对——这条写在这里，免得后人把它当成「已验证一致」。

### 决策记录
- **不放宽 g01 去凑零分歧**：实测按参照口径会产生 145 条命中，属于「误报一次即废」的
  典型失败模式。差异登记在案，方向由 g20 负责。
- **`tools/archive/**` 不再整体排除**：参照会扫它，排除等于主动制造漏报。

## 0.12.1 —— 2026-11-27

修 0.12.0 带进仓的一个事故：**自测夹具里的坏串被本仓自己的门禁当成了违规**。

- 夹具改成占位符（`${DRIVE}` / `${TOKEN_PREFIX}`），写出临时文件时才展开；
  仓库里不再存在真实形态的坏串。
- 凭证前缀拆写（`"g" + "hp_"`），避免 g03 扫源码时命中。

### 一条流程教训（写进 README，避免重犯）
骨架门禁扫的是**已提交内容**（`git ls-files`），不是工作区。所以「本地跑绿」不等于
「提交后也绿」——0.12.0 就是这么把两条红带进 main 的。改完夹具要**先提交再复跑门禁**。

## 0.12.0 —— 2026-11-27

按 `docs/记录/2026-11-27-规则自测调研笔记.md` 把 selftest 补到「能证明判据有效」的强度。

### 新增
- **valid 用例**（`expect: pass`）：反方向证明——防「永远红」的规则。
  Semgrep Registry 的准入是「≥1 true positive + ≥1 true negative」，我们照此。
  现有 20 例：invalid 15 / valid 5。
- **`line` 断言**：诊断码对了但位置错了也算失败（抄 ESLint RuleTester 的 `line`/`column`）。
- **覆盖缺口检查**（`--require-all`，默认开）：规则目录里每条规则都必须有用例，
  否则在 manifest 的 `skip_rules` 里写明理由。只跑一半规则的自测不算自测。
- **失败四分类**：`missing`（规则不存在）/ `unexpected-pass`（没红）/ `wrong-code`（红错地方）/
  `wrong-location`（位置错）/ `not-run`（空跑）。

### 行为变更
- selftest 失败退出码从 `1` 改为 **`2`**：自测失败是 harness 的配置问题，
  不是被检仓的违规，不能和 `run` 的「有违规」混成同一个码（抄 pytest 区分 5 与 1 的思路）。

110 个测试。

## 0.11.0 —— 2026-11-27

### 新增：`govrule selftest`
证明**每条判据在坏输入下真的会红**。规则「跑绿」有两种可能——判据成立，或者判据根本没生效；
后者在门禁里是最贵的错误：它让人以为有保护，实际上没有。

每条用例断言三件事：
1. 判定必须是 `FAIL`（不是 PASS、不是 UNKNOWN）；
2. 必须出现预期诊断码（红了但红错地方也算失败）；
3. `scanned > 0`（样例被真的扫到）。

防空跑：用例文件为空、规则找不到、样例文件没被扫到，一律失败——
「零用例即通过」是这类工具最常见的假绿来源。

### 落地
`selftest/cases.yml` 12 例，覆盖主规则 8 条 + external 4 条（yaml 子集、g14、g16、g18）。

### 台账现状（516 条）
| 规则（口径） | 可比 | 对上 | 两边都空 | 未解释漏报 |
|---|---|---|---|---|
| g01.dead-root | 是 | 32 | 20 | 23（已登记差异类） |
| g03.credentials | 是 | 0 | 60 | 8 |
| g13.docs-ext | 是 | 1 | 28 | 0 |
| g19 两条合并 | 是 | 8 | 18 | 20 |
| g15.index-bijection | 否 | — | — | — |

`ledger` 仍 HOLD：g03 无对齐证据（只在有真实泄漏的仓上才可能对齐），
g19 合并口径还有 20 条未解释漏报。**这两条都不该现在放行。**

### 顺带修一个隐患
`siblings()` 在 root 不在发布区时会退化成「列出 root 的整个父目录」——
实测把临时目录当 root 时报出 **32,493 条**未登记。现在超过 500 个目录即视为不适用，
返回空集让判据落 UNKNOWN，而不是刷屏。

109 个测试（新增 3 个测 harness 自身：死规则、错码、空用例）。

## 0.10.1 —— 2026-11-27

按 `docs/记录/2026-11-27-文本比对与路径调研笔记.md` 修三处，其中一处会造成**假 PASS**：

- **`Repo.read()` 改严格解码**（`utf-8-sig`，失败返回 `None`）。原先是 `errors="replace"`：
  两份都以 GBK 编码的文本会解成**同样的乱码**，于是「内容一致」被判为真。
  读不出来是判不了，不是通过。
- **BOM 显式剥离**（`utf-8-sig`）。此前只是侥幸没炸：`strip()` 不去 U+FEFF，
  只因标记必须先于正文，BOM 才没进块。
- **`path_exists` 改三态**：官方文档明说 `Path.exists()` 的 `False` 混了
  「不存在 / 不可访问 / 非法名」三种情况。现在不存在判 `F-PATH-MISSING`（FAIL），
  其余判 UNKNOWN。

### 口径声明（调研的结论，必须写明）
**标记块的从严处理是我们自己定的**：Ansible 缺标记就插入、conda 就追加、Salt 默认静默不动——
没有一家把「两个标记都缺失」当错误。我们对缺失/重复/嵌套一律判红，理由是受管区界定不清时
「内容一致」无从谈起。后人若要把它改成容忍，请先读这条。

106 个测试。

## 0.10.0 —— 2026-11-27

### 新增
- **`same_block(源, 副本[, 标记])`**：按 BEGIN/END 标记截取受管块，**去缩进后逐行比对**。
  标记缺失 / 重复 / 嵌套各判 `F-BLOCK-MARKER`，内容不一致判 `F-BLOCK-MISMATCH`。
  - 标记允许**与正文同行**（allin 的真实写法是 `<!-- GOVERNANCE:BEGIN -->【铁律】…`）。
  - 只认带注释前缀的标记（`<!--` / `#` / `//`）：散文里提到 `GOVERNANCE:BEGIN/END` 不算标记。
- **`path_exists(绝对路径)`**：机器事实断言。相对路径判 UNKNOWN（仓内事实交给 `files()`）。
- g16 落地：对 allin 的三份治理段副本跑通（源 ⇄ bundle ⇄ 归档，68 行逐行一致）。

### 取舍（写在明处）
比对**故意不比较缩进**：同一段 Markdown 嵌在不同 YAML 层级里，相对缩进会被重排
（实测源与归档副本同一行列号差 10）。保留缩进会把重排判成内容差异，是误报；
代价是**缩进变化不再被这条判据发现**。

### g20 的结论：不做
调研后确认 `path_exists` 不足以表达 g20：g20 要把**行内正则捕获到的路径**拿去查文件系统，
而本 DSL 的 `matches` 只返回布尔，没有捕获绑定。这属于语言特性（let-binding），
不是加个断言能补的，因此不虚报覆盖。

103 个测试。

## 0.9.3 —— 2026-11-27

按 RFC 9535 收紧查询语法（此前是「宽进」的方言）：

- **名字只允许** `ALPHA / _ / 非 ASCII` 开头，后接字母/数字/下划线/非 ASCII。
  `a-b`、`a b` 现在直接拒绝 —— 原先会被当成合法名字去查，查不到时表现为「落空」，
  错误信息指向台账而不是查询本身。
- **下标禁前导零**：`a[01]` 拒绝（RFC 的 `index-selector` 只认 `0` 或非零开头）。
- 中文名字仍然合法（RFC 把 `%x80-D7FF` 列入 name-first）。

95 个测试。

## 0.9.2 —— 2026-11-27

按 `docs/记录/2026-11-27-路径查询调研笔记.md` 修两处**会崩的**缺陷与三处口径：

- **900 层嵌套抛 `RecursionError` 并穿透成裸 traceback**：`_yaml_expect` 只捕获
  `(YamlError, QueryError)`，而 `RecursionError` 是 `RuntimeError` 子类，直接漏到 CLI。
  现在 `parse_all` 统一转成 `YamlError`（带深度上限 200），断言层再兜一层。
- **查询结果数无上限**：`xs[*].id` 在 20 万元素上返回 20 万项。加 `MAX_RESULTS = 10000`，
  超限抛 `QueryError` —— 上限该在断言层，解析层不该背这个债。
- **`$` 前缀可省**：RFC 9535 要求 `$.` 开头，kubectl 明确允许省略。我们接受两种写法，
  并在文档里标明这是方言而非 RFC 原文。
- 补充两条硬约定：通配对**对象**展开时顺序不作保证（RFC §2.3.2.2）；`all` 空集为真
  （jq 明文），但「查不到」仍单列 FAIL —— 判据要区分「没有不合规」与「根本没查到」。

92 个测试。

## 0.9.1 —— 2026-11-27

### 新增
- **`siblings()` 抽取器**：列出发布区（根目录的父目录）里的 **git 工作树**。
  这是本项目唯一越出仓根的读取，理由：g17 判的「本地检出是否已登记」，对象天然在仓外。
  只读目录名，不递归、不读内容；非 git 目录不算（数据目录不是登记对象）。
- **`covers(universe..., required)` 断言**：后者每个元素都必须出现在前者里。
  单方向，不是双射——登记表本来就该多于本地实存。
- `yaml-query(模式, 查询[, 变换])` 抽取器，支持 `basename` 变换。
- **g17 落地**：登记表按「id 或 path 的目录名」两种身份判定（公共核 g17 的实际口径），
  对真实发布区跑通——78 个工作树全部覆盖，**与公共核报出的「78 已登记」数字一致**。

### 覆盖率
15 → **16/20**（g17 ✅；g14 为结构面 ◐）。

### 已知缺口
未建模 g17 的 declared-gap 机制（当前无需要声明的缺口，故不影响判定）。

89 个测试。

## 0.9.0 —— 2026-11-27

### 新增：结构化查询 `yaml_expect(path, 查询, /正则/)`
在已解析的台账里取深层值。语法是 **JSONPath（RFC 9535）的极小子集**，不自己发明：
`a.b`（name selector）、`[0]`（index selector）、`[*]`（wildcard selector）。

显式拒绝：递归下降 `..`、过滤表达式、切片、联合、引号名。`..` 在 RFC 里有，
但语义最容易写错且开销不设上限，收益不抵风险。

三条判据约定：
- **查不到 = FAIL**（前提不成立，多半是查询写错或台账改了结构）；
- **通配 = 全部满足**（all），不是「存在一个满足」；
- **命中不是标量 = FAIL**（说明查询少了一层）。

### 落地
- g14 的结构面对真实 preset 跑通：`[0].insert[0].id` = `preset-allin`，
  20 个插件 id 全部匹配标识符规则（`rules-external/allin/g14-preset-structure.rule`）。
- 覆盖率 14 → **15/20**（g14 为结构覆盖，不含与 bundle 的逐字一致性）。

85 个测试。

## 0.8.1 —— 2026-11-27

**更正 0.8.0 的一处虚报**，并修四个真实缺陷。调研（`docs/记录/2026-11-27-YAML调研笔记.md`）
指出：0.8.0 说的「278 份 100% 解析成功」只证明**没抛异常**，不证明**取值正确**。

### 修掉的四个缺陷
- **引号标量被二次解析**：`x: ""` 变成 `None`、`branch: "3.0"` 变成 `float`。违反 YAML §3.3.2
  （非 plain 标量只能是字符串）。真实台账 `radio.yaml:20` 已触发。
- **键后同缩进的块序列不被识别**：`ports:` 换行后 `- port:` 与键同列是合法 YAML，
  原先被切成两个文档 —— `docs[0] = {"ports": None}`，而 `yaml_ok` 照样通过（**假绿**）。
- **`- { id: ... }` 被当成「key: value」行**：流式映射整体被吞成 `{ id` 这样的键。
- **多行单引号标量不支持**：`tiering.yaml:239` 那种跨行引号直接报错崩掉。

另修：`<<` 报错用了未赋值的 `lineno`（抛 UnboundLocalError）、tab 报错行号恒为 0。

### 新的度量口径
改用**与 PyYAML 差分**，而不是「有没有抛异常」：
264/278 取值完全一致；6 份差异全部是 PyYAML 按 1.1 把 `on:` 解成 `True`（我们按 1.2 保持字符串）；
8 份 PyYAML 拒收（5 份用 `!!js` 自定义标签，1 份 plain scalar 规范上非法）。

78 个测试（新增 6 个回归用例，逐个对应上面四个缺陷）。

## 0.8.0 —— 2026-11-27

### 新增：YAML 子集解析器（`govrule/yamlite.py`）
零依赖读台账。子集：块映射/块序列、注释、引号标量、块标量（`|` `>` 与截断符）、
多行 plain 标量的续行、流式 `[]`/`{}`、多文档 `---`、YAML 1.2 core 的 null/bool/int/float。
**显式拒绝**：锚点 `&`、别名 `*`、合并键 `<<`、tab 缩进、标签与指令——遇到就报错，
不静默降级（读错一份台账会给出确定但错误的结论，比判 UNKNOWN 危险）。

### 实测（这是本题的关键证据）
三个仓共 **278 份真实 YAML**，子集解析成功 **278/278 = 100%**；
`allin` 全仓 252 份一次性扫完 0.74 s。失败过 6 份，修完才到 100%：
BOM 未剥、多行 plain 标量、`**加粗**` 被误判成别名。

### 新增断言
- `yaml_ok()`：scope 内 YAML 必须可解析（`F-YAML-BAD`）
- `yaml_fields(path, seq, "id,kind,...")`：台账必填字段（`F-LEDGER-FIELD`）
- `yaml_expiry(path, seq, "expires")`：到期日早于今天判红；`status: closed` 跳过（`F-EXPIRED` / `F-BAD-DATE`）
- `expiry_ok(csv, column)`：CSV 台账的同款判据

### 落地
- `g18` 对公共核真实台账跑通：6 条例外，字段完备、无过期。
- 覆盖率 13 → **14/20**。

72 个测试。

## 0.7.2 —— 2026-11-27

按 `docs/记录/2026-11-27-AST调研笔记.md` 更正三处，其中一处是**覆盖率虚报**：

- **`imports_resolve()` 不计入 g11**。它是 pyright `reportMissingImports` / pylint E0401
  一类的「模块能否解析」，而 F821 判的是「名字有没有绑定」——两件事正交。
  0.7.1 把它算作 g11 的部分覆盖，是错的；覆盖率 14/20 更正为 **13/20**。
- **按 bytes 解析源码**：`Repo.read()` 走 utf-8/replace，遇到 GBK 源码会把中文变成问号，
  等于在错误的内容上做语法检查。新增 `read_bytes()`，交给 `ast.parse` 走 PEP 263 编码探测；
  编码声明无法识别时出独立码 `F-PY-ENCODING`，不混进 `F-PY-SYNTAX`。
- **`find_spec` 只对顶层名字调用并加缓存**：官方文档说明含点号的名字会触发父包导入，
  那等于执行用户代码；实测约 0.14 ms/名，4096 条缓存足够。

61 个测试。

## 0.7.1 —— 2026-11-27

- **Python 规则扩到全仓**（原只扫 `govrule/`）：`tests/` 也是源码，漏扫等于自欺。
  扫描面 18 → 20 个文件，`tools/gate/` 作为外来套件排除。
- **`F-PY-WARN` 降为告警**：非法转义原先按 error 阻断，与码表登记的 severity 不一致
  （Diagnostic 默认 error）。现在告警可见但不阻断——是否升级为阻断等 AST 调研结论。

59 个测试。

## 0.7.0 —— 2026-11-27

### 新增
- **Python 单文件静态检查**：
  - `python_ok()`：`ast.parse` 报语法错误（阻断）；捕获 `SyntaxWarning`（典型是非法转义
    `"\d"`，判告警）。这条判据在本项目自己的测试里抓到过一次真问题。
  - `imports_resolve()`：抽取绝对导入的顶层模块名，检查能否解析（标准库/已装包/仓内模块），
    抓 `import rquests` 这类拼写错误。
  - 明确**不做**作用域分析（`__all__`、`TYPE_CHECKING`、条件导入、`from x import *`）：
    误报一次的门禁会被关掉，代价比漏报大。
- **`rules-exec/` 分层**：需要执行命令的规则单独放，默认 `rules/` 保持「不执行任何命令」。
- g10 升为主规则（三条）：缺规则目录 / 坏规则 / 缺根目录都必须非零退出。
- `run` / `shadow` / `baseline-write` 对不存在的 `--root` 按用法错误退出（2）。

### 说明
- 测试夹具 `tests/fixtures/badrule/` 故意写坏，供 g10 断言使用。

59 个测试。

## 0.6.1 —— 2026-11-27

按 `docs/记录/2026-11-27-子进程调研笔记.md` 修正命令原语的三处默认值——其中两处是 0.6.0 的错误：

- **拒绝解释器入口**：`sh -c` / `cmd /c` / `python -c` / `node -e` 以及 shell 的 `-Command`
  形式一律不执行。允许内联代码等于把 shell 从后门放回来；调研确认三家策略引擎
  （OPA / Sentinel / CEL）对本地命令执行**均无先例**，红线是「策略作者可控的副作用」。
- **杀进程组而非只杀子进程**：`subprocess.run(timeout=)` 只 kill 直接子进程，孙进程会成孤儿
  （Python 文档未写明）。改为 SIGTERM → 5s → SIGKILL；POSIX 用 `killpg`，Windows 用 `taskkill /T`。
- **超时 120s / 上限 900s**（原 30s），与 Sentinel 的「默认 + 硬上限」形态对齐。
- **环境变量白名单**：只透传 PATH / TEMP / HOME 等基线，其余一律不传（原先是「剔除密钥名」，
  仍会漏掉没起好名字的凭据）。
- **输出头尾各 64 KiB** + 省略字节标注 + sha256 + 字节数（原只留尾部 2000 字符）。

另：调研证实「零测试算失败」是四家中的三家（pytest=5、Jest=1、Vitest=1），只有 `go test` 返回 0
且官方文档不记录该行为——这与本项目「零对象判 UNKNOWN」的取向一致。

54 个测试。

## 0.6.0 —— 2026-11-27

### 新增
- **命令断言** `command_ok("cmd"[, timeout])` / `command_fails("cmd"[, timeout])`。
  用于表达 g00（自检必须通过）、g04（推送前要有远端证据）、g10（坏输入必须响亮失败）。
- 安全默认值：**不开 shell**（shlex 切 argv）、**默认禁执行**（须 `--allow-exec` 或
  `GOVRULE_ALLOW_EXEC=1`）、超时记 `UNKNOWN` 而非 `FAIL`、输出只留尾部 2000 字符、
  名字含 TOKEN/KEY/SECRET/PASSWORD 的环境变量不传给子进程。
- `examples/rules/` 增 g00 / g04 / g10 三条（需放行或网络）。

### 修复
- **`check` 对不存在的规则目录退出 0**——由 g10 断言当场判出。现在目录缺失或为空一律 exit 2：
  「一条规则都没跑」不许被读成「一切正常」。
- `shlex.split(posix=False)` 会把引号留在 token 里，`-c "code"` 这类命令静默失效；统一改 POSIX 切分。

53 个测试（新增 6 个）。

## 0.5.1 —— 2026-11-27

沙盒门禁（骨架 14 道）判出的四处，全部修完才提交：

- **台账不再写机器绝对路径**：`root` 只记仓名。旧格式把 `G:
epos\...` 写进仓库，
  被 g01 判为死根路径——台账是要入库的证据，不能带盘符。
- **`shadow` 增加 `--rule` 过滤**：此前拿全部规则的命中与单一参照门禁比较，必然多报。
- 二进制读文件改 `Path.read_bytes()`（g09 判出 `open(..., "rb")` 无 encoding）。
- 测试里的 `\d` 改原始字符串（g09 判出非法转义）。

骨架 14 道 + 本仓 6 条规则 + 47 个测试，全绿。

## 0.5.0 —— 2026-11-27

### 新增
- **嵌套列表建模**：改为缩进栈，子列表进签名（`ol.[2]@1{ul-[3]}`）。之前只按缩进切平铺列表，
  `same_shape` 在多层列表上不可信。
- **`all_resolve(md-links())`**：链接目标必须是仓内真实文件（g19 可判子集）。
- **`all_match(files(...), /re/)`**：每个文件必须命中模式（g07 事实源时点）。
- 规则集扩到 **6 条**：g01 / g03 / g05 / g13 / g15 / g19；`examples/rules/` 另含 g06 / g07。

### 修复
- `md-links` 不跳围栏与行内代码：规范原文里的 `[marker](@)` 被当成链接，导致假阳性。
- `all_match` 零对象返回 PASS —— 违反本项目自己的「零输入必须判死」，改为 UNKNOWN。

47 个测试（新增 5 个）。

## 0.4.1 —— 2026-11-27

**纠正 0.4.0 的一处判据错误**（由 CST 调研核实后改，见 `docs/记录/2026-11-27-CST调研笔记.md`）。

- **编号连续性不再是默认判据**。CommonMark 明说 "The numbers of subsequent list items are
  disregarded" —— `1,1,1` 与 `1,2,3` 在规范里是同一棵树。把它当结构，等于把
  **本项目的排版约定**冒充成规范。现在默认关闭，需要时显式传 `"numbering"`。
- **分隔符成为结构判据**。规范："Changing the bullet or ordered list delimiter starts a new
  list." —— `1.` 后接 `1)` 会裂成两个列表，0.4.0 之前把它们并成一个，是错的。
- **首项 `start` 纳入签名**（`ol.[2]@3` 表示 2 项、首项编号 3）。
- **列号改为 UTF-16 code unit（1-based）**。0.4.0 用的是码点，BMP 内相同，
  emoji 等星平面字符会与 LSP / unist 差 1；现在直接对齐，省一次全量迁移。

42 个测试（新增/改写 4 例）。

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
