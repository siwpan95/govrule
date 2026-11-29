# `tools/gate/governance/` —— 可执行门禁

> 生成物，由 `allin-governance 2.5.13` 于 2026-11-29 08:31:32 +0800 写出。
> **这是快照，不是上游镜像**：它不会自动跟随 allin 的更新。
> 升级方式见本文末「升级」。

## 一、怎么跑

```bash
npm run check:governance                        # 全部门禁（= node tools/gate/governance/run.ts --no-profile）
node tools/gate/governance/run.ts --list        # 列出 id / 档位 / 覆盖规则
node tools/gate/governance/run.ts --only g01-paths,g05-hygiene
node tools/gate/governance/run.ts --tier P0     # 只跑 P0 档（适合 pre-commit）

# 单跑一道（不需要 Node；门禁本体是纯 Python）
python tools/gate/governance/gates/g05_hygiene.py
python tools/gate/governance/gates/g00_meta.py --selfcheck    # 证明它还能抓到注入的缺陷
```

**依赖**：`npm run check:governance` 需要 **Node >= 22.18**（原生 TypeScript 类型擦除，
不需要 `tsx`）与 **Python >= 3.9**。门禁本体零第三方依赖，单跑只要 Python。

## 二、第一次跑会看到 SKIP，那是正常的

`SKIPPED (not a pass)` 不等于失败，也不等于通过。新仓常见三条：

| 门禁 | 什么时候会 SKIP | 怎么让它真跑起来 |
| --- | --- | --- |
| `g04-push-evidence` | 还没配远端 | `git remote add origin <url>` 之后 |
| `g12-integrity` | `--deep` 未开（默认只验 HEAD 可达对象可读） | 加 `--deep` 追加 `git fsck --connectivity-only` |
| `g20-facts` | 没有 `docs/事实源/机器/` 台账；或当前不在 Windows 上 | 建台账 / 换 Windows 跑 |

## 三、判定口径

* 只看**被 git 跟踪**的面（`git ls-files`）。没 `git add` 的文件不参与判定。
* 退出码：`0` 干净 · `1` 基线外的新阻断 · `2` 用法错 · `3` 环境错。
* 有基线棘轮：`baseline/<gate>.txt` 里列的存量不阻断，新增即阻断。

## 四、升级

这套门禁是**快照**。升级 = 用新版 `allin-governance` 重跑 `init --force`。
覆盖前先比对 `GENERATED.json` 里的 sha256：

* 你手改过的文件会被列出来，不会静默覆盖；
* 想保留改动，就把它挪成**你自己的门禁**（新 id、新脚本、新注册条目），
  不要改在快照文件里 —— 下次覆盖就没了，而且没人知道判据变过。
