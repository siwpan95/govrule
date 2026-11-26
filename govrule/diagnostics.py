"""诊断：span + 闭集码 + expected/found。

现状的门禁 finding 只有 `(path, line, text, kind)` —— **无列、无 span、无期望集**，
74 个 kind 还是自由字面量（报告 §5.3 / E4）。这里刻意把三件事先做对：

1. 每个诊断带 `col`（哪怕只有一个字符），因为「指到行」升级成「指到位置」是
   编辑器与自动修复的前提；
2. 码是**闭集**：`CODES` 里没有的码直接判红（`E-CODE-UNKNOWN`），新增码必须登记；
3. `expected / found` 是结构化字段，不是拼进 message 的字符串——这一步决定
   以后能不能被机器消费。
"""

from __future__ import annotations

from dataclasses import dataclass

#: 诊断码闭集。新增码 = 改这个表，不允许在代码里裸写字面量。
CODES: dict[str, str] = {
    "E-LEX-STRING": "字符串未闭合",
    "E-LEX-REGEX": "正则未闭合",
    "E-LEX-CHAR": "无法识别的字符",
    "E-PARSE-TOKEN": "语法错误：此处不应出现该 token",
    "E-PARSE-CLAUSE": "未知的子句",
    "E-PARSE-EXPR": "表达式不完整",
    "E-PARSE-DUP": "同一子句重复声明",
    "E-CODE-UNKNOWN": "诊断码未在闭集登记",
    "E-SEM-VERDICT": "判定结果不可聚合",
    "E-RULE-NOSCOPE": "规则缺少 scope（未声明 = 不可判定，不是全部）",
    "E-RULE-NOASSERT": "规则缺少 assert",
    "E-RULE-NOEXTRACT": "规则缺少 extract",
    "W-RULE-NOAPPLIES": "规则未声明适用平台，按全部平台处理",
    "F-DEAD-ROOT": "源码里出现写死的盘符路径",
    "F-DOCS-EXT": "docs 树内出现非文档扩展名",
    "F-BIG-FILE": "被跟踪文件超过体积阈值",
}


@dataclass(frozen=True)
class Diagnostic:
    code: str
    path: str
    line: int
    col: int
    message: str
    expected: str = ""
    found: str = ""
    severity: str = "error"

    def __post_init__(self) -> None:
        if self.code not in CODES:
            object.__setattr__(self, "code", "E-CODE-UNKNOWN")

    def render(self) -> str:
        loc = f"{self.path}:{self.line}:{self.col}"
        tail = []
        if self.expected:
            tail.append(f"expected {self.expected}")
        if self.found:
            tail.append(f"found {self.found}")
        suffix = f" ({', '.join(tail)})" if tail else ""
        return f"{loc}: {self.severity}[{self.code}]: {self.message}{suffix}"


class DiagnosticError(Exception):
    """解析/语义阶段的致命错误：带一条或一组诊断。"""

    def __init__(self, *diagnostics: Diagnostic):
        self.diagnostics = list(diagnostics)
        super().__init__(self.diagnostics[0].render() if self.diagnostics else "diagnostic error")

    def render_all(self) -> str:
        return "\n".join(d.render() for d in self.diagnostics)
