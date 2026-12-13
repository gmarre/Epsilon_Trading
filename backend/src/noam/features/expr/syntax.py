"""Lexer and parser of the TC2000-like expression language (STRATEGY_TEMPLATE section 4).

Grammar (lowest precedence first):

    expr    := or
    or      := and ("OR" and)*
    and     := not ("AND" not)*
    not     := "NOT" not | compare
    compare := sum (("<" | "<=" | ">" | ">=" | "==" | "!=") sum)*
    sum     := product (("+" | "-") product)*
    product := unary (("*" | "/") unary)*
    unary   := "-" unary | atom
    atom    := NUMBER | NAME | NAME "(" [expr ("," expr)*] ")" | "(" expr ")"

A chain `a > b > c` means `a > b AND b > c`, as written in the SPEC. Keywords and names are
case-insensitive; names are normalised to upper case, function names to lower case. A name
may carry a reference symbol: `SPY.C`, `QQQ.AVGC20`.

Error messages are in French: they are shown to the strategy author.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

COMPARISONS = ("<=", ">=", "==", "!=", "<", ">")


class ExpressionError(ValueError):
    """An expression that cannot be read or compiled, with the position of the fault."""

    def __init__(self, message: str, text: str, position: int, length: int = 1) -> None:
        self.message = message
        self.text = text
        self.position = max(0, min(position, len(text)))
        self.length = max(1, length)
        super().__init__(self.render())

    def render(self) -> str:
        caret = " " * self.position + "^" * self.length
        return f"{self.message}\n  {self.text}\n  {caret}"


# --- Syntax tree --------------------------------------------------------------------------


@dataclass(frozen=True)
class Number:
    value: float
    pos: int


@dataclass(frozen=True)
class Name:
    name: str  # upper case, with the reference prefix if any ("SPY.C")
    pos: int
    length: int


@dataclass(frozen=True)
class Call:
    func: str  # lower case
    args: tuple[Node, ...]
    pos: int
    length: int


@dataclass(frozen=True)
class Unary:
    op: str  # "-" or "NOT"
    operand: Node
    pos: int


@dataclass(frozen=True)
class Binary:
    op: str  # + - * / AND OR
    left: Node
    right: Node
    pos: int


@dataclass(frozen=True)
class Compare:
    ops: tuple[str, ...]
    operands: tuple[Node, ...]
    pos: int


Node = Number | Name | Call | Unary | Binary | Compare


def to_text(node: Node) -> str:
    """Canonical text of a tree (fully parenthesised where needed); used for hashing."""
    match node:
        case Number(value=v):
            return repr(int(v)) if v.is_integer() else repr(v)
        case Name(name=n):
            return n
        case Call(func=f, args=args):
            return f"{f}({', '.join(to_text(a) for a in args)})"
        case Unary(op="-", operand=o):
            return f"-{_wrap(o)}"
        case Unary(operand=o):
            return f"NOT {_wrap(o)}"
        case Binary(op=op, left=left, right=right):
            return f"{_wrap(left)} {op} {_wrap(right)}"
        case Compare(ops=ops, operands=operands):
            parts = [_wrap(operands[0])]
            for op, operand in zip(ops, operands[1:], strict=True):
                parts += [op, _wrap(operand)]
            return " ".join(parts)


def _wrap(node: Node) -> str:
    text = to_text(node)
    return f"({text})" if isinstance(node, Binary | Compare) else text


# --- Lexer --------------------------------------------------------------------------------

_TOKEN = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<number>\d+(?:\.\d*)?|\.\d+)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)
  | (?P<op><=|>=|==|!=|<>|[<>+\-*/(),=])
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Token:
    kind: str  # number, name, op, keyword, end
    text: str
    pos: int


KEYWORDS = {"AND", "OR", "NOT"}


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if match is None:
            raise ExpressionError(f"Caractère inattendu « {text[pos]} ».", text, pos)
        kind = match.lastgroup or ""
        value = match.group()
        if kind == "name" and value.upper() in KEYWORDS:
            tokens.append(Token("keyword", value.upper(), pos))
        elif kind == "op" and value in ("=", "<>"):
            hint = "==" if value == "=" else "!="
            raise ExpressionError(
                f"Opérateur « {value} » inconnu : utilisez « {hint} ».", text, pos, len(value)
            )
        elif kind != "space":
            tokens.append(Token(kind, value, pos))
        pos = match.end()
    tokens.append(Token("end", "", len(text)))
    return tokens


# --- Parser -------------------------------------------------------------------------------


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = tokenize(text)
        self.i = 0

    @property
    def tok(self) -> Token:
        return self.tokens[self.i]

    def error(self, message: str, token: Token | None = None) -> ExpressionError:
        token = token or self.tok
        return ExpressionError(message, self.text, token.pos, len(token.text) or 1)

    def accept(self, kind: str, *texts: str) -> Token | None:
        tok = self.tok
        if tok.kind == kind and (not texts or tok.text in texts):
            self.i += 1
            return tok
        return None

    def parse(self) -> Node:
        if self.tok.kind == "end":
            raise self.error("Expression vide.")
        node = self.or_()
        if self.tok.kind != "end":
            if self.tok.text == ")":
                raise self.error("Parenthèse fermante sans parenthèse ouvrante.")
            raise self.error(f"« {self.tok.text} » inattendu : opérateur manquant ?")
        return node

    def or_(self) -> Node:
        node = self.and_()
        while (tok := self.accept("keyword", "OR")) is not None:
            node = Binary("OR", node, self.and_(), tok.pos)
        return node

    def and_(self) -> Node:
        node = self.not_()
        while (tok := self.accept("keyword", "AND")) is not None:
            node = Binary("AND", node, self.not_(), tok.pos)
        return node

    def not_(self) -> Node:
        if (tok := self.accept("keyword", "NOT")) is not None:
            return Unary("NOT", self.not_(), tok.pos)
        return self.compare()

    def compare(self) -> Node:
        first = self.sum_()
        ops: list[str] = []
        operands = [first]
        while (tok := self.accept("op", *COMPARISONS)) is not None:
            ops.append(tok.text)
            operands.append(self.sum_())
        if not ops:
            return first
        return Compare(tuple(ops), tuple(operands), _pos(first))

    def sum_(self) -> Node:
        node = self.product()
        while (tok := self.accept("op", "+", "-")) is not None:
            node = Binary(tok.text, node, self.product(), tok.pos)
        return node

    def product(self) -> Node:
        node = self.unary()
        while (tok := self.accept("op", "*", "/")) is not None:
            node = Binary(tok.text, node, self.unary(), tok.pos)
        return node

    def unary(self) -> Node:
        if (tok := self.accept("op", "-")) is not None:
            return Unary("-", self.unary(), tok.pos)
        return self.atom()

    def atom(self) -> Node:
        tok = self.tok
        if self.accept("number") is not None:
            return Number(float(tok.text), tok.pos)
        if self.accept("name") is not None:
            if self.accept("op", "(") is not None:
                return self.call(tok)
            return Name(tok.text.upper(), tok.pos, len(tok.text))
        if self.accept("op", "(") is not None:
            node = self.or_()
            if self.accept("op", ")") is None:
                raise ExpressionError("Parenthèse non fermée.", self.text, tok.pos) from None
            return node
        if tok.kind == "end":
            raise self.error("Expression incomplète : opérande attendu en fin d'expression.")
        if tok.kind == "keyword":
            raise self.error(f"Opérande attendu avant « {tok.text} ».")
        raise self.error(f"Opérande attendu, « {tok.text} » trouvé.")

    def call(self, name: Token) -> Node:
        args: list[Node] = []
        if self.accept("op", ")") is None:
            while True:
                args.append(self.or_())
                if self.accept("op", ")") is not None:
                    break
                if self.accept("op", ",") is None:
                    if self.tok.kind == "end":
                        raise ExpressionError(
                            f"Parenthèse de « {name.text}( » non fermée.", self.text, name.pos
                        )
                    raise self.error("« , » ou « ) » attendu.")
        length = self.tokens[self.i - 1].pos + 1 - name.pos
        return Call(name.text.lower(), tuple(args), name.pos, length)


def _pos(node: Node) -> int:
    match node:
        case Binary(left=left):
            return _pos(left)
        case Compare(operands=operands):
            return _pos(operands[0])
        case _:
            return node.pos


def parse(text: str) -> Node:
    """Parse an expression; raise ExpressionError with a readable message on failure."""
    return _Parser(text).parse()
