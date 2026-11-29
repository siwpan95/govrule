"""本地执行身份：Ed25519 签名（无 OIDC/CA 环境下的最低成本）。

威胁模型（必须说清，不吹）：
- 能防：事后改 run record、换文件冒充、把 A 的产出记到 B 名下（需要 A 的私钥）；
- 不能防：私钥泄露、签名者本人撒谎、时间戳伪造（无可信时间源）。

所以 `actor.verified=true` 只表示「这条记录由持有该公钥对应私钥的人签过」，
不表示「这个人是谁」——身份到人的映射仍需外部目录（未建）。
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

SCHEMA = "govrule/identity/v1"


def _dir(base: Path | None) -> Path:
    return Path(base) if base else Path("evidence/identity")


def fingerprint(pub: bytes) -> str:
    return hashlib.sha256(pub).hexdigest()[:16]


def init(base: Path | None = None, name: str = "",
         purpose: str = "record-signing") -> dict:
    d = _dir(base)
    d.mkdir(parents=True, exist_ok=True)
    key_path = d / "ed25519.key"
    if key_path.exists():
        raise FileExistsError(f"{key_path} 已存在：身份不覆盖，避免历史签名失效")
    priv = Ed25519PrivateKey.generate()
    pem = priv.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())
    key_path.write_bytes(pem)
    if os.name != "nt":
        key_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    pub = priv.public_key().public_bytes(serialization.Encoding.Raw,
                                         serialization.PublicFormat.Raw)
    doc = {"schema": SCHEMA, "alg": "ed25519", "name": name,
           "public_key": base64.b64encode(pub).decode(),
           "fingerprint": fingerprint(pub),
           # 用途锚点：init 时就写死，轮换只能继承不能改
           "purpose": purpose}
    (d / "public.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")
    return doc


def _canonical(record: dict) -> bytes:
    body = {k: v for k, v in record.items() if k != "signature"}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _body(record: dict) -> dict:
    """业务字段层：v3 回执（in-toto Statement）把业务放在 `predicate`，其余记录在顶层。

    签名与验签都必须按同一层取字段：一处在顶层找 `actor`、另一处在 predicate 里签，
    结果就是「签了但永远验不过」——这类错只在验签时才暴露，代价最高。
    """
    pred = record.get("predicate")
    return pred if isinstance(pred, dict) else record


def _record_kind(record: dict) -> str:
    """从记录自身判断它是什么：有 receipt_id 是回执，有 run_id 是执行记录。"""
    b = _body(record)
    if b.get("receipt_id"):
        return "receipt-signing"
    if b.get("run_id"):
        return "record-signing"
    return "record-signing"


def sign(record: dict, base: Path | None = None,
         expect_purpose: str | None = None) -> dict:
    d = _dir(base)
    key_path = d / "ed25519.key"
    if not key_path.is_file():
        raise FileNotFoundError(f"{key_path} 不存在：先跑 identity init")
    # 写侧用途校验（REC-070）：用 receipt 钥签 run 必须当场拒绝，不能只靠读侧
    pub_path = d / "public.json"
    key_purpose = ""
    if pub_path.is_file():
        key_purpose = (json.loads(pub_path.read_text(encoding="utf-8")).get("purpose") or "")
    want = expect_purpose or _record_kind(record)
    if key_purpose and key_purpose != want:
        raise ValueError(f"E_PURPOSE_MISMATCH：该钥用途 {key_purpose!r}，"
                         f"不能签 {want!r} 类型的记录")
    priv = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    pub = priv.public_key().public_bytes(serialization.Encoding.Raw,
                                         serialization.PublicFormat.Raw)
    # 先把 actor.verified 置为最终值，再签——否则签的是「改之前」的内容，必然验不过
    out = dict(record)
    if isinstance(out.get("predicate"), dict):
        out["predicate"] = dict(out["predicate"])     # 别改调用方传进来的对象
    body = _body(out)
    if isinstance(body.get("actor"), dict):
        actor = dict(body["actor"])
        if actor.get("id") in (None, "", "unknown"):
            # 签名时把登记名补上：verified=true 却 id=unknown 是自相矛盾
            pub_doc = d / "public.json"
            if pub_doc.is_file():
                name = json.loads(pub_doc.read_text(encoding="utf-8")).get("name", "")
                if name:
                    actor["id"] = name
        body["actor"] = dict(actor, verified=True, key_fingerprint=fingerprint(pub))
    sig = priv.sign(_canonical(out))
    out["signature"] = {"alg": "ed25519", "key_fingerprint": fingerprint(pub),
                        # 签名时间：轮换/吊销后判「当时有效」要用它（TUF/Sigstore 同款要求）
                        "signed_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                        # 时间保证级别：self_reported = 签名者自报，只防事后改记录
                        "time_assurance": "self_reported",
                        "sig": base64.b64encode(sig).decode()}
    return out


def _ts(value: str):
    """RFC3339 → aware datetime（UTC）。字符串比较会在时区/小数秒上出错。"""
    if not value:
        return None
    try:
        dt = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:                                   # noqa: BLE001
        return None
    # 只有日期（2026-06-01）时 fromisoformat 给 naive：按 UTC 解释，别用本机时区
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return dt.astimezone(_dt.timezone.utc)


def _within(window: dict, at: str, assurance: str | None = None) -> tuple[bool, str]:
    """检查签名时间是否落在登记表给的有效窗内。

    语义（REC-061）：
    - `status=revoked` 且 reason=keyCompromise → 默认**回溯**：旧签名不可信；
      只有带可信时间（TSA/transparency_log）才放行；
    - superseded / cessationOfOperation → **只影响之后**：`at < revoked_at` 仍有效；
    - 时间一律解析成 aware datetime 再比，禁止字符串比较。
    """
    t = _ts(at)
    if t is None:
        return False, "记录缺 signature.signed_at 或不可解析，无法判时间"

    status = (window.get("status") or "active").lower()
    if status == "revoked":
        rev = window.get("revocation") or {}
        reason = (rev.get("reason") or "unspecified").lower()
        revoked_at = _ts(window.get("revoked_at") or rev.get("revoked_at") or "")
        assurance = (assurance or window.get("time_assurance") or "self_reported").lower()
        if reason == "keycompromise":
            if assurance not in {"tsa", "transparency_log"}:
                return False, ("密钥已因泄露吊销，且签名时间无第三方时间证明——"
                               "保守拒绝（旧签名一律不可信）")
            # 有第三方时间证明（调用方须已验过 token 链与 genTime < revoked_at）：
            # 签名当时密钥尚未吊销，按「当时有效」放行
            if revoked_at is not None and t < revoked_at:
                return True, "ok（有 TSA 时间证明，签名早于吊销）"
            return False, "签名时间晚于吊销，即使有 TSA 也不放行"
        if revoked_at is not None and t >= revoked_at:
            return False, f"签名时间 {at} 晚于密钥吊销 {window.get('revoked_at')}"
        return True, "ok（吊销为前向语义，旧签名仍有效）"

    valid_from = _ts(window.get("valid_from"))
    limit = _ts(window.get("valid_until") or window.get("valid_to")
                or window.get("retired_at"))
    if valid_from and t < valid_from:
        return False, f"签名时间 {at} 早于密钥生效 {window.get('valid_from')}"
    if limit and t > limit:
        return False, f"签名时间 {at} 晚于密钥失效 {window.get('valid_until') or window.get('valid_to') or window.get('retired_at')}"
    return True, "ok"


def _load_entry(trust_dir: Path, fp: str) -> tuple[dict | None, str]:
    """读信任条目，并用 public_key 重算指纹——条目本身也可能被改。"""
    p = Path(trust_dir) / f"{fp}.json"
    if not p.is_file():
        return None, f"缺条目 {fp}"
    try:
        entry = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:                            # noqa: BLE001
        return None, f"条目不可读 {fp}：{exc}"
    pub_b64 = entry.get("public_key")
    if pub_b64:
        try:
            if fingerprint(base64.b64decode(pub_b64)) != fp:
                return None, f"E_ENTRY_KEY_MISMATCH：{fp} 的 public_key 实算指纹不符"
        except Exception:                               # noqa: BLE001
            return None, f"条目 public_key 不可解码：{fp}"
    return entry, ""


def _rotation_for(trust_dir: Path, old_fp: str) -> tuple[dict | None, Path | None, str]:
    """找并从签名上验一条轮换记录（不看条目里的路径，避免被指向伪造文件）。"""
    d = Path(trust_dir) / "rotations"
    if not d.is_dir():
        return None, None, "信任根内没有 rotations/ 目录"
    cands = sorted(d.glob(f"{old_fp}-to-*.json"))
    if not cands:
        return None, None, f"没有从 {old_fp} 出发的轮换记录"
    rot_path = cands[-1]
    raw = rot_path.read_bytes()
    try:
        rot = json.loads(raw.decode("utf-8"))
    except Exception as exc:                            # noqa: BLE001
        return None, rot_path, f"轮换记录不可解析：{exc}"
    if rot.get("old_fingerprint") != old_fp:
        return None, rot_path, "轮换记录的旧指纹不符"
    body = {k: v for k, v in rot.items() if k != "signatures"}
    payload = json.dumps(body, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    for fp, pub_field in ((rot.get("old_fingerprint"), "old_public_key"),
                          (rot.get("new_fingerprint"), "new_public_key")):
        sig_b64 = (rot.get("signatures") or {}).get(fp)
        if not sig_b64:
            return None, rot_path, f"轮换记录缺 {fp} 的签名"
        try:
            pub_raw = base64.b64decode(rot[pub_field])
        except Exception:                               # noqa: BLE001
            return None, rot_path, f"{pub_field} 不可解码"
        if fingerprint(pub_raw) != fp:
            return None, rot_path, f"{pub_field} 实算指纹与 {fp} 不符"
        try:
            Ed25519PublicKey.from_public_bytes(pub_raw).verify(
                base64.b64decode(sig_b64), payload)
        except Exception:                               # noqa: BLE001
            return None, rot_path, f"{fp} 的轮换签名验不过"
    return rot, rot_path, ""


def verify_rotation_chain(trust_dir: Path, start_fp: str,
                          max_hops: int = 8) -> tuple[bool, str]:
    """沿轮换记录逐跳核验到 active 条目。

    八条硬约束（REC-068）：
    - 下一跳取自**已签名**记录的 `new_fingerprint`，不取条目里的 `superseded_by`；
    - `superseded_by.fingerprint` 与之不一致 → 截断/替换，整链不可信；
    - `prev_rotation_sha256` 必须等于上一跳记录的摘要（防拼接、回滚）；
    - `effective_at` 必须严格递增（防倒签）；
    - `name` 必须全程一致（防信任洗白）；
    - 终点为 `revoked` → 不可信（revoked 不是合法终点）；
    - 终点为 `active` 但目录里仍有从它出发的轮换记录 → 状态冲突；
    - 成环用已访问路径判定，超限报出跳数与停点。
    """
    path: list[str] = []
    fp = start_fp
    prev_sha = ""
    prev_effective = ""
    prev_name: str | None = None
    prev_purpose: str | None = None
    anchor_purpose: str | None = None
    hops = 0

    while True:
        if fp in path:
            return False, f"轮换链成环：{' -> '.join(path + [fp])}"
        path.append(fp)
        entry, err = _load_entry(trust_dir, fp)
        if entry is None:
            return False, f"{err}（路径 {' -> '.join(path)}）"

        if anchor_purpose is None:
            anchor_purpose = entry.get("purpose")
        elif entry.get("purpose") and anchor_purpose and entry.get("purpose") != anchor_purpose:
            return False, (f"E_PURPOSE_CHANGED：终点条目用途 {entry.get('purpose')!r} "
                           f"与锚点 {anchor_purpose!r} 不符")

        status = (entry.get("status") or "active").lower()
        if status == "revoked":
            return False, f"链终点 {fp} 为 revoked，整链不可信"
        if status != "superseded":
            leftover = (Path(trust_dir) / "rotations").glob(f"{fp}-to-*.json") \
                if (Path(trust_dir) / "rotations").is_dir() else []
            if any(leftover):
                return False, (f"E_CHAIN_STATUS_CONFLICT：{fp} 标为 {status or 'active'}，"
                               "但信任根内存在从它出发的轮换记录——状态被截断或篡改")
            return True, f"ok（{hops} 跳，末端 {fp}）"

        rot, rot_path, rot_err = _rotation_for(trust_dir, fp)
        if rot is None:
            return False, f"第 {hops + 1} 跳不可信（{fp}）：{rot_err}"
        if (rot.get("prev_rotation_sha256") or "") != prev_sha:
            return False, (f"第 {hops + 1} 跳的 prev_rotation_sha256 与上一跳不符"
                           "（链被拼接或回滚）")
        eff = rot.get("effective_at") or ""
        if prev_effective and eff <= prev_effective:
            return False, f"第 {hops + 1} 跳 effective_at 非递增：{prev_effective} -> {eff}"
        if prev_name is not None and rot.get("name") != prev_name:
            return False, f"第 {hops + 1} 跳改了 name：{prev_name!r} -> {rot.get('name')!r}"
        if anchor_purpose and rot.get("purpose") and rot.get("purpose") != anchor_purpose:
            return False, (f"E_PURPOSE_CHANGED：第 {hops + 1} 跳用途 {rot.get('purpose')!r} "
                           f"与锚点 {anchor_purpose!r} 不符")
        if prev_purpose is not None and rot.get("purpose") != prev_purpose:
            return False, (f"第 {hops + 1} 跳改了 purpose：{prev_purpose!r} -> "
                           f"{rot.get('purpose')!r}（用途不可随轮换变更）")

        signed_next = rot.get("new_fingerprint") or ""
        claimed_next = (entry.get("superseded_by") or {}).get("fingerprint") or ""
        if claimed_next and claimed_next != signed_next:
            return False, (f"E_CHAIN_STATUS_CONFLICT：条目声明下一跳 {claimed_next}，"
                           f"而已签名记录写的是 {signed_next}")
        if not signed_next:
            return False, f"第 {hops + 1} 跳记录缺 new_fingerprint"

        hops += 1
        prev_sha = hashlib.sha256(rot_path.read_bytes()).hexdigest()
        prev_effective, prev_name = eff, rot.get("name")
        prev_purpose = rot.get("purpose")
        fp = signed_next
        if hops >= max_hops:
            return False, f"轮换链超过 {max_hops} 跳（已到 {fp}）"


def verify(record: dict, base: Path | None = None,
           trust: Path | None = None, at: str | None = None,
           check_chain: bool = False,
           expect_purpose: str | None = None) -> tuple[bool, str]:
    """验签。`trust` 指向**验证者持有**的公钥登记表。

    不传 `trust` 时退回签名者的 identity 目录——那等于让被验证方自带信任根，
    只够本机自测。正式验证必须由验证者提供登记表（ssh allowedSigners 同款模型）。
    """
    sig = record.get("signature") or {}
    if not sig.get("sig"):
        return False, "无签名"
    trust_path = Path(trust) if trust else (_dir(base) / "public.json")
    # --trust 可以是文件，也可以是登记表目录（一个指纹一个文件）
    if trust_path.is_dir():
        matches = list(trust_path.glob("*.json"))
        if not matches:
            return False, f"登记表为空：{trust_path}"
        pub_path = None
        for cand in matches:
            try:
                doc = json.loads(cand.read_text(encoding="utf-8"))
            except Exception:                           # noqa: BLE001
                continue
            if doc.get("fingerprint") == sig.get("key_fingerprint"):
                pub_path = cand
                break
        if pub_path is None:
            return False, f"登记表 {trust_path} 中没有指纹 {sig.get('key_fingerprint')}"
    else:
        pub_path = trust_path
        if not pub_path.is_file():
            return False, f"无公钥登记：{pub_path}"
    pub_doc = json.loads(pub_path.read_text(encoding="utf-8"))
    try:
        actual = fingerprint(base64.b64decode(pub_doc["public_key"]))
    except Exception:                                   # noqa: BLE001
        return False, "登记表条目缺 public_key 或不可解码"
    if actual != sig.get("key_fingerprint"):
        return False, f"指纹不符：记录 {sig.get('key_fingerprint')} vs 公钥实算 {actual}"
    if at is not None:
        # TSA 保证是**按记录**的，不是按密钥的：同钥匙签的另一份记录未必有 token
        rid = str(record.get("receipt_id") or record.get("run_id") or "")
        rec_ev = ((pub_doc.get("tsa_records") or {}).get(rid) or {}) if rid else {}
        assurance = "tsa" if rec_ev.get("chain_verified") else None
        ok, reason = _within(pub_doc, at, assurance)
        if not ok:
            return False, reason
    # 用途核对：声明了用途的钥必须与记录类型匹配；旧钥无用途字段 → 放行但标注 legacy
    key_purpose = (pub_doc.get("purpose") or "").strip()
    if expect_purpose and not key_purpose:
        grace = (pub_doc.get("purpose_grace_until") or "").strip()
        if grace:
            try:
                if _dt.date.today() > _dt.date.fromisoformat(grace):
                    return False, (f"E_PURPOSE_UNDECLARED：该钥未声明用途且宽限期已过"
                                   f"（{grace}），按 {expect_purpose} 拒绝")
            except Exception:                           # noqa: BLE001
                pass
    if expect_purpose and key_purpose and key_purpose != expect_purpose:
        return False, (f"E_PURPOSE_MISMATCH：该钥用途 {key_purpose!r}，"
                       f"不能用于 {expect_purpose!r}")

    if check_chain:
        chain_ok, chain_reason = verify_rotation_chain(
            Path(trust) if trust else _dir(base), sig.get("key_fingerprint", ""))
        if not chain_ok:
            return False, f"轮换链不可信：{chain_reason}"
    pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_doc["public_key"]))
    try:
        pub.verify(base64.b64decode(sig["sig"]), _canonical(record))
        if expect_purpose and not key_purpose:
            return True, f"ok（legacy key：未声明 purpose，按 {expect_purpose} 放行）"
        return True, "ok"
    except Exception as exc:                            # noqa: BLE001
        return False, f"验签失败：{exc}"


def _anchor_status(cafile: Path, ca_index: Path | None) -> tuple[bool, str, dict]:
    """CA 锚必须出现在索引里、状态 active、复审未过期——否则信任升级会冻结腐烂。"""
    if ca_index is None:
        return True, "未提供 CA 索引（跳过锚核对）", {}
    try:
        idx = json.loads(Path(ca_index).read_text(encoding="utf-8"))
    except Exception as exc:                            # noqa: BLE001
        return False, f"CA 索引不可读：{exc}", {}
    sha = hashlib.sha256(Path(cafile).read_bytes()).hexdigest()
    entry = next((e for e in idx.get("entries", []) if e.get("sha256") == sha), None)
    if entry is None:
        return False, f"CA 索引里没有这份锚（sha256={sha[:12]}）", {}
    if (entry.get("status") or "active") != "active":
        return False, f"CA 锚状态为 {entry.get('status')}", entry
    due = entry.get("review_due") or ""
    today = _dt.date.today().isoformat()
    if due and due < today:
        return False, f"CA 锚复审已过期（review_due={due}）——先复审再升级", entry
    return True, "ok", entry


def promote_from_token(record_path: Path, token: Path, cafile: Path,
                       trust_dir: Path, chain: Path | None = None,
                       ca_index: Path | None = None) -> dict:
    """用 TSA token 把信任条目的 time_assurance 升级为 tsa。

    校验顺序：imprint 匹配 → 证书链（按 genTime）→ 条目存在且指纹一致 → 写回。
    任何一步失败都不改文件（信任升级不能靠"部分成功"）。
    """
    from . import timestamp as _ts

    rec_path = Path(record_path)
    data = json.loads(rec_path.read_text(encoding="utf-8"))
    sig = data.get("signature") or {}
    fp = sig.get("key_fingerprint") or ""
    if not fp:
        return {"ok": False, "reason": "记录没有 signature.key_fingerprint"}
    entry_path = Path(trust_dir) / f"{fp}.json"
    if not entry_path.is_file():
        return {"ok": False, "reason": f"信任登记表里没有 {fp}"}

    anchor_ok, anchor_reason, anchor = _anchor_status(cafile, ca_index)
    if not anchor_ok:
        return {"ok": False, "reason": anchor_reason}

    res = _ts.verify(rec_path, token, cafile=cafile, chain=chain, attime="auto")
    if not res.get("ok"):
        return {"ok": False, "reason": "token 校验失败", "detail": res}

    entry = json.loads(entry_path.read_text(encoding="utf-8"))
    # 按记录登记，不给整把钥匙升级：一条 token 只证明一份记录的时间
    rid = rec_path.stem
    entry.setdefault("tsa_records", {})[rid] = {
        "token_sha256": hashlib.sha256(Path(token).read_bytes()).hexdigest(),
        "attested_time": res.get("attested_time", ""),
        "chain_verified": res.get("chain_verified"),
        "attime": res.get("attime"),
        "promoted_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "cafile_sha256": anchor.get("sha256")
                          or hashlib.sha256(Path(cafile).read_bytes()).hexdigest(),
        "anchor_review_due": anchor.get("review_due", ""),
        "schema": "govrule/trust/tsa-record/v1",
    }
    entry.pop("time_assurance", None)
    tmp = entry_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    os.replace(tmp, entry_path)
    return {"ok": True, "entry": str(entry_path), "attested_time": res.get("attested_time", ""),
            "chain_verified": res.get("chain_verified")}


def rotate(base: Path | None, trust_dir: Path | None = None,
           name: str = "", keep_old_key: bool = False,
           dry_run: bool = False, purpose: str = "record-signing") -> dict:
    """轮换本地密钥：新旧双签、新钥带生效时间、旧私钥默认销毁。

    REC-067 的三条硬要求：
    1. 轮换记录**内嵌两把公钥**——只写指纹的话，验证者无法验 `sig_by_new`，双签是装饰；
    2. 新条目必须有 `valid_from`，否则新钥能把 `signed_at` 倒签到轮换前；
    3. 旧私钥**默认销毁**：验历史只需旧公钥，留私钥只是留下被滥用的面。
       `--keep-old-key` 是例外，用于「轮换后还要补签旧记录」的窄场景。
    """
    d = _dir(base)
    key_path = d / "ed25519.key"
    if not key_path.is_file():
        raise FileNotFoundError(f"{key_path} 不存在，先 init")
    old_priv = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    old_pub_raw = old_priv.public_key().public_bytes(serialization.Encoding.Raw,
                                                     serialization.PublicFormat.Raw)
    old_fp = fingerprint(old_pub_raw)
    old_purpose = None
    pub_path = d / "public.json"
    if pub_path.is_file():
        try:
            old_purpose = json.loads(pub_path.read_text(encoding="utf-8")).get("purpose")
        except Exception:                               # noqa: BLE001
            old_purpose = None
    # 当前钥没有用途锚点（旧版本 init）时，以本次轮换声明为锚，并写进旧条目
    anchor_purpose = old_purpose or purpose

    new_priv = Ed25519PrivateKey.generate()
    new_pub_raw = new_priv.public_key().public_bytes(serialization.Encoding.Raw,
                                                     serialization.PublicFormat.Raw)
    new_fp = fingerprint(new_pub_raw)

    rot_dir = d / "rotations"
    rot_dir.mkdir(exist_ok=True)
    prev = ""
    if rot_dir.is_dir():
        prevs = sorted(rot_dir.glob("*-to-*.json"))
        if prevs:
            prev = hashlib.sha256(prevs[-1].read_bytes()).hexdigest()

    # effective_at 必须严格递增：同一秒内连转两次时自动顺延 1 秒，
    # 否则链校验会把它当成倒签（这是真实场景，不是测试构造）
    effective = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)
    if prev:
        prev_files = sorted(rot_dir.glob("*-to-*.json"))
        if prev_files:
            try:
                last_eff = json.loads(prev_files[-1].read_text(encoding="utf-8")).get("effective_at")
                if last_eff:
                    last_dt = _dt.datetime.fromisoformat(last_eff)
                    if effective <= last_dt:
                        effective = last_dt + _dt.timedelta(seconds=1)
            except Exception:                           # noqa: BLE001
                pass

    body = {
        "schema": "govrule/identity-rotation/v2",
        "old_fingerprint": old_fp,
        "new_fingerprint": new_fp,
        "old_public_key": base64.b64encode(old_pub_raw).decode(),
        "new_public_key": base64.b64encode(new_pub_raw).decode(),
        "name": name or (json.loads((d / "public.json").read_text(encoding="utf-8")).get("name", "")
                         if (d / "public.json").is_file() else ""),
        "effective_at": effective.isoformat(timespec="seconds"),
        "prev_rotation_sha256": prev,
        # 用途必须随轮换继承：中途改用途等于「同一信任链换了语义」，是信任洗白
        "purpose": purpose,
    }
    payload = json.dumps(body, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    rec = dict(body)
    rec["signatures"] = {
        old_fp: base64.b64encode(old_priv.sign(payload)).decode(),
        new_fp: base64.b64encode(new_priv.sign(payload)).decode(),
    }

    # 落盘前自验：双签缺一不可（否则等于写了一份自己都验不过的证据）
    for fp, sig_b64 in rec["signatures"].items():
        raw = old_pub_raw if fp == old_fp else new_pub_raw
        try:
            Ed25519PublicKey.from_public_bytes(raw).verify(base64.b64decode(sig_b64), payload)
        except Exception as exc:                        # noqa: BLE001
            raise ValueError(f"轮换记录自验失败（{fp}）：{exc}")

    if dry_run:
        return {"dry_run": True, "old": old_fp, "new": new_fp, "record": rec}

    rot_path = rot_dir / f"{old_fp}-to-{new_fp}.json"
    tmp = rot_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    os.replace(tmp, rot_path)

    # 新钥接管
    pem = new_priv.private_bytes(serialization.Encoding.PEM,
                                 serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
    key_path.write_bytes(pem)
    if os.name != "nt":
        key_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    pub_doc = {"schema": SCHEMA, "alg": "ed25519", "name": body["name"],
               "public_key": base64.b64encode(new_pub_raw).decode(),
               "fingerprint": new_fp, "valid_from": body["effective_at"],
               "rotated_from": old_fp, "purpose": purpose}
    (d / "public.json").write_text(json.dumps(pub_doc, ensure_ascii=False, indent=2) + chr(10),
                                   encoding="utf-8")

    # 旧私钥：默认销毁；要留必须显式说
    archived = None
    if keep_old_key:
        archived = rot_dir / f"{old_fp}.key.pem"
        archived.write_bytes(old_priv.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
    else:
        try:
            key_path.write_bytes(pem)  # 已换成新钥，旧私钥不再有落盘副本
        except Exception:                               # noqa: BLE001
            pass

    updated = []
    if trust_dir:
        tdir = Path(trust_dir)
        tdir.mkdir(parents=True, exist_ok=True)
        old_entry = tdir / f"{old_fp}.json"
        if not old_entry.is_file():
            old_entry.write_text(json.dumps({
                "schema": SCHEMA, "alg": "ed25519", "name": body["name"],
                "public_key": body["old_public_key"], "fingerprint": old_fp,
                "purpose": anchor_purpose,
            }, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
        entry = json.loads(old_entry.read_text(encoding="utf-8"))
        entry["status"] = "superseded"
        entry["retired_at"] = body["effective_at"]
        # 轮换记录必须落到**验证者**手里，否则 superseded_by 指向签名者私有路径
        tdir_rot = tdir / "rotations"
        tdir_rot.mkdir(exist_ok=True)
        tdir_rot_path = tdir_rot / rot_path.name
        tdir_rot_path.write_bytes(rot_path.read_bytes())
        entry["superseded_by"] = {
            "fingerprint": new_fp,
            "rotation": f"rotations/{rot_path.name}",
            "rotation_sha256": hashlib.sha256(tdir_rot_path.read_bytes()).hexdigest(),
        }
        old_entry.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + chr(10),
                             encoding="utf-8")
        updated.append(str(old_entry))
        new_entry = tdir / f"{new_fp}.json"
        new_entry.write_text(json.dumps(pub_doc, ensure_ascii=False, indent=2) + chr(10),
                             encoding="utf-8")
        updated.append(str(new_entry))

    return {"old": old_fp, "new": new_fp, "rotation": str(rot_path),
            "trust_updated": updated, "old_key_archived": str(archived) if archived else None,
            "old_key_destroyed": archived is None}


def audit_legacy(trust_dir: Path, records_dirs: list[Path],
                 today: str | None = None) -> dict:
    """legacy 钥盘点：不只看「用了几次」，还要看**分母、窗口、到期后是否还在用**。

    `records` 是终身累计，单看它无法判断「能不能退役」——必须给出
    `records_scanned`（分母）、`records_after_effective`（到期后仍在用）、`last_used_at`。
    """
    d = Path(trust_dir)
    today_d = _dt.date.fromisoformat(today) if today else _dt.date.today()
    keys = []
    scanned = 0
    for p in sorted(d.glob("*.json")):
        try:
            entry = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                               # noqa: BLE001
            continue
        if entry.get("purpose"):
            continue
        fp = entry.get("fingerprint") or p.stem
        deprecated = entry.get("purpose_deprecated_at") or ""
        grace = entry.get("purpose_grace_until") or ""
        try:
            effective = _dt.date.fromisoformat(grace) if grace else None
        except Exception:                               # noqa: BLE001
            effective = None
        after_eff = 0
        last_used = ""
        used_by: list[str] = []
        scanned = 0
        for rd in records_dirs:
            if not Path(rd).is_dir():
                continue
            for rec in Path(rd).glob("*.json"):
                if rec.name.endswith(".consume.json"):
                    continue
                scanned += 1
                try:
                    data = json.loads(rec.read_text(encoding="utf-8"))
                except Exception:                       # noqa: BLE001
                    continue
                actor = _body(data).get("actor")
                actor_fp = actor.get("key_fingerprint") if isinstance(actor, dict) else ""
                sig_fp = (data.get("signature") or {}).get("key_fingerprint")
                if fp not in {sig_fp, actor_fp}:
                    continue
                at = ((data.get("signature") or {}).get("signed_at")
                      or data.get("at") or data.get("finished_at") or "")
                if at and at > last_used:
                    last_used = at
                if len(used_by) < 5:
                    used_by.append(str(data.get("run_id") or data.get("receipt_id") or rec.stem))
                if effective is not None:
                    try:
                        at_d = _dt.date.fromisoformat(at[:10]) if at else None
                    except Exception:                   # noqa: BLE001
                        at_d = None
                    if at_d is not None and at_d >= effective:
                        after_eff += 1
        days = (effective - today_d).days if effective else None
        keys.append({
            "fingerprint": fp, "file": p.name,
            "records": len(used_by) if len(used_by) < 5 else after_eff + len(used_by),
            "records_scanned": scanned,
            "records_after_effective": after_eff,
            "last_used_at": last_used, "used_by": used_by,
            "deprecated_at": deprecated, "grace_until": grace, "days_left": days,
            "no_deadline": not grace,
            "overdue": days is not None and days < 0,
        })
    return {"keys": keys, "legacy": len(keys),
            "overdue": sum(1 for k in keys if k["overdue"]),
            "still_used_after_deadline": sum(1 for k in keys if k["records_after_effective"]),
            "no_deadline": sum(1 for k in keys if k["no_deadline"]),
            "in_use": sum(1 for k in keys if k["records"])}


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="identity", description="本地执行身份（Ed25519）")
    ap.add_argument("action", choices=["init", "show", "verify", "promote", "rotate", "audit-legacy"])
    ap.add_argument("--dir", type=Path, default=None)
    ap.add_argument("--name", default="")
    ap.add_argument("--init-purpose", default="record-signing")
    ap.add_argument("--records-dir", action="append", default=[], type=Path)
    ap.add_argument("--strict", action="store_true", help="无期限也算未通过（exit 3）")
    ap.add_argument("--record", type=Path, default=None, help="verify 的 run record 文件")
    ap.add_argument("--trust", type=Path, default=None,
                    help="验证者持有的公钥登记表（不传则用签名者目录，仅限自测）")
    ap.add_argument("--token", type=Path, default=None)
    ap.add_argument("--cafile", type=Path, default=None)
    ap.add_argument("--chain", type=Path, default=None)
    ap.add_argument("--ca-index", type=Path, default=None)
    ap.add_argument("--purpose", default="record-signing",
                    help="rotate 的用途：record-signing / receipt-signing / timestamp")
    ap.add_argument("--expect-purpose", default=None,
                    help="要求密钥用途匹配；auto=按记录类型推断（record/receipt）")
    ap.add_argument("--check-chain", action="store_true",
                    help="记录由 superseded 密钥签名时，核对轮换记录")
    ap.add_argument("--at", default=None,
                    help="按该时间点判密钥有效性（默认用记录里的 signed_at）")
    args = ap.parse_args(argv)
    d = _dir(args.dir)

    if args.action == "init":
        print(json.dumps(init(args.dir, args.name, purpose=args.init_purpose),
                         ensure_ascii=False, indent=2))
        return 0
    if args.action == "show":
        p = d / "public.json"
        if not p.is_file():
            print("尚未初始化（identity init）", file=sys.stderr)
            return 2
        print(p.read_text(encoding="utf-8"))
        return 0
    if args.action == "rotate":
        res = rotate(args.dir, args.trust, args.name, purpose=args.purpose)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.action == "audit-legacy":
        dirs = args.records_dir or [Path("evidence/runs"), Path("evidence/receipts")]
        res = audit_legacy(Path(args.trust) if args.trust else _dir(args.dir), dirs)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        # 1 = 到期后仍在用（阻断）；3 = 已到期但无到期后使用/无期限/观测不足
        if res["still_used_after_deadline"]:
            return 1
        if res["overdue"] or (args.strict and res["no_deadline"]):
            return 3
        return 0

    if args.action == "promote":
        if not (args.record and args.token and args.cafile and args.dir):
            print("promote 需要 --record --token --cafile --dir", file=sys.stderr)
            return 2
        res = promote_from_token(args.record, args.token, args.cafile, args.dir,
                                 args.chain, args.ca_index)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if not args.record or not args.record.is_file():
        print("verify 需要 --record", file=sys.stderr)
        return 2
    if args.trust is None:
        print("WARN 未指定 --trust：正在用签名者自己的公钥目录验签，只证明「自洽」不证明「可信」",
              file=sys.stderr)
    rec = json.loads(args.record.read_text(encoding="utf-8"))
    at = args.at or ((rec.get("signature") or {}).get("signed_at"))
    expect = args.expect_purpose
    if expect == "auto":
        expect = _record_kind(rec)
    ok, reason = verify(rec, args.dir, args.trust, at=at,
                        check_chain=args.check_chain,
                        expect_purpose=expect)
    print(("OK " if ok else "FAIL ") + reason)
    return 0 if ok else 1
