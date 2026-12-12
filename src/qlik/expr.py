"""Qlik expressions: parse once, then write DAX (charts, master items) or M (load script).

Anything without a safe equivalent raises Unsupported, so the caller can leave a
placeholder instead of guessing.
"""
import re
from dataclasses import dataclass, field
from src.migrator.dax import AUTO, MANUAL, REVIEW, Unsupported, dax_col, dax_str, dax_table

AGGS = {"sum", "count", "avg", "min", "max", "median", "only", "concat", "stdev", "fractile", "mode",
        "firstsortedvalue", "maxstring", "minstring", "aggr"}
CHART_FUNCS = {"above", "below", "before", "after", "rowno", "column", "top", "bottom", "noofrows", "rank",
               "hrank", "dimensionality", "secondarydimensionality", "first", "last", "columnno", "noofcolumns"}
NAME_START = re.compile(r"[A-Za-z_@$%#À-￿]")
NAME_CHARS = re.compile(r"[\w.#$%@À-￿]*")
NUMBER = re.compile(r"\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?")


# -- dollar-sign expansion ------------------------------------------------------
def expand(text, variables, depth=0):
    """Textual $(var) expansion as Qlik does it. $(=expr) is kept for the parser."""
    if depth > 10:
        raise Unsupported("variables refer to each other in a loop")
    out, i = [], 0
    lower = {k.lower(): v for k, v in variables.items()}
    while i < len(text):
        j = text.find("$(", i)
        if j < 0:
            out.append(text[i:])
            break
        out.append(text[i:j])
        end = match_paren(text, j + 1)
        inner = text[j + 2:end].strip()
        if inner.startswith("="):
            out.append(text[j:end + 1])
        else:
            name, args = inner, []
            m = re.fullmatch(r"([^()]+)\((.*)\)", inner, flags=re.S)
            if m:
                name, args = m.group(1).strip(), split_top(m.group(2))
            if name.lower() not in lower:
                raise Unsupported(f"variable $({name}) is not defined in this app")
            value = lower[name.lower()]
            for n, a in enumerate(args, 1):
                value = value.replace(f"${n}", a.strip())
            value = expand(value, variables, depth + 1)
            out.append(f"$({value})" if value.strip().startswith("=") else value)
        i = end + 1
    return "".join(out)


def match_paren(text, start):
    """Index of the ')' that closes the '(' at text[start], skipping quoted text."""
    depth, i, quote = 0, start, None
    while i < len(text):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"[`":
            quote = "]" if c == "[" else c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise Unsupported("brackets do not match")


def split_top(text, sep=","):
    """Split on sep outside brackets and quotes."""
    parts, depth, quote, buf = [], 0, None, []
    for c in text:
        if quote:
            buf.append(c)
            if c == quote:
                quote = None
            continue
        if c in "'\"`[":
            quote = "]" if c == "[" else c
        elif c in "({":
            depth += 1
        elif c in ")}":
            depth -= 1
        elif c == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(c)
    parts.append("".join(buf))
    return parts


def strip_comments(text):
    out, i, quote = [], 0, None
    while i < len(text):
        c = text[i]
        if quote:
            out.append(c)
            if c == quote:
                quote = None
            i += 1
            continue
        if c in "'\"`[":
            quote = "]" if c == "[" else c
        elif text.startswith("//", i) and not text[max(0, i - 1)] == ":":
            nl = text.find("\n", i)
            i = len(text) if nl < 0 else nl
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


# -- tokens ------------------------------------------------------------------------
def tokenize(text):
    tokens, i = [], 0
    while i < len(text):
        c = text[i]
        if c.isspace():
            i += 1
        elif text.startswith("$(", i):
            end = match_paren(text, i + 1)
            tokens.append(("dollar", text[i + 2:end].strip()))
            i = end + 1
        elif c.isdigit() or (c == "." and i + 1 < len(text) and text[i + 1].isdigit()):
            m = NUMBER.match(text, i)
            tokens.append(("num", m.group()))
            i = m.end()
        elif c in "'\"`[":
            close = "]" if c == "[" else c
            j, buf = i + 1, []
            while True:
                if j >= len(text):
                    raise Unsupported("a quote or bracket is not closed")
                if text[j] == close:
                    if j + 1 < len(text) and text[j + 1] == close:
                        buf.append(close)
                        j += 2
                        continue
                    break
                buf.append(text[j])
                j += 1
            tokens.append(("str" if c == "'" else "field", "".join(buf)))
            i = j + 1
        elif NAME_START.match(c):
            m = NAME_CHARS.match(text, i + 1)
            tokens.append(("name", text[i:m.end()]))
            i = m.end()
        elif text[i:i + 2] in ("<=", ">=", "<>"):
            tokens.append(("op", text[i:i + 2]))
            i += 2
        elif c in "=<>+-*/&(),{}:":
            tokens.append(("op", c))
            i += 1
        else:
            raise Unsupported(f"unexpected character '{c}'")
    return tokens


# -- parser -------------------------------------------------------------------------
class Parser:
    def __init__(self, text):
        self.t, self.i = tokenize(text), 0

    def peek(self, *values, kind=None):
        if self.i >= len(self.t):
            return False
        k, v = self.t[self.i]
        if kind and k != kind:
            return False
        return not values or (k in ("op", "name") and v.lower() in values)

    def take(self, *values, kind=None):
        if self.peek(*values, kind=kind):
            self.i += 1
            return self.t[self.i - 1]
        return None

    def need(self, value):
        if not self.take(value):
            got = self.t[self.i][1] if self.i < len(self.t) else "the end"
            raise Unsupported(f"expected '{value}' but found '{got}'")

    def parse(self):
        node = self.or_()
        if self.i != len(self.t):
            raise Unsupported(f"could not read the formula after '{self.t[self.i][1]}'")
        return node

    def _left(self, below, *ops):
        node = below()
        while self.peek(*ops):
            op = self.t[self.i][1].lower()
            self.i += 1
            node = ("op", op, node, below())
        return node

    def or_(self):
        return self._left(self.and_, "or", "xor")

    def and_(self):
        return self._left(self.not_, "and")

    def not_(self):
        if self.take("not"):
            return ("not", self.not_())
        return self.compare()

    def compare(self):
        return self._left(self.concat, "=", "<>", "<", ">", "<=", ">=", "like", "precedes", "follows")

    def concat(self):
        return self._left(self.add, "&")

    def add(self):
        return self._left(self.mul, "+", "-")

    def mul(self):
        return self._left(self.unary, "*", "/")

    def unary(self):
        if self.take("-"):
            return ("neg", self.unary())
        if self.take("+"):
            return self.unary()
        return self.primary()

    def primary(self):
        if self.i >= len(self.t):
            raise Unsupported("the formula ends too early")
        kind, value = self.t[self.i]
        self.i += 1
        if kind == "num":
            return ("num", value)
        if kind == "str":
            return ("str", value)
        if kind == "field":
            return ("field", value)
        if kind == "dollar":
            if not value.startswith("="):
                raise Unsupported(f"$({value}) could not be expanded")
            return ("dollar", Parser(value[1:]).parse())
        if kind == "op" and value == "(":
            node = self.or_()
            self.need(")")
            return node
        if kind == "name":
            if self.take("("):
                return self.call(value.lower())
            return ("field", value)
        raise Unsupported(f"unexpected '{value}'")

    def call(self, name):
        mods = {"set": None, "distinct": False, "total": None}
        if name in AGGS:
            if self.peek("{"):
                mods["set"] = self.set_expr()
            if self.take("distinct"):
                mods["distinct"] = True
            elif self.take("nodistinct") or self.take("all"):
                pass
            if self.take("total"):
                mods["total"] = []
                if self.take("<"):
                    while not self.take(">"):
                        mods["total"].append(self.field_name())
                        self.take(",")
        args = []
        if not self.take(")"):
            while True:
                args.append(self.or_())
                if self.take(")"):
                    break
                self.need(",")
        return ("call", name, args, mods)

    def field_name(self):
        tok = self.take(kind="field") or self.take(kind="name")
        if not tok:
            raise Unsupported("expected a field name")
        return tok[1]

    # set analysis: {$<Field={values}, Field2=>} -----------------------------------
    def set_expr(self):
        self.need("{")
        ident = "$"
        if self.peek(kind="name") or self.peek(kind="num"):
            ident = self.t[self.i][1]
            self.i += 1
            if self.peek("-") and self.i + 1 < len(self.t) and self.t[self.i + 1][1] == "$":
                raise Unsupported("set analysis with '1-$' (excluded values)")
        modifiers = []
        if self.take("<>"):
            pass
        elif self.take("<"):
            while not self.take(">"):
                modifiers.append(self.modifier())
                if not self.take(","):
                    self.need(">")
                    break
        if self.peek("+", "*", "-", "/"):
            raise Unsupported("set analysis that combines several sets")
        self.need("}")
        return ("set", ident, modifiers)

    def modifier(self):
        fname = self.field_name()
        op = "="
        for symbol in ("+", "-", "*", "/"):
            if self.take(symbol):
                op = symbol + "="
        self.need("=")
        if self.peek(",") or self.peek(">"):
            return (fname, op, None)
        if self.peek("p", "e", kind="name") and self.i + 1 < len(self.t) and self.t[self.i + 1][1] == "(":
            raise Unsupported("set analysis with P() or E()")
        if not self.peek("{"):
            raise Unsupported(f"set analysis value for '{fname}' is not a list in {{ }}")
        self.need("{")
        elements = []
        while not self.take("}"):
            kind, value = self.t[self.i]
            self.i += 1
            if kind == "num" or (kind == "op" and value == "-" and self.peek(kind="num")):
                if kind == "op":
                    value = "-" + self.t[self.i][1]
                    self.i += 1
                elements.append(("num", value))
            elif kind in ("str", "field") and re.fullmatch(r"\$\(=.*\)", value.strip(), flags=re.S):
                elements.append(("dollar", value.strip()[2:-1]))
            elif kind == "str":
                elements.append(("str", value))
            elif kind == "field":
                elements.append(("search", value))
            elif kind == "dollar":
                elements.append(("dollar", value))
            elif kind == "name":
                elements.append(("str", value))
            else:
                raise Unsupported(f"set analysis value '{value}'")
            if not self.take(","):
                if self.peek("+", "-", "*", "/"):
                    raise Unsupported("set analysis with value-list operators")
        if self.peek("+", "-", "*", "/") and self.i + 1 < len(self.t) and self.t[self.i + 1][1] == "{":
            raise Unsupported("set analysis with value-list operators")
        return (fname, op, elements)


def walk(node):
    yield node
    if not isinstance(node, tuple):
        return
    kind = node[0]
    if kind == "op":
        yield from walk(node[2])
        yield from walk(node[3])
    elif kind in ("neg", "not", "dollar"):
        yield from walk(node[1])
    elif kind == "call":
        for a in node[2]:
            yield from walk(a)


def fields_in(node):
    return [n[1] for n in walk(node) if n[0] == "field"]


def has_agg(node):
    return any(n[0] == "call" and n[1] in AGGS for n in walk(node))


# -- DAX ---------------------------------------------------------------------------
@dataclass
class Target:
    kind: str           # column | measure
    table: str
    name: str
    dtype: str = "any"  # num | str | date | bool | any


@dataclass
class Result:
    dax: str
    status: str = AUTO
    notes: list = field(default_factory=list)
    tables: set = field(default_factory=set)
    format: str = ""
    is_measure: bool = True


SIMPLE_AGG = {"sum": ("SUM", "SUMX"), "avg": ("AVERAGE", "AVERAGEX"), "min": ("MIN", "MINX"),
              "max": ("MAX", "MAXX"), "median": ("MEDIAN", "MEDIANX"), "stdev": ("STDEV.S", "STDEVX.S"),
              "maxstring": ("MAX", "MAXX"), "minstring": ("MIN", "MINX"), "count": ("COUNTA", "COUNTX")}
ITER_OF_AGGR = {"sum": "SUMX", "avg": "AVERAGEX", "min": "MINX", "max": "MAXX", "count": "COUNTX",
                "median": "MEDIANX", "stdev": "STDEVX.S"}


class DaxTranslator:
    def __init__(self, resolve):
        self.resolve = resolve          # name -> Target (raises Unsupported)
        self.notes, self.status, self.vars, self.tables = [], AUTO, [], set()
        self.format = ""

    def review(self, note):
        if note not in self.notes:
            self.notes.append(note)
        self.status = REVIEW if self.status == AUTO else self.status

    def translate(self, text, row=False):
        text = strip_comments(text).strip()
        if text.startswith("="):
            text = text[1:]
        if not text.strip():
            raise Unsupported("the formula is empty")
        tree = Parser(text).parse()
        bad = [n[1] for n in walk(tree) if n[0] == "call" and n[1] in CHART_FUNCS]
        if bad:
            raise Unsupported(f"chart function {bad[0].title()}() works on the rows of one chart and has no direct DAX equivalent")
        if row and has_agg(tree):
            raise Unsupported("an aggregation inside a calculated dimension needs Aggr; rebuild it as a measure")
        dax = self.emit(tree, "row" if row else "measure")
        if self.vars:
            dax = "\n".join(f"VAR {n} = {v}" for n, v in self.vars) + f"\nRETURN\n    {dax}"
        return Result(dax, self.status, self.notes, self.tables, self.format, not row)

    def target(self, name):
        t = self.resolve(name)
        if t.kind == "column":
            self.tables.add(t.table)
        return t

    def tables_of(self, node):
        out = set()
        for name in fields_in(node):
            t = self.resolve(name)
            if t.kind == "column":
                out.add(t.table)
            else:
                raise Unsupported(f"measure [{t.name}] is used inside a row-by-row calculation")
        return out

    def emit(self, node, mode):
        return getattr(self, "_" + node[0])(node, mode)

    def _num(self, node, mode):
        return node[1]

    def _str(self, node, mode):
        return dax_str(node[1])

    def _field(self, node, mode):
        t = self.target(node[1])
        if t.kind == "measure":
            return f"[{t.name}]"
        col = dax_col(t.table, t.name)
        if mode == "row":
            return col
        self.review(f"'{node[1]}' is used without an aggregation, so it shows a value only when one is selected")
        return f"SELECTEDVALUE({col})"

    def _neg(self, node, mode):
        return f"-{self.emit(node[1], mode)}"

    def _not(self, node, mode):
        return f"NOT({self.emit(node[1], mode)})"

    def _dollar(self, node, mode):
        inner = DaxTranslator(self.resolve)
        value = inner.emit(node[1], "measure")
        self.tables |= inner.tables
        name = f"__value{len(self.vars) + 1}"
        self.vars.append((name, f"CALCULATE({value}, ALLSELECTED())"))
        self.review("$(=...) is worked out once for the current selections, as in Qlik; check the result")
        return name

    def _op(self, node, mode):
        op, a, b = node[1], self.emit(node[2], mode), self.emit(node[3], mode)
        if op == "/":
            return f"DIVIDE({a}, {b})"
        if op in ("xor", "like", "precedes", "follows"):
            raise Unsupported(f"the '{op}' operator")
        dax_op = {"and": "&&", "or": "||", "=": "==", "&": "&"}.get(op, op)
        return f"({a} {dax_op} {b})"

    # functions ------------------------------------------------------------------
    def _call(self, node, mode):
        name, args, mods = node[1], node[2], node[3]
        if name in AGGS:
            if mode == "row":
                raise Unsupported(f"{name.title()}() inside another aggregation needs Aggr()")
            return self.aggregate(name, args, mods)
        fn = getattr(self, "fn_" + name.replace("#", "_hash"), None)
        if fn is None:
            raise Unsupported(f"the {name.title()}() function")
        try:
            return fn(mode, *args)
        except TypeError:
            raise Unsupported(f"{name.title()}() with {len(args)} arguments") from None

    def literal_for(self, element, col_type):
        kind, value = element
        if kind == "num":
            return value
        if col_type == "num" and re.fullmatch(r"-?\d+(\.\d+)?", value):
            return value
        if col_type == "date":
            self.review("a date in set analysis is compared as text; check the date format")
        return dax_str(value)

    def set_filters(self, s):
        ident, modifiers = s[1], s[2]
        filters = []
        if ident == "1":
            filters.append("REMOVEFILTERS()")
        elif ident not in ("$",):
            raise Unsupported(f"set identifier '{ident}' (bookmarks and alternate states)")
        for fname, op, elements in modifiers:
            t = self.target(fname)
            if t.kind != "column":
                raise Unsupported(f"set analysis on '{fname}', which is not a field")
            col = dax_col(t.table, t.name)
            if elements is None:
                if op != "=":
                    raise Unsupported("set analysis that adds to or removes from an empty list")
                filters.append(f"REMOVEFILTERS({col})")
                continue
            if not elements:
                raise Unsupported("set analysis with an empty value list")
            literals, conditions = [], []
            for el in elements:
                if el[0] == "dollar":
                    value = el[1].strip()
                    if not value.startswith("="):
                        raise Unsupported(f"$({value}) in set analysis")
                    conditions.append(f"{col} = {self._dollar(('dollar', Parser(value[1:]).parse()), 'measure')}")
                elif el[0] == "search":
                    conditions.append(self.search(col, el[1], t.dtype))
                else:
                    literals.append(self.literal_for(el, t.dtype))
            if literals:
                conditions.insert(0, f"{col} = {literals[0]}" if len(literals) == 1 else f"{col} IN {{{', '.join(literals)}}}")
            cond = conditions[0] if len(conditions) == 1 else " || ".join(f"({c})" for c in conditions)
            if op == "=":
                filters.append(cond)
            elif op == "-=":
                filters.append(f"KEEPFILTERS(NOT ({cond}))")
            elif op == "*=":
                filters.append(f"KEEPFILTERS({cond})")
            elif op == "+=":
                raise Unsupported("set analysis with '+=' (adding to the current selection)")
            else:
                raise Unsupported(f"set analysis with '{op}'")
        return filters

    def search(self, col, text, dtype):
        text = text.strip()
        if text.startswith("="):
            raise Unsupported("set analysis with a search expression (\"=...\")")
        parts = re.findall(r"(>=|<=|>|<)\s*([^<>=]+)", text)
        if parts and "".join(o + v for o, v in parts).replace(" ", "") == text.replace(" ", ""):
            out = []
            for op, value in parts:
                value = value.strip()
                if re.fullmatch(r"-?\d+(\.\d+)?", value):
                    out.append(f"{col} {op} {value}")
                elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                    out.append(f"{col} {op} DATE({int(value[:4])}, {int(value[5:7])}, {int(value[8:])})")
                else:
                    raise Unsupported(f"search \"{text}\" in set analysis")
            return " && ".join(out)
        if re.fullmatch(r"\*[^*?]+\*", text):
            self.review("a wildcard search became CONTAINSSTRING, which ignores upper and lower case")
            return f"CONTAINSSTRING({col}, {dax_str(text[1:-1])})"
        if "*" in text or "?" in text:
            raise Unsupported(f"wildcard search \"{text}\" in set analysis")
        return f"{col} = {self.literal_for(('str', text), dtype)}"

    def aggregate(self, name, args, mods):
        if not args:
            raise Unsupported(f"{name.title()}() without a field")
        if name == "aggr":
            raise Unsupported("Aggr() must sit inside an aggregation such as Sum(Aggr(...))")
        arg = args[0]
        if arg[0] == "call" and arg[1] == "aggr":
            inner = self.agg_of_aggr(name, arg, mods)
        else:
            if has_agg(arg):
                raise Unsupported("an aggregation inside another aggregation needs Aggr()")
            inner = self.plain_agg(name, args, mods)
        filters = self.set_filters(mods["set"]) if mods["set"] else []
        if mods["total"] is not None:
            keep = []
            for f in mods["total"]:
                t = self.target(f)
                keep.append(f"VALUES({dax_col(t.table, t.name)})")
            filters = ["ALLSELECTED()", *keep, *filters]
            self.review("TOTAL became ALLSELECTED(); check totals when the visual has several dimensions")
        return f"CALCULATE({inner}, {', '.join(filters)})" if filters else inner

    def plain_agg(self, name, args, mods):
        arg = args[0]
        simple = arg[0] == "field" and self.target(arg[1]).kind == "column"
        if not simple and arg[0] == "field":
            raise Unsupported(f"{name.title()}() of a measure")
        col = None
        if simple:
            t = self.target(arg[1])
            col = dax_col(t.table, t.name)
        if name in ("mode", "firstsortedvalue"):
            raise Unsupported(f"the {name.title()}() function")
        if name == "only":
            if not simple:
                raise Unsupported("Only() of a calculation")
            return f"SELECTEDVALUE({col})"
        if name == "count" and mods["distinct"]:
            if not simple:
                raise Unsupported("Count(DISTINCT ...) of a calculation")
            return f"DISTINCTCOUNTNOBLANK({col})"
        if name == "concat":
            sep = self.emit(args[1], "measure") if len(args) > 1 else '""'
            if not simple:
                raise Unsupported("Concat() of a calculation")
            if len(args) > 2:
                self.review("the sort order of Concat() was not migrated")
            source = f"VALUES({col})" if mods["distinct"] else dax_table(self.target(arg[1]).table)
            return f"CONCATENATEX({source}, {col}, {sep})"
        if name == "fractile":
            if len(args) != 2:
                raise Unsupported("Fractile() needs two arguments")
            p = self.emit(args[1], "measure")
            if simple:
                return f"PERCENTILE.INC({col}, {p})"
            table = self.single_table(arg)
            return f"PERCENTILEX.INC({dax_table(table)}, {self.emit(arg, 'row')}, {p})"
        if len(args) > 1:
            raise Unsupported(f"{name.title()}() with a second argument (rank)")
        if mods["distinct"] and name != "count":
            self.review(f"DISTINCT inside {name.title()}() was dropped")
        plain, iterator = SIMPLE_AGG[name]
        if simple:
            return f"{plain}({col})"
        table = self.single_table(arg)
        if table is None:
            if name == "count":
                raise Unsupported("Count() of a constant")
            raise Unsupported(f"{name.title()}() of a constant")
        return f"{iterator}({dax_table(table)}, {self.emit(arg, 'row')})"

    def single_table(self, node):
        tables = self.tables_of(node)
        if len(tables) > 1:
            raise Unsupported("one aggregation uses fields from several tables; Qlik joins them through the data model, "
                              "DAX needs RELATED() or a combined table")
        if tables:
            self.tables |= tables
        return next(iter(tables), None)

    def agg_of_aggr(self, name, aggr, mods):
        if name not in ITER_OF_AGGR:
            raise Unsupported(f"{name.title()}(Aggr(...))")
        if mods["distinct"]:
            raise Unsupported(f"{name.title()}(DISTINCT Aggr(...))")
        args, amods = aggr[2], aggr[3]
        if amods["set"] or len(args) < 2:
            raise Unsupported("Aggr() with set analysis or without dimensions")
        cols, tables = [], set()
        for d in args[1:]:
            if d[0] != "field":
                raise Unsupported("Aggr() over a calculated dimension")
            t = self.target(d[1])
            if t.kind != "column":
                raise Unsupported("Aggr() over a measure")
            cols.append(dax_col(t.table, t.name))
            tables.add(t.table)
        if len(cols) == 1:
            source = f"VALUES({cols[0]})"
        elif len(tables) == 1:
            source = f"SUMMARIZE({dax_table(tables.pop())}, {', '.join(cols)})"
        else:
            raise Unsupported("Aggr() over dimensions from several tables")
        inner = self.emit(args[0], "measure")
        if not re.fullmatch(r"\[[^\]]+\]", inner):
            inner = f"CALCULATE({inner})"
        self.review("Aggr() became an iterator over the same dimensions; check the totals")
        return f"{ITER_OF_AGGR[name]}({source}, {inner})"

    # scalar functions --------------------------------------------------------------
    def a(self, mode, *nodes):
        return [self.emit(n, mode) for n in nodes]

    def fn_if(self, mode, cond, yes, no=None):
        c, y = self.emit(cond, mode), self.emit(yes, mode)
        return f"IF({c}, {y}, {self.emit(no, mode)})" if no is not None else f"IF({c}, {y})"

    def fn_alt(self, mode, *nodes):
        return f"COALESCE({', '.join(self.a(mode, *nodes))})"

    def fn_isnull(self, mode, x):
        return f"ISBLANK({self.emit(x, mode)})"

    def fn_null(self, mode):
        return "BLANK()"

    def fn_true(self, mode):
        return "TRUE()"

    def fn_false(self, mode):
        return "FALSE()"

    def fn_pi(self, mode):
        return "PI()"

    def fn_num(self, mode, x, fmt=None, *rest):
        if fmt is not None and fmt[0] == "str" and not self.format:
            self.format = qlik_format(fmt[1])
        return self.emit(x, mode)

    fn_money = fn_num

    def fn_date(self, mode, x, fmt=None):
        if not self.format:
            self.format = "Short Date"
        return self.emit(x, mode)

    fn_timestamp = fn_date

    def fn_text(self, mode, x):
        return f"FORMAT({self.emit(x, mode)}, \"\")"

    def fn_dual(self, mode, text, number):
        self.review("Dual() keeps only the text; sort by a number column in Power BI if needed")
        return self.emit(text, mode)

    def fn_round(self, mode, x, step=None):
        v = self.emit(x, mode)
        if step is None:
            return f"ROUND({v}, 0)"
        return f"MROUND({v}, {self.emit(step, mode)})"

    def fn_floor(self, mode, x, step=None):
        return f"FLOOR({self.emit(x, mode)}, {self.emit(step, mode) if step else 1})"

    def fn_ceil(self, mode, x, step=None):
        return f"CEILING({self.emit(x, mode)}, {self.emit(step, mode) if step else 1})"

    def fn_fabs(self, mode, x):
        return f"ABS({self.emit(x, mode)})"

    def fn_sqrt(self, mode, x):
        return f"SQRT({self.emit(x, mode)})"

    def fn_sqr(self, mode, x):
        return f"POWER({self.emit(x, mode)}, 2)"

    def fn_exp(self, mode, x):
        return f"EXP({self.emit(x, mode)})"

    def fn_log(self, mode, x):
        return f"LN({self.emit(x, mode)})"

    def fn_log10(self, mode, x):
        return f"LOG({self.emit(x, mode)}, 10)"

    def fn_pow(self, mode, x, y):
        return f"POWER({self.emit(x, mode)}, {self.emit(y, mode)})"

    def fn_mod(self, mode, x, y):
        return f"MOD({self.emit(x, mode)}, {self.emit(y, mode)})"

    def fn_div(self, mode, x, y):
        return f"QUOTIENT({self.emit(x, mode)}, {self.emit(y, mode)})"

    def fn_sign(self, mode, x):
        return f"SIGN({self.emit(x, mode)})"

    def fn_rangesum(self, mode, *nodes):
        return "(" + " + ".join(f"COALESCE({v}, 0)" for v in self.a(mode, *nodes)) + ")"

    def fn_rangemax(self, mode, *nodes):
        vals = self.a(mode, *nodes)
        out = vals[0]
        for v in vals[1:]:
            out = f"MAX({out}, {v})"
        return out

    def fn_rangemin(self, mode, *nodes):
        vals = self.a(mode, *nodes)
        out = vals[0]
        for v in vals[1:]:
            out = f"MIN({out}, {v})"
        return out

    def fn_rangeavg(self, mode, *nodes):
        return f"AVERAGEX({{{', '.join(self.a(mode, *nodes))}}}, [Value])"

    def fn_match(self, mode, x, *values):
        v = self.emit(x, mode)
        pairs = ", ".join(f"{self.emit(n, mode)}, {i}" for i, n in enumerate(values, 1))
        self.review("Match() compares text without regard to upper and lower case in DAX")
        return f"SWITCH({v}, {pairs}, 0)"

    def fn_mixmatch(self, mode, x, *values):
        v = self.emit(x, mode)
        return f"SWITCH({v}, {', '.join(f'{self.emit(n, mode)}, {i}' for i, n in enumerate(values, 1))}, 0)"

    def fn_pick(self, mode, n, *values):
        return f"SWITCH({self.emit(n, mode)}, {', '.join(f'{i}, {self.emit(v, mode)}' for i, v in enumerate(values, 1))})"

    def fn_upper(self, mode, x):
        return f"UPPER({self.emit(x, mode)})"

    def fn_lower(self, mode, x):
        return f"LOWER({self.emit(x, mode)})"

    def fn_len(self, mode, x):
        return f"LEN({self.emit(x, mode)})"

    def fn_left(self, mode, x, n):
        return f"LEFT({self.emit(x, mode)}, {self.emit(n, mode)})"

    def fn_right(self, mode, x, n):
        return f"RIGHT({self.emit(x, mode)}, {self.emit(n, mode)})"

    def fn_mid(self, mode, x, start, n=None):
        v = self.emit(x, mode)
        return f"MID({v}, {self.emit(start, mode)}, {self.emit(n, mode) if n else f'LEN({v})'})"

    def fn_trim(self, mode, x):
        return f"TRIM({self.emit(x, mode)})"

    def fn_replace(self, mode, x, old, new):
        return f"SUBSTITUTE({self.emit(x, mode)}, {self.emit(old, mode)}, {self.emit(new, mode)})"

    def fn_index(self, mode, x, sub, n=None):
        if n is not None:
            raise Unsupported("Index() with a third argument")
        return f"FIND({self.emit(sub, mode)}, {self.emit(x, mode)}, 1, 0)"

    def fn_repeat(self, mode, x, n=None):
        return f"REPT({self.emit(x, mode)}, {self.emit(n, mode) if n else 1})"

    def fn_chr(self, mode, x):
        return f"UNICHAR({self.emit(x, mode)})"

    def fn_ord(self, mode, x):
        return f"UNICODE({self.emit(x, mode)})"

    def fn_subfield(self, mode, x, sep, n=None):
        if n is None or n[0] != "num":
            raise Unsupported("SubField() without a fixed position")
        self.review("SubField() became PATHITEM(); text that contains '|' will split wrongly")
        return f"PATHITEM(SUBSTITUTE({self.emit(x, mode)}, {self.emit(sep, mode)}, \"|\"), {n[1]})"

    def fn_year(self, mode, x):
        return f"YEAR({self.emit(x, mode)})"

    def fn_month(self, mode, x):
        self.review("Month() gives a number in DAX; Qlik shows the month name")
        return f"MONTH({self.emit(x, mode)})"

    def fn_day(self, mode, x):
        return f"DAY({self.emit(x, mode)})"

    def fn_week(self, mode, x):
        self.review("Week() uses ISO weeks (WEEKNUM type 21); check your FirstWeekDay setting")
        return f"WEEKNUM({self.emit(x, mode)}, 21)"

    def fn_weekday(self, mode, x):
        self.review("WeekDay() gives 0 for Monday as a number; Qlik also shows the day name")
        return f"WEEKDAY({self.emit(x, mode)}, 3)"

    def fn_hour(self, mode, x):
        return f"HOUR({self.emit(x, mode)})"

    def fn_minute(self, mode, x):
        return f"MINUTE({self.emit(x, mode)})"

    def fn_second(self, mode, x):
        return f"SECOND({self.emit(x, mode)})"

    def fn_today(self, mode, *_):
        return "TODAY()"

    def fn_now(self, mode, *_):
        return "NOW()"

    def fn_makedate(self, mode, y, m=None, d=None):
        return f"DATE({self.emit(y, mode)}, {self.emit(m, mode) if m else 1}, {self.emit(d, mode) if d else 1})"

    def fn_yearstart(self, mode, x, shift=None):
        if shift is not None:
            raise Unsupported("YearStart() with an offset")
        return f"DATE(YEAR({self.emit(x, mode)}), 1, 1)"

    def fn_yearend(self, mode, x, shift=None):
        if shift is not None:
            raise Unsupported("YearEnd() with an offset")
        return f"DATE(YEAR({self.emit(x, mode)}), 12, 31)"

    def fn_monthstart(self, mode, x, shift=None):
        if shift is not None:
            raise Unsupported("MonthStart() with an offset")
        v = self.emit(x, mode)
        return f"DATE(YEAR({v}), MONTH({v}), 1)"

    def fn_monthend(self, mode, x, shift=None):
        return f"EOMONTH({self.emit(x, mode)}, {self.emit(shift, mode) if shift else 0})"

    def fn_addmonths(self, mode, x, n):
        return f"EDATE({self.emit(x, mode)}, {self.emit(n, mode)})"

    def fn_addyears(self, mode, x, n):
        return f"EDATE({self.emit(x, mode)}, 12 * ({self.emit(n, mode)}))"

    def fn_date_hash(self, mode, x, fmt=None):
        self.review("Date#() became DATEVALUE(), which reads dates in the model's language")
        return f"DATEVALUE({self.emit(x, mode)})"

    def fn_num_hash(self, mode, x, *rest):
        return f"VALUE({self.emit(x, mode)})"

    def fn_getselectedcount(self, mode, f, *rest):
        if f[0] != "field":
            raise Unsupported("GetSelectedCount() of a calculation")
        t = self.target(f[1])
        col = dax_col(t.table, t.name)
        self.review("GetSelectedCount() counts values left by all filters, not only direct selections")
        return f"IF(ISFILTERED({col}), COUNTROWS(VALUES({col})), 0)"

    def fn_getpossiblecount(self, mode, f):
        if f[0] != "field":
            raise Unsupported("GetPossibleCount() of a calculation")
        t = self.target(f[1])
        return f"COUNTROWS(VALUES({dax_col(t.table, t.name)}))"

    def fn_getfieldselections(self, mode, f, *rest):
        if f[0] != "field":
            raise Unsupported("GetFieldSelections() of a calculation")
        t = self.target(f[1])
        col = dax_col(t.table, t.name)
        self.review("GetFieldSelections() lists the values left by all filters")
        return f"IF(ISFILTERED({col}), CONCATENATEX(VALUES({col}), {col}, \", \"))"


def qlik_format(fmt):
    """Qlik number format -> Power BI format string ('' when unsure)."""
    fmt = fmt.strip()
    if re.fullmatch(r"[#0,.%;()\-+ $€£¥]+", fmt):
        return fmt
    return ""


# -- M (Power Query) for load-script expressions ---------------------------------
def m_str(text):
    return '"' + str(text).replace('"', '""') + '"'


def m_field(name):
    return f"[{name}]" if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_ ]*[A-Za-z0-9_]|[A-Za-z_]", name) else f"[#{m_str(name)}]"


def qlik_to_net_format(fmt):
    """Qlik date format (YYYY-MM-DD) -> .NET format (yyyy-MM-dd)."""
    out = fmt.replace("YYYY", "yyyy").replace("YY", "yy").replace("DD", "dd").replace("WWWW", "dddd").replace("WWW", "ddd")
    out = re.sub(r"(?<![Dd])D(?![Dd])", "d", out)
    return out.replace("TT", "tt").replace("mm", "mm")


M_DATE_ARGS = {"year", "month", "day", "week", "weekday", "monthname", "quartername", "yearstart", "monthstart",
               "monthend", "quarterstart", "weekstart", "addmonths", "addyears", "date", "timestamp"}
M_NUM_ARGS = {"round", "floor", "ceil", "fabs", "mod", "num", "money"}
M_TEXT_ARGS = {"upper", "lower", "capitalize", "trim", "ltrim", "rtrim", "len", "left", "right", "mid", "replace",
               "index", "subfield", "text", "date#", "timestamp#", "num#"}


class MTranslator:
    """Translates one load-script field expression into an M expression over the row record."""

    def __init__(self, columns, maps=None):
        self.columns = columns            # set of source field names available in the row
        self.maps = maps or {}            # mapping table name (lower) -> M expression of a record
        self.notes, self.status, self.used, self.used_maps = [], AUTO, set(), set()
        self.hints = {}                   # source field -> num/date/str, from how it is used

    def review(self, note):
        if note not in self.notes:
            self.notes.append(note)
        self.status = REVIEW if self.status == AUTO else self.status

    def translate(self, text):
        tree = Parser(strip_comments(text)).parse()
        code, kind = self.emit(tree)
        return code, kind

    def emit(self, node):
        return getattr(self, "_" + node[0])(node)

    def hint(self, node, kind):
        """Remember how a raw source column is used, so it gets the right type before this step."""
        if node is not None and node[0] == "field":
            name = node[1]
            if self.columns is not None:
                name = next((c for c in self.columns if c.lower() == name.lower()), name)
            if self.hints.get(name) != "str":
                self.hints[name] = kind

    def _num(self, node):
        return node[1], "num"

    def _str(self, node):
        return m_str(node[1]), "str"

    def _field(self, node):
        name = node[1]
        if name.startswith("@") and name[1:].isdigit():
            name = f"Column{name[1:]}"
        if self.columns is not None and name not in self.columns:
            match = next((c for c in self.columns if c.lower() == name.lower()), None)
            if match is None:
                raise Unsupported(f"field '{name}' is not loaded at this point")
            name = match
        self.used.add(name)
        return m_field(name), "any"

    def _neg(self, node):
        v, _ = self.emit(node[1])
        return f"-({v})", "num"

    def _not(self, node):
        v, _ = self.emit(node[1])
        return f"not (({v}) = true)", "bool"

    def _dollar(self, node):
        raise Unsupported("$(=...) inside the load script")

    def _op(self, node):
        op = node[1]
        if op in ("+", "-", "*", "/"):
            self.hint(node[2], "num")
            self.hint(node[3], "num")
        elif op in ("=", "<>", "<", ">", "<=", ">="):
            for x, y in ((node[2], node[3]), (node[3], node[2])):
                if y[0] == "num" or (y[0] == "neg" and y[1][0] == "num"):
                    self.hint(x, "num")
                elif y[0] == "str":
                    self.hint(x, "str")
        (a, ka), (b, kb) = self.emit(node[2]), self.emit(node[3])
        if op == "&":
            return f"(Text.From({a}) & Text.From({b}))", "str"
        if op in ("+", "-", "*", "/"):
            if op == "/":
                return f"(if ({b}) = 0 then null else ({a}) / ({b}))", "num"
            return f"(({a}) {op} ({b}))", "num"
        if op in ("and", "or"):
            return f"((({a}) = true) {op} (({b}) = true))", "bool"
        if op in ("=", "<>", "<", ">", "<=", ">="):
            return f"(({a}) {op} ({b}))", "bool"
        raise Unsupported(f"the '{op}' operator in the load script")

    def _call(self, node):
        name, args = node[1], node[2]
        if name in AGGS:
            raise Unsupported(f"{name.title()}() in the load script needs GROUP BY")
        fn = getattr(self, "m_" + name.replace("#", "_hash"), None)
        if fn is None:
            raise Unsupported(f"the {name.title()}() function in the load script")
        if args:
            kind = ("date" if name in M_DATE_ARGS else "num" if name in M_NUM_ARGS else
                    "str" if name in M_TEXT_ARGS else None)
            if kind:
                self.hint(args[0], kind)
        try:
            return fn(*args)
        except TypeError:
            raise Unsupported(f"{name.title()}() with {len(args)} arguments") from None

    def v(self, node):
        return self.emit(node)[0]

    def m_if(self, c, y, n=None):
        return f"(if ({self.v(c)}) = true then {self.v(y)} else {self.v(n) if n else 'null'})", "any"

    def m_alt(self, *nodes):
        vals = [self.v(n) for n in nodes]
        out = vals[-1]
        for x in reversed(vals[:-1]):
            out = f"(if {x} = null then {out} else {x})"
        return out, "any"

    def m_isnull(self, x):
        return f"({self.v(x)} = null)", "bool"

    def m_null(self):
        return "null", "any"

    def m_upper(self, x):
        return f"Text.Upper(Text.From({self.v(x)}))", "str"

    def m_lower(self, x):
        return f"Text.Lower(Text.From({self.v(x)}))", "str"

    def m_capitalize(self, x):
        return f"Text.Proper(Text.From({self.v(x)}))", "str"

    def m_trim(self, x):
        return f"Text.Trim(Text.From({self.v(x)}))", "str"

    def m_ltrim(self, x):
        return f"Text.TrimStart(Text.From({self.v(x)}))", "str"

    def m_rtrim(self, x):
        return f"Text.TrimEnd(Text.From({self.v(x)}))", "str"

    def m_len(self, x):
        return f"Text.Length(Text.From({self.v(x)}))", "num"

    def m_left(self, x, n):
        return f"Text.Start(Text.From({self.v(x)}), {self.v(n)})", "str"

    def m_right(self, x, n):
        return f"Text.End(Text.From({self.v(x)}), {self.v(n)})", "str"

    def m_mid(self, x, start, n=None):
        count = f", {self.v(n)}" if n else ""
        return f"Text.Middle(Text.From({self.v(x)}), ({self.v(start)}) - 1{count})", "str"

    def m_replace(self, x, a, b):
        return f"Text.Replace(Text.From({self.v(x)}), {self.v(a)}, {self.v(b)})", "str"

    def m_index(self, x, sub):
        return f"(Text.PositionOf(Text.From({self.v(x)}), {self.v(sub)}) + 1)", "num"

    def m_subfield(self, x, sep, n=None):
        if n is None:
            raise Unsupported("SubField() without a position makes one row per part")
        return f"List.ItemAt(Text.Split(Text.From({self.v(x)}), {self.v(sep)}) & {{null}}, ({self.v(n)}) - 1)", "str"

    def m_text(self, x):
        return f"Text.From({self.v(x)})", "str"

    def m_num(self, x, *fmt):
        return self.v(x), "num"

    m_money = m_num

    def m_num_hash(self, x, *fmt):
        return f"Number.From({self.v(x)})", "num"

    def m_round(self, x, step=None):
        if step is None:
            return f"Number.Round({self.v(x)}, 0, RoundingMode.AwayFromZero)", "num"
        s = self.v(step)
        return f"(Number.Round(({self.v(x)}) / ({s}), 0, RoundingMode.AwayFromZero) * ({s}))", "num"

    def m_floor(self, x, step=None):
        if step is None:
            return f"Number.RoundDown({self.v(x)})", "num"
        s = self.v(step)
        return f"(Number.RoundDown(({self.v(x)}) / ({s})) * ({s}))", "num"

    def m_ceil(self, x, step=None):
        if step is None:
            return f"Number.RoundUp({self.v(x)})", "num"
        s = self.v(step)
        return f"(Number.RoundUp(({self.v(x)}) / ({s})) * ({s}))", "num"

    def m_fabs(self, x):
        return f"Number.Abs({self.v(x)})", "num"

    def m_mod(self, a, b):
        return f"Number.Mod({self.v(a)}, {self.v(b)})", "num"

    def m_date(self, x, fmt=None):
        return f"Date.From({self.v(x)})", "date"

    def m_timestamp(self, x, fmt=None):
        return f"DateTime.From({self.v(x)})", "datetime"

    def m_date_hash(self, x, fmt=None):
        if fmt is not None and fmt[0] == "str":
            return f"Date.FromText(Text.From({self.v(x)}), [Format={m_str(qlik_to_net_format(fmt[1]))}])", "date"
        self.review("Date#() without a format reads dates in the culture set for the query")
        return f"Date.From({self.v(x)})", "date"

    def m_timestamp_hash(self, x, fmt=None):
        if fmt is not None and fmt[0] == "str":
            return f"DateTime.FromText(Text.From({self.v(x)}), [Format={m_str(qlik_to_net_format(fmt[1]))}])", "datetime"
        return f"DateTime.From({self.v(x)})", "datetime"

    def m_makedate(self, y, m=None, d=None):
        return f"#date({self.v(y)}, {self.v(m) if m else 1}, {self.v(d) if d else 1})", "date"

    def m_year(self, x):
        return f"Date.Year({self.v(x)})", "num"

    def m_month(self, x):
        self.review("Month() is a number here; Qlik also shows the month name. Sort a month-name column by it.")
        return f"Date.Month({self.v(x)})", "num"

    def m_day(self, x):
        return f"Date.Day({self.v(x)})", "num"

    def m_week(self, x):
        self.review("Week() uses Date.WeekOfYear with Monday as the first day; ISO week numbers can differ")
        return f"Date.WeekOfYear({self.v(x)}, Day.Monday)", "num"

    def m_weekday(self, x):
        return f"Date.DayOfWeek({self.v(x)}, Day.Monday)", "num"

    def m_monthname(self, x):
        return f"Date.ToText(Date.From({self.v(x)}), \"MMM yyyy\")", "str"

    def m_quartername(self, x):
        v = self.v(x)
        return f"(\"Q\" & Text.From(Date.QuarterOfYear({v})) & \" \" & Text.From(Date.Year({v})))", "str"

    def m_yearstart(self, x):
        return f"Date.StartOfYear(Date.From({self.v(x)}))", "date"

    def m_monthstart(self, x):
        return f"Date.StartOfMonth(Date.From({self.v(x)}))", "date"

    def m_monthend(self, x):
        return f"Date.EndOfMonth(Date.From({self.v(x)}))", "date"

    def m_quarterstart(self, x):
        return f"Date.StartOfQuarter(Date.From({self.v(x)}))", "date"

    def m_weekstart(self, x):
        return f"Date.StartOfWeek(Date.From({self.v(x)}), Day.Monday)", "date"

    def m_addmonths(self, x, n):
        return f"Date.AddMonths({self.v(x)}, {self.v(n)})", "date"

    def m_addyears(self, x, n):
        return f"Date.AddYears({self.v(x)}, {self.v(n)})", "date"

    def m_today(self, *_):
        self.review("Today() is worked out at refresh time")
        return "Date.From(DateTime.LocalNow())", "date"

    def m_now(self, *_):
        return "DateTime.LocalNow()", "datetime"

    def m_autonumber(self, x, *rest):
        self.review("AutoNumber() only shortens keys in Qlik; the original value is kept as the key")
        return self.emit(x)

    m_autonumberhash128 = m_autonumber
    m_hash128 = m_autonumber

    def m_dual(self, text, number):
        self.review("Dual() keeps only the text; add a sort-by column in Power BI")
        return self.emit(text)

    def m_applymap(self, name, value, default=None):
        if name[0] != "str":
            raise Unsupported("ApplyMap() with a calculated map name")
        key = name[1].lower()
        if key not in self.maps:
            raise Unsupported(f"mapping table '{name[1]}' is not loaded before it is used")
        fallback = self.v(default) if default is not None else self.v(value)
        self.used_maps.add(key)
        self.review("ApplyMap() became a lookup in the mapping table")
        return f"Record.FieldOrDefault({self.maps[key]}, Text.From({self.v(value)}), {fallback})", "any"

    def m_match(self, x, *values):
        return f"(List.PositionOf({{{', '.join(self.v(n) for n in values)}}}, {self.v(x)}) + 1)", "num"

    def m_pick(self, n, *values):
        return f"{{{', '.join(self.v(v) for v in values)}}}{{({self.v(n)}) - 1}}", "any"

    def m_fileName(self, *_):
        raise Unsupported("FileName()")
