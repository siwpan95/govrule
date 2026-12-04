# 通用域拓展计划（SPEC-002）

> 编号 SPEC-002 ｜ 效力 规范 ｜ 状态 草案
> 生效 2026-12-05 ｜ 最后修订 2026-12-05 ｜ 适用面 govrule 的域抽象、适配器与兼容策略
> 承载体 `govrule check`（规则类型）、`govrule run`（四值裁决）、`govrule conformance`（域套件）
> 引用格式 SPEC-002 §3

> **本文是计划，不是已实现。** 当前代码仍以 `domain repo` 为唯一域；任何阶段开工前先过 §7 的验收判据。

---

## 0. 结论先行

1. **不把 govrule 做成 OPA/Cedar 那样的通用策略引擎。** 它们的强项是「任意结构化输入 + 通用策略语言」；govrule 的强项是**四值裁决 + 可复算证据 + 双签回执 + 时间戳**。丢掉后者去追前者，等于用短板换别人的长板。
2. **要抽的是「域无关的判据内核」**：对象（ObjectRef）→ 事实（Facts，拆 `input` / `data`）→ 断言（Assertion）→ 裁决（Verdict，含 `determining` / `obligations`）→ 证据（Evidence）。域只提供「有哪些对象、怎么取事实、哪些断言可用」，不碰内核。
3. **存量规则零改动**：`.rule` v1 默认 `domain repo`；v2 语法 opt-in；规则摘要按 `digest_version` 分代，旧证据标 legacy 而不是作废。
4. **先做 docs 域**（allin 文档枢纽），再做 release/asset。理由：docs 域已有 13/20 道门禁可表达，是现成的对照面；release 域有 in-toto/SLSA 现成证据模型可对齐。
5. **验收一律看退出码与双跑分歧率**，不看自评。

---

## 1. 现状（1.33.0，2026-12-05）

| 层 | 现有实现 | 与通用域的差距 |
|---|---|---|
| 语言 | `rule/code/scope/select/assert/status/where/exempt/granularity/severity/assumes/applies` | `scope` 只有 `repo`；对象隐含为「文件」 |
| 断言 | `assertions.py` 24 个函数（bijection / same_shape / all_match / command / python / yaml / expiry …） | 多数直接读文件系统，不是 `facts -> verdict` 的纯函数 |
| 事实 | `facts.py` + `query.py`（JSONPath 子集） | 事实模型未版本化，未声明输入摘要 |
| 证据 | run record（`evidence.check` 声明/观测/环境摘要，1.33.0）、receipt、identity、timestamp、flow | 证据 envelope 无 `domain/object` 字段 |
| 裁决 | 四值 Pass/Fail/Skip/Unknown + 退出码 0/1/2/3 | 域无关，可直接复用 |
| 分发 | PyPI 1.33.0；conformance 6 套；governance 快照 2.5.29 | 套件按规则组织，未按域组织 |

**结论**：裁决与证据层已经是通用的；不通用的是「对象枚举」与「断言取数」。拓展应集中在 `scope/select` 与 `facts`，而不是重写求值器。

---

## 2. 目标与非目标

### 2.1 目标

- 同一套四值/证据/回执，服务至少 5 个域：`repo`、`docs`、`release`、`asset`、`contract`；
- 新增一个域**不改内核**：只写 `domain.yml` + 适配器 + 断言包；
- 第三方可离线复验：给定证据包与规则摘要，不依赖原环境即可重算裁决；
- 存量 18 条规则与 314 个测试行为不变。

### 2.2 非目标（明确不做）

| 不做 | 理由 |
|---|---|
| 在线决策服务（HTTP/daemon） | 与「离线可复算」冲突；需要服务时由 agent/governance 调用 CLI |
| 通用策略语言（Rego/CEL 兼容层） | 两套语义必然漂移；要通用表达就调 OPA，不内嵌 |
| 多租户 / 权限模型 | govrule 不是授权系统；主体与权限归调用方 |
| 自动修复 | 判据只回答「是否成立」，修复是另一个动作面 |
| 把 allin 的 D1–D19 判据搬进内核 | 判据文本归 allin；govrule 只做执行器与证据格式 |

---

## 3. 架构：内核 / 适配器 / 域配置

```
┌────────────────────────────── Kernel（稳定） ──────────────────────────────┐
│ Rule IR · 四值裁决 · 证据 envelope · receipt/identity/timestamp · baseline │
│ shadow · SARIF · conformance runner                                        │
└───────────────▲───────────────────────────────▲────────────────────────────┘
                │ ObjectRef / Facts              │ Evidence
┌───────────────┴───────────────┐   ┌───────────┴────────────────────────────┐
│ Domain Adapter（每域一个）      │   │ Domain Config（数据，不是代码）          │
│ universe() / facts(ref)        │   │ domain.yml：schema、断言白名单、证据根    │
│ epilogue() / capabilities      │   │ severity 映射、对象命名规则              │
└───────────────────────────────┘   └────────────────────────────────────────┘
```

### 3.1 内核接口（Python Protocol，草案）

> `domain.yml` 是**策略**（PAP 产物），不是普通数据：它决定「哪些断言可用、严重度怎么映射」，
> 必须进规则摘要、走评审，并在证据里留 digest。把它当配置随手改，等于绕过判据评审。

```python
class Adapter(Protocol):
    domain: str
    facts_schema: str                 # 例如 govrule/facts/repo@1
    def universe(self, root: Path, cfg: dict) -> Iterable[ObjectRef]: ...
    def facts(self, ref: ObjectRef) -> dict: ...   # {"input": {...}, "data": {...}}
    def evidence(self, ref: ObjectRef, facts: dict) -> dict: ...  # 指针+摘要，不存正文
```

- **适配器只做 I/O**：读盘、跑 `git ls-files`、解 wheel、读合同 PDF 元数据；
- **断言是纯函数**：`assertion(facts, params) -> (Verdict, findings)`，禁止读文件；
- 现有 `assertions.py` 里的 `bijection/same_shape/all_match` 先保留文件读取入口，内部改成「取事实 → 调纯函数」，行为不变。

### 3.2 对象模型

```json
{"domain":"docs","id":"docs/INDEX.md","kind":"index","locator":"docs/INDEX.md","digest":"sha256:…"}
```

- `id` 域内唯一、跨域不保证唯一；证据里必须带 `domain`，否则不同域的 `id` 会撞；
- `digest` 是**对象内容摘要**，不是路径摘要；改名不改内容时 `id` 变、`digest` 不变，可用于追改名。

### 3.3 事实模型：`input` 与 `data` 必须分开

| 桶 | 含义 | 进摘要 | 生命周期 |
|---|---|---|---|
| `input` | 本次判定依赖的对象事实（该对象的文件清单、链接图、哈希） | **是**（`input_digest`） | 随判定走，不可跨运行复用 |
| `data` | 跨运行的参照表（registry、词表、机器分区） | 记 `data_revision`，不并入 `input_digest` | 有版本，变了要重判 |

- 版本化：`facts_schema: "govrule/facts/<domain>@<n>"`；
- 只放「可复算」的派生值；禁止放「当时观察到的系统状态」（进程、网络）——那类只能进证据的
  `observed` 段并标 `not_recomputable`；
- 依据：OPA 的 `input` 与 base `data` 二分、Cedar 由应用自行装配实体切片，方向一致（见 §10）。

### 3.4 证据 envelope v2（草案）

```json
{
  "schema": "govrule/evidence/v2",
  "domain": "docs", "object": {"id": "...", "digest": "..."},
  "rule": {"id": "g15.index-bijection", "digest": "…", "digest_version": 2},
  "inputs": {"declared": ["docs/INDEX.md", "docs/**/*.md"],
             "input_digest": "…", "data_revision": "registry@2026-12-01"},
  "observed": {"facts_digest": "…"},
  "determining": [{"fact": "index.links", "op": "bijection", "value": "…"}],
  "obligations": [{"kind": "fix", "target": "docs/INDEX.md", "code": "F-BIJ-LEFT-ONLY"}],
  "env": {"tool": "govrule 1.34.0", "python": "3.13.12", "os": "nt"},
  "verdict": "Pass", "findings": [],
  "time": {"signed_at": "…", "tsa": "…"}
}
```

对齐 in-toto Statement：`subject` 用 `digest` 匹配、`predicateType` 标证据类型；不引入其签名封装（我们已有 Ed25519 + RFC3161）。

---

## 4. 规则语言 v2（opt-in）

```text
dsl_version 2
rule docs.index-bijection
domain  docs
code    F-BIJ-LEFT-ONLY
scope   docs "docs/INDEX.md"
select  each doc
assert  docs.bijection(index-links, all-docs)
granularity doc
severity blocking
```

- 规则包自带 `dsl_version`，**优先于 CLI 版本**（OPA bundle 的 `rego_version` 同款）；
  CLI 只能拒绝「不认识的更高版本」，不能替规则降级；
- `domain` 缺省 = `repo`，v1 规则原样解析；
- 断言名带域前缀（`docs.*` / `release.*`），内核只认白名单；
- `select` 的枚举单位从 `file` 扩展为 `doc | artifact | clause`，由适配器定义；
- 类型检查新增一条：`domain` 与断言前缀必须一致，否则 `check` 报 `E-DOMAIN-MISMATCH`。

---

## 5. 分阶段路线

### P0 内核抽取与兼容层（预计 2 周）

| 项 | 内容 |
|---|---|
| 交付 | `Adapter` Protocol；`domain.yml` schema；`domain repo` 适配器（包装现有行为）；证据 v2 可选输出 |
| 验收 | 18 条存量规则双跑零分歧；314 测试全绿；`govrule check` 对 v1 规则零新增诊断 |
| 风险控制 | 开关 `GOVRULE_DOMAIN_V2=0` 可回退到纯 v1 路径 |

### P1 docs 域试点（预计 3 周）

| 项 | 内容 |
|---|---|
| 交付 | `docs` 适配器（INDEX 解析、链接图、标题/日期事实）；`docs.bijection` / `docs.links_resolve` / `docs.header_fields` 三个断言 |
| 对照 | allin 的 D1–D19 中至少 6 条用 govrule 表达，与原实现**双跑**（同输入、比 `(path,line)` 集合与退出码） |
| 验收 | 6 条零分歧；分歧率 >0 时必须归因（规则错 / 实现错 / 口径差），不允许「大概一致」 |
| 不做 | 不替换 allin 门禁；只做影子对照 |

### P2 release 域（预计 3 周）

| 项 | 内容 |
|---|---|
| 交付 | `release` 适配器（wheel/sdist 清单、哈希、METADATA）；证据输出对齐 in-toto Statement（`subject.digest` + `predicateType`） |
| 判据 | 双产物存在、哈希与索引一致、版本号三处一致（pyproject/`__init__`/README） |
| 验收 | 对 govrule 自身一次真实发版跑 5 条判据，产出的证据可被独立脚本复算 |

### P3 asset / contract 域（预计 4 周）

| 项 | 内容 |
|---|---|
| 交付 | `asset`（媒体元数据、体积、格式）与 `contract`（条款编号、生效日、签署方）适配器各一 |
| 验收 | 两个真实样例；`contract` 域至少一条判据能对「条款缺编号」给出可定位 finding |
| 约束 | 不解析 PDF 正文语义；只做结构与元数据判据（语义判断交人） |

### P4 对外能力（可选，另立计划）

- `pip install govrule[docs]` 形式的分域 extra；
- LSP / SARIF 的域字段；
- 第三方复验 CLI：`govrule verify-evidence <bundle> --rules <digest>`。

---

## 6. 兼容、版本与回滚

| 机制 | 规则 |
|---|---|
| 语义化版本 | 1.x 只加 opt-in 能力；2.0 才要求 `domain` 必填，且提前一个大版本公告 |
| 扩展单调 | **扩展只能更严**：新增字段/断言不得让既有 DENY 变 ALLOW（SLSA 单调原则） |
| 规则摘要 | `digest_version` 分代；v1 摘要算法不动，v2 规则单独记 |
| 证据 | v2 是新文件，不覆盖 v1；读取端按 `schema` 分派 |
| conformance | 按域建套件：`conformance/<domain>/`；`--suite` 可多选 |
| 回滚 | 环境变量开关 + 发布 tag；回滚只回代码，不回已产证据 |
| 域弃用 | `domain.yml` 标 `deprecated: true` + `replaced_by`，`check` 告警不判红 |

---

## 7. 验收判据（每阶段必须机械可判）

1. `govrule check` 零新增诊断；
2. 存量规则双跑：`(path, line)` 集合差为空且退出码一致；
3. 新域至少 3 条判据能在**真实仓**跑出非空 `scanned`（空集不算通过）；
4. 证据可复算：删掉工作树，仅凭证据包 + 规则摘要仍能重算出同一 `verdict`；
5. 负向夹具：每个新断言至少一个「必须判红」的用例；
6. 文档：`docs/INDEX.md` 登记，`docs/规范` 头字段齐全。

---

## 8. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| 抽象过度 | 内核长出「万能对象」，每条规则都要写适配器 | 断言不进内核；适配器可放独立包；P1 只做 3 个断言 |
| 证据不可复算 | 适配器把「当时环境」写进 facts | `facts` 只收派生值；环境进 `env` 段并标 `not_recomputable` |
| 与 allin 判据重复 | 两处实现同一判据，必然漂移 | allin 持有判据文本；govrule 只执行；双跑分歧必须归因 |
| 单人带宽 | P1–P3 并行导致全烂尾 | 严格串行，每阶段过 §7 才开下一阶段 |
| 依赖漂移 | governance 快照落后（已发生过 2.5.0→2.5.9→2.5.29） | 每次发版跑 `agent wiring`；`snapshot` 边必须绿 |
| 通用语言诱惑 | 有人提议内嵌 Rego/CEL | 非目标已写死；要通用表达就外接 OPA |

---

## 9. 度量（用于判断该继续还是停）

| 指标 | 目标 | 采集方式 |
|---|---|---|
| 域覆盖 | P1 后 2 个域，P3 后 4 个 | `conformance/` 目录与 `domain.yml` 计数 |
| 规则迁移率 | docs 域 6/6 双跑零分歧 | 双跑报告 |
| 单条新规则成本 | 从「改内核」降到「写配置 + 断言」 | 变更行数 / 用时 |
| 证据复算成功率 | ≥95% | 抽样重算 |
| 误报率 | 新域 <10%（0/29 上界 9.8%，沿用既有口径） | 人工标注 + Clopper-Pearson |

**停止条件**：P1 结束时若「docs 域 6 条判据」双跑分歧率 >10%，停止扩展，回退到专用域并复盘抽象是否错了。

---

## 10. 参考（一手来源，访问日期 2026-12-05）

| 来源 | 用于 | 原句 |
|---|---|---|
| OPA 文档 <https://www.openpolicyagent.org/docs> | 决策与执行分离 | “OPA decouples policy decision-making from policy enforcement.” |
| OPA Philosophy <https://www.openpolicyagent.org/docs/philosophy> | 域无关的输入模型 | “OPA itself is not tied to any particular domain model.” |
| Cedar 文档 <https://docs.cedarpolicy.com/> | 业务逻辑与授权逻辑分离 | “decouple your business logic from the authorization logic” |
| Cedar 术语/校验 <https://docs.cedarpolicy.com/> | schema 用于校验策略 | “Cedar can use the schema to validate your authorization policies.”（“schema 不参与求值”是**推断**，不作原句引） |
| Cedar 授权语义 <http://docs.cedarpolicy.com/auth/authorization.html> | 默认拒绝 / forbid 优先 / skip-on-error | “forbid policies effectively define permission guardrails” |
| in-toto Statement v1 <https://in-toto.io/Statement/v1> | 证据 subject 按 digest 匹配 | “Subject artifacts are matched purely by digest, regardless of content type” |
| SLSA Provenance v1 <https://slsa.dev/provenance/v1> | 证据的 buildDefinition/runDetails 结构 | “externalParameters… MUST be included in the provenance and MUST be verified downstream” |

> 配套调研（含 XACML / CEL / ShEx / JSON Schema / TUF 等 3–5 条一手来源与逐字原句）：
> `docs/记录/2026-12-05-通用域判据引擎调研.md`（INDEX `REC-077`）。
> 本地既有依据（不再外引）：RFC 3161 时间戳、Ed25519 双签与轮换链、四值裁决与 `digest_version`，见 `docs/设计决策.md` 与 `docs/规范/ROADMAP.md`。

---

## 11. 待决问题（开工前必须回答）

1. `domain.yml` 放规则目录还是独立 `domains/`？影响打包与 `--rules` 语义；作为**策略**，它是否要单独的审批与签名？
2. 证据 v2 的 `object.digest` 用内容摘要还是 `(path, blob)` 双摘要？后者能追改名，但体积翻倍；
3. docs 域对照期，allin 门禁与 govrule 谁是权威？建议 allin 权威、govrule 影子；
4. `asset` 域的多媒体元数据解析是否允许引入第三方库？当前纪律是「不加就做不到」才加；
5. P1 的双跑由谁执行——人工脚本还是 `govrule shadow` 扩展？建议复用 shadow，但需支持跨实现比对。
