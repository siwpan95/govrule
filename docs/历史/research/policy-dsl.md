# 专项素材：策略 / 规则语言的先例与取舍

> 检索执行：信息搜集专员 查文渊 ｜ 检索时间：2026-11-26 ｜ 来源类型：线上实时检索（官方 spec / 设计文档 / 维护者博客 / 项目仓库）
> **通道说明**：本会话 **wigolo 深度检索连接器不可用**（无 `mcp__wigolo__*` 授权），已按回退规则改用常规联网搜索 + 网页正文抓取。所有条目尽力回溯到一手来源；仍为二手转述的，统一在文末「不要引用清单」标出。
> 本文件独立于 `pack.md`（`pack.md` 第 8 节是同一主题的简版，本文件是深挖版，含 6 处 `pack.md` 没有的一手材料：OPA 官方承认错误信息难读、partial evaluation 的一手原文、ESLint bulk suppressions、Jsonnet 官方定位、`rego.v2` 已出现、cel-python 的真实依赖数）。
> 每条格式：**【来源标题｜机构/作者｜日期｜URL｜一句话结论｜可引用数字】**

### 引用分级（本文件强制执行，请下游一并遵守）

素材分三层，**混层就会出错**：

| 级别 | 标记 | 含义 | 例 |
|---|---|---|---|
| **L1 事实** | 无标记 | 一手来源的原文/可复现数字 | 「Test262 50,000+ 测试文件」；「CEL 非图灵完备」 |
| **L2 归纳** | `[本文归纳]` | 我从多个 L1 归纳出的模式，**没有单一出处** | 「baseline 棘轮」这个词；「会响 vs 不响」的分类 |
| **L3 动机归因** | `[动机未证实]` | 我推测「某项目这样做**是为了** X」，**无原文支持** | 「ESLint 选 count 是为了躲 digest 脆弱性」 |

**硬规则**：L3 **一律不写成事实句**。已发现的典型错误句式是「**因此 X 项目这样做是为了 Y**」——这类句子即使方向猜对了，也无法溯源，且一旦被下游当事实引用就会连续失真。本文件已按此规则回查修正（见 §9 的 X1 / X5 / X11 / X12，以及 P13 的 CEL 表达力边界、P26 的 ESLint 取舍说明）。

**两条可操作的判别法**（定级时直接用，别靠感觉）：

1. **「读出即证」判据**：能否给出**一个可被读出的位置**（文件行号 / 官方原文句子 / 可复现命令）？
   - 能 → **L1**。例：「`run.ts` L44–58 的 `IN_PACKAGE` 分支」比「包形态**确实**会静默改裁决」强，因为它可被当场验证。
   - 不能 → **L2 或 L3**。此时问题不是「说得对不对」，而是「无法被反驳」。
2. **「不做什么」判据**：命题形如「某语言/某项目**明确不做** X」时——
   - 官方有**专门的 non-goals / design principles / 明确排除清单** → **L1**（可直接引）；
   - 没有，只能从「它是什么」反推「它不做什么」 → **永远是 L2**，即使推得完全正确。例：CEL 官方**没有** non-goals 清单，所以「CEL 不做持久化状态 / 不做 I/O / 不做数据变换流水线」只能是 L2（已在 P13 标出）。

**三层的本质：不是可信度分级，是「失效可见性」分级**

> 这一条曾被我写错过，已更正（原始错误表述见下）。**分级衡量的不是「这条有多可信」，而是「这条如果是错的，多久会被发现」。**

| 级别 | 失效画像 | 错误暴露的时点 | 后果 |
|---|---|---|---|
| **L1** | 有可读出的位置，**别人能当场核** | **当场**（下一双眼睛） | 错得早、改得快，**尸体不会留在样本里** |
| **L2** | 归纳自多个 L1，但无单一出处 | **跨上下文移植时**（换一个场景就露） | 会活很久，直到被用到别的结论上 |
| **L3** | 动机归因，**原则上不可被反驳** | **可能永不** | 只能被遗忘，不能被证伪 |

**由此得出的三条判断**（用于训练自己，不是用于评判别人）：
1. **要求别人给 L1，不是要求他更诚实，而是要求他把断言放到能被攻击的位置上。**
2. **一份材料 L1 占比高，不代表它更稳妥，而代表它「已经被攻击过一轮」。**
3. **不要用「L1 从不出错」来论证 L1 可靠** —— 那是幸存者偏差：被核掉的 L1 已经进了 §9 的 X 表，**不在样本里**。正确的说法只是「**L1 的错误死得早，所以尸体不在现场**」。

> **更正记录（保留，作为示范）**：本文件早先写过「L1 早就被核过了，错的那些活不到现在」。这句话有**幸存者偏差**——它把「存活下来的 L1」当成了「全部 L1」。是 data-analyst 指出并给出正确表述的。保留原句在此，是为了让下游看到**这类错误长什么样**：它读起来极有说服力，且方向大体正确，但**结论比证据强**。

---

## 1. OPA / Rego

### 1.1 为什么选「非图灵完备 + Datalog 血统」

**P01｜Philosophy｜Open Policy Agent｜持续更新｜https://www.openpolicyagent.org/docs/philosophy ｜OPA 的立论是「策略解耦」：策略应由负责策略的人独立读写、分析、版本化、分发，不必重新编译或重新部署服务｜三种嵌入形态官方并列：**sidecar、host-level daemon、library**
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可直接引用：
  - 「Software services should allow policies to be specified **declaratively**, updated at any time **without recompiling or redeploying**, and enforced **automatically**.」
  - **base documents（外部载入）vs virtual documents（规则算出的决策）** 的二分，且二者用**完全相同**的引用语法（`data.foo.bar`）与**同一个** `/v1/data` HTTP API 暴露。原文：「policy authors only need to learn **one way** of modeling and referring to information」。
  - → **对「规则 + 事实源」架构的直接启示**：规则产出与输入事实共用同一个寻址空间，才不会有第二套真相。
- ⚠️ 这一页**完全没有**论述 decidability / non-Turing-completeness / partial evaluation。不要在这页找。

**P02｜Policy Language（Rego 参考）｜Open Policy Agent｜持续更新｜https://www.openpolicyagent.org/docs/policy-language ｜声明式的收益链条被官方一句话讲透：「作者只声明要什么，执行计划交给引擎，引擎才能重写与优化」｜**"OPA will reorder expressions"**；"Rego was inspired by Datalog and extends it to support structured document models such as JSON"
- 可信度初判：**高（一手）**。**`wigolo 不可用，已回退常规检索`**
- 四条机制（**这是「声明式 → 可解释」的技术前提**）：
  1. **结果可重排**：「OPA will **reorder expressions** to ensure that negated expressions are evaluated after other non-negated expressions with the same variables.」→ 语义不依赖书写顺序。
  2. **隐式 join**：「In Rego (and other languages based on Datalog), **joins are implicit**.」→ 作者不写连接条件。
  3. **变量默认存在量化**：「Variables in Rego are **existentially quantified by default**. This means that rule bodies and queries express **FOR ANY and not FOR ALL**.」→ 高频误解来源，也是规则语言最该在报错里主动纠正的一类错误。
  4. **错误即 undefined**：builtin 运行期错误「evaluate to **undefined** (which can usually be treated as `false`) and **do not halt policy evaluation**」。→ 可缓存、可重放；但**默认静默为 false**，与「判红必须可读」冲突，需 `strict built-in errors` 或结构化返回值补救。

**P03｜FAQ（官方承认的短板清单）｜Open Policy Agent｜持续更新｜https://www.openpolicyagent.org/docs/faq ｜**这是全包唯一一处官方自己承认 Rego 报错难读的原文**，也是「有限性问题」被翻译成工程语言（safety）的地方｜「Functions allow you to factor out common logic that has infinitely-many input/output pairs; rules allow you to factor out common logic with finitely many input/outputs」
- 可信度初判：**高（一手官方 FAQ）**。**`wigolo 不可用，已回退常规检索`**
- **官方承认的报错短板（逐字引用）**：
  > 「Embedded terms like `not p[q[_]]` sometimes produce **difficult to decipher error messages**.」
  > 「Pulling the embedded terms out into the rule is recommended -- the meaning is the same and often creates easier to read error messages」
  → **官方给的解法是「让用户改写代码」，而不是「让引擎报得更好」**。这条对「规则 DSL 的报错设计」是反面教材：把可读性责任推给规则作者，最后没人写规则。
- **有限性是怎么被工程化的（safety）**：
  > 「The compiler will sometimes throw errors that say a rule is **not `safe`**. The goal of safety is to ensure that **every rule has finitely many inputs/outputs**.」
  > 形式定义：「every variable appearing in the head or in a builtin or inside a negation must appear in a non-negated, non-builtin expression in the body of the rule.」
  > 否定的限制：「you **don't iterate over values NOT in a rule**… Instead, you iterate over values in another rule and then use negation to CHECK.」
  → **「非图灵完备」在 Rego 里的真实形态是「safety 检查」**：它不叫 termination，它叫「你这个变量没法被有限枚举，编译不过」。这是一个**可执行、可报错**的落地点，比「我们是非图灵完备的」这句口号有用得多。
- **函数不可反向查询**（表达力边界）：
  > 「With the `trim_and_split` function it is **not possible to ask for all the inputs/outputs** since there are infinitely many.」
  > 「Use rules where possible; use functions when rules do not work.」
- 其他官方承认的局限：JWT 仅支持 JWS Compact（JWE 与 JWS JSON 序列化不支持），嵌套签名只暴露最内层；`allow`/`deny` **不是关键字**，冲突需自己定优先级；建议避开 unification（`=`），优先 `:=` 与 `==`。

### 1.2 partial evaluation 的用途（一手原文）

**P04｜Partial Evaluation（维护者博客）｜Torin Sandall（OPA 核心作者）｜OPA 官方博客｜https://blog.openpolicyagent.org/partial-evaluation-162750eaf422 ｜partial evaluation = 「算到算不动为止」：把已知部分求值掉，把未知部分留成新策略｜**"partial evaluation produces new policies that can be evaluated later when the unknowns become known"**
- 可信度初判：**高（一手，作者即 OPA 核心作者）**。**`wigolo 不可用，已回退常规检索`**
- **可直接引用的核心定义**：
  > 「With partial evaluation, callers specify that certain inputs or pieces of data are **unknown**. OPA evaluates as much of the policy as possible **without touching parts that depend on unknown values**. The result of partial evaluation is a **new policy** that can be evaluated more efficiently than the original.」
  > 「Normal evaluation produces a decision that can be **enforced** (e.g. allow or deny), but partial evaluation produces **new policies** that can be evaluated later when the unknowns become known.」
  > 「By partially evaluating policies, OPA can perform computation **at compile time instead of runtime**.」
- **用途一：把「搜索」编译成「索引」（原始动机）**。博客的驱动例子是：一条 `allow { op = allowed_operations[_]; input.method = op.method; ... }` 需要每次请求都搜全表；partial evaluation 把它自动展开成「手写的、索引友好的 N 条规则」，而且「no one wants to write out these kinds of rules by hand」。
- **用途二：data filtering（把策略编译成 SQL WHERE）**。授权从「问一个问题」变成「问一类问题」：`input.user` 已知、`input.resource` 声明为 unknown → 残余查询就是「行必须满足的条件」→ 翻译成 SQL 下推给数据库。产品化形态是 **Compile API `POST /v1/compile`**，CLI 形态是 `opa eval --partial --unknowns ...`。
- **一个必须记住的退化行为**：如果未知值参与了后续计算的输入（如 `risk_score = (input.num_deletes * 10) + input.num_adds`），OPA 会把整条表达式**原样保留**在残余查询里，而不是猜一个值。→ **partial evaluation 的产物仍是 Rego，仍需要 OPA 求值**，不是「编译成别的语言」。
- **对用户场景的映射**：这几乎就是「把 SPEC 判据编译成门禁检查器」的同构物——**已知的（facts / SPEC 快照）在构建期算掉，未知的（本次 PR 的 diff）留到运行期**。

### 1.3 使用者的真实批评

**P05｜Rego 的范式落差与工具链缺口（用户原话）｜PeerSpot 用户评价（Styra/OPA 使用者）｜https://www.peerspot.com/questions/what-needs-improvement-with-styra ｜一位从业者的完整吐槽，覆盖学习曲线、工具链、范围蔓延三个问题｜**"We don't have very good tooling for testing our code"**
- 可信度初判：中（单一用户、匿名厂商评价平台，但内容具体且与 P03 官方自承的短板互相印证）。**`wigolo 不可用，已回退常规检索`**
- 可引用的三条：
  1. **范式落差 + 遗忘成本**：「We are seasoned object-oriented programming developers, and Styra's Rego paradigm is close to SQL declarative language, so it's been a **very hard adaptation**… if you don't currently code in it and take a break for two or three weeks… when you go back to Rego it's a **learning curve all over again**.」→ **声明式语言的记忆成本高于命令式**，这是「规则作者是兼职的」场景下的硬伤。
  2. **工具链**：「We don't have very good tooling for testing our code… we rely on internal common libraries that we built ourselves, and we have **no way to drag and drop a file and import the whole library**」→ playground 不能加载内部库，导致 80% 的真实规则没法离线测。
  3. **范围蔓延**：「What we're using it for evolved into business-oriented code… It became **very big, very fast, and very hard to maintain**… after two years, it's become a **monster**.」→ **规则语言一旦表达力够用，就一定会被拿去写业务逻辑**；没有「拒绝复杂需求」的机制就会腐烂。

**P06｜为什么策略语言让人难受（第三方综述）｜Phil Windley / Technometria｜引用 Permit.io 对 200+ 开发者的调查｜https://www.technometria.com/p/why-do-policy-languages-feel-so-hard ｜把「难用」拆成 6 条可归因的原因，其中 3 条是工具问题而非语言问题｜**"over 50% of developers said that they've never used any of the popular policy languages"**
- 可信度初判：中（二手综述，但调查样本与结论口径明确）。**`wigolo 不可用，已回退常规检索`**
- 6 条原因（可直接引用为「规则 DSL 的采用障碍清单」）：
  1. **不是你以为的那种代码**（声明式 vs 命令式的思维切换）；
  2. **术语过载**（`principal` / `resource` / `condition` 对安全架构师有意义，对普通开发者是「word salad」）；
  3. **不能随手跑**（「You might have to build a whole request context and simulate access decisions」）→ **缺少即时反馈**；
  4. **没有 IDE**（「no autocomplete, minimal syntax checks, and few ways to step through logic」）；
  5. **复杂度扩张快**（「It's easy to write 'Alice can read financial documents'. But throw in multi-tenancy, delegated authority, and time-based rules, and suddenly your policy **reads like a legal contract**」）；
  6. **赌注高**（「broken policies result in security breaches or outages. That makes experimentation feel risky instead of fun」）。
- **对用户场景的直接含义**：①②④ 三条都指向同一件事——**规则 DSL 必须自带「单条规则可独立运行 + 可看中间值」的能力**，否则规则作者会退回 Python。

### 1.4 Rego v1 语法迁移：破坏性变更怎么治理

**P07｜Rego v1 迁移三步（官方 upgrade 文档 + 机制转述）｜OPA 官方 / 技术博客转述｜OPA 1.0 于 2024 年发布；机制自 v0.34.0 起逐步引入｜https://www.openpolicyagent.org/docs/v0-upgrade ｜**这是本包最完整的一份「破坏性语法变更如何治理」样本**｜三态：`RegoV0`（默认）→ `RegoV0CompatV1`（模块内 `import rego.v1`，双兼容）→ `RegoV1`（1.0 强制）
- 可信度初判：中高（三态常量名可在 OPA 源码 `ast/ast.go` 交叉验证；但本条主要通过中文技术博客读取，定稿前应以官方 upgrade 文档复核）。**`wigolo 不可用，已回退常规检索`**
- **可整段抄走的路径**：
  1. **第一步：新语法先作为「需显式导入的未来关键字」存在**（`import future.keywords.if`）。理由（原文转述）：引入新关键字的天然风险是「既有策略里的标识符恰好与新关键字重名，升级后直接失效」。→ **存量零影响，新写法可选**。
  2. **第二步：提供单一汇总导入 `import rego.v1`**（v0.59.0 引入），让作者**提前**写成 v1 形态，同时在 v0 运行时上仍可跑。→ **兼容双跑窗口**。
  3. **第三步：1.0 把关键字设为全局默认**，`import future.keywords` 降级为 no-op。→ **opt-in 变 opt-out**。
  4. **自动化**：`opa fmt --rego-v1`（自动补 `if` / `contains`）、`opa check --rego-v1`（校验是否与 v1 完全兼容）。
  5. **lint 层**：Regal 有 `use-rego-v1`、`rule-named-if` 等规则。
  6. **strict 检查随版本默认化**：`opa check --strict` 才启用的重复导入 / 导入遮蔽检查，1.0 起默认开启。
- 时间尺度：**约三年过渡窗口**。

**P08｜迁移的真实破坏（厂商支持文档，含真实错误串）｜HashiCorp Support｜OPA 1.0 之后｜https://support.hashicorp.com/hc/en-us/articles/43942069326483 ｜抽象讨论之外的一手证据：runtime 升到 1.0.0+ 后旧策略**直接加载失败**｜`rego_parse_error: if keyword is required before rule body`；`contains keyword is required for partial set rules`
- 可信度初判：**高（厂商官方支持文档）**。**`wigolo 不可用，已回退常规检索`**
- 两条教训：
  1. **「文档写清楚 + 有自动迁移工具」不等于「用户不受影响」**。→ 破坏性变更的影响面由**部署节奏**决定，不由文档质量决定。
  2. **最有效的止血手段是「版本钉住」**：HashiCorp 的临时方案是把 Policy Set 的 **OPA Runtime Version 钉到 0.61.0**。→ **这恰好证明「runtime 版本必须能被策略声明」**。没有 per-policy 版本声明的规则语言，出事只能靠平台层救火。

**P09｜`rego.v2` 已经出现了（迁移阶梯还在延长）｜OPA v1.22.0 release notes｜2026-11｜https://github.com/open-policy-agent/opa/releases ｜v1 刚落地两年，v2 又来了：`import rego.v2` 一次性启用 `and` / `or` 关键字与改进的 `not` 语义，替代 `future.keywords.and/or/not`；在 v0 模块里它还隐含 `rego.v1`；bundle 可用 manifest 的 `rego_version: 2` 声明｜由新 capability `rego_v2_import` 门控
- 可信度初判：中高（release notes 内容经第三方镜像转述，机制细节与 OPA 文档一致）。**`wigolo 不可用，已回退常规检索`**
- **可引用的判断**：**「版本化语法」不是一次性工程，而是一项永久运营成本**。OPA 已经在跑第二轮的同一套阶梯（future.keywords → rego.v1 → rego.v2）。同版本还带了一个真正的 breaking change（bundle 签名文件名从 `*signatures.json` 收紧为精确的 `.signatures.json`），说明**正交的破坏性变更会持续从别的方向冒出来**。

**P10｜Regal 规则 `rule-named-if`｜OPA 官方项目｜OPA 1.0 后｜https://www.openpolicyagent.org/projects/regal/rules/bugs/rule-named-if ｜一个「lint 与 parser 职责边界」的干净样本：1.0 后 parser 自己会拒绝名为 `if` 的规则，这条 lint **自动禁用**｜"Since OPA v1.0, this rule is **automatically disabled**, as the parser itself will throw an error"
- 可信度初判：**高（一手）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**lint 是「parser 还不严格时的临时补充」**；语法层能拦之后，lint 就该退场。→ **同一件事不要同时由 lint 和 schema 检查**，否则出现「两套真相 + 互相打架的豁免」。

---

## 2. Google CEL

**P11｜cel-spec README（设计目标原文）｜google/cel-spec（现 cel-expr/cel-spec）｜持续更新｜https://github.com/google/cel-spec ｜三条 guiding philosophy 与「支持 CEL 的系统必须有的 5 个组件」，是本包对「最小规则语言架构」最直接的一手材料｜**"CEL evaluates in linear time, is mutation free, and not Turing-complete. This limitation is a feature of the language design, which allows the implementation to evaluate orders of magnitude faster than equivalently sandboxed JavaScript."**
- 可信度初判：**高（一手规范仓库）**。**`wigolo 不可用，已回退常规检索`**
- **三条指导哲学（逐字）**：
  1. **Keep it small & fast** —— 线性时间 / 无副作用 / 非图灵完备；并且明说「This limitation is **a feature of the language design**」。
  2. **Make it extensible** —— 「designed to be **embedded** in applications, and allows for extensibility via its **context** which allows for functions and data to be provided by the software that embeds it」。
  3. **Developer-friendly** —— 初始规范来自 Firebase Rules 的开发经验 + 多轮可用性测试。
- **5 个必需组件（这就是架构蓝图）**：① 文本表示；② AST；③ **编译器库**（文本 → 二进制）；④ **context（一个或多个带类型的变量，通常是 protobuf 消息）**；⑤ 求值器。
  - **类型检查与求值分离的一手证据**：③ 的原文是「This can be done **ahead of time (in the control plane)** or **just before evaluation (in the data plane)**」→ **编译一次、求值多次**是官方设计，不是优化技巧。
- **跨语言一致性怎么保证（一手）**：「The CEL team will maintains **canonical protocol buffers** for ASTs and will keep these versions **identical and wire-compatible in perpetuity**」→ 用「协议缓冲不可变 + 永久线兼容」锁定跨实现一致，而不是靠对文档。

**P12｜Introduction（类型检查与求值的关系）｜google/cel-spec doc/intro.md｜持续更新｜https://github.com/google/cel-spec/blob/master/doc/intro.md ｜CEL 是**渐进类型**：类型检查是可选的，检查器「能推断多少推断多少，推不动的推到运行期」｜**"CEL expressions are usually type checked, though the language is designed such that type checking is optional."**
- 可信度初判：**高（一手）**。**`wigolo 不可用，已回退常规检索`**
- 可直接引用：
  - 「the type checker tries to figure out as much as it can, and **defers undecidable decisions to the runtime**.」
  - 「a CEL expression which does **not** make use of any of the dynamic features based on `Struct` et al. **can be always fully type checked at compile time**.」
  - → **「静态检查到哪一层」是一个可配置的边界，而不是语言的全部**。这对用户的场景很关键：**同一门 DSL 可以先上动态（好写），再逐步收紧到全静态（好验证）**，而不是一开始就把类型系统做死。

**P13｜CEL 官网（形式化验证与成本模型）｜Google / cel.dev｜持续更新｜https://cel.dev/ ｜CEL 的四个卖点：**快**（纳秒到微秒）、**可移植**、**安全**（非图灵完备、只能访问宿主给的数据）、**可形式验证**（Z3）｜「用 Z3 等自动化 SMT 求解器证明所有输入的正确性、安全不变量和等价性」
- 可信度初判：**高（一手）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的成本结构（**这是门禁该抄的成本模型**）：
  > 「验证表达式需要**一次性配置成本**，之后会对表达式进行**非常频繁的评估，成本几乎可忽略不计**。」
  → **贵的检查放构建期，便宜的求值放运行期**。
- 适用边界（官方自陈）：「CEL 表达式特别适用于**谓词逻辑和简单的数据转换**」；「在求值**频繁但修改不频繁**的应用中效率最高」。
- **表达力边界（分两段写，别混）**：
  - **有原文支撑**：不做循环、不做递归、无副作用、线性时间——来自 cel-spec README 的「evaluates in linear time, is mutation free, and not Turing-complete」。
  - **`[本文推论，官方未逐条声明]`**：不做持久化状态、不做 I/O、不做数据变换流水线。这三条是从「expression language / 只能访问宿主提供的 context」推出来的，**官方没有一份「non-goals 清单」**。
  - → 安全的表述：**CEL 是「断言语言」而非「计算语言」**（这是定位判断，非官方原话）。

---

## 3. Starlark

**P14｜Starlark Language Specification｜bazelbuild / Google｜持续更新｜https://github.com/bazelbuild/starlark/blob/master/spec.md ｜**与用户场景最接近的架构先例**：一门「Python 的严格子集」，嵌入大型应用表达配置，确定性 + hermetic + 有界执行｜**"Starlark syntax is a strict subset of Python and Starlark semantics is almost a subset"**
- 可信度初判：**高（一手规范原文）**。**`wigolo 不可用，已回退常规检索`**
- **核心段落（建议整段引用）**：
  > 「Starlark is intended to be simple. **There are no user-defined types, no inheritance, no reflection, no exceptions, no explicit memory management. Execution is finite. The language does not allow recursion or unbounded loops.**」
  >
  > 「Starlark is suitable for use in **highly parallel applications**. An application may invoke the Starlark interpreter concurrently from many threads, **without the possibility of a data race**, because shared data structures become immutable due to **_freezing_**.」
  >
  > 「**The language is deterministic and hermetic.** Executing the same file with the same interpreter leads to the same result. **By default, user code cannot interact with the environment.**」
- **关于「为什么删掉 while / class」——必须精确表述**：
  - 规范**没有**给逐条理由，也**没有**项目符号式的省略清单。唯一成体系的理由是上面那段「simple → 可并行、无数据竞争」。
  - `while` / `class` 的准确身份是：**保留字列表里的符号，但不出现在文法中**。原文列了 `as global assert import async is await nonlocal class raise del try except while finally with from yield`，并说明「reserved as **possible future keywords**」。→ **准确说法是「刻意不给语法」，不是「删掉了功能」**。
  - `class` 的缺席严格说来自「no user-defined types」这一句，而不是单独一句「没有 class」。
- **「确定性 + 可终止」换来了什么（这是本节要回答的问题）**：
  1. **多线程并发求值不需要锁**（freezing）；
  2. **同一输入必然同一输出**（可缓存、可重放、可 diff）；
  3. **默认 hermetic**——用户代码碰不到环境，因此**规则不可能偷偷读文件/发网络**；
  4. **执行有限**——构建系统敢把它放在关键路径上。
- **两处诚实限定（必须一并引用）**：
  - 终止性**有条件**：「Because Starlark loops always iterate over a finite iterable (**assuming the host application does not define an unbounded type**), they are guaranteed to terminate」。
  - 递归检查**可被关闭**：「an implementation **may allow clients to disable this check**, allowing unbounded recursion」。
  - → **保证是默认值，不是定律；宿主可以自己把它破坏掉。**

---

## 4. Dhall / CUE / Jsonnet

### 4.1 三者各自承诺什么、代价是什么

| | 承诺 | 机制 | 代价 | 擅长 | 不擅长 |
|---|---|---|---|---|---|
| **Dhall** | **必然终止**（total） | 基于 System Fω；**直接不支持递归**（无 `let rec`） | 自定义递归类型要手写 **Boehm–Berarducci 编码**；且 total ≠ 快、≠ 无副作用 | 需要「配置绝不挂死」的确定性流水线 | 需要递归数据结构、需要报「哪一条违反」 |
| **CUE** | **值即类型 + 合一（GLB）** | 格上的 unification；非图灵完备 | 只产出 `⊥` + 位置；开放/封闭结构混用会 **silent pass**；不能写函数 | 校验并合并第三方 YAML/JSON、schema 与数据同时写 | 需要计算、需要可读的反例 |
| **Jsonnet** | **消除重复**（OOP + 函数 + 惰性） | JSON 超集；对象继承 / `self` / 函数；**side-effect free**、**formally specified** | 有通用函数与递归 → **没有终止性保证**；类型检查弱 | 生成配置、库化配置（用函数抽象） | 需要「证明」与「约束」、需要防挂死 |

**P15｜Dhall：total 的三个洞｜Dhall 社区 + 作者本人 HN 发言｜2025–2026｜https://hivebook.wiki/wiki/dhall-total-typed-configuration-language ；https://news.ycombinator.com/item?id=13126114 ｜Dhall 用「最笨的办法」保证 total：**直接不支持递归**｜`let x = x in x` 里的第二个 `x` 会报未绑定；没有 `let rec`
- 可信度初判：中高（技术笔记 + 作者本人发言可交叉验证）。**`wigolo 不可用，已回退常规检索`**
- 三个必须记住的反转：
  1. **total ≠ 快**：官方承认「there are some **short pathological programs that take longer than the heat death of the universe** to evaluate」，并说明 total 的收益「is **not** to eliminate long-running programs but to make them **significantly less probable**」。→ **门禁仍必须有 wall-clock 超时。**
  2. **total ≠ 纯**：Dhall 通往外部世界只有三条路，**全部是 import**：文件路径、HTTP(S)、环境变量（`env:USER as Text`）。→ total 只管求值终止，不管副作用。
  3. **total 的代价是表达力**：作者原话把「删掉递归」称为「**the dumbest thing possible** to enforce totality」。

**P16｜CUE：非图灵完备但不给反例｜CUE 社区文档与技术笔记｜2026-05 口径｜https://hivebook.wiki/wiki/cue-typed-configuration-language-with-lattice-unification ｜CUE 的核心是「值即类型」，用 unification（最大下界）合并约束；官方明确非图灵完备以保证终止｜**截至 2026-05 仍无 v1.0**（最新 v0.17.1）
- 可信度初判：中（二手综合，但与 cuelang.org 公开文档一致）。**`wigolo 不可用，已回退常规检索`**
- **可引用的失败点（正是「判据可解释」的反面教材）**：
  - **「Bottom is the only error signal.」** 合一失败只产出 `⊥`。「CUE reports the location, but **deeply nested incompatibilities can be hard to triangulate**」。
  - **静默通过**：`Foo: {...}`（开放）与 `#Foo: {...}`（封闭）混用会「produce **silent passes** where you expected validation errors」。→ **静默通过是门禁最危险的失效模式，比误报严重。**
  - **CI 必须用 `cue export`（要求完全具体），不能只用 `cue eval`（接受不完整）**，否则缺字段不失败。
  - → **「非图灵完备 + 强约束」仍然「why 不可读」，这是决定性反证：终止性不等于可解释性。**

**P17｜Jsonnet 官方定位｜jsonnet.org｜持续更新｜https://jsonnet.org/ ｜官方首页的四条卖点就是它的设计承诺：**generate config data / side-effect free / organize simplify unify / manage sprawling config**；并自称「a simple extension of JSON」「**formally specified**」｜允许函数与对象继承（`self`），用 OOP 消除重复
- 可信度初判：**高（一手官网）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：
  - **Jsonnet 走的是「表达力优先」路线**：它给了函数（`local Person(name='Alice') = {...}`）与对象继承（`person2: self.person1 { name: "Bob" }`），因此**不提供终止性保证**（这一点与 Dhall/CUE 形成明确对立）。
  - 它的「无副作用」是指**不写文件/不发网络/不读环境**，与「终止」是两回事——**这三门语言在「副作用」上其实一致（都禁止），差异全在「终止」与「约束」上**。这一点极易被混淆，写报告时要分开说。
  - 有**正式规范**（formally specified）这一点常被忽略：Jsonnet 的定位是「JSON 的超集 + 规范」，因此生态工具（reformatter、linter、IDE 集成）是标准交付物。

### 4.2 边界结论：配置语言 vs 策略语言

- **配置语言**回答「这份数据应该长什么样」，输出是**数据**。
- **策略语言**回答「这份数据是否被允许 / 违反了什么」，输出是**决策 + 理由**。
- 技术分水岭不是「能不能计算」，而是**输出里有没有「违反项 / 反例」这个一等公民**：Dhall/CUE 判红只给 `⊥` + 位置，**这正是它们不能直接当策略语言用的原因**。

---

## 5. Semgrep

**P18｜Semgrep Rule Quick Reference（规则算子全清单）｜Trail of Bits（对 Semgrep 官方语法的系统整理）｜2026｜https://github.com/trailofbits/skills/blob/main/plugins/semgrep-rule-creator/skills/semgrep-rule-creator/references/quick-reference.md ｜Semgrep 规则是一份 YAML，核心是**模式算子 + 元变量 + 污点模式**，而不是一段可执行程序｜算子：`pattern` / `patterns`(AND) / `pattern-either`(OR) / `pattern-not`(NOT) / `pattern-inside` / `pattern-not-inside` / `metavariable-regex` / `metavariable-pattern` / `metavariable-comparison` / `focus-metavariable`
- 可信度初判：中高（第三方对官方语法的系统整理，与 semgrep.dev 文档一致）。**`wigolo 不可用，已回退常规检索`**
- **最有价值的一条：把「规则的测试」变成一等公民，并内置四档「预期」标记**
  - 前两档**会响**（参与 pass/fail）：`# ruleid: <id>`（这一行**必须**命中）、`# ok: <id>`（**必须不**命中）。
  - 后两档**不响**（**被排除在 pass/fail 计算之外**）：
    - `# todoruleid: <id>` —— **已知漏报**，将来应该命中（"Known limitation, should match later"）
    - `# todook: <id>` —— **已知误报**，将来应该不命中（"Known FP, should not match later"）
  - ⚠️ **重要更正（见 P18b）**：后两档是**登记簿**，**不是棘轮**。它们**不会**在状态翻转时告警。我在此前版本里把它们称作「棘轮」，那是过强的说法，已更正。真正的棘轮请看 **P26（ESLint）**。

**P18b｜Test rules（官方文档：测试发现规则与四档注解的确切语义）｜Semgrep 官方文档｜持续更新｜https://docs.semgrep.dev/writing-rules/testing-rules ｜**这一页修正了两个容易搞错的点**：夹具放在哪里，以及 `todoruleid`/`todook` 到底强不强制｜「Semgrep tests **automatically avoid failing** on lines marked with `# todoruleid` or `# todook`」
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- **更正一：夹具不在规则文件里，而是「同名兄弟文件」（name-coupled sibling）**
  > 「Semgrep looks for tests based on the **rule filename** and the **languages** specified in the rule. In other words, `path/to/rule.yaml` searches for **`path/to/rule.py`**, `path/to/rule.js`, and similar, based on the languages specified in the rule.」
  > 「The `.test.yaml` file extension can also be used for test files.（测试 YAML 语言规则时必须用）」
  - 所以三选一的答案是**第三种**：既不是「同一文件」，也不是「无关目录」，而是 **`rule.yaml` ↔ `rule.py` 同名配对**。好处是**零配置发现**（`semgrep --test rules/` 自动配对）+ 规则文件保持可读。
  - 想分离目录也行，但**必须镜像子目录结构**：「The subdirectory structure of these two directories **must be the same** for Semgrep to correctly find the associated files.」命令形如 `semgrep --test --config tests/rules/ tests/targets/`。
  - 还有 `.fixed.py` 后缀用于测试 `fix:` 的预期输出（`rule.py` + `rule.fixed.py`，diff 不一致就打印行差异）。
- **更正二：`todoruleid` / `todook` 被排除在失败计算之外**
  - 原文「automatically avoid failing on lines marked with `# todoruleid` or `# todook`」→ **它们不会让测试红，也不会在翻转时告警**。
  - 语义因此是：**「把当前的不完美登记为数据」**，而不是「把当前的不完美冻结成门禁」。
  - **与 ESLint 的关键差别（这是取舍的核心）**：

    | | 触发条件 | 状态翻转时 | 衰减治理 |
    |---|---|---|---|
    | **ESLint `eslint-suppressions.json`**（P26） | **count 超出即 fail** | 会 fail（新违规立刻红） | `--prune-suppressions` + 失效告警 |
    | **Semgrep `todoruleid`/`todook`**（P18b） | **永不 fail**（被排除） | **不告警** | 无内置 |

  - → **要「新增即拦」必须学 ESLint；要「具名登记 + 与夹具同处」学 Semgrep。两者解决的不是同一个问题。**
- **误报控制四层手段**（原文 "Too Many False Positives" 小节）：加 `pattern-not` 排除安全写法 → 加 sanitizer 切断污点链 → 用 `pattern-inside` 限缩作用域 → 用 `metavariable-regex` 过滤名字。→ **误报是规则语言的常态，必须有专门的语言构造来对抗，而不是靠「写得更小心」。**
- 其他可抄机制：`--test`（跑规则自测）、`--validate`（YAML 校验）、`--dataflow-traces`（污点规则的可解释性）、`--dump-ast`（调试为什么没命中）。

**P19｜为什么必须是 AST 而不是正则（以及 pattern-not 的必要性）｜Lucio Durán｜2026｜https://lucioduran.com/blog/ai-code-review-ast-analysis-semgrep-custom-rules ｜同一漏洞，正则写法会 ① 漏掉跨行等价写法 ② 对参数化查询**误报**；Semgrep 因为工作在 AST 上，能写成「匹配拼接、但排除参数化」｜示例：`pattern: cursor.execute($QUERY, ...)` + `pattern-not: cursor.execute("...", (...))` + `metavariable-pattern` 匹配 `$X + ...` / `f"..."` / `.format(...)` / `% ...`
- 可信度初判：中（技术博客，示例可复现）。**`wigolo 不可用，已回退常规检索`**
- **表达力天花板（本节要回答的问题）**：
  - **模式匹配的强度 = 宿主语言 AST 的规整度**，不是规则语言本身有多强。→ 一个语法自由度过高的宿主语言会拖垮模式匹配的表达力。
  - **它不能做**：跨函数的语义推理、类型推断、控制流敏感的分析（CE 版尤其）。Semgrep 的补丁是 **taint mode**（source/sink/sanitizer 三件套），把「数据流」问题降维成「三个模式 + 传播规则」。
  - → **Semgrep 的路线本质是「用受限的表达力换零误配置成本」**：规则作者不需要理解求值模型，只需要会写代码形状。

---

## 6. 可解释性：规则变红时怎样产出可读的 why

### 6.1 四门语言把这当一等公民的具体机制

**P20｜OPA 的操作级 trace 格式｜Manetu PolicyEngine 文档（trace 语义来自 OPA 本身）｜1.4.0｜https://cljdoc.org/d/io.github.manetu/mpe-knowledge/1.4.0/doc/debugging-policies ｜trace 把求值过程打印成 6 种操作 × 缩进深度的文本流，**能看出「是哪一条条件 Fail 的」**｜操作集：`Enter` / `Exit` / `Eval` / `Unify` / `Fail` / `Redo`
- 可信度初判：中高（第三方产品文档，格式可交叉验证）。**`wigolo 不可用，已回退常规检索`**
- 可引用的格式（**可直接照搬为「门禁判红的 why」**）：每行四列 = **位置**（policy MRN + 行号）/ **深度**（缩进）/ **操作** / **表达式**。
  - `Fail` 精确指出哪条条件不成立（例：`Fail principal.sub = resource.owner`）；
  - `Redo` 表示回溯/换下一个候选（例：对集合元素逐个试 `suffix`）→ **能看到「搜索过程」，而不只是「结论」**；
  - 实用配套：`--trace-filter`（正则按策略 ID 过滤）、trace 走 stderr / 结果走 stdout。
  - **分层调试法**：先看「哪条策略投了反对票」（决策级），再看「那条策略为什么反对」（表达式级）。→ **两级输出比一个巨型 trace 可用得多。**

**P21｜OPA 决策日志（可重放的机制）｜Open Policy Agent 官方文档｜持续更新｜https://www.openpolicyagent.org/docs/management-decision-logs ｜每条决策一个事件，含 `decision_id` / `trace_id` / `span_id` / `path` / `query` / `input` / `result` / `bundles.revision` / `metrics`｜`trace_id`/`span_id` 遵循 **W3C trace-context**
- 可信度初判：**高（一手）**。**`wigolo 不可用，已回退常规检索`**
- **最容易被忽略但最贵的一层：可重放**
  - `nd_builtin_cache` 缓存所有**非确定性 builtin** 每次调用的输入/输出映射，专供「调试与决策重放」。
  - **敏感数据治理**：`masked` / `erased` 两个数组用 **JSON Pointer** 标明哪些字段被遮蔽/擦除。→ **「可解释」与「不泄露」的冲突用字段级标注解决，而不是二选一。**
  - → **如果门禁今天红、明天复现不出来，前面所有解释都作废。** 这是对规则求值「无副作用」的硬要求。

**P22｜CEL 的 Z3 路线（proof / counterexample）｜cel.dev｜持续更新｜https://cel.dev/ ｜CEL 官方谈的不是 trace，而是**证明**：用 Z3 定理证明器「以数学方式证明政策正确性、检查 AST 等价性、确保整个输入空间的安全不变量」｜"prove correctness, safety invariants, and equivalence for all inputs"
- 可信度初判：**高（一手）**。**`wigolo 不可用，已回退常规检索`**
- 定位说明（**这条必须讲清楚，否则会被误解**）：Z3 用来做**离线形式验证**（验证规则本身写对了），不是用来**在运行时解释一次判定**。→ **proof 与 trace 是两件事，不是替代关系**：
  - **trace** 回答「这一次为什么这么判」；
  - **proof** 回答「这条规则对所有输入是否都成立」；
  - **counterexample**（SMT 反例）回答「哪一组输入会让它不成立」——这是**写规则时的调试工具**，不是判定时的解释工具。

**P23｜Semgrep 的 `todoruleid` / `todook`（第三种：把「已知错」具名登记）｜见 P18｜2026｜https://github.com/trailofbits/skills/.../quick-reference.md ｜不解释「为什么」，而是把「现在这样是错的 / 对的」**写在规则旁边，并期待未来翻转**｜注解即文档
- 可信度初判：中高。**`wigolo 不可用，已回退常规检索`**
- 定位：这是**最低成本、最抗腐坏**的一层——它不要求引擎聪明，只要求**登记制度**。

### 6.2 综合：可解释性是三层输出，不是一个开关

| 层 | 回答什么问题 | 代表机制 | 成本 |
|---|---|---|---|
| **决策级** | 哪条规则红了/绿了 | OPA decision log、`allow`/`deny` 分离、结构化返回值 `{result, reason, details}` | 低 |
| **表达式级** | 那条规则的哪一条条件 Fail | OPA `--explain` trace（Enter/Exit/Eval/Unify/Fail/Redo + 行号 + 缩进） | 中（要设计操作集与缩进） |
| **证据级** | 是哪些具体值导致它 Fail | trace 里的变量绑定（`Unify` 行）、Semgrep 的 metavariable 绑定、SMT 反例 | 高 |
| **可重放** | 明天还能不能复现 | OPA `nd_builtin_cache`、求值无副作用 | 中（要求架构上排除非确定性） |

**两条可直接写进报告的判断**：
1. **没有任何一个样本只用一种。** OPA 同时有 trace + decision log + 结构化返回值。
2. **「静默通过」比「误报」危险一个数量级。** CUE 的开放/封闭结构混用导致 silent pass（P16）；Rego 的 builtin 错误默认变 `undefined`（≈false）（P02）。→ **规则语言必须让 `pass` / `fail` / `unknown` 是三个不同结论**，否则门禁会给出虚假的安全感。OPA 在 Wasm ABI 层把 undefined 显式化（P24）就是这个道理。

---

## 7. 嵌入形态取舍

**P24｜WebAssembly（OPA 的 Wasm 编译目标）｜Open Policy Agent 官方文档｜持续更新｜https://www.openpolicyagent.org/docs/wasm ｜`opa build -t wasm -e <entrypoint>` 把 Rego 编译成 `policy.wasm`；产物是**已规划好的求值路径**（不是把 OPA 服务器塞进 Wasm，也不是交叉编译的 Go 代码）｜Wasm 目标**至少需要一个 entrypoint**；模块导出 `opa_wasm_abi_version`（i32 常量）
- 可信度初判：**高（一手）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的成本清单：
  - **语言能力被削**：「The core language is supported fully but there are a number of built-in functions that are **not** [supported], and **probably won't be** natively supported in Wasm」。→ **宿主必须自己实现这些 builtin**。
  - **接口是 ABI + 共享内存**：宿主需提供 `env.memory`（连续可变字节数组）+ 一组导入函数，地址都是 32 位偏移。
  - **ABI 有版本号**（0.27.0 起，`opa_wasm_abi_version` == 1）→ 有版本就有兼容性治理义务。
  - **三值语义在 ABI 层显式**：Wasm 输出的是**变量赋值集合**，调用方必须先判空（= undefined），再取 `result`。

**P25｜opa-py-wasm（Python 进程内求值的 SDK）｜Intuit｜2026｜https://github.com/intuit/opa-py-wasm/blob/main/docs/guide.md ｜「an in-process Python SDK for evaluating OPA policies compiled to WebAssembly. It uses Wasmtime and **does not require an OPA server, subprocess, or network call at runtime**」｜**"The only runtime dependency is `wasmtime`"**；requires Python 3.10+
- 可信度初判：中高（一手项目文档）。**`wigolo 不可用，已回退常规检索`**
- **直接回答「WASM 插件能不能满足零依赖」——不能**：
  - 即使最「进程内」的 Python 方案，也必须引入 `wasmtime` **二进制依赖**。
  - **不在运行时编译 Rego**：「consumes a precompiled Wasm module and **does not compile Rego at runtime**」→ 构建期就要有 OPA 工具链。
  - 线程安全要维护**有界实例池**，每个并发求值独占一个 Store + Instance + 线性内存 + OPA heap。
  - 值得抄的一条：随产物记录 **policy version / source commit / OPA compiler version / SHA-256 digest / compiled entrypoints / required host builtins**。→ **策略产物需要自己的 provenance**。

**P26｜ESLint bulk suppressions（「宿主内嵌 + 棘轮」的最佳工业先例）｜ESLint 官方博客｜2025-04（v9.24.0）｜https://eslint.org/blog/2025/04/introducing-bulk-suppressions/ ｜**这是全包对用户场景最直接可抄的一份实现**：把存量违规记进一个可提交的文件，规则立刻以 error 生效，但只对新代码生效｜`eslint --suppress-all --fix` / `--suppress-rule`；产出 `eslint-suppressions.json`
- 可信度初判：**高（一手官方博客，含设计理由与被承认的局限）**。**`wigolo 不可用，已回退常规检索`**
- **官方给出的问题陈述（可直接引用为用户场景的注脚）**：
  > 「every development team faces the same challenge: you want to enable a new ESLint rule to improve code quality, but your existing codebase already contains numerous violations. When the rule isn't auto-fixable, the path to enabling it as an error can be challenging.」
  > 官方列举的四个常规做法（全修 / 降级为 warning / 按文件禁用 / 行内 disable 注释）——「**none provides an ideal balance between enforcing standards for new code while addressing existing violations over time**」。
- **机制细节（这些是真正的工程知识）**：
  - 抑制文件按 **(规则, 文件) → count** 记录，形如 `{"src/file1.js": {"no-undef": {"count": 1}}}`。
  - **超出计数就全量曝光**：「if a file originally had 2 suppressed `no-undef` errors but now has 5, ESLint will **display all 5**」。
  - **官方解释为什么这么设计（承认了局限）**：「Because suppressions are tracked **per file and rule**—not per specific line or code change—**there's no reliable way to determine whether the new violations were introduced recently or already existed**. Rather than trying to guess which violations to hide, ESLint chooses to **show the full picture**.」
  - **衰减治理**：`--prune-suppressions` 清理已不存在的抑制；发现失效抑制时会告警。
  - **可观测**：被抑制的违规仍记录在 `LintResult#suppressedMessages`，供工具消费。
- → **这条同时回答了三件事**：① 「冻结存量、新增即拦」**有工业实现**；② 它的**粒度是 count 而非行**，因此会出现「修了 1 个又新加 1 个 → 全部曝光」的行为；③ 官方在原文中直接交代了这个取舍（「Rather than trying to guess which violations to hide, ESLint chooses to **show the full picture**」）——**注意只引这句，不要替官方补「为了躲开 digest 脆弱性」之类的因果关系，那是推断**。

### 7.1 四种形态对照（在「离线可跑 + 零第三方依赖」约束下）

| 形态 | 先例 | 零依赖？ | 离线？ | 真实代价 | 判断 |
|---|---|---|---|---|---|
| **纯宿主语言库（内嵌解释器）** | Starlark 嵌入模型（P14）、ESLint 插件（P26） | **✅** | ✅ | 自己要写 lexer/parser/evaluator；性能受宿主限制 | **用户场景的唯一自洽解** |
| **宿主语言的第三方库（如 cel-python）** | cel-python（P27） | **❌ 6 个运行时依赖** | ✅ | 依赖树 + 版本漂移 + **不含 CEL 的静态类型检查** | 看似最省事，实际破坏零依赖 |
| **独立 CLI（子进程）** | `opa eval`、`souffle`、`semgrep`、`cue export` | ❌（要先装）+ ⚠️ 版本漂移 | ✅ | **版本钉住问题**（P08 的真实案例） | 适合「规则是主角」；不适合「宿主已有整套门禁」 |
| **WASM 插件** | OPA `-t wasm`（P24）、opa-py-wasm（P25） | ❌（需 wasm 运行时） | ✅（但构建期需工具链） | 语言能力被削 + ABI 版本治理 + 实例池 | **零依赖约束下直接排除** |

**P27｜cel-python（纯 Python 的 CEL 实现）的真实成本｜cloud-custodian / PyPI｜v0.5.0 于 2026-01-31 发布｜https://github.com/cloud-custodian/cel-python ；https://pypi.org/project/cel-python/ ｜「Pure Python implementation of Google Common Expression Language」，「has **minimal dependencies**, runs quickly, and can be embedded into Python-based applications」｜**但它的「minimal」是 6 个：`google-re2`、`jmespath`、`lark`、`pendulum`、`pyyaml`、`tomli`**
- 可信度初判：中高（仓库 README 一手；依赖数与下载量为 PyPI/Snyk 快照）。**`wigolo 不可用，已回退常规检索`**
- 可引用数字（2026-08 快照）：v0.5.0（2026-01-31）、Python ≥3.10、**6 个运行时依赖**、Apache-2.0、GitHub ~152★、20 位贡献者、~6.7M 下载/月、Snyk 健康分 81/100、无已知漏洞。
- **两个决定性的技术细节**：
  1. **它不做 CEL 的静态类型检查**：「In principle CEL can pre-check types. However… **Rather than try to pre-check types, we'll rely on Python's implementation.**」→ **如果你要「类型检查先于求值」这个核心价值，cel-python 给不了。**
  2. **它的 parser 是 Lark 写的**（「processed through Python **Lark**」）→ 印证了「Lark 是小语言最小技术栈」这条判断，也说明**自写 parser + Lark 之间并不是二选一**：可以先借 Lark 起步。
- 同域替代品（同为 PyPI 快照）：`cel-expr-python`（C++ CEL 的包装，**平台相关 wheel**，234K/月）、`common-expression-language`（**平台相关 wheel**，137K/月）、`leval`（纯 Python、AST 走查，181.9K/月）。→ **凡是想要性能的，都放弃纯 Python；凡是要纯 Python 的，都没有静态类型检查。**

---

## 8. 高置信度事实（8 条，可直接进报告）

1. **OPA 官方 FAQ 自己承认 Rego 报错难读**：原文「Embedded terms like `not p[q[_]]` sometimes produce **difficult to decipher error messages**」，且给用户的解法是「把嵌套项提到规则外」——**把可读性责任推给规则作者**。〔P03〕
2. **「非图灵完备」在 Rego 里的可执行形态是 `safety` 检查**：编译器要求「every rule has **finitely many inputs/outputs**」，不满足就报 "rule is not safe"；否定不能被迭代遍历，只能拿别的规则的值去 CHECK。〔P03〕
3. **partial evaluation 的产物仍是策略本身**：原文「Normal evaluation produces a decision that can be **enforced**… but partial evaluation produces **new policies** that can be evaluated later when the unknowns become known」；用途是把「搜索」编译成「索引友好形式」与「data filtering（下推 SQL WHERE）」；CLI 形态 `opa eval --partial`，产品形态 `POST /v1/compile`。〔P04〕
4. **CEL 的三条设计哲学原文**：「CEL evaluates in **linear time**, is **mutation free**, and **not Turing-complete**. **This limitation is a feature of the language design**, which allows the implementation to evaluate **orders of magnitude faster** than equivalently sandboxed JavaScript.」且系统必须含 5 个组件，其中**编译器可在控制面 ahead-of-time 运行**——这就是「类型检查与求值分离」的一手依据。〔P11〕
5. **Starlark 用「删掉特性」换取确定性 + 并发安全**：规范原文「There are no user-defined types, no inheritance, no reflection, no exceptions, no explicit memory management. Execution is finite. The language does not allow recursion or unbounded loops.」理由是「simple → 无数据竞争（freezing）」，并明确「**The language is deterministic and hermetic.**」；但终止性**有条件**且**可被实现关闭**。〔P14〕
6. **ESLint bulk suppressions 是「冻结存量、新增即拦」的工业实现**：抑制文件按 (规则, 文件) 记录 count，超出即**全量曝光**；官方明说粒度不精确（"no reliable way to determine whether the new violations were introduced recently"），并选择「**show the full picture**」而非猜。〔P26〕
7. **Semgrep 的四档注解是「登记簿」而非「棘轮」，且夹具是同名兄弟文件**：`# ruleid:`（必须命中）/ `# ok:`（必须不命中）**参与** pass/fail；`# todoruleid:`（已知漏报）/ `# todook:`（已知误报）被官方**排除在失败计算之外**（"automatically avoid failing on lines marked with..."），因此状态翻转时**不会告警**。夹具位置由**规则文件名 + 规则声明的语言**推导：`path/to/rule.yaml` 找 `path/to/rule.py`；分目录时两棵树的**子目录结构必须相同**。〔P18 / P18b〕
8. **「会响的棘轮」只有 ESLint 那一种形态**：count 超出即 fail、失效条目会告警、`--prune-suppressions` 收口。**Semgrep 的 `todoruleid/todook` 与 ESLint 的 suppressions 解决的不是同一个问题**——前者是「把不完美登记为数据」，后者是「把不完美冻结成门禁」。〔P18b / P26〕

---

## 9. 不要引用清单（会失真，或来源不够硬）

> **本表是「勿引用清单」的唯一真源。** 下游（底稿 / 报告）**只引编号、不复制正文**——复制即产生派生副本并开始漂移。若报告需要一张表，请从本表生成，不要另维护一份。

| # | 类型 | 不要引用的说法 | 问题 | 该做哪种修正 | 应改成 |
|---|---|---|---|---|---|
| X1 | **动机归因** | 「Bazel 为了性能/安全**特意删掉了** while 和 class」 | 规范**没有**给逐条理由，也没有省略清单；`while`/`class` 是**保留字但不在文法中**（reserved as possible future keywords） | 删因果句 | 引规范原文，或写「刻意不给语法」 |
| X2 | **推论未证** | 「Rego 是 Datalog 子集 → 用户函数不可自递归 → 求值必然终止」 | **这是推论，不是 OPA 官方表述**；官方 FAQ 与 policy-language 页都不出现 "Turing" / "decidable" / "termination" | 降级为 L2 或换一手 | 改用 **safety（finitely many inputs/outputs）** 这条官方原文（P03） |
| X3 | **推论未证** | 「OPA 用 partial evaluation 做 XXX」这类泛论 | 官方 Philosophy / FAQ / External Data 三页**都不谈** partial evaluation；唯一一手来源是维护者博客（P04） | 降级为 L2 或换一手 | 只引 P04 的原句，或引 Compile API / data filtering 的具体文档 |
| X4 | **事实错（边界）** | 「Dhall 保证不挂死」 | 官方自己说存在「take longer than the **heat death of the universe**」的短程序，且 total 的收益只是「significantly less probable」 | 改表述（补边界） | 写「保证终止（不保证时限）；仍需 wall-clock 超时」 |
| X5 | **推论未证** | 「Jsonnet 是图灵完备的」直接下断言 | 本轮**未取得官方明说**（官网只说 side-effect free / formally specified / 支持函数与继承） | 降级为 L2 | 写「提供函数与递归，**不提供** Dhall/CUE 那样的终止保证」 |
| X6 | **推论未证** | 「非图灵完备 → 判据可解释」 | **CUE 是反证**：保证终止但只给 `⊥` + 位置，深嵌套难定位，还会 silent pass | 降级为 L2 / 拆成两句 | 把两者拆开：非图灵完备换来「不挂死 + 可静态检查 + 解释器可零依赖」，**不含可解释性** |
| X7 | **事实错** | 「cel-python 是轻量/零依赖方案」 | 它自称 "minimal dependencies"，实际 **6 个运行时依赖**，且**不做 CEL 的静态类型检查** | 改数字 | 引 P27 的依赖清单与「rely on Python's implementation」原话 |
| X8 | **待复核** | Rego v1 三态常量名与「v0.34.0 起引入」的时间点 | 主要通过中文技术博客读取（引了 `ast/ast.go` 但未给官方链接） | 复核后定级 | 定稿前以 `openpolicyagent.org/docs/v0-upgrade` 复核 |
| X9 | **事实错** | 「OPA 在 Windows 上不可用」 | **错误**：官方发布 `opa_windows_amd64.exe`（v1.22.4，61.7 MB） | 改事实 | 见附录 A；真实理由不是「没有 Windows 版」 |
| X10 | **无来源** | **Sentinel（HashiCorp）** | **本轮 0 来源**，未取得任何一手资料 | 不写 | 列为缺口，不要写 |
| X11 | **事实错** | 「Semgrep 的 `todoruleid`/`todook` 是棘轮 / 会拦住新增」 | **过强**。官方文档原文：测试「**automatically avoid failing** on lines marked with `# todoruleid` or `# todook`」→ 它们**永不 fail，翻转时也不告警**，是**登记簿** | 改事实 | 写「具名登记 + 排除在 pass/fail 之外」；要「新增即拦」请引 **ESLint**（P26） |
| X12 | **事实错** | 「Semgrep 把夹具写在规则文件内」 | **错**。夹具是**同名兄弟文件**（`rule.yaml` ↔ `rule.py`），或镜像子目录的两棵树；`.test.yaml` 用于 YAML 语言规则 | 改事实 | 引 P18b 原文「`path/to/rule.yaml` searches for `path/to/rule.py`」 |

**类型字段的意义**（为什么必须分）：三类条目的**失效方式不同，修正动作也不同**——
- **事实错** → 要**改数字/改定性**（X7 X9 X11 X12）；
- **推论未证** → 要**降级为 L2 或换一手来源**（X2 X3 X5 X6），**不需要改结论方向**；
- **动机归因** → 要**删掉因果从句**（X1），结论可留、理由不可留；
- **待复核 / 无来源** → 不改，标出来（X8 X10）。

混在一列会导致下游「拿事实错的修法去修推论」（白改方向），或「把动机句当推论只降级不删」（仍然失真）。

---

## 10. 待核清单（T 表）：未证实但已在用的断言

> **与 §9（X 表）的区别**：X 表收「**已确认是错的或过强的**」说法——动作是「别引用」；T 表收「**没核过、但已经在推理里用了**」的说法——动作是「别当结论，先实测」。两者不可合并，因为**一个已知错、一个未知真假**，混在一起会让「勿引用」失去判据。
>
> **流转规则**：T 项实测后 → 若成立，升级为 L1 进正文；若不成立，**移入 §9 X 表**并标注类型。**T 项不允许长期滞留**。

| # | 待核断言 | 它被用来支撑什么 | 已查到什么 | 缺什么 | 一条命令可验 |
|---|---|---|---|---|---|
| **T1** | `semgrep --test` 在「发现 0 个测试文件」时**退出码非 0** | data-analyst 底稿 §C.5 原则 4「对齐必须靠机制」把 Semgrep 的**命名约定**列为四种机制之一；成立前提是「改规则名不同步改夹具名 → 会响」 | ① 官方 CLI reference 的 EXIT STATUS 表只覆盖 `semgrep scan` / `semgrep ci`（0/1/2/3/4/5/7/8/13/14），**逐条都不描述 `--test` 的零发现行为**；② 官方明确 `--test` 的**发现**机制是「基于 rule 文件名 + 声明语言」，但**未说明零发现时的退出码**；③ **反向的 L1 证据（同族但不同命令）**：官方原文「0: Semgrep ran successfully and found no errors (**or did find errors, but the `--error` flag is not being used**)」→ **不加 `--error` 时，有命中也是 exit 0** | `--test` 模式下的零发现退出码，官方文档**没有覆盖** | 见下方复现脚本 |

**T1 的复现脚本**（十秒，无需网络）：

```bash
mkdir -p /tmp/t1 && cd /tmp/t1
cat > rule.yaml <<'EOF'
rules:
  - id: demo
    languages: [python]
    severity: ERROR
    message: demo
    pattern: eval(...)
EOF
printf 'eval(x)\n' > rule.py
semgrep --test . ; echo "A_exit=$?"      # 正常配对：预期 0
mv rule.py renamed.py
semgrep --test . ; echo "B_exit=$?"      # 名字对不上：这就是待核点
```

- 若 `B_exit != 0` → **T1 成立**，命名约定确实是「会响的机制」，原则 4 四例成立，本项升 L1。
- 若 `B_exit == 0` → **T1 不成立**，命名约定只是**约定**；原则 4 降为三例（结论方向不变，因为另外三例是本仓 L1）；**本项移入 §9 并定为「事实错」型**（因为它会被当成「会响」引用）。

**执行状态（2026-11-26）**：本机 **未安装 semgrep**（`command -v semgrep` 无输出），因此**尚未实测**。可用环境：Python + pip 均可用，如需安装可执行 `pip install semgrep`（体积较大，约数百 MB，含核心二进制），是否安装待 team-lead / data-analyst 决定。**在拿到实测数字前，T1 保持「待核」，不得作为任何结论的前提。**

**结案（2026-11-26）：不追。** 装 semgrep 约数百 MB，且 T1 不 gate 任何结论（「厂商默认不响」已由官方 exit status 原文独立支撑）。保留复现脚本，供有环境的复核者补测；在此之前 T1 永不计入任何结论的前提。

**为什么把 T1 单独建表而不是塞进 X 表**：data-analyst 的判断是对的——他没有写错 Semgrep 的事实，只是**在「按文件名配对」与「改名会报错」之间少核了一步**。这属于「推论未证」的**过程性**问题，不是「已发布的错误说法」。X 表的判据是「**我们已确认它错**」，T1 尚未确认。

**但有一条同族的 L1 值得一并记住（它不依赖 T1 的结果）**：Semgrep **默认不拦**——官方 CLI reference 原文「0: Semgrep ran successfully and found no errors (**or did find errors, but the `--error` flag is not being used**)」，即**不加 `--error` 时，命中 ERROR 级规则也返回 exit 0**。
- 真实翻车案例（**第三方 issue 报告，含可复现命令、日期与版本号**，非官方文档）：某项目用 Semgrep SAST 当门禁，实测「有 ERROR 级发现仍 exit 0」，结论是**该门禁在当前实现下不可能拦下任何提交**（2026-10-10 实测，`semgrep 1.168.0`）。来源：`github.com/boyingliu01/xp-gate` issue #518。
- 可信度说明：这条**命令与版本都给了，属可复核**，但**发布者是使用者而非 Semgrep 官方**——引用时请写「有使用者实测报告（含复现命令）」而不是「官方承认」。
→ **对本仓的直接含义**：**任何「调用外部扫描器当门禁」的实现，第一件事是核实它的默认退出码语义，而不是假设「发现问题就会失败」。** 这条可直接引用。

---

## 附录 A：与本团队 data-analyst 的接口（形态排除的真实理由）

> 这一节是为 team-lead 转交 data-analyst-agent 准备的，回答「三平台分发下怎么排除形态二」。
> **重要更正**：不能再用「OPA 不支持 Windows」当理由——它支持。

| 引擎 | Windows 可用性 | 真正的排除理由 |
|---|---|---|
| **OPA（Rego）** | **官方发布 `opa_windows_amd64.exe`**（v1.22.4，2026-11-12，61.7 MB，Apache-2.0；亦有 winget 包） | 它是**独立二进制/子进程**，不是可 `import` 的库；零依赖约束下等于「随仓分发一个 61.7 MB 的 Go 二进制」+ **版本钉住义务**（P08 的 HashiCorp 案例就是版本踩坑）；ARM64 native 兼容性官方未确认 |
| **Soufflé（Datalog）** | **无官方 Windows 支持**：预编译包只有 Debian 与 macOS；官方 Build 文档只写 Ubuntu/Debian 与 macOS 两条路径 | 在 Windows 上要自建（MSVC + vcpkg + chocolatey 装 cmake/bison/flex），或依赖第三方打的 zip（如 CTADL 提供 `souffle-windows-x64` 并附 `souffle.bat`）→ **与「零依赖、离线可跑」冲突最严重** |
| **cel-python（CEL）** | 纯 Python wheel（`py3-none-any`），**跨平台无问题** | 真正的排除理由是 **6 个运行时依赖 + 不做静态类型检查**（P27），不是平台 |

**结论**：形态二的排除理由应当从「平台不支持」改为「**分发形态与版本责任**」——凡是需要随仓附带一个外部运行时/二进制的方案，都要额外承担「版本钉住 + 跨平台构建 + 供应链」三项成本，而这三项与「零第三方依赖」直接互斥。
