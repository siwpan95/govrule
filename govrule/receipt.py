"""交付回执（receipt）：发布之后，「谁在何时收到了什么」。

对象链最后一环。与 run/flow 的区别：
- run 记录**判定**（我检查了什么、结论是什么）；
- flow 记录**引用与产出事件**（用了哪个 revision、产出了什么）；
- receipt 记录**交付事实**（制品摘要、交付目标、时间、验证方式）——回执不是自吹，
  它必须能被第三方拿制品重算摘要。

三条纪律：
1. subject 的 digest **从制品字节算**，不接受手填；
2. 验证动作（如安装后打印版本）记录**实际输出**，不记录「已验证」这四个字；
3. 回执可签名；信任根由验证者提供（与 identity 同一模型）。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import secrets
import sys
import subprocess
from pathlib import Path

SCHEMA = "govrule/receipt/v3"

#: in-toto Statement v1 的三件套（规范原文：`_type` 恒为这个 URI；`subject` 每项 MUST 带
#: `digest`；`predicateType` 标识 predicate 的类型）。我们的业务字段一律放 `predicate`：
#: 只认 Statement 的工具看得见标准面，看不见私货，也就不必为我们的字段做特例。
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://govrule.dev/attestation/receipt/v3"


def _delivery_status(verifications: list[dict]) -> str:
    """交付状态：由验证记录自动汇总（不手填，手填=自吹）。"""
    if not verifications:
        return "published"
    ok = [v for v in verifications if v.get("ok")]
    bad = [v for v in verifications if not v.get("ok")]
    if not bad:
        return "verified"
    if not ok:
        return "failed"
    return "degraded"


#: 失败模式字典：verification 的 detail 键 -> 标准模式名。
#: 模式名为**跨工具共用词表**（双通道/发布工具都认），不是这次会话的临时命名：
#:   index-lag       索引还没收录（TestPyPI/PyPI 的索引延迟，实测 6-20s）
#:   digest-mismatch 索引里的摘要与本地制品不一致（传错/被替换）
#:   missing-module  发布包缺子包（2.2.0 的 govrule.domains 事故）
#:   upload-reset    上传连接被重置（实测 10054，需重试）
#:   bom-invalid     配置文件带 BOM 被拒（PS 5.1 写配置的经典坑）
_DETAIL_TO_MODE = {
    "not_on_index": "index-lag",
    "digest_mismatch": "digest-mismatch",
}


def _failure_modes(verifications: list[dict]) -> list[dict]:
    """只记**实际观测到**的失败模式；空列表 = 无已知失败。"""
    modes: list[dict] = []
    for v in verifications:
        if v.get("ok"):
            continue
        detail = v.get("detail") or {}
        for key, mode in _DETAIL_TO_MODE.items():
            if detail.get(key):
                modes.append({"mode": mode, "observed": True,
                              "phase": v.get("phase", ""),
                              "evidence": {key: detail[key]}})
    return modes


def body(r: dict) -> dict:
    """业务字段所在层：v3 在 `predicate`，v2 在顶层。

    读侧兼容不是客气：`evidence/receipts/` 里已有的回执是既成事实，
    flow / orders / verify_release 不该因为格式升级就集体失忆。
    """
    pred = r.get("predicate")
    return pred if isinstance(pred, dict) else r


def artifacts(r: dict) -> list[dict]:
    """制品清单（file / bytes / sha256）。v3 在 predicate 里也留一份，供本地复算。"""
    arts = body(r).get("artifacts")
    if isinstance(arts, list):
        return arts
    subj = r.get("subject")
    return (subj.get("artifacts") or []) if isinstance(subj, dict) else []


def receipt_id(r: dict) -> str:
    return str(body(r).get("receipt_id") or "")


def package_version(r: dict) -> tuple[str, str]:
    """包名与版本。v3 在 predicate 顶层，v2 在 `subject` 里（`subject` 是对象不是数组）。"""
    b = body(r)
    pkg, ver = b.get("package"), b.get("version")
    subj = r.get("subject")
    if isinstance(subj, dict):                       # v2：subject 装的是业务字段
        pkg = pkg or subj.get("package")
        ver = ver or subj.get("version")
    return str(pkg or ""), str(ver or "")


def links(r: dict) -> dict:
    v = body(r).get("links")
    return v if isinstance(v, dict) else {}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fetch_index(index: str, package: str, version: str) -> dict:
    """索引侧观测：上传成功后，索引自己说它收到了什么摘要。

    这是回执里唯一**不由发布者填写**的一段——发布者能改本地文件、能改回执，
    改不了 pypi.org 的 JSON（除非整个索引被攻破）。
    """
    if index != "pypi":
        return {}
    import urllib.request
    try:
        with urllib.request.urlopen(
                f"https://pypi.org/pypi/{package}/{version}/json", timeout=20) as r:
            data = json.loads(r.read())
    except Exception as exc:                            # noqa: BLE001
        return {"error": str(exc)[:200]}
    files = [{"filename": u.get("filename"),
              "sha256": (u.get("digests") or {}).get("sha256"),
              "uploaded": u.get("upload_time_iso_8601", "")}
             for u in data.get("urls", [])]
    return {"fetched_at": _now(), "files": files}


def _order_exists(order_id: str, orders_dir: Path | None) -> bool:
    d = Path(orders_dir) if orders_dir else Path("evidence/orders")
    return bool(order_id) and (d / f"{order_id}.json").is_file()


def build(package: str, version: str, artifacts: list[Path], index: str,
          url: str = "", verify_cmd: str = "", actor: str = "",
          order_id: str = "", run_id: str = "", verdict: str = "",
          phase: str = "publish", fetch_index: bool = True,
          orders_dir: Path | None = None, require_order: bool = False) -> dict:
    arts = []
    for a in artifacts:
        p = Path(a)
        if not p.is_file():
            raise FileNotFoundError(f"制品不存在：{p}")
        arts.append({"file": p.name, "bytes": p.stat().st_size, "sha256": _digest(p)})
    if not arts:
        raise ValueError("至少一个制品：没有制品就没有交付")

    verifications: list[dict] = []
    if verify_cmd:
        proc = subprocess.run(verify_cmd, shell=True, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
        observed = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
        verifications.append({
            "phase": phase, "verifier": "local", "target": "installed-cli",
            "cmd": verify_cmd,
            "observed": observed[0] if observed else "",
            "ok": proc.returncode == 0,
            "exit": proc.returncode,
        })

    # 回执要能跨机读：命令里的解释器绝对路径一律写成 <python>（g01 也会拦死盘符）
    if verify_cmd:
        import re as _re
        verify_cmd = _re.sub(r'"?[A-Za-z]:[\/][^"\s]*?python(\.exe)?"?', '<python>', verify_cmd)
        for v in verifications:
            v["cmd"] = verify_cmd

    # 链接校验：手填必然漂移（实测 3 张回执 2 张 join 不上）
    if order_id and not _order_exists(order_id, orders_dir):
        raise ValueError(f"订单不存在：{order_id}（先 order open，再录回执）")
    if require_order and not order_id:
        raise ValueError("缺少 --order-id：交付凭证必须指向一张真实订单")

    observed = _fetch_index(index, package, version) if fetch_index else {}
    if observed.get("files"):
        # 索引说收到什么 vs 本地制品是什么：对不上就是「传错了/被替换了」
        idx = {f["filename"]: f.get("sha256") for f in observed["files"]}
        bad = [a["file"] for a in arts if a["file"] in idx and idx[a["file"]] != a["sha256"]]
        missing = [a["file"] for a in arts if a["file"] not in idx]
        verifications.append({
            "phase": "publish", "verifier": "index", "target": f"{index}-json",
            "cmd": f"GET /pypi/{package}/{version}/json",
            "observed": f"files={len(idx)}",
            "ok": not bad and not missing,
            "detail": {"digest_mismatch": bad, "not_on_index": missing},
        })

    return {
        # 标准面：只放 in-toto 认识的东西
        "schema": SCHEMA,
        "_type": STATEMENT_TYPE,
        # subject 只放 name + digest.sha256：规范明确「按 digest 匹配，与内容类型无关」，
        # 字节数这类私货留给 predicate.artifacts，免得读 Strict 校验的实现被我们绊倒。
        "subject": [{"name": a["file"], "digest": {"sha256": a["sha256"]}} for a in arts],
        "predicateType": PREDICATE_TYPE,
        # 业务面：我们自己要用的全在这里
        "predicate": {
            "status": _delivery_status(verifications),
            "failure_modes": _failure_modes(verifications),
            "receipt_id": _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                          + "-" + secrets.token_hex(3),
            "at": _now(),
            "package": package,
            "version": version,
            "artifacts": arts,
            "links": {"order_id": order_id, "run_id": run_id, "verdict": verdict},
            "delivery": {"index": index, "url": url, "observed": observed},
            "verification": verifications,
            "actor": {"id": actor or os.environ.get("GOVRULE_ACTOR", "unknown"),
                      "identity_kind": "local-ed25519", "verified": False},
        },
    }


def write(receipt: dict, base: Path | None = None) -> Path:
    d = Path(base) if base else Path("evidence/receipts")
    d.mkdir(parents=True, exist_ok=True)
    # 文件名用读侧助手取：v3 的 receipt_id 在 predicate 下（曾经这里直接下标，换格式即 KeyError）
    target = d / f"{receipt_id(receipt)}.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return target


def load_all(base: Path | None = None) -> list[dict]:
    """读回执目录，**按 schema 认回执**。

    这个目录里也可能躺着别的东西：`evidence/receipts/` 历史上同时收过时间戳记录
    （`<sha256>.json`，字段是 tsa/serial/imprint）。它们没有 package/version，
    混进列表会让 `receipt list` 直接 TypeError——实测就是这么崩的。
    「目录里所有 json 都是回执」是个假设，不是事实。
    """
    d = Path(base) if base else Path("evidence/receipts")
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        if p.name.endswith(".consume.json"):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                               # noqa: BLE001
            continue
        if not str(data.get("schema", "")).startswith("govrule/receipt/"):
            continue
        out.append(data)
    return out


def verify_artifacts(receipt: dict, search_dirs: list[Path]) -> tuple[bool, list[str]]:
    """拿本地制品字节重算摘要——回执能不能站住，靠这个，不靠签字。"""
    problems = []
    for art in artifacts(receipt):
        found = None
        for d in search_dirs:
            cand = Path(d) / art.get("file", "")
            if cand.is_file():
                found = cand
                break
        if found is None:
            problems.append(f"{art.get('file')}: 本地找不到制品，无法复算")
        elif _digest(found) != art.get("sha256"):
            problems.append(f"{art.get('file')}: 摘要不符（制品被替换或回执被改）")
    return (not problems), problems


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="receipt", description="交付回执：制品摘要 + 交付目标 + 验证输出")
    sub = ap.add_subparsers(dest="action", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("--package", required=True)
    rec.add_argument("--version", required=True)
    rec.add_argument("--artifact", action="append", default=[], type=Path)
    rec.add_argument("--index", default="pypi")
    rec.add_argument("--url", default="")
    rec.add_argument("--verify-cmd", default="")
    rec.add_argument("--phase", default="publish", choices=["publish", "consume"])
    rec.add_argument("--order-id", default="")
    rec.add_argument("--run-id", default="")
    rec.add_argument("--verdict", default="")
    rec.add_argument("--no-fetch", action="store_true", help="不抓索引 JSON（离线/索引不可达时）")
    rec.add_argument("--orders-dir", type=Path, default=None)
    rec.add_argument("--require-order", action="store_true", help="必须绑定真实订单")
    rec.add_argument("--tsa", default="", help="写入后向该 TSA 申请 RFC3161 时间戳（如 http://timestamp.digicert.com）")
    rec.add_argument("--allow-verify-fail", action="store_true",
                     help="验证命令失败也记录（默认拒绝：发布回执不能带失败证据进交付）")
    rec.add_argument("--sign", action="store_true")
    rec.add_argument("--identity-dir", type=Path, default=None)
    rec.add_argument("--dir", type=Path, default=None)
    lst = sub.add_parser("list")
    lst.add_argument("--dir", type=Path, default=None)
    lst.add_argument("--json", action="store_true")
    ver = sub.add_parser("verify")
    ver.add_argument("--receipt", type=Path, required=True)
    ver.add_argument("--artifacts-dir", action="append", default=[], type=Path)
    ver.add_argument("--trust", type=Path, default=None)
    ver.add_argument("--phase", default="consume", choices=["publish", "consume"])
    cv = sub.add_parser("consume-verify", help="消费侧复验：重下→重算→隔离安装→核版本")
    cv.add_argument("--receipt", type=Path, required=True)
    cv.add_argument("--python", default=None)
    cv.add_argument("--workdir", type=Path, default=None)
    cv.add_argument("--module", default="")
    cv.add_argument("--index-url", default="https://pypi.org/simple")
    cv.add_argument("--trust", type=Path, default=None, help="验证者登记表；给了就一并验签")
    cv.add_argument("--token", type=Path, default=None, help="TSA token；给了就验时间证明")
    cv.add_argument("--cafile", type=Path, default=None, help="验 token 链用的根证书")
    args = ap.parse_args(argv)

    if args.action == "record":
        r = build(args.package, args.version, args.artifact, args.index,
                  args.url, args.verify_cmd, phase=args.phase,
                  order_id=args.order_id, run_id=args.run_id, verdict=args.verdict,
                  fetch_index=not args.no_fetch, orders_dir=args.orders_dir,
                  require_order=args.require_order)
        failed = [v for v in r.get("verification", []) if v.get("ok") is False]
        # 2026-11-29 实测踩到：上传后索引未刷新，verify-cmd 报「找不到版本」，
        # 回执仍被记下、订单照样进 delivered —— 等于把失败证据当交付凭证。
        # 默认拒绝；确需留档（比如记录一次失败）再显式 --allow-verify-fail。
        if failed and not args.allow_verify_fail:
            print("拒绝记录：验证命令失败，回执不能作为交付凭证"
                  f"（exit={failed[0].get('exit')}，observed={failed[0].get('observed', '')[:80]}）",
                  file=sys.stderr)
            print("  索引刚发布常需等待刷新；确认要留档失败证据时加 --allow-verify-fail",
                  file=sys.stderr)
            return 1
        if args.sign:
            from . import identity
            r = identity.sign(r, args.identity_dir)
        path = write(r, args.dir)
        print(f"receipt: {path}")
        # 时间戳是**旁路文件**，不改回执本身：拿不到就告警，不让「网络抖动」变成
        # 「交付失败」。消费侧要验链时用 `consume-verify --token <.tsr> --cafile <根>`。
        if args.tsa:
            from . import timestamp as _ts
            try:
                info = _ts.request(path, tsa=args.tsa, out_dir=path.parent)
                token = Path(info.get("token", ""))
                print(f"timestamp: {token}（{info.get('attested_time') or info.get('status')}）")
            except Exception as exc:                      # noqa: BLE001
                print(f"warning: 时间戳申请失败（不影响回执）：{exc}", file=sys.stderr)
        return 0
    if args.action == "list":
        rows = load_all(args.dir)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 0
        for r in rows:
            # v2 的 package/version 在 subject 里、v3 在 predicate 里：一律走读侧助手，
            # 不要在展示层再写一遍「字段在哪」——那是三种写法里最容易忘的一种。
            pkg, ver = package_version(r)
            v = body(r).get("verification", [])
            if isinstance(v, dict):
                v = [v]
            v = v or [{}]
            print(f"{receipt_id(r):<26} {pkg}=={ver:<10} "
                  f"{len(artifacts(r))} art. "
                  f"verify={'ok' if any(x.get('ok') for x in v) else '未验/失败'}")
        return 0

    if args.action == "consume-verify":
        res = consume_verify(args.receipt, python=args.python, workdir=args.workdir,
                             module=args.module, index_url=args.index_url,
                             trust=args.trust, token=args.token,
                             cafile=args.cafile)
        for st in res.get("steps", []):
            mark = {"pass": "OK  ", "fail": "FAIL", "skipped": "SKIP"}.get(st["status"], "?   ")
            print(f"{mark} {st['step']:<9} {st['detail']}")
        overall = res.get("status") or ("pass" if res.get("ok") else "fail")
        print(f"== consume-verify: {overall}")
        return 1 if overall == "fail" else (2 if overall == "incomplete" else 0)

    data = json.loads(args.receipt.read_text(encoding="utf-8"))
    dirs = args.artifacts_dir or [args.receipt.parent, Path("dist")]
    ok, problems = verify_artifacts(data, dirs)
    sig_ok, sig_reason = (True, "未签名（跳过）")
    if data.get("signature"):
        if args.trust is None:
            # 调研：自带信任根的验证只证自洽；宁可拒绝，不给 WARN 后继续的假安全感
            print("FAIL 已签名但未提供 --trust：拒绝用签名者自己的公钥验签", file=__import__("sys").stderr)
            return 1
        from . import identity
        # 密钥时间窗必须在验签时一起判：只验签名不看时间 = 轮换/吊销后仍放行
        at = (data.get("signature") or {}).get("signed_at")
        # 回执必须由 receipt-signing 用途的钥签（旧钥无 purpose 字段时按 legacy 放行）
        sig_ok, sig_reason = identity.verify(data, trust=args.trust, at=at,
                                             expect_purpose="receipt-signing")
    for p in problems:
        print("FAIL " + p)
    print(f"artifacts: {'OK' if ok else 'FAIL'}；signature: {sig_reason}")
    return 0 if (ok and sig_ok) else 1


def _sha256_file(path: Path) -> str:
    return _digest(path)


def consume_verify(receipt_path: Path, *, python: str | None = None,
                   workdir: Path | None = None, module: str = "",
                   index_url: str = "https://pypi.org/simple",
                   trust: Path | None = None, token: Path | None = None,
                   cafile: Path | None = None) -> dict:
    """消费侧复验：不信发布者，自己从索引重下再核对。

    步骤（REC-058 给的三步，加一步隔离安装）：
      1. `pip download --no-deps` 重新取制品；
      2. 重算 sha256，与回执 subject 比对；
      3. 生成 `--require-hashes` 的 requirements，装进临时 venv；
      4. 在隔离环境里跑 `-m <module> --version`，核对版本串。

    「卸载重装」不记——它验的是环境，不是制品。
    """
    import sys
    import tempfile
    import venv

    data = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
    pkg, ver = package_version(data)
    arts = artifacts(data)
    if not pkg or not ver or not arts:
        return {"ok": False, "reason": "回执缺 package/version/artifacts（v3 在 predicate 下）"}

    py = python or sys.executable
    tmp = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="govrule-consume-"))
    tmp.mkdir(parents=True, exist_ok=True)
    steps: list[dict] = []

    # 复验必须打**权威索引**：本机 pip 若配了镜像，镜像滞后会伪装成「包不存在」
    dl = [py, "-m", "pip", "download", "--no-deps", "--index-url", index_url,
          "--dest", str(tmp), f"{pkg}=={ver}"]
    # 声明了几个制品就要拿到几个：默认只取 wheel，sdist 必须显式再取一次
    proc = subprocess.run(dl + ["--only-binary", ":all:"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=1200)
    proc2 = subprocess.run(dl + ["--no-binary", ":all:"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=1200)
    steps.append({"step": "download", "ok": proc.returncode == 0 or proc2.returncode == 0,
                  "detail": {"wheel_rc": proc.returncode, "sdist_rc": proc2.returncode}})

    expected = {a["file"]: a["sha256"] for a in arts}
    got = {}
    for f in tmp.iterdir():
        if f.is_file() and f.name in expected:
            got[f.name] = _sha256_file(f)
    # pip 默认只取 wheel：没下载到的制品记为 not_downloaded，不冒充「摘要不符」
    matched = {k: (got[k] == v) for k, v in expected.items() if k in got}
    missing = [k for k in expected if k not in got]
    steps.append({"step": "digest", "ok": bool(matched) and all(matched.values()) and not missing,
                  "detail": {"checked": matched, "not_downloaded": missing}})

    req = tmp / "requirements-hashed.txt"
    # 同一行内联所有 --hash；缩进换行会被 pip 当成独立需求行（实测就是这么失败的）
    hashes = " ".join(f"--hash=sha256:{a['sha256']}" for a in arts if a.get("sha256"))
    req.write_text(f"{pkg}=={ver} {hashes}\n", encoding="utf-8")

    venv_dir = tmp / "venv"
    venv.EnvBuilder(with_pip=True).create(venv_dir)
    vpy = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    # 安装也必须打权威索引：镜像滞后会被误读成「包不存在 / 摘要不符」
    # --no-deps 是边界不是偷懒：回执只覆盖本项目的制品，
    # 传递依赖（cryptography）没有哈希，--require-hashes 会拒绝整单。
    # 只用刚验过的字节：--no-index + find-links，避免"验完再联网取一份"
    proc = subprocess.run([str(vpy), "-m", "pip", "install", "-q", "--no-deps",
                           "--require-hashes", "--no-index", "--find-links", str(tmp),
                           "-r", str(req)],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=1800)
    steps.append({"step": "install", "ok": proc.returncode == 0,
                  "detail": (proc.stderr or "").strip()[-800:]})

    # 必须在临时目录 + 隔离模式跑：cwd 在源码树里时 `-m govrule` 会命中本地包，
    # 版本核对就会「假通过」（首次实测就这么骗过了）
    mod = module or pkg.replace("-", "_")
    proc = subprocess.run([str(vpy), "-I", "-m", mod, "--version"], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=120,
                          cwd=str(tmp))
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    steps.append({"step": "version", "ok": proc.returncode == 0 and ver in out,
                  "detail": out[:200]})

    sig_note = ""
    if data.get("signature") and trust:
        from . import identity
        sig_ok, sig_reason = identity.verify(data, trust=trust,
                                             at=(data.get("signature") or {}).get("signed_at"))
        steps.append({"step": "signature", "ok": sig_ok, "detail": sig_reason})
        sig_note = sig_reason
    elif data.get("signature"):
        steps.append({"step": "signature", "status": "skipped",
                      "detail": "回执有签名但未给 --trust：未验证，不等于通过"})
    else:
        steps.append({"step": "signature", "status": "skipped", "detail": "回执未签名"})
    if token is not None:
        from . import timestamp as _ts
        if cafile is None:
            steps.append({"step": "timestamp", "ok": False,
                          "detail": "给了 --token 但没有 --cafile，无法验链（只比 imprint 不够）"})
        else:
            tsv = _ts.verify(Path(receipt_path), Path(token), cafile=cafile, attime="auto")
            steps.append({"step": "timestamp", "ok": bool(tsv.get("ok")),
                          "detail": {"attested_time": tsv.get("attested_time"),
                                     "chain_verified": tsv.get("chain_verified")}})
    else:
        steps.append({"step": "timestamp", "status": "skipped",
                      "detail": "未给 --token：未验时间证明"})

    # 三态：skipped 不算通过。缺证据 ≠ 证据无效，但都不能报「验过了」
    for s in steps:
        s.setdefault("status", "pass" if s.get("ok") else "fail")
    statuses = [s["status"] for s in steps]
    overall = "fail" if "fail" in statuses else ("incomplete" if "skipped" in statuses else "pass")
    ok = overall == "pass"
    entry = {"phase": "consume", "verifier": "self", "target": f"{pkg}=={ver}",
             "cmd": "pip download + --require-hashes + -m --version",
             "observed": f"steps={len(steps)}", "status": overall, "ok": ok,
             "detail": steps}
    # 旁路文件：回执可能已签名，追加内容会直接破坏签名（这个 bug 犯过三次）
    sidecar = Path(receipt_path).with_suffix(".consume.json")
    sidecar.write_text(json.dumps({
        "schema": "govrule/receipt-consume/v1",
        "receipt_id": data.get("receipt_id"),
        "verified_at": _now(),
        "verification": entry,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": ok, "status": overall, "steps": steps, "sidecar": str(sidecar)}
