# CHANGELOG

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
