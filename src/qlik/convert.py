"""Layer 1 and planning for layer 2: Qlik Sense app -> Power BI plan.

Produces the same Plan as the Tableau converter, so TMDL, PBIR, packaging and
validation are shared. Every Qlik item gets a Finding, so nothing is dropped silently.
"""
import re
from src.migrator.convert import (Finding, Model, MColumn, MMeasure, MRelationship, MRole, MTable, Page, Plan,
                                  Ref, Visual)
from src.migrator.dax import dax_str, dax_table
from src.migrator.dax import AUTO, MANUAL, REVIEW, Unsupported, dax_col
from .expr import (DaxTranslator, Parser, Target, expand, fields_in, qlik_format, strip_comments, walk)
from .reader import text_of, title
from .script import M_TYPE, SYSTEM_VARS, QTable, ScriptResult, read_script

RANK = {AUTO: 0, REVIEW: 1, MANUAL: 2}
TMDL_KIND = {"num": "real", "int": "integer", "str": "string", "date": "date", "datetime": "datetime",
             "bool": "boolean", "any": "string"}
NUMERIC_AGGS = {"sum", "avg", "median", "stdev", "fractile", "rangesum", "rangeavg", "rangemax", "rangemin"}
DATE_FUNCS = {"year", "month", "day", "week", "weekday", "monthstart", "yearstart", "monthend", "yearend",
              "monthname", "addmonths", "addyears", "quarterstart", "weekstart"}
PLACEHOLDER_TYPES = {"map": "map", "histogram": "histogram", "boxplot": "box plot", "distributionplot": "distribution plot",
                     "waterfallchart": "waterfall chart", "mekkochart": "Mekko chart", "container": "container",
                     "sn-tabbed-container": "tabbed container", "action-button": "button", "sn-action-button": "button",
                     "auto-chart": "chart suggestion", "bulletchart": "bullet chart", "sn-org-chart": "org chart",
                     "sn-sankey": "Sankey chart", "funnel": "funnel"}


def worst(*statuses):
    return max(statuses, key=lambda s: RANK[s])


def sentence(notes):
    return " ".join(n if n.endswith(".") else n + "." for n in dict.fromkeys(n for n in notes if n))


class QlikConverter:
    def __init__(self, app, overrides=None, data_folder=""):
        self.app, self.overrides = app, overrides or {}
        self.model = Model(folder_override=data_folder.strip())
        self.findings, self.pages = [], []
        self.table_names, self.measure_names = set(), set()
        self.column_names = {}
        self.fields = {}              # Qlik field -> [(model table, column)]
        self.kinds = {}               # (table, column) -> kind
        self.unique = set()           # (table, column) known unique
        self.master_measures = {}     # library id -> Ref (or Unsupported)
        self.measure_labels = {}      # label -> measure name
        self.master_dims = {}         # library id -> [Ref] (or Unsupported)
        self.chart_measures = {}      # dax -> Ref
        self.variables = {}
        self.home = None
        self.security_tables = set()

    # -- helpers --------------------------------------------------------------------------
    def add(self, *args, **kw):
        self.findings.append(Finding(*args, **kw))

    @staticmethod
    def unique_name(name, used):
        name = re.sub(r"[\r\n\t]+", " ", name).strip() or "Item"
        out, i = name, 2
        while out.lower() in used:
            out, i = f"{name} {i}", i + 1
        used.add(out.lower())
        return out

    def table(self, name):
        return next(t for t in self.model.tables if t.name == name)

    def new_table(self, name, **kw):
        name = self.unique_name(name, self.table_names)
        self.column_names[name] = set()
        t = MTable(name, **kw)
        self.model.tables.append(t)
        return t

    def new_column(self, table, name, **kw):
        taken = self.column_names[table] | {m.name.lower() for m in self.table(table).measures}
        col = MColumn(self.unique_name(name, taken), **kw)
        self.column_names[table].add(col.name.lower())
        self.table(table).columns.append(col)
        return col

    def new_measure(self, table, name, dax, **kw):
        if name.lower() in self.column_names[table]:
            name = f"{name} (measure)"
        m = MMeasure(self.unique_name(name, self.measure_names), dax, **kw)
        self.table(table).measures.append(m)
        return m

    def resolver(self, notes):
        def resolve(name):
            hits = self.fields.get(name) or next((v for k, v in self.fields.items() if k.lower() == name.lower()), None)
            if hits:
                if len(hits) > 1:
                    unique = [h for h in hits if h in self.unique]
                    pick = (unique or hits)[0]
                    notes.append(f"'{name}' is a key field in several tables; '{pick[0]}' was used")
                else:
                    pick = hits[0]
                return Target("column", pick[0], pick[1], self.kinds.get(pick, "any"))
            if name in self.measure_labels:
                table, mname = self.measure_labels[name]
                return Target("measure", table, mname, "num")
            raise Unsupported(f"field '{name}' is not in the data model")
        return resolve

    def dax(self, text, row=False):
        """Translate one Qlik expression. Returns Result; raises Unsupported."""
        notes = []
        expanded = expand(text, self.variables)
        tr = DaxTranslator(self.resolver(notes))
        res = tr.translate(expanded, row=row)
        for n in notes:
            if n not in res.notes:
                res.notes.append(n)
                res.status = worst(res.status, REVIEW)
        return res

    # -- run ------------------------------------------------------------------------------
    def run(self):
        script = read_script(self.app) if self.app.script.strip() else ScriptResult()
        self.variables = {**{k: v for k, v in script.variables.items()},
                          **{v["name"]: v["definition"] for v in self.app.variables}}
        for note in self.app.notes:
            self.add("Input", "What was read", REVIEW, "", note)
        for f in script.findings:
            self.add(*f)
        self.build_tables(script)
        self.build_security(script)
        self.build_relationships()
        self.build_master_dimensions()
        self.build_master_measures()
        self.build_variables(script)
        self.build_sheets()
        self.build_other_objects()
        if self.app.sheets:
            self.add("Formatting", "Colours, fonts and themes", MANUAL, "Default Power BI theme",
                     "Colours by expression, custom themes, number formatting by expression and extensions are not migrated.")
        if not self.pages:
            self.pages.append(Page("Page 1"))
        return Plan(self.app.name, self.model, self.pages, self.findings, self.app, source_tool="Qlik Sense",
                    extra_files=dict(script.converted))

    # -- expressions used anywhere (to learn field types and fill LOAD * tables) -----------
    def all_expressions(self):
        out = [m.get("qMeasure", {}).get("qDef", "") for m in self.app.measures]
        for d in self.app.dimensions:
            out += d.get("qDim", {}).get("qFieldDefs", [])
        for obj in self.app.objects:
            for kid in obj["children"] + [{"props": obj["props"]}]:
                props = kid["props"]
                out += hypercube_expressions(props)
                for g in kid.get("children", []):
                    out += hypercube_expressions(g)
        return [e for e in out if isinstance(e, str) and e.strip()]

    def usage(self):
        refs, numeric, dates = [], set(), set()
        for text in self.all_expressions():
            body = text.strip()
            try:
                body = expand(strip_comments(body.lstrip("=")), self.variables)
                tree = Parser(body).parse()
            except Unsupported:
                continue
            refs += fields_in(tree)
            for n in walk(tree):
                if n[0] == "call":
                    for a in n[2]:
                        names = [x[1] for x in walk(a) if x[0] == "field"]
                        if n[1] in NUMERIC_AGGS and (a[0] in ("field", "op")):
                            numeric.update(x for x in names if a[0] == "field" or self.arith(a))
                        if n[1] in DATE_FUNCS and a[0] == "field":
                            dates.add(a[1])
                if n[0] == "op" and n[1] in "+-*/":
                    numeric.update(x[1] for x in (n[2], n[3]) if x[0] == "field")
        return list(dict.fromkeys(refs)), numeric, dates

    @staticmethod
    def arith(node):
        return node[0] == "op" and node[1] in "+-*/"

    # -- tables ----------------------------------------------------------------------------
    def build_tables(self, script):
        refs, numeric, dates = self.usage()
        live = script.live()
        self.model.folders = dict(script.folders)
        known = {c for t in live for c in t.columns} | {
            title(m) for m in self.app.measures}
        missing = [r for r in refs if r not in known and not r.startswith("$")]
        open_tables = [t for t in live if t.open]
        if not live and missing:
            t = QTable("Data", open=True, empty=True, origin="Charts")
            t.review("There is no load script, so this table only lists the fields the charts use. Connect it to the data in Power Query.",
                     MANUAL)
            live, open_tables = [t], [t]
            self.add("Table", "Data", MANUAL, "Empty table", sentence(t.notes))
        if missing and len(open_tables) == 1:
            t = open_tables[0]
            t.columns += [m for m in missing if m not in t.columns]
            t.raw |= set(missing)
            t.review(f"The script uses LOAD * or SELECT *, so these fields were taken from the charts: {', '.join(missing[:15])}"
                     f"{'...' if len(missing) > 15 else ''}.")
        elif missing and len(open_tables) > 1:
            names = ", ".join(t.name for t in open_tables)
            self.add("Data model", "Fields used by charts", MANUAL, "Not found",
                     f"These fields are not listed in the script and several tables use LOAD * ({names}): "
                     f"{', '.join(missing[:20])}. Add them to the right table in Power Query.")

        # Decide each field's type once, so the same key has the same type in every table
        hints = {}
        for t in script.tables:
            for c, k in t.hints.items():
                if k in ("num", "date") and hints.get(c) != "str":
                    hints[c] = k
        decided = {}
        for t in live:
            for c in t.columns:
                kind = t.kinds.get(c)
                if c in t.raw and kind in (None, "str", "any"):
                    kind = kind if kind in ("num", "date") else (
                        "num" if c in numeric or hints.get(c) == "num" else
                        "date" if c in dates or hints.get(c) == "date" or re.search(r"date", c, re.I) else kind or "str")
                decided.setdefault(c, set()).add(kind or "str")
        final = {c: (ks.pop() if len(ks) == 1 else "str") for c, ks in decided.items()}
        self.slot_text = {}
        for token, (hints, prev, columns, sniffed) in script.slots.items():
            pairs = []
            for c in columns:
                kind = hints.get(c)
                if kind != "str":
                    names = [c, *sorted(script.renamed.get(c, ()))]
                    kind = next((final[n] for n in names if n in final and final[n] != "str"), None) or kind or \
                        sniffed.get(c) or "str"
                pairs.append(f"{{{m_q(c)}, {M_TYPE.get(kind, 'type text')}}}")
            self.slot_text[token] = f"Table.TransformColumnTypes({prev}, {{{', '.join(pairs)}}}, {m_q(script.culture)})"

        calendars = [t for t in live if t.generated]
        for t in live:
            if t.generated:
                continue
            self.data_table(t, final, script.culture)
        for t in calendars:
            self.calendar_table(t)
        for t in script.tables:
            if t.dropped and not t.mapping:
                self.add("Table", t.name, AUTO, "Not loaded", "The script drops this table after using it.", t.source)
        self.home = max((t for t in self.model.tables if not t.calculated), key=lambda t: len(t.columns), default=None)
        if self.home is None and self.model.tables:
            self.home = self.model.tables[0]
        if self.home is None:
            self.home = self.new_table("Measures", calculated=True, source="{ BLANK() }")
            self.new_column(self.home.name, "Value", datatype="string", hidden=True)

    def data_table(self, t, final, culture, security=False):
        mt = self.new_table(t.name)
        notes = list(t.notes)
        kinds = {c: (t.kinds.get(c) if c not in t.raw else final.get(c, "str")) or final.get(c, "str") for c in t.columns}
        if security:
            kinds = {c: "str" for c in t.columns}
            self.security_tables.add(mt.name)
        if t.empty or not t.steps:
            cols = ", ".join(f"#\"{c.replace(chr(34), chr(34) * 2)}\" = {M_TYPE.get(kinds[c], 'type text').replace('type ', '').replace('Int64.Type', 'Int64.Type')}"
                             for c in t.columns)
            mt.source = f"let\n    Source = #table(type table [{cols}], {{}})\nin\n    Source"
        else:
            if t.open:
                t.add("Kept columns", f"Table.SelectColumns({t.last}, {{{', '.join(m_q(c) for c in t.columns)}}}, MissingField.UseNull)")
            typed = [c for c in t.columns if c in t.raw]
            if typed:
                pairs = ", ".join(f"{{{m_q(c)}, {M_TYPE.get(kinds[c], 'type text')}}}" for c in typed)
                t.add("Changed types", f"Table.TransformColumnTypes({t.last}, {{{pairs}}}, {m_q(culture)})")
                if any(kinds[c] == "date" for c in typed):
                    notes.append(f"Dates are read with the {culture} format (from SET DateFormat); check them after refresh")
            mt.source = t.text()
            for token, text in self.slot_text.items():
                mt.source = mt.source.replace(token, text)
        for c in t.columns:
            kind = kinds[c]
            col = self.new_column(mt.name, c, datatype=TMDL_KIND.get(kind, "string"),
                                  format="Short Date" if kind == "date" else "", hidden=security)
            if security:
                continue
            self.fields.setdefault(c, []).append((mt.name, col.name))
            self.kinds[(mt.name, col.name)] = kind if kind in ("num", "str", "date", "datetime", "bool") else "str"
            if c in t.unique:
                self.unique.add((mt.name, col.name))
        if security:
            mt.description = "Qlik Section Access table, used by the row-level security roles. Keep it hidden."
            return mt
        if not t.columns:
            notes.append("No columns are known for this table")
        status = t.status if t.columns else MANUAL
        mt.description = f"Qlik table {t.name}"
        self.add("Table", t.name, status, f"Power Query table with {len(t.columns)} columns", sentence(notes), t.source)

    def calendar_table(self, t):
        others = {c: hits for c, hits in self.fields.items()}
        key = next((c for c in t.columns if c in others), None)
        if key is None:
            mt = self.new_table(t.name)
            cols = ", ".join(f"#{m_q(c)} = text" for c in t.columns)
            mt.source = f"let\n    Source = #table(type table [{cols}], {{}})\nin\n    Source"
            for c in t.columns:
                col = self.new_column(mt.name, c, datatype="string")
                self.fields.setdefault(c, []).append((mt.name, col.name))
            self.add("Table", t.name, MANUAL, "Empty table",
                     "This table is generated in the script (AUTOGENERATE). Rebuild it in Power Query or DAX.", t.source)
            return
        base_table, base_col = others[key][0]
        mt = self.new_table(t.name, calculated=True, source_columns=True)
        mt.source = (f"SELECTCOLUMNS(CALENDAR(MIN({dax_col(base_table, base_col)}), MAX({dax_col(base_table, base_col)})), "
                     f"\"{key}\", [Date])")
        mt.description = f"Qlik calendar {t.name}, rebuilt with CALENDAR()"
        kcol = self.new_column(mt.name, key, datatype="date", format="Short Date")
        self.fields.setdefault(key, []).append((mt.name, kcol.name))
        self.kinds[(mt.name, kcol.name)] = "date"
        self.unique.add((mt.name, kcol.name))
        source_expr = t.exprs.get(key, "").strip()
        base = source_expr.strip("[]\"") if re.fullmatch(r"\[[^\]]+\]|\"[^\"]+\"|[\w.$%#@]+", source_expr) else None
        notes, dropped = [], []

        def resolve(name):
            if name in (key, base):
                return Target("column", mt.name, kcol.name, "date")
            raise Unsupported(f"field '{name}'")
        for c in t.columns:
            if c == key:
                continue
            try:
                tr = DaxTranslator(resolve)
                res = tr.translate(expand(t.exprs.get(c, c), self.variables), row=True)
            except Unsupported as exc:
                dropped.append(f"{c} ({exc})")
                continue
            kind = guess_dax_kind(res.dax)
            col = self.new_column(mt.name, c, dax=res.dax, datatype=kind)
            self.fields.setdefault(c, []).append((mt.name, col.name))
            self.kinds[(mt.name, col.name)] = kind
            notes += res.notes
        if dropped:
            notes.append(f"Columns not rebuilt: {', '.join(dropped)}")
        notes.append(f"The calendar runs from the first to the last {key} in {base_table}")
        self.add("Table", t.name, MANUAL if dropped and len(dropped) >= len(t.columns) - 1 else REVIEW,
                 "Calculated calendar table", sentence(notes), t.source)

    # -- section access -> row-level security ------------------------------------------------------
    USER_FIELDS = ("USERID", "USER.EMAIL", "EMAIL", "NTNAME", "USER")
    NOT_REDUCTION = {"ACCESS", "USERID", "USER.EMAIL", "EMAIL", "NTNAME", "USER", "PASSWORD", "SERIAL", "NTDOMAINSID",
                     "NTSID", "GROUP", "OMIT"}

    def build_security(self, script):
        tables = script.security()
        if not script.section_access:
            return
        if not tables:
            self.add("Security", "Section access", MANUAL, "Not created",
                     "The Section Access part of the script could not be read. Rebuild the access rules as Power BI roles.",
                     script.section_access)
            return
        source = tables[0]
        for extra in tables[1:]:
            self.add("Security", f"Section access table {extra.name}", MANUAL, "Not used",
                     "Only the first Section Access table is used. Combine them into one table in the script or in Power Query.",
                     extra.source)
        final = {c: "str" for c in source.columns}
        st = self.data_table(source, final, script.culture, security=True)
        cols = {c.upper(): c for c in source.columns}
        user = next((cols[u] for u in self.USER_FIELDS if u in cols), None)
        group = cols.get("GROUP")
        notes, extra_notes = [], []
        reductions = []
        for upper, col in cols.items():
            if upper in self.NOT_REDUCTION:
                continue
            target = self.security_target(col)
            if target is None:
                notes.append(f"'{col}' has no matching field in the data model, so it does not filter anything")
                continue
            reductions.append((col, target))
            if target[1] != col:
                notes.append(f"'{col}' was matched to the field '{target[1]}' without regard to case")
        if "OMIT" in cols:
            extra_notes.append("OMIT (hiding fields) was not migrated; use object-level security in Tabular Editor")
        if not reductions:
            self.add("Security", "Section access", MANUAL, f"Hidden table '{st.name}' only",
                     sentence(notes + ["No field reduces the data, so no role was created"]), script.section_access)
            return
        by_table = {}
        for col, (table, column, kind) in reductions:
            by_table.setdefault(table, []).append((col, column, kind))
        sa = st.name
        if user:
            me = (f"LOWER({dax_col(sa, user)}) = LOWER(USERPRINCIPALNAME()) || {dax_col(sa, user)} = \"*\"")
            perms = []
            for table, items in by_table.items():
                lines = [f"VAR __rows = FILTER({dax_table(sa)}, {me})"]
                checks = []
                for n, (col, column, kind) in enumerate(items, 1):
                    sc = dax_col(sa, col)
                    value = f"VALUE({sc})" if kind == "num" else sc
                    lines.append(f"VAR __all{n} = CONTAINS(__rows, {sc}, \"*\")")
                    lines.append(f"VAR __values{n} = SELECTCOLUMNS(FILTER(__rows, {sc} <> \"*\" && {sc} <> \"\"), \"v\", {value})")
                    checks.append(f"(__all{n} || {dax_col(table, column)} IN __values{n})")
                perms.append((table, "\n".join(lines) + "\nRETURN\n    " + " && ".join(checks)))
            role = MRole("Section access", sa, me, perms,
                         description="Generated from Qlik Section Access. Each person sees the values listed for their sign-in.")
            self.model.roles.append(role)
            ids = [str(r.get(user, "")) for r in (source.rows or [])]
            if any("\\" in i for i in ids) or user.upper() == "NTNAME":
                notes.append("User IDs look like DOMAIN\\name; Power BI matches the sign-in email (UPN), so change them to emails")
            if len(items) > 1 or len(by_table) > 1:
                notes.append("Each field is filtered on its own; Qlik matched the values of one row together")
            notes.append("'*' gives every value in Power BI, while Qlik gives every value listed in the Section Access table")
            notes.append("Add people to the role in the Power BI service, and test it with View as role")
            self.add("Security", "Section access", REVIEW,
                     f"Role 'Section access' filters {', '.join(by_table)} through the hidden table '{sa}'",
                     sentence(notes + extra_notes), script.section_access)
        if group:
            self.group_roles(source, group, reductions, extra_notes)
        elif not user:
            self.add("Security", "Section access", MANUAL, f"Hidden table '{sa}' only",
                     sentence(notes + ["No USERID or GROUP column was found"]), script.section_access)

    def group_roles(self, source, group, reductions, notes):
        if not source.rows:
            self.add("Security", "Section access groups", MANUAL, "Not created",
                     "GROUP rows are not inline, so the groups are not known here. Create one role per group and add the "
                     "Azure AD group to it.")
            return
        groups = {}
        for row in source.rows:
            g = str(row.get(group, "")).strip()
            if g:
                groups.setdefault(g, []).append(row)
        for g, rows in groups.items():
            perms = []
            for col, (table, column, kind) in reductions:
                values = [str(r.get(col, "")).strip() for r in rows]
                if "*" in values or not any(values):
                    continue
                lits = [v if kind == "num" and re.fullmatch(r"-?\d+(\.\d+)?", v) else dax_str(v) for v in dict.fromkeys(values) if v]
                perms.append((table, f"{dax_col(table, column)} IN {{{', '.join(lits)}}}"))
            if not perms:
                perms = [(reductions[0][1][0], "TRUE()")]
            self.model.roles.append(MRole(f"Group {g}", perms[0][0], perms[0][1], perms[1:],
                                          description=f"Generated from Qlik Section Access rows for group {g}."))
            self.add("Security", f"Group {g}", REVIEW, f"Role 'Group {g}'",
                     sentence(notes + ["Add the matching Azure AD group as a member of this role in the Power BI service"]))

    def security_target(self, name):
        """The data field a Section Access column reduces, matched without regard to case."""
        hits = self.fields.get(name) or next((v for k, v in self.fields.items() if k.lower() == name.lower()), None)
        if not hits:
            return None
        pick = next((h for h in hits if h in self.unique), hits[0])
        return pick[0], pick[1], self.kinds.get(pick, "str")

    # -- relationships ---------------------------------------------------------------------------
    def build_relationships(self):
        tables = [t for t in self.model.tables if not (t.calculated and not t.source_columns)
                  and t.name not in self.security_tables]
        parent = {t.name: t.name for t in tables}

        def root(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        cols = {t.name: {c.name for c in t.columns if not c.dax or t.source_columns} for t in tables}
        for i, a in enumerate(tables):
            for b in tables[i + 1:]:
                common = sorted(cols[a.name] & cols[b.name])
                if not common:
                    continue
                label = f"{a.name} – {b.name}"
                if len(common) > 1:
                    self.add("Relationship", label, MANUAL, "Not created",
                             f"Qlik links these tables through a synthetic key on {', '.join(common)}. Create one combined key "
                             "column in both tables in Power Query and relate them on it.")
                    continue
                c = common[0]
                if root(a.name) == root(b.name):
                    self.add("Relationship", label, MANUAL, "Not created",
                             f"Linking on '{c}' would make a loop. Qlik would leave one link loosely coupled. "
                             "Rename the field in one table, or create the relationship as inactive.")
                    continue
                parent[root(a.name)] = root(b.name)
                ua, ub = (a.name, c) in self.unique, (b.name, c) in self.unique
                guessed = False
                if not (ua or ub):
                    na, nb = named_after(a.name, c), named_after(b.name, c)
                    if na != nb:
                        ua, ub, guessed = na, nb, True
                if ub or not ua:
                    many, one = a, b
                else:
                    many, one = b, a
                to_many = not (ua or ub)
                self.model.relationships.append(MRelationship(many.name, c, one.name, c, to_many))
                if to_many:
                    self.add("Relationship", label, REVIEW, f"Many-to-many on {c}, filtering both ways",
                             f"It is not known which table has one row per {c}. If one does, change the relationship to "
                             "one-to-many in Power BI for better performance.")
                elif guessed:
                    self.add("Relationship", label, REVIEW, f"{many.name}[{c}] many-to-one {one.name}[{c}]",
                             f"'{one.name}' is assumed to have one row per {c} because of its name. If refresh reports "
                             "duplicate values, change the relationship to many-to-many.")
                else:
                    self.add("Relationship", label, AUTO, f"{many.name}[{c}] many-to-one {one.name}[{c}]",
                             "Qlik selections filter both ways; Power BI filters from the one side by default.")

    # -- master items ----------------------------------------------------------------------------
    def ref_for(self, name):
        hits = self.fields.get(name)
        if not hits:
            raise Unsupported(f"field '{name}' is not in the data model")
        pick = next((h for h in hits if h in self.unique), hits[0])
        return Ref(pick[0], pick[1], False, self.kinds.get(pick, "any"))

    def calc_dimension(self, label, expr, key):
        override = self.overrides.get(key, "").strip()
        if override:
            table = self.home.name
            dax, status, notes = override, AUTO, ["DAX supplied by the reviewer"]
        else:
            res = self.dax(expr, row=True)
            if len(res.tables) != 1:
                raise Unsupported("a calculated dimension must use fields from exactly one table")
            table, dax, status, notes = next(iter(res.tables)), res.dax, worst(res.status, REVIEW), res.notes
            notes = notes + ["Qlik calculated dimension became a calculated column"]
        col = self.new_column(table, label, dax=dax, datatype="any", description=f"Qlik: {expr}")
        self.kinds[(table, col.name)] = "str"
        return Ref(table, col.name, False, "str"), status, notes, f"{table}[{col.name}] = {dax}"

    def build_master_dimensions(self):
        for d in self.app.dimensions:
            name = title(d)
            qid = d.get("qInfo", {}).get("qId", name)
            dim = d.get("qDim", {})
            defs = [x for x in dim.get("qFieldDefs", []) if isinstance(x, str) and x.strip()]
            grouping = dim.get("qGrouping", "N")
            key = f"Master dimension / {name}"
            try:
                if not defs:
                    raise Unsupported("the dimension has no field")
                if grouping == "N" or len(defs) == 1:
                    expr = defs[0].strip()
                    if expr.startswith("=") or self.overrides.get(key):
                        ref, status, notes, result = self.calc_dimension(name, expr, key)
                        self.master_dims[qid] = [ref]
                        self.add("Master dimension", name, status, result, sentence(notes), expr, key)
                        continue
                    ref = self.ref_for(expr.strip("[]"))
                    self.master_dims[qid] = [ref]
                    self.add("Master dimension", name, AUTO, f"Column {ref.table}[{ref.name}]",
                             "Master dimensions are not separate objects in Power BI; visuals use the column.", expr)
                    continue
                refs = [self.ref_for(x.strip().lstrip("=").strip("[]")) for x in defs]
                self.master_dims[qid] = refs
                if grouping == "H" and len({r.table for r in refs}) == 1:
                    self.table(refs[0].table).hierarchies.append((name, [r.name for r in refs]))
                    self.add("Master dimension", name, AUTO, f"Hierarchy in {refs[0].table}", "", " > ".join(defs))
                elif grouping == "H":
                    self.add("Master dimension", name, REVIEW, "Drill-down levels on visuals",
                             "The levels come from several tables, so no hierarchy was created; visuals get all levels.",
                             " > ".join(defs))
                else:
                    self.master_dims[qid] = refs[:1]
                    self.add("Master dimension", name, REVIEW, f"Column {refs[0].table}[{refs[0].name}]",
                             "Cyclic groups have no direct equivalent; use a field parameter to let people switch fields.",
                             " | ".join(defs))
            except Unsupported as exc:
                self.master_dims[qid] = exc
                self.add("Master dimension", name, MANUAL, "Not created", sentence([str(exc)]), " | ".join(defs), key)

    def build_master_measures(self):
        planned = []
        for m in self.app.measures:
            name = title(m)
            table = self.home.name
            mname = self.unique_name(name, set(self.measure_names) | self.column_names.get(table, set()))
            self.measure_labels[name] = (table, mname)
            planned.append((m, name, mname))
        for m, name, mname in planned:
            qm = m.get("qMeasure", {})
            expr = qm.get("qDef", "")
            qid = m.get("qInfo", {}).get("qId", name)
            fmt = qm.get("qNumFormat") or {}
            fmt = qlik_format(fmt.get("qFmt", "")) if fmt.get("qType") in ("F", "M", "R", "I") else ""
            key = f"Master measure / {name}"
            ref, status, result, notes = self.measure(name, expr, key, "Master measures", fmt, fixed_name=mname)
            self.master_measures[qid] = ref
            if status != MANUAL:
                self.chart_measures.setdefault(result.split(" = ", 1)[1], ref)
            self.add("Master measure", name, status, result, sentence(notes), expr, key)

    def measure(self, label, expr, key, folder, fmt="", fixed_name=None):
        """Create one measure. Returns (Ref, status, result, notes)."""
        override = self.overrides.get(key, "").strip()
        table = self.home.name
        try:
            if override:
                dax, status, notes, out_fmt, tables = override, AUTO, ["DAX supplied by the reviewer"], fmt, set()
            else:
                res = self.dax(expr)
                dax, status, notes, out_fmt, tables = res.dax, res.status, res.notes, fmt or res.format, res.tables
            if fixed_name is None:
                table = sorted(tables, key=lambda n: [t.name for t in self.model.tables].index(n))[0] if tables else table
            name = fixed_name or self.unique_name(label, set(self.measure_names) | self.column_names[table])
            if name.lower() in self.column_names[table]:
                name = self.unique_name(f"{name} (measure)", set(self.measure_names))
            self.measure_names.add(name.lower())
            self.table(table).measures.append(MMeasure(name, dax, format=out_fmt, folder=folder,
                                                       description=f"Qlik: {expr}"))
            return Ref(table, name, True, "num"), status, f"[{name}] = {dax}", notes
        except Unsupported as exc:
            name = fixed_name or self.unique_name(label, set(self.measure_names) | self.column_names[table])
            self.measure_names.add(name.lower())
            self.table(table).measures.append(MMeasure(name, "BLANK()", folder=folder,
                                                       description=f"TO DO: {exc}\nQlik: {expr}"))
            return Ref(table, name, True, "num"), MANUAL, "Blank placeholder", [str(exc)]

    def build_variables(self, script):
        texts = "\n".join(self.all_expressions()) + "\n" + self.app.script
        reported = {f.item for f in self.findings if f.area == "Variable"}
        system = sum(1 for v in script.variables if v.lower() in SYSTEM_VARS)
        if system:
            self.add("Variable", "Number and date settings", AUTO, f"{system} settings used while converting",
                     "SET DateFormat chooses how dates are read; Power BI formats come from the model's culture.")
        names = [v["name"] for v in self.app.variables] + [n for n in script.variables if n.lower() not in SYSTEM_VARS]
        for name in dict.fromkeys(names):
            if name in reported:
                continue
            used = re.search(r"\$\(\s*" + re.escape(name) + r"\s*[)(]", texts, flags=re.I)
            definition = self.variables.get(name, "")
            if used:
                self.add("Variable", name, AUTO, "Pasted into the formulas that use it", "", definition)
            else:
                self.add("Variable", name, REVIEW, "Not migrated",
                         "No chart or measure uses it. If people change it with an input box, rebuild that with a what-if parameter.",
                         definition)

    # -- sheets ---------------------------------------------------------------------------------
    def build_sheets(self):
        by_id = {o["id"]: o for o in self.app.objects}
        sheets = sorted(self.app.sheets, key=lambda s: (s["props"].get("rank") is None, s["props"].get("rank") or 0))
        for s in sheets:
            props = s["props"]
            page = Page(s["title"] or "Sheet")
            boxes = cell_boxes(props)
            notes = []
            for n, kid in enumerate(s["children"]):
                kp = kid["props"]
                master = by_id.get(kp.get("qExtendsId"))
                if master:
                    # A linked master visualization: its properties live on the master object
                    kp = {**master["props"], **{k: v for k, v in kp.items() if k != "qExtendsId"},
                          "visualization": master["props"].get("visualization")}
                    kid = {**kid, "props": kp,
                           "children": kid.get("children") or [c["props"] for c in master["children"]]}
                box = boxes.get(kid["id"]) or (0.02, min(0.9, 0.05 + 0.1 * n), 0.96, 0.1)
                self.chart(page, s["title"], kid, kp, box)
            self.pages.append(page)
            status = AUTO if page.visuals else REVIEW
            if not s["children"]:
                notes.append("The sheet is empty")
            self.add("Sheet", s["title"], status, f"Page with {len(page.visuals)} visuals", sentence(notes))

    def chart_measure(self, sheet, chart_title, m, notes):
        if m.get("qLibraryId"):
            ref = self.master_measures.get(m["qLibraryId"])
            if ref is None:
                notes.append("a master measure it uses is missing")
            return ref
        qdef = m.get("qDef", {})
        expr = qdef.get("qDef", "")
        label = text_of(qdef.get("qLabel")) or ""
        if not label or label.startswith("="):
            label = re.sub(r"\s+", " ", expr.lstrip("=")).strip()[:60] or "Measure"
        fmt = qdef.get("qNumFormat") or {}
        fmt = qlik_format(fmt.get("qFmt", "")) if fmt.get("qType") in ("F", "M", "R", "I") else ""
        key = f"Chart measure / {sheet} / {chart_title} / {label}"
        try:
            preview = self.overrides.get(key) or self.dax(expr).dax
        except Unsupported:
            preview = None
        if preview and preview in self.chart_measures:
            return self.chart_measures[preview]
        ref, status, result, mnotes = self.measure(label, expr, key, "Chart measures", fmt)
        if preview:
            self.chart_measures[preview] = ref
        self.add("Chart measure", f"{chart_title}: {label}", status, result, sentence(mnotes), expr, key)
        if status == MANUAL:
            notes.append(f"measure '{label}' is a placeholder")
        return ref

    def chart_dimension(self, sheet, chart_title, d, notes):
        if d.get("qLibraryId"):
            refs = self.master_dims.get(d["qLibraryId"])
            if isinstance(refs, Unsupported) or refs is None:
                notes.append("a master dimension it uses could not be converted")
                return []
            return refs
        defs = d.get("qDef", {}).get("qFieldDefs", [])
        if not defs:
            return []
        expr = defs[0].strip()
        label = text_of((d.get("qDef", {}).get("qFieldLabels") or [""])[0]) or expr.lstrip("=")[:50]
        try:
            if expr.startswith("="):
                key = f"Calculated dimension / {sheet} / {chart_title} / {label}"
                ref, status, cnotes, result = self.calc_dimension(label, expr, key)
                self.add("Calculated dimension", f"{chart_title}: {label}", status, result, sentence(cnotes), expr, key)
                return [ref]
            return [self.ref_for(expr.strip("[]"))]
        except Unsupported as exc:
            notes.append(f"dimension '{label}' was left out ({exc})")
            return []

    def chart(self, page, sheet, kid, props, box):
        vtype = props.get("visualization") or props.get("qInfo", {}).get("qType", "")
        chart_title = text_of(props.get("title")) or ""
        notes, status = [], AUTO
        if chart_title.startswith("="):
            notes.append("the title is a formula; a fixed title was used")
            status = REVIEW
            chart_title = ""
        name = chart_title or vtype
        item = f"{sheet}: {name}"
        x, y, w, h = box
        if vtype in ("filterpane", "listbox"):
            boxes = (kid.get("children") or []) if vtype == "filterpane" else [props]
            created = 0
            for i, lb in enumerate(boxes):
                ref = self.listbox_field(lb, notes)
                if ref is None:
                    continue
                part = h / max(1, len(boxes))
                page.visuals.append(Visual(f"slicer {ref.name}", "slicer", {"Values": [ref]},
                                           title=text_of(lb.get("title")) or ref.name, box=(x, y + i * part, w, part)))
                created += 1
            status = REVIEW if notes else AUTO
            self.add("Visual", item, status if created else MANUAL, f"{created} slicer(s)",
                     sentence(notes + ["Qlik selections also show what is excluded (grey values); Power BI slicers do not"]))
            return
        if vtype in ("text-image", "sn-text", "textbox"):
            text = props.get("markdown") or props.get("text") or text_of(props.get("content")) or chart_title
            text = text if isinstance(text, str) else ""
            if "$(" in text:
                notes.append("dynamic text was replaced by [value]; use a card for live numbers")
                status = REVIEW
            clean = re.sub(r"\$\(=[^)]*\)+", "[value]", text)
            clean = re.sub(r"[*_]{1,2}|#+\s|\[(.*?)\]\(.*?\)", lambda m: m.group(1) or "", clean).strip()
            page.visuals.append(Visual(f"text {len(page.visuals)}", "textbox", text=clean or " ", box=box))
            self.add("Visual", item, status, "Text box", sentence(notes))
            return
        cube = props.get("qHyperCubeDef") or {}
        groups, measures = [], []
        for d in cube.get("qDimensions", []):
            refs = self.chart_dimension(sheet, name, d, notes)
            if refs:
                groups.append(refs)
        for m in cube.get("qMeasures", []):
            ref = self.chart_measure(sheet, name, m, notes)
            if ref is not None:
                measures.append((ref, m))
        if cube.get("qCalcCondition", {}).get("qCond", {}).get("qv") or cube.get("qCalcCond", {}).get("qv"):
            notes.append("the calculation condition was not migrated")
        if cube.get("qStateName"):
            notes.append(f"alternate state '{cube['qStateName']}' was not migrated")
        if any(d.get("qOtherTotalSpec", {}).get("qOtherMode", "OTHER_OFF") not in ("OTHER_OFF",) for d in cube.get("qDimensions", [])):
            notes.append("dimension limits (top N and Others) were not migrated; add a Top N filter")
        kind, roles, extra = self.visual_type(vtype, props, groups, [r for r, _ in measures], measures)
        notes += extra
        if kind is None:
            label = PLACEHOLDER_TYPES.get(vtype, vtype or "object")
            page.visuals.append(Visual(f"todo {len(page.visuals)}", "textbox",
                                       text=f"To rebuild: {chart_title or label} (Qlik {label})", box=box))
            self.add("Visual", item, MANUAL, "Placeholder text box",
                     sentence(notes + [f"A Qlik {label} has no automatic equivalent; rebuild it in Power BI"]))
            return
        roles = {k: v for k, v in roles.items() if v}
        if not roles:
            page.visuals.append(Visual(f"todo {len(page.visuals)}", "textbox",
                                       text=f"To rebuild: {chart_title or vtype}", box=box))
            self.add("Visual", item, MANUAL, "Placeholder text box", sentence(notes + ["no fields could be used"]))
            return
        page.visuals.append(Visual(f"{kind} {len(page.visuals)}", kind, roles, title=chart_title, box=box))
        status = worst(status, REVIEW if notes else AUTO)
        self.add("Visual", item, status, kind, sentence(notes))

    def listbox_field(self, lb, notes):
        lod = lb.get("qListObjectDef", {})
        if lod.get("qLibraryId"):
            refs = self.master_dims.get(lod["qLibraryId"])
            if isinstance(refs, list) and refs:
                return refs[0]
            notes.append("a filter uses a master dimension that could not be converted")
            return None
        defs = lod.get("qDef", {}).get("qFieldDefs", [])
        if not defs:
            return None
        expr = defs[0].strip()
        if expr.startswith("="):
            notes.append(f"the filter on '{expr}' is calculated and was left out")
            return None
        try:
            return self.ref_for(expr.strip("[]"))
        except Unsupported as exc:
            notes.append(str(exc))
            return None

    def visual_type(self, vtype, props, groups, ms, raw_measures):
        """groups: one list of columns per Qlik dimension (several for a drill-down group)."""
        notes = []
        dims = [r for g in groups for r in g]
        cat = groups[0] if groups else []
        series = groups[1][:1] if len(groups) > 1 else []
        if len(groups) > 2 and vtype not in ("table", "sn-table", "pivot-table", "sn-pivot-table", "treemap"):
            notes.append("only the first two dimensions were used")
        if len(cat) > 1:
            notes.append("the drill-down group became drill levels on the axis")
        if vtype == "barchart":
            horizontal = props.get("orientation") == "horizontal"
            stacked = (props.get("barGrouping") or {}).get("grouping") == "stacked"
            if len(ms) > 1 or (series and not stacked):
                kind = "clusteredBarChart" if horizontal else "clusteredColumnChart"
            else:
                kind = "barChart" if horizontal else "columnChart"
            if series and len(ms) > 1:
                notes.append("the second dimension was dropped because the chart has several measures")
                series = []
            return kind, {"Category": cat, "Y": ms, "Series": series}, notes
        if vtype == "linechart":
            kind = "areaChart" if props.get("lineType") == "area" else "lineChart"
            if series and len(ms) > 1:
                series = []
                notes.append("the second dimension was dropped because the chart has several measures")
            return kind, {"Category": cat, "Y": ms, "Series": series}, notes
        if vtype == "combochart":
            bars = [r for r, m in raw_measures if (m.get("series") or {}).get("type", "bar") == "bar"]
            lines = [r for r, m in raw_measures if r not in bars]
            if not lines:
                return "clusteredColumnChart", {"Category": cat, "Y": bars}, notes
            notes.append("check the secondary axis")
            return "lineClusteredColumnComboChart", {"Category": cat, "Y": bars, "Y2": lines}, notes
        if vtype == "piechart":
            donut = (props.get("donut") or {}).get("showAsDonut")
            return ("donutChart" if donut else "pieChart"), {"Category": cat, "Y": ms[:1]}, notes
        if vtype in ("table", "sn-table"):
            return "tableEx", {"Values": dims + ms}, notes
        if vtype in ("pivot-table", "sn-pivot-table"):
            left = (props.get("qHyperCubeDef") or {}).get("qNoOfLeftDims", len(groups))
            left = len(groups) if left in (None, -1) else left
            rows = [r for g in groups[:left] for r in g] or dims
            cols = [r for g in groups[left:] for r in g]
            return "pivotTable", {"Rows": rows, "Columns": cols, "Values": ms}, notes
        if vtype == "kpi":
            if len(ms) > 1:
                notes.append("the comparison measure is shown as a second value")
            return ("card" if len(ms) == 1 else "multiRowCard"), {"Values": ms}, notes
        if vtype == "gauge":
            return "gauge", {"Y": ms[:1]}, notes
        if vtype == "scatterplot":
            if len(ms) < 2:
                return None, {}, ["a scatter plot needs two measures"]
            return "scatterChart", {"Category": cat, "X": ms[:1], "Y": ms[1:2], "Size": ms[2:3]}, notes
        if vtype == "treemap":
            return "treemap", {"Group": dims[:1], "Details": dims[1:2], "Values": ms[:1]}, notes
        return None, {}, notes

    def build_other_objects(self):
        used = {kid["props"].get("qExtendsId") for s in self.app.sheets for kid in s["children"]}
        for o in self.app.objects:
            if o["type"] == "story":
                self.add("Story", o["title"], MANUAL, "Not created", "Rebuild story slides as bookmarks or extra pages.")
            elif o["type"] == "masterobject":
                if o["id"] in used:
                    self.add("Master visualization", o["title"], AUTO, "Copied onto the pages that use it")
                else:
                    self.add("Master visualization", o["title"], REVIEW, "Not created", "It is not on any sheet.")
            elif o["type"] == "bookmark":
                self.add("Bookmark", o["title"], MANUAL, "Not created", "Recreate it as a Power BI bookmark.")


def hypercube_expressions(props):
    out = []
    cube = props.get("qHyperCubeDef") or {}
    for d in cube.get("qDimensions", []):
        out += d.get("qDef", {}).get("qFieldDefs", [])
    for m in cube.get("qMeasures", []):
        out.append(m.get("qDef", {}).get("qDef", ""))
    lod = props.get("qListObjectDef") or {}
    out += lod.get("qDef", {}).get("qFieldDefs", [])
    return out


def cell_boxes(props):
    cols, rows = props.get("columns") or 24, props.get("rows") or 12
    try:
        cols, rows = float(cols), float(rows)
    except (TypeError, ValueError):
        cols, rows = 24.0, 12.0
    out = {}
    for c in props.get("cells", []):
        b = c.get("bounds")
        if isinstance(b, dict) and "width" in b:
            box = (b.get("x", 0) / 100, b.get("y", 0) / 100, b.get("width", 10) / 100, b.get("height", 10) / 100)
        else:
            box = (c.get("col", 0) / cols, c.get("row", 0) / rows, c.get("colspan", 6) / cols, c.get("rowspan", 3) / rows)
        x, y, w, h = box
        x, y = min(max(x, 0), 0.98), min(max(y, 0), 0.98)
        w, h = min(w, 1 - x), min(h, 1 - y)
        out[c.get("name")] = (x + 0.004, y + 0.006, max(w - 0.008, 0.02), max(h - 0.012, 0.03))
    return out


def named_after(table, column):
    """True when a key is named after its table, for example Customers / CustomerID."""
    t = re.sub(r"[^a-z0-9]", "", table.lower())
    c = re.sub(r"[^a-z0-9]", "", column.lower())
    stems = {t, t[:-1] if t.endswith("s") else t, t[:-2] if t.endswith("es") else t,
             t[:-3] + "y" if t.endswith("ies") else t}
    return any(c in (s + "id", s + "key", s + "code", s + "no") for s in stems if s)


def m_q(text):
    return '"' + str(text).replace('"', '""') + '"'


def guess_dax_kind(dax):
    if re.match(r"^(YEAR|MONTH|DAY|WEEKNUM|WEEKDAY|QUARTER|HOUR|MINUTE)\(", dax):
        return "num"
    if re.match(r"^(DATE|EOMONTH|EDATE)\(", dax):
        return "date"
    if re.match(r'^(FORMAT|UPPER|LOWER|LEFT|RIGHT|MID|"|\(")', dax):
        return "str"
    return "any"


def convert(app, overrides=None, data_folder=""):
    return QlikConverter(app, overrides, data_folder).run()
