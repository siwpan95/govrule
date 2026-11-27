# govrule

治理规则 DSL：把「判据」写成可读的规则文件，跑出**四值**结论、**可读证据**与**基线棘轮**。

> 定位：不是编译器框架，也不是通用策略引擎。只解决一件事——
> **让「没跑」「跳过」「判不了」不再长得像「通过」。**

## 为什么需要它

原有门禁是 20 个 Python 脚本，7,434 行判据 + 2,699 行共享管道 + 1,550 行自证夹具。
管道（枚举、读取、基线、报告、夹具沙箱）占了 79%，每写一条新判据都要重付一次。
把管道固化进语言，判据就只剩「选什么、抽什么、断言什么、为什么红」。

## 四个不变量

**1. 四值，不是布尔**

```
Verdict = Pass | Fail | Skip | Unknown
combine(a, b) 取最坏（Fail > Unknown > Skip > Pass）
空集 → Skip；全 Skip → exit 3；Unknown → exit 3
```

`bool(Verdict.UNKNOWN)` 直接抛异常——不允许 `if verdict:` 把它当假。

**2. 判定集合与显示截断分离**

`--max-findings` 只影响打印。任何为了输出好看而做的截断，一旦进了判据，
就会把「截断」读成「漏报」——这是实测踩过的坑。

**3. 零运行期依赖**

标准库之外一律不引。YAML 自己写子集解析器（`yamlite`），JSONPath 自己写子集（`query`）。
每破例一次，后面每个「顺手用一下」都会跟着破例。

**4. 读不懂就报错，不降级**

读错一份台账会给出**确定但错误**的结论，比判 UNKNOWN 危险。
所以锚点、别名、合并键、tab 缩进、递归下降查询一律显式拒绝。

## 快速开始

```bash
govrule check --rules rules                          # 静态检查：规则本身写对了吗
govrule run   --rules rules --root .                 # 四值判定
govrule run   --rules rules --root . --format sarif  # 给编辑器/扫描平台

# 影子运行：只观察不掌权，台账满 N 次零分歧才谈切换
govrule shadow --rules rules --root . \
  --reference-cmd "python gates/g01_paths.py --root ." \
  --ledger evidence/shadow.jsonl --require 20

# 需要执行命令的规则单独一层，默认不执行
govrule run --rules rules-exec --root . --allow-exec

govrule baseline-write --rules rules --root . --out baseline.txt --reason "冻结存量"
govrule run --rules rules --root . --baseline baseline.txt
```

退出码：`0` 干净 · `1` 有违规 · `2` 用法错 · `3` 不完整（Unknown / 全 Skip）。

## 规则长什么样

文本判据（g01 死根路径）：

```
rule g01.dead-root
code    F-DEAD-ROOT
scope   repo "**/*" exclude ["**/.venv*/**"]
select  each file
extract text-lines(comments)
where   matches(line, /(?<![A-Za-z0-9_])[A-Za-z]:[\\\/][A-Za-z0-9_.~]/) and is-dead(line)
assert  count == 0
evidence cite=line.span expected="仓内相对路径或盘符变量" found=line.text
severity blocking
applies platforms=[nt, posix]
```

结构化判据（文档索引契约）：

```
rule g15.index-bijection
code    F-BIJ-LEFT-ONLY
scope   repo "docs/INDEX.md"
select  each file
assert  bijection(md-links(), files("docs/**/*.md", "docs/INDEX.md"))
severity blocking
applies platforms=[nt, posix]
```

子句只有九个：`scope` / `select` / `extract` / `where` / `assert` / `evidence` /
`severity` / `applies` / `exempt`。没有循环、没有递归、没有函数定义——
**少不是未完成，是判据**：非图灵完备换来「规则不会挂死」「判据可穷举」「解释器零依赖」。

## 内建

**抽取器**

| 名称 | 语义 |
|---|---|
| `text-lines(comments, fences)` | 逐行抽取；可剔除注释行 / 围栏块 |
| `filename()` / `file-meta()` | 文件名 / 文件元数据（`line.size`） |
| `md-links()` | Markdown 链接，归一化为仓内相对路径 |
| `md-commands()` | 代码段里的命令目标（`node src/a.mjs` → `src/a.mjs`），两种基准都试 |
| `text-lines(base64)` | 先 base64 解码再逐行判；只解一层，命中标记 `decoded:base64` |
| `files(模式, *排除)` | 文件清单 |
| `yaml-query(模式, 查询[, basename])` | 按路径查询取值 |
| `siblings()` | 发布区里的 git 工作树（唯一越出仓根的读取） |

**断言**

| 名称 | 语义 |
|---|---|
| `count == N` | 计数 |
| `bijection(左, 右)` | 单射 + 双向差集，三向诊断 |
| `paired_shape(后缀[, "numbering"])` | 双语文档结构形状 |
| `all_resolve(...)` | 每个链接 / 命令目标存在 |
| `all_match(抽取, /re/)` | 每个对象命中模式 |
| `yaml_ok()` / `yaml_fields(...)` / `yaml_expiry(...)` | 台账可解析 / 字段完备 / 未过期 |
| `yaml_expect(路径, 查询, /re/)` | 深层取值必须匹配 |
| `same_block(源, 副本[, 标记])` | 受管文本块逐行一致（去缩进） |
| `covers(全集..., 必含)` | 单方向覆盖 |
| `python_ok()` / `imports_resolve()` | 语法与导入可解析 |
| `command_ok(...)` / `command_fails(...)` | 命令退出码（需 `--allow-exec`） |
| `path_exists(绝对路径)` | 机器事实 |

## 三道闸门

| 阶段 | 命令 | 作用 |
|---|---|---|
| 写规则时 | `check` | 域 / 名 / 型 / 码四类错误在提交前暴露 |
| 跑规则时 | `run` | 四值判定 + 证据 + 退出码 |
| 换实现时 | `shadow` | 与参照实现比 `(path,line)` 与退出码，台账满 N 次零分歧才允许切换 |
| 改规则后 | `selftest` | 证明每条判据在**坏输入**下真的会红（见下） |

### 规则自测

```bash
govrule selftest --cases selftest/cases.yml
```

每条 invalid 用例造一个临时仓，断言：判定必须是 `FAIL`、必须出预期诊断码、（给了 `line` 时）必须落在该行。
每条 valid 用例（`expect: pass`）断言不误报——没有它们，规则只会越加越红。
`--require-all`（默认开）要求每条规则都有用例，否则在 `skip_rules` 里写明理由。

防空跑：空用例 / 规则找不到 / 样例没被扫到（`scanned == 0`）一律算失败——
「零用例即通过」是这类工具最常见的假绿。

> 夹具里的坏串写占位符（`${DRIVE}` / `${TOKEN_PREFIX}`），只在临时仓里展开：
> 否则本仓自己的 g01/g03 会把夹具当违规。**注意门禁扫的是已提交内容**，改完夹具要先提交再复跑。

`shadow` 的判据是：**零未解释漏报 + 至少 N 个「有实据」的仓**。

- 漏报（参照抓到、我们没抓到）必须对应 `evidence/shadow-classes.yml` 里登记过的差异类；
  多报不算漏报，但会记录——我们比参照更严不是安全问题。
- **空跑不算证据**：两边都没命中的记录只入账、不进分母。这跟「零对象不等于零违规」是同一条原则。
- **参照侧跑不起来要作废**：ENV 故障 / 超时记作 `void`，绝不能当成「零分歧」——
  这是这套机制最容易自欺的地方，0.13.0 之前确实犯过。
- 退出码参与比对：命中数相同但退出码不同，说明控制流不一致。

```bash
govrule ledger --require 10        # 放行判据总览
govrule shadow ... --note class:LIVE_MACHINE_PATH   # 登记差异类
```

## 实测（不是自评）

| 项 | 数字 | 方法 |
|---|---|---|
| YAML 子集覆盖 | 278 份真实台账 | 三仓全扫；与 PyYAML 差分：264 取值一致，6 份仅 1.1 `on:` 语义差异，8 份 PyYAML 拒收 |
| 文档索引双射 | 自身仓 15 份文档 | 规则先抓出 10 条未登记，补登记后转绿 |
| 注册表覆盖 | 78 个 git 工作树 | 与公共核 g17 报出的「78 已登记」一致 |
| 治理段副本 | 68 行 × 3 份 | 源 ⇄ bundle ⇄ 归档逐行一致 |
| 判据反例 | **12 例** | `selftest`：每条规则都有一组故意写坏的样例，且都能红 |

## 覆盖率：17/20

可表达：g01 g03 g05 g10 g12 g13 g15 g16 g17 g18 g19（✅）；
g00 g04 g06 g07 g09 g14（◐，需 `--allow-exec` / 网络 / 无双语料 / 仅结构面）。

**明确不做**：

- **g20 机器事实**：需要把**行内正则捕获的路径**拿去查文件系统，而 `matches` 只返回布尔，
  没有捕获绑定。这是语言特性（let-binding），不是加断言能补的。
- **g08 删除留证**：「什么算留证」没有客观定义，容易做成误报机器。
- **g11 未定义名字**：需要跨文件作用域分析；误报一次的门禁会被关掉。

## 已知缺口

- `is-dead` 是本机视角：A 机判「死」的路径，B 机可能存在。
- `same_block` **不比较缩进**：同一段文本嵌在不同 YAML 层级里会被重排，比缩进就是误报。
- `siblings()` 只列发布区一层，不递归。
- SARIF 只覆盖 finding，不覆盖规则自身的类型错误（那走 `check --json`）。
- 未声明 scope = 不可判定，不是「全部」。

## 许可

MIT-0。
