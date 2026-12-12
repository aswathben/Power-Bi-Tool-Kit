"""DAX formatter and explainer. Runs locally: nothing is sent to an outside service.

Formatting follows the common SQLBI-style rules: a function call stays on one line
when it fits the width, otherwise each argument goes on its own indented line;
VAR / RETURN start new lines; function names and keywords are upper-cased.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ============================================================== tokenizer
_TOKEN = re.compile(r"""
  (?P<ws>\s+)
| (?P<lcomment>(?://|--)[^\n]*)
| (?P<bcomment>/\*.*?\*/)
| (?P<string>"(?:[^"]|"")*")
| (?P<table>'(?:[^']|'')*')
| (?P<column>\[(?:[^\]]|\]\])*\])
| (?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
| (?P<ident>[A-Za-z_][A-Za-z0-9_.]*)
| (?P<op>:=|&&|\|\||<=|>=|<>|==|[=<>+\-*/^&%])
| (?P<lparen>\()
| (?P<rparen>\))
| (?P<comma>,)
| (?P<lbrace>\{)
| (?P<rbrace>\})
| (?P<other>.)
""", re.S | re.X)

KEYWORDS = {"VAR", "RETURN", "TRUE", "FALSE", "IN", "NOT", "ASC", "DESC", "DEFINE", "EVALUATE", "MEASURE", "ORDER", "BY"}


@dataclass
class Tok:
    kind: str
    text: str


@dataclass
class Call:
    name: str
    args: list = field(default_factory=list)  # list[list[node]]


@dataclass
class Group:
    open: str  # "(" or "{"
    items: list = field(default_factory=list)  # list[list[node]] (one item for "(")


def tokenize(src: str) -> list[Tok]:
    out = []
    for m in _TOKEN.finditer(src or ""):
        k = m.lastgroup
        if k == "ws":
            continue
        out.append(Tok(k, m.group()))
    return out


# ============================================================== parser
def _parse_seq(toks, i, stops):
    """Parse until a token whose kind is in stops (not consumed). Returns (nodes, i)."""
    nodes = []
    while i < len(toks):
        t = toks[i]
        if t.kind in stops:
            break
        if t.kind == "ident" and i + 1 < len(toks) and toks[i + 1].kind == "lparen":
            args, i = _parse_args(toks, i + 2, "rparen")
            nodes.append(Call(t.text, args))
            continue
        if t.kind == "lparen":
            inner, i = _parse_seq(toks, i + 1, {"rparen"})
            i += 1  # skip ')'
            nodes.append(Group("(", [inner]))
            continue
        if t.kind == "lbrace":
            items, i = _parse_args(toks, i + 1, "rbrace")
            nodes.append(Group("{", items))
            continue
        if t.kind in ("rparen", "rbrace"):  # stray closer: keep it rather than crash
            nodes.append(t)
            i += 1
            continue
        nodes.append(t)
        i += 1
    return nodes, i


def _parse_args(toks, i, closer):
    args, cur = [], []
    while i < len(toks):
        seq, i = _parse_seq(toks, i, {"comma", closer})
        cur = seq
        if i < len(toks) and toks[i].kind == "comma":
            args.append(cur)
            i += 1
            continue
        args.append(cur)
        i += 1  # skip closer
        break
    if args == [[]]:
        args = []
    return args, i


def parse(src: str):
    nodes, _ = _parse_seq(tokenize(src), 0, set())
    return nodes


# ============================================================== formatter
@dataclass
class Style:
    width: int = 80
    indent: str = "    "
    space_paren: bool = True     # SUM ( x )  vs  SUM(x)
    upper: bool = True


def _case(t: Tok, st: Style, is_call=False) -> str:
    if not st.upper:
        return t.text
    if is_call or (t.kind == "ident" and t.text.upper() in KEYWORDS):
        return t.text.upper()
    return t.text


def _is_block(nodes) -> bool:
    return any(isinstance(n, Tok) and n.kind == "ident" and n.text.upper() in ("VAR", "RETURN") for n in nodes)


def _has_line_comment(nodes) -> bool:
    for n in nodes:
        if isinstance(n, Tok) and n.kind == "lcomment":
            return True
        if isinstance(n, Call) and any(_has_line_comment(a) for a in n.args):
            return True
        if isinstance(n, Group) and any(_has_line_comment(a) for a in n.items):
            return True
    return False


def _join(pieces: list[tuple[str, object]]) -> str:
    """Join rendered pieces with DAX spacing rules. pieces: (text, node)."""
    out = ""
    prev = None
    for text, node in pieces:
        if prev is None:
            out = text
        else:
            pk = prev.kind if isinstance(prev, Tok) else "expr"
            nk = node.kind if isinstance(node, Tok) else "expr"
            tight = (
                (nk == "column" and pk in ("table", "ident"))            # 'T'[c]  T[c]
                or (pk == "op" and prev.text in ("-", "+") and getattr(prev, "_unary", False))
                or nk == "other" or pk == "other"
            )
            out += ("" if tight else " ") + text
        prev = node
    return out


def _mark_unary(nodes):
    prev = None
    for n in nodes:
        if isinstance(n, Tok) and n.kind == "op" and n.text in ("-", "+"):
            n._unary = prev is None or (isinstance(prev, Tok) and prev.kind in ("op", "comma", "lparen")) or \
                (isinstance(prev, Tok) and prev.kind == "ident" and prev.text.upper() in ("RETURN", "IN"))
        prev = n


def _inline(nodes, st: Style) -> str:
    _mark_unary(nodes)
    pieces = []
    for n in nodes:
        if isinstance(n, Call):
            pieces.append((_inline_call(n, st), n))
        elif isinstance(n, Group):
            if n.open == "(":
                inner = _inline(n.items[0], st) if n.items else ""
                pieces.append((f"( {inner} )" if st.space_paren and inner else f"({inner})", n))
            else:
                pieces.append(("{ " + ", ".join(_inline(a, st) for a in n.items) + " }", n))
        else:
            pieces.append((_case(n, st), n))
    return _join(pieces)


def _inline_call(c: Call, st: Style) -> str:
    name = c.name.upper() if st.upper else c.name
    if not c.args:
        return f"{name} ()" if st.space_paren else f"{name}()"
    inner = ", ".join(_inline(a, st) for a in c.args)
    return f"{name} ( {inner} )" if st.space_paren else f"{name}({inner})"


def _fits(text: str, col: int, st: Style) -> bool:
    return "\n" not in text and col + len(text) <= st.width


def _fmt_seq(nodes, level: int, col: int, st: Style) -> str:
    if _is_block(nodes):
        return _fmt_block(nodes, level, st)
    if not _has_line_comment(nodes):
        s = _inline(nodes, st)
        if _fits(s, col, st):
            return s
    _mark_unary(nodes)
    pad = st.indent * level
    pieces, cur_col = [], col
    for n in nodes:
        if isinstance(n, Call):
            text = _fmt_call(n, level, cur_col, st)
        elif isinstance(n, Group):
            text = _fmt_group(n, level, cur_col, st)
        elif n.kind == "lcomment":
            text = n.text + "\n" + pad
        else:
            text = _case(n, st)
        pieces.append((text, n))
        last = text.split("\n")[-1]
        cur_col = len(last) if "\n" in text else cur_col + len(text) + 1
    return _join(pieces).replace(" \n", "\n").rstrip()


def _fmt_call(c: Call, level: int, col: int, st: Style) -> str:
    one = _inline_call(c, st)
    if not any(_has_line_comment(a) for a in c.args) and _fits(one, col, st):
        return one
    name = c.name.upper() if st.upper else c.name
    if not c.args:
        return one
    pad, inner = st.indent * level, st.indent * (level + 1)
    args = [inner + _fmt_seq(a, level + 1, len(inner), st) for a in c.args]
    return f"{name}{' (' if st.space_paren else '('}\n" + ",\n".join(args) + f"\n{pad})"


def _fmt_group(g: Group, level: int, col: int, st: Style) -> str:
    one = _inline([g], st)
    if _fits(one, col, st) and not any(_has_line_comment(a) for a in g.items):
        return one
    pad, inner = st.indent * level, st.indent * (level + 1)
    if g.open == "(":
        return "(\n" + inner + _fmt_seq(g.items[0] if g.items else [], level + 1, len(inner), st) + f"\n{pad})"
    return "{\n" + ",\n".join(inner + _fmt_seq(a, level + 1, len(inner), st) for a in g.items) + f"\n{pad}}}"


def _fmt_block(nodes, level: int, st: Style) -> str:
    """VAR ... RETURN ...; first line has no indent, the rest are indented to `level`."""
    segs, cur = [], []
    for n in nodes:
        if isinstance(n, Tok) and n.kind == "ident" and n.text.upper() in ("VAR", "RETURN") and cur:
            segs.append(cur)
            cur = []
        cur.append(n)
    if cur:
        segs.append(cur)
    pad, inner = st.indent * level, st.indent * (level + 1)
    lines = []
    for seg in segs:
        head = seg[0]
        kw = head.text.upper() if isinstance(head, Tok) else ""
        if kw == "VAR":
            # VAR name = expr
            eq = next((i for i, n in enumerate(seg) if isinstance(n, Tok) and n.kind == "op" and n.text == "="), None)
            if eq is None:
                lines.append(_inline(seg, st))
                continue
            name = _inline(seg[1:eq], st)
            expr = seg[eq + 1:]
            prefix = f"VAR {name} = "
            one = _inline(expr, st) if not _has_line_comment(expr) else "\n"
            if not _is_block(expr) and _fits(one, len(pad) + len(prefix), st):
                lines.append(prefix + one)
            else:
                lines.append(f"VAR {name} =\n{inner}" + _fmt_seq(expr, level + 1, len(inner), st))
        elif kw == "RETURN":
            lines.append("RETURN\n" + inner + _fmt_seq(seg[1:], level + 1, len(inner), st))
        else:
            lines.append(_fmt_seq(seg, level, len(pad), st))
    return ("\n" + pad).join(lines)


_HEADER = re.compile(r"^\s*((?:'[^']*'|[^=():\"\n])+?)\s*(:=|=)(?!=)\s*", re.S)


def split_header(src: str) -> tuple[str | None, str]:
    """'Total Sales = SUM(...)' -> ('Total Sales', 'SUM(...)'). Leaves plain expressions alone."""
    m = _HEADER.match(src or "")
    if not m:
        return None, src
    name = m.group(1).strip()
    rest = src[m.end():]
    if not rest.strip() or name.upper().startswith(("VAR ", "EVALUATE", "DEFINE")) or name.upper() in KEYWORDS:
        return None, src
    # "x = 1" where x is a single bare identifier and the rest is short is ambiguous, but a measure
    # definition is far more common in pasted code, so treat it as a header.
    return name, rest


def format_dax(src: str, st: Style | None = None) -> str:
    st = st or Style()
    name, body = split_header(src)
    nodes = parse(body)
    if name is not None:
        return f"{name} =\n{st.indent}" + _fmt_seq(nodes, 1, len(st.indent), st)
    return _fmt_seq(nodes, 0, 0, st)


# ============================================================== explainer
FUNCS = {
    # aggregation
    "SUM": ("Aggregation", "Adds up all numbers in a column."),
    "AVERAGE": ("Aggregation", "Average of a column."),
    "MIN": ("Aggregation", "Smallest value in a column (or of two values)."),
    "MAX": ("Aggregation", "Largest value in a column (or of two values)."),
    "COUNT": ("Aggregation", "Counts non-blank values in a column."),
    "COUNTA": ("Aggregation", "Counts non-blank values of any type."),
    "COUNTROWS": ("Aggregation", "Counts the rows in a table."),
    "COUNTBLANK": ("Aggregation", "Counts blank values in a column."),
    "DISTINCTCOUNT": ("Aggregation", "Counts distinct values in a column."),
    "DISTINCTCOUNTNOBLANK": ("Aggregation", "Counts distinct non-blank values."),
    "SUMX": ("Iterator", "Goes row by row through a table, calculates an expression and adds the results."),
    "AVERAGEX": ("Iterator", "Row-by-row expression, then the average."),
    "MINX": ("Iterator", "Row-by-row expression, then the smallest result."),
    "MAXX": ("Iterator", "Row-by-row expression, then the largest result."),
    "COUNTX": ("Iterator", "Counts rows where the expression isn't blank."),
    "CONCATENATEX": ("Iterator", "Row-by-row text, joined with a separator."),
    "RANKX": ("Iterator", "Ranks the current item among all rows of a table."),
    "PRODUCTX": ("Iterator", "Row-by-row expression, then multiplies the results."),
    # filter context
    "CALCULATE": ("Filter", "Evaluates an expression with a changed filter context."),
    "CALCULATETABLE": ("Filter", "Returns a table evaluated with a changed filter context."),
    "FILTER": ("Filter", "Keeps only the rows of a table that meet a condition."),
    "ALL": ("Filter", "Removes filters from a table or columns."),
    "ALLEXCEPT": ("Filter", "Removes all filters from a table except on the listed columns."),
    "ALLSELECTED": ("Filter", "Removes filters inside the visual but keeps outside ones (slicers, page filters)."),
    "ALLNOBLANKROW": ("Filter", "Like ALL, without the blank row added for missing keys."),
    "REMOVEFILTERS": ("Filter", "Removes filters (a clearer name for ALL inside CALCULATE)."),
    "KEEPFILTERS": ("Filter", "Adds a filter on top of existing ones instead of replacing them."),
    "VALUES": ("Filter", "The distinct values visible in the current filter context."),
    "DISTINCT": ("Filter", "Distinct values of a column or rows of a table."),
    "SELECTEDVALUE": ("Filter", "The single value selected in a column, or an alternative when there's more than one."),
    "HASONEVALUE": ("Filter", "True when exactly one value of the column is visible."),
    "ISFILTERED": ("Filter", "True when the column is filtered directly."),
    "ISCROSSFILTERED": ("Filter", "True when the column is filtered directly or through a relationship."),
    "USERELATIONSHIP": ("Relationship", "Uses an inactive relationship for this calculation only."),
    "CROSSFILTER": ("Relationship", "Changes a relationship's filter direction for this calculation only."),
    "TREATAS": ("Relationship", "Applies the values of one table as a filter on other columns, like a virtual relationship."),
    "RELATED": ("Relationship", "Looks up a value from the 'one' side of a relationship."),
    "RELATEDTABLE": ("Relationship", "The related rows on the 'many' side of a relationship."),
    "LOOKUPVALUE": ("Relationship", "Finds a value in a table by matching search columns (no relationship needed)."),
    # logic
    "IF": ("Logic", "Returns one value when a condition is true and another when it's false."),
    "SWITCH": ("Logic", "Picks a result by matching a value against a list (SWITCH(TRUE(), …) checks conditions in order)."),
    "AND": ("Logic", "True when both conditions are true."),
    "OR": ("Logic", "True when either condition is true."),
    "NOT": ("Logic", "Reverses true/false."),
    "IFERROR": ("Logic", "Returns an alternative when the expression errors."),
    "ISERROR": ("Logic", "True when the expression errors."),
    "ISBLANK": ("Logic", "True when the value is blank."),
    "COALESCE": ("Logic", "The first argument that isn't blank."),
    "TRUE": ("Logic", "The value true."),
    "FALSE": ("Logic", "The value false."),
    "BLANK": ("Logic", "A blank (empty) value."),
    "CONTAINS": ("Logic", "True when a table has a row with the given values."),
    "CONTAINSSTRING": ("Text", "True when text contains another text (not case-sensitive)."),
    # math
    "DIVIDE": ("Math", "Safe division: returns blank (or an alternative) instead of an error on divide-by-zero."),
    "ROUND": ("Math", "Rounds to a number of digits."),
    "ABS": ("Math", "Absolute value."),
    "INT": ("Math", "Rounds down to a whole number."),
    "MOD": ("Math", "Remainder after division."),
    "POWER": ("Math", "Raises a number to a power."),
    "SQRT": ("Math", "Square root."),
    # time intelligence
    "SAMEPERIODLASTYEAR": ("Time intelligence", "The same dates shifted back one year."),
    "DATEADD": ("Time intelligence", "The dates shifted by a number of days, months, quarters or years."),
    "PARALLELPERIOD": ("Time intelligence", "A full period (month, quarter, year) shifted back or forward."),
    "DATESYTD": ("Time intelligence", "Dates from the start of the year to the current date."),
    "DATESMTD": ("Time intelligence", "Dates from the start of the month to the current date."),
    "DATESQTD": ("Time intelligence", "Dates from the start of the quarter to the current date."),
    "TOTALYTD": ("Time intelligence", "Year-to-date total of an expression."),
    "TOTALMTD": ("Time intelligence", "Month-to-date total of an expression."),
    "TOTALQTD": ("Time intelligence", "Quarter-to-date total of an expression."),
    "DATESBETWEEN": ("Time intelligence", "Dates between a start and end date."),
    "DATESINPERIOD": ("Time intelligence", "Dates in a period counted back or forward from a date."),
    "PREVIOUSMONTH": ("Time intelligence", "All dates of the previous month."),
    "PREVIOUSYEAR": ("Time intelligence", "All dates of the previous year."),
    "PREVIOUSDAY": ("Time intelligence", "The previous day."),
    "NEXTMONTH": ("Time intelligence", "All dates of the next month."),
    "STARTOFMONTH": ("Time intelligence", "The first date of the month."),
    "ENDOFMONTH": ("Time intelligence", "The last date of the month."),
    "STARTOFYEAR": ("Time intelligence", "The first date of the year."),
    "ENDOFYEAR": ("Time intelligence", "The last date of the year."),
    "FIRSTDATE": ("Time intelligence", "The first visible date."),
    "LASTDATE": ("Time intelligence", "The last visible date."),
    # dates
    "TODAY": ("Date", "Today's date."),
    "NOW": ("Date", "The current date and time."),
    "DATE": ("Date", "Builds a date from year, month and day."),
    "YEAR": ("Date", "The year of a date."),
    "MONTH": ("Date", "The month number of a date."),
    "DAY": ("Date", "The day of the month."),
    "EOMONTH": ("Date", "The last day of the month, a number of months away."),
    "DATEDIFF": ("Date", "The difference between two dates in a given unit."),
    "CALENDAR": ("Date", "A table of dates between two dates."),
    "CALENDARAUTO": ("Date", "A table of dates covering all dates in the model."),
    "WEEKDAY": ("Date", "Day of the week as a number."),
    "WEEKNUM": ("Date", "Week number of the year."),
    # text
    "FORMAT": ("Text", "Turns a value into text with a format, such as \"0.0%\". The result is text, not a number."),
    "CONCATENATE": ("Text", "Joins two texts."),
    "LEFT": ("Text", "The first characters of a text."),
    "RIGHT": ("Text", "The last characters of a text."),
    "MID": ("Text", "Characters from the middle of a text."),
    "LEN": ("Text", "Number of characters."),
    "UPPER": ("Text", "Upper-case text."),
    "LOWER": ("Text", "Lower-case text."),
    "TRIM": ("Text", "Removes extra spaces."),
    "SUBSTITUTE": ("Text", "Replaces text."),
    "SEARCH": ("Text", "Position of text inside text (not case-sensitive)."),
    "VALUE": ("Text", "Converts text to a number."),
    "USERPRINCIPALNAME": ("Info", "The signed-in user's email (used in row-level security)."),
    "USERNAME": ("Info", "The signed-in user's name."),
    # tables
    "SUMMARIZE": ("Table", "Groups a table by columns (adding columns here is discouraged; use ADDCOLUMNS)."),
    "SUMMARIZECOLUMNS": ("Table", "Groups by columns and adds calculated columns; what visuals use under the hood."),
    "ADDCOLUMNS": ("Table", "Adds calculated columns to a table."),
    "SELECTCOLUMNS": ("Table", "Picks and renames columns of a table."),
    "TOPN": ("Table", "The top N rows of a table by an expression."),
    "GENERATESERIES": ("Table", "A one-column table of numbers in a range."),
    "UNION": ("Table", "Stacks tables on top of each other."),
    "INTERSECT": ("Table", "Rows that appear in both tables."),
    "EXCEPT": ("Table", "Rows in the first table but not the second."),
    "CROSSJOIN": ("Table", "Every combination of rows from the tables."),
    "NATURALINNERJOIN": ("Table", "Joins two tables on columns with the same name."),
    "DATATABLE": ("Table", "A table typed in directly."),
    "ROW": ("Table", "A one-row table."),
    "EARLIER": ("Row context", "A value from an outer row context (VAR is usually clearer)."),
    "ISINSCOPE": ("Filter", "True when the column is the current level of a hierarchy in a visual."),
    "WINDOW": ("Window", "Rows in a window relative to the current row."),
    "OFFSET": ("Window", "A row a number of positions before or after the current row."),
    "INDEX": ("Window", "A row at an absolute position."),
}
TIME_INTEL = {k for k, v in FUNCS.items() if v[0] == "Time intelligence"}
ITERATORS = {k for k, v in FUNCS.items() if v[0] == "Iterator"} | {"FILTER", "ADDCOLUMNS", "SELECTCOLUMNS", "GENERATE"}


def _short(nodes, n=70) -> str:
    s = _inline(nodes, Style(space_paren=False))
    return s if len(s) <= n else s[: n - 1] + "…"


def _walk(nodes):
    for n in nodes:
        yield n
        if isinstance(n, Call):
            for a in n.args:
                yield from _walk(a)
        elif isinstance(n, Group):
            for a in n.items:
                yield from _walk(a)


def _depth(nodes, d=0) -> int:
    best = d
    for n in nodes:
        if isinstance(n, Call):
            for a in n.args:
                best = max(best, _depth(a, d + 1))
        elif isinstance(n, Group):
            for a in n.items:
                best = max(best, _depth(a, d))
    return best


def _describe_call(c: Call) -> str:
    f = c.name.upper()
    a = [_short(x, 60) for x in c.args]
    g = lambda i: f"`{a[i]}`" if i < len(a) else "…"
    if f in ("CALCULATE", "CALCULATETABLE"):
        if len(a) <= 1:
            return f"**{f}** evaluates {g(0)} in the current filter context (turning any row context into a filter)."
        return f"**{f}** evaluates {g(0)} after applying {len(a) - 1} filter change(s): " + "; ".join(f"`{x}`" for x in a[1:]) + "."
    if f == "FILTER":
        return f"**FILTER** goes through {g(0)} row by row and keeps the rows where {g(1)}."
    if f in ("SUMX", "AVERAGEX", "MINX", "MAXX", "COUNTX", "PRODUCTX"):
        what = {"SUMX": "adds them up", "AVERAGEX": "averages them", "MINX": "takes the smallest", "MAXX": "takes the largest",
                "COUNTX": "counts the non-blank ones", "PRODUCTX": "multiplies them"}[f]
        return f"**{f}** goes through {g(0)} row by row, calculates {g(1)} for each row, and {what}."
    if f == "DIVIDE":
        alt = f", or {g(2)} when it's zero" if len(a) > 2 else ", or blank when it's zero"
        return f"**DIVIDE** divides {g(0)} by {g(1)}{alt}."
    if f == "IF":
        return f"**IF** checks {g(0)}: when true it returns {g(1)}" + (f", otherwise {g(2)}." if len(a) > 2 else ", otherwise blank.")
    if f == "SWITCH":
        if a and a[0].upper().replace(" ", "") in ("TRUE()", "TRUE"):
            return f"**SWITCH(TRUE())** checks {max(0, (len(a) - 1) // 2)} conditions in order and returns the result of the first true one."
        return f"**SWITCH** compares {g(0)} against {max(0, (len(a) - 1) // 2)} values and returns the matching result."
    if f in ("ALL", "REMOVEFILTERS"):
        return f"**{f}** removes filters from {', '.join(f'`{x}`' for x in a) or 'every table'}."
    if f == "ALLEXCEPT":
        return f"**ALLEXCEPT** removes filters from {g(0)} except on " + ", ".join(f"`{x}`" for x in a[1:]) + "."
    if f == "USERELATIONSHIP":
        return f"**USERELATIONSHIP** switches on the inactive relationship between {g(0)} and {g(1)} for this calculation."
    if f == "DATEADD":
        return f"**DATEADD** shifts the dates in {g(0)} by {g(1)} {a[2].lower() if len(a) > 2 else ''}."
    if f == "SAMEPERIODLASTYEAR":
        return f"**SAMEPERIODLASTYEAR** takes the dates in {g(0)} and moves them back one year."
    if f in ("TOTALYTD", "TOTALMTD", "TOTALQTD"):
        return f"**{f}** calculates {g(0)} from the start of the period up to the current date using {g(1)}."
    if f == "RELATED":
        return f"**RELATED** fetches {g(0)} from the related table on the 'one' side."
    if f == "SELECTEDVALUE":
        return f"**SELECTEDVALUE** returns the single selected value of {g(0)}" + (f", or {g(1)} when there are several." if len(a) > 1 else ", or blank when there are several.")
    if f == "TOPN":
        return f"**TOPN** keeps the top {g(0)} rows of {g(1)} ranked by {g(2)}."
    if f == "RANKX":
        return f"**RANKX** ranks the current item among the rows of {g(0)} by {g(1)}."
    if f in ("SUM", "AVERAGE", "MIN", "MAX", "COUNT", "COUNTA", "DISTINCTCOUNT", "COUNTROWS"):
        return f"**{f}** of {g(0)}: {FUNCS[f][1].lower()}"
    desc = FUNCS.get(f, ("", "A DAX function."))[1]
    return f"**{f}**: {desc}"


def _outline(nodes, level=0, out=None):
    out = [] if out is None else out
    if _is_block(nodes):
        segs, cur = [], []
        for n in nodes:
            if isinstance(n, Tok) and n.kind == "ident" and n.text.upper() in ("VAR", "RETURN") and cur:
                segs.append(cur); cur = []
            cur.append(n)
        segs.append(cur)
        for seg in segs:
            kw = seg[0].text.upper() if isinstance(seg[0], Tok) else ""
            if kw == "VAR":
                eq = next((i for i, n in enumerate(seg) if isinstance(n, Tok) and n.text == "="), 1)
                out.append((level, f"Variable **{_short(seg[1:eq], 40)}** = `{_short(seg[eq + 1:])}`"))
                _outline(seg[eq + 1:], level + 1, out)
            elif kw == "RETURN":
                out.append((level, f"**Returns** `{_short(seg[1:])}`"))
                _outline(seg[1:], level + 1, out)
        return out
    for n in nodes:
        if isinstance(n, Call):
            out.append((level, _describe_call(n)))
            for a in n.args:
                _outline(a, level + 1, out)
        elif isinstance(n, Group):
            for a in n.items:
                _outline(a, level, out)
    return out


def explain_dax(src: str, measure_names: set[str] | None = None) -> dict:
    name, body = split_header(src)
    nodes = parse(body)
    toks = tokenize(body)
    calls = [n for n in _walk(nodes) if isinstance(n, Call)]
    fn_counts: dict[str, int] = {}
    for c in calls:
        fn_counts[c.name.upper()] = fn_counts.get(c.name.upper(), 0) + 1

    # references
    columns, bare, tables = set(), set(), set()
    for i, t in enumerate(toks):
        if t.kind == "column":
            prev = toks[i - 1] if i else None
            col = t.text[1:-1].replace("]]", "]")
            if prev and prev.kind in ("table", "ident") and prev.text.upper() not in KEYWORDS and not (i + 1 < len(toks) and False):
                tname = prev.text[1:-1].replace("''", "'") if prev.kind == "table" else prev.text
                columns.add((tname, col)); tables.add(tname)
            else:
                bare.add(col)
        elif t.kind == "table":
            tables.add(t.text[1:-1].replace("''", "'"))
    var_names = []
    for i, t in enumerate(toks):
        if t.kind == "ident" and t.text.upper() == "VAR" and i + 1 < len(toks):
            var_names.append(toks[i + 1].text)
    measures = sorted(b for b in bare if measure_names is None or b in measure_names)
    ambiguous = sorted(b for b in bare if measure_names is not None and b not in measure_names)

    # warnings
    warns = []
    ups = set(fn_counts)
    if ups & {"IFERROR", "ISERROR"}:
        warns.append("Uses IFERROR/ISERROR, which forces slower evaluation. Use DIVIDE() or test the condition directly.")
    if any(t.kind == "op" and t.text == "/" for t in toks) and "DIVIDE" not in ups:
        warns.append("Divides with \"/\", which errors on divide-by-zero. DIVIDE(a, b) returns blank instead.")
    for c in calls:
        if c.name.upper() == "FILTER" and c.args and len(c.args[0]) == 1 and isinstance(c.args[0][0], Tok) and c.args[0][0].kind in ("table", "ident"):
            warns.append(f"FILTER over the whole table `{_short(c.args[0])}` scans every row. Filtering a column (or KEEPFILTERS) is usually faster.")
            break
    for v in var_names:
        uses = sum(1 for t in toks if t.kind == "ident" and t.text == v)
        if uses <= 1:
            warns.append(f"Variable `{v}` is defined but never used.")
    if "FORMAT" in ups:
        warns.append("FORMAT returns text, so the result can't be summed or sorted as a number.")
    if "SUMMARIZE" in ups and any(len(c.args) > 2 and any(isinstance(n, Tok) and n.kind == "string" for a in c.args for n in a)
                                  for c in calls if c.name.upper() == "SUMMARIZE"):
        warns.append("SUMMARIZE adds calculated columns here; ADDCOLUMNS(SUMMARIZE(...)) is safer.")
    if fn_counts.get("CALCULATE", 0) >= 3:
        warns.append("Several nested CALCULATE calls; variables can make this easier to read and faster.")
    if any(f in ups for f in ("EARLIER", "EARLIEST")):
        warns.append("EARLIER is hard to read; a variable holding the outer value is clearer.")

    # plain-English summary
    bits = []
    if var_names:
        bits.append(f"defines {len(var_names)} variable{'s' if len(var_names) > 1 else ''} ({', '.join(var_names)})")
    if ups & {"CALCULATE", "CALCULATETABLE"}:
        bits.append("changes the filter context with CALCULATE")
    if ups & ITERATORS:
        bits.append("works row by row with " + ", ".join(sorted(ups & ITERATORS)))
    if ups & TIME_INTEL:
        bits.append("compares periods with " + ", ".join(sorted(ups & TIME_INTEL)))
    if ups & {"USERELATIONSHIP", "CROSSFILTER", "TREATAS"}:
        bits.append("changes how relationships filter, using " + ", ".join(sorted(ups & {"USERELATIONSHIP", "CROSSFILTER", "TREATAS"})))
    top = next((n for n in nodes if isinstance(n, Call)), None)
    ret = None
    if _is_block(nodes):
        idx = max((i for i, n in enumerate(nodes) if isinstance(n, Tok) and n.text.upper() == "RETURN"), default=None)
        ret = nodes[idx + 1:] if idx is not None else None
    kind = "calculated column / measure" if name else "expression"
    subject = f"**{name}**" if name else "This expression"
    summary = f"{subject} " + (", ".join(bits[:-1]) + (" and " if len(bits) > 1 else "") + bits[-1] if bits else "is a simple calculation")
    if ret:
        summary += f", and returns `{_short(ret)}`."
    elif top:
        summary += f". The outer function is **{top.name.upper()}**: {FUNCS.get(top.name.upper(), ('', 'a DAX function.'))[1].lower()}"
    else:
        summary += "."

    funcs = [{"Function": f, "Category": FUNCS.get(f, ("Other", ""))[0], "Uses": n, "What it does": FUNCS.get(f, ("", "Not in the built-in reference."))[1]}
             for f, n in sorted(fn_counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {
        "name": name, "kind": kind, "summary": summary, "outline": _outline(nodes), "functions": funcs,
        "columns": sorted(columns), "measures": measures, "ambiguous": ambiguous, "tables": sorted(tables),
        "variables": var_names, "warnings": warns,
        "metrics": {"Functions": len(calls), "Distinct functions": len(fn_counts), "Nesting depth": _depth(nodes),
                    "Variables": len(var_names), "Characters": len(body.strip())},
    }
