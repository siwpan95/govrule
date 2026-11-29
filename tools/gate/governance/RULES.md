# 治理规则 → 机械保障（RULES.md）

> 生成物，由 `allin-governance 2.5.17` 于 2026-11-29 10:27:47 +0800 写出。
> **改规则改这里，改判据改 `gates/` 下的脚本与它的自检用例。**
> 两者必须一起改：`g00-meta` 会拦住「注册了但没写进本文件」的门禁。

## 一、门禁契约

`registry.json` 里登记的每个门禁，必须同时满足下面五条，否则 `g00-meta` 变红：

| 条款 | 判据 |
| --- | --- |
| 注册完整 | 条目含 `id`/`title`/`script`/`tier`/`rules`/`platforms`/`requires`/`selfcheck` 八个字段 |
| 脚本存在 | `script` 指向的文件**在仓内**（这条保证了「注册表不是愿望清单」） |
| 契约完整 | `--help` 必须列出 `--selfcheck` `--quiet` `--baseline` `--no-baseline` `--write-baseline` `--list-all` |
| 自证有效 | `--selfcheck` 退出 0，末行含 `SELFCHECK {"caught":N,"clean":M,"misreports":K}`，要求 `N≥1`、`M≥1`、`K==0` |
| 规则可溯 | 门禁 id 出现在本文件 |
| 缺口可解释 | 编号缺口除内置白名单 `g02` 外，必须在 `registry.json` 顶层的 `declared_numbering_gaps` 逐条声明 `number` + 非空 `reason`；声明必须真是缺口、不得重复，否则 `g00-meta` 判红 |

**退出码词汇（全部门禁统一）**：`0` 干净 · `1` 基线之外的新阻断 · `2` 用法错误 ·
`3` 环境错误（缺解释器、缺 git 工作树等）。

> 本套装是治理全套的**子集**：`g14`~`g19` 判的是 `allin` 中枢专属载体，
> 不随通用套装出厂，编号缺口已随 `declared_numbering_gaps` 带理由声明。
> 「未声明」不是「允许」—— 门禁不会因为你是子集就放松编号判据。

**SKIP 不是通过。** 跑不了的判据必须打印 `SKIPPED (not a pass)` 并计数，
不得静默返回 0 —— 这是这套系统里最容易被破坏、也最值钱的一条。

## 二、已注册门禁（14 道）

| 门禁 id | 判据要点 |
| --- | --- |
| `g00-meta` | 逐条校验注册表契约、让每道门禁自证、核对 RULES.md 收录 —— 门禁的门禁 |
| `g01-paths` | 机器相关的绝对路径：父目录不存在的死路径、写死本机盘符或用户目录 |
| `g03-credentials` | 凭据泄漏：私钥块、厂商令牌形态、URL 里的 userinfo、`.git/config` 全文 |
| `g04-push-evidence` | 远端同步只由 `git ls-remote` 判定；分叉才阻断，本地领先只记账 |
| `g05-hygiene` | 根三件套、`.gitignore` 凭据面、产物/字节码入索引、超阈值大文件 |
| `g06-numbering` | 序号文件必须连续；中英配对文档的列表形状必须逐项相等 |
| `g07-doc-freshness` | 自称「事实源 / 快照」的文档必须在开头带观测时点 |
| `g08-deletion-evidence` | 一次提交删了文件，必须附「功能面 × 接任者」对照表 |
| `g09-python-hygiene` | 文本 I/O 必须显式 `encoding=`；非 raw 字符串里的盘符转义伪影 |
| `g10-failloud-probe` | 喂一个不存在的 root，必须非 0 退出且有报错 —— 禁止静默通过 |
| `g11-undef-names` | AST 找出「读了但全文件从未定义」的名字 |
| `g12-integrity` | `HEAD` 可解析，且可达对象逐个可读（`--deep` 追加连通性检查） |
| `g13-docs-only` | `docs/` 只放文档扩展名；脚本、二进制、可执行位一律阻断 |
| `g20-facts` | 机器事实源与实况对账（Windows 专属，其他平台记 SKIP 而非通过） |

## 三、未随套装出厂的门禁

不是漏发。下面这些判的是 `allin` 这个仓自己的资产，搬过来只会让你的仓第一天就红：

| 门禁 id | 为什么不随套装 |
| --- | --- |
| `g14-preset` | 判 allin 的 DSH preset 载体（`GOVERNANCE:BEGIN/END` 段与插件序列），别的仓没有对应物 |
| `g15-docs-contract` | 判 allin 文档枢纽的四分类与 ASCII 别名，属本仓文档契约 |
| `g16-skill-preset-parity` | 判 allin 的三处治理载体互相对齐，属本仓多载体一致性 |
| `g17-registry` | 判 allin 的发布区 registry 与分级索引，属本仓资产台账 |
| `g18-exceptions` | 例外台账判据，**需要 PyYAML**；本包承诺零运行时依赖，故默认不发 —— 加 `--with-exceptions` 可一并生成 |
| `g19-docs-refs` | 判 allin 文档里的路径引用是否可解析，依赖本仓目录结构 |

要加自己的门禁：脚本放进 `gates/`，在 `registry.json` 里加一条（八个字段齐全），
再在本文件加一行。`g00-meta` 会立刻替你验一遍它是否真的能自证。
