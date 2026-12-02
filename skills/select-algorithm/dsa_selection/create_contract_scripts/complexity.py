"""Asymptotic bounds as sums of monomials, parsed from text and compared by dominance.

INTENT: Let the validator decide, without a model's judgement, whether an encyclopedia cost
    satisfies a contract bound such as "worst-case query time O(log n)".
OWNS: The bound grammar, the monomial order, case compatibility and variable substitution.
INPUTS: Expressions like "n log n", "V + E log V", "2^n n^2", "m alpha(n)", "n^1.5 / log n";
    variable relations like {"E": "V^2"} (E = O(V^2)).
OUTPUTS: `terms` lists ([{var: {exp, poly, log, loglog, ack_inv}}]) and boolean comparisons.
INVARIANTS: A comparison that cannot be decided returns False (fail closed). Constants are
    dropped: O(1) is [{}]. An amortized bound never satisfies a worst-case one.
EXCLUDES: Constant factors, galactic-algorithm judgement, lower bounds (Omega records).
SOURCE_OF_TRUTH: none — skill-internal; encoding follows the encyclopedia structure research
    (sum-of-monomials, per-case records, fail closed on incomparable variables).
"""

from __future__ import annotations

import re

KEYS = ("exp", "poly", "log", "loglog", "ack_inv")  # dominance order, most significant first

# Which entry cases may satisfy a contract case. Worst-case is the strongest guarantee.
SATISFIES = {
    "worst": {"worst"},
    "amortized": {"worst", "amortized"},
    "whp": {"worst", "whp"},
    "expected": {"worst", "expected"},  # whp does not bound the expectation when the failure tail is unbounded
    "average": {"worst", "whp", "expected", "average", "amortized"},
    "best": {"worst", "whp", "expected", "average", "amortized", "best"},
}

_TOKEN = re.compile(r"\s*(loglog|log|alpha|sqrt|[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|\^|\+|\*|/|\(|\))")


class BoundSyntaxError(ValueError):
    """The expression is not in the bound grammar."""


def _tokens(text: str) -> list[str]:
    text = text.strip()
    if text.upper().startswith(("O(", "THETA(")) and text.endswith(")"):
        text = text[text.index("(") + 1:-1]
    out, pos = [], 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match:
            raise BoundSyntaxError(f"cannot read {text[pos:]!r} in {text!r}")
        out.append(match.group(1))
        pos = match.end()
    return out


def _mul(a: dict, b: dict, sign: float = 1.0) -> dict:
    out = {var: dict(exps) for var, exps in a.items()}
    for var, exps in b.items():
        slot = out.setdefault(var, {})
        for key, value in exps.items():
            slot[key] = slot.get(key, 0) + sign * value if key != "exp" else max(slot.get(key, 0), value)
    return {var: {k: v for k, v in exps.items() if v} for var, exps in out.items() if any(exps.values())}


class _Parser:
    def __init__(self, tokens: list[str]):
        self.tokens, self.i = tokens, 0

    def peek(self) -> str | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self, expected: str | None = None) -> str:
        token = self.peek()
        if token is None or (expected and token != expected):
            raise BoundSyntaxError(f"expected {expected or 'a token'}, got {token!r}")
        self.i += 1
        return token

    def number(self) -> float:
        token = self.take()
        try:
            return float(token)
        except ValueError as exc:
            raise BoundSyntaxError(f"expected a number, got {token!r}") from exc

    def power(self) -> float:
        if self.peek() == "^":
            self.take("^")
            return self.number()
        return 1.0

    def variable(self) -> str:
        if self.peek() == "(":
            self.take("(")
            name = self.take()
            self.take(")")
            return name
        return self.take()

    def factor(self) -> dict:
        token = self.take()
        if token in ("+", "*", "/", "^", ")"):
            raise BoundSyntaxError(f"unexpected {token!r}")
        if token in ("log", "loglog"):
            k = self.power()
            return {self.variable(): {token: k}}
        if token == "alpha":
            return {self.variable(): {"ack_inv": 1.0}}
        if token == "sqrt":
            if self.peek() != "(":
                return {self.variable(): {"poly": 0.5}}
            self.take("(")
            inner = self.product()
            self.take(")")
            return {var: {k: v * 0.5 if k != "exp" else v for k, v in exps.items()} for var, exps in inner.items()}
        if token == "(":
            inner = self.product()
            self.take(")")
            return inner
        if re.fullmatch(r"\d+(?:\.\d+)?", token):
            if self.peek() == "^":  # b^n
                self.take("^")
                return {self.take(): {"exp": float(token)}}
            return {}
        return {token: {"poly": self.power()}}

    def product(self) -> dict:
        term = self.factor()
        while self.peek() not in (None, "+", ")"):
            if self.peek() == "*":
                self.take("*")
            sign = 1.0
            if self.peek() == "/":
                self.take("/")
                sign = -1.0
            term = _mul(term, self.factor(), sign)
        return term

    def expr(self) -> list[dict]:
        terms = [self.product()]
        while self.peek() == "+":
            self.take("+")
            terms.append(self.product())
        if self.peek() is not None:
            raise BoundSyntaxError(f"unexpected {self.peek()!r}")
        return terms


def parse(text: str) -> list[dict]:
    """Parse a bound expression into a sum of monomials; "1" gives [{}]."""
    return _Parser(_tokens(text)).expr()


def _key(exps: dict) -> tuple:
    return tuple(exps.get(k, 0) for k in KEYS)


def substitute(term: dict, relations: dict[str, list[dict]]) -> dict:
    """Replace each related variable by its single-monomial upper bound (E -> V^2)."""
    out: dict = {}
    for var, exps in term.items():
        bound = relations.get(var)
        if not bound or len(bound) != 1 or exps.get("exp"):
            out = _mul(out, {var: exps})
            continue
        poly = exps.get("poly", 0)
        replaced: dict = {}
        for bvar, bexps in bound[0].items():
            # var^p -> bound^p; log^k var -> log^k of the bound's dominant variable.
            slot = {"poly": bexps.get("poly", 0) * poly, "log": bexps.get("log", 0) * poly}
            for key in ("log", "loglog", "ack_inv"):
                if exps.get(key):
                    slot[key] = slot.get(key, 0) + exps[key]
            replaced = _mul(replaced, {bvar: {k: v for k, v in slot.items() if v}})
        out = _mul(out, replaced)
    return out


def term_leq(a: dict, b: dict, relations: dict[str, list[dict]] | None = None) -> bool:
    """True when monomial a = O(b); every variable of a must be bounded in b.

    Relations (E = O(V^2)) are upper bounds, so they may only enlarge the cost side `a`;
    substituting them into the bound `b` would inflate it and accept an O(V^2) cost against
    O(E log V) on sparse graphs (round-1 correctness audit).
    """
    if _direct_leq(a, b):
        return True
    return bool(relations) and _direct_leq(substitute(a, relations), b)


def _direct_leq(a: dict, b: dict) -> bool:
    return all(_key(exps) <= _key(b.get(var, {})) for var, exps in a.items())


def sum_leq(a: list[dict], b: list[dict], relations: dict[str, list[dict]] | None = None) -> bool:
    """True when every term of a is dominated by some term of b."""
    return all(any(term_leq(x, y, relations) for y in b) for x in a)


def parse_relations(raw: dict[str, str] | None) -> dict[str, list[dict]]:
    """Parse {"E": "V^2"} into substitutable bounds."""
    return {var: parse(expr) for var, expr in (raw or {}).items()}


def case_satisfies(contract_case: str, entry_case: str) -> bool:
    return entry_case in SATISFIES.get(contract_case, set())
