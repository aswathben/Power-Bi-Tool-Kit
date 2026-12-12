"""Translate Tableau calculations to DAX.

A formula is parsed to a tree and the tree is emitted as DAX. Anything without a
known-equivalent translation raises Unsupported, so it is reported, never guessed.
"""
import re
from dataclasses import dataclass, field

AUTO, REVIEW, MANUAL = "Automated", "Review", "Manual"


class Unsupported(Exception):
    """No safe automatic translation exists."""


TOKEN_RE = re.compile(r"""
    (?P<ws>\s+|//[^\n]*|/\*.*?\*/)
  | (?P<date>\#[^#]+\#)
  | (?P<str>"(?:[^"]|"")*"|'(?:[^']|'')*')
  | (?P<num>\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)
  | (?P<field>\[(?:[^\]]|\]\])*\](?:\.\[(?:[^\]]|\]\])*\])?)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op><>|!=|<=|>=|==|[-+*/%^=<>(){},:])
""", re.X | re.S)

AGGS = {"SUM": "SUM", "AVG": "AVERAGE", "MIN": "MIN", "MAX": "MAX", "COUNT": "COUNTA",
        "COUNTD": "DISTINCTCOUNTNOBLANK", "MEDIAN": "MEDIAN", "STDEV": "STDEV.S",
        "STDEVP": "STDEV.P", "VAR": "VAR.S", "VARP": "VAR.P", "ATTR": "SELECTEDVALUE",
        "PERCENTILE": "PERCENTILE.INC"}
ITERATORS = {"SUM": "SUMX", "AVG": "AVERAGEX", "MIN": "MINX", "MAX": "MAXX", "COUNT": "COUNTAX",
             "MEDIAN": "MEDIANX", "STDEV": "STDEVX.S", "STDEVP": "STDEVX.P",
             "VAR": "VARX.S", "VARP": "VARX.P"}
TABLE_CALCS = {"TOTAL", "INDEX", "FIRST", "LAST", "SIZE", "LOOKUP", "PREVIOUS_VALUE", "RANK",
               "RANK_DENSE", "RANK_MODIFIED", "RANK_PERCENTILE", "RANK_UNIQUE"}
USER_FUNCS = {"USERNAME", "FULLNAME", "ISMEMBEROF", "ISUSERNAME", "ISFULLNAME", "USERDOMAIN"}
SIMPLE = {  # name: (DAX name, min args, max args, result type)
    "ABS": ("ABS", 1, 1, "num"), "SQRT": ("SQRT", 1, 1, "num"), "EXP": ("EXP", 1, 1, "num"),
    "LN": ("LN", 1, 1, "num"), "POWER": ("POWER", 2, 2, "num"), "SIGN": ("SIGN", 1, 1, "num"),
    "PI": ("PI", 0, 0, "num"), "SIN": ("SIN", 1, 1, "num"), "COS": ("COS", 1, 1, "num"),
    "TAN": ("TAN", 1, 1, "num"), "RADIANS": ("RADIANS", 1, 1, "num"),
    "DEGREES": ("DEGREES", 1, 1, "num"), "LEN": ("LEN", 1, 1, "num"), "LEFT": ("LEFT", 2, 2, "str"),
    "RIGHT": ("RIGHT", 2, 2, "str"), "UPPER": ("UPPER", 1, 1, "str"), "LOWER": ("LOWER", 1, 1, "str"),
    "TODAY": ("TODAY", 0, 0, "date"), "NOW": ("NOW", 0, 0, "date"), "YEAR": ("YEAR", 1, 1, "num"),
    "QUARTER": ("QUARTER", 1, 1, "num"), "MONTH": ("MONTH", 1, 1, "num"), "DAY": ("DAY", 1, 1, "num"),
    "MAKEDATE": ("DATE", 3, 3, "date"), "IFNULL": ("COALESCE", 2, 2, None),
    "CONTAINS": ("CONTAINSSTRINGEXACT", 2, 2, "bool"), "REPLACE": ("SUBSTITUTE", 3, 3, "str"),
    "DIV": ("QUOTIENT", 2, 2, "num"), "ISNULL": ("ISBLANK", 1, 1, "bool"),
}
TYPE_OF = {"integer": "num", "real": "num", "string": "str", "date": "date", "datetime": "date",
           "boolean": "bool"}


def tokenize(text):
    tokens, pos = [], 0
    while pos < len(text):
        m = TOKEN_RE.match(text, pos)
        if not m:
            raise Unsupported(f"unrecognised text near '{text[pos:pos + 15]}'")
        pos = m.end()
        if m.lastgroup != "ws":
            tokens.append((m.lastgroup, m.group()))
    return tokens + [("end", "")]


class Parser:
    """Recursive-descent parser for the Tableau calculation language."""

    def __init__(self, text):
        self.tokens, self.i = tokenize(text), 0

    def peek(self, *values):
        kind, value = self.tokens[self.i]
        return kind in ("name", "op") and value.upper() in values

    def take(self, *values):
        if self.peek(*values):
            self.i += 1
            return self.tokens[self.i - 1][1].upper()
        return None

    def need(self, value):
        if not self.take(value):
            raise Unsupported(f"expected {value} near '{self.tokens[self.i][1]}'")

    def parse(self):
        node = self.or_()
        if self.tokens[self.i][0] != "end":
            raise Unsupported(f"unexpected '{self.tokens[self.i][1]}'")
        return node

    def _left(self, below, *ops):
        node = below()
        while True:
            op = self.take(*ops)
            if not op:
                return node
            node = ("bin", op, node, below())

    def or_(self):
        return self._left(self.and_, "OR")

    def and_(self):
        return self._left(self.not_, "AND")

    def not_(self):
        return ("not", self.not_()) if self.take("NOT") else self.compare()

    def compare(self):
        node = self._left(self.add, "=", "==", "<>", "!=", "<", ">", "<=", ">=")
        if self.take("IN"):
            self.need("(")
            return ("in", node, self._args(")"))
        return node

    def add(self):
        return self._left(self.mul, "+", "-")

    def mul(self):
        return self._left(self.unary, "*", "/", "%")

    def unary(self):
        if self.take("-"):
            return ("neg", self.unary())
        self.take("+")
        return self.power()

    def power(self):
        node = self.primary()
        return ("bin", "^", node, self.unary()) if self.take("^") else node

    def _args(self, close):
        args = []
        if self.take(close):
            return args
        while True:
            args.append(self.or_())
            if self.take(close):
                return args
            self.need(",")

    def primary(self):
        kind, value = self.tokens[self.i]
        if kind == "num":
            self.i += 1
            return ("num", value)
        if kind == "str":
            self.i += 1
            q = value[0]
            return ("str", value[1:-1].replace(q * 2, q))
        if kind == "date":
            self.i += 1
            return ("date", value[1:-1].strip())
        if kind == "field":
            self.i += 1
            parts = re.findall(r"\[((?:[^\]]|\]\])*)\]", value)
            parts = [p.replace("]]", "]") for p in parts]
            return ("field", parts[0] if len(parts) == 2 else "", parts[-1])
        if self.take("("):
            node = self.or_()
            self.need(")")
            return node
        if self.take("{"):
            return self._lod()
        if self.take("IF"):
            return self._if()
        if self.take("CASE"):
            return self._case()
        if kind == "name":
            self.i += 1
            name = value.upper()
            if name in ("TRUE", "FALSE", "NULL"):
                return ("const", name)
            self.need("(")
            return ("call", name, self._args(")"))
        raise Unsupported(f"unexpected '{value or 'end of formula'}'")

    def _lod(self):
        scope, dims = "FIXED", []
        if self.peek("FIXED", "INCLUDE", "EXCLUDE"):
            scope = self.take("FIXED", "INCLUDE", "EXCLUDE")
            while not self.take(":"):
                dims.append(self.primary())
                self.take(",")
        node = ("lod", scope, dims, self.or_())
        self.need("}")
        return node

    def _if(self):
        branches = []
        while True:
            cond = self.or_()
            self.need("THEN")
            branches.append((cond, self.or_()))
            if not self.take("ELSEIF"):
                break
        other = self.or_() if self.take("ELSE") else None
        self.need("END")
        return ("if", branches, other)

    def _case(self):
        subject, branches = self.or_(), []
        while self.take("WHEN"):
            value = self.or_()
            self.need("THEN")
            branches.append((value, self.or_()))
        other = self.or_() if self.take("ELSE") else None
        self.need("END")
        return ("case", subject, branches, other)


def children(node):
    """Yield the direct sub-expressions of a tree node."""
    stack = list(node[1:])
    while stack:
        item = stack.pop()
        if isinstance(item, tuple) and item and isinstance(item[0], str) and item[0] in NODE_KINDS:
            yield item
        elif isinstance(item, (list, tuple)):
            stack.extend(item)


NODE_KINDS = {"num", "str", "date", "const", "field", "bin", "not", "neg", "in", "call", "lod", "if", "case"}


def walk(node):
    yield node
    for child in children(node):
        yield from walk(child)


def dax_str(text):
    return '"' + str(text).replace('"', '""') + '"'


def dax_table(name):
    return "'" + name.replace("'", "''") + "'"


def dax_col(table, column):
    return f"{dax_table(table)}[{column.replace(']', ']]')}]"


def dax_measure(name):
    return f"[{name.replace(']', ']]')}]"


def dax_date(text):
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?", text)
    if m:
        y, mo, d = (int(x) for x in m.groups()[:3])
    else:
        us = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})$", text)
        if not us:
            raise Unsupported(f"date literal #{text}#")
        mo, d, y = (int(x) for x in us.groups())
    out = f"DATE({y}, {mo}, {d})"
    if m and m.group(4):
        out += f" + TIME({int(m.group(4))}, {int(m.group(5))}, {int(m.group(6) or 0)})"
        out = f"({out})"
    return out


@dataclass
class Target:
    """What a field name resolves to in the Power BI model."""
    kind: str                 # column, measure, param, numrec, blend
    table: str = ""
    name: str = ""
    dtype: str = "any"
    literal: str = ""         # params: default value as DAX
    tree: tuple = None        # columns that are a single LOD expression


@dataclass
class Result:
    dax: str
    is_measure: bool
    dtype: str
    status: str = AUTO
    notes: list = field(default_factory=list)


class Translator:
    """Emits DAX for one formula. `resolve(ds, name)` returns a Target."""

    def __init__(self, resolve, home_table):
        self.resolve, self.home = resolve, home_table
        self.notes, self.status = [], AUTO
        self.in_measure = True

    def review(self, note):
        self.status = REVIEW
        if note not in self.notes:
            self.notes.append(note)

    def translate(self, formula):
        tree = Parser(formula).parse()
        measure = self.in_measure = self.is_aggregate(tree)
        dax, dtype = self.emit(tree, "agg" if measure else "row")
        return Result(dax, measure, dtype, self.status, self.notes)

    def is_aggregate(self, node):
        kind = node[0]
        if kind == "lod":
            return node[1] != "FIXED"
        if kind == "call" and (node[1] in TABLE_CALCS or node[1].startswith(("RUNNING_", "WINDOW_"))):
            return True
        if kind == "call" and node[1] in AGGS and not (node[1] in ("MIN", "MAX") and len(node[2]) == 2):
            return True
        if kind == "field":
            return self.resolve(node[1], node[2]).kind == "measure"
        return any(self.is_aggregate(c) for c in children(node))

    def tables(self, node):
        found = set()
        for n in walk(node):
            if n[0] == "field":
                t = self.resolve(n[1], n[2])
                if t.kind == "column":
                    found.add(t.table)
                elif t.kind == "numrec":
                    found.add(t.table)
        return found

    def one_table(self, node):
        found = self.tables(node)
        if len(found) > 1:
            raise Unsupported("the formula combines columns from several tables: " + ", ".join(sorted(found)))
        return found.pop() if found else self.home

    # -- emit ------------------------------------------------------------
    def emit(self, node, mode):
        return getattr(self, "_" + node[0])(node, mode)

    def _num(self, node, mode):
        return node[1], "num"

    def _str(self, node, mode):
        return dax_str(node[1]), "str"

    def _date(self, node, mode):
        return dax_date(node[1]), "date"

    def _const(self, node, mode):
        return {"TRUE": ("TRUE()", "bool"), "FALSE": ("FALSE()", "bool"), "NULL": ("BLANK()", "any")}[node[1]]

    def _field(self, node, mode):
        t = self.resolve(node[1], node[2])
        if t.kind == "blend":
            raise Unsupported(f"uses a blended data source ({t.name})")
        if t.kind == "param":
            if not self.in_measure:
                self.review(f"uses parameter '{t.name}' at its default value, because calculated "
                            "columns do not react to slicers")
                return t.literal, t.dtype
            return dax_measure(t.name), t.dtype
        if t.kind == "numrec":
            return "1", "num"
        if t.kind == "measure":
            if mode == "row":
                raise Unsupported(f"uses the aggregate '{t.name}' inside a row-level expression")
            return dax_measure(t.name), t.dtype
        if mode == "agg":
            raise Unsupported(f"mixes the unaggregated field '{t.name}' with aggregates")
        return dax_col(t.table, t.name), t.dtype

    def _neg(self, node, mode):
        return f"-({self.emit(node[1], mode)[0]})", "num"

    def _not(self, node, mode):
        return f"NOT ({self.emit(node[1], mode)[0]})", "bool"

    def _in(self, node, mode):
        left = self.emit(node[1], mode)[0]
        return f"{left} IN {{{', '.join(self.emit(a, mode)[0] for a in node[2])}}}", "bool"

    def _bin(self, node, mode):
        _, op, a, b = node
        (left, lt), (right, rt) = self.emit(a, mode), self.emit(b, mode)
        if op == "/":
            return f"DIVIDE({left}, {right})", "num"
        if op == "%":
            self.review("MOD gives a different sign from Tableau's % for negative numbers")
            return f"MOD({left}, {right})", "num"
        if op in ("AND", "OR"):
            return f"({left} {'&&' if op == 'AND' else '||'} {right})", "bool"
        if op in ("=", "==", "<>", "!=", "<", ">", "<=", ">="):
            return f"({left} {({'=': '==', '!=': '<>'}).get(op, op)} {right})", "bool"
        if op == "+" and "str" in (lt, rt):
            return f"({left} & {right})", "str"
        if op == "+" and "any" in (lt, rt) and "num" not in (lt, rt) and "date" not in (lt, rt):
            raise Unsupported("cannot tell whether + adds numbers or joins text")
        dtype = "num" if op not in "+-" or lt == rt else ("date" if "date" in (lt, rt) else "num")
        return f"({left} {op} {right})", dtype

    def _if(self, node, mode):
        parts, dtype = [], "any"
        for cond, value in node[1]:
            c = self.emit(cond, mode)[0]
            v, t = self.emit(value, mode)
            dtype = t if dtype == "any" else dtype
            parts.append((c, v))
        other, t = self.emit(node[2], mode) if node[2] else ("BLANK()", "any")
        dtype = t if dtype == "any" else dtype
        if len(parts) == 1:
            tail = "" if node[2] is None else f", {other}"
            return f"IF({parts[0][0]}, {parts[0][1]}{tail})", dtype
        body = ", ".join(f"{c}, {v}" for c, v in parts)
        return f"SWITCH(TRUE(), {body}, {other})", dtype

    def _case(self, node, mode):
        subject = self.emit(node[1], mode)[0]
        parts, dtype = [], "any"
        for key, value in node[2]:
            v, t = self.emit(value, mode)
            dtype = t if dtype == "any" else dtype
            parts.append(f"{self.emit(key, mode)[0]}, {v}")
        tail = f", {self.emit(node[3], mode)[0]}" if node[3] else ""
        return f"SWITCH({subject}, {', '.join(parts)}{tail})", dtype

    # -- level of detail ---------------------------------------------------
    def _lod_calc(self, node):
        """Return (CALCULATE expression, table, dimension column refs) for an LOD node."""
        _, scope, dims, body = node
        if any(n[0] == "lod" for n in walk(body)):
            raise Unsupported("nested level-of-detail expressions")
        table = self.one_table(node)
        cols = []
        for d in dims:
            t = self.resolve(d[1], d[2]) if d[0] == "field" else None
            if t is None or t.kind != "column":
                raise Unsupported("level-of-detail dimension is not a plain field")
            cols.append(dax_col(t.table, t.name))
        inner = self.emit(body, "agg")[0]
        if scope == "FIXED":
            modifier = f"ALLEXCEPT({dax_table(table)}, {', '.join(cols)})" if cols else f"ALL({dax_table(table)})"
            return f"CALCULATE({inner}, {modifier})", table, cols
        if scope == "EXCLUDE":
            return f"CALCULATE({inner}, REMOVEFILTERS({', '.join(cols)}))", table, cols
        return f"CALCULATE({inner})", table, cols

    def _lod(self, node, mode):
        self.review("level-of-detail expression: compare totals with Tableau")
        if node[1] == "INCLUDE":
            raise Unsupported("INCLUDE needs an aggregation around it")
        return self._lod_calc(node)[0], "num"

    def _agg_of_lod(self, name, node):
        self.review("level-of-detail expression: compare totals with Tableau")
        calc, table, cols = self._lod_calc(node)
        if node[1] == "EXCLUDE" or not cols:
            return calc, "num"
        if name not in ITERATORS:
            raise Unsupported(f"{name} of a level-of-detail expression")
        return f"{ITERATORS[name]}(SUMMARIZE({dax_table(table)}, {', '.join(cols)}), {calc})", "num"

    # -- functions -----------------------------------------------------------
    def _aggregate(self, name, args, mode):
        if mode == "row":
            raise Unsupported(f"{name} inside a row-level expression")
        want = 2 if name == "PERCENTILE" else 1
        if len(args) != want:
            raise Unsupported(f"{name} with {len(args)} arguments")
        arg = args[0]
        target = self.resolve(arg[1], arg[2]) if arg[0] == "field" else None
        if arg[0] == "lod":
            return self._agg_of_lod(name, arg)
        if target is not None:
            if target.kind == "column" and target.tree:
                return self._agg_of_lod(name, target.tree)
            if target.kind == "numrec" and name in ("SUM", "COUNT"):
                return f"COUNTROWS({dax_table(target.table)})", "num"
            if target.kind == "measure":
                raise Unsupported(f"{name} of the aggregate '{target.name}'")
        table = self.one_table(arg)
        value, dtype = self.emit(arg, "row")
        out = "num" if name not in ("MIN", "MAX", "ATTR") else dtype
        if name == "PERCENTILE":
            k = self.emit(args[1], "agg")[0]
            return f"PERCENTILEX.INC({dax_table(table)}, {value}, {k})", "num"
        if target is not None and target.kind == "column":
            return f"{AGGS[name]}({value})", out
        if name == "ATTR":
            raise Unsupported("ATTR of an expression")
        if name == "COUNTD":
            return (f'COUNTROWS(FILTER(DISTINCT(SELECTCOLUMNS({dax_table(table)}, "@v", {value})), '
                    "NOT ISBLANK([@v])))"), "num"
        return f"{ITERATORS[name]}({dax_table(table)}, {value})", out

    def _call(self, node, mode):
        _, name, args = node
        if name in AGGS and not (name in ("MIN", "MAX") and len(args) == 2):
            return self._aggregate(name, args, mode)
        if name == "TOTAL" and len(args) == 1:
            self.review("TOTAL covers everything selected in the visual; check it if the Tableau "
                        "view computes it per pane or along one direction")
            return f"CALCULATE({self.emit(args[0], 'agg')[0]}, ALLSELECTED())", "num"
        if name in TABLE_CALCS or name.startswith(("RUNNING_", "WINDOW_")):
            raise Unsupported(f"table calculation {name} depends on the layout of the view")
        if name in USER_FUNCS:
            if name != "USERNAME" or args:
                raise Unsupported(f"{name} (Tableau user or group) has no direct equivalent")
            self.review("Power BI returns the sign-in email, which may differ from the Tableau user name")
            return "USERPRINCIPALNAME()", "str"
        if name in SIMPLE:
            dax, low, high, dtype = SIMPLE[name]
            if not low <= len(args) <= high:
                raise Unsupported(f"{name} with {len(args)} arguments")
            out = [self.emit(a, mode) for a in args]
            return f"{dax}({', '.join(o[0] for o in out)})", dtype or out[0][1]
        handler = getattr(self, "fn_" + name.lower(), None)
        if handler is None:
            raise Unsupported(f"function {name} has no automatic translation")
        try:
            return handler(mode, *args)
        except TypeError as exc:
            raise Unsupported(f"{name} with {len(args)} arguments") from exc

    def _v(self, node, mode):
        return self.emit(node, mode)[0]

    def fn_min(self, mode, a, b):
        return f"MIN({self._v(a, mode)}, {self._v(b, mode)})", self.emit(a, mode)[1]

    def fn_max(self, mode, a, b):
        return f"MAX({self._v(a, mode)}, {self._v(b, mode)})", self.emit(a, mode)[1]

    def fn_zn(self, mode, a):
        return f"COALESCE({self._v(a, mode)}, 0)", "num"

    def fn_iif(self, mode, cond, yes, no, unknown=None):
        if unknown is not None:
            raise Unsupported("IIF with a fourth argument")
        (y, t), (n, t2) = self.emit(yes, mode), self.emit(no, mode)
        return f"IF({self._v(cond, mode)}, {y}, {n})", t if t != "any" else t2

    def fn_int(self, mode, a):
        v, t = self.emit(a, mode)
        return (f"TRUNC(VALUE({v}))" if t == "str" else f"TRUNC({v})"), "num"

    def fn_float(self, mode, a):
        v, t = self.emit(a, mode)
        return (f"VALUE({v})" if t == "str" else f"CONVERT({v}, DOUBLE)"), "num"

    def fn_str(self, mode, a):
        v, t = self.emit(a, mode)
        if t == "date":
            self.review("text form of a date may look different")
        return f"CONVERT({v}, STRING)", "str"

    def fn_round(self, mode, a, n=None):
        return f"ROUND({self._v(a, mode)}, {self._v(n, mode) if n else 0})", "num"

    def fn_ceiling(self, mode, a):
        return f"-INT(-({self._v(a, mode)}))", "num"

    def fn_floor(self, mode, a):
        return f"INT({self._v(a, mode)})", "num"

    def fn_square(self, mode, a):
        return f"POWER({self._v(a, mode)}, 2)", "num"

    def fn_log(self, mode, a, b=None):
        return f"LOG({self._v(a, mode)}, {self._v(b, mode) if b else 10})", "num"

    def fn_trim(self, mode, a):
        self.review("DAX TRIM also removes repeated spaces inside the text")
        return f"TRIM({self._v(a, mode)})", "str"

    def fn_mid(self, mode, s, start, length=None):
        v = self._v(s, mode)
        return f"MID({v}, {self._v(start, mode)}, {self._v(length, mode) if length else f'LEN({v})'})", "str"

    def fn_startswith(self, mode, s, prefix):
        p = self._v(prefix, mode)
        return f"EXACT(LEFT({self._v(s, mode)}, LEN({p})), {p})", "bool"

    def fn_endswith(self, mode, s, suffix):
        p = self._v(suffix, mode)
        return f"EXACT(RIGHT({self._v(s, mode)}, LEN({p})), {p})", "bool"

    def fn_find(self, mode, s, sub, start=None):
        return f"FIND({self._v(sub, mode)}, {self._v(s, mode)}, {self._v(start, mode) if start else 1}, 0)", "num"

    def fn_date(self, mode, a):
        v, t = self.emit(a, mode)
        if t == "str":
            self.review("text to date conversion depends on the regional date format")
            return f"DATEVALUE({v})", "date"
        if t != "date":
            raise Unsupported("DATE of a number")
        return f"IF(ISBLANK({v}), BLANK(), DATE(YEAR({v}), MONTH({v}), DAY({v})))", "date"

    @staticmethod
    def _part(node):
        if node[0] != "str":
            raise Unsupported("date part must be written as text")
        return node[1].lower()

    def _week_note(self):
        self.review("week numbering and week start day can differ from Tableau")

    def fn_week(self, mode, d):
        return self.fn_datepart(mode, ("str", "week"), d)

    def fn_datepart(self, mode, part, d, start=None):
        name = {"year": "YEAR", "quarter": "QUARTER", "month": "MONTH", "day": "DAY", "hour": "HOUR",
                "minute": "MINUTE", "second": "SECOND", "week": "WEEKNUM", "weekday": "WEEKDAY"}.get(self._part(part))
        if not name:
            raise Unsupported(f"date part '{self._part(part)}'")
        if name.startswith("WEEK"):
            self._week_note()
        return f"{name}({self._v(d, mode)})", "num"

    def fn_datename(self, mode, part, d, start=None):
        fmt = {"year": "yyyy", "month": "mmmm", "weekday": "dddd", "day": "d"}.get(self._part(part))
        if not fmt:
            raise Unsupported(f"DATENAME '{self._part(part)}'")
        return f"FORMAT({self._v(d, mode)}, {dax_str(fmt)})", "str"

    def fn_datetrunc(self, mode, part, d, start=None):
        if self._part(part) == "week":
            self._week_note()
        return date_trunc(self._part(part), self._v(d, mode)), "date"

    def fn_dateadd(self, mode, part, n, d):
        p, count, v = self._part(part), self._v(n, mode), self._v(d, mode)
        if p in ("month", "quarter", "year"):
            factor = {"month": 1, "quarter": 3, "year": 12}[p]
            return f"EDATE({v}, {count if factor == 1 else f'{factor} * ({count})'})", "date"
        per_day = {"day": "", "dayofyear": "", "weekday": "", "week": " * 7", "hour": " / 24",
                   "minute": " / 1440", "second": " / 86400"}
        if p not in per_day:
            raise Unsupported(f"date part '{p}'")
        return f"({v} + ({count}){per_day[p]})", "date"

    def fn_datediff(self, mode, part, a, b, start=None):
        p = self._part(part)
        if p not in ("year", "quarter", "month", "week", "day", "hour", "minute", "second"):
            raise Unsupported(f"date part '{p}'")
        if p == "week":
            self._week_note()
        return f"DATEDIFF({self._v(a, mode)}, {self._v(b, mode)}, {p.upper()})", "num"

    def fn_split(self, mode, s, delim, n):
        if n[0] != "num":
            raise Unsupported("SPLIT counting from the right")
        self.review("SPLIT assumes the text never contains the | character")
        return f'PATHITEM(SUBSTITUTE({self._v(s, mode)}, {self._v(delim, mode)}, "|"), {n[1]})', "str"


def date_trunc(part, v):
    body = {"year": f"DATE(YEAR({v}), 1, 1)",
            "quarter": f"DATE(YEAR({v}), 3 * QUARTER({v}) - 2, 1)",
            "month": f"DATE(YEAR({v}), MONTH({v}), 1)",
            "day": f"DATE(YEAR({v}), MONTH({v}), DAY({v}))",
            "week": f"DATE(YEAR({v}), MONTH({v}), DAY({v})) - WEEKDAY({v}) + 1"}.get(part)
    if not body:
        raise Unsupported(f"date part '{part}'")
    return f"IF(ISBLANK({v}), BLANK(), {body})"
