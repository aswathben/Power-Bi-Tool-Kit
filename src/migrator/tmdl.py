"""Layer 2: write the semantic model as TMDL, including Power Query (M) sources."""
import re
import uuid
from .dax import Unsupported
from .parser import strip_brackets

NAMESPACE = uuid.UUID("6f0d5f0e-6d7a-4b7e-9a51-6a3f1c0f2b11")
TMDL_TYPE = {"integer": "int64", "real": "double", "string": "string", "date": "dateTime",
             "datetime": "dateTime", "boolean": "boolean"}
M_TYPE = {"integer": "Int64.Type", "real": "type number", "string": "type text", "date": "type date",
          "datetime": "type datetime", "boolean": "type logical"}
JOINS = {"inner": "Inner", "left": "LeftOuter", "right": "RightOuter", "full": "FullOuter"}


def stable_id(*parts):
    return str(uuid.uuid5(NAMESPACE, "/".join(parts)))


def m_str(text):
    return '"' + str(text).replace('"', '""') + '"'


def m_step(name):
    return "#" + m_str(name)


def tmdl_name(name):
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else "'" + name.replace("'", "''") + "'"


# -- Power Query -----------------------------------------------------------
class MQuery:
    """Builds one `let ... in ...` query from a Tableau relation tree."""

    def __init__(self, ds, columns, folders, names):
        self.ds, self.columns, self.folders = ds, columns, folders
        self.names = names            # Tableau internal name -> Power BI column name
        self.steps, self.notes = [], []

    def step(self, name, expr):
        used = {n for n, _ in self.steps}
        base, i = name, 2
        while name in used:
            name, i = f"{base} {i}", i + 1
        self.steps.append((name, expr))
        return m_step(name)

    def build(self, relation):
        last = self.relation(relation)
        lines = ["let"]
        for i, (name, expr) in enumerate(self.steps):
            lines.append(f"    {m_step(name)} = {expr}" + ("," if i < len(self.steps) - 1 else ""))
        return "\n".join(lines + ["in", f"    {last}"])

    def relation(self, rel):
        kind = rel.get("type")
        if kind == "table":
            return self.table(rel)
        if kind == "text":
            return self.custom_sql(rel)
        if kind == "join":
            return self.join(rel)
        raise Unsupported(f"'{kind}' relation in the data source")

    def join(self, rel):
        parts = [r for r in rel.findall("relation")]
        kind = JOINS.get(rel.get("join"))
        if len(parts) != 2 or not kind:
            raise Unsupported(f"join type '{rel.get('join')}'")
        sides = [{r.get("name") for r in p.iter("relation") if r.get("name")} for p in parts]
        keys = ([], [])
        clause = rel.find("./clause/expression")
        for pair in (clause.findall("expression") if clause is not None and clause.get("op") == "AND" else [clause]):
            if pair is None or pair.get("op") != "=":
                raise Unsupported("join condition is not a simple equality")
            found = [None, None]
            for e in pair.findall("expression"):
                refs = re.findall(r"\[((?:[^\]]|\]\])*)\]", e.get("op", ""))
                if len(refs) != 2 or len(e):
                    raise Unsupported("join condition uses a calculation")
                side = 0 if refs[0] in sides[0] else 1
                match = [c for c in self.columns if c.parent == refs[0] and c.remote_name == refs[1]]
                if not match:
                    raise Unsupported(f"join column {refs[1]} was not found")
                found[side] = self.names[match[0].name]
            if None in found:
                raise Unsupported("join condition does not link the two sides")
            keys[0].append(found[0])
            keys[1].append(found[1])
        left, right = self.relation(parts[0]), self.relation(parts[1])
        self.notes.append("join rebuilt in Power Query, so totals repeat rows exactly as Tableau does; "
                          "a star schema would be faster on large data")
        l, r = ("{" + ", ".join(m_str(k) for k in side) + "}" for side in keys)
        return self.step("Joined tables", f"Table.Join({left}, {l}, {right}, {r}, JoinKind.{kind})")

    def finish(self, prev, parent, remote_label=lambda c: c.remote_name, locale=""):
        """Select, rename and type the columns of one physical table."""
        cols = sorted((c for c in self.columns if c.parent == parent), key=lambda c: c.ordinal)
        if not cols:
            raise Unsupported(f"no column information for '{parent}'")
        renames = [(remote_label(c), self.names[c.name]) for c in cols]
        prev = self.step(f"{parent} columns",
                         f"Table.SelectColumns({prev}, {{{', '.join(m_str(a) for a, _ in renames)}}})")
        changed = [(a, b) for a, b in renames if a != b]
        if changed:
            prev = self.step(f"{parent} renamed", f"Table.RenameColumns({prev}, {{"
                             + ", ".join(f"{{{m_str(a)}, {m_str(b)}}}" for a, b in changed) + "})")
        types = ", ".join(f"{{{m_str(self.names[c.name])}, {M_TYPE.get(c.datatype, 'type text')}}}" for c in cols)
        return self.step(f"{parent} typed", f"Table.TransformColumnTypes({prev}, {{{types}}}{locale})")

    def connection(self, rel):
        conn = self.ds.connections.get(rel.get("connection") or "")
        if conn is None:
            conn = next(iter(self.ds.connections.values()), {})
        return conn

    def file(self, conn, filename=None):
        path = (conn.get("filename") or filename or "").replace("\\", "/")
        directory, _, name = path.rpartition("/")
        directory = conn.get("directory", "").replace("\\", "/") or directory
        param = self.folders.setdefault(directory, "DataFolder" if not self.folders
                                        else f"DataFolder{len(self.folders) + 1}")
        return f"File.Contents({param} & {m_str(name)})"

    def table(self, rel):
        conn = self.connection(rel)
        cls, parent = conn.get("class", ""), rel.get("name", "")
        item = [p.replace("]]", "]") for p in re.findall(r"\[((?:[^\]]|\]\])*)\]", rel.get("table", ""))]
        schema, item = (item[-2] if len(item) > 1 else ""), (item[-1] if item else parent)
        if cls == "textscan":
            info = rel.find("columns")
            info = info.attrib if info is not None else {}
            encoding = {"UTF-8": 65001, "UTF-16": 1200, "UTF-16LE": 1200, "windows-1252": 1252,
                        "ISO-8859-1": 28591}.get(info.get("character-set", "UTF-8"), 65001)
            sep = info.get("separator", ",")
            sep = {"\t": "#(tab)", "\\t": "#(tab)"}.get(sep, sep)
            src = self.step("Source", f"Csv.Document({self.file(conn)}, [Delimiter={m_str(sep)}, "
                            f"Encoding={encoding}, QuoteStyle=QuoteStyle.Csv])")
            header = info.get("header", "yes") == "yes"
            if header:
                src = self.step(f"{parent} headers", f"Table.PromoteHeaders({src}, [PromoteAllScalars=true])")

            def label(c):
                # Tableau calls a blank header F1, F2...; Power Query calls it Column1, Column2...
                blank = re.fullmatch(r"F(\d+)", c.remote_name)
                if not header or (blank and int(blank.group(1)) == c.ordinal + 1):
                    return f"Column{c.ordinal + 1}"
                return c.remote_name
            return self.finish(src, parent, label, f", {m_str(info.get('locale', 'en_US').replace('_', '-'))}")
        if cls in ("excel-direct", "excel"):
            kind = "Sheet" if item.endswith("$") else "DefinedName"
            src = self.step("Source", f"Excel.Workbook({self.file(conn)}, null, true)")
            nav = self.step(f"{parent} sheet", f"{src}{{[Item={m_str(item.rstrip('$'))}, Kind={m_str(kind)}]}}[Data]")
            nav = self.step(f"{parent} headers", f"Table.PromoteHeaders({nav}, [PromoteAllScalars=true])")
            return self.finish(nav, parent)
        return self.finish(self.database_table(conn, cls, schema, item, parent), parent)

    def database(self, conn, cls):
        server, db = conn.get("server", ""), conn.get("dbname", "")
        port = conn.get("port", "")
        host = f"{server}:{port}" if port else server
        simple = {"sqlserver": ("Sql.Database", server), "azure_sqldb": ("Sql.Database", server),
                  "azure_sql_dw": ("Sql.Database", server), "postgres": ("PostgreSQL.Database", host),
                  "mysql": ("MySQL.Database", host), "redshift": ("AmazonRedshift.Database", host)}
        if cls not in simple:
            return None
        func, where = simple[cls]
        return f"{func}({m_str(where)}, {m_str(db)})"

    def database_table(self, conn, cls, schema, item, parent):
        self.notes.append("database connection: sign in again in Power BI and confirm the server name")
        schema = schema or conn.get("schema", "")
        source = self.database(conn, cls)
        if source:
            src = self.step("Source", source)
            if cls == "mysql":
                schema = schema or conn.get("dbname", "")
            elif not schema:
                schema = "public" if cls in ("postgres", "redshift") else "dbo"
            if cls == "redshift":
                sch = self.step(f"{parent} schema", f"{src}{{[Name={m_str(schema)}]}}[Data]")
                return self.step(f"{parent} table", f"{sch}{{[Name={m_str(item)}]}}[Data]")
            return self.step(f"{parent} table", f"{src}{{[Schema={m_str(schema)}, Item={m_str(item)}]}}[Data]")
        if cls == "snowflake":
            src = self.step("Source", f"Snowflake.Databases({m_str(conn.get('server', ''))}, "
                            f"{m_str(conn.get('warehouse', ''))})")
            db = self.step(f"{parent} database", f"{src}{{[Name={m_str(conn.get('dbname', ''))}, Kind=\"Database\"]}}[Data]")
            sch = self.step(f"{parent} schema", f"{db}{{[Name={m_str(schema or 'PUBLIC')}, Kind=\"Schema\"]}}[Data]")
            return self.step(f"{parent} table", f"{sch}{{[Name={m_str(item)}, Kind=\"Table\"]}}[Data]")
        label = {"sqlproxy": "published Tableau Server data source", "hyper": "Tableau extract (.hyper)",
                 "dataengine": "Tableau extract (.tde)"}.get(cls, f"'{cls}' connection")
        raise Unsupported(f"{label} has no automatic Power Query connector")

    def custom_sql(self, rel):
        conn = self.connection(rel)
        source = self.database(conn, conn.get("class", ""))
        if not source:
            raise Unsupported(f"custom SQL on a '{conn.get('class', '')}' connection")
        self.notes.append("custom SQL is passed through unchanged; check it runs under Power BI credentials")
        sql = (rel.text or "").strip().replace("<<", "<").replace(">>", ">")
        if "<[Parameters]" in sql:
            raise Unsupported("custom SQL that uses a Tableau parameter")
        src = self.step("Source", source)
        text = m_str(sql).replace("\r", "").replace("\n", "#(lf)").replace("\t", "#(tab)")
        query = self.step("Custom SQL", f"Value.NativeQuery({src}, {text}, null, [EnableFolding=false])")
        return self.finish(query, rel.get("name", ""))


def empty_query(columns, names):
    cols = ", ".join(f"#{m_str(names[c.name])} = {M_TYPE.get(c.datatype, 'type text').replace('type ', '')}"
                     for c in columns)
    return f"let\n    Source = #table(type table [{cols}], {{}})\nin\n    Source"


# -- TMDL text ---------------------------------------------------------------
def _indent(text, tabs):
    return "\n".join("\t" * tabs + line if line.strip() else "" for line in text.split("\n"))


def _doc(text, tabs):
    return [("\t" * tabs + "/// " + line).rstrip() for line in text.splitlines() if line.strip()]


def _expr(prefix, dax, tabs):
    if "\n" in dax:
        return [f"{prefix} =", _indent(dax, tabs + 2)]
    return [f"{prefix} = {dax}"]


def table_tmdl(t):
    out = []
    if t.description:
        out += _doc(t.description, 0)
    out += [f"table {tmdl_name(t.name)}", f"\tlineageTag: {stable_id('table', t.name)}", ""]
    for m in t.measures:
        out += _doc(m.description, 1)
        out += _expr(f"\tmeasure {tmdl_name(m.name)}", m.dax, 1)
        if m.format:
            out.append(f"\t\tformatString: {m.format}")
        if m.folder:
            out.append(f"\t\tdisplayFolder: {m.folder}")
        out += [f"\t\tlineageTag: {stable_id('measure', m.name)}", ""]
    for c in t.columns:
        out += _doc(c.description, 1)
        head = f"\tcolumn {tmdl_name(c.name)}"
        out += _expr(head, c.dax, 1) if c.dax else [head]
        if not c.dax and (not t.calculated or t.source_columns):
            out.append(f"\t\tdataType: {TMDL_TYPE.get(c.datatype, 'string')}")
        if c.hidden:
            out.append("\t\tisHidden")
        if c.format:
            out.append(f"\t\tformatString: {c.format}")
        out.append(f"\t\tlineageTag: {stable_id('column', t.name, c.name)}")
        if c.category:
            out.append(f"\t\tdataCategory: {c.category}")
        out.append("\t\tsummarizeBy: none")
        if t.source_columns:
            if not c.dax:
                out.append(f"\t\tsourceColumn: [{c.name}]")
        elif t.calculated:
            out.append("\t\tsourceColumn: [Value]")
        elif not c.dax:
            out.append(f"\t\tsourceColumn: {c.name}")
        if c.sort_by:
            out.append(f"\t\tsortByColumn: {tmdl_name(c.sort_by)}")
        if c.folder:
            out.append(f"\t\tdisplayFolder: {c.folder}")
        if t.calculated and not t.source_columns:
            out += ["", "\t\textendedProperty ParameterMetadata =", "\t\t\t\t{", '\t\t\t\t  "version": 0', "\t\t\t\t}"]
        out += ["", "\t\tannotation SummarizationSetBy = User", ""]
    for name, levels in t.hierarchies:
        out += [f"\thierarchy {tmdl_name(name)}", f"\t\tlineageTag: {stable_id('hierarchy', t.name, name)}", ""]
        for level in levels:
            out += [f"\t\tlevel {tmdl_name(level)}",
                    f"\t\t\tlineageTag: {stable_id('level', t.name, name, level)}",
                    f"\t\t\tcolumn: {tmdl_name(level)}", ""]
    out += [f"\tpartition {tmdl_name(t.name)} = {'calculated' if t.calculated else 'm'}", "\t\tmode: import",
            "\t\tsource =", _indent(t.source, 4), ""]
    if not t.calculated:
        out += ["\tannotation PBI_ResultType = Table", ""]
    return "\n".join(out)


def model_files(model):
    """Return {relative path: text} for the SemanticModel `definition` folder."""
    files = {"definition/database.tmdl": "database\n\tcompatibilityLevel: 1601\n\n"}
    order = ", ".join('"' + n.replace('"', '\\"') + '"' for n in
                      [*model.folders.values(), *[t.name for t in model.tables if not t.calculated]])
    lines = ["model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
             "\tsourceQueryCulture: en-US", "\tdataAccessOptions", "\t\tlegacyRedirects",
             "\t\treturnErrorValuesAsNull", "", "annotation __PBI_TimeIntelligenceEnabled = 0", "",
             f"annotation PBI_QueryOrder = [{order}]", ""]
    lines += [f"ref table {tmdl_name(t.name)}" for t in model.tables]
    if model.roles:
        lines += [""] + [f"ref role {tmdl_name(r.name)}" for r in model.roles]
    files["definition/model.tmdl"] = "\n".join(lines) + "\n"
    if model.folders:
        out = []
        for directory, param in model.folders.items():
            value = (model.folder_override or directory or "C:/Data").rstrip("/\\")
            sep = "\\" if "\\" in value else "/"
            out += ["/// Folder that holds the data files. Change it in Transform data > Edit parameters.",
                    f"expression {param} = {m_str(value + sep)} meta [IsParameterQuery=true, Type=\"Text\", "
                    "IsParameterQueryRequired=true]",
                    f"\tlineageTag: {stable_id('expression', param)}", "", "\tannotation PBI_ResultType = Text", ""]
        files["definition/expressions.tmdl"] = "\n".join(out) + "\n"
    if model.relationships:
        out = []
        for r in model.relationships:
            out.append(f"relationship {stable_id('relationship', *r.ends)}")
            if r.to_many:
                out += ["\ttoCardinality: many", "\tcrossFilteringBehavior: bothDirections"]
            out += [f"\tfromColumn: {tmdl_name(r.from_table)}.{tmdl_name(r.from_column)}",
                    f"\ttoColumn: {tmdl_name(r.to_table)}.{tmdl_name(r.to_column)}", ""]
        files["definition/relationships.tmdl"] = "\n".join(out) + "\n"
    used = set()
    for t in model.tables:
        files[f"definition/tables/{safe_file(t.name, used)}.tmdl"] = table_tmdl(t)
    used = set()
    for r in model.roles:
        lines = _doc(r.description, 0) + [f"role {tmdl_name(r.name)}", "\tmodelPermission: read", ""]
        for table, dax in [(r.table, r.dax), *r.extra]:
            lines += _expr(f"\ttablePermission {tmdl_name(table)}", dax, 1) + [""]
        files[f"definition/roles/{safe_file(r.name, used)}.tmdl"] = "\n".join(lines)
    return files


def safe_file(name, used):
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:80] or "item"
    out, i = base, 2
    while out.lower() in used:
        out, i = f"{base} {i}", i + 1
    used.add(out.lower())
    return out
