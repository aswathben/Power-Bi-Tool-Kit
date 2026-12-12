"""Layer 1 and planning for layer 2.

Walks the parsed workbook, decides how each item migrates, and records a Finding
for every one, so nothing is dropped silently.
"""
import calendar
import re
from dataclasses import dataclass, field
from .dax import (AUTO, MANUAL, REVIEW, TYPE_OF, USER_FUNCS, Parser, Target, Translator, Unsupported,
                  date_trunc, dax_col, dax_date, dax_measure, dax_str, dax_table, walk)
from .parser import OBJECT_ID, find_pills
from .tmdl import MQuery, empty_query

RANK = {AUTO: 0, REVIEW: 1, MANUAL: 2}
AGG_PILLS = {"Sum": ("SUM", "Sum of"), "Avg": ("AVG", "Average of"), "Count": ("COUNT", "Count of"),
             "CountD": ("COUNTD", "Distinct count of"), "Min": ("MIN", "Minimum of"),
             "Max": ("MAX", "Maximum of"), "Median": ("MEDIAN", "Median of"),
             "Stdev": ("STDEV", "Std dev of"), "StdevP": ("STDEVP", "Std dev (population) of"),
             "Var": ("VAR", "Variance of"), "VarP": ("VARP", "Variance (population) of"),
             "Attribute": ("ATTR", "Value of")}
GEO = {"City": "City", "State": "StateOrProvince", "Country": "Country", "ZipCode": "PostalCode",
       "County": "County"}


@dataclass
class Finding:
    area: str
    item: str
    status: str
    result: str = ""
    note: str = ""
    source: str = ""
    key: str = ""


@dataclass
class MColumn:
    name: str
    datatype: str = "string"      # Tableau type for source columns, dax type for calculated ones
    dax: str = ""
    format: str = ""
    hidden: bool = False
    category: str = ""
    folder: str = ""
    sort_by: str = ""
    description: str = ""


@dataclass
class MMeasure:
    name: str
    dax: str
    format: str = ""
    folder: str = ""
    description: str = ""


@dataclass
class MTable:
    name: str
    source: str = ""
    columns: list = field(default_factory=list)
    measures: list = field(default_factory=list)
    hierarchies: list = field(default_factory=list)
    calculated: bool = False
    description: str = ""
    source_columns: bool = False   # calculated table whose columns come from its DAX (for example a calendar)


@dataclass
class MRelationship:
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    to_many: bool

    @property
    def ends(self):
        return self.from_table, self.from_column, self.to_table, self.to_column


@dataclass
class MRole:
    name: str
    table: str
    dax: str
    extra: list = field(default_factory=list)     # more (table, DAX filter) pairs for the same role
    description: str = ""


@dataclass
class Model:
    tables: list = field(default_factory=list)
    relationships: list = field(default_factory=list)
    roles: list = field(default_factory=list)
    folders: dict = field(default_factory=dict)
    folder_override: str = ""


@dataclass(frozen=True)
class Ref:
    table: str
    name: str
    measure: bool
    dtype: str = "any"


@dataclass
class VFilter:
    ref: Ref
    values: list = field(default_factory=list)      # PBIR literals
    exclude: bool = False
    minimum: str = ""
    maximum: str = ""


@dataclass
class Visual:
    name: str
    type: str
    roles: dict = field(default_factory=dict)
    filters: list = field(default_factory=list)
    sort: tuple = None
    title: str = ""
    text: str = ""
    selection: VFilter = None
    box: tuple = (0.0, 0.0, 1.0, 1.0)


@dataclass
class Page:
    name: str
    width: int = 1280
    height: int = 720
    visuals: list = field(default_factory=list)


@dataclass
class Plan:
    name: str
    model: Model
    pages: list
    findings: list
    workbook: object
    source_tool: str = "Tableau"
    extra_files: dict = field(default_factory=dict)   # path -> bytes, added to the project (for example converted data)


def number_format(fmt):
    """Tableau default-format -> Power BI format string ('' when there is no safe match)."""
    if not fmt or fmt[0] in "*" or fmt.startswith(("S", "L")):
        return ""
    body = fmt[1:] if fmt[0] in "npcC" else fmt
    body = re.sub(r'"([^"]*)"', lambda m: "".join("\\" + c for c in m.group(1)), body)
    return body if re.fullmatch(r"[#0,.%;()\-+\\$€£¥ KMB]+", body) else ""


class Converter:
    def __init__(self, workbook, overrides=None, data_folder=""):
        self.wb, self.overrides = workbook, overrides or {}
        self.model = Model(folder_override=data_folder.strip())
        self.findings, self.pages = [], []
        self.table_names, self.measure_names = set(), set()
        self.column_names = {}           # table -> set of lower-case names
        self.fields = {}                 # (ds, internal name) -> Target
        self.busy, self.homes, self.object_tables = set(), {}, {}
        self.params, self.live_params = {}, set()
        self.agg_cache, self.sheet_cache = {}, {}

    # -- helpers -------------------------------------------------------------
    def add(self, *args, **kw):
        self.findings.append(Finding(*args, **kw))

    @staticmethod
    def unique(name, used):
        name = re.sub(r"[\r\n\t]+", " ", name).strip() or "Item"
        out, i = name, 2
        while out.lower() in used:
            out, i = f"{name} {i}", i + 1
        used.add(out.lower())
        return out

    def table(self, name):
        return next(t for t in self.model.tables if t.name == name)

    def new_table(self, name, **kw):
        name = self.unique(name, self.table_names)
        self.column_names[name] = set()
        table = MTable(name, **kw)
        self.model.tables.append(table)
        return table

    def new_column(self, table, name, **kw):
        # Column and measure names must not clash inside one table
        taken = self.column_names[table]
        taken |= {m.name.lower() for m in self.table(table).measures}
        col = MColumn(self.unique(name, taken), **kw)
        self.table(table).columns.append(col)
        return col

    def new_measure(self, table, name, dax, **kw):
        if name.lower() in self.column_names[table]:
            name = f"{name} (measure)"
        m = MMeasure(self.unique(name, self.measure_names), dax, **kw)
        self.table(table).measures.append(m)
        return m

    # -- run -------------------------------------------------------------------
    def run(self):
        self.build_parameters()
        for ds in self.wb.datasources.values():
            self.build_datasource(ds)
        for ds in self.wb.datasources.values():
            self.build_calculations(ds)
            self.build_extras(ds)
        self.build_pages()
        self.build_actions()
        if self.wb.worksheets:
            self.add("Formatting", "Colours, fonts and tooltips", MANUAL, "Default Power BI theme",
                     "Custom palettes, mark labels, fonts and tooltip layouts are not migrated.")
        return Plan(self.wb.name, self.model, self.pages, self.findings, self.wb)

    # -- parameters --------------------------------------------------------------
    def literal(self, value, datatype):
        kind = TYPE_OF.get(datatype, "str")
        value = (value or "").strip()
        if kind == "num":
            number = float(value or 0)
            return str(int(number)) if number.is_integer() else repr(number)
        if kind == "bool":
            return "TRUE()" if value.lower() == "true" else "FALSE()"
        if kind == "date":
            return dax_date(value.strip("#"))
        return dax_str(value[1:-1] if len(value) > 1 and value[0] == value[-1] == '"' else value)

    def build_parameters(self):
        for p in self.wb.parameters.values():
            try:
                default = self.literal(p.value, p.datatype)
                note, status = "", AUTO
                if p.domain == "list" and p.members:
                    source = "{" + ", ".join(self.literal(m, p.datatype) for m in p.members) + "}"
                elif p.domain == "range" and {"min", "max"} <= p.range.keys() and TYPE_OF.get(p.datatype) == "num":
                    low, high = float(p.range["min"]), float(p.range["max"])
                    step = float(p.range.get("granularity") or 0) or (high - low) / 100 or 1
                    source = f"GENERATESERIES({low:g}, {high:g}, {step:g})"
                    if not p.range.get("granularity"):
                        status, note = REVIEW, "The Tableau range has no step size, so 100 steps were used."
                else:
                    source = "{" + default + "}"
                    status, note = REVIEW, "Free-entry parameter: Power BI needs a list of values, so only the default was added."
            except (Unsupported, ValueError) as exc:
                self.add("Parameter", p.caption, MANUAL, "", f"Could not be converted: {exc}.")
                continue
            table = self.new_table(p.caption, calculated=True, source=source,
                                   description=f"Tableau parameter '{p.caption}'")
            col = self.new_column(table.name, p.caption, datatype=TYPE_OF.get(p.datatype, "str"))
            measure = self.new_measure(table.name, f"{p.caption} Value",
                                       f"SELECTEDVALUE({dax_col(table.name, col.name)}, {default})")
            self.params[p.name] = (Target("param", table.name, measure.name, col.datatype, literal=default), col.name)
            self.add("Parameter", p.caption, status, f"Table {table.name} + [{measure.name}]", note)

    # -- data sources --------------------------------------------------------------
    def build_datasource(self, ds):
        physical = [c for c in ds.columns.values() if c.physical]
        groups = [(oid, caption, rel) for oid, caption, rel in ds.objects] or [("", ds.label, ds.relation)]
        for oid, caption, rel in groups:
            if oid:
                parents = {r.get("name") for r in rel.iter("relation")}
                cols = [c for c in physical if c.object_id == oid or (not c.object_id and c.parent in parents)]
            else:
                cols = physical
            table = self.new_table(caption)
            self.homes.setdefault(ds.name, table.name)
            self.object_tables[(ds.name, oid)] = table.name
            names = {}
            for c in cols:
                col = self.new_column(
                    table.name, c.label, datatype=c.datatype, hidden=c.hidden, folder=c.folder,
                    format=number_format(c.format) or ("Short Date" if c.datatype == "date" else ""),
                    category=GEO.get(c.semantic_role.split("]")[0].strip("["), ""))
                names[c.name] = col.name
                self.fields[(ds.name, c.name)] = Target("column", table.name, col.name, TYPE_OF.get(c.datatype, "any"))
            kinds = sorted({v.get("class", "unknown") for v in ds.connections.values()})
            try:
                if rel is None:
                    raise Unsupported(f"{', '.join(kinds) or 'this'} connection has no readable table definition")
                query = MQuery(ds, cols, self.model.folders, names)
                table.source = query.build(rel)
                notes = list(dict.fromkeys(query.notes))
                dates = [names[c.name] for c in cols if c.datatype in ("date", "datetime")]
                if dates and "textscan" in kinds:
                    notes.append(f"check that {', '.join(dates)} loads as a date, because text files have no fixed date format")
                status = REVIEW if notes else AUTO
            except Unsupported as exc:
                table.source = empty_query(cols, names)
                status, notes = MANUAL, [f"{exc}. An empty table with the right columns was created; connect it in Power Query"]
            if ds.has_extract:
                notes.append("the workbook used an extract; Power BI reads the original source instead")
            self.add("Table", caption, status, f"{table.name} ({len(cols)} columns)", self.sentence(notes), ", ".join(kinds))
            odd = [c.label for c in cols if c.datatype not in TYPE_OF]
            if odd:
                self.add("Column", ", ".join(odd), MANUAL, "Loaded as text", "Spatial columns have no Power BI data type.")
            aliases = [c.label for c in cols if c.has_aliases]
            if aliases:
                self.add("Column", ", ".join(aliases), MANUAL, "Original values", "Renamed values (aliases) are not migrated.")
        for rel in ds.relationships:
            self.build_relationship(ds, rel)

    @staticmethod
    def sentence(notes):
        text = "; ".join(n for n in notes if n)
        return text[:1].upper() + text[1:] + ("" if not text or text.endswith(".") else ".")

    def build_relationship(self, ds, rel):
        first, second = (self.object_tables.get((ds.name, rel[k])) for k in ("first", "second"))
        label = f"{first} - {second}"
        expr = rel["expression"]
        ops = [e.get("op", "") for e in expr.findall("expression")] if expr is not None else []
        ends = [self.fields.get((ds.name, re.sub(r"^\[|\]$", "", o))) for o in ops]
        if expr is None or expr.get("op") != "=" or len(ends) != 2 or None in ends:
            self.add("Relationship", label, MANUAL, "", "Only a single-column equality can be a Power BI relationship.")
            return
        a, b = ends
        if a.table != first:
            a, b = b, a
        unique_a, unique_b = rel["first_unique"], rel["second_unique"]
        if unique_a and not unique_b:
            a, b = b, a
        one = unique_a or unique_b
        self.model.relationships.append(MRelationship(a.table, a.name, b.table, b.name, not one))
        self.add("Relationship", label, AUTO if one else REVIEW,
                 f"{a.table}[{a.name}] -> {b.table}[{b.name}]",
                 "" if one else "Created as many-to-many because the workbook does not say which side is unique. "
                                "Change it to one-to-many if you can.")

    # -- calculations -----------------------------------------------------------------
    def resolver(self, ds):
        def resolve(other, name):
            if other == "Parameters":
                if name not in self.params:
                    raise Unsupported(f"unknown parameter '{name}'")
                target = self.params[name][0]
                return target
            if other == OBJECT_ID:
                return Target("numrec", self.object_tables.get((ds.name, name), self.homes[ds.name]))
            if other and other != ds.name:
                source = self.wb.datasources.get(other)
                return Target("blend", name=f"{source.label if source else other}.{name}")
            return self.resolve_field(ds, name)
        return resolve

    def resolve_field(self, ds, name):
        key = (ds.name, name)
        if key in self.fields:
            target = self.fields[key]
            if isinstance(target, Unsupported):
                raise Unsupported(f"depends on '{ds.columns[name].label}', which needs manual work")
            return target
        col = ds.columns.get(name)
        if col is None:
            if (ds.name, name) in self.object_tables:
                return Target("numrec", self.object_tables[(ds.name, name)])
            raise Unsupported(f"unknown field '{name}'")
        if col.is_numrec:
            return Target("numrec", self.homes[ds.name])
        if key in self.busy:
            raise Unsupported("circular reference")
        self.busy.add(key)
        try:
            self.build_calc(ds, col)
        finally:
            self.busy.discard(key)
        target = self.fields[key]
        if isinstance(target, Unsupported):
            raise Unsupported(f"depends on '{col.label}', which needs manual work")
        return target

    def build_calculations(self, ds):
        # User filters become security roles in build_extras, not columns
        roles = {f.pill.column for f in ds.filters if not f.is_all and f.pill.column in ds.columns
                 and any(u in ds.columns[f.pill.column].formula.upper() for u in USER_FUNCS)}
        for name, col in list(ds.columns.items()):
            if col.physical or col.is_numrec or (ds.name, name) in self.fields or name.startswith(OBJECT_ID):
                continue
            if not col.calc_class or name in roles:
                continue
            self.build_calc(ds, col)

    def build_calc(self, ds, col):
        key = (ds.name, col.name)
        formula = col.formula or f"({col.calc_class})"
        label = col.label if col.caption or not col.name.startswith("Calculation") else "Unnamed calculation"
        fmt = number_format(col.format)
        doc = f"Tableau: {formula}" if col.calc_class != "categorical-bin" else f"Tableau group on {col.calc_attrs.get('column')}"
        fid = f"{ds.label} / {label}"
        override = self.overrides.get(fid, "").strip()
        area = {"bin": "Bin", "categorical-bin": "Group"}.get(col.calc_class, "Calculation")
        try:
            notes, status, tree = [], AUTO, None
            if override:
                measure, table = col.role == "measure", self.homes[ds.name]
                dax, dtype, notes = override, TYPE_OF.get(col.datatype, "any"), ["DAX supplied by the reviewer"]
            elif col.calc_class == "bin":
                dax, dtype, table, status, notes = self.bin_dax(ds, col)
                measure = False
            elif col.calc_class == "categorical-bin":
                dax, dtype, table, status, notes = self.group_dax(ds, col)
                measure = False
            elif col.calc_class == "tableau":
                tr = Translator(self.resolver(ds), self.homes[ds.name])
                res = tr.translate(col.formula)
                tree = Parser(col.formula).parse()
                table = tr.one_table(tree) if not res.is_measure else (
                    sorted(tr.tables(tree)) or [self.homes[ds.name]])[0]
                dax, measure, dtype, status, notes = res.dax, res.is_measure, res.dtype, res.status, res.notes
                if not measure and any(n[0] == "call" and n[1] in USER_FUNCS for n in walk(tree)):
                    raise Unsupported("a user-based formula cannot be a calculated column; use a security role")
                if measure:
                    self.live_params |= {n[2] for n in walk(tree) if n[0] == "field" and n[1] == "Parameters"}
                tree = tree if tree[0] == "lod" and not measure else None
            else:
                raise Unsupported(f"'{col.calc_class}' calculation")
        except Unsupported as exc:
            self.placeholder(ds, col, label, formula, str(exc), area, fid)
            return
        if measure:
            m = self.new_measure(table, label, dax, format=fmt, folder=col.folder, description=doc)
            self.fields[key] = Target("measure", table, m.name, dtype)
            result = f"[{m.name}] = {dax}"
        else:
            c = self.new_column(table, label, datatype=dtype, dax=dax, format=fmt or ("Short Date" if dtype == "date" else ""),
                                folder=col.folder, hidden=col.hidden, description=doc)
            self.fields[key] = Target("column", table, c.name, dtype, tree=tree)
            result = f"{table}[{c.name}] = {dax}"
        self.add(area, label, status, result, self.sentence(notes), formula, fid)

    def placeholder(self, ds, col, label, formula, reason, area, fid):
        doc = f"TO DO: {reason}\nTableau: {formula}"
        table = self.homes[ds.name]
        if col.role == "measure" and area == "Calculation":
            m = self.new_measure(table, label, "BLANK()", description=doc)
            self.fields[(ds.name, col.name)] = Unsupported(reason)
            self.fields[("placeholder", ds.name, col.name)] = Ref(table, m.name, True)
        else:
            c = self.new_column(table, label, dax="BLANK()", datatype="any", description=doc)
            self.fields[(ds.name, col.name)] = Unsupported(reason)
            self.fields[("placeholder", ds.name, col.name)] = Ref(table, c.name, False)
        self.add(area, label, MANUAL, "Blank placeholder", self.sentence([reason]), formula, fid)

    def source_column(self, ds, text):
        target = self.resolve_field(ds, (text or "").strip().strip("[]"))
        if target.kind != "column":
            raise Unsupported("the source field is not a column")
        return target

    def bin_dax(self, ds, col):
        src = self.source_column(ds, col.formula)
        status, notes, size = AUTO, [], col.calc_attrs.get("size", "")
        param = col.calc_attrs.get("size-parameter", "")
        if param:
            name = param.split("].[")[-1].strip("[]")
            if name not in self.params:
                raise Unsupported("the bin size parameter was not found")
            size = self.params[name][0].literal
            status = REVIEW
            notes.append(f"bin size is fixed at {size}; in Power BI a slicer cannot resize a calculated column")
        if not size:
            raise Unsupported("automatic bin size")
        v, peg = dax_col(src.table, src.name), col.calc_attrs.get("peg", "0") or "0"
        base = v if float(peg) == 0 else f"({v} - {peg})"
        tail = "" if float(peg) == 0 else f" + {peg}"
        return (f"IF(ISBLANK({v}), BLANK(), INT(DIVIDE({base}, {size})) * {size}{tail})", "num", src.table, status, notes)

    def group_dax(self, ds, col):
        src = self.source_column(ds, col.calc_attrs.get("column"))
        kind = {"num": "real", "str": "string", "date": "date", "bool": "boolean"}.get(src.dtype, "string")
        v, parts = dax_col(src.table, src.name), []
        for label, values in col.bins:
            keep = [x for x in values if x != "%null%"]
            if len(keep) < len(values):
                parts.append(f"ISBLANK({v}), {self.literal(label, 'string')}")
            if keep:
                parts.append(f"{v} IN {{{', '.join(self.literal(x, kind) for x in keep)}}}, {self.literal(label, 'string')}")
        if not parts:
            raise Unsupported("the group has no members")
        default = col.calc_attrs.get("default")
        other = self.literal(default, "string") if default else (v if src.dtype == "str" else f"CONVERT({v}, STRING)")
        notes = ["Tableau clusters are kept as fixed groups and will not recalculate"] if "cluster" in col.label.lower() else []
        return f"SWITCH(TRUE(), {', '.join(parts)}, {other})", "str", src.table, REVIEW if notes else AUTO, notes

    def build_extras(self, ds):
        for name, levels in ds.hierarchies:
            targets = [self.fields.get((ds.name, lv)) for lv in levels]
            ok = len(targets) > 1 and all(isinstance(t, Target) and t.kind == "column" for t in targets)
            if ok and len({t.table for t in targets}) == 1:
                table = self.table(targets[0].table)
                label = self.unique(name, self.column_names[table.name])
                table.hierarchies.append((label, [t.name for t in targets]))
                self.add("Hierarchy", name, AUTO, f"{table.name}: " + " > ".join(t.name for t in targets))
            else:
                self.add("Hierarchy", name, MANUAL, "", "Power BI hierarchies need all levels in one table.")
        for name in ds.sets:
            self.add("Set", name, MANUAL, "", "Sets are not migrated. Rebuild as a group, a filter or a measure.")
        for f in ds.filters:
            col = ds.columns.get(f.pill.column)
            label = col.label if col else f.pill.column
            if f.is_all:
                continue
            if col is not None and any(u in (col.formula or "").upper() for u in USER_FUNCS):
                try:
                    tr = Translator(self.resolver(ds), self.homes[ds.name])
                    tree = Parser(col.formula).parse()
                    if tr.is_aggregate(tree) or f.exclude or f.members != ["true"]:
                        raise Unsupported("the user filter is not a simple true/false rule")
                    tr.in_measure = False
                    dax, dtype = tr.emit(tree, "row")
                    if dtype != "bool":
                        raise Unsupported("the user filter is not a true/false rule")
                    table = tr.one_table(tree)
                    self.model.roles.append(MRole(self.unique(label, {r.name.lower() for r in self.model.roles}), table, dax))
                    self.add("Row-level security", label, REVIEW, f"Role on {table}: {dax}",
                             "Assign people to the role in the Power BI service and test with 'View as'. "
                             "Power BI returns the sign-in email, which may differ from the Tableau user name.", col.formula)
                    continue
                except Unsupported as exc:
                    self.add("Row-level security", label, MANUAL, "NOT APPLIED", self.sentence([str(exc)]), col.formula)
                    continue
            self.add("Data source filter", label, MANUAL, "NOT APPLIED",
                     "Totals will differ until this filter is added in Power Query.")

    # -- pills ------------------------------------------------------------------------
    def derived(self, target, derivation):
        """Add (once) a calculated column for a date level such as Month or Year-Trunc."""
        key = (target.table, target.name, derivation)
        if key in self.agg_cache:
            return self.agg_cache[key]
        v = dax_col(target.table, target.name)

        def blank(x):
            return f"IF(ISBLANK({v}), BLANK(), {x})"
        sort_by = ""
        if derivation.endswith("-Trunc"):
            part = derivation[:-6].lower()
            fmt = {"year": "yyyy", "month": "mmm yyyy"}.get(part, "Short Date")
            spec = (f"{target.name} ({part} start)", date_trunc(part, v), "date", fmt)
        elif derivation in ("Month", "Weekday"):
            func, fmt = ("MONTH", "mmmm") if derivation == "Month" else ("WEEKDAY", "dddd")
            sort_by = self.new_column(target.table, f"{target.name} ({derivation.lower()} number)",
                                      dax=blank(f"{func}({v})"), datatype="num", hidden=True, format="0").name
            spec = (f"{target.name} ({derivation.lower()})", blank(f'FORMAT({v}, "{fmt}", "en-US")'), "str", "")
        elif derivation in ("Year", "Quarter", "Day", "Week", "Hour", "Minute", "Second"):
            func = "WEEKNUM" if derivation == "Week" else derivation.upper()
            spec = (f"{target.name} ({derivation.lower()})", blank(f"{func}({v})"), "num", "0")
        else:
            raise Unsupported(f"date level '{derivation}'")
        col = self.new_column(target.table, spec[0], dax=spec[1], datatype=spec[2], format=spec[3], sort_by=sort_by)
        self.agg_cache[key] = Ref(target.table, col.name, False, spec[2])
        return self.agg_cache[key]

    def pill(self, p, axis=None):
        """Return (Ref, note) for one Tableau pill."""
        if p.ds == "Parameters":
            if p.column not in self.params:
                raise Unsupported(f"unknown parameter '{p.column}'")
            self.live_params.add(p.column)
            t = self.params[p.column][0]
            return Ref(t.table, t.name, True, t.dtype), ""
        ds = self.wb.datasources.get(p.ds)
        if ds is None:
            raise Unsupported(f"unknown data source for '{p.column}'")
        holder = self.fields.get(("placeholder", ds.name, p.column))
        if holder:
            return holder, f"'{holder.name}' is a blank placeholder until its formula is written"
        target = self.resolve_field(ds, p.column)
        note = ""
        if target.kind == "numrec":
            ref = self.numrec(target.table)
        elif target.kind == "measure":
            ref = Ref(target.table, target.name, True, target.dtype)
        elif p.derivation in AGG_PILLS or p.derivation == "User":
            ref, note = self.aggregate(ds, p, target)
        elif p.derivation == "None":
            return Ref(target.table, target.name, False, target.dtype), ""
        else:
            return self.derived(target, p.derivation), ""
        if p.table_calc and p.table_calc != "Custom":
            ref, note = self.quick_calc(ref, p, axis)
        return ref, note

    def numrec(self, table):
        key = (table, "numrec")
        if key not in self.agg_cache:
            name = "Number of Records" if "number of records" not in self.measure_names else f"Number of Records ({table})"
            m = self.new_measure(table, name, f"COUNTROWS({dax_table(table)})", format="#,##0")
            self.agg_cache[key] = Ref(table, m.name, True, "num")
        return self.agg_cache[key]

    def aggregate(self, ds, p, target):
        func, words = AGG_PILLS.get(p.derivation, AGG_PILLS["Sum"])
        key = (ds.name, p.column, func)
        if key not in self.agg_cache:
            tr = Translator(self.resolver(ds), self.homes[ds.name])
            res = tr.translate(f"{func}([{p.column.replace(']', ']]')}])")
            src = ds.columns[p.column]
            fmt = number_format(src.format) if func not in ("COUNT", "COUNTD") else "#,##0"
            m = self.new_measure(target.table, f"{words} {target.name}", res.dax, format=fmt)
            self.agg_cache[key] = (Ref(target.table, m.name, True, res.dtype), self.sentence(res.notes))
        return self.agg_cache[key]

    def quick_calc(self, base, p, axis):
        m = dax_measure(base.name)
        if p.table_calc == "PctTotal":
            name, fmt = f"% of total {base.name}", "0.0%"
            dax = f"DIVIDE({m}, CALCULATE({m}, ALLSELECTED()))"
            note = "percent of total is calculated over the whole visual"
        elif p.table_calc in ("CumTotal", "Rank"):
            if axis is None or axis.measure:
                raise Unsupported(f"table calculation {p.table_calc} without a single axis field")
            col, fmt = dax_col(axis.table, axis.name), ""
            if p.table_calc == "CumTotal":
                name = f"Running total {base.name} by {axis.name}"
                dax = f"CALCULATE({m}, FILTER(ALLSELECTED({col}), {col} <= MAX({col})))"
            else:
                name, dax = f"Rank {base.name} by {axis.name}", f"RANKX(ALLSELECTED({col}), {m})"
            note = f"{'running total' if p.table_calc == 'CumTotal' else 'rank'} is calculated along {axis.name}"
        else:
            raise Unsupported(f"table calculation '{p.table_calc}'")
        key = ("quick", name, base.table)
        if key not in self.agg_cache:
            made = self.new_measure(base.table, name, dax, format=fmt, description=f"Tableau quick table calculation: {p.table_calc}")
            self.agg_cache[key] = Ref(base.table, made.name, True, "num")
        return self.agg_cache[key], note

    # -- filters -----------------------------------------------------------------------
    @staticmethod
    def pbir_literal(value, ref, integer=False):
        value = value.strip()
        if value in ("%null%", ""):
            return "null"
        raw = value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in '"#' else value
        if ref.dtype == "num":
            number = float(raw)
            return f"{int(number)}L" if number.is_integer() else f"{number!r}D"
        if ref.dtype == "bool":
            return raw.lower()
        if ref.dtype == "date":
            m = re.match(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}:\d{2}))?", raw)
            if not m:
                raise Unsupported(f"date value '{raw}'")
            return f"datetime'{m.group(1)}T{m.group(2) or '00:00:00'}'"
        return "'" + raw.replace("'", "''") + "'"

    def convert_filter(self, f):
        if f.unsupported:
            raise Unsupported(f.unsupported)
        ref, _ = self.pill(f.pill)
        if f.cls == "quantitative":
            out = VFilter(ref)
            out.minimum = self.pbir_literal(f.minimum, ref) if f.minimum else ""
            out.maximum = self.pbir_literal(f.maximum, ref) if f.maximum else ""
            return out
        if ref.measure:
            raise Unsupported("member filter on a measure")
        members = f.members
        names = {"Month": calendar.month_name, "Weekday": ["", "Sunday", "Monday", "Tuesday", "Wednesday",
                                                            "Thursday", "Friday", "Saturday"]}.get(f.pill.derivation)
        if names:
            members = [m if m == "%null%" else f'"{names[int(m)]}"' for m in members]
        return VFilter(ref, [self.pbir_literal(m, ref) for m in members], f.exclude)

    # -- worksheets ----------------------------------------------------------------------
    def sheet_visual(self, ws):
        """Plan the visual for a worksheet once; also records the findings for it."""
        if ws.name in self.sheet_cache:
            return self.sheet_cache[ws.name]
        notes, status = [], AUTO

        def flag(level, note):
            nonlocal status
            status = level if RANK[level] > RANK[status] else status
            if note and note not in notes:
                notes.append(note)
        primary = ws.datasources[0] if ws.datasources else ""

        def refs(pills, axis=None):
            out = []
            for p in pills:
                if p.ds not in (primary, "Parameters"):
                    other = self.wb.datasources.get(p.ds)
                    flag(MANUAL, f"'{p.column}' is blended from '{other.label if other else p.ds}' and was left out; "
                                 "relate the two tables, then add it")
                    continue
                try:
                    ref, note = self.pill(p, axis)
                    if note:
                        flag(MANUAL if "placeholder" in note else REVIEW, note)
                    if ref not in out:
                        out.append(ref)
                except Unsupported as exc:
                    flag(MANUAL, f"field '{p.column}' was left out: {exc}")
            return out

        row_dims = [r for r in refs([p for p in ws.rows if not self.is_measure_pill(p)]) if not r.measure]
        col_dims = [r for r in refs([p for p in ws.cols if not self.is_measure_pill(p)]) if not r.measure]
        dims = col_dims + row_dims
        axis = dims[0] if len(dims) == 1 else None
        rows_m = refs([p for p in ws.rows if self.is_measure_pill(p)], axis)
        cols_m = refs([p for p in ws.cols if self.is_measure_pill(p)], axis)
        enc = {k: refs(v, axis) for k, v in ws.encodings.items()}
        values = refs(ws.measure_values, axis) if ws.uses_measure_values else []
        shelf_pills = [p for p in ws.rows + ws.cols if self.is_measure_pill(p)]
        kind, roles = self.choose_visual(ws, row_dims, col_dims, rows_m, cols_m, enc, values, shelf_pills, flag)
        if ws.has_reference_lines:
            flag(REVIEW, "reference lines are not migrated")
        if ws.has_trend_lines:
            flag(REVIEW, "trend lines are not migrated")

        visual = None
        roles = {k: list(dict.fromkeys(v)) for k, v in roles.items() if v}
        if roles:
            visual = Visual(ws.name, kind, roles, title=ws.name)
            visual.sort = self.sheet_sort(ws, roles, flag)
        else:
            flag(MANUAL, "no field could be placed on a visual")
        # Planned filters keep their pill so a dashboard slicer can take them over
        planned = []
        for f in ws.filters:
            if f.is_action or f.is_all:
                continue
            ds = self.wb.datasources.get(f.pill.ds)
            col = ds.columns.get(f.pill.column) if ds else None
            label = f"{ws.name}: {col.label if col else f.pill.column}"
            try:
                planned.append((f, self.convert_filter(f)))
                self.add("Filter", label, AUTO, "Visual-level filter")
            except (Unsupported, ValueError) as exc:
                self.add("Filter", label, MANUAL, "NOT APPLIED", self.sentence([str(exc)]))
                flag(MANUAL, "a filter was not applied, so totals will differ")
        self.add("Worksheet", ws.name, status, kind if visual else "Not created", self.sentence(notes), f"{ws.mark} mark")
        self.sheet_cache[ws.name] = (visual, planned)
        return visual, planned

    def is_measure_pill(self, p):
        if p.ds == "Parameters" or p.derivation in AGG_PILLS or p.derivation == "User" or p.table_calc:
            return True
        ds = self.wb.datasources.get(p.ds)
        holder = self.fields.get(("placeholder", p.ds, p.column)) if ds else None
        return bool(holder and holder.measure)

    def sheet_sort(self, ws, roles, flag):
        first = next((r for name in ("Category", "Rows", "Values") for r in roles.get(name, [])), None)
        if ws.sort and first:
            try:
                return self.pill(ws.sort[1])[0], ws.sort[2]
            except Unsupported as exc:
                flag(REVIEW, f"the sort order was not migrated: {exc}")
        return (first, "Ascending") if first and not first.measure else None

    def choose_visual(self, ws, row_dims, col_dims, rows_m, cols_m, enc, values, shelf_pills, flag):
        dims, shelf = col_dims + row_dims, rows_m + cols_m
        color = enc.get("color", [])
        color_dims, color_m = [r for r in color if not r.measure], [r for r in color if r.measure]
        size_m = [r for r in enc.get("size", []) if r.measure]
        wedge = [r for r in enc.get("wedge-size", []) if r.measure]
        detail = [r for r in enc.get("lod", []) + enc.get("text", []) + enc.get("shape", []) if not r.measure]
        text_m = [r for r in enc.get("text", []) if r.measure]
        mark = ws.mark
        if mark == "Automatic" and ws.axis_marks:
            mark = next(iter(ws.axis_marks.values()))

        if ws.generated_geo:
            geo = {c.name for t in self.model.tables for c in t.columns if c.category in GEO.values()}
            where = [r for r in detail + color_dims if r.name in geo] or detail or color_dims
            if mark in ("Polygon", "Multipolygon") or (mark == "Automatic" and not size_m):
                flag(REVIEW, "the filled map becomes a bubble map; switch on the filled layer in Azure Maps if needed")
            flag(REVIEW, "Power BI finds locations by name, so check that every place is plotted correctly")
            return "azureMap", {"Category": where, "Series": [r for r in color_dims if r not in where],
                                "Size": (size_m or text_m or color_m)[:1]}
        if mark == "Pie":
            return "pieChart", {"Category": color_dims or dims or detail, "Y": (wedge or size_m or text_m)[:1]}
        if values:
            if row_dims and col_dims:
                return "pivotTable", {"Rows": row_dims, "Columns": col_dims, "Values": values}
            if mark not in ("Text", "Automatic") and dims:
                flag(REVIEW, "Measure Values chart: check the axis and legend")
                return ("barChart" if row_dims else "lineChart" if mark == "Line" else "clusteredColumnChart"), {
                    "Category": dims, "Y": values}
            return ("tableEx", {"Values": dims + values}) if dims else ("multiRowCard", {"Values": values})
        if not shelf:
            extra = list(dict.fromkeys(text_m + size_m + color_m))
            if not dims and (size_m or (mark == "Square" and color_m)) and (color_dims or detail):
                return "treemap", {"Group": color_dims or detail, "Values": (size_m or color_m)[:1]}
            if mark in ("Circle", "Shape", "Square") and (color_m or size_m):
                flag(REVIEW, "colour and size by value are shown as numbers; add conditional formatting")
            elif mark in ("GanttBar", "Polygon", "Density", "Line", "Area"):
                flag(MANUAL, f"{mark} marks have no equivalent here, so the data is shown as a table")
            if row_dims and col_dims and extra:
                return "pivotTable", {"Rows": row_dims, "Columns": col_dims, "Values": extra}
            if not dims and not color_dims and not detail:
                return "card", {"Values": extra[:1]} if len(extra) == 1 else {"Values": extra}
            return "tableEx", {"Values": dims + [r for r in color_dims + detail if r not in dims] + extra}

        if rows_m and cols_m:
            if len(rows_m) > 1 or len(cols_m) > 1:
                flag(REVIEW, "only the first X and Y measures were used")
            return "scatterChart", {"Category": detail + dims, "X": cols_m[:1], "Y": rows_m[:1],
                                    "Size": size_m[:1], "Series": color_dims[:1]}
        series = [r for r in color_dims if r not in dims]
        if len(series) > 1:
            flag(REVIEW, "only the first colour field is used as the legend")
        if color_m and any(r not in shelf for r in color_m):
            flag(REVIEW, "colour by value is not migrated; add conditional formatting")
        horizontal = bool(cols_m)
        is_date = any(r.dtype == "date" for r in dims)
        if mark == "Automatic":
            mark = "Line" if is_date and not horizontal else "Bar"
        if not dims:
            dims = [r for r in detail if r not in series]
            if not dims and not series:
                if len(shelf) == 1:
                    flag(REVIEW, "a single bar without categories is shown as a card")
                return "card" if len(shelf) == 1 else "multiRowCard", {"Values": shelf}
        if len(dims) > 1:
            flag(REVIEW, "nested headers become a multi-level axis")
        marks = {}
        for p in shelf_pills:
            try:
                marks[self.pill(p, dims[0] if len(dims) == 1 else None)[0]] = ws.axis_marks.get((p.ds, p.column, p.derivation), mark)
            except Unsupported:
                pass
        if len(shelf) > 1 and not horizontal:
            lines = [r for r in shelf if marks.get(r) in ("Line", "Area", "Circle")]
            bars = [r for r in shelf if r not in lines]
            if lines and bars:
                flag(REVIEW, "combined chart: the second group uses its own axis, so check the scales")
                return "lineClusteredColumnComboChart", {"Category": dims, "Y": bars, "Y2": lines, "Series": series[:1]}
            flag(REVIEW, "measures that had separate panes or axes now share one axis")
            if series:
                flag(REVIEW, "the legend field was dropped because the chart has several measures")
                series = []
        if mark == "Line":
            kind = "lineChart"
        elif mark == "Area":
            kind = "stackedAreaChart"
        else:
            if mark not in ("Bar", "Automatic"):
                flag(REVIEW, f"{mark} marks are shown as bars")
            kind = ("clusteredBarChart" if len(shelf) > 1 else "barChart") if horizontal else (
                "clusteredColumnChart" if len(shelf) > 1 else "columnChart")
        return kind, {"Category": dims, "Y": shelf, "Series": series[:1]}

    # -- dashboards -----------------------------------------------------------------------
    def build_pages(self):
        sheets, placed = {w.name: w for w in self.wb.worksheets}, set()
        for d in self.wb.dashboards:
            if d.is_story:
                self.add("Story", d.name, MANUAL, "Not created", "Rebuild story points as bookmarks or extra pages.")
                continue
            page = Page(d.name, d.width, d.height)
            slicer_keys, notes = {}, []
            for z in d.zones:
                if z.kind == "filter":
                    for p in find_pills(z.param, {}):
                        slicer_keys[(p.ds, p.column)] = z
            selections = {}
            for z in d.zones:
                if z.kind == "sheet" and z.name in sheets:
                    placed.add(z.name)
                    visual, planned = self.sheet_visual(sheets[z.name])
                    if visual is None:
                        notes.append(f"'{z.name}' has no visual")
                        continue
                    keep = []
                    for f, vf in planned:
                        if (f.pill.ds, f.pill.column) in slicer_keys:
                            selections[(f.pill.ds, f.pill.column)] = vf
                        else:
                            keep.append(vf)
                    page.visuals.append(Visual(visual.name, visual.type, visual.roles, keep, visual.sort,
                                               visual.title, box=(z.x, z.y, z.w, z.h)))
            for z in d.zones:
                self.other_zone(d, z, page, selections, notes)
            self.pages.append(page)
            self.add("Dashboard", d.name, REVIEW if notes else AUTO,
                     f"Page with {len(page.visuals)} visuals", self.sentence(notes))
        for ws in self.wb.worksheets:
            if ws.name in placed:
                continue
            visual, planned = self.sheet_visual(ws)
            if visual:
                visual.filters, visual.box = [vf for _, vf in planned], (0.02, 0.03, 0.96, 0.94)
                self.pages.append(Page(ws.name, visuals=[visual]))
        if not self.pages:
            self.pages.append(Page("Page 1"))

    def other_zone(self, d, z, page, selections, notes):
        box = (z.x, z.y, z.w, z.h)
        if z.kind in ("title", "text"):
            text = z.text or (d.name if z.kind == "title" else "")
            if text:
                page.visuals.append(Visual(f"text {len(page.visuals)}", "textbox", text=text, box=box))
        elif z.kind == "filter":
            for p in find_pills(z.param, {}):
                try:
                    ref, _ = self.pill(p)
                    if ref.measure:
                        raise Unsupported("a slicer cannot use a measure")
                    key = (p.ds, p.column)
                    page.visuals.append(Visual(f"slicer {ref.name}", "slicer", {"Values": [ref]}, title=ref.name,
                                               selection=selections.get(key), box=box))
                    self.add("Filter control", f"{d.name}: {ref.name}", REVIEW, "Slicer",
                             "A slicer filters every visual on the page. Use Edit interactions to limit it.")
                except Unsupported as exc:
                    self.add("Filter control", f"{d.name}: {p.column}", MANUAL, "Not created", self.sentence([str(exc)]))
        elif z.kind == "paramctrl":
            for p in find_pills(z.param, {}):
                if p.column not in self.params:
                    continue
                target, column = self.params[p.column]
                label = self.wb.parameters[p.column].caption
                if p.column not in self.live_params:
                    self.add("Parameter control", f"{d.name}: {label}", MANUAL, "Not created",
                             "No measure uses this parameter, so a slicer would do nothing.")
                    continue
                page.visuals.append(Visual(f"slicer {label}", "slicer", {"Values": [Ref(target.table, column, False, target.dtype)]},
                                           title=label, box=box))
                self.add("Parameter control", f"{d.name}: {label}", AUTO, "Slicer")
        elif z.kind in ("bitmap", "web", "dashboard-object", "extension", "add-in"):
            notes.append(f"{'image' if z.kind == 'bitmap' else z.kind} object was not migrated")

    def build_actions(self):
        for a in self.wb.actions:
            if "filter" in a.kind:
                self.add("Action", a.caption, REVIEW, "Built-in cross-filtering",
                         "Clicking a visual filters the others on the same page. Links to other dashboards need drill-through.",
                         a.source)
            elif "highlight" in a.kind or "brush" in a.kind:
                self.add("Action", a.caption, AUTO, "Built-in cross-highlighting", "", a.source)
            else:
                self.add("Action", a.caption, MANUAL, "Not created", "URL, parameter and set actions must be rebuilt.", a.source)


def convert(workbook, overrides=None, data_folder=""):
    return Converter(workbook, overrides, data_folder).run()
