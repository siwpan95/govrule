"""AST 节点。

刻意只有 10 个节点：这门语言的全部表达力都在这 10 个里，没有循环、没有函数定义、
没有递归。**少不是未完成，是判据**（报告 §5.4：图灵完备换不到任何东西）。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Str:
    value: str


@dataclass(frozen=True)
class Int:
    value: int


@dataclass(frozen=True)
class Regex:
    pattern: str


@dataclass(frozen=True)
class Ident:
    name: str


@dataclass(frozen=True)
class Member:
    obj: "Expr"
    attr: str


@dataclass(frozen=True)
class Call:
    name: str
    args: tuple["Expr", ...]


@dataclass(frozen=True)
class BinOp:
    op: str
    left: "Expr"
    right: "Expr"


@dataclass(frozen=True)
class Unary:
    op: str
    operand: "Expr"


Expr = Str | Int | Regex | Ident | Member | Call | BinOp | Unary


@dataclass
class Scope:
    kind: str                      # 目前只有 "repo"
    pattern: str
    exclude: tuple[str, ...] = ()


@dataclass
class Assertion:
    op: str                        # == <= >= < >
    value: int


@dataclass
class Exemption:
    """一条豁免：命中后不再计入阻断，但必须被计数。

    报告 §5.1 的 `exempt` 抽象：豁免必须**同宽于「谁有权改」**，并且分类可见。
    severity=warn 表示「报告但不阻断」，用于文档类命中（与 g01 的 report-only 同构）。
    """
    name: str
    when: "Expr"
    severity: str = "exempt"     # exempt（不计入）/ warn（计入报告不计入阻断）


@dataclass
class StructuredAssert:
    """结构化断言：比的是两个集合的关系，不是计数。

    为什么不是一个 DIFF 码（见 research/m1-notes.md）：
    「双射」在工业界没有现成原语，只能由「单射 + 双向差集」拼出来；
    而两侧缺失的**修复动作不同**（删索引项 vs 补索引项），合成一个码会丢掉诊断价值。
    """
    name: str
    args: tuple["Expr", ...] = ()


@dataclass
class Evidence:
    cite: Expr | None = None
    expected: str = ""
    found: Expr | None = None


#: 谓词表（名字 → 参数个数）。**只有这一份**：求值器与类型检查都读它。
#: 教训：两处各写一份，新增谓词时 check 会把规则判成「未知函数」——
#: 1.31.9 加 `generated()` 时 47 个 selftest 用例就是这么一起红的。
PREDICATE_ARITY = {"matches": 2, "is-dead": 1, "generated": 0}


@dataclass
class Rule:
    rule_id: str
    line: int
    scope: Scope | None = None
    select: str | None = None      # "file" | "line"
    extract: Call | None = None
    where: Expr | None = None
    assertion: Assertion | StructuredAssert | None = None
    evidence: Evidence = field(default_factory=Evidence)
    severity: str = "blocking"
    platforms: tuple[str, ...] = ("nt", "posix")
    code: str = "F-DEAD-ROOT"      # 诊断码，必须是 diagnostics.CODES 里的闭集成员
    #: experimental：默认不跑。给「能力已实现但语料上零命中」的判据一个诚实的归宿——
    #: 删掉会丢掉能力，常驻又要付代价（实测 g03b：78 仓零命中、+2.2% 耗时）。
    status: str = "active"         # active | experimental
    #: 本判据对**目标仓**的假设（如 has_python_files / has_docs_dir）。
    #: 假设不成立时判据应记 SKIP 而不是 UNKNOWN；语料清单里的假设必须能在这里找到出处，
    #: 否则「按假设选仓」只是口号——两处各写各的，迟早对不上。
    assumes: tuple[str, ...] = ()
    #: 判据的粒度：line（默认，问题随行）或 file（文件级布尔事实，如「是否登记进索引」）。
    #: 基线键据此取值——文件级事实用行号做键，顶部插一行就会让全部键失效（实测 606 条）。
    granularity: str = "line"      # line | file
    exemptions: list[Exemption] = field(default_factory=list)
    source: str = ""            # 规则文件路径（诊断定位用）

    #: 报告里每一条规则都必须能回答「我到底看了什么」
    def describe(self) -> str:
        bits = [self.rule_id]
        if self.scope:
            bits.append(f"scope={self.scope.pattern}")
        if self.extract:
            bits.append(f"extract={self.extract.name}")
        if self.assertion:
            bits.append(f"assert count {self.assertion.op} {self.assertion.value}")
        return " ".join(bits)
