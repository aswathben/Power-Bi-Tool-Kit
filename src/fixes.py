"""One-click fixes for health-check findings, applied as text edits to a PBIP project
({path: text}). Each fix edits only the lines it needs, so everything else in the
TMDL and PBIR files stays exactly as it was.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from src.dax_tools import Group, Style, Tok, _inline, _is_block, format_dax, parse
from src.model_info import AUTO_DATE_PREFIXES, _tmdl_name, _tmdl_ref

SAFE, REVIEW, CHANGES = "Safe", "Review", "Changes results"


@dataclass
class Fix:
    rule: str
    obj: str
    action: str
    impact: str
    kind: str
    args: dict = field(default_factory=dict)
    default: bool = False


# ============================================================ TMDL helpers
def _ind(line: str) -> int:
    n = len(line) - len(line.lstrip("\t"))
    return n if n else (len(line) - len(line.lstrip(" "))) // 4


def _block_end(lines: list[str], start: int) -> int:
    """Index after the last line belonging to the block that starts at `start`."""
    d = _ind(lines[start])
    end = start + 1
    last = start
    while end < len(lines):
        ln = lines[end]
        if ln.strip() and _ind(ln) <= d:
            break
        if ln.strip():
            last = end
        end += 1
    return last + 1


def _delete(lines: list[str], s: int, e: int) -> list[str]:
    out = lines[:s] + lines[e:]
    # collapse the blank line left behind
    if s < len(out) and s > 0 and not out[s].strip() and not out[s - 1].strip():
        del out[s]
    return out


def _model_files(files: dict) -> dict[str, str]:
    return {p: t for p, t in files.items() if p.endswith(".tmdl")}


def _table_file(files: dict, table: str) -> str | None:
    for p, t in _model_files(files).items():
        for ln in t.split("\n"):
            s = ln.strip()
            if not s or s.startswith("///"):
                continue
            if _ind(ln) == 0 and s.startswith("table "):
                if _tmdl_name(s[6:])[0] == table:
                    return p
            break
    return None


def _find_child(lines, kind: str, name: str) -> int | None:
    for i, ln in enumerate(lines):
        if _ind(ln) == 1 and ln.strip().startswith(kind + " "):
            if _tmdl_name(ln.strip()[len(kind) + 1:])[0] == name:
                return i
    return None


def _first_prop(lines, s, e, depth) -> int:
    """Where to insert a property line in a block: before its first property, else at the end."""
    for i in range(s + 1, e):
        ln = lines[i]
        if ln.strip() and _ind(ln) == depth and re.match(r"^\s*[A-Za-z]+(\s*:|\s*$|\s+=)", ln) and not ln.strip().startswith("annotation"):
            return i
    return e


def _rel_blocks(text: str):
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if _ind(ln) == 0 and ln.strip().startswith("relationship "):
            e = _block_end(lines, i)
            props = {}
            for j in range(i + 1, e):
                m = re.match(r"^\s*([A-Za-z]+)\s*:\s*(.*)$", lines[j])
                if m:
                    props[m.group(1)] = m.group(2).strip()
            yield i, e, props, lines


def _rel_matches(props, r) -> bool:
    return (_tmdl_ref(props.get("fromColumn", "")) == (r["from_table"], r["from_column"]) and
            _tmdl_ref(props.get("toColumn", "")) == (r["to_table"], r["to_column"]))


# ============================================================ individual fixes
def fix_two_way(files, r):
    for p, t in _model_files(files).items():
        for s, e, props, lines in _rel_blocks(t):
            if _rel_matches(props, r):
                new = [ln for k, ln in enumerate(lines) if not (s < k < e and ln.strip().startswith("crossFilteringBehavior"))]
                files[p] = "\n".join(new)
                return True, "Cross-filter direction set to single."
    return False, "Couldn't find this relationship in the TMDL."


def fix_remove_relationship(files, r):
    for p, t in _model_files(files).items():
        for s, e, props, lines in _rel_blocks(t):
            if _rel_matches(props, r):
                files[p] = "\n".join(_delete(lines, s, e))
                return True, "Relationship removed."
    return False, "Couldn't find this relationship in the TMDL."


def fix_format_string(files, table, measure, fmt):
    p = _table_file(files, table)
    if not p:
        return False, f"Couldn't find table {table}."
    lines = files[p].split("\n")
    i = _find_child(lines, "measure", measure)
    if i is None:
        return False, f"Couldn't find measure {measure}."
    e = _block_end(lines, i)
    for k in range(i + 1, e):
        if lines[k].strip().startswith("formatString"):
            lines[k] = "\t\tformatString: " + fmt
            break
    else:
        lines.insert(_first_prop(lines, i, e, 2), "\t\tformatString: " + fmt)
    files[p] = "\n".join(lines)
    return True, f"Format string set to {fmt}."


def fix_hide_column(files, table, column):
    p = _table_file(files, table)
    if not p:
        return False, f"Couldn't find table {table}."
    lines = files[p].split("\n")
    i = _find_child(lines, "column", column)
    if i is None:
        return False, f"Couldn't find column {column}."
    e = _block_end(lines, i)
    if any(lines[k].strip() == "isHidden" for k in range(i + 1, e)):
        return True, "Already hidden."
    lines.insert(_first_prop(lines, i, e, 2), "\t\tisHidden")
    files[p] = "\n".join(lines)
    return True, "Column hidden."


def _references_column(text: str, column: str) -> bool:
    pats = [rf"^\s*(sortByColumn|column)\s*:\s*{re.escape(n)}\s*$" for n in (column, "'" + column.replace("'", "''") + "'")]
    return any(re.search(p, text, re.M) for p in pats)


def fix_remove_child(files, table, kind, name):
    p = _table_file(files, table)
    if not p:
        return False, f"Couldn't find table {table}."
    lines = files[p].split("\n")
    i = _find_child(lines, kind, name)
    if i is None:
        return False, f"Couldn't find {kind} {name}."
    e = _block_end(lines, i)
    rest = "\n".join(lines[:i] + lines[e:])
    if kind == "column" and _references_column(rest, name):
        return False, "Another column sorts by it or a hierarchy uses it, so it wasn't removed."
    files[p] = "\n".join(_delete(lines, i, e))
    return True, f"{kind.capitalize()} removed."


def fix_auto_dates(files):
    auto = [p for p in _model_files(files) if any(f"/{x}" in p or p.split("/")[-1].startswith(x) for x in AUTO_DATE_PREFIXES)]
    tables = set()
    for p in list(_model_files(files)):
        first = next((ln.strip() for ln in files[p].split("\n") if ln.strip() and not ln.strip().startswith("///")), "")
        if first.startswith("table ") and _tmdl_name(first[6:])[0].startswith(AUTO_DATE_PREFIXES):
            tables.add(_tmdl_name(first[6:])[0])
            auto.append(p)
    for p in set(auto):
        files.pop(p, None)
    removed_rel = 0
    for p, t in list(_model_files(files).items()):
        lines = t.split("\n")
        # relationships that touch auto date tables
        if "relationship " in t:
            for s, e, props, _ in reversed(list(_rel_blocks(t))):
                ends = {_tmdl_ref(props.get("fromColumn", ""))[0], _tmdl_ref(props.get("toColumn", ""))[0]}
                if any(x.startswith(AUTO_DATE_PREFIXES) for x in ends):
                    lines = _delete(lines, s, e)
                    removed_rel += 1
        # column "variation" blocks that point at them
        k = 0
        while k < len(lines):
            if lines[k].strip().startswith("variation ") and _ind(lines[k]) == 2:
                lines = _delete(lines, k, _block_end(lines, k))
                continue
            k += 1
        # model.tmdl refs + annotation
        lines = [ln for ln in lines if not (ln.startswith("ref table ") and _tmdl_name(ln[10:])[0].startswith(AUTO_DATE_PREFIXES))]
        files[p] = "\n".join(lines)
    model = next((p for p in files if p.endswith("/model.tmdl") or p == "model.tmdl"), None)
    if model:
        t = files[model]
        if "__PBI_TimeIntelligenceEnabled" in t:
            t = re.sub(r"annotation __PBI_TimeIntelligenceEnabled = \d", "annotation __PBI_TimeIntelligenceEnabled = 0", t)
        else:
            t = t.rstrip("\n") + "\n\nannotation __PBI_TimeIntelligenceEnabled = 0\n"
        files[model] = t
    return True, f"Removed {len(set(auto))} auto date table file(s) and {removed_rel} relationship(s); turned off Auto date/time."


def divide_rewrite(expr: str) -> str | None:
    """'a / b' -> DIVIDE(a, b); 'IFERROR(a / b, x)' -> DIVIDE(a, b, x). None when the shape isn't that simple."""
    st = Style(space_paren=True)
    nodes = parse(expr)
    prefix, target = [], nodes
    if _is_block(nodes):
        idx = max((i for i, n in enumerate(nodes) if isinstance(n, Tok) and n.text.upper() == "RETURN"), default=None)
        if idx is None:
            return None
        prefix, target = nodes[:idx + 1], nodes[idx + 1:]

    def simple_div(seq):
        ops = [i for i, n in enumerate(seq) if isinstance(n, Tok) and n.kind == "op"]
        if len(ops) == 1 and seq[ops[0]].text == "/" and 0 < ops[0] < len(seq) - 1:
            return _inline(seq[:ops[0]], st), _inline(seq[ops[0] + 1:], st)
        return None

    new = None
    if len(target) == 1 and hasattr(target[0], "name") and target[0].name.upper() == "IFERROR" and len(target[0].args) == 2:
        inner = target[0].args[0]
        if len(inner) == 1 and isinstance(inner[0], Group) and inner[0].open == "(":
            inner = inner[0].items[0]
        d = simple_div(inner)
        if d:
            new = f"DIVIDE ( {d[0]}, {d[1]}, {_inline(target[0].args[1], st)} )"
    else:
        d = simple_div(target)
        if d:
            new = f"DIVIDE ( {d[0]}, {d[1]} )"
    if new is None:
        return None
    return (_inline(prefix, st) + "\n" + new) if prefix else new


def set_measure_expression(files, table, measure, expr):
    p = _table_file(files, table)
    if not p:
        return False, f"Couldn't find table {table}."
    lines = files[p].split("\n")
    i = _find_child(lines, "measure", measure)
    if i is None:
        return False, f"Couldn't find measure {measure}."
    e = _block_end(lines, i)
    j = i + 1
    while j < e and (not lines[j].strip() or _ind(lines[j]) >= 3):
        j += 1
    head = lines[i].split("=", 1)[0].rstrip()
    expr = expr.strip()
    if "\n" in expr:
        body = [head + " ="] + [("\t\t\t" + ln) if ln.strip() else "" for ln in expr.split("\n")]
    else:
        body = [f"{head} = {expr}"]
    files[p] = "\n".join(lines[:i] + body + lines[j:])
    return True, "Expression updated."


def fix_unhide_visual(files, page_name, visual_folder):
    for p, t in files.items():
        if not p.endswith("/page.json"):
            continue
        try:
            if json.loads(t).get("displayName") != page_name:
                continue
        except Exception:
            continue
        vp = p.rsplit("/", 1)[0] + f"/visuals/{visual_folder}/visual.json"
        if vp in files:
            doc = json.loads(files[vp])
            doc.pop("isHidden", None)
            files[vp] = json.dumps(doc, indent=2, ensure_ascii=False)
            return True, "Slicer is visible again."
    return False, "Couldn't find this visual in the PBIR files."


# ============================================================ planning
def _split_obj(obj: str):
    m = re.match(r"^(.*)\[(.*)\]$", obj)
    return (m.group(1), m.group(2)) if m else (None, None)


def _split_rel(obj: str):
    a, _, b = obj.partition(" → ")
    ft, fc = _split_obj(a)
    tt, tc = _split_obj(b)
    return {"from_table": ft, "from_column": fc, "to_table": tt, "to_column": tc}


def guess_format(name: str, expr: str = "") -> str:
    n = name.lower()
    if "%" in n or any(w in n for w in ("ratio", "rate", "margin", "share", "pct", "percent", "yoy", "growth")):
        return "0.0%"
    if any(w in n for w in ("sales", "revenue", "cost", "amount", "budget", "price", "value", "profit", "spend")):
        return "#,0.00"
    return "#,0"


def plan(findings, mi, column_action: str = "hide", id_map: dict | None = None) -> list[Fix]:
    """Turn health-check findings into fixes."""
    fixes = []
    meas = {(m["table"], m["name"]): m for m in mi.measures}
    for _, f in findings.iterrows():
        rule, obj = f["Rule"], f["Object"]
        if rule == "Two-way filter":
            fixes.append(Fix(rule, obj, "Set cross-filter direction to Single", CHANGES, "two_way", {"rel": _split_rel(obj)}))
        elif rule == "Unused inactive relationship":
            fixes.append(Fix(rule, obj, "Delete the relationship", SAFE, "remove_rel", {"rel": _split_rel(obj)}, True))
        elif rule == "Auto date/time tables":
            fixes.append(Fix(rule, obj, "Delete auto date tables and turn off Auto date/time", CHANGES, "auto_dates"))
        elif rule == "No format string":
            t, n = _split_obj(obj)
            fmt = guess_format(n or "", (meas.get((t, n)) or {}).get("expression", ""))
            fixes.append(Fix(rule, obj, f"Set format string to {fmt}", SAFE, "format", {"table": t, "measure": n, "fmt": fmt}, True))
        elif rule == "Possibly unused column":
            t, n = _split_obj(obj)
            if column_action == "remove":
                fixes.append(Fix(rule, obj, "Remove the column from the model", CHANGES, "remove_column", {"table": t, "name": n}))
            else:
                fixes.append(Fix(rule, obj, "Hide the column", SAFE, "hide_column", {"table": t, "name": n}, True))
        elif rule == "Possibly unused measure":
            t, n = _split_obj(obj)
            fixes.append(Fix(rule, obj, "Delete the measure (other reports on this model might use it)", CHANGES, "remove_measure",
                             {"table": t, "name": n}))
        elif rule in ("IFERROR / ISERROR", "Division with /"):
            t, n = _split_obj(obj)
            m = meas.get((t, n))
            new = divide_rewrite(m["expression"]) if m else None
            if new:
                fixes.append(Fix(rule, obj, f"Rewrite as {new.splitlines()[-1][:70]}", REVIEW, "dax", {"table": t, "measure": n, "expr": new}, True))
        elif rule == "Hidden slicer":
            page, _, vid = obj.partition(" · ")
            folder = (id_map or {}).get(vid, vid)
            fixes.append(Fix(rule, obj, "Make the slicer visible", CHANGES, "unhide", {"page": page, "folder": folder}))
    # de-duplicate (a measure can hit both DAX rules)
    seen, out = set(), []
    for fx in fixes:
        k = (fx.kind, fx.obj)
        if k not in seen:
            seen.add(k)
            out.append(fx)
    return out


def apply(files: dict[str, str], fixes: list[Fix], format_all_dax: bool = False, measures=None) -> tuple[dict, list[dict]]:
    out = dict(files)
    log = []
    order = {"dax": 0, "format": 1, "hide_column": 2, "remove_measure": 3, "remove_column": 4, "two_way": 5, "remove_rel": 6, "unhide": 7, "auto_dates": 8}
    for fx in sorted(fixes, key=lambda x: order.get(x.kind, 9)):
        a = fx.args
        try:
            ok, msg = {
                "two_way": lambda: fix_two_way(out, a["rel"]),
                "remove_rel": lambda: fix_remove_relationship(out, a["rel"]),
                "format": lambda: fix_format_string(out, a["table"], a["measure"], a["fmt"]),
                "hide_column": lambda: fix_hide_column(out, a["table"], a["name"]),
                "remove_column": lambda: fix_remove_child(out, a["table"], "column", a["name"]),
                "remove_measure": lambda: fix_remove_child(out, a["table"], "measure", a["name"]),
                "dax": lambda: set_measure_expression(out, a["table"], a["measure"], a["expr"]),
                "unhide": lambda: fix_unhide_visual(out, a["page"], a["folder"]),
                "auto_dates": lambda: fix_auto_dates(out),
            }[fx.kind]()
        except Exception as e:
            ok, msg = False, f"Error: {e}"
        log.append({"Rule": fx.rule, "Object": fx.obj, "Fix": fx.action, "Result": "Done" if ok else "Skipped", "Note": msg})
    if format_all_dax and measures:
        done = 0
        for m in measures:
            if any(l["Object"] == f"{m['table']}[{m['name']}]" and l["Result"] == "Done" and "Delete" in l["Fix"] for l in log):
                continue
            try:
                ok, _ = set_measure_expression(out, m["table"], m["name"], format_dax(_current_expr(out, m) or m["expression"]))
                done += ok
            except Exception:
                pass
        log.append({"Rule": "Formatting", "Object": f"{done} measures", "Fix": "Format DAX", "Result": "Done", "Note": "Laid out with the DAX formatter."})
    return out, log


def _current_expr(files, m) -> str | None:
    p = _table_file(files, m["table"])
    if not p:
        return None
    lines = files[p].split("\n")
    i = _find_child(lines, "measure", m["name"])
    if i is None:
        return None
    e = _block_end(lines, i)
    first = lines[i].split("=", 1)[1].strip() if "=" in lines[i] else ""
    rest = []
    j = i + 1
    while j < e and (not lines[j].strip() or _ind(lines[j]) >= 3):
        rest.append(lines[j][3:] if lines[j].startswith("\t\t\t") else lines[j].strip())
        j += 1
    return "\n".join([first] + rest).strip() if rest else first
