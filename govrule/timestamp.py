"""RFC 3161 时间戳：把「签名者自报时间」升级为「第三方见证过这份字节」。

流程（最小）：
  openssl ts -query -data <file> -sha256 -cert -out q.tsq
  POST q.tsq → TSA（Content-Type: application/timestamp-query）→ r.tsr
  openssl ts -reply -in r.tsr -text → 解析 Status / Time stamp / Message data

边界（必须说清）：
- 本模块**默认只比对 imprint 与文件摘要**，并记录 TSA 名称与时间；
  这证明「TSA 在 T 时刻见过这串哈希」，不证明 TSA 证书链可信——
  要验链请传 `--cafile` 走 `openssl ts -verify`；
- 时间戳是**旁路文件**，绝不写回已签名记录（改写即破坏签名）；
- TSA 不可达时**不阻塞**：返回失败原因，调用方保持 self_reported。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

DEFAULT_TSA = "http://timestamp.digicert.com"
SCHEMA = "govrule/timestamp/v1"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _openssl(*args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["openssl", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def parse_reply_text(text: str) -> dict:
    """从 `openssl ts -reply -text` 提取关键字段（不依赖 ASN.1 解析库）。"""
    out: dict = {}
    m = re.search(r"Status:\s*(\w+)", text)
    if m:
        out["status"] = m.group(1)
    m = re.search(r"Time stamp:\s*(.+)", text)
    if m:
        out["time"] = m.group(1).strip()
    m = re.search(r"Serial number:\s*(0x[0-9A-Fa-f]+)", text)
    if m:
        out["serial"] = m.group(1)
    m = re.search(r"Hash Algorithm:\s*(\w+)", text)
    if m:
        out["hash_alg"] = m.group(1).lower()
    m = re.search(r"Message data:\s*\n((?:\s+[0-9a-f]{4} -.*\n)+)", text)
    if m:
        hexes = re.findall(r"[0-9a-f]{2}", re.sub(r"^\s+[0-9a-f]{4} - ", "", m.group(1), flags=re.M))
        out["imprint"] = "".join(hexes)
    m = re.search(r"TSA:\s*(.+)", text)
    if m:
        out["tsa"] = m.group(1).strip()
    return out


def request(file: Path, *, tsa: str = DEFAULT_TSA, out_dir: Path | None = None) -> dict:
    file = Path(file)
    if not file.is_file():
        raise FileNotFoundError(file)
    digest = _sha256(file)
    d = Path(out_dir) if out_dir else Path("evidence/timestamps")
    d.mkdir(parents=True, exist_ok=True)
    # 内容寻址：同名文件永远指向同一批字节；不再用时间戳命名（重取会散落多份）
    base = d / digest

    with tempfile.TemporaryDirectory() as tmp:
        q = Path(tmp) / "q.tsq"
        r = _openssl("ts", "-query", "-data", str(file), "-sha256", "-cert", "-out", str(q))
        if r.returncode != 0:
            return {"ok": False, "stage": "query", "detail": (r.stderr or "").strip()[-300:]}
        req = urllib.request.Request(tsa, data=q.read_bytes(),
                                     headers={"Content-Type": "application/timestamp-query"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                token = resp.read()
        except Exception as exc:                        # noqa: BLE001
            return {"ok": False, "stage": "tsa", "detail": str(exc)[:200]}
        base.with_suffix(".tsq").write_bytes(q.read_bytes())
        base.with_suffix(".tsr").write_bytes(token)
        text = _openssl("ts", "-reply", "-in", str(base.with_suffix(".tsr")), "-text")
        info = parse_reply_text((text.stdout or "") + (text.stderr or ""))

    ok = info.get("status") == "Granted" and info.get("imprint") == digest
    meta = {
        "schema": SCHEMA, "file": Path(file).name, "record_id": Path(file).stem,
        "sha256": digest, "tsa": tsa,
        "token": str(base.with_suffix(".tsr")), "query": str(base.with_suffix(".tsq")),
        "attested_time": info.get("time", ""), "serial": info.get("serial", ""),
        "tsa_name": info.get("tsa", ""), "status": info.get("status", ""),
        "imprint_matches": info.get("imprint") == digest, "ok": ok,
        "requested_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    }
    base.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
    return meta


def extract_chain(token: Path, out: Path) -> Path | None:
    """从 TSR 里抽出 TSA 的中间证书链（-cert 请求时才有）。

    这样验证者只需要 root + token，不必再手工找中间证书。
    """
    tok = out.with_suffix(".token.der")
    r = _openssl("ts", "-reply", "-in", str(token), "-token_out", "-out", str(tok))
    if r.returncode != 0 or not tok.is_file():
        return None
    r = _openssl("pkcs7", "-inform", "DER", "-in", str(tok), "-print_certs", "-out", str(out))
    try:
        tok.unlink()
    except OSError:
        pass
    if r.returncode != 0 or not out.is_file() or "CERTIFICATE" not in out.read_text(
            encoding="utf-8", errors="replace"):
        return None
    return out


def _gen_time_epoch(info: dict) -> int | None:
    """把 openssl 的 'Nov 28 14:47:51 2026 GMT' 转 epoch。"""
    import calendar
    raw = info.get("time") or ""
    try:
        return calendar.timegm(_dt.datetime.strptime(raw, "%b %d %H:%M:%S %Y %Z").timetuple())
    except Exception:                                   # noqa: BLE001
        return None


def verify(file: Path, token: Path, cafile: Path | None = None,
           chain: Path | None = None, attime: str | int | None = "auto") -> dict:
    """验 token：imprint 必须等于文件摘要；给了 cafile 才验证书链。

    `attime` 默认 "auto" = 用 token 的 genTime 判链——问的是「签名当时 TSA 证书是否有效」，
    不是「今天是否还有效」。TSA 证书过期后，默认按 now 验会让归档 token 全部失败（实测）。
    """
    file, token = Path(file), Path(token)
    digest = _sha256(file)
    text = _openssl("ts", "-reply", "-in", str(token), "-text")
    info = parse_reply_text((text.stdout or "") + (text.stderr or ""))
    imprint_ok = info.get("imprint") == digest
    gen_epoch = _gen_time_epoch(info)
    res = {"ok": imprint_ok, "sha256": digest, "imprint_matches": imprint_ok,
           "attested_time": info.get("time", ""), "tsa": info.get("tsa", ""),
           "chain_verified": None, "attime": None}

    if cafile and Path(cafile).is_file():
        # -in <TSR> -data <file>：不依赖同目录 .tsq；实测 -token_in 对本仓保存的
        # token 格式会报 “Field=type, Type=PKCS7”，改用 TSR 本体
        cmd = ["ts", "-verify", "-in", str(token), "-data", str(file),
               "-CAfile", str(cafile), "-partial_chain"]
        chain_path = Path(chain) if chain and Path(chain).is_file() else None
        if chain_path is None:
            # 没给中间证书就自己从 token 里抽（-cert 请求时 TSA 会把证书放进来）
            extracted = extract_chain(token, Path(str(token) + ".chain.pem"))
            chain_path = extracted
        if chain_path is not None:
            cmd += ["-untrusted", str(chain_path)]
        if attime == "auto":
            if gen_epoch is None:
                res["chain_verified"] = False
                res["chain_detail"] = "token 缺可解析的 genTime，无法按当时时间验链"
                res["ok"] = False
                return res
            cmd += ["-attime", str(gen_epoch)]
            res["attime"] = gen_epoch
        elif attime is not None:
            cmd += ["-attime", str(attime)]
            res["attime"] = int(attime)
        r = _openssl(*cmd)
        res["chain_verified"] = r.returncode == 0
        res["chain_detail"] = ((r.stdout or "") + (r.stderr or "")).strip()[-300:]
        res["ok"] = res["ok"] and res["chain_verified"]
    return res


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="timestamp", description="RFC3161 时间戳（旁路文件）")
    sub = ap.add_subparsers(dest="action", required=True)
    rq = sub.add_parser("request")
    rq.add_argument("--file", type=Path, required=True)
    rq.add_argument("--tsa", default=DEFAULT_TSA)
    rq.add_argument("--out-dir", type=Path, default=None)
    vf = sub.add_parser("verify")
    vf.add_argument("--file", type=Path, required=True)
    vf.add_argument("--token", type=Path, required=True)
    vf.add_argument("--cafile", type=Path, default=None)
    vf.add_argument("--chain", type=Path, default=None, help="中间证书（-untrusted）")
    vf.add_argument("--attime", default="auto", help="auto=用 token genTime；或给 epoch 秒")
    args = ap.parse_args(argv)

    if args.action == "request":
        res = request(args.file, tsa=args.tsa, out_dir=args.out_dir)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    attime = args.attime
    if attime not in (None, "", "auto"):
        attime = int(attime)
    res = verify(args.file, args.token, args.cafile, args.chain, attime)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
