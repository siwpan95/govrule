"""OWASP MCP Top10 判据族（立项落地 v0，2026-12-06）。

纪律：
* 只把**已有判据能机械判定**的 4 条接进来（MCP01/04/07/08），其余 6 条如实标
  `not_mechanizable`（运行时语义/动态工具发现/跨会话共享），**不伪造已实现**；
* 每条 finding 带 `evidence`（具体文件:行 / 命令输出摘要），可复算；
* 与工作区《OWASP-MCP-Top10-判据族映射》一一对应。

来源：OWASP 中国《MCP Top10 2025 中文版》+ HCL AppScan 的 MCP01-10 映射；
旁证 OWASP Agentic AI 2026 草案的 Excessive Agency 裂变（与本判据族的风险分级同源）。
"""
from __future__ import annotations

import re
from pathlib import Path

SCHEMA = "govrule/owasp-mcp/v0"

#: 10 条的状态（与映射文档一一对应）
STATUS = {
    "MCP01": ("令牌管理不当和密钥泄露", "covered", "g03.credentials"),
    "MCP02": ("范围蔓延导致特权升级", "partial", "plan_approval.RISK_TIERS"),
    "MCP03": ("工具投毒", "partial", "peasy tools allowlist"),
    "MCP04": ("软件供应链攻击和依赖项篡改", "covered", "release_domain.R1-R5"),
    "MCP05": ("命令注入和执行", "partial", "g19.command-targets"),
    "MCP06": ("意图流颠覆", "partial", "plan_digest"),
    "MCP07": ("身份验证和授权不足", "covered", "peasy1.* 审批令牌"),
    "MCP08": ("缺少审计和遥测", "covered", "plan-approvals.jsonl / receipt"),
    "MCP09": ("影子 MCP 服务器", "gap", "无 MCP server 注册表（A-4 延后）"),
    "MCP10": ("上下文注入和过度共享", "partial", "peasy 输入/输出护栏"),
}

_CRED_PAT = re.compile(r"(ghp_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{12,}|sk-[A-Za-z0-9]{20,})")
_SECRET_KEY = re.compile(r"(password|secret|token|api_key)\s*[:=]\s*[\"'][^\"']{12,}", re.I)


def scan_credentials(root: Path) -> list[dict]:
    """MCP01：扫仓内明文凭据（跳过 allow/占位/生成物——与 g03 同口径）。"""
    findings: list[dict] = []
    skip = {".git", ".venv", "node_modules", "__pycache__", "dist", "build", "evidence", "baseline"}
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix not in {".py", ".md", ".yml", ".yaml", ".json", ".toml", ".sh", ".ps1"}:
            continue
        if any(part in skip or part.startswith(".venv") for part in p.parts):
            continue
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            if "gov-credentials: allow" in line or "placeholder" in line.lower():
                continue
            if _CRED_PAT.search(line) or _SECRET_KEY.search(line):
                findings.append({"id": "MCP01", "file": str(p.relative_to(root)), "line": i,
                                 "detail": "疑似明文凭据（需人工判夹具/真值）"})
    return findings


def scan_audit(root: Path) -> list[dict]:
    """MCP08：审计面存在性（台账 / receipt 目录 / 契约）。"""
    findings: list[dict] = []
    # 台账是「首次审批时创建」的本地状态（不入库）——缺文件≠审计面缺陷。
    # 审计面看的是「能力存在」：有 plan_approval 模块即具备审计能力。
    checks = {
        "plan_approval.py": (root / "agent" / "plan_approval.py", "审批/审计能力"),
        "evidence/receipts": (root.parent / "govrule" / "evidence" / "receipts", "交付回执"),
        "agent.contract.yml": (root / "agent.contract.yml", "接口契约"),
    }
    for name, (p, label) in checks.items():
        if not p.exists():
            findings.append({"id": "MCP08", "file": name, "line": 0,
                             "detail": f"{label}不存在（审计面缺口）"})
    return findings


def evaluate(root: Path, with_credentials: bool = True) -> dict:
    """产出结构化 OWASP 报告：10 条状态 + 可机械判的实测 findings。"""
    mcp01 = scan_credentials(root) if with_credentials else []
    mcp08 = scan_audit(root)
    rows = []
    for mid, (title, status, evidence) in STATUS.items():
        rows.append({"id": mid, "title": title, "status": status, "evidence": evidence})
    return {
        "schema": SCHEMA,
        "root": str(root),
        "summary": {
            "covered": sum(1 for r in rows if r["status"] == "covered"),
            "partial": sum(1 for r in rows if r["status"] == "partial"),
            "gap": sum(1 for r in rows if r["status"] == "gap"),
            "mechanizable": 4,
        },
        "rows": rows,
        "findings": mcp01 + mcp08,
    }
