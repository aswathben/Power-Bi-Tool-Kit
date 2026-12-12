"""Read a Tableau .twb/.twbx file into plain Python objects."""
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

USER_NS = "{http://www.tableausoftware.com/xml/user}"
MAX_XML_BYTES = 200 * 1024 * 1024
OBJECT_ID = "__tableau_internal_object_id__"
PILL_RE = re.compile(r"\[((?:[^\]]|\]\])*)\]\.(?:\[" + OBJECT_ID + r"\]\.)?\[((?:[^\]]|\]\])*)\]")


class WorkbookError(ValueError):
    """The file is not a Tableau workbook we can read."""


@dataclass
class Column:
    name: str                      # Tableau's internal name, without brackets
    caption: str = ""
    datatype: str = "string"
    role: str = "dimension"
    type: str = "nominal"
    hidden: bool = False
    format: str = ""
    semantic_role: str = ""
    folder: str = ""
    calc_class: str = ""           # "", tableau, bin, categorical-bin
    formula: str = ""
    calc_attrs: dict = field(default_factory=dict)
    bins: list = field(default_factory=list)      # [(label, [literal, ...])]
    has_aliases: bool = False
    is_numrec: bool = False
    # Physical columns only
    remote_name: str = ""
    parent: str = ""
    object_id: str = ""
    ordinal: int = 0
    physical: bool = False

    @property
    def label(self):
        return self.caption or self.name


@dataclass
class Parameter:
    name: str
    caption: str
    datatype: str
    value: str
    domain: str
    members: list
    range: dict


@dataclass
class Datasource:
    name: str
    caption: str
    connections: dict = field(default_factory=dict)   # id -> attributes
    relation: object = None                           # physical relation (no object graph)
    objects: list = field(default_factory=list)       # [(id, caption, relation element)]
    relationships: list = field(default_factory=list)
    columns: dict = field(default_factory=dict)
    sets: list = field(default_factory=list)
    filters: list = field(default_factory=list)
    hierarchies: list = field(default_factory=list)
    has_extract: bool = False

    @property
    def label(self):
        return self.caption or self.name


@dataclass
class Pill:
    ds: str
    column: str
    derivation: str = "None"
    kind: str = "nominal"          # nominal, ordinal, quantitative
    table_calc: str = ""
    calc_order: str = ""


@dataclass
class Filter:
    cls: str
    pill: Pill
    members: list = field(default_factory=list)
    exclude: bool = False
    minimum: str = ""
    maximum: str = ""
    is_all: bool = False
    is_action: bool = False
    unsupported: str = ""


@dataclass
class Worksheet:
    name: str
    rows: list = field(default_factory=list)
    cols: list = field(default_factory=list)
    mark: str = "Automatic"
    axis_marks: dict = field(default_factory=dict)    # (ds, instance) -> mark
    encodings: dict = field(default_factory=dict)     # color/size/text/... -> [Pill]
    filters: list = field(default_factory=list)
    measure_values: list = field(default_factory=list)
    uses_measure_values: bool = False
    generated_geo: bool = False
    sort: tuple = None                                # (dimension pill, measure pill, direction)
    datasources: list = field(default_factory=list)
    has_reference_lines: bool = False
    has_trend_lines: bool = False


@dataclass
class Zone:
    kind: str
    x: float
    y: float
    w: float
    h: float
    name: str = ""
    param: str = ""
    text: str = ""


@dataclass
class Dashboard:
    name: str
    width: int
    height: int
    zones: list
    is_story: bool = False


@dataclass
class Action:
    caption: str
    kind: str
    source: str


@dataclass
class Workbook:
    name: str
    version: str
    datasources: dict
    parameters: dict
    worksheets: list
    dashboards: list
    actions: list
    packaged_files: list


def strip_brackets(name):
    name = (name or "").strip().replace(f"[{OBJECT_ID}].", "")
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    return name.replace("]]", "]")


def _normalise_tags(elem):
    """Resolve Tableau's feature-flag tags (_.fcp.Feature.true...tag)."""
    for child in list(elem):
        if child.tag.startswith("_.fcp."):
            flag, _, tag = child.tag.partition("...")
            if flag.endswith(".false"):
                elem.remove(child)
                continue
            child.tag = tag
        _normalise_tags(child)
    for key in [k for k in elem.attrib if k.startswith("_.fcp.")]:
        flag, _, attr = key.partition("...")
        value = elem.attrib.pop(key)
        if flag.endswith(".true"):
            elem.set(attr, value)


def _load_xml(data, filename):
    packaged = []
    if filename.lower().endswith(".twbx"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                packaged = [i.filename for i in archive.infolist() if not i.is_dir()]
                inner = [i for i in archive.infolist() if i.filename.lower().endswith(".twb")]
                if not inner:
                    raise WorkbookError("The .twbx file does not contain a .twb workbook.")
                if inner[0].file_size > MAX_XML_BYTES:
                    raise WorkbookError("The workbook inside the .twbx file is too large.")
                data = archive.read(inner[0])
        except zipfile.BadZipFile as exc:
            raise WorkbookError("This .twbx file is damaged or is not a zip package.") from exc
    if len(data) > MAX_XML_BYTES:
        raise WorkbookError("The workbook is too large.")
    # Tableau never writes a DTD. Refusing one blocks entity-expansion attacks,
    # and parsing the decoded text means the check cannot be dodged by encoding.
    try:
        encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        text = data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise WorkbookError("The workbook is not valid UTF-8 or UTF-16 text.") from exc
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise WorkbookError("The workbook contains a DTD, which Tableau files never do.")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise WorkbookError(f"The workbook is not valid XML: {exc}") from exc
    if root.tag != "workbook":
        raise WorkbookError("This XML file is not a Tableau workbook.")
    _normalise_tags(root)
    return root, [p for p in packaged if not p.lower().endswith(".twb")]


def _column(elem, folders):
    name = strip_brackets(elem.get("name"))
    col = Column(
        name=name,
        caption=elem.get("caption", ""),
        datatype=elem.get("datatype", "string"),
        role=elem.get("role", "dimension"),
        type=elem.get("type", "nominal"),
        hidden=elem.get("hidden") == "true",
        format=elem.get("default-format", ""),
        semantic_role=elem.get("semantic-role", ""),
        folder=folders.get(name, ""),
        has_aliases=elem.find("aliases") is not None,
        is_numrec=elem.get(USER_NS + "auto-column") == "numrec" or name == "Number of Records",
    )
    calc = elem.find("calculation")
    if calc is not None:
        col.calc_class = calc.get("class", "tableau")
        col.formula = calc.get("formula", "")
        col.calc_attrs = dict(calc.attrib)
        col.bins = [(b.get("value", ""), [v.text or "" for v in b.findall("value")])
                    for b in calc.findall("bin")]
    return col


def _datasource(elem):
    ds = Datasource(name=elem.get("name", ""), caption=elem.get("caption", ""))
    ds.has_extract = elem.find("extract") is not None
    folders = {}
    for folder in elem.iter("folder"):
        for item in folder.findall("folder-item"):
            folders[strip_brackets(item.get("name"))] = folder.get("name", "")

    conn = elem.find("connection")
    if conn is not None:
        for named in conn.findall("./named-connections/named-connection"):
            inner = named.find("connection")
            if inner is not None:
                ds.connections[named.get("name")] = dict(inner.attrib)
        if not ds.connections:
            ds.connections[""] = dict(conn.attrib)
        ds.relation = conn.find("relation")
        remap = {}
        for m in conn.findall("./cols/map"):
            remap[m.get("value")] = strip_brackets(m.get("key"))
        for rec in conn.findall("./metadata-records/metadata-record[@class='column']"):
            name = strip_brackets(rec.findtext("local-name"))
            ds.columns[name] = Column(
                name=name, datatype=rec.findtext("local-type") or "string", physical=True,
                remote_name=rec.findtext("remote-name") or name,
                parent=strip_brackets(rec.findtext("parent-name")),
                object_id=strip_brackets(rec.findtext("object-id")),
                ordinal=int(rec.findtext("ordinal") or 0))
        # Columns listed on the relation but missing from the metadata
        if ds.relation is not None:
            for rel in ds.relation.iter("relation"):
                for c in rel.findall("./columns/column"):
                    parent, remote = rel.get("name", ""), c.get("name", "")
                    if any(x.parent == parent and x.remote_name == remote for x in ds.columns.values()):
                        continue
                    name = remap.get(f"[{parent}].[{remote}]", remote)
                    if name not in ds.columns:
                        ds.columns[name] = Column(
                            name=name, datatype=c.get("datatype", "string"), physical=True,
                            remote_name=remote, parent=parent, ordinal=int(c.get("ordinal") or 0))

    for c in elem.findall("column"):
        new = _column(c, folders)
        old = ds.columns.get(new.name)
        if old is not None and old.physical and not new.calc_class:
            new.physical, new.remote_name, new.parent = True, old.remote_name, old.parent
            new.object_id, new.ordinal = old.object_id, old.ordinal
        ds.columns[new.name] = new
    for name, col in ds.columns.items():
        col.folder = col.folder or folders.get(name, "")

    graph = elem.find("object-graph")
    if graph is not None:
        for obj in graph.findall("./objects/object"):
            props = [p for p in obj.findall("properties") if not p.get("context")]
            rel = props[0].find("relation") if props else None
            if rel is not None:
                ds.objects.append((obj.get("id"), obj.get("caption") or obj.get("id"), rel))
        for rel in graph.findall("./relationships/relationship"):
            first, second = rel.find("first-end-point"), rel.find("second-end-point")
            if first is not None and second is not None:
                ds.relationships.append({
                    "expression": rel.find("expression"),
                    "first": first.get("object-id"), "second": second.get("object-id"),
                    "first_unique": first.get("unique-key") == "true",
                    "second_unique": second.get("unique-key") == "true"})

    for group in elem.findall("group"):
        name = strip_brackets(group.get("name"))
        if not re.match(r"(Action|Tooltip|Exclusions) \(", name):
            ds.sets.append(group.get("caption") or name)
    for path in elem.findall("./drill-paths/drill-path"):
        ds.hierarchies.append((path.get("name", "Hierarchy"),
                               [strip_brackets(f.text) for f in path.findall("field")]))
    ds.filters = [_filter(f, {}) for f in elem.findall("filter")]
    return ds


def _pill(ds, instance, instances):
    known = instances.get((ds, instance))
    if known:
        return known
    parts = instance.split(":")
    if len(parts) >= 3:
        kind = {"qk": "quantitative", "ok": "ordinal"}.get(parts[-1], "nominal")
        codes = {"sum": "Sum", "avg": "Avg", "cnt": "Count", "ctd": "CountD", "min": "Min",
                 "max": "Max", "med": "Median", "usr": "User", "attr": "Attribute", "yr": "Year",
                 "qr": "Quarter", "mn": "Month", "dy": "Day", "wk": "Week", "tyr": "Year-Trunc",
                 "tqr": "Quarter-Trunc", "tmn": "Month-Trunc", "twk": "Week-Trunc", "tdy": "Day-Trunc"}
        return Pill(ds, ":".join(parts[1:-1]), codes.get(parts[0], "None"), kind)
    return Pill(ds, instance)


def find_pills(text, instances):
    return [_pill(a.replace("]]", "]"), b.replace("]]", "]"), instances)
            for a, b in PILL_RE.findall(text or "")]


def _filter(elem, instances):
    pills = find_pills(elem.get("column"), instances)
    pill = pills[0] if pills else Pill("", strip_brackets(elem.get("column")))
    flt = Filter(cls=elem.get("class", ""), pill=pill)
    flt.is_action = pill.column.startswith(("Action (", "Tooltip ("))
    if flt.cls == "quantitative":
        flt.minimum, flt.maximum = elem.findtext("min") or "", elem.findtext("max") or ""
        flt.is_all = not (flt.minimum or flt.maximum)
    elif flt.cls == "categorical":
        top = elem.find("groupfilter")
        if top is None:
            flt.is_all = True
        else:
            _read_groupfilter(top, flt)
    else:
        flt.unsupported = f"{flt.cls or 'unknown'} filter"
    return flt


def _read_groupfilter(node, flt):
    func = node.get("function")
    if func == "member":
        flt.members.append(node.get("member", ""))
    elif func == "union":
        for child in node.findall("groupfilter"):
            if child.get("function") not in ("member", "union"):
                flt.unsupported = f"{child.get('function')} filter"
            _read_groupfilter(child, flt)
    elif func == "level-members":
        flt.is_all = True
    elif func == "except":
        children = node.findall("groupfilter")
        if len(children) == 2 and children[0].get("function") == "level-members":
            flt.exclude = True
            _read_groupfilter(children[1], flt)
        else:
            flt.unsupported = "nested exclude filter"
    else:
        flt.unsupported = {"end": "top N filter", "order": "top N filter", "filter": "condition filter",
                           "range": "member range filter"}.get(func, f"{func} filter")


def _worksheet(elem, datasources):
    ws = Worksheet(name=elem.get("name", ""))
    table = elem.find("table")
    if table is None:
        return ws
    view = table.find("view")
    instances = {}
    for dep in (view.findall("datasource-dependencies") if view is not None else []):
        ds_name = dep.get("datasource")
        if ds_name != "Parameters":
            ws.datasources.append(ds_name)
        for c in dep.findall("column"):
            ds = datasources.get(ds_name)
            name = strip_brackets(c.get("name"))
            if ds is not None and name not in ds.columns:
                ds.columns[name] = _column(c, {})
        for ci in dep.findall("column-instance"):
            calcs = ci.findall("table-calc")
            calc = calcs[0] if calcs else None
            instances[(ds_name, strip_brackets(ci.get("name")))] = Pill(
                ds=ds_name, column=strip_brackets(ci.get("column")),
                derivation=ci.get("derivation", "None"), kind=ci.get("type", "nominal"),
                table_calc="" if calc is None else "Nested" if len(calcs) > 1 else calc.get("type", "Custom"),
                calc_order=calc.get("ordering-type", "") if calc is not None else "")

    rows, cols = table.findtext("rows") or "", table.findtext("cols") or ""
    ws.generated_geo = "(generated)" in rows + cols
    ws.uses_measure_values = "Multiple Values" in rows + cols or "Measure Names" in rows + cols

    def keep(pills):
        return [p for p in pills if "(generated)" not in p.column
                and p.column not in (":Measure Names", "Multiple Values")]
    ws.rows, ws.cols = keep(find_pills(rows, instances)), keep(find_pills(cols, instances))

    for i, pane in enumerate(table.findall("./panes/pane")):
        mark = pane.find("mark")
        mark_class = mark.get("class", "Automatic") if mark is not None else "Automatic"
        axis = pane.get("y-axis-name") or pane.get("x-axis-name")
        if i == 0:
            ws.mark = mark_class
        if axis:
            for p in find_pills(axis, instances):
                ws.axis_marks[(p.ds, p.column, p.derivation)] = mark_class
        for enc in pane.findall("./encodings/*"):
            if "Multiple Values" in enc.get("column", ""):
                ws.uses_measure_values = True
            for p in keep(find_pills(enc.get("column"), instances)):
                bucket = ws.encodings.setdefault(enc.tag, [])
                if p not in bucket:
                    bucket.append(p)
        if pane.find("trendline") is not None:
            ws.has_trend_lines = True
    ws.has_reference_lines = table.find(".//reference-line") is not None
    ws.has_trend_lines = ws.has_trend_lines or table.find(".//trend-line") is not None

    if view is not None:
        for f in view.findall("filter"):
            if ":Measure Names" in (f.get("column") or ""):
                for node in f.iter("groupfilter"):
                    ws.measure_values += keep(find_pills((node.get("member") or "").strip('"'), instances))
                continue
            ws.filters.append(_filter(f, instances))
        sort = view.find("computed-sort")
        if sort is not None:
            a, b = find_pills(sort.get("column"), instances), find_pills(sort.get("using"), instances)
            if a and b:
                ws.sort = (a[0], b[0], "Descending" if sort.get("direction") == "DESC" else "Ascending")
    return ws


def _dashboard(elem):
    size = elem.find("size")
    attrs = size.attrib if size is not None else {}
    width = int(attrs.get("maxwidth") or attrs.get("minwidth") or 1280)
    height = int(attrs.get("maxheight") or attrs.get("minheight") or 720)
    zones = []
    for z in elem.findall("./zones//zone"):
        kind = z.get("type-v2") or z.get("type") or ("sheet" if z.get("name") else "")
        if not kind or kind.startswith("layout-"):
            continue
        text = "".join(r.text or "" for r in z.findall(".//run")).replace("Æ", "").strip()
        zones.append(Zone(kind, *(float(z.get(k) or 0) / 100000 for k in "xywh"),
                          name=z.get("name", ""), param=z.get("param", ""), text=text))
    return Dashboard(elem.get("name", ""), width, height, zones, elem.get("type") == "storyboard")


def parse_workbook(data, filename):
    root, packaged = _load_xml(data, filename)
    datasources, parameters = {}, {}
    for elem in root.findall("./datasources/datasource"):
        if elem.get("name") == "Parameters":
            for c in elem.findall("column"):
                rng = c.find("range")
                name = strip_brackets(c.get("name"))
                parameters[name] = Parameter(
                    name=name, caption=c.get("caption") or name, datatype=c.get("datatype", "string"),
                    value=c.get("value", ""), domain=c.get("param-domain-type", "all"),
                    members=[m.get("value", "") for m in c.findall("./members/member")],
                    range=dict(rng.attrib) if rng is not None else {})
            continue
        ds = _datasource(elem)
        datasources[ds.name] = ds
    worksheets = [_worksheet(w, datasources) for w in root.findall("./worksheets/worksheet")]
    actions = []
    for a in root.findall("./actions/*"):
        command = a.find("command")
        kind = command.get("command", "") if command is not None else a.tag
        source = a.find("source")
        actions.append(Action(a.get("caption") or a.get("name") or a.tag, kind,
                              source.get("worksheet") or source.get("dashboard") or "" if source is not None else ""))
    return Workbook(
        name=re.sub(r"\.twbx?$", "", filename, flags=re.I), version=root.get("version", ""),
        datasources=datasources, parameters=parameters, worksheets=worksheets,
        dashboards=[_dashboard(d) for d in root.findall("./dashboards/dashboard")],
        actions=actions, packaged_files=packaged)
