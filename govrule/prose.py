"""文本质量判据（P1-4：从 ai-dacao 的 32 条 gold 提炼）。

bad 模式（来自 gold 16 条 bad 的人工归纳）：
  T1 no-punct      长段几乎无句读（>=20 字且句读 < 2）——流水句
  T2 dup-char      同字连续 >=3（他他他）或同 2 字词连续 >=3 次（走进走进走进）
  T3 jargon        行话堆砌（拉齐颗粒度/打通底层逻辑/形成闭环/赋能/沉淀方法论…）>= 3 处
  T4 step-list     「第X步」>= 5 次
  T5 dup-sentence  同一句（>=4 字）出现 >= 3 次
  T6 choppy        句数 >= 4 且平均句长 < 6 字（碎句堆叠）
  T7 connector     连接词/结构词堆叠：然后/又/就是/层面 同一词 >= 3 次（排比或口水）
  T8 net-slang     网络腔词 >= 2（打工人/真香/yyds/绝了/栓Q/破防/摆烂）

误报防线（g024 的「一下一下」是量词叠用，属正常修辞而非病）：
  T2 的 ABAB 要求连续 >=3 次；「一下一下」只 2 次，放过。
"""

from __future__ import annotations

import re
from collections import Counter

_PUNCT = set("，。！？；：、,.!?;:")
JARGON = ("拉齐颗粒度", "打通底层逻辑", "形成闭环", "赋能", "沉淀方法论",
          "颗粒度", "底层逻辑", "对齐一下")
_STEP = re.compile(r"第[一二三四五六七八九十\d]+步")
_SENT_SPLIT = re.compile(r"[。！？!?；;\n]+")
#: T7 连接词/结构词
CONNECTORS = ("然后", "又", "就是", "层面")
NET_SLANG = ("打工人", "真香", "yyds", "绝了", "栓Q", "破防", "摆烂")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]


def check_text(text: str) -> list[dict]:
    findings: list[dict] = []
    t = text.strip()
    if not t:
        return findings

    # T1 流水句
    for para in re.split(r"\n{2,}", t):
        p = para.strip()
        n_punct = sum(1 for ch in p if ch in _PUNCT)
        # 双层：短段(>=20 字)句读<2；长段(>=40 字)句读<3（g010 是 50 字仅 2 句读）
        if (len(p) >= 20 and n_punct < 2) or (len(p) >= 40 and n_punct < 3):
            findings.append({"code": "T1-no-punct",
                             "detail": f"长段无句读（{len(p)} 字，句读 {n_punct} 个）：{p[:26]}…"})
            break

    # T2 叠字（同字>=3）
    m = re.search(r"(.)\1{2,}", t)
    if m:
        findings.append({"code": "T2-dup-char", "detail": f"同字连续 {len(m.group(0))} 个：{m.group(0)!r}"})
    else:
        # 同 2 字词连续 >=3 次（走进走进走进）；「一下一下」2 次不判
        m2 = re.search(r"(.{2})\1{2,}", t)
        if m2:
            findings.append({"code": "T2-dup-char", "detail": f"同词连续：{m2.group(0)!r}"})

    # T3 行话
    hits = [w for w in JARGON if w in t]
    if len(hits) >= 3:
        findings.append({"code": "T3-jargon", "detail": f"行话堆砌 {len(hits)} 处：{'/'.join(hits)}"})

    # T4 第X步
    steps = _STEP.findall(t)
    if len(steps) >= 5:
        findings.append({"code": "T4-step-list", "detail": f"「第X步」出现 {len(steps)} 次"})

    # T5 整句重复（>=4 字）
    sents = _sentences(t)
    c = Counter(s for s in sents if len(s) >= 4)
    if c:
        sent, n = c.most_common(1)[0]
        if n >= 3:
            findings.append({"code": "T5-dup-sentence", "detail": f"整句重复 {n} 次：{sent[:22]}…"})

    # T6 碎句
    if len(sents) >= 4:
        avg = sum(len(s) for s in sents) / len(sents)
        if avg < 6:
            findings.append({"code": "T6-choppy", "detail": f"{len(sents)} 句，平均 {avg:.1f} 字"})

    # T7 连接词/结构词堆叠
    for w in CONNECTORS:
        n = t.count(w)
        if n >= 3:
            findings.append({"code": "T7-connector", "detail": f"「{w}」出现 {n} 次（排比/口水）"})
            break

    # T8 网络腔
    slang = [w for w in NET_SLANG if w in t]
    if len(slang) >= 2:
        findings.append({"code": "T8-net-slang", "detail": f"网络腔 {len(slang)} 处：{'/'.join(slang)}"})

    return findings


def check_file(path) -> list[dict]:
    from pathlib import Path
    p = Path(path)
    try:
        return check_text(p.read_text(encoding="utf-8", errors="replace"))
    except OSError as exc:
        return [{"code": "T0-unreadable", "detail": str(exc)}]
