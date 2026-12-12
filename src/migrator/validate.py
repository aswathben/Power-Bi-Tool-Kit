"""Layer 3: check the generated project by reading the files back.

This works from the emitted text, not from the plan, so it also catches mistakes
made while writing files. It cannot prove that Power BI Desktop loads the data or
that totals match Tableau; that still needs a person.
"""
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from jsonschema import Draft7Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7
from .pbir import BASE, RESOURCES

PASS, WARN, FAIL = "Passed", "Check", "Failed"
NAME = r"(?:'(?:[^']|'')*'|[A-Za-z_][A-Za-z0-9_]*)"
DAX_FUNCTIONS = set("""ABS ALL ALLEXCEPT ALLSELECTED AVERAGE AVERAGEX BLANK CALCULATE COALESCE CONTAINSSTRINGEXACT
CONVERT COS COUNTA COUNTAX COUNTROWS DATE DATEDIFF DATEVALUE DAY DEGREES DISTINCT DISTINCTCOUNTNOBLANK DIVIDE
EDATE EXACT EXP FALSE FILTER FIND FORMAT GENERATESERIES HOUR IF INT ISBLANK LEFT LEN LN LOG LOWER MAX MAXX
MEDIAN MEDIANX MID MIN MINUTE MINX MOD MONTH NOT NOW PATHITEM PERCENTILE.INC PERCENTILEX.INC PI POWER QUARTER
QUOTIENT RADIANS RANKX REMOVEFILTERS RIGHT ROUND SECOND SELECTCOLUMNS SELECTEDVALUE SIGN SIN SQRT STDEV.P
STDEV.S STDEVX.P STDEVX.S SUBSTITUTE SUM SUMMARIZE SUMX SWITCH TAN TIME TODAY TRIM TRUE TRUNC UPPER
USERPRINCIPALNAME VALUE VAR.P VAR.S VARX.P VARX.S WEEKDAY WEEKNUM YEAR KEEPFILTERS CONCATENATEX MROUND CEILING
FLOOR EOMONTH ISFILTERED VALUES REPT UNICHAR UNICODE CALENDAR ADDCOLUMNS COUNTX CONTAINSSTRING DISTINCTCOUNT
QUOTIENT CONTAINS RETURN IN""".split())


@dataclass
class Check:
    name: str
    result: str
    detail: str = ""
    problems: list = field(default_factory=list)


def unquote(name):
    name = name.strip()
    return name[1:-1].replace("''", "'") if name.startswith("'") else name


@lru_cache(maxsize=1)
def schema_registry():
    registry = Registry()
    root = RESOURCES / "schemas"
    for path in root.rglob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(data, default_specification=DRAFT7)
        registry = registry.with_resource(BASE + path.relative_to(root).as_posix(), resource)
    return registry


def strip_strings(dax):
    return re.sub(r'"(?:[^"]|"")*"', '""', dax)


def read_model(files):
    """Re-read the emitted TMDL into tables, columns, measures and expressions."""
    tables, relationships, problems = {}, [], []
    for path, text in files.items():
        if not path.endswith(".tmdl"):
            continue
        for n, line in enumerate(text.split("\n"), 1):
            if line.startswith(" "):
                problems.append(f"{path}:{n} is indented with spaces, TMDL needs tabs")
        if "/relationships.tmdl" in path:
            for block in re.split(r"^relationship ", text, flags=re.M)[1:]:
                ends = re.findall(rf"(?:from|to)Column: ({NAME})\.({NAME})", block)
                relationships.append([(unquote(a), unquote(b)) for a, b in ends])
        if "/tables/" not in path:
            continue
        head = re.search(rf"^table ({NAME})$", text, flags=re.M)
        if not head:
            problems.append(f"{path} has no table declaration")
            continue
        name = unquote(head.group(1))
        if name in tables:
            problems.append(f"Table '{name}' is defined twice")
        table = tables[name] = {"columns": {}, "measures": {}, "sort": [], "levels": [], "source": ""}
        lines = text.split("\n")
        found = []
        for n, line in enumerate(lines):
            m = re.match(rf"^\t(column|measure) ({NAME})(?: =(?: (.*))?)?$", line)
            if not m:
                continue
            expr = m.group(3) or ""
            if line.endswith(" ="):
                body = []
                for nxt in lines[n + 1:]:
                    if not nxt.startswith("\t\t\t"):
                        break
                    body.append(nxt.strip())
                expr = "\n".join(body)
            found.append((m.group(1), m.group(2), expr))
        for kind, obj, expr in found:
            obj = unquote(obj)
            if obj.lower() in {x.lower() for x in [*table["columns"], *table["measures"]]}:
                problems.append(f"'{name}' has two fields called '{obj}'")
            table[kind + "s"][obj] = expr
        table["sort"] = [unquote(x) for x in re.findall(rf"^\t\tsortByColumn: ({NAME})$", text, flags=re.M)]
        table["levels"] = [unquote(x) for x in re.findall(rf"^\t\t\tcolumn: ({NAME})$", text, flags=re.M)]
        source = re.search(r"^\t\tsource =\n(.*?)(?=^\t\w|\Z)", text, flags=re.M | re.S)
        table["source"] = source.group(1) if source else ""
        if not table["source"].strip():
            problems.append(f"Table '{name}' has no data source")
    return tables, relationships, problems


def balanced(text, pairs="()[]{}"):
    stack, close = [], {pairs[i + 1]: pairs[i] for i in range(0, len(pairs), 2)}
    for ch in text:
        if ch in close.values():
            stack.append(ch)
        elif ch in close and (not stack or stack.pop() != close[ch]):
            return False
    return not stack


def check_dax(label, dax, tables, measures):
    problems, code = [], strip_strings(dax)
    bare = re.sub(r"'(?:[^']|'')*'", "T", re.sub(r"\[(?:[^\]]|\]\])*\]", "[]", code))
    if not balanced(bare, "(){}"):
        problems.append(f"{label}: brackets do not match")
    for t, c in re.findall(r"('(?:[^']|'')*')\[((?:[^\]]|\]\])*)\]", code):
        if c.replace("]]", "]") not in tables.get(unquote(t), {}).get("columns", {}):
            problems.append(f"{label}: {t}[{c}] does not exist")
    rest = re.sub(r"'(?:[^']|'')*'\[(?:[^\]]|\]\])*\]", "", code)
    for m in re.findall(r"\[((?:[^\]]|\]\])*)\]", re.sub(r"'(?:[^']|'')*'", "", rest)):
        if not m.startswith("@") and m.replace("]]", "]") not in measures:
            problems.append(f"{label}: measure [{m}] does not exist")
    for t in re.findall(r"'(?:[^']|'')*'", rest):
        if unquote(t) not in tables:
            problems.append(f"{label}: table {t} does not exist")
    for fn in re.findall(r"([A-Za-z][A-Za-z0-9.]*)\s*\(", bare):
        if fn.upper() not in DAX_FUNCTIONS:
            problems.append(f"{label}: '{fn}' is not on the list of functions this tool uses; confirm it in Power BI")
    return problems


def find_cycles(tables):
    graph = {}
    for t, data in tables.items():
        for kind in ("columns", "measures"):
            for name, dax in data[kind].items():
                node = ("m", name) if kind == "measures" else (t, name)
                code = strip_strings(dax or "")
                deps = {(unquote(a), b.replace("]]", "]")) for a, b in re.findall(r"('(?:[^']|'')*')\[((?:[^\]]|\]\])*)\]", code)}
                rest = re.sub(r"'(?:[^']|'')*'\[(?:[^\]]|\]\])*\]", "", code)
                graph[node] = deps | {("m", m.replace("]]", "]")) for m in re.findall(r"\[((?:[^\]]|\]\])*)\]", rest)}
    state, bad = {}, []

    def visit(node):
        state[node] = 1
        for nxt in graph.get(node, ()):
            if state.get(nxt) == 1:
                bad.append(f"'{node[1]}' and '{nxt[1]}' refer to each other")
            elif nxt not in state:
                visit(nxt)
        state[node] = 2
    for node in graph:
        if node not in state:
            visit(node)
    return bad


def visual_refs(node):
    """Yield (kind, table, name) for every field reference in a visual."""
    if isinstance(node, dict):
        aliases = {s.get("Name"): s.get("Entity") for s in node.get("From", []) if isinstance(s, dict)} if "From" in node else None
        for kind in ("Column", "Measure"):
            if isinstance(node.get(kind), dict) and "Property" in node[kind]:
                yield kind, node[kind]["Expression"]["SourceRef"], node[kind]["Property"]
        for key, child in node.items():
            for kind, src, prop in visual_refs(child):
                if aliases and "Source" in src:
                    src = {"Entity": aliases.get(src["Source"])}
                yield kind, src, prop
    elif isinstance(node, list):
        for child in node:
            yield from visual_refs(child)


def validate(files, plan):
    checks = []

    def record(name, problems, ok, level=FAIL):
        problems = list(dict.fromkeys(problems))
        checks.append(Check(name, level if problems else PASS, ok if not problems else f"{len(problems)} found", problems))

    # 1. JSON files against Microsoft's published schemas
    problems, count, docs = [], 0, {}
    registry = schema_registry()
    for path, text in files.items():
        if not path.endswith((".json", ".pbip", ".pbir", ".pbism", ".platform")) or "/StaticResources/" in path:
            continue
        try:
            docs[path] = doc = json.loads(text)
        except ValueError as exc:
            problems.append(f"{path}: not valid JSON ({exc})")
            continue
        uri = doc.get("$schema", "")
        if uri not in registry:
            problems.append(f"{path}: schema {uri or 'missing'} is not bundled")
            continue
        count += 1
        validator = Draft7Validator({"$ref": uri}, registry=registry)
        for err in list(validator.iter_errors(doc))[:3]:
            problems.append(f"{path}: {'/'.join(map(str, err.absolute_path)) or 'root'}: {err.message[:200]}")
    record("Report files match Microsoft's PBIR schemas", problems, f"{count} files checked")

    # 2. Project links
    problems = []
    for path, doc in docs.items():
        if path.endswith(".pbip"):
            problems += [f"{path}: {a['report']['path']} is missing" for a in doc["artifacts"]
                         if f"{a['report']['path']}/definition.pbir" not in files]
        if path.endswith("definition.pbir"):
            target = doc["datasetReference"]["byPath"]["path"].replace("../", "")
            if f"{target}/definition.pbism" not in files:
                problems.append(f"{path}: semantic model {target} is missing")
        if path.endswith("pages.json"):
            folder = path.rsplit("/", 1)[0]
            problems += [f"page {p} is missing" for p in doc["pageOrder"] if f"{folder}/{p}/page.json" not in files]
    longest = max(len(p) for p in files)
    record("Project files link together", problems, f"{len(files)} files, longest path {longest} characters")

    # 3. Model structure
    tables, relationships, problems = read_model(files)
    for name, t in tables.items():
        problems += [f"'{name}': sort column '{c}' does not exist" for c in t["sort"] if c not in t["columns"]]
        problems += [f"'{name}': hierarchy level '{c}' does not exist" for c in t["levels"] if c not in t["columns"]]
        if not balanced(re.sub(r'"(?:[^"]|"")*"', "", t["source"])):
            problems.append(f"'{name}': brackets in the data source do not match")
    seen = [m.lower() for t in tables.values() for m in t["measures"]]
    problems += [f"Measure '{m}' is defined more than once" for m in {m for m in seen if seen.count(m) > 1}]
    for ends in relationships:
        problems += [f"Relationship column '{t}'[{c}] does not exist" for t, c in ends
                     if c not in tables.get(t, {}).get("columns", {})]
        if len(ends) != 2:
            problems.append("A relationship does not have two ends")
    record("Semantic model (TMDL) is consistent", problems,
           f"{len(tables)} tables, {sum(len(t['columns']) for t in tables.values())} columns, "
           f"{len(seen)} measures, {len(relationships)} relationships")

    # 4. DAX
    measures = {m for t in tables.values() for m in t["measures"]}
    hard, soft, total = [], [], 0
    expressions = [(f"{t}[{n}]" if k == "columns" else f"[{n}]", dax) for t, d in tables.items()
                   for k in ("columns", "measures") for n, dax in d[k].items() if dax]
    expressions += [(f"Role {r.name}", dax) for r in plan.model.roles for _, dax in [(r.table, r.dax), *r.extra]]
    problems_roles = [f"Role {r.name}: table '{t}' does not exist" for r in plan.model.roles
                      for t, _ in [(r.table, r.dax), *r.extra] if t not in tables]
    for label, dax in expressions:
        total += 1
        for p in check_dax(label, dax, tables, measures):
            (soft if "not on the list" in p else hard).append(p)
    hard += find_cycles(tables) + problems_roles
    record("DAX refers to real tables, columns and measures", hard, f"{total} expressions checked")
    if soft:
        record("DAX uses known functions", soft, "", WARN)

    # 5. Visuals
    problems, layout, n = [], [], 0
    sizes = {p.rsplit("/", 1)[0]: d for p, d in docs.items() if p.endswith("/page.json")}
    for path, doc in docs.items():
        if not path.endswith("visual.json"):
            continue
        n += 1
        title = path.split("/")[-2]
        for kind, src, prop in visual_refs(doc):
            table = tables.get(src.get("Entity"), {})
            if prop not in table.get("columns" if kind == "Column" else "measures", {}):
                problems.append(f"Visual {title}: {kind.lower()} {src.get('Entity')}[{prop}] does not exist")
        pos, page = doc["position"], sizes[path.split("/visuals/")[0]]
        if pos["width"] < 20 or pos["height"] < 20:
            layout.append(f"{page['displayName']}: a {doc['visual']['visualType']} is too small to read")
        if pos["x"] + pos["width"] > page["width"] + 2 or pos["y"] + pos["height"] > page["height"] + 2:
            layout.append(f"{page['displayName']}: a {doc['visual']['visualType']} runs off the page")
    record("Visuals only use fields that exist", problems, f"{n} visuals checked")
    record("Visuals fit on their pages", layout, f"{len(sizes)} pages checked", WARN)

    # 6. Nothing was lost on the way
    reported = {(f.area, f.item) for f in plan.findings}
    wb = plan.workbook
    if hasattr(wb, "coverage"):
        missing, detail = wb.coverage(plan)
        record(f"Every {plan.source_tool} item is accounted for", missing, detail)
        return checks
    missing = [f"Worksheet '{w.name}' is not in the report" for w in wb.worksheets if ("Worksheet", w.name) not in reported]
    missing += [f"Dashboard '{d.name}' is not in the report" for d in wb.dashboards
                if not {("Dashboard", d.name), ("Story", d.name)} & reported]
    for ds in wb.datasources.values():
        for c in ds.columns.values():
            if c.calc_class and not c.is_numrec and not any(f.source == (c.formula or f"({c.calc_class})") for f in plan.findings):
                missing.append(f"Calculation '{c.label}' is not in the report")
    record("Every Tableau item is accounted for", missing,
           f"{len(wb.worksheets)} worksheets, {len(wb.dashboards)} dashboards, {len(plan.findings)} items listed")
    return checks
