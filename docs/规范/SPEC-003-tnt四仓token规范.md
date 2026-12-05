# SPEC-003 tnt 四仓 token 规范 v0

> **编号** SPEC-003 ｜ **效力** 规范 ｜ **状态** 生效
> **生效** 2026-12-05 ｜ **最后修订** 2026-12-05 ｜ **适用面** 四仓跨仓数据引用、registry 与复算纪律
> **承载体** `govrule token compute / verify / resolve`（`govrule/tnt.py`）；registry 主体归 `agent`（T1）
> **引用格式** SPEC-003 §N

---

## 0. 一句话

**跨仓引用一律写 tnt token：算法进标识符、size 进契约、内容留源仓 git；registry 归 agent 且 agent 自受检。**

## 1. 定义与定位

tnt token = 四仓间流通数据的**最小寻址单元**。一个 token 承诺：给定 `digest` + `size`，从 `source` 解引用得到的字节与摘要**逐字节一致**。

- 术语消歧：tnt 与 LLM token、JWT token、fencing token（agent/tasks.py）**无关**——所有 schema 字符串带 `tnt/` 前缀，见词必查本规范。
- 定位：token 层是 **数据面协议**；SPEC-002（通用域拓展）是 **执行面计划**。两者在 P1（docs 域试点）汇合：Adapter 的 ObjectRef 自带 digest 字段，即本规范的 token。
- 三角角色（2026-12-05 定调）：`agent`（顶点控制面 + registry 宿主 + 自受检）→ `allin`（事实源，allin-governance 是其内核形态）→ `govrule`（判据解释权单点）。

## 2. token 格式 v0

```yaml
schema: tnt/token/v0
domain: repo|docs|release|asset|contract|control   # 对齐 SPEC-002 §3.2；control = agent 自身治理面
kind: rule|fact|evidence|verdict|contract|capability|kb-record|baseline|bom|receipt|datum
digest: "sha256:<64hex>"     # 算法显式进值
size: <int>                  # 字节数，双闸之一
shape: file|dir-set          # v0 落地即有：单文件 / 目录集合清单
id: "<repo>:<path>#<digest12>"        # 发现用名称（可变、可读）
source: "<repo>@<commit>:<path>"      # 源指针；commit 可为空（空 = 不冒充可历史复算）
revision: "<version>"        # data 类 token 必带（对齐 REC-077：data 带 revision）
```

### 2.1 digest 口径（一次定死）

| 对象类型 | digest 口径 | 说明 |
|---|---|---|
| 单文件 | `sha256(文件字节)` | 与 evidence / GENERATED.json 现口径一致 |
| 目录/集合 | `sha256("count:<N>\n" + 排序后的每行 "<rel> <digest> <size>")` | 学 Git tree「父摘要由子摘要列表构造」；count 头行防拼接歧义 |
| git 对象指针 | **不作 digest**，只作 `source` 的 commit | Git OID 算法不在字符串里（反面教材：git hash-function-transition 的迁移之痛） |

**eol 纪律**：digest 按**工作树字节**算，strict verify 从 git 取回必须逐字节一致 —— 发 token 的仓 `core.autocrlf` 必须 `false`（入库字节 = 工作树字节）。Windows 默认 `true` 的仓双路径必然漂移，先修配置再发 token。

**三条纪律**：

1. digest 从字节算，**禁止手填**（in-toto 按 digest 匹配；SPEC-007 §3「机器现场读取」同款）；
2. token 只发**跨仓流通单元**，仓内文件不 token 化（粒度纪律；registry 条目数进度量，增长异常即复盘）；
3. 内容本体永远留源仓 git（git 即内容寻址存储），token 是引用不是拷贝，**副本只是缓存**。

### 2.2 commit 锚定语义（易误解，先写死）

token 的 digest 锚定**算 token 那一刻的字节**，source.commit 锚定**那一刻的 HEAD**：

- 内容此后被改但未提交 → strict verify 取 commit 字节 = 旧 digest → **exit 0 是正确语义**（证据锚定 commit，不锚定漂移中的工作树）；
- 内容被改并提交 → token 指向旧 commit 仍 exit 0；指向新 commit 而 digest 未更新（造假/对象改写）→ **exit 1**；
- 没有合法 commit 锚点的 token（source commit 为空）→ strict verify **exit 2**：不冒充可历史复算。

## 3. registry 契约（取消特权的落地条款）

registry 落 `agent` 仓（2026-12-05 全哥拍板「registry 放 agent，这波就叫取消特权」）：

- 路径：`agent/tnt-registry.yml`，**append-only，只增不改**；作废用 `status: superseded` + `superseded_by`，不删条目；
- **agent 同时是被治理方**：`agent.contract.yml` 加受检条款（owns 增「tnt registry」）；govrule 新增判据 `agent.registry-boundary`：registry 存在、schema 合法、append-only（git 历史里旧条目未被改写）、每条 active token 的 digest 在 source 仓可重算 —— **agent 自身进入被审判据覆盖**；
- registry 门禁四查（学 SPEC-007 §4）：存在性 / schema 合法 / digest 可重算 / append-only；
- 签名：v0 明文 + digest 门禁；Ed25519 签名随 T3（复用 govrule identity.py 信任根）。

## 4. 四仓角色

| 仓 | 三角位置 | tnt 角色 |
|---|---|---|
| agent | 顶点控制面 | registry 宿主 + 自受检对象（control 域 token 的源） |
| allin | 事实源 | fact / 判据文本 token 的源（PAP 侧） |
| allin-governance | allin 的内核形态 | capability / baseline token 的源；source 挂 governance 仓，逻辑归属 allin 节点 |
| govrule | 判据边 | rule / verdict / evidence token 的源 + `token verify` 复算执行者 |

## 5. `govrule token` 子命令（v0 范围）

```
govrule token compute <path> --repo <仓本名> --domain <d> --kind <k>
        [--commit <c|空串>] [--revision <r>] [--json]
        # commit 缺省取 HEAD；传空串则 source 不带 commit
govrule token verify <token.json|-> [--repos-root <四仓锚点根>]
        [--repo-root <NAME>=<PATH> ...] [--strict] [--json]
govrule token resolve <id> --registry <tnt-registry.yml>
```

退出码：`0` 一致 / `1` digest 或 size 双闸不一致 / `2` 用法或环境错（fail-closed，不回落猜路径）。

- verify 默认宽检：优先 `git show <commit>:<rel>`，取不到（未 fetch / 空 commit）回落工作树并在输出标注 `resolved_from: worktree`；
- `--strict`：必须 git 取回成功，否则 exit 2 —— 复算历史证据专用；
- **v0 的 verify 只支持单文件 token**；目录 token（`shape: dir-set`）复算属 T1，verify 显式 exit 2 拒绝 —— 诚实优于假装；
- resolve 读 yamlite 子集的 registry；文件缺失 / 未命中 / 同 id 重复均 exit 2。

## 6. 与既有机制的关系

| 机制 | 关系 |
|---|---|
| SPEC-002 Adapter Protocol | P0 签名吸收 tnt：ObjectRef 的 digest 字段升级为完整 token（本规范即其格式） |
| govrule digest_version | 沿用为 token 分代机制；算法升级（如 sha3）= 新 digest 前缀，旧 token 不改写 |
| SPEC-007 BOM | T3 时 BOM 升 token 级（产品版本内嵌四仓根 token）；仓级 commit 字段保留作粗粒度回滚 |
| kb（govrule/kb/v1） | record 已带 digest，T1 起注册为 kb-record token；双份落盘在 T2 单源化 |
| agent wiring | T1 起 doc 边升级 token 边：引用别仓数据必带 digest 断言 |
| 14 文件副本（GENERATED.json） | T2 退役：改 digest 引用 + 按需取回，fail-closed |

## 7. 验收判据（T0，全部机械可判）

1. 同一文件双路径（git commit 取回 / 工作树直读）digest 一致 —— `tests/test_tnt.py` 覆盖；
2. `token verify` 对篡改内容 / 伪造 digest / size 不符 exit 1；对 strict 缺 commit / commit 不存在 / 仓根缺失 exit 2 —— 负向夹具 10 类全覆盖；
3. 规范入 `docs/规范/`（本文件）且 INDEX 登记（g15 双射）；
4. 四仓各至少 1 个真实文件试点算 token 且可复算（rule / contract / capability / fact 各一，输出进本仓 docs/记录 的 T0 实测笔记）;
5. govrule 自跑 `run --rules rules --root .` 零新增 blocking；全量 pytest 绿。

## 8. 风险与停止条件

| 风险 | 对策 |
|---|---|
| token 粒度失控（万物皆 token） | 纪律 2 写死「只发跨仓流通单元」；registry 条目数进 SPEC-002 §9 度量 |
| registry 单点漂移 | append-only + 门禁四查 + agent 受检（§3） |
| eol 漂移让双路径 digest 不一致 | §2.1 eol 纪律；`token verify` 双闸本身就是检测器 |
| 旧 commit 锚定被误读为「改了内容还能绿」 | §2.2 先写死语义；verify 输出带 resolved_from |
| 与 SPEC-002 P0 时序冲突 | T0 先行（本规范），P0 的 Adapter 签名直接引用 §2 格式 |

**停止条件**：`token verify` 在四仓任一真实文件上双路径不可复算 → 停，先修口径再继续。

## 9. 参考

| 来源 | 用于 |
|---|---|
| OCI Image Spec v1.1（opencontainers/image-spec） | descriptor 三必填（mediaType/digest/size）；subject + Referrers |
| IPLD CID spec（github.com/ipld/specs） | 算法进标识符（multihash 码表习惯） |
| Git hash-function-transition（git-scm.com） | 反面教材：算法不进标识符的迁移之痛 |
| Bazel Remote Caching（bazel.build） | digest+size 双校验；miss 回退本地 |
| Unison（unison-lang.org） | 语义层引用：依赖以哈希引用 |
| 本仓一手材料 | REC-077（§3 证据结构、§3.4 复验六步）、SPEC-002（§3.2 ObjectRef）、docs/历史/四仓现状深度分析报告-2026-11-29（P3/P4/P9 靶点） |

> 配套调研：`docs/记录/` T0 实测笔记（四仓试点输出，T0 验收后入库）。
