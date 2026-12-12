"""Layer 2 (data): turn a Qlik load script into Power Query (M), one query per table.

The script is read statement by statement, the way Qlik runs it, so variables,
preceding loads, RESIDENT, JOIN, CONCATENATE, DROP and RENAME are applied in order.
"""
import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from src.migrator.dax import AUTO, MANUAL, REVIEW, Unsupported
from .qvd import QvdError, read_header, to_parquet
from .expr import MTranslator, Parser, expand, fields_in, m_field, m_str, split_top, strip_comments

M_TYPE = {"num": "type number", "int": "Int64.Type", "str": "type text", "date": "type date",
          "datetime": "type datetime", "bool": "type logical"}
SYSTEM_VARS = {v.lower() for v in """ThousandSep DecimalSep MoneyThousandSep MoneyDecimalSep MoneyFormat TimeFormat
DateFormat TimestampFormat FirstWeekDay BrokenWeeks ReferenceDay FirstMonthOfYear CollationLocale
CreateSearchIndexOnReload MonthNames LongMonthNames DayNames LongDayNames NumericalAbbreviation HidePrefix
HideSuffix NullDisplay NullInterpret NullValue OtherSymbol ErrorMode StripComments Verbatim OpenUrlTimeout
EnableGeoCoding ScriptErrorCount ScriptError ScriptErrorList QvWorkPath QvWorkRoot WinPath WinRoot
QvPath QvRoot QvRootPath""".split()}
CONTROL = re.compile(r"^\s*(if\b.*\bthen\b.*|elseif\b.*|else|end\s*if|for\b.*|next\b.*|do\b.*|loop\b.*|sub\b.*|"
                     r"end\s*sub|switch\b.*|case\b.*|default|exit\s+(?:for|do|sub)\b.*|end\s*switch|call\b.*)\s*$", re.I)
NAME = r"(?:\[[^\]]+\]|\"[^\"]+\"|`[^`]+`|[\w.$%#@]+)"
DATE_CULTURES = {"M/D/YYYY": "en-US", "MM/DD/YYYY": "en-US", "D/M/YYYY": "en-GB", "DD/MM/YYYY": "en-GB",
                 "DD.MM.YYYY": "de-DE", "D.M.YYYY": "de-DE", "YYYY-MM-DD": "en-CA", "DD-MM-YYYY": "nl-NL"}
SNIFF_LIMIT = 50 * 1024 * 1024


def unquote(name):
    name = name.strip()
    if len(name) > 1 and name[0] + name[-1] in ("[]", '""', "``", "''"):
        return name[1:-1]
    return name


def m_step(name):
    return "#" + m_str(name)


@dataclass
class Step:
    name: str
    expr: str


@dataclass
class QTable:
    name: str
    steps: list = field(default_factory=list)
    columns: list = field(default_factory=list)       # output names, in order
    kinds: dict = field(default_factory=dict)         # column -> num/str/date/... when known
    raw: set = field(default_factory=set)             # untyped text columns from files
    unique: set = field(default_factory=set)          # columns known to hold unique values
    open: bool = False                                # LOAD * of unknown columns
    mapping: bool = False
    generated: bool = False                           # AUTOGENERATE (calendars)
    exprs: dict = field(default_factory=dict)         # output column -> Qlik expression of the last LOAD
    dropped: bool = False
    status: str = AUTO
    notes: list = field(default_factory=list)
    source: str = ""
    origin: str = ""                                  # file name / SQL / inline ...
    empty: bool = False                               # placeholder source
    hints: dict = field(default_factory=dict)         # source column -> num/date/str, from how the script uses it
    security: bool = False                            # loaded in Section Access
    rows: list = None                                 # INLINE data as dicts (used for security tables)

    def review(self, note, status=REVIEW):
        if note and note not in self.notes:
            self.notes.append(note)
        rank = {AUTO: 0, REVIEW: 1, MANUAL: 2}
        if rank[status] > rank[self.status]:
            self.status = status

    def add(self, name, expr):
        used = {s.name for s in self.steps}
        base, n = name, 2
        while name in used:
            name, n = f"{base} {n}", n + 1
        self.steps.append(Step(name, expr))
        return m_step(name)

    @property
    def last(self):
        return m_step(self.steps[-1].name)

    def text(self, indent=1):
        pad = "    " * indent
        body = ",\n".join(f"{pad}{m_step(s.name)} = {s.expr}" for s in self.steps)
        return f"let\n{body}\n{pad[:-4]}in\n{pad}{self.last}"


@dataclass
class ScriptResult:
    tables: list = field(default_factory=list)
    findings: list = field(default_factory=list)     # (area, item, status, result, note, source)
    folders: dict = field(default_factory=dict)      # directory -> parameter name
    variables: dict = field(default_factory=dict)
    culture: str = "en-US"
    slots: dict = field(default_factory=dict)        # token -> (table, previous step, columns, sniffed kinds)
    renamed: dict = field(default_factory=dict)      # source column -> {aliases it was loaded as}
    converted: dict = field(default_factory=dict)    # relative path -> Parquet bytes made from QVD files
    section_access: str = ""                         # the Section Access script text, if any

    def live(self):
        return [t for t in self.tables if not t.dropped and not t.mapping and not t.security]

    def security(self):
        return [t for t in self.tables if not t.dropped and t.security]


class ScriptReader:
    def __init__(self, app):
        self.app = app
        self.out = ScriptResult()
        self.vars = {}
        self.maps = {}                # mapping name (lower) -> QTable
        self.conn = None
        self.section_access = False
        self.control_depth = 0
        self.last_table = None
        self.pending = []             # preceding LOADs waiting for their source

    # -- helpers -------------------------------------------------------------
    def finding(self, area, item, status, result="", note="", source=""):
        self.out.findings.append((area, item, status, result, note, source.strip()[:2000]))

    def table(self, name):
        name = name.lower()
        return next((t for t in reversed(self.out.tables) if t.name.lower() == name and not t.dropped), None)

    def unique_name(self, name):
        taken = {t.name.lower() for t in self.out.tables if not t.dropped}
        out, n = name, 1
        while out.lower() in taken:
            out, n = f"{name}-{n}", n + 1
        return out

    # -- statements ------------------------------------------------------------
    def run(self):
        text = strip_comments(self.app.script.replace("\r\n", "\n"))
        for stmt in self.statements(text):
            self.statement(stmt)
        if self.pending:
            self.finding("Load script", "Preceding LOAD", MANUAL, "Not created",
                         "A LOAD without a source is not followed by another LOAD or SELECT.", self.pending[-1][1])
        self.out.variables = self.vars
        fmt = self.vars.get("DateFormat", "").upper()
        self.out.culture = DATE_CULTURES.get(fmt, "en-US")
        return self.out

    def statements(self, text):
        for chunk in split_top(text, ";"):
            lines = chunk.split("\n")
            while lines and (not lines[0].strip() or CONTROL.match(lines[0])):
                line = lines.pop(0)
                if line.strip():
                    yield ("control", line.strip())
            rest = "\n".join(lines).strip()
            if rest:
                yield ("stmt", rest)

    def statement(self, item):
        kind, raw = item
        if kind == "control":
            word = raw.split()[0].lower()
            if word in ("if", "for", "do", "sub", "switch"):
                self.control_depth += 1
            elif word in ("end", "next", "loop"):
                self.control_depth = max(0, self.control_depth - 1)
            self.finding("Load script", raw[:60], MANUAL, "Not migrated",
                         "Power Query has no IF, FOR or SUB blocks. The statements inside were migrated as if they ran once.", raw)
            return
        try:
            text = expand(raw, self.vars)
        except Unsupported:
            text = raw
        low = text.lower()
        if re.match(r"^(set|let)\s", low):
            return self.variable(text)
        if re.match(r"^section\s+access\b", low):
            self.section_access = True
            self.out.section_access += text + ";\n"
            return
        if re.match(r"^section\s+application\b", low):
            self.section_access = False
            return
        if self.section_access:
            self.out.section_access += text + ";\n"
        if re.match(r"^(lib\s+connect|connect|odbc\s+connect|oledb\s+connect|custom\s+connect)", low):
            return self.connect(text)
        if low.startswith("disconnect"):
            self.conn = None
            return
        if low.startswith("drop "):
            return self.drop(text)
        if low.startswith("rename "):
            return self.rename(text)
        if low.startswith("store "):
            self.finding("Load script", "STORE", AUTO, "Not needed",
                         "Power BI keeps the data in the model, so QVD files are not written.", text)
            return
        if re.match(r"^(trace|sleep|exit\s+script|directory|comment|tag|untag|alias|search|force|unmap|hidefield)\b", low):
            return
        if re.match(r"^(qualify|unqualify)\b", low):
            self.finding("Load script", "QUALIFY", MANUAL, "Not applied",
                         "Qualified field names (Table.Field) were not applied. Rename the columns in Power Query if needed.", text)
            return
        if low.startswith("binary"):
            self.finding("Load script", "BINARY load", MANUAL, "Not created",
                         "A binary load copies another app's data model. Migrate that app first and reuse its semantic model.", text)
            return
        if re.match(r"^map\s.+\busing\b", low):
            self.finding("Load script", "MAP ... USING", MANUAL, "Not applied",
                         "Apply the mapping with a merge in Power Query.", text)
            return
        try:
            self.load(text)
        except Unsupported as exc:
            label = re.match(rf"^\s*({NAME})\s*:", text)
            name = unquote(label.group(1)) if label else text.split()[0]
            self.finding("Load script", name, MANUAL, "Not created", f"Could not convert: {exc}.", text)

    def variable(self, text):
        m = re.match(r"^(set|let)\s+([^=]+?)\s*=\s*(.*)$", text, flags=re.I | re.S)
        if not m:
            return
        kind, name, value = m.group(1).lower(), m.group(2).strip(), m.group(3).strip()
        if kind == "set":
            if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
        else:
            if re.fullmatch(r"-?\d+(\.\d+)?", value):
                pass
            elif len(value) > 1 and value[0] == value[-1] == "'":
                value = value[1:-1].replace("''", "'")
            else:
                value = f"({value})"
                if name.lower() not in SYSTEM_VARS:
                    self.finding("Variable", name, REVIEW, "Expanded as a formula",
                                 "LET is worked out by Qlik during the reload. Here its formula is pasted where the variable is used; check it.",
                                 text)
        self.vars[name] = value

    def connect(self, text):
        m = re.search(r"\bto\s+(.+)$", text, flags=re.I | re.S)
        target = unquote(m.group(1).strip()) if m else ""
        info = dict(self.app.connections.get(target, {}))
        info.setdefault("name", target)
        if "connectionstring" not in info:
            info["connectionstring"] = target
        self.conn = info
        self.finding("Data source", target[:80] or "Connection", REVIEW, "Connection used by the next SELECT statements",
                     "Sign in to the database in Power BI the first time you refresh.", text)

    def drop(self, text):
        m = re.match(r"^drop\s+(tables?|fields?)\s+(.+?)(?:\s+from\s+(.+))?$", text, flags=re.I | re.S)
        if not m:
            return
        names = [unquote(n) for n in split_top(m.group(2))]
        if m.group(1).lower().startswith("table"):
            for n in names:
                t = self.table(n)
                if t:
                    t.dropped = True
            return
        targets = [self.table(unquote(x)) for x in split_top(m.group(3))] if m.group(3) else self.out.tables
        for t in [t for t in targets if t and not t.dropped]:
            gone = [c for c in t.columns if c in names]
            if gone:
                t.add("Dropped fields", f"Table.RemoveColumns({t.last}, {{{', '.join(m_str(c) for c in gone)}}}, MissingField.Ignore)")
                t.columns = [c for c in t.columns if c not in gone]

    def rename(self, text):
        m = re.match(r"^rename\s+(tables?|fields?)\s+(.+)$", text, flags=re.I | re.S)
        if not m:
            return
        pairs = []
        for part in split_top(m.group(2)):
            ab = re.split(r"\s+to\s+", part.strip(), flags=re.I)
            if len(ab) == 2:
                pairs.append((unquote(ab[0]), unquote(ab[1])))
        if m.group(1).lower().startswith("table"):
            for a, b in pairs:
                t = self.table(a)
                if t:
                    t.name = b
            return
        for t in self.out.tables:
            hits = [(a, b) for a, b in pairs if a in t.columns]
            if hits and not t.dropped:
                t.add("Renamed fields", f"Table.RenameColumns({t.last}, {{{', '.join(f'{{{m_str(a)}, {m_str(b)}}}' for a, b in hits)}}})")
                for a, b in hits:
                    t.columns = [b if c == a else c for c in t.columns]
                    for d in (t.kinds, t.exprs):
                        if a in d:
                            d[b] = d.pop(a)
                    for s in (t.raw, t.unique):
                        if a in s:
                            s.discard(a)
                            s.add(b)

    # -- LOAD / SELECT -----------------------------------------------------------
    def load(self, text):
        original = text
        label = None
        m = re.match(rf"^\s*({NAME})\s*:(?!/)\s*", text)
        if m and not re.match(r"^(lib|https?|file)$", m.group(1), flags=re.I):
            label, text = unquote(m.group(1)), text[m.end():]
        prefixes, text = self.prefixes(text)
        low = text.lower()
        if low.startswith("load"):
            body = self.parse_load(text)
        elif low.startswith(("sql", "select")):
            body = {"kind": "sql", "sql": re.sub(r"^sql\s+", "", text, flags=re.I), "fields": None,
                    "distinct": False}
        else:
            raise Unsupported(f"'{text.split()[0] if text.split() else text}' statements are not supported")
        if body["kind"] == "preceding":
            self.pending.append((body, original, label, prefixes))
            return
        chain = [p for p in self.pending]
        self.pending = []
        # The label and prefixes of a preceding-load stack sit on the top (first) statement
        if chain:
            label = chain[0][2] or label
            prefixes = chain[0][3] or prefixes
        source_text = "\n".join([c[1] for c in chain] + [original]) + ";"
        t = QTable(self.unique_name(label or "Table"), source=source_text, security=self.section_access)
        try:
            self.build_source(t, body)
            for layer in reversed(chain):
                self.apply_load(t, layer[0])
        except Unsupported as exc:
            if not t.columns:
                raise
            t.review(f"Could not convert: {exc}", MANUAL)
        if not label:
            t.name = self.unique_name("Section Access" if t.security else t.origin or "Table")
        if self.control_depth:
            t.review("This LOAD sits inside an IF, FOR or SUB block; it was migrated as if it ran once.")
        self.place(t, prefixes, body)

    def prefixes(self, text):
        out = {}
        while True:
            m = re.match(r"^(noconcatenate|buffer(?:\s*\([^)]*\))?|add(?:\s+only)?|replace(?:\s+only)?|merge\b[^;]*?(?=load|sql|select)|"
                         r"mapping|generic|distinct|first\s+\d+|sample\s+[\d.]+|"
                         r"concatenate(?:\s*\(([^)]*)\))?|(inner|left|right|outer)?\s*(join|keep)(?:\s*\(([^)]*)\))?|"
                         r"crosstable\s*\([^)]*\)|intervalmatch\s*\([^)]*\)|hierarchy\w*\s*\([^)]*\))\s*", text, flags=re.I)
            if not m:
                return out, text
            word = m.group(1).lower()
            if word.startswith("concatenate"):
                out["concatenate"] = unquote(m.group(2)) if m.group(2) else ""
            elif m.group(4):
                out[m.group(4).lower()] = ((m.group(3) or ("outer" if m.group(4).lower() == "join" else "inner")).lower(),
                                           unquote(m.group(5)) if m.group(5) else "")
            elif word.startswith(("crosstable", "intervalmatch", "hierarchy", "generic", "sample")):
                raise Unsupported(f"the {word.split('(')[0].strip().upper()} prefix; rebuild it with Unpivot or Merge in Power Query")
            elif word.startswith("first"):
                out["first"] = int(word.split()[1])
            elif word in ("mapping", "noconcatenate"):
                out[word] = True
            text = text[m.end():]

    def parse_load(self, text):
        text = text[4:].strip()
        distinct = False
        if re.match(r"^distinct\b", text, flags=re.I):
            distinct, text = True, text[8:].strip()
        pos = top_keyword(text, ("from", "resident", "inline", "autogenerate", "extension"))
        fields_text, rest = (text, "") if pos is None else (text[:pos[0]], text[pos[0]:])
        body = {"fields": parse_fields(fields_text), "distinct": distinct, "where": None, "group": None, "kind": "preceding"}
        if not rest:
            clause = top_keyword(fields_text, ("where", "while", "group"))
            if clause:
                body["fields"] = parse_fields(fields_text[:clause[0]])
                rest = fields_text[clause[0]:]
                self.tail(body, rest)
            return body
        word = pos[1]
        rest_after = rest[len(word):].strip()
        tail_pos = top_keyword(rest_after, ("where", "while", "group", "order"))
        src, tail = (rest_after, "") if tail_pos is None else (rest_after[:tail_pos[0]], rest_after[tail_pos[0]:])
        body["kind"] = word
        if word == "from":
            path, fmt = split_file_spec(src.strip())
            body["path"], body["format"] = path, parse_format(fmt, path)
        elif word == "resident":
            body["table"] = unquote(src.strip())
        elif word == "inline":
            m = re.match(r"^\s*(\[(?:[^\]]|\]\])*\]|\"(?:[^\"]|\"\")*\")\s*(\((.*)\))?\s*$", src, flags=re.S)
            if not m:
                raise Unsupported("INLINE data could not be read")
            data = m.group(1)[1:-1].replace("]]", "]")
            body["data"], body["format"] = data, parse_format(m.group(3) or "", "")
        elif word == "autogenerate":
            body["rows"] = src.strip()
        else:
            raise Unsupported("EXTENSION loads (server-side extensions)")
        self.tail(body, tail)
        return body

    @staticmethod
    def tail(body, tail):
        if not tail:
            return
        for word, text in split_clauses(tail):
            if word == "where":
                body["where"] = text
            elif word == "while":
                body["while"] = text
            elif word == "group":
                body["group"] = [unquote(x) for x in split_top(re.sub(r"^by\s+", "", text, flags=re.I))]

    # -- sources -------------------------------------------------------------------
    def build_source(self, t, body):
        kind = body["kind"]
        if kind == "from":
            self.file_source(t, body)
        elif kind == "resident":
            src = self.table(body["table"])
            if src is None:
                raise Unsupported(f"RESIDENT table '{body['table']}' is not loaded before this point")
            t.add("Source", src.text(2))
            t.columns, t.kinds, t.raw = list(src.columns), dict(src.kinds), set(src.raw)
            t.unique, t.open, t.generated, t.empty = set(src.unique), src.open, src.generated, src.empty
            t.hints = src.hints
            t.origin = src.name
            if src.generated:
                t.exprs = dict(src.exprs)
            if src.status != AUTO:
                t.review(f"It reads from '{src.name}', which needs review.")
        elif kind == "inline":
            self.inline_source(t, body)
        elif kind == "autogenerate":
            t.generated = True
            t.add("Source", "#table(type table [], {})")
            t.empty = True
            t.origin = "Generated"
        elif kind == "sql":
            self.sql_source(t, body)
            return
        self.apply_load(t, body)

    def folder(self, path):
        """Return (M expression for the file, file name)."""
        path = path.replace("\\", "/")
        m = re.match(r"^lib://([^/]+)/?(.*)$", path, flags=re.I)
        if m:
            lib, rel = m.group(1), m.group(2)
            info = self.app.connections.get(lib, {})
            directory = (info.get("connectionstring") or f"C:/Data/{lib}").replace("\\", "/")
            directory = re.sub(r"^.*?;path=", "", directory, flags=re.I).rstrip("/")
        else:
            directory, _, rel = path.rpartition("/")
            if re.match(r"^(https?|ftp)://", path, flags=re.I):
                return f"Web.Contents({m_str(path)})", PurePosixPath(path).name, PurePosixPath(path).name
            directory = directory or ""
        folders = self.out.folders
        param = folders.setdefault(directory, "DataFolder" if not folders else f"DataFolder{len(folders) + 1}")
        return f"File.Contents({param} & {m_str(rel)})", PurePosixPath(rel).name, rel

    def file_source(self, t, body):
        fmt, path = body["format"], body["path"]
        stem = PurePosixPath(path.replace("\\", "/")).stem
        t.origin = stem
        if fmt["kind"] == "qvd" and self.qvd_source(t, body, path):
            return
        if fmt["kind"] in ("qvd", "qvx"):
            t.empty = True
            t.add("Source", "#table(type table [], {})")
            t.review(f"Power BI cannot read {fmt['kind'].upper()} files ({PurePosixPath(path).name}). The table is empty: "
                     "point it at the database or files the QVD was made from.", MANUAL)
            self.columns_from_fields(t, body)
            return
        content, fname, _ = self.folder(path)
        sniffed = self.sniff(fname, fmt)
        if fmt["kind"] in ("txt", "csv"):
            delim = fmt.get("delimiter", ",")
            enc = fmt.get("encoding", 1252)
            t.add("Source", f"Csv.Document({content}, [Delimiter={m_str(delim)}, Encoding={enc}, QuoteStyle=QuoteStyle.Csv])")
        elif fmt["kind"] in ("ooxml", "biff"):
            sheet = fmt.get("table", "")
            if sheet:
                t.add("Source", f"Excel.Workbook({content}, null, true){{[Item={m_str(sheet)}, Kind=\"Sheet\"]}}[Data]")
            else:
                t.add("Source", f"Excel.Workbook({content}, null, true){{0}}[Data]")
                t.review("The sheet name is not in the script, so the first sheet is used.")
        else:
            t.empty = True
            t.add("Source", "#table(type table [], {})")
            t.review(f"'{fmt['kind']}' files are not converted. Add the source in Power Query.", MANUAL)
            self.columns_from_fields(t, body)
            return
        if fmt.get("header"):
            t.add("Skipped header lines", f"Table.Skip({t.last}, {fmt['header']})")
        if fmt.get("labels") == "embedded":
            t.add("Promoted headers", f"Table.PromoteHeaders({t.last}, [PromoteAllScalars=true])")
        sniffed_kinds = {}
        if sniffed:
            t.columns, sniffed_kinds, unique = sniffed
            t.kinds.update(sniffed_kinds)
            t.unique = unique
            t.raw = {c for c in t.columns}
        else:
            star = any(f["star"] for f in body["fields"])
            t.columns = [] if star else self.input_names(body)
            t.open = star
            t.raw = set(t.columns)
        if t.columns:
            # Types are decided later, once charts are read; the converter fills this step in
            token = f"__QLIK_TYPES_{len(self.out.slots) + 1}__"
            self.out.slots[token] = (t.hints, t.last, list(t.columns), dict(sniffed_kinds))
            t.add("Typed source", token)

    def qvd_source(self, t, body, path):
        """Read a QVD that came with the upload: real columns, types and keys, and a Parquet copy of the data."""
        data = self.app.data_files.get(PurePosixPath(path.replace("\\", "/")).name.lower())
        if data is None:
            return False
        try:
            parquet, header = to_parquet(data)
        except (QvdError, ValueError, MemoryError) as exc:
            t.review(f"The QVD file could not be read: {exc}", MANUAL)
            return False
        target = re.sub(r"\.qvd$", ".parquet", path, flags=re.I)
        content, fname, rel = self.folder(target)
        self.out.converted[rel] = parquet
        t.add("Source", f"Parquet.Document({content})")
        t.columns = header.columns
        t.kinds = {f.name: f.kind for f in header.fields}
        t.unique = header.unique
        t.raw = set()
        t.review(f"The QVD ({header.rows:,} rows) was converted to {fname}. Copy it from the download's "
                 f"'Converted data' folder into the data folder before refreshing.")
        made_by = [x.strip() for x in header.lineage if x and x.strip()]
        if made_by:
            t.review(f"Qlik made this QVD with: {made_by[-1][:300]}. Consider pointing Power BI at that source instead.")
        return True

    def input_names(self, body):
        """Fields a LOAD reads from its source, when the source does not tell us."""
        names = []
        for f in body["fields"]:
            if f["star"]:
                continue
            try:
                tree = Parser(f["expr"]).parse()
            except Unsupported:
                continue
            for n in fields_in(tree):
                n = f"Column{n[1:]}" if n.startswith("@") and n[1:].isdigit() else n
                if n not in names:
                    names.append(n)
        for clause in ("where",):
            if body.get(clause):
                try:
                    for n in fields_in(Parser(body[clause]).parse()):
                        if n not in names:
                            names.append(n)
                except Unsupported:
                    pass
        return names

    def columns_from_fields(self, t, body):
        if any(f["star"] for f in body["fields"]) if body.get("fields") else True:
            t.open = True
        t.columns = self.input_names(body) if body.get("fields") else []

    def sniff(self, fname, fmt):
        data = self.app.data_files.get(fname.lower())
        if not data or len(data) > SNIFF_LIMIT:
            return None
        try:
            if fmt["kind"] in ("txt", "csv"):
                text = data.decode("utf-8-sig", errors="replace")
                rows = list(csv.reader(io.StringIO(text), delimiter=fmt.get("delimiter", ",")))
                skip = int(fmt.get("header") or 0)
                rows = rows[skip:]
                if fmt.get("labels") == "embedded":
                    header, rows = rows[0], rows[1:]
                else:
                    header = [f"Column{i + 1}" for i in range(len(rows[0]) if rows else 0)]
            elif fmt["kind"] == "ooxml":
                from openpyxl import load_workbook
                wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
                ws = wb[fmt["table"]] if fmt.get("table") in wb.sheetnames else wb.worksheets[0]
                rows = [list(r) for r in ws.iter_rows(values_only=True)]
                header = [str(h) for h in rows[0]] if fmt.get("labels") == "embedded" else [f"Column{i + 1}" for i in range(len(rows[0]))]
                rows = rows[1:] if fmt.get("labels") == "embedded" else rows
            else:
                return None
        except Exception:
            return None
        kinds, unique = {}, set()
        for i, name in enumerate(header):
            values = [r[i] for r in rows if i < len(r) and r[i] not in (None, "")]
            kinds[name] = guess_kind(values)
            if values and len(set(map(str, values))) == len(values) and len(values) == len(rows):
                unique.add(name)
        return list(header), kinds, unique

    def inline_source(self, t, body):
        lines = [ln for ln in body["data"].strip("\n").split("\n") if ln.strip()]
        delim = body["format"].get("delimiter", ",")
        rows = list(csv.reader(lines, delimiter=delim, skipinitialspace=True))
        if body["format"].get("labels") == "no":
            header = [f"Column{i + 1}" for i in range(len(rows[0]))]
        else:
            header, rows = [h.strip() for h in rows[0]], rows[1:]
        rows = [[v.strip() for v in r] + [""] * (len(header) - len(r)) for r in rows]
        kinds = {h: guess_kind([r[i] for r in rows if r[i] != ""]) for i, h in enumerate(header)}
        cols = ", ".join(f"#{m_str(h)} = {'number' if kinds[h] == 'num' else 'text'}" for h in header)

        def value(v, kind):
            if v == "":
                return "null"
            return v if kind == "num" else m_str(v)
        data = ", ".join("{" + ", ".join(value(r[i], kinds[h]) for i, h in enumerate(header)) + "}" for r in rows)
        t.add("Source", f"#table(type table [{cols}], {{{data}}})")
        t.columns, t.origin = header, "Inline"
        t.kinds = {h: ("num" if k == "num" else "str") for h, k in kinds.items()}
        t.unique = {h for i, h in enumerate(header) if len({r[i] for r in rows}) == len(rows)}
        t.rows = [dict(zip(header, r)) for r in rows]

    def sql_source(self, t, body):
        sql = body["sql"].strip()
        source = self.db_source(sql, t)
        t.add("Source", source)
        fields = sql_columns(sql)
        t.origin = sql_table(sql) or "Query"
        if fields is None:
            t.open = True
            t.columns = []
        else:
            t.columns = fields
        # Database types are not known here; the converter sets them from how the fields are used
        t.raw = set(t.columns)

    def db_source(self, sql, t):
        conn = self.conn or {}
        if not conn:
            t.review("No CONNECT statement comes before this SELECT. Set the database in Power Query.", MANUAL)
            return f"Odbc.Query(\"dsn=YOUR_DSN\", {m_str(sql)})"
        cs = conn.get("connectionstring", "")
        kind = (conn.get("type", "") + " " + cs + " " + conn.get("name", "")).lower()
        keys = dict((k.strip().lower(), v.strip().strip("'\"")) for k, _, v in
                    (p.partition("=") for p in re.split(r";", cs)) if v)
        server = keys.get("data source") or keys.get("server") or keys.get("host") or keys.get("hostname") or ""
        db = keys.get("initial catalog") or keys.get("database") or keys.get("db") or ""
        q = m_str(sql).replace("\r", "").replace("\n", "#(lf)").replace("\t", "#(tab)")
        if server and ("sql server" in kind or "sqlserver" in kind or "sqloledb" in kind or "msoledbsql" in kind
                       or "sqlncli" in kind or "mssql" in kind):
            t.review("SQL statements run as native queries in Power BI; check that the SQL works on SQL Server as written.")
            return f"Sql.Database({m_str(server)}, {m_str(db)}, [Query={q}])"
        if server and ("postgres" in kind):
            return f"PostgreSQL.Database({m_str(server)}, {m_str(db)}, [Query={q}])"
        if server and "mysql" in kind:
            return f"MySQL.Database({m_str(server)}, {m_str(db)}, [Query={q}])"
        if server and "oracle" in kind:
            return f"Oracle.Database({m_str(server)}, [Query={q}])"
        if server and "snowflake" in kind:
            wh = keys.get("warehouse", "")
            t.review("Check the Snowflake warehouse and database names.")
            return (f"Value.NativeQuery(Snowflake.Databases({m_str(server)}, {m_str(wh)}){{[Name={m_str(db.upper())}]}}[Data], "
                    f"{q}, null, [EnableFolding=true])")
        dsn = keys.get("dsn") or conn.get("name") or "YOUR_DSN"
        t.review(f"The connection '{conn.get('name', '')}' was mapped to an ODBC data source (DSN) with the same name. "
                 "Create that DSN on the Power BI machine or switch to the native connector.")
        return f"Odbc.Query({m_str('dsn=' + dsn)}, {q})"

    # -- the field list of one LOAD -------------------------------------------------
    def apply_load(self, t, body):
        fields = body.get("fields")
        if fields is None:          # SQL without preceding load
            return
        cols = None if t.open else list(t.columns)
        if body.get("where"):
            tr = MTranslator(set(cols) if cols is not None else None, self.map_steps(t))
            try:
                cond, _ = tr.translate(body["where"])
                self.hint(t, tr)
                self.add_maps(t, tr)
                t.add("Filtered rows", f"Table.SelectRows({t.last}, each ({cond}) = true)")
                for n in tr.notes:
                    t.review(n)
            except Unsupported as exc:
                t.review(f"The WHERE clause was not applied: {exc}.", MANUAL)
        if body.get("while"):
            if not t.generated:
                t.review("WHILE was not applied.", MANUAL)
        if body.get("group"):
            return self.group_by(t, body, cols)
        star = any(f["star"] for f in fields)
        if t.generated:
            t.exprs = {f["alias"]: f["expr"] for f in fields if not f["star"]}
            t.columns = list(t.exprs)
            t.kinds = {}
            return
        out, computed, notes = [], [], []
        seen_sources = set()
        for f in fields:
            if f["star"]:
                if cols is not None:
                    out += [(c, c, None) for c in cols if c not in {o[0] for o in out}]
                continue
            src = f["expr"].strip()
            plain = re.fullmatch(NAME, src) and not re.fullmatch(r"\d+(\.\d+)?", src)
            name = unquote(src) if plain else None
            if name and name.startswith("@") and name[1:].isdigit():
                name = f"Column{name[1:]}"
            if plain and (cols is None or name in cols) and name not in seen_sources:
                seen_sources.add(name)
                out.append((f["alias"], name, None))
                if f["alias"] != name:
                    self.out.renamed.setdefault(name, set()).add(f["alias"])
                continue
            tr = MTranslator(set(cols) if cols is not None else None, self.map_steps(t))
            try:
                code, kind = tr.translate(src)
            except Unsupported as exc:
                if t.open or cols is None:
                    t.review(f"'{f['alias']}' could not be converted: {exc}. It is left empty.", MANUAL)
                    code, kind = "null", "any"
                else:
                    t.review(f"'{f['alias']}' could not be converted: {exc}. It is left empty.", MANUAL)
                    code, kind = "null", "any"
            else:
                self.hint(t, tr)
                self.add_maps(t, tr)
                for n in tr.notes:
                    t.review(n)
                if tr.used and t.open:
                    t.raw |= tr.used - set(t.columns)
            tmp = f"__{len(computed) + 1}"
            computed.append((tmp, code, kind))
            out.append((f["alias"], tmp, kind))
        for tmp, code, kind in computed:
            mtype = f", {M_TYPE[kind]}" if kind in M_TYPE else ""
            t.add(f"Added {tmp}", f"Table.AddColumn({t.last}, {m_str(tmp)}, each {code}{mtype})")
        if star and cols is None:
            renames = [(src, alias) for alias, src, _ in out if src != alias]
            if renames:
                t.add("Renamed columns", f"Table.RenameColumns({t.last}, {{{', '.join(f'{{{m_str(a)}, {m_str(b)}}}' for a, b in renames)}}}, MissingField.Ignore)")
            new_cols = [alias for alias, _, _ in out]
            t.columns = list(dict.fromkeys(t.columns + new_cols))
            t.open = True
        else:
            t.add("Selected columns", f"Table.SelectColumns({t.last}, {{{', '.join(m_str(src) for _, src, _ in out)}}})")
            renames = [(src, alias) for alias, src, _ in out if src != alias]
            if renames:
                t.add("Renamed columns", f"Table.RenameColumns({t.last}, {{{', '.join(f'{{{m_str(a)}, {m_str(b)}}}' for a, b in renames)}}})")
            t.columns = [alias for alias, _, _ in out]
            t.open = False
        kinds, raw, unique = {}, set(), set()
        for alias, src, kind in out:
            if kind is None:
                if src in t.kinds:
                    kinds[alias] = t.kinds[src]
                if src in t.raw or cols is None:
                    raw.add(alias)
                if src in t.unique:
                    unique.add(alias)
            elif kind != "any":
                kinds[alias] = kind
        if star and cols is None:
            kinds = {**t.kinds, **kinds}
            raw |= t.raw
        t.kinds, t.raw, t.unique = kinds, raw, unique
        if body.get("distinct"):
            t.add("Distinct rows", f"Table.Distinct({t.last})")
            if len(t.columns) == 1:
                t.unique.add(t.columns[0])

    def group_by(self, t, body, cols):
        keys = body["group"]
        aggs, outs = [], []
        functions = {"sum": ("List.Sum", "num"), "count": ("List.Count", "num"), "min": ("List.Min", None),
                     "max": ("List.Max", None), "avg": ("List.Average", "num"), "only": ("List.First", None),
                     "concat": ("Text.Combine", "str")}
        for f in body["fields"]:
            expr = f["expr"].strip()
            if unquote(expr) in keys:
                outs.append((f["alias"], unquote(expr)))
                continue
            try:
                tree = Parser(expr).parse()
            except Unsupported as exc:
                raise Unsupported(f"GROUP BY field '{f['alias']}': {exc}") from None
            if not (tree[0] == "call" and tree[1] in functions and tree[2] and tree[2][0][0] == "field"
                    and not tree[3]["set"]):
                raise Unsupported(f"GROUP BY field '{f['alias']}' is not a simple Sum/Count/Min/Max/Avg of one field")
            fn, kind = functions[tree[1]]
            field_name = tree[2][0][1]
            if tree[1] in ("sum", "avg"):
                t.hints.setdefault(field_name, "num")
            values = f"List.RemoveNulls({m_field(field_name)})"
            if tree[1] == "count" and tree[3]["distinct"]:
                code = f"List.Count(List.Distinct({values}))"
            elif tree[1] == "concat":
                sep = tree[2][1][1] if len(tree[2]) > 1 and tree[2][1][0] == "str" else ""
                code = f"Text.Combine(List.Transform({values}, Text.From), {m_str(sep)})"
            else:
                code = f"{fn}({values})"
            mtype = M_TYPE.get(kind or t.kinds.get(field_name, ""), "type any")
            aggs.append(f"{{{m_str(f['alias'])}, each {code}, {mtype}}}")
            outs.append((f["alias"], f["alias"]))
        t.add("Grouped rows", f"Table.Group({t.last}, {{{', '.join(m_str(k) for k in keys)}}}, {{{', '.join(aggs)}}})")
        renames = [(src, alias) for alias, src in outs if src != alias]
        if renames:
            t.add("Renamed columns", f"Table.RenameColumns({t.last}, {{{', '.join(f'{{{m_str(a)}, {m_str(b)}}}' for a, b in renames)}}})")
        t.columns = [alias for alias, _ in outs]
        kinds, raw = {}, set()
        sums = {f["alias"] for f in body["fields"] if re.match(r"^\s*(sum|count|avg)\s*\(", f["expr"], flags=re.I)}
        for a, src in outs:
            if a in sums:
                kinds[a] = "num"
            elif src in t.kinds:
                kinds[a] = t.kinds[src]
            else:
                raw.add(a)
        t.kinds, t.raw = kinds, raw
        t.open = False
        if len(keys) == 1:
            t.unique = {a for a, s in outs if s == keys[0]}

    @staticmethod
    def hint(t, tr):
        for name, kind in tr.hints.items():
            if t.hints.get(name) != "str":
                t.hints[name] = kind

    def map_steps(self, t):
        return {name: m_step(f"Map {m.name}") for name, m in self.maps.items()}

    def add_maps(self, t, tr):
        """Put each mapping table used by ApplyMap() at the top of the query, as a lookup record."""
        for key in sorted(tr.used_maps):
            m = self.maps[key]
            step = f"Map {m.name}"
            if any(s.name == step for s in t.steps):
                continue
            k, v = m.columns[0], m.columns[1]
            body = (f"let\n            T = Table.Distinct({m.text(4)}, {{{m_str(k)}}})\n        in\n"
                    f"            Record.FromList(Table.Column(T, {m_str(v)}), List.Transform(Table.Column(T, {m_str(k)}), Text.From))")
            t.steps.insert(0, Step(step, body))

    # -- where the new table goes ------------------------------------------------------
    def place(self, t, prefixes, body):
        if prefixes.get("first"):
            t.add("Kept first rows", f"Table.FirstN({t.last}, {prefixes['first']})")
        if prefixes.get("mapping"):
            if len(t.columns) < 2:
                raise Unsupported("a mapping table needs two columns")
            t.mapping = True
            self.maps[t.name.lower()] = t
            self.out.tables.append(t)
            self.finding("Mapping table", t.name, t.status if t.status != AUTO else AUTO,
                         "Lookup used by ApplyMap()", " ".join(t.notes), t.source)
            return
        join = next(((k, v) for k, v in prefixes.items() if k in ("join", "keep")), None)
        if join:
            word, (how, target_name) = join
            target = self.table(target_name) if target_name else self.last_table
            if target is None:
                raise Unsupported(f"{word.upper()} target table is not loaded")
            if word == "keep":
                t.review(f"{how.title()} Keep was not applied: the table is loaded in full and linked by common fields.")
                return self.add_table(t)
            return self.join(target, t, how)
        target = None
        if "concatenate" in prefixes:
            target = self.table(prefixes["concatenate"]) if prefixes["concatenate"] else self.last_table
            if target is None:
                raise Unsupported("CONCATENATE target table is not loaded")
        elif not prefixes.get("noconcatenate"):
            target = next((x for x in self.out.tables if not x.dropped and not x.mapping and x.columns and
                           x.security == t.security and
                           not x.open and set(x.columns) == set(t.columns) and not t.open), None)
            if target is not None:
                target.review(f"Qlik added the rows of a later LOAD with the same fields to this table ({t.name}).")
        if target is not None:
            return self.concatenate(target, t)
        self.add_table(t)

    def add_table(self, t):
        self.out.tables.append(t)
        self.last_table = t

    def concatenate(self, target, t):
        if t.empty:
            target.review(f"Rows from '{t.name}' were not appended: {' '.join(t.notes)}", MANUAL)
            target.source += "\n" + t.source
            self.last_table = target
            return
        target.add(f"Appended {t.name}", f"Table.Combine({{{target.last}, {t.text(3)}}})")
        target.columns = list(dict.fromkeys(target.columns + t.columns))
        for c, k in t.kinds.items():
            if target.kinds.get(c, k) != k:
                target.kinds[c] = "str"
                target.review(f"'{c}' holds different kinds of values in the appended tables, so it is text.")
            else:
                target.kinds.setdefault(c, k)
        target.raw |= t.raw
        target.unique = set()
        target.open |= t.open
        target.empty = target.empty and t.empty
        for n in t.notes:
            target.review(n, t.status)
        target.source += "\n" + t.source
        target.review(f"Rows from '{t.name}' are appended (CONCATENATE).")
        self.last_table = target

    def join(self, target, t, how):
        if t.empty:
            target.review(f"Fields from '{t.name}' were not joined: {' '.join(t.notes)}", MANUAL)
            target.source += "\n" + t.source
            return
        if target.open or t.open:
            raise Unsupported("JOIN of a table whose columns are not listed (LOAD * or SELECT *)")
        keys = [c for c in t.columns if c in target.columns]
        if not keys:
            raise Unsupported("JOIN without common fields would make every combination of rows")
        if how in ("outer", "right"):
            raise Unsupported(f"{how.upper()} JOIN; Qlik merges the key columns, which needs a manual merge in Power Query")
        kind = {"left": "JoinKind.LeftOuter", "inner": "JoinKind.Inner"}[how]
        extra = [c for c in t.columns if c not in keys]
        keylist = "{" + ", ".join(m_str(k) for k in keys) + "}"
        target.add(f"Joined {t.name}", f"Table.NestedJoin({target.last}, {keylist}, {t.text(3)}, {keylist}, \"__join\", {kind})")
        target.add(f"Expanded {t.name}", f"Table.ExpandTableColumn({target.last}, \"__join\", "
                   f"{{{', '.join(m_str(c) for c in extra)}}})")
        target.columns += extra
        for c in extra:
            if c in t.kinds:
                target.kinds[c] = t.kinds[c]
            if c in t.raw:
                target.raw.add(c)
        target.unique = target.unique if how == "left" and set(keys) <= t.unique else set()
        for n in t.notes:
            target.review(n, t.status)
        target.source += "\n" + t.source
        target.review(f"Fields from '{t.name}' were joined in ({how.upper()} JOIN on {', '.join(keys)}). "
                      "If the key repeats in the joined table, rows are duplicated, as in Qlik.")
        self.last_table = target


# -- parsing helpers -----------------------------------------------------------------
def top_keyword(text, words):
    """(position, word) of the first keyword at bracket depth 0, or None."""
    depth, quote, i = 0, None, 0
    pattern = re.compile(r"\b(" + "|".join(words) + r")\b", re.I)
    while i < len(text):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"`[":
            quote = "]" if c == "[" else c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_.#$")):
            m = pattern.match(text, i)
            if m:
                return i, m.group(1).lower()
        i += 1
    return None


def split_clauses(text):
    out, rest = [], text
    while rest.strip():
        m = re.match(r"^\s*(where|while|group|order)\b", rest, flags=re.I)
        if not m:
            break
        word = m.group(1).lower()
        after = rest[m.end():]
        nxt = top_keyword(after, ("where", "while", "group", "order"))
        chunk, rest = (after, "") if nxt is None else (after[:nxt[0]], after[nxt[0]:])
        out.append((word, chunk.strip()))
    return out


def parse_fields(text):
    out = []
    for part in split_top(text):
        part = part.strip()
        if not part:
            continue
        if part == "*":
            out.append({"star": True, "expr": "*", "alias": "*"})
            continue
        m = None
        pos = None
        for match in re.finditer(r"\s+as\s+", part, flags=re.I):
            before = part[:match.start()]
            if balanced_text(before):
                pos = match
        if pos:
            expr, alias = part[:pos.start()], unquote(part[pos.end():].strip())
        else:
            expr, alias = part, unquote(part)
            if alias.startswith("@") and alias[1:].isdigit():
                alias = f"Column{alias[1:]}"
        out.append({"star": False, "expr": expr.strip(), "alias": alias})
    return out


def balanced_text(text):
    depth, quote = 0, None
    for c in text:
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"`[":
            quote = "]" if c == "[" else c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
    return depth == 0 and quote is None


def split_file_spec(text):
    if text.startswith("["):
        end = text.index("]")
        path, rest = text[1:end], text[end + 1:]
    elif text[:1] in "'\"":
        end = text.index(text[0], 1)
        path, rest = text[1:end], text[end + 1:]
    else:
        m = re.match(r"^(\S+?)(\s*\(.*)?$", text, flags=re.S)
        path, rest = m.group(1), m.group(2) or ""
    rest = rest.strip()
    fmt = rest[1:rest.rindex(")")] if rest.startswith("(") and ")" in rest else ""
    return path.strip(), fmt


def parse_format(spec, path):
    ext = PurePosixPath(path.replace("\\", "/")).suffix.lower().lstrip(".")
    out = {"kind": {"csv": "txt", "txt": "txt", "tsv": "txt", "tab": "txt", "xlsx": "ooxml", "xlsm": "ooxml",
                    "xls": "biff", "qvd": "qvd", "qvx": "qvx", "json": "json", "xml": "xml", "parquet": "parquet"}.get(ext, "txt"),
           "labels": "embedded" if ext not in ("csv", "txt", "tsv", "tab") else "no", "encoding": 1252}
    if ext in ("tsv", "tab"):
        out["delimiter"] = "\t"
    for part in split_top(spec):
        p = part.strip()
        low = p.lower()
        if low in ("txt", "ooxml", "biff", "qvd", "qvx", "xml", "json", "fix", "html", "kml", "parquet", "dif"):
            out["kind"] = low
        elif low == "embedded labels":
            out["labels"] = "embedded"
        elif low in ("no labels", "explicit labels"):
            out["labels"] = "no"
        elif low.startswith("delimiter is"):
            d = p[12:].strip()
            d = unquote(d) if d[:1] in "'\"" else d
            out["delimiter"] = {"\\t": "\t", "tab": "\t", "spaces": " ", "space": " "}.get(d.lower(), d)
        elif low.startswith("table is"):
            out["table"] = unquote(p[8:].strip())
        elif low.startswith("header is"):
            n = re.search(r"\d+", low)
            out["header"] = int(n.group()) if n else 0
        elif low in ("utf8", "utf-8") or "65001" in low:
            out["encoding"] = 65001
        elif low == "unicode" or "1200" in low:
            out["encoding"] = 1200
        elif low.startswith("codepage is"):
            n = re.search(r"\d+", low)
            out["encoding"] = int(n.group()) if n else 1252
    if out["kind"] == "txt" and spec and "labels" not in spec.lower():
        out["labels"] = "no"
    if out["kind"] == "txt" and not spec and ext in ("csv", "txt", "tsv", "tab"):
        out["labels"] = "embedded"
    out.setdefault("delimiter", ",")
    return out


def sql_columns(sql):
    m = re.match(r"^\s*select\s+(?:distinct\s+|top\s+\d+\s+)?(.*?)\s+from\s", sql, flags=re.I | re.S)
    if not m:
        return None
    cols = []
    for part in split_top(m.group(1)):
        p = part.strip()
        if p == "*" or p.endswith(".*"):
            return None
        alias = re.search(r"\s+as\s+(\S+)\s*$", p, flags=re.I)
        if alias:
            name = alias.group(1)
        elif re.fullmatch(r"[\w.\"\[\]`]+", p):
            name = p.split(".")[-1]
        else:
            tail = re.search(r"\s([\w\"\[\]`]+)\s*$", p)
            name = tail.group(1) if tail else p
        cols.append(unquote(name.strip()))
    return cols


def sql_table(sql):
    m = re.search(r"\bfrom\s+([\w.\"\[\]`]+)", sql, flags=re.I)
    return unquote(m.group(1).split(".")[-1]) if m else ""


def guess_kind(values):
    values = [str(v).strip() for v in values[:500] if str(v).strip() != ""]
    if not values:
        return "str"
    if all(re.fullmatch(r"-?\d+(\.\d+)?([eE][+-]?\d+)?", v) for v in values):
        return "num"
    if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}( 00:00:00)?", v) or re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", v) for v in values):
        return "date"
    return "str"


def read_script(app):
    return ScriptReader(app).run()
