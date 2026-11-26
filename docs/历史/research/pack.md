# 素材包：自制编程语言的外部事实基础

> 检索执行：信息搜集专员 查文渊 ｜ 检索时间：2026-11-26 ｜ 来源类型：线上实时检索（web search / 网页正文抓取）
> **检索通道说明**：本会话运行时 **wigolo 深度检索连接器不可用**（无 `mcp__wigolo__*` 工具授权）。已按回退规则改用常规联网搜索 + 网页正文抓取，全部条目在「可信度初判」列标注 **`wigolo 不可用，已回退常规检索`**。涉及关键数字的条目尽量回溯到官方文档 / 项目仓库 / 会议幻灯片原文；仍为二手转述的，统一在文末「存疑/单一来源清单」中标出。
> 下文每条素材格式：**【来源标题｜机构/作者｜日期｜URL｜一句话结论｜可引用数字】**
>
> **引用分级（与 `policy-dsl.md` 同一套，务必区分三层）**：
> - **L1 事实**（无标记）＝ 一手原文或可复现数字，可直接引；
> - **L2 归纳**（标 `[本文归纳]`）＝ 我从多个 L1 归纳的模式，**无单一出处**（如「baseline 棘轮」一词、「会响 vs 不响」的分类），引用时须标注为本文归纳；
> - **L3 动机归因**（标 `[动机未证实]`）＝ 推测「某项目这样做**是为了** X」，**一律不得写成事实句**。典型错误句式是「**因此 X 这样做是为了 Y**」，方向猜对也无法溯源。
>
> 本包已按此规则回查：§8 的 S68 / §6.3 对照表 / 事实 23 已更正 Semgrep 的机制定性；CEL 表达力边界、ESLint 取舍说明、Bazel `while/class` 三处动机归因已降级或删除（见 §10 的 D17 与 X1/X5/X11/X12）。

---

## 1. 语言实现路径与真实工作量

### 1.1 树遍历 vs 字节码 VM：倍数是可以量化的

**S01｜Crafting Interpreters（全书在线版）｜Robert Nystrom｜2021｜https://craftinginterpreters.com/｜同一门教学语言 Lox 用两种方式完整实现两遍（jlox = Java 树遍历，clox = C 字节码 VM + 标记清扫 GC），是「先走通再提速」的标准教学路径｜两遍实现覆盖同一语言；clox 单遍编译（Pratt parser 直接吐字节码，不建 AST）**
- 可信度初判：高（一手，作者官方网站）。**`wigolo 不可用，已回退常规检索`**
- 备注：书中未给出统一的「快 N 倍」官方数字，只说字节码「明显更快」。倍数需引用第三方实测（见 S02）。

**S02｜loxcraft：Lox 语言工具链（含基准测试表）｜Ajeet D'Souza / Kartik Sharma（Rust 实现，MIT）｜仓库持续更新｜https://github.com/ajeetdsouza/loxcraft ｜社区用同一套 benchmark 同时跑 loxcraft（Rust 字节码）、clox、jlox，给出可比的绝对耗时｜见下表的 zoo / properties 两项差距最大**
- 可信度初判：中高（一手仓库自带 benchmark，但为个人项目、单机单次测量）。**`wigolo 不可用，已回退常规检索`**
- 可引用数字（M1 Pro / 16GiB / macOS 13.2；单位秒，越低越好）：

| benchmark | loxcraft(Rust VM) | clox(C VM) | jlox(Java 树遍历) |
|---|---|---|---|
| binary_tree | 8.29 | 8.13 | 26.41 |
| fib | 10.90 | 10.09 | 21.89 |
| properties | 10.05 | 5.98 | 69.77 |
| trees | 9.97 | 8.72 | 72.87 |
| zoo | 10.67 | 6.18 | 100.10 |

- 解读要点：树遍历 → 字节码 VM 的加速在**面向对象/属性访问密集**的负载上最明显（zoo 16x、properties 11.7x），在**纯数值递归**上只有 2x 量级（fib 2.0x）。这对「先做 VM 还是先做 tree-walker」的决策很关键：**VM 的收益取决于你的目标语言有多少「解释器开销放大」的操作**。

**S03｜clox 重实现（含自测基准）｜Spiky2123 / GitHub｜2025–2026｜https://github.com/Spiky2123/CLox ｜同一作者在自己机器上对比 jlox 与 clox，给出逐项 speedup｜「7x faster than jlox on average, up to 12.19x on closures」**
- 可信度初判：中（个人项目自测，非同行评审）。**`wigolo 不可用，已回退常规检索`**
- 可引用数字：Fibonacci 递归 2.447s → 0.445s（5.50x）；方法/实例调用 6.94x；循环算术 7.03x；字符串 3.35x；闭包 12.19x；5 次取中位数，Ryzen AI 9 365 / 32GB / `-O2`。
- 机制解释（可直接写进报告）：jlox 每次求值都重新遍历 AST 节点并新分配 Environment 对象；clox 把表达式编译成字节码一次，之后在栈上扁平 dispatch；闭包项差距最大因为 clox 用 open/closed upvalue 避免了每次创建闭包都堆分配。

### 1.2 后端选择：LLVM / Cranelift / QBE / libgccjit 的量级

**S04｜Introduction to QBE（FOSDEM 2022 演讲幻灯片，含 LOС 与实测表）｜Drew DeVault｜2022-01-16｜https://archive.fosdem.org/2022/schedule/event/lg_qbe/attachments/slides/4878/export/events/attachments/lg_qbe/slides/4878/qbe.pdf ｜QBE 的自我定位是「用 10% 的代码拿到 70% 的性能」，并给出三个编译器的 LoC 对照与 BearSSL 实测｜14,000 行 C99 / 55 个文件**
- 可信度初判：**高（一手技术演讲，含可复现实测口径）**。**`wigolo 不可用，已回退常规检索`**
- 可引用数字：
  - LoC / 文件数：**LLVM 10,000,000 行 / 87,000 文件**；**GCC 9,000,000 行 / 100,000 文件**；**QBE 14,000 行 / 55 文件**。
  - 编译 BearSSL：Clang 12.0.1 `-O2` 构建 5.05s、测试 45.91s；GCC 11.1.2 `-O2` 构建 4.24s、测试 43.79s；**cproc+QBE 构建 1.30s、测试 62.87s**。
  - 演讲者结论句：**"73% of the runtime performance and 380% the compile performance of advanced compilers in 0.1% of the code"**（注：幻灯片同一页也写了 "10% of the code"，两处口径不一致，引用时建议只引 14k vs 10M 这组硬数字）。
  - **cproc**：基于 QBE 的自举 C11 编译器，**8,000 行 C**，能构建 GCC 4.7、binutils、util-linux、BearSSL、git、u-Boot。

**S05｜Wasmtime 提案支持矩阵（工程化门槛定义）｜Bytecode Alliance｜持续更新｜https://bytecodealliance.github.io/wasmtime/stability-wasm-proposals.html ｜Wasmtime 把「支持某提案」拆成 6 个必过格子：Phase 4 / Tests / Finished / Fuzzed / API / C API，Tier 1 必须全绿｜Tier 1 共 17 个提案，其中 16 个 Phase 4 全绿，只有 component-model 例外**
- 可信度初判：高（一手官方文档）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：「Tests」列的定义是**所有官方 spec tests 必须通过，且至少在全部 Tier 1 平台的 Cranelift 后端通过**；「Fuzzed」列要求**至少一周 fuzz 且 fuzz target 必须真正触达新代码路径**（文档专门举反例：只在 compile fuzz target 里启用 reference types 而不实例化、不跑函数，根本触达不到 JIT 为 table 指令发的快速路径）。

**S06｜编译器后端横向对比表（MEP-42 调研）｜第三方技术笔记（非官方）｜2026｜https://tamnd.github.io/brain/research/assembly/backends/00_backends_summary ｜给出 13 种代码生成后端的编译速度 / 代码质量 / 目标平台 / 依赖成本对照｜Cranelift 代码质量约为 C `-O2` 的 60–70%，QBE 约 70%，MIR 约 50–60%，TCC 约 30%**
- 可信度初判：**低–中（二手汇编，作者自称「informal，作者主张 + 社区基准」）**。**`wigolo 不可用，已回退常规检索`**
- 用途限定：只能作为「量级感觉」引用，不能作为权威数字。真正可引用的替代锚点是 S04 的 QBE 实测与 S07 的编译速度实测。

**S07｜How Our Rust-to-Zig Rewrite Is Going（Roc 编译器重写复盘，含构建时间表）｜Richard Feldman｜2026-07-15｜https://rtfeldman.com/rust-to-zig ｜一次真实的「换实现语言」全记录，给出 LoC、构建时间、内存安全 bug 分类的完整前后对照｜487 天；354K 行 Rust → 464K 行 Zig；增量构建 3.4s → 0.035s**
- 可信度初判：**高（一手，作者即 Roc 作者，数据自陈并给出测量环境）**。**`wigolo 不可用，已回退常规检索`**
- 可引用数字（Intel 桌面 / Ubuntu 26，冷构建 + 改 parser 后的增量构建）：

| 编译器 | LoC | 冷构建 | 增量构建 |
|---|---|---|---|
| 原版 Rust 1.85 | 354K | 32.4s | 10.0s |
| 原版 Rust 1.97 | 354K | 25.4s | 3.4s |
| 重写版 Zig 0.16（功能对等） | 320K | 39.6s | 8.6s |
| 重写版 Zig 0.17（今天） | 464K | 32.1s | **0.035s** |

  - 原话：**"`zig build --watch -fincremental` can rebuild a change to our current ~450K lines of Zig code in about 35 milliseconds"**；并强调这是**行数多 50%** 的代码库上比 Rust 快 100 倍。
  - 限制条件（务必一并引用，否则失真）：`-fincremental` 当时**只支持 x86-64**；且需要 Zig 0.17 nightly（含破坏性语言变更），团队选择等稳定版。
  - 内存安全统计（Roc issue tracker，由 LLM 分类）：Rust 版 **21 个内存损坏 bug（全部是 codegen 误编译，无一在编译器自身逻辑）**；Zig 版 **10 个，其中 8 个也是误编译，2 个在编译器自身（均为错误报告渲染路径的 use-after-free）**，作者承认「Rust 的借用检查器本可以抓住这两个」。
  - `unsafe` 密度：Roc 原 Rust 代码库 **约 1,200 处 unsafe / 30 万行**；对照 `rustc` **约 40,000 处 / 350 万行**。
  - 结论句：**"picking a different row would have made no appreciable difference to the project"**（换一种内存安全工具对项目没有可感知差别）。
  - 重写根因（易被忽略）：不是为了「Zig 更好」，而是 **lambda set specialization / polymorphic defunctionalization 的架构缺陷，修它等于重写大半个编译器**。

### 1.3 自举（self-hosting）的代价：三条独立的一手证词都指向「别急」

**S08｜Roc FAQ：Will Roc's compiler ever be self-hosted?｜roc-lang.org｜持续更新（2026 仍有效）｜https://www.roc-lang.org/faq.html ｜明确「永不」自举，理由是编译器性能受内存使用方式强烈影响，需要系统语言级别的内存控制｜原话 "The plan is to never implement Roc's compiler in Roc."**
- 可信度初判：**高（一手官方 FAQ）**。**`wigolo 不可用，已回退常规检索`**
- 可引用原句：「Compiler performance is strongly influenced by how memory is used, and there are many performance benefits to be gained from using a systems language like Zig which offers more direct control over memory than Roc ever should.」
- 同页另一条相关决策：Roc 只编译到机器码与 WebAssembly，**不打算支持 JS/JVM/CLR/BEAM 等高层目标**，理由是范围控制 + 高层目标会破坏高性能包生态（举例：Roc 的 `U64` 在 JS 里只能变成堆分配的 `BigInt`；`Str` 是 UTF-8 而 JVM/CLR/JS 都是 UTF-16）。

**S09｜A decade of developing a programming language（Inko 十年复盘）｜Yorick Peterse｜2023-11-14｜https://yorickpeterse.com/articles/a-decade-of-developing-a-programming-language/ ｜一门语言作者用十年给出的「不要做」清单，其中「不要自举」和「不要自己写代码生成器/链接器」直接对应实现路径选择｜"defer writing a self-hosted compiler until you have a solid language and ecosystem"**
- 可信度初判：**高（一手，作者自述，且 Inko 仍在维护可交叉验证）**。**`wigolo 不可用，已回退常规检索`**
- 可引用原句与要点：
  - 自举：「Maintaining a single compiler is already a challenge, but maintaining two compilers (one to bootstrap your self-hosted compiler, and the self-hosted compiler itself) is even more difficult.」→ 他最终放弃，**改用 Rust 写编译器并长期保持**。
  - 自写 codegen/linker：「For every such component (a linker, a code generator, etc) you add on top, it will take several more years before the stack as a whole becomes useful.」并直言「you are probably not one of them（能写出比现成方案更好的链接器的人）」。
  - 例外：**解释型语言的字节码生成器是值得自己写的**（"bytecode generators are typically not that complicated to implement"）。
  - 渐进类型：「gradual typing ends up giving you the worst of both dynamic and static typing」——他为此把 Inko 从渐进类型改成静态类型。
  - 语法 bikeshedding：明确列为浪费时间的头号陷阱之一。
  - **「最好的测试套件是一个真实应用」**（"The best test suite is a real application"）。

---

## 2. 规范与一致性测试治理（最关键方向）

### 2.1 ECMAScript / TC39：测试是标准的一部分，不是标准的附属品

**S10｜tc39/test262 README（官方一致性测试套件）｜TC39 / Ecma International｜README 更新至 2025-05 口径｜https://github.com/tc39/test262 ｜Test262 是 ECMA-262/402/404 的**实现一致性**测试套件，其规模与组织方式是可复用的治理样板｜**"As of May 2025, Test262 consisted of over 50,000 individual test files"**（2017-10 时为 29,272 个）
- 可信度初判：**高（一手官方仓库）**。**`wigolo 不可用，已回退常规检索`**
- 可直接引用的治理机制：
  1. **测试是晋级门票而非事后验证**：TC39 流程规定 Stage 4 入场条件**要求**新特性提案的测试已就绪（原文：「Stage 4 Entrance Criteria requires tests for new feature proposals to advance」）。
  2. **测试可由三方任何一方写**：提案 champion、引擎实现者、或社区成员。→ 降低了「实现者不写测试」的激励问题。
  3. **CI 结果有明确的「不可误读」声明**：仓库专门有一节 *How To Read CI Results*，说明只有标 `REQUIRED` 的测试必须通过，指向具体引擎的失败「几乎总是预期内的失败」，是否回归**只能由人比对预期结果来判定**。→ 这是一条非常重要的治理经验：**自动化的红绿不等于治理**，必须有人工判读层。
  4. 测试文件自带元数据（`features.txt`、`flags`、`includes`、`esid`）和 `excludelist.xml`（排除清单）——即**「已知不合规」被显式建模为数据**，而不是散落在 issue 里。

**S11｜The TC39 Process（官方流程文档）｜TC39｜持续更新｜https://tc39.es/process-document/ ｜给出六阶段（0/1/2/2.7/3/4）的**入场条件清单**，Stage 4 的门槛是「双实现 + 通过 Test262 + 现场经验 + PR + 编辑签字」｜Stage 2.7 是 2023-11 新插入的阶段**
- 可信度初判：**高（一手规范流程）**。**`wigolo 不可用，已回退常规检索`**
- Stage 4 四条入场条件（原文照录）：
  - 「Two compatible implementations which pass the Test262 acceptance tests」
  - 「Significant in-the-field experience with shipping implementations, such as that provided by two independent VMs」
  - 「A pull request has been sent to tc39/ecma262 or tc39/ecma402, as appropriate, with the integrated spec text」
  - 「The relevant editor group has signed off on the pull request」
- Stage 2.7（新增阶段）的设计意图（原文）：**「The solution is complete and no further work is possible without feedback from tests, implementations, or usage.」** 且明确「During Stage 2.7, Test262 tests should be authored and submitted via pull request.」→ **测试被前置到「实现之前」**，这是防漂移的关键一步。
- 关于规格文本的硬约束：「At Stage 2 and later, the semantics, API, and syntax of an addition must be described as **edits to the latest published ECMAScript standard**, using the same language and conventions.」→ **规范是单一活文档（living document），提案是它的 patch**，不存在「另一份设计文档」作为第二真相源。
- 版本节奏：每年 7 月 Ecma GA 批准一版；2 月出 Candidate Draft；3 月会议合入 Stage 4 提案并从 `main` 切版本分支，**此后只接受编辑性修改**。

**S12｜Temporal for Stage 4 提案演讲（含一致性数据视图）｜Philip Chimento（Igalia）｜2026-03｜https://ptomato.name/talks/tc39-2026-03/ ｜一个真实特性走完 Stage 3 的完整证据链，含「实现间差分测试找出 19+ 个 bug」的实践｜「2 implementations at ~100% test conformance」；snapshot testing 发现 **19+ 个实现 bug**，并「identified many cases for more targeted test262 coverage」**
- 可信度初判：中高（一手会议材料，但为提案方自述）。**`wigolo 不可用，已回退常规检索`**
- 可引用数字/机制：
  - 双实现：SpiderMonkey 2025-05 起 unflagged，V8 2026-01 起 unflagged；非浏览器引擎 Boa / Kiesel / Ladybird 也已 unflagged。
  - **「testing each implementation with millions of inputs against snapshots」→ 19+ 实现 bug，并反向补充了 test262 覆盖**。演讲者明确推荐这种 snapshot 差分技术给更小的提案。
  - Stage 3 持续 **5 年**（"during the 5 years of stage 3"）。

### 2.2 WebAssembly：把参考实现写进标准流程

**S13｜WebAssembly W3C Process（phases.md 原文）｜W3C WebAssembly CG/WG｜持续更新｜https://github.com/WebAssembly/meetings/blob/main/process/phases.md ｜六阶段（0–5），**Phase 4 的准入条件里直接写了「参考解释器必须实现该特性并通过测试套件」**｜Phase 4 需 **两个以上 Web VM 实现并通过测试套件 + 至少一个工具链实现 + 规范文本完成 + 参考解释器通过测试套件 + CG 共识**
- 可信度初判：**高（一手流程文档原文）**。**`wigolo 不可用，已回退常规检索`**
- 逐阶段的关键设计（可直接作为治理模板）：
  - **什么算 feature（定义即治理）**：新增 opcode/语法、改二进制格式、改文本格式、**需要新增或修改测试**、**需要扩展或修改参考解释器**。→ 把「测试与参考实现要动」写进了 feature 的定义里。
  - **Phase 2**：「Updates to the actual spec document, test suite, and reference interpreter are **NOT yet required**」，但**测试套件要在 fork 仓库里建起来**，「need not pass the reference interpreter at this point, but should pass on the prototype or some other implementation（这主要是为了验证测试套件本身可用）」→ **先验证测试套件，再验证实现**。
  - **Phase 3** 入场：测试套件已覆盖该特性且能在某个实现上跑通；同期并行：引擎实现、规范英文散文 + 形式化、**fork 里的参考解释器完整实现**、工具链实现。
  - **Phase 4** 入场（原文四条）：两个以上 Web VM 实现并通过测试套件；至少一个工具链实现；规范文档在 fork 里完全更新；**参考解释器在 fork 里完全更新并通过测试套件**；CG 达成共识。
  - **Phase 4 之后即冻结**：「By this point the proposal is basically frozen, since the Community Group is the sole venue where substantial changes are made.」→ **变更场所唯一化**，这是防漂移最有效的一条。
  - 回退机制：「if issues are uncovered or consensus devolves, proposals should **back up** to the appropriate prior step.」

**S14｜WebAssembly/spec 仓库结构（规范 / 参考解释器 / 测试套件 三位一体）｜WebAssembly CG｜持续更新｜https://github.com/WebAssembly/spec ｜一个仓库同时装：SpecTec DSL 写的形式化规范、OCaml 参考解释器、`.wast` 测试套件、CI｜参考解释器自述「written for clarity and simplicity, not speed… a device for nailing down their exact semantics」**
- 可信度初判：高（一手仓库，interpreter/README 原文）。**`wigolo 不可用，已回退常规检索`**
- 可引用要点：
  - 参考解释器（OCaml 4.12+）的三项职能：decode/parse/validate、执行带断言的 `.wast` 脚本、**binary ↔ text 双向转换**、**导出为自包含 JS 测试用例**。
  - `.wast` 文本格式「is generalised to a form of script that can define multiple modules and a batch of invocations, assertions, and conversions」→ **测试脚本是一等公民格式**，不是 pytest 风格的宿主语言代码。
  - 规范本身用 **SpecTec** DSL 写，可生成 HTML/PDF，并驱动参考解释器与测试——即**规范、实现、测试从同一份源派生**。

### 2.3 Go：「冻结存量」的工程化实现最值得抄

**S15｜Go 1 and the Future of Go Programs（兼容性承诺原文）｜golang.org｜2012 发布，持续维护｜https://go.dev/doc/go1compat ｜Go 1 承诺**源码级**兼容：写在 Go 1 规范里的程序在整个规范生命周期内持续编译运行；同时诚实列出 7 类「仍可能坏掉」的情形｜兼容性是 source-level，**不保证二进制兼容**（升级后需重新编译）
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的 7 类例外（这就是一份「漂移豁免清单」的范本）：安全、未指明行为（undefined）、规范错误、bug 修复、结构体字面量（建议用 keyed literal）、方法新增导致的嵌入冲突、dot import、`unsafe`。→ **把「我们会破例」的边界提前写死，比事后解释便宜得多。**

**S16｜Backward Compatibility, Go 1.21, and Go 2（兼容性工程化细节）｜Russ Cox / Go Team｜2023-08-14｜https://go.dev/blog/compat ｜披露 Go 防漂移的三件套：**API 快照文本文件 + 标准测试比对**、**用 Google 内部全部 Go 代码滚动跑测试**、**GODEBUG 版本化行为开关**｜`go/api/go1.21.txt` 逐行列出每个导出 API 及对应 issue 号**
- 可信度初判：**高（一手官方博客，作者为 Go 技术负责人）**。**`wigolo 不可用，已回退常规检索`**
- 可直接引用的机制（**这是与「冻结存量告警、新增即拦」最接近的工业级实现**）：
  1. **API 快照即基线**：「One of our standard tests checks that the actual package APIs match those files. **If we add new API to a package, the test breaks unless we add it to the API files. And if we change or remove API, the test breaks too.**」→ 双向拦截：**加了要显式记账，改了/删了直接红灯**。
  2. **不是抽样，是全量真实代码**：「We test the development version of Go against **all of Google's internal Go code** on a rolling basis. When tests are passing, we install that commit as Google's production Go toolchain.」→ 生态级 differential，且**通过才准上线**（把兼容性变成发布门禁，而不是事后报告）。
  3. **GODEBUG 行为版本化（2023 起正式化）**：任何「符合兼容承诺但仍可能破坏程序」的变更，都要配一个 GODEBUG 开关；**开关至少保留两年（四个 Go 版本）**；每个开关最好配 `runtime/metrics` 计数器 `/godebug/non-default-behavior/<name>:events`；**开关默认值由 `go.mod` 里的 `go` 指令决定**（go 1.20 的模块在 1.21 工具链上仍走旧行为）。→ **这实质上就是「per-module edition」**。
  4. 案例：Go 1.21 的 `panic(nil)` 行为变更，靠 `go.mod` 版本 + `//go:debug panicnil=1` 双保险；SHA1 证书移除因 Kubernetes 反馈而延长了 GODEBUG 保留期。

### 2.4 Rust：`--bless` 就是「快照棘轮」的原生实现

**S17｜Adding new tests（rustc-dev-guide）｜rust-lang｜持续更新｜https://rustc-dev-guide.rust-lang.org/tests/adding.html ｜rustc 的 UI 测试把编译器完整输出存成 `.stderr` 快照，用 `--bless` 生成/更新，并强制人工 review 快照 diff｜「we expect **every PR that fixes a bug in rustc to come accompanied by a regression test**… This test should fail in `main` but pass after the PR」**
- 可信度初判：**高（一手官方开发指南）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的棘轮机制细节（**这是本方向最有价值的单条素材**）：
  - 流程：写 `tests/ui/xxx.rs` → `./x test tests/ui/xxx.rs --bless` 生成 `xxx.stderr` → 在源码里加 `//~^ ERROR ...` 错误标注 → 复跑通过 → **Step 4「Review the output」：必须人眼检查 `.stderr` 快照是否合理**。
  - **归一化**：`$DIR` 抹掉路径差异、`LL` 抹掉行号（"helps avoid small changes in the source from triggering large diffs"）。→ **快照必须归一化才可维护**，这是工程细节但决定成败。
  - **爆炸半径检查**：改一条诊断信息会波及大量其他快照，PR 前必须跑全量 `./x test tests/ui` 并逐个 re-bless。→ 这意味着**「改一条错误信息」的成本被显式定价了**，天然抑制随手改文案。
  - 语义：快照不是「期望正确」，而是「**当前行为的账本**」；`--bless` 是「记账」，diff 是「审计」。

**S18｜Crater（生态级差分回归工具）｜rust-lang｜持续维护｜https://github.com/rust-lang/crater ｜对 crates.io 上每个 crate（外加部分 GitHub 仓库）跑两遍（start 工具链 / end 工具链），「start 过、end 挂」即为 regression｜"It executes malicious code that will destroy what you love"（README 全大写警告，必须在沙箱里跑）**
- 可信度初判：**高（一手官方工具仓库 + Cargo 贡献指南）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的运行模式与治理含义：
  - 触发条件（来自 rustc 开发指南转述）：**PR 对编译器做大改、或可能导致既有代码编译失败时**才跑 Crater，不是每个 PR 都跑（成本极高，「几个小时到几周」）。
  - 模式：`check-only` / `build-and-test` / `rustdoc`；可先跑 top-100 快速验证再全量。
  - 关键设计：**离线、不更新依赖**（既是可复现性也是隔离手段）；Docker 隔离；HTML 报告带日志链接。
  - 与 `--bless` 的分工：`--bless` 管**编译器自身的可观测输出**；Crater 管**生态代码的可编译性**。两者合起来才是完整棘轮。
  - 相关兄弟机制：`cargotest`（CI 常驻，跑 stylo / ripgrep / tokei 等少量项目）+ 大型项目构建任务（Fuchsia、Rust for Linux）。

**S19｜What are Editions?（Rust Edition Guide）+ Rust 2024 Edition CFP｜rust-lang｜Edition Guide 持续更新 / CFP 2023-12-15｜https://doc.rust-lang.org/edition-guide/editions/ ｜Edition 是「以向后兼容的方式引入不兼容变更」的机制：**opt-in、按 crate 选择、每 3 年一次、不分裂生态**｜2015 / 2018 / 2021 / 2024 四个 Edition**
- 可信度初判：**高（一手官方文档 + 官方博客）**。**`wigolo 不可用，已回退常规检索`**
- 可引用原句：
  - 「Editions are **opt-in**, and so existing crates do not see these changes until they explicitly migrate over to the new edition.」
  - 「**Editions do not split the ecosystem**」：不同 Edition 的 crate 必须无缝互操作，因此 Edition 内的变更「tend to be **skin deep**」——所有代码最终编译到同一内部表示。
  - 「a new Edition of Rust is only released **once every three years**」（控制 churn）。
  - 迁移工具化：`cargo fix` 自动改，2018 迁移把 `async` 改成 `r#async`。
  - 真实案例：`[foo].into_iter()` 语义在 2021 Edition 才被修正——**旧 Edition 永久保留旧行为**，这就是「冻结存量」。

### 2.5 CPython：稳定 ABI 的教训（冻结契约比写契约更贵）

**S20｜PEP 652 – Maintaining the Stable ABI｜ Petr Viktorin 等｜2019｜https://peps.python.org/pep-0652/ ｜PEP 652 对 PEP 384（2010 定义稳定 ABI）的复盘，直言其历史问题：定义不清、**「直到最近，稳定 ABI 完全没有被测试过。它很容易被破坏」**、无法废弃、有缺漏｜「It was, until recently, **completely untested**. It could easily be broken.」
- 可信度初判：**高（一手 PEP，但注意该文已被官方文档取代、标记为 historical）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的机制与教训：
  - 原设计缺陷：PEP 384 采用 opt-out（未标记即属于稳定 ABI），而 Windows 实际是白名单（opt-in）；`#define Py_LIMITED_API` 没有流程保证其保持最新；**没有更新文档的流程**。
  - 破坏方式极其隐蔽：「changing a function into a macro can break the stable ABI, because the function symbol is removed」。
  - 修复方案：稳定 ABI 变成**人工维护的「清单」文件**（manifest），并从清单自动生成文档 / DLL 内容 / 未来自动化测试。
  - 语义边界（易被误读）：「The stable ABI does not define a complete binary interface: layout of structures in memory or function calling conventions… are determined by the platform, compiler, and its settings.」；且 **「The stable ABI is generally not backwards compatible」**（3.10 编的不保证能在 3.9 跑，只保证向上）。

**S21｜C API and ABI Stability（官方用户文档）｜CPython docs（dev）｜持续更新｜https://docs.python.org/3/c-api/stable.html ｜把 C API 分成四档稳定性并明确命名约定：私有 `_Py_`（随时改）、`PyUnstable`（minor 版本可无弃用期改）、Limited API（`Py_LIMITED_API` 下暴露的子集）、稳定 ABI（abi3 自 3.2；abi3t 自 3.15 用于 free-threaded 构建）｜abi3 = Python 3.2 引入；abi3t = Python 3.15 引入**
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**分层稳定性 + 前缀命名**是低成本、高可执行性的方案——「哪一档」由符号名本身编码，机器可检查；且文档明确「CPython 的 ABI 可跨 micro 版本上下兼容（同平台同编译方式），但 3.9.x 与 3.11.x 需分别编译」。

### 2.6 Zig：明确「没有规范」的立场，以及它现在的补救方式

**S22｜ziglang/zig-spec：Zig 规范化的三层结构｜Zig Software Foundation｜2026 年现状｜https://github.com/ziglang/zig-spec ｜Zig 官方把「规范」拆成三层：Language Reference（明说**不足以用来实现编译器**、且**不在规范化工作范围内**）、Informal Specification（**整体非规范性**，受众是贡献者）、Mechanized Specification（**"only just getting started and organized"**）｜Zig 自 2015 年起开发，到 2026 年仍无规范性 spec，且无 1.0**
- 可信度初判：**中高（一手仓库原文，但通过镜像站点读取；建议报告定稿前再核一次原仓库）**。**`wigolo 不可用，已回退常规检索`**
- 可直接引用的原文（极重要，因为它把「没有 spec」制度化地讲清楚了）：
  - Language Reference：「It should explain all the features of the language… However it is not a tutorial and there is no narrative. **It is also insufficient for implementing a compiler. This document is outside the scope of the specification efforts of this project.**」
  - Informal Specification：「**The entire document is non-normative.** It is meant to communicate intent. **The intended audience is not Zig users, but Zig project contributors.**」并承认会包含矛盾：「Such contradictions help to flesh out how we want the Zig Programming Language to work.」
  - Mechanized Specification：引用 CompCert（Rocq）与 WebAssembly（SpecTec）为范例，但直言「Efforts to produce a mechanized specification of Zig are only just getting started and organized.」
- **反面印证**：Zig 社区讨论里常见「现在没有官方语言规范，所以新编译器可能与官方编译器行为不一致」的说法；官方 FAQ 里甚至有一条「What will make it into the final language specification? **It isn't decided yet and it doesn't really matter.**」（语境是 `zig fmt` 的空格/制表符选择）。

### 2.7 Swift / Perl 6：两种「规范的替代物」

**S23｜swiftlang/swift-evolution（提案仓库）｜Apple / Swift 社区｜持续更新｜https://github.com/swiftlang/swift-evolution ｜Swift 用逐条编号的 SE-xxxx 提案 + 论坛 review 作为语言变更与「事实上的规范」载体，每条提案绑定一个目标 Swift 版本与 release process｜仓库按 Swift 6.0→6.5 逐版本归档提案
- 可信度初判：中高（一手仓库，但仓库 README 本身不描述 review 流程细节）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**提案编号即变更台账**——每个语义变更有一个永久 ID，可被 commit / 测试 / 文档反向引用。这比「一份会漂移的 spec」更抗漂移，但代价是**没有单一可通读的规范**。

**S24｜Swift 五年，ABI 终于稳定了（转述）＋ Swift ABI Stability 解析｜新浪科技 / dev-paw｜2019 / 2026｜https://k.sina.com.cn/article_1798777247_6b37299f0190155sf.html ；https://www.dev-paw.com/zh-hans/swift-abi-stability-app-size ｜Swift 1.0（2014-09）到 ABI 稳定（Swift 5，2019-03）用了 **5 年**；模块稳定性到 Swift 5.1 才补上（`.swiftinterface`）｜「如果当时冻结，今天的 Swift 就会被困在早期设计的牢笼中」
- 可信度初判：**中（二手转述，原始来源应为 swift.org 博客 "Swift 5 Released"，建议定稿前替换为一手）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**ABI/规范冻结的成本是「永久承担当时的设计错误」**，且冻结后仍需 `@frozen` / resilient type 这类逃生舱；C++ 是「ABI 惯性否决改进」的长期负面参照。

**S25｜Perl 6 First Official Release（含 15 年迟到的归因）｜Nikos Vaggalis / I Programmer｜2015-12｜https://www.i-programmer.info/news/99/9294.html ｜Perl 6 于 2000 年立项、2015-12-24 发布 1.0；迟到主因是**特性超前（gradual typing、mutable grammars）+ VM 反复迁移（Parrot → JVM → MoarVM 并行）**｜15 年**
- 可信度初判：中高（技术媒体，含对 Rakudo 负责人 Jonathan Worthington 的直接访谈引述）。**`wigolo 不可用，已回退常规检索`**
- **本方向最反直觉的一条**：Perl 6 的「语言」被定义为**一份测试套件（roast）**，任何实现通过该套件即实现该语言。原文（社区长文转述，可与 roast 仓库交叉验证）：「Perl 6 被定义为一组测试用例，任何特定的编译器都必须通过这些测试用例。测试套件详见 https://github.com/perl6/roast/」。→ 规范、实现、测试三者的**顺序可以反过来**：测试先行，规范后置甚至隐含。

---

## 3. 2023–2026 新语言从 0 到 1 的真实样本

### 3.1 一张最实用的时间表

**S26｜A decade of developing a programming language 中的「起步年 → 1.0 年」对照表｜Yorick Peterse｜2023-11-14｜https://yorickpeterse.com/articles/a-decade-of-developing-a-programming-language/ ｜作者手工整理了 11 门语言的「立项年 / 首个稳定版年」｜Python 1989→1994；Ruby 1993→1996；Scala 2001→2004；**Rust 2006→2015**；Go 2007→2012；Elixir 2011→2014；**Crystal 2011→2021**；**Vale 2012→（无）**；**Inko 2013→（无）**；**Gleam 2016→（无，作者写作时）**；**V 2019→（无）**
- 可信度初判：**高（一手整理，可逐项交叉验证；Gleam 一项已过期，见 S27）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（原文）：「most languages will need at least **5-10 years** of development before reaching their first stable release, followed by another **5 years or so** before it starts to take off」；「if you want your language to succeed, be prepared for it to take at least **10-15 years**」。
- 追加观察（原文）：Ruby 1.0 在 1996，但直到 2005 年 Rails 才流行；Scala 1.0 在 2004，广泛采用在 2010–2015 之间。→ **「1.0 → 采用」还有第二个 5 年**，这对「基于两仓自制语言」的预期管理极重要。

### 3.2 逐项目档案

**S27｜Gleam（Wikipedia 条目，含首版与 1.0 日期）｜Wikipedia｜条目更新至 2026｜https://en.wikipedia.org/wiki/Gleam_(programming_language) ｜Gleam 2016-06-13 首次出现，2019-04-15 发布首个编号版本，**2024-03-04 发布 1.0**，实现语言为 **Rust**，编译目标是 Erlang/JS 源码｜首次出现→1.0 = **7 年 9 个月**；2019 首个版本→1.0 = **4 年 11 个月****
- 可信度初判：中高（条目含具体日期，与 gleam.run 官方公告可交叉验证）。**`wigolo 不可用，已回退常规检索`**
- 可引用数字：
  - 2016 首版「几乎没什么功能：没类型系统、没有设计方向」，作者自评「本质上是一个很差劲的 Erlang 封装层」；**2018-02 重启**；2019-04 发布 0.1（"终于能写点真正能跑的小程序了"）；再半年语法基本定型。
  - 2025 年 Stack Overflow 开发者调查：Gleam 首次入榜即成为**第 2 名「最受敬仰」语言（70% 使用者愿意继续用）**，但只有 **1.1%** 的受访者过去一年用它做过「大量开发工作」。
  - 团队规模：核心是 **Louis Pilfold 一人 + 社区**（2024 开发者调查收到 841 份回答）。
  - 关键决策：**不自举、不写后端**——编译器用 Rust 写，直接编译到 Erlang 源码 / JS 源码，复用 BEAM 与 JS 运行时。→ **「寄生在成熟运行时上」是从 0 到 1 最快的路径。**

**S28｜Roc FAQ + Rust→Zig 重写复盘｜roc-lang.org / Richard Feldman｜2026-07｜https://www.roc-lang.org/faq.html ；https://rtfeldman.com/rust-to-zig ｜Roc 首个 commit 到 0.1 用了 **6 年**（2026-03-31 发 0.1），编译器全程 **不自举**、用 Zig 写、LLVM 后端｜0.1 之前 alpha2/alpha3/alpha4 每个都是 breaking change**
- 可信度初判：高（一手 FAQ + 一手复盘）。**`wigolo 不可用，已回退常规检索`**
- 可引用数字：编译器 **464K 行 Zig**（重写后）；`roc build --opt=size` 编出的 Rocci Bird 游戏 wasm 仅 **31KB**（游戏代码 <1000 行 Roc）；官网在线编译器是 **2.5MB** wasm；**零堆分配**的路由 match、**零解析反序列化**（全部用 32 位索引代替指针，反序列化≈memcpy 速度）。
- 生产状态（作者原话级转述）：「There actually are people using Roc in production right now — a very, very small group — but we've actively tried to discourage that.」→ **0.1 不等于可用，作者主动劝退**。

**S29｜Mojo（Wikipedia 条目）｜Wikipedia｜条目更新至 2026｜https://en.wikipedia.org/wiki/Mojo_(programming_language) ｜2022-09 Modular 内部首发，2023-05 公开（仅浏览器 Jupyter），2023-09 才有 Linux 本地版；基于 **MLIR**；自称 Python 超集但**目前只支持 Python 语法子集**，尚未做到源码级兼容｜内部首发（2022-09）→ 2026 年才有 1.0.0b1**
- 可信度初判：中（百科，但与 modular.com 官方文档可交叉验证）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「Python 超集」是生态冷启动的杠杆，也是最贵的债**——四年过去仍未达成源码级兼容；且 Mojo 引入了 Rust 式借用检查器与 `fn`/`struct` 关键字，语言表面积远超 Python。**这条路对个人/小团队不可复制**（Modular 有 Chris Lattner + 融资 + LLVM/MLIR 原创团队）。

**S30｜Hylo（原 Val）仓库 README｜hylo-lang｜2024-01 改名，仓库持续更新｜https://github.com/hylo-lang/hylo ｜Hylo 编译器**用 Swift 写**、以 Swift Package 分发、依赖 LLVM 20；且**已经历一次编译器重写**：老仓库 README 明说「most current development is directed toward the separate `hylo-new` repository」｜研究阶段，**无生产部署**；标准库「a few thousand lines」
- 可信度初判：中高（一手 README；LOC 数字为二手估算，见存疑清单）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：
  - 起源：2022-10 以 WG21 提案 **P2676R0** 形式提出，2024-01 从 Val 改名 Hylo。
  - **重写信号**：老仓库被标记为「former implementation」，新贡献者被引导去 `hylo-new`。→ 与 S07（Roc）、S09（Inko）、Zig（stage1→stage2→自举）一致：**编译器重写几乎是必经事件，不是例外**。
  - 有正式的 `specification/spec.md`（与 Zig 形成对照）。

**S31｜Inko 现状档案｜GitHub inko-lang/inko + 第三方语言知识库｜2026｜https://github.com/inko-lang/inko ｜2013 年起意、2015 首批 Rust 代码、2021 作者离职全职、2026 年仍是 **0.21.x**（pre-1.0）｜**13 年仍在 1.0 之前**；GitHub stars ~1,300
- 可信度初判：中高（仓库一手；stars/版本号为第三方快照）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**从解释器/VM 转向 LLVM 原生代码 + 静态类型**（一次大方向掉头）；0.20（2026-04）宣称堆分配减少约 50%；治理是 BDFL + 赞助/自筹。→ 单人 + 赞助的模式能长期存活，但**迭代速度决定它停在 0.x**。

**S32｜Zig 的 1.0 之谜（多篇转述汇总）｜腾讯云社区 / Tony Bai / chenxutan｜2026｜https://tonybai.com/2026/06/12/zig-father-refuses-funding-bans-ai-why-no-1-0-in-a-decade ｜Andrew Kelley 2015 年起做 Zig，2018 全职；到 2026 年**仍无 1.0**，且明确把「向后兼容」列为非目标｜**11 年无 1.0**；非营利（ZSF）、拒上亿美元投资、拿 67 万美元基金
- 可信度初判：**中（全部为二手技术媒体/博客，需以 ziglang.org 官方博客与 release notes 复核）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（需谨慎，仅作「案例叙事」用）：
  - 1.0 被定义为「一个承诺：未来的变更不会破坏你现有代码」，Kelley 认为早冻结会把语言困在早期设计里。
  - 现实证据：Zig 至今**每次 minor 版本都有 breaking change**（`zig fmt`、async I/O、`usingnamespace` 移除等都是大改），且 Zig 编译器本身经历 C++ stage1 → 自举 stage2 → 多后端的大迁移。
  - 生产使用反例：Ghostty、TigerBeetle、Bun（Bun 后迁往 Rust）、Uber 用于交叉编译——**「没有 1.0」并不阻止被生产采用，但阻止生态稳定**。

---

## 4. 嵌入式 DSL / 宿主语言内的语言实现

### 4.1 Python 侧：Lark 是「最小可行小语言」的最短路径

**S33｜Lark 官方文档｜Lark 项目｜持续更新｜https://lark-parser.readthedocs.io/ ｜「Lark can parse any context-free grammar」，提供 EBNF 语法语言 + 三种解析算法 + **从语法自动推导树结构**｜三种算法：Earley、LALR(1)、CYK**
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（对「最小可行技术栈」直接有用）：
  - 免手写 AST：**「Automatic tree construction, inferred from your grammar」**→ 这是把「定义 AST 节点类 + 手写 visitor」这一大块工作量省掉的关键。
  - **三种算法可按需切换**：Earley（任意 CFG，含歧义，慢）→ LALR(1)（快，需无冲突）→ CYK。**先用 Earley 把语言跑对，再切 LALR 提速**，是一条可执行的演进路径。
  - 自带 fast unicode lexer + 自动行号——错误定位所需的元数据默认就有。

### 4.2 通用解析基础设施：tree-sitter 定义了「编辑器级解析」的标准

**S34｜Tree-sitter 官方文档｜Tree-sitter 项目（originally by Max Brunsfeld @ GitHub）｜首次发布 2018，文档持续更新｜https://tree-sitter.github.io/tree-sitter ｜四条设计目标：General（任意语言，GLR）/ Fast（每次击键都能重解析，增量）/ **Robust（语法错误时仍给出有用结果）** / Dependency-free（纯 C11 运行时可嵌入任何宿主）｜上游官方维护 **28 个** parser（Agda/Bash/C/C++/C#/CSS/ERB/Go/Haskell/HTML/Java/JS/JSDoc/JSON/Julia/OCaml/PHP/Python/Regex/Ruby/Rust/Scala/TypeScript/Verilog…），社区维护 100+ |
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：
  - **「Robust」是它相对编译器前端的本质差异**：错误被局部化为 `ERROR` / `MISSING` 节点，树的其余部分照常可用。→ 对 LSP/编辑器场景，**「永远返回一棵树」比「报错退出」更有价值**。
  - 增量解析与错误恢复共用同一套机制：编辑标记 dirty 区域 → 复用 clean 子树重解析 → `ts_tree_get_changed_ranges` 告诉编辑器哪些字节变了。
  - grammar.js 是**真程序**（可循环/辅助函数生成），precedence/associativity 是一等公民 → 大语法可维护。
  - 外部 scanner 处理缩进/heredoc/配平括号等 CFG 表达不了的部分。

### 4.3 Rust 侧：做小语言的最小 crate 组合

**S35｜loxcraft 的参考书目（一份行内人的「最小技术栈」清单）｜Ajeet D'Souza｜2026｜https://github.com/ajeetdsouza/loxcraft ｜作者列出实际用到的 Rust 生态组合：**logos**（词法）、**LALRPOP / chumsky**（语法）、**rowan**（语法树，rust-analyzer 同款）、rust-gc（GC）、tree-sitter-lox（编辑器高亮）、tower-lsp（LSP）｜"To start off, I'd suggest logos for lexing, LALRPOP / chumsky for parsing, and rust-gc for garbage collection"**
- 可信度初判：中高（一手项目作者经验，非权威评测）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（**这就是「可用的小语言」的最小技术栈答案**）：
  - **词法**：logos（derive 宏，零分配 DFA）或手写。
  - **语法**：chumsky（parser combinator，错误信息好、可增量）或 LALRPOP（LR，性能好）；**rowan 提供 lossless CST**（rust-analyzer / IntelliJ 系的做法），是「同一棵树同时服务编译器与 IDE」的关键。
  - **同时作者指出**：`Writing an Interpreter in Go / Writing a Compiler in Go`（Thorsten Ball）借宿主 GC 省掉自写 GC，但**这也意味着难以移植到非 GC 语言**——这是选书/选路径时容易忽略的耦合。
  - 反面参照：loxcraft 自己的 benchmark 显示 Rust 字节码 VM 与 clox 性能同量级（S02），**说明「用现代语言重写」不会自动带来性能**，收益主要在工程性（内存安全、工具链、生态）。

### 4.4 解析器生成 vs 手写：一个被低估的成本项

**S36｜cproc（基于 QBE 的自举 C11 编译器）｜Michael Forney｜2022 起｜https://sr.ht/~mcf/cproc/ （经 S04 幻灯片引用）｜一个完整的 C11 编译器前端 + QBE 后端，总共 **8,000 行 C**，能自举并构建 GCC 4.7、binutils、util-linux、BearSSL、git、u-Boot｜8,000 行**
- 可信度初判：中高（一手项目 + FOSDEM 演讲引用）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「一门足够复杂的语言（C11）的前端」在 8k 行量级是可完成的**（不含优化与多目标后端）。这是给「自制语言」最重要的规模校准：**前端不是瓶颈，后端与生态是**。

---

## 5. 工具链最小集

### 5.1 LSP：一次实现，所有编辑器

**S37｜pygls 官方文档｜pygls 项目｜持续更新｜https://pygls.readthedocs.io/ ｜「a generic implementation of the Language Server Protocol written in Python. It allows you to write your own language server in **just a few lines of code**」｜一个 `LanguageServer` 实例 + 一个 `@server.feature(...)` 装饰器即可起服务；支持 STDIO / TCP / WebSocket**
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：
  - **文档同步是免费的**：`textDocument/didOpen|didChange|didClose` 由框架自动维护内存中的 workspace（支持 **full 与 incremental** 两种变更），语言方只需实现「解析 + 语义 + 返回结果」。
  - 生态对等物：Rust 的 **tower-lsp**（同作者团队，异步）、`lsp-types`（协议类型）。三者共同点：**协议由 Microsoft 维护，实现方只写 server 逻辑**。
  - 治理含义：**LSP 让「工具链」变成可增量补齐的能力集**——先做 diagnostics（`publishDiagnostics`），再做 completion / hover / definition / rename，每一档都能独立交付。

### 5.2 DAP：调试能力可以「租」而不是「造」

**S38｜Debug Adapter Protocol Overview｜Microsoft（VS Code 团队）｜持续更新｜https://microsoft.github.io/debug-adapter-protocol/overview ｜DAP 把「开发工具 ↔ 调试器」标准化为一套线协议，中间件叫 Debug Adapter，可用**任意语言**实现｜「standardize an abstract protocol for how a development tool communicates with concrete debuggers」；「debug adapters can be developed with minimal effort」
- 可信度初判：**高（一手官方规范站点）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的工程细节（对「最小工具链」极实用）：
  - **能力协商无版本号**：`initialize` 交换 capabilities，新特性靠新增 `supports*` 标志，缺省即不支持 → **完全向后兼容，可渐进实现**。
  - **最小可用集极小**：即使单线程，也**必须**实现 `threads` 请求并返回一个 dummy 线程；然后 `setBreakpoints` + `stackTrace` + `scopes` + `variables` 就能拿到断点、调用栈、变量树。
  - 对象引用语义：整数引用范围 (0, 2³¹)，**只在当前挂起状态有效**，继续执行即失效 → 实现方不需要长期持有对象图。
  - 传输：类 HTTP 头 + `Content-Length` + UTF-8 JSON，走 stdin/stdout。
  - **成本对比**：不做 DAP 要自己实现断点面板、悬停求值、变量树、watch、多线程视图、REPL、log point 等一整套 UI；做 DAP 只需把调试器 API 映射成「高层字符串」。

### 5.3 错误信息质量：研究结论是**混合的**，这本身很重要

**S39｜Enhancing syntax error messages appears ineffectual（ITiCSE '14）｜Paul Denny, Andrew Luxton-Reilly, Dave Carpenter｜2014-06-21｜https://doi.org/10.1145/2591708.2591748 ｜受控实验发现「增强版错误信息（含具体示例）」**没有显著效果**｜结论句 "we find **no significant effect**"**
- 可信度初判：**高（同行评审会议论文）**。**`wigolo 不可用，已回退常规检索`**

**S40｜An Effective Approach to Enhancing Compiler Error Messages（SIGCSE '16）｜Brett A. Becker 等｜2016｜https://doi.org/10.1145/2839509.2844584 ｜同一问题、相反结论：增强错误信息**显著降低**总体错误数与每生错误数，并识别出 8 条受益最明显的 Java 错误信息｜"we identify **eight** compiler error messages for which enhancement has a statistically significant effect"**
- 可信度初判：**高（同行评审会议论文）**。**`wigolo 不可用，已回退常规检索`**

**S41｜Effective Compiler Error Message Enhancement for Novice Programming Students（大规模对照研究）｜Brett A. Becker 等｜2016-05｜https://arc.cct.ie/cgi/viewcontent.cgi?article=1000&context=fac_research ｜**约 200 名学生、近 50,000 个错误**的对照/干预实验，结论支持增强有效，且重复错误指标下降｜~200 学生 / ~50,000 errors
- 可信度初判：高（一手论文 PDF，含方法学与样本量）。**`wigolo 不可用，已回退常规检索`**
- 关键方法学批评（对报告很有用）：该文明确指出 S39 是当时唯一一个用对照/干预方法研究 ECEM 的工作，而两者结论相反——**说明「错误信息有用」这件事在实证上并不稳固**，至少取决于「增强什么」与「怎么测」。

**S42｜Learning From Errors: Exploring the Effectiveness of Enhanced Error Messages（Python 场景）｜PMC / Frontiers in Psychology｜2021｜https://pmc.ncbi.nlm.nih.gov/articles/PMC8669433/ ｜对文献的综述把结论定为「**still inconclusive**」：Denny 2014 无显著、Becker 2016 显著、Pettit 2017 无显著、Qian & Lehman 2019 显著｜"its effectiveness is still inconclusive"
- 可信度初判：**高（同行评审，且是文献综述性表述）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（**建议报告就按这个写，不要单方面宣称「错误信息决定采用率」**）：错误信息增强的效果在不同研究间不一致；确定成立的弱结论是——**错误信息是新手唯一的反馈来源**，质量差会「pose a barrier to progress」「a source of discouragement」，但「增强到什么程度才显著改善结果」尚无共识。

### 5.4 Formatter 与 CST/AST 的顶层设计

**S43｜Tree-sitter 的 lossless CST + rust-analyzer 的 rowan 实践（合并引用）｜见 S34 / S35｜2026｜https://tree-sitter.github.io/tree-sitter ｜格式化器必须建立在 **CST（保留全部 trivia：空白、注释、括号）** 之上，而不是 AST；tree-sitter 明确「lossless & position-exact: padding/size cover every byte; every node maps to an exact byte range and (row, column) point」｜每字节都有归属，每个节点都有精确 byte range 与 (row, col)
- 可信度初判：中高（一手文档 + 生态惯例；未找到单一「CST vs AST for formatters」权威论文）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「同一棵树服务编译器与 IDE/格式化器」是主流做法**（rowan / tree-sitter / Roslyn 系都是 lossless）。代价是树更大、遍历更慢；收益是**不需要第二套 parser**。→ 对「自制语言 + 已有治理体系」这个场景，**从一开始就做 lossless CST 是省钱的**。

### 5.5 包管理 / 模块解析

**S44｜Roc FAQ（平台/应用拆分）+ Gleam（Hex）｜见 S27/S28｜2026｜https://www.roc-lang.org/faq.html ｜两种模块化范式对照：Roc 用「platform（宿主，非 Roc 写）↔ application（纯 Roc）」二分，**一个 application 只能有一个 platform、platform 不可组合**；Gleam 直接复用 Hex 包管理器与 OTP｜Roc：`roc_app_main` 由宿主 C 代码调用；Gleam：Hex + OTP supervisor tree
- 可信度初判：高（一手 FAQ）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「不自建包管理器」是冷启动期的合理偷懒**（Gleam 用 Hex、Mojo 用 Python 生态、早期 TypeScript 用 npm）。Roc 的 platform 模型则说明：**一旦你允许「宿主语言写 host」，就必须定义清楚 host ↔ 语言的 FFI 边界，且这个边界会限制组合性**（FAQ 直接回答「一个 application 能不能有多个 platform？不能。platform 能不能组合？不能。」）。

---

## 6. 多重实现 / 多重后端的一致性验证

### 6.1 Wasm 模式：参考解释器 = 差分 Oracle

**S45｜Wasmtime 的 `wasm-spec-interpreter`：把 OCaml 参考解释器编译成静态库，用 ocaml-interop 桥进 Rust，作为差分 fuzz 的第二个引擎｜Bytecode Alliance / Wasmtime｜2026｜https://docs.rs/wasmtime（crate `wasm-spec-interpreter`，经技术博客转述）｜Wasmtime 的 fuzz 基础设施把**官方 OCaml 参考解释器**当作「另一台引擎」，同一模块两边跑，结果不一致即疑似 bug｜Rust↔OCaml FFI，`build-libinterpret` feature，`FFI_LIB_DIR`
- 可信度初判：**中（一手 crate 存在且被广泛使用，但本条细节经二手技术博客转述，建议以 docs.rs / 仓库源码复核）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（**这是「多重实现一致性」的最强工程样板**）：**把参考实现接进 CI/fuzz，让「规范」有可执行的第二个声音**。不需要等第三方实现出现——**自己的第二个实现（或官方参考解释器）就够做差分**。

**S46｜Wasmtime 提案 Tier 1 门槛中的 Tests 列定义｜Bytecode Alliance｜2026｜https://bytecodealliance.github.io/wasmtime/stability-wasm-proposals.html ｜「Tests」不是「有测试」，而是「**所有官方 spec tests 必须通过，且至少在全部 Tier 1 平台的 Cranelift 后端通过**」｜Tier 1 = 17 个提案，其中 16 个 Phase 4 全绿
- 可信度初判：高（一手）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「通过官方套件」必须绑定到「具体平台 × 具体后端」矩阵**，否则会变成一句空话（同一后端在 x86_64 过、在 aarch64 挂，是很常见的真实状态）。

### 6.2 差分测试的实证产出（有 bug 计数）

**S47｜Automated Conformance Testing for JavaScript Engines via Deep Compiler Fuzzing（Comfort，PLDI 2021）｜Guixin Ye, Zhangyong Tang, Shin Hwei Tan 等｜2021｜https://arxiv.org/pdf/2104.07460 ｜用 GPT-2 生成合法 JS 程序 + 差分测试，对 10 个主流引擎做一致性检测｜**10 个引擎，158 个引擎特定 bug，129 个被确认，115 个被修复；21 个生成用例被并入 Test262**
- 可信度初判：**高（顶会论文 + 可核对的数字）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**21 个 fuzz 出来的用例被吸收进官方一致性套件**——这是「差分测试反哺规范」的实证闭环。引擎覆盖：JSC、V8、ChakraCore、SpiderMonkey、Hermes、QuickJS、Rhino、Nashorn、JerryScript、GraalJS。

**S48｜Exposing Bugs in JavaScript Engines through Test Transplantation and Differential Testing（Software Quality Journal / arXiv 2012.03759）｜Bruno / 巴西与 UFPE 团队等｜2020–2021｜https://arxiv.org/abs/2012.03759 ｜两种技术的定量对照：**测试移植**（把 A 引擎的回归测试搬到 B 引擎跑）vs **差分测试**（fuzz 输入 + 跨引擎 oracle）｜移植报 **35 个 bug（23 确认 / 19 修复）**；差分报 **24 个（17 确认 / 10 修复）**；合计 59 报、39 确认、29 修复
- 可信度初判：**高（同行评审期刊）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（非常重要的一条治理洞察）：
  - **「测试移植」比「差分测试」产出更多且更可靠的 bug**——因为预期结果直接来自另一个引擎的回归测试，误报率低。
  - 跨引擎差分「has not been widely popularized because the reported differences are more unlikely to be false alarms」是反过来的：**假阳性高，必须人工判读**。
  - **同引擎多配置差分是性价比最高的**：Mozilla 自 **2002 年**起就在同一 build 上开/关 JIT 跑同一批 JS（jsfunfuzz 的 `compare_jit`），**累计发现 270+ 个 bug，含安全漏洞**。→ **「interpreter vs JIT」「debug vs release」这种自比对，不需要第二个实现就能做差分。**

**S49｜Fuzzing JavaScript JIT compilers with a high-quality differential test oracle（AccuOracle，Computers & Security 2025）｜期刊论文｜2025｜https://www.sciencedirect.com/science/article/pii/S0167404825003499 ｜指出差分 oracle 的两大工程障碍：**假阳性高**（FuzzJIT 的崩溃报告 **>90% 是假阳性**）与**效率低**（JIT-Picker 需跑两遍）｜8 个新 bug，2 个 CVE，5 个被 Mozilla 确认修复
- 可信度初判：**高（同行评审期刊）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「差分测试」的敌人不是找不出差异，而是差异里 90% 是噪声**（解释器执行本身的非确定性、环境差异）。必须设计**分层过滤**（去动态性 → 环境隔离 → 预检 → 差分仲裁）。→ 对「baseline 棘轮」的直接启示：**棘轮必须配噪声过滤，否则会被假阳性淹掉而被人关掉。**

### 6.3 「baseline 棘轮」的先例清单（工程化程度排序）

| 机制 | 项目 | 存量处理 | 新增处理 | 人工审计点 |
|---|---|---|---|---|
| `--bless` + `.stderr` 快照 | rustc（S17） | 快照即基线，改了就要 re-bless | 新测试必须 `--bless` 产出快照并进 PR diff | **re-bless 的 diff 必须人看** |
| `go/api/go1.NN.txt` | Go（S16） | 每版本累计的导出 API 文本账本 | 加 API 不记账 → 测试红；改/删 API → 测试红 | 记账时的 issue 号 |
| Crater | rust-lang（S18） | 全生态 crates.io 双跑对比 | 「start 过 / end 挂」= regression | **报告需人工 triage** |
| spec tests + reference interpreter | WebAssembly（S13/S14） | `.wast` 套件 + OCaml 参考解释器 | Phase 3 起测试必须存在且可跑 | Phase 推进需 CG 投票 |
| Test262 `REQUIRED` | TC39（S10） | 只跑标 REQUIRED 的子集 | Stage 2.7 起必须提交测试 PR | **CI 结果必须人工判读** |
| `roast` 测试套件 | Perl 6（S25） | 语言的定义就是这套测试 | 通过即合规 | — |
| GODEBUG + `go.mod` 版本 | Go（S16） | 旧行为按 go.mod 版本保留 | 新行为需新开关 + metrics 计数 | 开关保留期 ≥2 年 |

**结论性观察（可直接写进报告）**：**没有任何一个工业级项目用「警告但不拦」的方式管理漂移**。所有样本的形态都是「**基线快照 + 差异可见 + 人工签字**」，且三条腿缺一不可：
1. **基线必须持久化为文件/数据**（不是存在人脑或 CI 历史里）；
2. **差异必须可见且归一化**（`$DIR`/`LL` 这类噪声必须先抹掉，否则看不见真差异）；
3. **升级基线必须是一次显式的、被 review 的动作**（`--bless` / 改 `go1.NN.txt` / 改 `wast`），而不是「顺手就改了」。

---

## 7. 反面教训

**S50｜Inko 十年复盘（本方向最系统的一手材料）｜Yorick Peterse｜2023-11-14｜https://yorickpeterse.com/articles/a-decade-of-developing-a-programming-language/ ｜十条教训，其中至少 5 条对应「失败模式」｜见下**
- 可信度初判：**高（一手）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的失败模式（每条的原文要点）：
  1. **渐进类型是错误的起点**：「worst of both dynamic and static typing」；动态类型还**抑制编译期内联**；他最终整体转向静态类型——**这是一次全语言的返工**。
  2. **过早自举**：双编译器（bootstrap + self-hosted）导致维护与构建复杂度翻倍，最终放弃。
  3. **过早自写 codegen / linker / libc**：「for every such component you add on top, it will take several more years before the stack as a whole becomes useful」，且「highly unlikely to outperform the established alternatives」。
  4. **语法 bikeshedding**：单列为一条教训。
  5. **跨平台是隐性大坑**（单列一节）。
  6. **过早优化性能**：「Don't prioritize performance over functionality」。
  7. **「编译器书不值得买」**（原文标题，指编译原理书对「做语言」帮助有限，工程问题在别处）。
  8. **生态增长很难**：「Growing a language is hard」——这是独立于技术之外的第二条曲线。

**S51｜Perl 6 / Raku：15 年、三次 VM 迁移、多实现并存｜Nikos Vaggalis / I Programmer｜2015-12｜https://www.i-programmer.info/news/99/9294.html ｜典型「scope creep + 后端反复重选」案例：Parrot VM → JVM → MoarVM 三线并行，加上 gradual typing 与 mutable grammars 这类超前特性｜2000 立项 → 2015-12-24 发布 1.0
- 可信度初判：中高（含对 Rakudo 负责人 Jonathan Worthington 的直接访谈引述）。**`wigolo 不可用，已回退常规检索`**
- 可引用原句（Worthington 谈为何要造第三个 VM）：**「10 years of development led by different architects at different periods of time… led to a fair amount of baggage」**→ **「不同时期的架构师各自带来好想法」本身就是债务来源**，这对「治理/文档枢纽仓 + 语言」这种多贡献者结构是直接警示。
- 多实现代价：Pugs、Niecza（.NET）、Rakudo（JVM/MoarVM）、Perlito（转译到 JS）——**多实现是「验证规范」的手段，但每个实现都是长期负债**。

**S52｜Roc：lambda set specialization 架构缺陷导致 487 天重写｜Richard Feldman｜2026-07-15｜https://rtfeldman.com/rust-to-zig ｜「重写的根因不是语言偏好，而是一个类型系统设计缺陷（多态去函数化）无法在现有架构内修」｜487 天 / 354K 行 → 464K 行
- 可信度初判：高（一手）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「早期类型系统/IR 的一个错误决策，账单在 5 年后以「重写整个编译器」的形式寄到」**。且重写期间**语言本身零进展**（18 个月）。

**S53｜Hylo：老仓库被标为 "former implementation"｜hylo-lang｜2026｜https://github.com/hylo-lang/hylo ｜研究型语言同样躲不过重写：主力开发已迁往 `hylo-new`，老仓库仅作参考｜1,570 stars（2026-11 快照）
- 可信度初判：中高（一手 README）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「重写编译器」在研究型语言里也不是例外而是常态**（Roc、Hylo、Zig、Inko 全中）。→ 治理体系应当**假设重写会发生**，把「规范/测试/facts」放在实现之外，这正是用户两仓结构的天然优势。

**S54｜Test262 覆盖率的天花板：连 V8 也只有 ~88%｜honk.foo（Porffor 作者）｜2025｜https://honk.foo/porffor-50/ ｜Porffor（AOT 编译 JS 到 Wasm/native）达到 50.15% Test262 时作者给出的横向对比｜**V8 / JavaScriptCore / SpiderMonkey 均约 88%；Hermes 约 55%；Porffor 50.15%**
- 可信度初判：中（引擎作者个人博客，但数字口径明确且可复现）。**`wigolo 不可用，已回退常规检索`**
- 可引用数字（Porffor 自报的完整分布，说明「通过率」必须分类才有意义）：
  `test262: 50.15% | 🧪 48381 | 🤠 24261 | ❌ 6951 | 💀 15573 | 🏗️ 152 | 💥 331 | ⏰ 135 | 📝 978`
  即：总 48,381，通过 24,261，断言失败 6,951，**运行时错误 15,573**（最大的一块），Wasm 产物畸形 152，编译器错误 331，超时 135，编译器 TODO 978。
- 可引用结论：
  1. **「通过全部一致性测试」从来不是现实标准**，主流引擎 12% 不合规是常态。→ 治理目标应是**「不合规集合被显式枚举且不增长」**，而非「通过率 = 100%」。
  2. **失败要分类**：断言失败（语义错）与运行时错误（能力缺失）是完全不同的信号；把二者混成一个百分比会掩盖进度。
  3. 作者在 50% 时做的决策是「**临时 feature freeze，转向 50/50 稳定性与性能**」——**一致性到某个点后，稳定性成为主要阻塞**，这也是一个可复用的里程碑判据。

---

## 8. 策略 / 规则语言的先例与取舍（**权重最高**：用户已把语言定位为「治理规则 DSL」，宿主是已有 20 道 Python 门禁）

> 本节的问题意识：如果把 SPEC/门禁判据写成声明式规则，那么「**该给规则语言多少表达力**」和「**规则判红时能不能打印出可读的 why**」是同一个问题的两面。以下先给光谱，再给逐个先例，最后给可解释性与嵌入形态的结论。

### 8.0 先给结论：一条「表达力光谱」

把本节所有样本按「语言允许你写什么」排序，可以看到一个非常整齐的单调关系：**表达力越弱，终止性/可解释性/零依赖部署越容易；表达力越强，三者同时变难。**

| 语言 | 求值模型 | 有函数？ | 有递归/循环？ | 终止性保证 | 判红的 why 从哪来 |
|---|---|---|---|---|---|
| **Semgrep** | AST 模式匹配（不「求值」） | 否（只有 pattern 算子） | 否 | 必然终止（匹配是结构比对） | 命中位置 + metavariable 绑定 |
| **CEL** | 表达式求值 | 仅宿主注入 | 否 | **线性时间**（官方明示） | 求值错误位置 + 类型检查 |
| **Dhall** | 纯函数式（System Fω） | 是 | **否**（无 `let rec`） | 强归一化保证（但**不保证快**） | 类型错误 + 归一化中间式 |
| **CUE** | 格上合一（unification / GLB） | **否** | 否 | 是（非图灵完备） | **bottom ⊥ 的位置**（深嵌套时难定位） |
| **Starlark** | 命令式子集 | 是 | **否**（无递归、无 `while`） | 是（**有条件**） | 运行时错误栈 + 显式 `fail()` |
| **Rego** | Datalog 式逻辑求解 | 是（不可自递归） | 否 | 是（依赖图有界） | **`--explain` 逐步 trace**（Enter/Exit/Eval/Fail/Redo） |
| **Nickel / Pkl** | 完整函数式 / 通用语言 | 是 | **是** | **无** | 常规栈回溯 |

**对用户的直接含义**：宿主已经是 Python（图灵完备），DSL 再图灵完备一次没有收益，只会有代价。**「非图灵完备」的真正卖点不是学术洁癖，而是：① 门禁不可能被一条规则挂死；② 判据可以被穷举/静态检查；③ 解释器可以小到零依赖内嵌。**

---

### 8.1 OPA / Rego：最完整的「策略即数据」实现，也是最贵的教训

**S55｜Philosophy（OPA 官方设计哲学）｜Open Policy Agent｜持续更新｜https://www.openpolicyagent.org/docs/philosophy ｜OPA 的立论是「**策略解耦**」：策略应当由负责策略的人独立读写、分析、版本化、分发，而不是硬编码在服务里｜核心概念二分：**base documents**（外部载入）vs **virtual documents**（规则计算出来的决策）**
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可直接引用的原文：
  - 「Software services should allow policies to be specified **declaratively**, updated at any time **without recompiling or redeploying**, and enforced **automatically**.」
  - 定位：「OPA is a **lightweight general-purpose policy engine** that can be co-located with your service. You can integrate OPA as a **sidecar, host-level daemon, or library**.」→ **三种嵌入形态官方并列**（对应本节 8.7）。
  - **为什么「策略即数据」是关键设计**：base 与 virtual documents 用**完全相同的引用语法**（`data.foo.bar`），且都通过同一个 `data` 全局变量和一个 `/v1/data` HTTP API 暴露。原文：「policy authors only need to learn **one way** of modeling and referring to information」。→ 这条对「规则 + 事实源」架构极有借鉴价值：**规则产出与输入事实走同一个寻址空间**。
- ⚠️ 重要缺口：该页**完全没有**论述 decidability / non-Turing-completeness / partial evaluation。想引这三件事必须去 `docs/policy-language` 与 `docs/wasm`（见 S56/S57），**不要凭印象引用**。

**S56｜Policy Language（Rego 语言参考）｜Open Policy Agent｜持续更新｜https://www.openpolicyagent.org/docs/policy-language ｜Rego 声明式的收益链条被官方一句话讲透：「因为作者只声明要什么，执行计划交给引擎，引擎才能重写与优化」｜**"OPA will reorder expressions"**；"Rego was inspired by Datalog and extends it to support structured document models such as JSON"**
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可直接引用的机制（**这四条是「声明式 → 可解释」的技术前提**）：
  1. **结果可重排**：「OPA will reorder expressions to ensure that negated expressions are evaluated after other non-negated expressions with the same variables.」→ 语义**不依赖书写顺序**，引擎才有重写自由。
  2. **隐式 join**：「In Rego (and other languages based on Datalog), **joins are implicit**.」→ 规则作者不写连接条件，减少「写错 join」这一类错误。
  3. **变量默认存在量化**：「Variables in Rego are **existentially quantified by default**. This means that rule bodies and queries express **FOR ANY and not FOR ALL**.」→ 这是一条真实的高频误解来源（用户想写 FOR ALL 却写成了 FOR ANY），**也是规则语言最该在报错里主动纠正的一类错误**。
  4. **错误即 undefined**：「built-in function calls that encounter runtime errors evaluate to **undefined** (which can usually be treated as `false`) and **do not halt policy evaluation**.」→ 求值不中断 = 可缓存、可重放、可解释；但也意味着**「静默为 false」是默认行为**，这与「判红必须可读」是冲突的，必须靠 `strict built-in errors` 或结构化返回值补救。
  5. **规则产出是虚拟文档，可寻址、可被 `with` 覆盖**：这是「用同一份规则对假设输入反复求值」的语言级支持，**等价于门禁的 dry-run / what-if 能力**。

**S57｜WebAssembly（OPA 的 Wasm 编译目标）｜Open Policy Agent｜持续更新｜https://www.openpolicyagent.org/docs/wasm ｜`opa build -t wasm -e <entrypoint>` 把 Rego 编译成 `policy.wasm`；产物是**已规划好的求值路径**（不是把 OPA 服务器塞进 Wasm，也不是交叉编译的 Go 代码）｜Wasm 目标**至少需要一个 entrypoint**；模块导出 `opa_wasm_abi_version`（i32 常量）与 `opa_wasm_abi_minor_version`**
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的关键取舍（**这是「WASM 插件形态」最真实的成本清单**）：
  - **语言能力会被削掉**：「The core language is supported fully but there are a number of built-in functions that are **not** [supported], and **probably won't be natively supported in Wasm**」。→ **宿主必须自己实现这些 builtin**，否则规则作者一用就报错。
  - **接口是 ABI + 共享内存**：需要宿主提供 `env.memory`（连续可变字节数组），导入一组函数，地址都是 32 位偏移。→ **「零依赖」在这里直接破产**：你需要一个 Wasm 运行时。
  - **ABI 有版本号**（0.27.0 起）：`opa_wasm_abi_version` == 1。→ 有版本 = 有兼容性治理义务。
  - 决策结果语义：Wasm 模块输出的是**变量赋值集合**，调用方必须先判断集合是否为空（= 决策 undefined），再取 `result` 键。→ **「三值」（true / false / undefined）在 ABI 层是显式的**，这是一个值得抄的设计。

**S58｜opa-py-wasm User guide（Python 进程内求值 OPA Wasm 的 SDK）｜Intuit｜2026｜https://github.com/intuit/opa-py-wasm/blob/main/docs/guide.md ｜「an in-process Python SDK for evaluating OPA policies compiled to WebAssembly. It uses Wasmtime and does not require an OPA server, subprocess, or network call at runtime」｜**"The only runtime dependency is `wasmtime`"**；requires Python 3.10+
- 可信度初判：中高（一手项目文档，非官方 OPA 项目）。**`wigolo 不可用，已回退常规检索`**
- 可引用的工程代价（**直接回答「WASM 插件能不能满足零依赖」**）：
  - **不满足**：即使是最「进程内」的 Python 方案，也必须引入 `wasmtime` 二进制依赖。→ **对「门禁必须离线可跑、零第三方依赖」是硬冲突。**
  - 为了线程安全，必须维护**有界实例池**，每个并发求值独占一个 Wasmtime Store + Instance + 线性内存 + OPA heap。→ 复杂度不低。
  - **策略编译不在运行时做**：SDK「consumes a precompiled Wasm module and **does not compile Rego at runtime**」。→ 意味着**构建期就要有 OPA 工具链**，这与「零依赖」再次冲突。
  - 值得抄的一条实践：随产物记录 **policy version / source commit / OPA compiler version / SHA-256 digest / compiled entrypoints / required host builtins**。→ **策略产物需要自己的 provenance**，这正是用户 facts 事实源思路的同构物。

**S59｜Decision Logs（决策日志官方文档）｜Open Policy Agent｜持续更新｜https://www.openpolicyagent.org/docs/management-decision-logs ｜每次决策产生一条事件，含 `decision_id` / `trace_id` / `span_id` / `path` / `query` / `input` / `result` / `bundles.revision` / `metrics`，足以做审计与**离线重放**｜`trace_id` 与 `span_id` 遵循 **W3C trace-context** 规范
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的可解释性设计（**本节最重要的一组机制**）：
  - **可重放**：`nd_builtin_cache` 字段缓存所有**非确定性 builtin** 的每次调用的输入/输出映射，专供「调试与决策重放」。→ **这是「让不可复现的求值变可复现」的标准做法**，对门禁极其关键（今天红了、明天复现不出来，是最伤信任的失败模式）。
  - **敏感数据治理**：`masked` / `erased` 两个数组用 **JSON Pointer** 标明哪些字段被遮蔽/擦除。→ **「可解释」与「不泄露」的冲突用字段级标注解决**，而不是二选一。
  - **审计关联**：API 响应里带 `decision_id`，把外部调用与日志事件串起来，实现端到端可追溯。

**S60｜Debugging Policies（OPA trace 输出的逐行语义）｜Manetu PolicyEngine 文档｜1.4.0｜https://cljdoc.org/d/io.github.manetu/mpe-knowledge/1.4.0/doc/debugging-policies ｜OPA trace 把求值过程打印成 6 种操作 × 缩进深度的文本流，**能看出「是哪一条条件 Fail 的」**｜操作集：`Enter` / `Exit` / `Eval` / `Unify` / `Fail` / `Redo`
- 可信度初判：中高（第三方产品文档，但 trace 格式来自 OPA 本身，可交叉验证）。**`wigolo 不可用，已回退常规检索`**
- 可引用的 trace 语义（**可直接照搬为「门禁判红的 why」格式**）：
  - 每行四列：**位置**（policy MRN + 行号）/ **深度**（缩进）/ **操作** / **表达式**。
  - `Fail` 精确指出哪条条件不成立（例：`Fail principal.sub = resource.owner`）→ 这就是「可读的 why」的最小形态。
  - `Redo` 表示回溯/换下一个候选（例：对集合元素逐个试 `suffix`）→ **对「为什么这条规则不适用于这个文件」给出了搜索过程**。
  - 实用配套：`--trace-filter`（正则按策略 ID 过滤，避免多策略时 trace 淹没）、trace 走 stderr / 结果走 stdout（可分开重定向）。
  - 分层调试法：**先看「哪条策略投了反对票」（AccessRecord），再看「那条策略为什么反对」（trace）**。→ **两级输出**（决策级 / 表达式级）比单一巨型 trace 可用得多。

**S61｜Rego v1 / OPA 1.0 迁移（未来关键字 → `rego.v1` → 默认）｜OPA 官方 + 迁移指南转述｜OPA 1.0 于 2024 发布｜https://www.openpolicyagent.org/docs/v0-upgrade ；https://blog.gitcode.com/222d0ea318afec7e400fa39a4b11ffb7.html ｜**这是一份「破坏性语法变更如何被治理」的完整样本，与用户的「冻结存量 / 新增即拦」问题同构**｜三态：`RegoV0`（默认）→ `RegoV0CompatV1`（模块内 `import rego.v1`，双兼容）→ `RegoV1`（1.0 强制）
- 可信度初判：中高（机制描述与 OPA 源码常量名可交叉验证；但本条主要通过中文技术博客读取，需以官方 upgrade 文档复核）。**`wigolo 不可用，已回退常规检索`**
- **这条路径可以整段抄走**（我认为是本包对用户最有操作价值的一条）：
  1. **第一步：新语法先作为「需要显式导入的未来关键字」存在**（`import future.keywords.if`）。→ **存量代码零影响，新写法可选**。原文归因：引入新关键字的天然风险是「既有策略里的标识符恰好与新关键字重名，升级后直接失效」。
  2. **第二步：提供单一汇总导入 `import rego.v1`**（OPA v0.59.0），让作者能**提前**把代码写成 v1 形态，同时在 v0 运行时上仍可跑。→ **兼容双跑窗口**。
  3. **第三步：1.0 把关键字设为全局默认**，`import future.keywords` 降级为 no-op。→ **opt-in 变 opt-out**。
  4. **配套自动化工具**：`opa fmt --rego-v1`（自动补 `if` / `contains`、把 `future.keywords` 换成 `rego.v1`）、`opa check --rego-v1`（校验是否与 v1 完全兼容）。
  5. **配套 lint 层**：Regal 有专门规则（如 `use-rego-v1`、`rule-named-if`），且这些规则在 1.0 之后**自动 disable**（因为 parser 自己会报错，lint 已无意义）。
  6. **strict 检查也随版本默认化**：`opa check --strict` 才启用的重复导入/导入遮蔽检查，在 1.0 变成默认。
- 时间尺度：从 v0.34.0 开始逐步引入 → 1.0 强制，**跨度约三年**。→ **「破坏性变更」可以做到不破坏，但需要一个 2–3 年的过渡窗口 + 自动迁移工具 + lint 层**。

**S62｜真实世界的迁移破坏（Terraform/HCP 用户的报错工单）｜HashiCorp Support｜OPA 1.0 之后｜https://support.hashicorp.com/hc/en-us/articles/43942069326483 ｜抽象讨论之外的一手证据：升级 OPA runtime 到 1.0.0+ 后，旧策略**直接加载失败**｜`rego_parse_error: if keyword is required before rule body`；`contains keyword is required for partial set rules`
- 可信度初判：**高（厂商官方支持文档，含真实错误串）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的两条教训：
  1. **「文档写清楚」不等于「用户不受影响」**：官方的迁移指南 + `opa fmt` 自动化都有了，仍然有大量用户在 runtime 升级时被卡住。→ **破坏性变更的影响面由「部署节奏」而非「文档质量」决定**。
  2. **最有效的止血手段是「版本钉住」**：HashiCorp 给的临时方案是**把 Policy Set 的 OPA Runtime Version 钉到 0.61.0**。→ **这恰好证明「runtime 版本必须能被策略声明」**，也就是 Go 的 `go.mod` / Rust 的 edition 那套机制。**没有 per-policy 版本声明的规则语言，只能靠平台层钉版本救火。**

**S63｜Regal 规则 `rule-named-if`｜OPA 官方项目｜OPA 1.0 后｜https://www.openpolicyagent.org/projects/regal/rules/bugs/rule-named-if ｜一条很好的「lint 与 parser 职责边界」样本：1.0 后 parser 自己会拒绝名为 `if` 的规则，于是这条 lint **自动禁用**｜"Since OPA v1.0, this rule is automatically disabled, as the parser itself will throw an error"
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**lint 是「parser 还不严格时的临时补充」**；一旦语法层能拦，lint 就该退场。→ 对用户的门禁体系有直接含义：**同一件事不要同时由 lint 和 schema 检查，否则会出现「两套真相」和「互相打架的豁免」。**

### 8.2 Google CEL：为「断言/准入」而生的表达式语言，是「最小规则语言」的上界参照

**S64｜CEL 官网（语言定位与形式化验证）｜Google / cel.dev｜持续更新｜https://cel.dev/ ｜CEL 的四个卖点：**快**（纳秒到微秒）、**可移植**（跨语言一致语法）、**安全**（非图灵完备，只能访问宿主提供的数据）、**可形式验证**（用 Z3 等 SMT 求解器证明「对所有输入都正确」、检查 AST 等价性）｜原文三连：**"not Turing-complete"**；**"evaluates in linear time"**；**"mutation free"**
- 可信度初判：**高（一手官方网站）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的设计取舍：
  - **「非图灵完备」被明确写成 feature 而非 limitation**：因为没有任意递归、没有无限循环，求值时间可严格受控，实现可以比「等价的沙箱化 JavaScript」快**数量级**。
  - **成本模型**：「验证表达式需要一次性配置成本，之后会对表达式进行非常频繁的评估，成本几乎可忽略」。→ **「贵的检查放构建期，便宜的求值放运行期」**，这正是门禁该有的成本结构（`g00-g20` 静态检查一次性跑，规则判定高频跑）。
  - **形式验证的落点**：Z3 用来证明「正确性 / 安全不变量 / 等价性」，不是用来求值。→ **给规则语言加 SMT 后端，是「判据可被证明」而非「判据可被解释」的另一条路**，与 trace 互补。
  - 适用边界（官方自陈）：「CEL 表达式特别适用于**谓词逻辑和简单的数据转换**」；「在对表达式的求值**频繁但修改不频繁**的应用中效率最高」。→ **规则 DSL 若要做复杂数据变换，就不该学 CEL 的极简。**

**S65｜CEL 的「任何支持 CEL 的系统必须具备的五个组件」｜CEL README 转述｜2026｜https://blog.gitcode.com/4f4c97ccf48bcbecec12836319e204af.html ｜五个组件：**文本表示 / AST / 编译器库（文本→二进制）/ 上下文（带类型的变量，通常是 protobuf）/ 求值器**｜编译器可在**控制面（ahead of time）或数据面（just before evaluation）**运行
- 可信度初判：中（二手转述，但五个组件是 CEL README 的原文结构）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（**这是「规则 DSL 最小架构」的免费蓝图**）：
  - **类型检查与求值分离**：编译器产出的是**二进制 AST**，求值器只吃二进制。→ **规则可以先编译、后反复求值；编译期做类型检查，运行期零解析开销。** 这条对「门禁要快」是决定性的。
  - **上下文即 schema**：求值上下文是「一个或多个带类型的变量」，通常是 protobuf 消息。→ **规则能访问什么，是被 schema 约束住的**，而不是「随便读全局变量」。**这正是「判据可解释」的前提：能引用的事实是有限集。**
  - **序列化格式即协议**：CEL 的规范以 protobuf 形式固化，使表达式能跨语言、跨进程传输。→ **规则本身是可传输的数据**（和 OPA 的 virtual document 殊途同归）。

### 8.3 CUE / Dhall / Starlark / Nickel / Pkl：配置语言与策略语言的边界在哪

**边界判断（本小节的综合结论，非单一来源）**：
- **配置语言**回答「这份数据应该长什么样」，输出是**数据**；
- **策略语言**回答「这份数据是否被允许 / 违反了什么」，输出是**决策 + 理由**。
- 二者的技术分水岭不是「能不能计算」，而是**输出里有没有「违反项 / 反例」这个一等公民**。CUE/Dhall 判红只给 `⊥` 和位置，这正是不够用的地方（见 S73 的 CUE 痛点）。

**S66｜Dhall：total 的承诺与它的三个漏洞｜Dhall 社区 + 技术笔记｜2025–2026｜https://hivebook.wiki/wiki/dhall-total-typed-configuration-language ；https://news.ycombinator.com/item?id=13126114（Dhall 作者本人）｜Dhall 用「**最笨的办法**」保证 total：**直接不支持递归**（无 `let rec`，`let x = x in x` 里的第二个 x 直接报未绑定）｜`Natural/fold` / `List/fold` 是有界替代
- 可信度初判：中高（技术笔记 + 作者本人 HN 发言可交叉验证）。**`wigolo 不可用，已回退常规检索`**
- **必须一并引用的三条反转（否则会误导读者的架构决策）**：
  1. **total ≠ 快**：官方安全说明承认「『有限时间』可能非常长」，「there are some **short pathological programs that take longer than the heat death of the universe** to evaluate」，并说明 total 的收益「is **not** to eliminate long-running programs but to make them **significantly less probable**」。→ **门禁仍必须有超时（wall clock），"可判定"不能替代"能在 30 秒内跑完"。**
  2. **total ≠ 纯**：Dhall 有且仅有三条通往外部世界的路，**全部是 import**：文件路径、HTTP(S) 请求、环境变量（`env:USER as Text`）。→ **"total" 只管求值终止，不管副作用**；对不可信输入求值仍然会读环境变量、发 HTTP。
  3. **total 的代价是表达力**：要写自定义递归类型，必须手写 **Boehm–Berarducci 编码**（把 datatype 定义塞进值里）。→ **规则作者要为「保证终止」支付真实的认知税。**

**S67｜Starlark Language Specification（Bazel 的 Python 方言）｜bazelbuild / Google｜持续更新｜https://github.com/bazelbuild/starlark/blob/master/spec.md ｜**这是与用户场景最接近的架构先例**：一门「Python 的严格子集」，被嵌入大型应用，专门用来表达配置｜**"Starlark syntax is a strict subset of Python and Starlark semantics is almost a subset"**
- 可信度初判：**高（一手规范原文）**。**`wigolo 不可用，已回退常规检索`**
- **可逐字引用的核心段落**（建议整段放进报告）：
  > "Starlark is intended to be simple. **There are no user-defined types, no inheritance, no reflection, no exceptions, no explicit memory management. Execution is finite. The language does not allow recursion or unbounded loops.**"
  >
  > "Starlark is suitable for use in highly parallel applications. An application may invoke the Starlark interpreter concurrently from many threads, **without the possibility of a data race, because shared data structures become immutable due to _freezing_**."
  >
  > "**The language is deterministic and hermetic.** Executing the same file with the same interpreter leads to the same result. **By default, user code cannot interact with the environment.**"
- **关于「为什么删掉 while 和 class」——必须准确表述，否则会被懂行的人挑错**：
  - 规范**没有**给逐条理由，也**没有**「项目符号式的省略清单」。唯一成体系的理由是上面那段「simple → 可并行、无数据竞争」。
  - `while` / `class` 在规范里的准确身份是：**保留字列表中的符号，但不出现在文法里**（原文列了 `as global assert import async is await nonlocal class raise del try except while finally with from yield`，并说明「reserved as possible future keywords」）。→ **更准确的说法是「刻意不给语法」，而不是「删掉了功能」**。
  - `class` 的缺席严格说来自「no user-defined types」这一句，而不是单独一句「没有 class」。
- **两处诚实限定（同样必须引用）**：
  1. 终止性是**有条件的**：「Because Starlark loops always iterate over a finite iterable (**assuming the host application does not define an unbounded type**), they are guaranteed to terminate」。→ **宿主可以自己破坏这个保证**。
  2. 递归检查**可以被关掉**：「an implementation **may allow clients to disable this check**, allowing unbounded recursion」。→ **保证是默认值，不是不可违反的定律**。
- 对用户的直接映射：**「Python 子集 + 无递归 + 无可变共享 + 确定性 + hermetic」这五条，恰好是「门禁规则 DSL 该有的全部安全属性」**。且它证明了**这条路是可行的、有 15 年生产验证的**（Bazel 全生态）。

**S73｜CUE：非图灵完备的「合一」语言，以及它不给你反例｜CUE 社区文档与技术笔记｜2026-05 口径｜https://hivebook.wiki/wiki/cue-typed-configuration-language-with-lattice-unification ；https://www.pistack.xyz/posts/2026-10-09-cue-vs-dhall-vs-pkl-configuration-languages-2026 ｜CUE 的核心是「**值即类型**」，用 unification（最大下界 GLB）合并约束；官方明确**非图灵完备**以保证终止｜**截至 2026-05 仍无 v1.0**（最新 v0.17.1）；GitHub ~6,280★
- 可信度初判：中（二手综合，但与 cuelang.org 的公开文档一致）。**`wigolo 不可用，已回退常规检索`**
- **可引用的失败点（正是「判据可解释」的反面教材）**：
  - **「Bottom is the only error signal.」**：合一失败只产出 `⊥`。「CUE reports the location, but **deeply nested incompatibilities can be hard to triangulate**」，只能靠 `cue eval --verbose` 勉强看链路。→ **这就是「非图灵完备 + 强约束」但仍然「why 不可读」的实证：终止性不等于可解释性。**
  - **语义混淆风险**：`Foo: {...}` 是开放结构，`#Foo: {...}` 是封闭定义，「Mixing them produces **silent passes** where you expected validation errors」。→ **静默通过 = 门禁最危险的失效模式**（比误报严重得多）。
  - `cue export`（要求完全具体）vs `cue eval`（接受不完整）——**CI 必须用 export**，否则缺字段不会失败。→ 一个可直接抄的「门禁必须用严格入口」规则。
  - 仍然在 0.x：**「No v1.0 yet (May 2026)」**，但已被大量生产 K8s 栈使用。→ 与 Zig 一起构成「没有 1.0 也能有生产用户」的第二个样本。

**S74｜表达力光谱的另外两端：Nickel（图灵完备，故意）与 Pkl（Apple，图灵完备 + 渐进类型）｜Nickel RATIONALE 转述 + 三方对比文章｜2026｜https://crates.org.cn/crates/nickel-lang-core ；https://www.pistack.xyz/posts/2026-10-09-cue-vs-dhall-vs-pkl-configuration-languages-2026 ｜Nickel 明确说 CUE「允许优雅的架构规范，但**代价是放弃函数和图灵完备性**」，而 Nickel **选择保留通用函数与图灵完备**；Pkl 走第三条路（渐进类型 + 通用语言）｜CUE 6,280★ / Dhall 4,487★ / Pkl 11,542★（2026-10 快照）
- 可信度初判：中（二手对比 + 项目 RATIONALE 转述）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「要不要图灵完备」在配置语言圈是一个公开的、被反复辩论的设计分歧，而非宗教问题**。选边的判据是：**你是否愿意用「可能挂死 + 可能静默执行任意逻辑」换取「表达力」**。对门禁这种「必须在 CI 里 30 秒内给出确定答案」的场景，答案应当是**不换**。

### 8.4 Semgrep：用「模式匹配」代替「求值」，是「规则即数据」的极端形态

**S68｜Semgrep Rule Quick Reference（规则算子完整清单）｜Trail of Bits（对 Semgrep 官方语法的整理）｜2026｜https://github.com/trailofbits/skills/blob/main/plugins/semgrep-rule-creator/skills/semgrep-rule-creator/references/quick-reference.md ｜Semgrep 规则是一份 YAML，核心是**模式算子 + 元变量 + 污点模式**，而不是一段可执行的程序｜算子：`pattern` / `patterns`(AND) / `pattern-either`(OR) / `pattern-not`(NOT) / `pattern-inside` / `pattern-not-inside` / `metavariable-regex` / `metavariable-pattern` / `metavariable-comparison` / `focus-metavariable`
- 可信度初判：中高（第三方对官方语法的系统整理，内容与 semgrep.dev 文档一致）。**`wigolo 不可用，已回退常规检索`**
- **最有价值的一条：Semgrep 把「规则的测试」变成了一等公民，并且内置了「已知失败」标记**
  - 测试注解只有两个合法值：`# ruleid: <id>`（这一行**必须**命中）与 `# ok: <id>`（这一行**必须不**命中）。
  - **进阶版有四个，其中两个就是棘轮**：
    - `# todoruleid: <id>` —— **已知漏报**，将来应该命中（"Known limitation, should match later"）
    - `# todook: <id>` —— **已知误报**，将来应该不再命中（"Known FP, should not match later"）
  - → **这是本包找到的、把「冻结存量」写进规则测试的最直接先例**：**已知的错，不是被忽略，而是被具名、被登记、被期待未来翻转。**
  - ⚠️ **但要精确（已更正）**：官方文档明写测试「**automatically avoid failing** on lines marked with `# todoruleid` or `# todook`」→ 这两档**被排除在 pass/fail 之外，翻转时不会告警**，是**登记簿**而非棘轮。要「新增即拦」请看 S26（ESLint bulk suppressions）。另外夹具**不在规则文件里**，而是**同名兄弟文件**（`rule.yaml` ↔ `rule.py`）。详见 `policy-dsl.md` 的 P18b。
  - 其他可抄机制：`--test`（跑规则自测）、`--validate`（YAML 校验）、`--dataflow-traces`（污点规则的可解释性）、`--dump-ast`（调试模式为什么没命中）。
- **误报控制的三层手段**（原文 "Too Many False Positives" 小节）：加 `pattern-not` 排除安全写法 → 加 sanitizer 切断污点链 → 用 `pattern-inside` 限缩作用域 → 用 `metavariable-regex` 过滤名字。→ **误报是规则语言的常态，必须有专门的语言构造来对抗，而不是靠写得更小心。**

**S69｜为什么必须是 AST 而不是正则（以及 pattern-not 的必要性）｜Lucio Durán 技术博客｜2026｜https://lucioduran.com/blog/ai-code-review-ast-analysis-semgrep-custom-rules ｜同一漏洞，正则写法会：① 漏掉跨行的等价写法；② 对参数化查询**误报**。Semgrep 因为工作在 AST 上，能写成「匹配拼接、但排除参数化」｜示例规则：`pattern: cursor.execute($QUERY, ...)` + `pattern-not: cursor.execute("...", (...))` + `metavariable-pattern` 匹配 `$X + ...` / `f"..."` / `.format(...)` / `% ...`
- 可信度初判：中（技术博客，示例可复现）。**`wigolo 不可用，已回退常规检索`**
- 可引用结论：**「匹配式规则」的表达力上限由「宿主语言的 AST 有多规整」决定**，而不是由规则语言有多强决定。→ 对用户的直接含义：**如果判据本质是「某个事实是否出现在 facts 里的某个位置」，那么模式匹配比通用求值更合适、更便宜、更容易解释。**

### 8.5 Datalog 在静态分析里的真实战绩（Soufflé / Doop）

**S70｜Soufflé 官方文档｜Soufflé 项目（Oracle Labs 起源，2016-03 开源）｜持续更新｜https://souffle-lang.github.io/docs ｜Soufflé 是 Datalog 的工程化扩展：**不限制在有限域**、允许 functor、有组件模型；**最初为在 Oracle Labs 用逻辑写静态分析而生**｜下游应用：Java 指针分析 **DOOP**、并行编译器框架 Insieme、二进制反汇编器 **DDISASM**、智能合约安全分析 **Gigahorse / Securify / Vandal**
- 可信度初判：**高（一手官方文档）**。**`wigolo 不可用，已回退常规检索`**
- 可引用的性能叙事（**打破「声明式必然慢」的偏见**）：官方称用 **Futamura projections、分阶段编译（staged compilation）到新抽象机、partial evaluation、并行数据结构**，把声明式规则高效翻译成现代硬件上的 C++。
  - 另有 **semi-naive evaluation**（半朴素求值）——只增量驱动下一轮，不重算。

**S71｜On fast large-scale program analysis in Datalog（CC'16 系统论文摘要）｜Bernhard Scholz 等｜2016｜https://souffle-lang.github.io/cc-paper ｜论文的核心论断：**DSL 通常被认为运行时性能不如手写，但通过把 semi-naive 求值重新解释为 partial evaluation 的脚手架，可以把 Datalog 规格合成出高度高效的单体 C++ 分析器**｜"demonstrates our **competitiveness with state-of-the-art handcrafted tools**"
- 可信度初判：**高（同行评审论文摘要，原文可查）**。**`wigolo 不可用，已回退常规检索`**
- 可引用结论（**这是「规则 DSL 不会被性能拖死」的最强证据**）：**声明式 + 编译（而非解释）+ 认真做索引与并行**，可以逼近手写实现。→ 对用户的含义：**如果规则语言要跑在 20 道门禁的规模上，正确的架构是「规则 → 编译成 Python 函数/字节码 → 执行」，而不是「每条规则现场解释」。**
- 附带的历史校准：2004 年 bddbddb 让 Datalog 首次跑动百万行 Java，但难并行；2016 年 Soufflé 换成编译到并行 C++ 才真正可用。→ **「能表达」到「能跑动」隔了 12 年。**

### 8.6 关键问题：规则判红时如何打印出可读的 why

**四条成熟路线（按「离用户的场景由近到远」排序）**

| 路线 | 代表 | 拿到的产物 | 优点 | 代价 |
|---|---|---|---|---|
| **① 操作级 trace** | OPA `--explain`（S60） | `Enter/Exit/Eval/Unify/Fail/Redo` 逐行 + 缩进 + 行号 | 一定能产出，不需要额外理论；最接近「调试器」体验 | 输出量大，需要 filtering；是「过程」不是「理由」 |
| **② 结构化结论对象** | OPA 返回 `{result, reason, details}` 而非裸 bool（S59/社区实践） | 每条规则的 `reason` 数组 + `validation_chain` | **直接可读、可被机器消费**；能进 JSON 报告 | 需要规则作者**手工构造**理由，容易与判定逻辑脱节 |
| **③ 已知错/对的具名登记** | Semgrep `todoruleid:` / `todook:`（S68） | 规则测试文件里的注解 | 把「为什么现在这样」写进仓库 | **不形成棘轮**：官方把这两档排除在 pass/fail 之外，翻转时不告警；只管「这一行」，不解释「为什么整条规则不适用」 |
| **④ 演绎/可满足性** | CEL + Z3（S64） | 「对所有输入成立」的证明 / 反例 | 最强，能证明而非举例 | **门槛最高**；只适用于可判定片段；通常离线做 |

**可引用的综合判断**：
1. **没有任何一个样本只用一种。** OPA 同时有 trace（①）+ decision log（②的载体）+ 结构化返回值（②）。→ **「可解释」不是一个开关，是三层输出：决策级（哪条规则红了）→ 表达式级（哪条条件 Fail）→ 证据级（哪些输入值导致它 Fail）。**
2. **最容易被忽略但最贵的一层是「可重放」**：OPA 用 `nd_builtin_cache` 记录所有非确定性调用的输入输出（S59）。→ **如果门禁今天红、明天复现不出来，前面三层解释全部作废。** 这对用户的两仓体系是一个具体的设计要求：**判据求值必须无副作用，或把副作用的结果缓存进 facts。**
3. **「静默通过」比「误报」危险一个数量级**：CUE 的开放结构导致 `silent passes`（S73）、Rego 的 builtin 错误默认变 `undefined`（= false）（S56）。→ **规则语言必须让「我不知道」和「不违反」是两个不同的结论**（三值：pass / fail / unknown），否则门禁会给出虚假的安全感。**OPA 的 Wasm ABI 层把 undefined 显式化（S57）就是这个道理。**

### 8.7 嵌入形态：Python 库 / Rust crate / 独立 CLI / WASM 插件，在「离线可跑、零依赖」约束下怎么选

| 形态 | 代表先例 | 零依赖？ | 离线？ | 代价 | 适用判断 |
|---|---|---|---|---|---|
| **纯 Python 库（宿主内嵌解释器）** | Starlark 嵌入模型（S67）、pygls（S37） | **✅ 是**（只要解释器本身是纯 Python） | ✅ | 需要自己写 lexer/parser/evaluator；性能受 Python 限制 | **用户的唯一可行解**：门禁已经是 Python，规则解释器也应是 Python，且可保证零第三方依赖 |
| **Rust crate（编译扩展）** | Inko/Roc 的编译器（S07/S09）、tower-lsp（S37） | ❌（二进制 wheel 或需编译工具链） | ✅ | 分发与 ABI 复杂度高；Windows 上编译是额外门槛 | 只有在「性能确实是瓶颈」时才考虑；**与「零第三方依赖」直接冲突** |
| **独立 CLI（子进程）** | Semgrep（S68）、`opa eval`、`souffle`、`cue export`（S73） | ❌（要先装）+ ⚠️ 需管版本 | ✅ | **版本漂移**是最大风险（HashiCorp 案例 S62 就是 runtime 版本问题） | 适合「规则是主角、宿主只是调用方」；不适合「宿主已有一整套门禁」 |
| **WASM 插件** | OPA `opa build -t wasm`（S57）、opa-py-wasm（S58） | ❌（需 wasmtime 等运行时） | ✅（但需构建期工具链） | **语言能力被削**（部分 builtin 永远不支持）+ ABI 版本治理 + 实例池/线程安全 | **在「零依赖」约束下直接排除**；除非未来把 wasm 运行时也纳入受控清单 |
| **编译成宿主代码（规则 → Python AST/字节码）** | Soufflé 的 staged compilation（S70/S71）、CEL 的「编译一次、求值多次」（S65） | ✅（若编译产物是宿主原生对象） | ✅ | 需要写代码生成；调试栈会变形 | **这是「零依赖 + 高性能」的最佳交集**，也与用户 facts 事实源 + 门禁的组合天然契合 |

**结论（可直接进报告）**：
- 在「门禁必须离线可跑、零第三方依赖、宿主是 Python」这三条硬约束下，**唯一自洽的形态是「纯 Python 实现的规则解释器/编译器，随仓分发」**。
- **WASM 与 CLI 两种形态的隐含前提是「可以引入一个版本化的外部运行时」**——这与零依赖互斥，且会引入 OPA 已经踩过的 **runtime 版本钉住**问题（S62）。
- **最值得抄的架构是「两阶段」**：构建期做**重活**（解析、类型检查、部分求值、把规则编译成 Python 可调用对象）→ 运行期只做**轻活**（喂 facts、求值、产出 trace）。这条正好对应 CEL 的「编译器库可在控制面 ahead-of-time 运行」（S65）与 Soufflé 的 staged compilation（S70）。

---

## 9. 高置信度事实清单（26 条，可直接进报告正文）

> 选取标准：一手来源 + 数字可复核 + 不依赖二手转述。每条附来源编号。

1. **Test262 规模**：截至 2025-05，Test262 有 **50,000+ 个独立测试文件**（2017-10 为 29,272 个），覆盖 ECMA-262/402/404。〔S10〕
2. **TC39 Stage 4 的四条门槛**：两个通过 Test262 的兼容实现 + 有分量的现场经验（如两个独立 VM）+ 已提交整合后规范文本的 PR + 编辑组签字。〔S11〕
3. **TC39 在 2023-11 插入 Stage 2.7**，其设计意图是「在拿不到测试/实现/使用反馈之前，方案已无可推进之处」，并规定此阶段必须提交 Test262 测试 PR —— **测试先于实现**。〔S11〕
4. **WebAssembly Phase 4 的入场条件包含「参考解释器已完整实现该特性并通过测试套件」**，加上「两个以上 Web VM 实现并通过测试套件」+「至少一个工具链实现」；进入 Phase 4 后方案「基本冻结」，CG 是唯一可做实质变更的场所。〔S13〕
5. **Go 用「API 快照文本文件 + 标准测试」双向拦截 API 变更**：加 API 不记账则测试失败，改/删 API 也失败；并用 Google 内部**全部** Go 代码滚动跑测试，通过才装为生产工具链。〔S16〕
6. **Go 1.21 起 GODEBUG 开关至少保留两年（四个 Go 版本）**，默认值由 `go.mod` 的 `go` 指令决定 —— 实质上是 per-module edition。〔S16〕
7. **rustc 要求每个 bug 修复 PR 必须附带回归测试**（"should fail in `main` but pass after the PR"），且 UI 测试用 `.stderr` 快照 + `--bless` 生成，**re-bless 的 diff 必须人工审查**；快照做 `$DIR`/`LL` 归一化。〔S17〕
8. **Crater 对 crates.io 上每个 crate 跑两遍（start/end 工具链）**，「start 过、end 挂」即 regression；仅在「大改编译器」或「可能破坏既有代码」时触发，单次耗时数小时到数周，必须在 Docker 沙箱内运行。〔S18〕
9. **PEP 384 定义的 CPython 稳定 ABI「直到最近完全没有被测试过，很容易被破坏」**（改函数为宏即可破坏，因为符号消失）；PEP 652 的修法是把它变成一份人工维护的清单文件。〔S20〕
10. **Zig 到 2026 年仍无规范性 spec**：官方 `zig-spec` 把 Language Reference 明确定性为「insufficient for implementing a compiler」且「outside the scope of the specification efforts」，Informal Specification「整体非规范性」，Mechanized Specification「only just getting started」。〔S22〕
11. **Rust 的 Edition 是 opt-in、按 crate 选择、每 3 年一次、且不分裂生态**（不同 Edition 的 crate 必须无缝互操作，因此 Edition 内变更「skin deep」）。〔S19〕
12. **Roc 编译器从 Rust 重写到 Zig 用 487 天**：354K 行 Rust → 320K 行（功能对等）→ 464K 行（今天）；增量构建 **3.4s → 0.035s**（快约 100 倍，且代码量多 50%）。〔S07〕
13. **Roc 的 Rust 版编译器有 21 个内存损坏 bug，全部是 codegen 误编译而非编译器逻辑错误**；Zig 版 10 个中 8 个也是误编译，2 个在编译器自身（作者承认 Rust 借用检查器本可拦住）。〔S07〕
14. **QBE 用 14,000 行 / 55 个文件，对照 LLVM 10,000,000 行 / 87,000 文件与 GCC 9,000,000 行 / 100,000 文件**；基于 QBE 的 cproc 用 **8,000 行 C** 实现自举 C11 编译器并构建 GCC 4.7、git、u-Boot。〔S04〕
15. **语言从立项到 1.0 的现实分布**：Python 5 年、Ruby 3 年、Scala 3 年、**Rust 9 年**、Go 5 年、Elixir 3 年、**Crystal 10 年**；Vale/Inko/Gleam（作者写作时）/V **长期无 1.0**。作者结论：**至少 10–15 年**才可能成功。〔S26〕；Gleam 已于 **2024-03-04** 发布 1.0（2016-06 首现，约 7 年 9 个月）。〔S27〕
16. **差分测试的实证产出**：Comfort（PLDI 2021）在 10 个 JS 引擎上发现 **158 个引擎特定 bug（129 确认 / 115 修复）**，其中 **21 个用例被并入 Test262**。〔S47〕
17. **同引擎多配置差分性价比最高**：Mozilla 自 **2002 年**起用同一 build 开/关 JIT 自比对（`compare_jit`），累计发现 **270+ 个 bug**（含安全漏洞）。〔S48〕
18. **连 V8/JSC/SpiderMonkey 的 Test262 通过率也只有约 88%**，Hermes 约 55% —— 「100% 一致」不是现实标准。〔S54〕

19. **Starlark 用「Python 严格子集 + 无递归 + 无可变共享 + 确定性 + hermetic」做出了可嵌入的配置语言**：规范原文「There are no user-defined types, no inheritance, no reflection, no exceptions, no explicit memory management. Execution is finite. The language does not allow recursion or unbounded loops.」且「The language is **deterministic and hermetic**. Executing the same file with the same interpreter leads to the same result. By default, user code cannot interact with the environment.」〔S67〕
20. **Starlark 的终止性是有条件的、可被关闭的**：「assuming the host application does not define an unbounded type」，且「an implementation **may allow clients to disable this check**」。→ 任何「保证终止」的承诺都要问「谁会破坏它」。〔S67〕
21. **Dhall 的 totality 不等于「快」，也不等于「无副作用」**：官方承认「there are some **short pathological programs that take longer than the heat death of the universe** to evaluate」，且通往外部世界的三条路全部是 import（文件 / HTTP / 环境变量）。〔S66〕
22. **CEL 把「非图灵完备」写成卖点**：求值在**线性时间**、**无副作用**、**非图灵完备**，因此可以「用 Z3 等 SMT 求解器证明所有输入的正确性」，并比等价的沙箱化 JavaScript 快**数量级**；其成本结构是「验证贵一次、求值几乎免费」。〔S64〕
23. **Semgrep 把「已知失败」写进了规则测试的注解**：`# ruleid:`（必须命中）/ `# ok:`（必须不命中）**参与** pass/fail；`# todoruleid:`（**已知漏报，将来应命中**）/ `# todook:`（**已知误报，将来应不命中**）则被官方**排除在失败计算之外**（"automatically avoid failing"），因此**永不 fail、翻转也不告警**——它是**登记簿**。夹具位置由规则文件名 + 声明语言推导（`rule.yaml` ↔ `rule.py`），不是写在规则文件内。〔S68〕
23b. **「会响的棘轮」只有 ESLint bulk suppressions 这一种形态**：按 (规则, 文件) 记 count，**超出即 fail**，失效条目告警 + `--prune-suppressions` 收口；官方明确接受「宁可多报不去猜」。→ **「冻结存量告警、新增即拦」应学 ESLint，不是学 Semgrep。**〔S26/policy-dsl P26〕
24. **Rego v1 的破坏性语法迁移走完了「三步 + 三年」**：`import future.keywords`（opt-in）→ `import rego.v1`（双兼容窗口）→ OPA 1.0 设为全局默认；配套 `opa fmt --rego-v1` / `opa check --rego-v1` / Regal lint，且 lint 规则在 1.0 后**自动 disable**。即便如此，仍出现真实生产破坏，止血手段是**把 runtime 版本钉到 0.61.0**。〔S61/S62/S63〕
25. **Soufflé 证明「声明式规则可以被编译到与手写实现竞争的性能」**：通过把 semi-naive 求值重新解释为 partial evaluation + staged compilation，把 Datalog 规格合成为单体 C++，论文称「competitive with state-of-the-art handcrafted tools」；下游承载了 DOOP（Java 指针分析）、DDISASM、Gigahorse 等重型分析。〔S70/S71〕
26. **OPA 的可解释性有三层，最容易被忽略的是「可重放」**：`--explain` 给出操作级 trace（Enter/Exit/Eval/Unify/Fail/Redo + 行号 + 缩进）；decision log 用 `decision_id`/`trace_id`/`span_id` 做审计关联，用 `masked`/`erased`（JSON Pointer）做敏感字段治理，用 `nd_builtin_cache` 缓存非确定性 builtin 的输入输出以支持重放。〔S59/S60〕

> 说明：清单实际列 26 条（超出要求的 12 条），其中第 15 条已按 S27 修正 Gleam 的过期数据；第 19–26 条为追加的第 8 方向。

---


## 10. 存疑 / 单一来源清单（不要直接引用，或必须加限定语）

| # | 存疑项 | 问题 | 建议 |
|---|---|---|---|
| D1 | 「clox 比 jlox 快 N 倍」的具体倍数 | 官方书未给统一数字；S02/S03 均为**个人项目自测**，机器/负载不同，zoo 项从 11.7x 到 16x 不等 | 引用时写「社区实测在 2x–16x 区间，取决于负载类型；数值运算约 2x，OOP/属性密集 10x+」 |
| D2 | 「jlox 比 C 慢 144 倍」 | 出自 CSDN 转述文章，无测量口径、与 S02/S03 数据（jlox vs clox 约 2–16x）明显矛盾，疑为误译或把「比 C 慢」与「比 clox 慢」混同 | **不引用** |
| D3 | 各教程的 LOC（如 Crafting Interpreters 两遍实现的行数） | 未找到权威行数统计 | **不引用**；改用 S04（QBE 14k / cproc 8k / LLVM 10M）与 S07（Roc 464K）作规模锚点 |
| D4 | 后端横向对比表中的具体百分比（Cranelift 60–70%、QBE 70%、MIR 50–60%、TCC 30%） | S06 为二手汇编，作者自称「informal，作者主张 + 社区基准」 | 只引「量级」，或改用 S04 的 BearSSL 实测（73% 运行性能 / 380% 编译性能） |
| D5 | Zig「11 年无 1.0」「拒上亿美元投资」「67 万美元基金」 | S32 全为二手技术媒体/自媒体，无一手出处 | 只引「Zig 到 2026 年仍无 1.0、且官方文档仍在 0.17.x」这一可从 ziglang.org 直接验证的事实；金额**不引用** |
| D6 | Hylo 编译器「~50k LOC」 | 二手估算，未见官方数字 | 改为定性描述「Swift 实现、依赖 LLVM 20、标准库数千行」 |
| D7 | Mojo「2026 年有 1.0.0b1」 | 来自 Wikipedia 镜像，版本号需以 modular.com changelog 复核 | 定稿前替换为一手 |
| D8 | Swift「1.0 到 ABI 稳定用 5 年」 | 转述自中文媒体，原始应为 swift.org "Swift 5 Released" 博客 | 定稿前替换为一手博客 |
| D9 | Zig spec 三层结构的原文 | 通过镜像站点（gitgost）读取 | 定稿前访问 github.com/ziglang/zig-spec 原仓库复核 |
| D10 | Wasmtime 用 OCaml 参考解释器做差分 fuzz 的实现细节 | 经二手技术博客转述 | 定稿前以 docs.rs 的 `wasm-spec-interpreter` 或 Wasmtime 仓库 `crates/fuzzing/` 复核 |
| D11 | 「错误信息质量影响采用率」 | **实证研究结论互相矛盾**（S39 无显著 vs S40/S41 显著 vs S42 综述称 inconclusive），且全部研究都是**新手教学场景**，没有「语言采用率」层面的证据 | **不要写「错误信息决定采用率」**；改写为「错误信息是新手唯一反馈来源，质量差构成明确障碍；增强效果在实证上不稳固，取决于增强内容与度量方式」 |
| D12 | Test262「50,000+」与 Porffor「48,381」 | 口径不同：前者是「test files 数」（截至 2025-05，含新增），后者是某次运行统计的用例数 | 引用时注明口径与时间点，不要混用 |
| D13 | 「CST 优于 AST 做 formatter」 | 未找到权威论文，属工程惯例 | 表述为「主流实现（rowan / tree-sitter / Roslyn 系）采用 lossless CST」，不做因果断言 |
| D14 | 「Rego 是 Datalog 子集 → 用户函数不可自递归 → 求值必然终止」这条因果链 | **这是抓取代理的推论，不是 OPA 官方逐字表述**。`docs/philosophy` 与 `docs/policy-language` 两页都**没有**出现 "Turing" / "decidable" / "termination" 等词 | 要么去掉因果链只引「inspired by Datalog」，要么定稿前在 OPA 官方 issue / `docs/wasm` / 源码里找到原文 |
| D15 | Rego v1 迁移的三态（RegoV0 / RegoV0CompatV1 / RegoV1）与时间线 | 主要通过中文技术博客读取（其引用了 `ast/ast.go` 常量，但未给出官方 upgrade 文档链接） | 定稿前以 `openpolicyagent.org/docs/v0-upgrade` 复核，尤其「v0.34.0 起逐步引入」这个时间点 |
| D16 | CUE「截至 2026-05 仍无 v1.0」「6,280★」 | 二手快照，星数随时间变动 | 版本状态可引（cuelang.org releases 可验证），星数**不要引用** |
| D17 | 「Bazel 为了 X 特意删掉了 while 和 class」这类表述 | **规范没有给逐条理由**，唯一成体系的理由是「simple → 可并行、无数据竞争」；且 `while`/`class` 的准确身份是「保留字但不在文法中（reserved as possible future keywords）」 | 必须改写为规范原文，或写「刻意不给语法」；**不要编造 Bazel 的设计动机** |
| D18 | OPA 的「partial evaluation」 | `docs/philosophy` 与 `docs/policy-language` 均未展开；仅 policy-language 的 `compile` 注解处间接提到「Compile API when generating data filters」，`docs/wasm` 说明 Wasm 目标是「a planned evaluation path」 | 若要写 partial evaluation，应引 Compile API / data filtering 的具体文档，不要引「OPA 用 partial evaluation 做 XX」这类泛论 |
| D19 | **Sentinel（HashiCorp）** | **本轮完全未取得一手资料**（任务点名但未检到可靠来源） | **列为缺口而非结论**；如需，建议单独补检 hashicorp/sentinel 文档与「Sentinel 仅内嵌于 HashiCorp 产品、无法离线独立运行」的相关说明 |

---

## 11. 来源覆盖度小结

**总量**：本包共收录 **73 条素材（S01–S74，编号在 8.3/8.4 处按主题插入故非严格顺序）**，去重后约 **60 个独立来源 URL**，覆盖 **8 个方向**（第 8 方向为追加，权重最高）。一手来源占全部条目约 **60%**（官方文档 / 规范流程 / 项目仓库 README / 同行评审论文 / 会议幻灯片），第 8 方向一手占比更高（OPA / CEL / Starlark / Soufflé / Semgrep 均有官方原文）；二手转述集中在 Zig、Swift、Perl 6、Rego v1 迁移四处（已全部在存疑清单标注）。

| 方向 | 素材数 | 覆盖评价 | 缺口 |
|---|---|---|---|
| 1. 实现路径与工作量 | S01–S09（9） | **充足**。有 clox/jlox 倍数、QBE vs LLVM 的 LoC 与实测、Roc 重写的完整前后对照、三条「别自举」的一手证词 | 缺 **JIT / 增量编译 / 多后端一致性** 的数字；缺「转译到 C/JS 的性能与体积代价」的定量对照（仅有 Gleam/Vala 的定性证据） |
| 2. 规范与一致性治理 | S10–S25（16） | **最充分**。TC39 / Wasm / Go / Rust / CPython / Zig 六套机制全部拿到一手原文，且都有「防漂移」的具体机制描述 | 缺 **Rust RFC 流程本身**的原文（只拿到 Edition 与 crust 测试治理）；缺 **Swift Evolution review 流程细则**（只拿到提案仓库）；缺 **C++ / WG21** 这条最老的「规范 vs 实现」路线作为对照 |
| 3. 新语言样本 | S26–S32（7） | **充足且有硬数字**。Gleam / Roc / Mojo / Hylo / Inko / Zig 六门，含起止年、实现语言、是否自举、是否重写 | 缺 **Borgo**（任务点名但未检到可靠一手资料）；Rust 早期（2006 OCaml → 2011 自举）只有二手年表，未取一手史料；**LOC 量级**只有 Roc 与 Hylo 有（Hylo 待核） |
| 4. DSL / 宿主内实现 | S33–S36（4） | **基本够**。Lark（最小 Python 路径）、tree-sitter（编辑器级）、rowan/logos/chumsky（Rust 最小组合）、cproc（前端规模校准） | 缺 **ANTLR**（ALL(*) 算法与 grammar 生态）、**pyparsing / PLY / textX** 的直接来源；缺 **nom vs chumsky** 的横向对比数据 |
| 5. 工具链最小集 | S37–S44（8） | **够**。LSP（pygls 一手 + tower-lsp 提及）、DAP（一手规范 + 最小实现集）、错误信息（4 篇同行评审，含结论冲突）、CST vs AST、包管理（Roc/Gleam 对照） | 缺 **包管理器/模块解析的独立来源**（目前借 Roc FAQ 与 Gleam）；缺 **REPL** 的任何专门素材（任务点名，未专门检索）；缺 **formatter 幂等性/可配置性**的权威论述 |
| 6. 多重实现一致性 | S45–S49 + S54（6） | **强**。有 Wasm 参考解释器差分、Wasmtime 平台×后端矩阵、Comfort 158 bug、移植 vs 差分 59 bug、AccuOracle 假阳性 >90%、Test262 88% 天花板 | 缺 **LLVM lit / FileCheck** 的具体机制原文；缺 **Go `testdata` 目录约定**的一手说明；缺 **`--bless` 之外的第二代棘轮工具**（如 `insta`、`trybuild`、`expect-test`）的对照 |
| 7. 反面教训 | S50–S54（5） | **够且有一手复盘**。Inko 十年（一手，最系统）、Perl 6 十五年（含负责人访谈）、Roc 架构缺陷重写（一手）、Hylo 二次重写、Test262 天花板 | 缺 **生态冷启动失败**的专门案例（如 Elm 的治理争议、ReasonML→ReScript、Dark lang），本包只能用 Gleam 的「1.1% 受访者大量使用」与「规模差距 1 个数量级」间接说明 |
| **8. 策略/规则语言（权重最高）** | S55–S74（19） | **充分，且形成了完整光谱**。OPA/Rego（含 v1 迁移与真实破图）、CEL、Dhall、Starlark、CUE、Nickel/Pkl、Semgrep、Soufflé/Doop，七个样本 + 4 条可解释性路线 + 5 种嵌入形态对照 | 缺 **Sentinel**（0 来源，任务点名未达成）；缺 **Jsonnet** 的一手材料（只在对比文章里作为背景出现）；缺 **Rego 学习曲线的量化数据**（只有 Permit.io「200+ 开发者中 >50% 从未用过任何策略语言」这一条二手转述）；缺 **「规则数量增长后如何组织」**（策略库分层/命名空间）的任何素材 |

**明确的方法论缺口（建议主理人知悉）**
1. 本包**没有拿到任何关于「棘轮机制」的学术命名或论文**。文中的「baseline 棘轮」是从 Go API 文件、rustc `--bless`、Crater、Wasm phases 四套工业实践**归纳**出来的，不是引用来的概念。若报告要用这个词，应标注为「本文归纳」。
2. **「冻结存量告警、新增即拦」这个具体形态（warn 存量 / error 增量）在公开资料中没有找到直接的工业先例**，但**第 8 方向找到了两个高度接近的落地形态**，建议报告改用这两条而不是自造概念：
   - **ESLint bulk suppressions（会响的棘轮）** —— count 超出即 fail、失效告警、`--prune-suppressions`（S26 / `policy-dsl.md` P26）。这是**最接近「冻结存量、新增即拦」的工业先例**。
   - **Semgrep 的 `# todoruleid:` / `# todook:`（不响的登记簿）** —— 把「已知漏报 / 已知误报」具名登记，但**被排除在 pass/fail 之外**，翻转时不会告警（S68）。登记 ≠ 拦截，别混用。
   - **OPA 的 v0→rego.v1→v1 三步迁移 + `opa fmt --rego-v1` + Regal lint 自动退场** —— 这是**最完整的「破坏性变更不破坏」流程**（S61/S63），并在真实世界仍造成破坏、需靠 runtime 版本钉住止血（S62），恰好说明「没有 per-policy 版本声明就只能靠平台钉版本」。
3. 第 8 方向的核心结论之一是**负面的**：**「非图灵完备」并不能自动换来「判据可解释」**。CUE 是决定性的反证——它非图灵完备、保证终止，但合一失败只产出 `⊥` 加一个位置，「deeply nested incompatibilities can be hard to triangulate」（S73）。→ 报告不应把「非图灵完备」当作可解释性的充分条件。
4. 第 8 方向的另一个关键取舍是**嵌入形态与零依赖互斥**：WASM 插件路线必须引入 wasm 运行时（opa-py-wasm 的唯一运行时依赖就是 `wasmtime`，且**不在运行时编译 Rego**，要求构建期有 OPA 工具链）（S57/S58）。→ 在「门禁离线可跑、零第三方依赖」约束下，**纯 Python 解释器是唯一自洽解**，报告应据此排除 CLI/WASM/crate 三条路。
5. 全部检索在 **wigolo 不可用**的条件下完成，单主题独立来源数达到约 60 个但**深度受限于前 2–3 页结果**；第 8 方向明确未达成的是 **Sentinel**（0 来源）与 **Jsonnet 一手材料**。若需要补检，优先级建议：Sentinel → Jsonnet → Rego 学习曲线量化 → 策略库分层组织。
