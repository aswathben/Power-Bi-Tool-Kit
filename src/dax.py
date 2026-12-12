"""Light DAX reference extraction: which columns and measures an expression uses."""

import re

_COMMENTS = re.compile(r"//[^\n]*|--[^\n]*|/\*.*?\*/", re.S)
_STRINGS = re.compile(r'"(?:[^"]|"")*"')
# 'Table name'[Column]  or  Table[Column]  or  [Name]
_REF = re.compile(r"(?:'((?:[^']|'')+)'|([A-Za-z_][A-Za-z0-9_]*))?\s*\[([^\]]+)\]")


def clean(expr: str) -> str:
    return _STRINGS.sub('""', _COMMENTS.sub(" ", expr or ""))


def references(expr: str):
    """Return (qualified, bare): qualified = {(table, name)}, bare = {name}."""
    qualified, bare = set(), set()
    for m in _REF.finditer(clean(expr)):
        table = m.group(1).replace("''", "'") if m.group(1) else m.group(2)
        name = m.group(3).strip()
        if table and table.upper() not in ("VAR", "RETURN", "IN"):
            qualified.add((table, name))
        else:
            bare.add(name)
    return qualified, bare


def functions(expr: str) -> set[str]:
    return {f.upper() for f in re.findall(r"\b([A-Za-z][A-Za-z0-9.]*)\s*\(", clean(expr))}


def has_raw_division(expr: str) -> bool:
    """True when the expression divides with "/" (not inside DIVIDE)."""
    return "/" in clean(expr)


def userelationship_pairs(expr: str) -> list[tuple[tuple[str, str], tuple[str, str]]]:
    out = []
    for m in re.finditer(r"USERELATIONSHIP\s*\(([^,]+),([^)]+)\)", clean(expr), re.I):
        a, b = references(m.group(1))[0], references(m.group(2))[0]
        if a and b:
            out.append((next(iter(a)), next(iter(b))))
    return out
