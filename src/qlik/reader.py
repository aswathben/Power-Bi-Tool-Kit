"""Layer 1 input: read a Qlik Sense app into plain Python objects.

Accepted inputs
- .zip of an unbuild folder made by `qlik app unbuild` or `corectl unbuild`
  (script.qvs, measures.json, dimensions.json, variables.json, objects/*.json, connections.yml)
- .qvs or .txt load script on its own
- .qvf: only the load script and title can be recovered; sheets are stored in a binary format
"""
import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import PurePosixPath

MAX_FILE = 200 * 1024 * 1024
MAX_TOTAL = 500 * 1024 * 1024
DATA_EXT = (".csv", ".txt", ".tsv", ".tab", ".xlsx", ".xls", ".qvd")


class QlikError(ValueError):
    pass


@dataclass
class QlikApp:
    name: str
    script: str = ""
    variables: list = field(default_factory=list)       # [{name, definition, comment}]
    dimensions: list = field(default_factory=list)      # master dimensions (raw JSON)
    measures: list = field(default_factory=list)        # master measures (raw JSON)
    objects: list = field(default_factory=list)         # sheets, master objects, stories (raw JSON)
    connections: dict = field(default_factory=dict)     # name -> {connectionstring, type}
    data_files: dict = field(default_factory=dict)      # file name (lower case) -> bytes, if shipped in the zip
    kind: str = "unbuild"                               # unbuild | script | qvf
    notes: list = field(default_factory=list)

    @property
    def sheets(self):
        return [o for o in self.objects if o.get("type") == "sheet"]

    def coverage(self, plan):
        """Used by the validator: everything we read must appear in the findings."""
        reported = {(f.area, f.item) for f in plan.findings}
        missing = [f"Sheet '{s['title']}' is not in the report" for s in self.sheets if ("Sheet", s["title"]) not in reported]
        missing += [f"Master measure '{title(m)}' is not in the report" for m in self.measures
                    if ("Master measure", title(m)) not in reported]
        missing += [f"Master dimension '{title(d)}' is not in the report" for d in self.dimensions
                    if ("Master dimension", title(d)) not in reported]
        charts = sum(len(s["children"]) for s in self.sheets)
        listed = sum(1 for f in plan.findings if f.area == "Visual")
        if listed < charts:
            missing.append(f"{charts - listed} chart(s) are not in the report")
        return missing, f"{len(self.sheets)} sheets, {charts} charts, {len(plan.findings)} items listed"


def title(item):
    for path in (("qMeta", "title"), ("qMetaDef", "title"), ("qMeasure", "qLabel"), ("qDim", "title"),
                 ("qMeasure", "title"), ("qInfo", "qId")):
        node = item
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, str) and node.strip():
            return node.strip()
    return "Untitled"


def text_of(value):
    """Qlik titles can be plain strings or {qStringExpression: {qExpr: ...}}."""
    if isinstance(value, dict):
        expr = (value.get("qStringExpression") or {}).get("qExpr", "")
        return expr
    return value if isinstance(value, str) else ""


# -- entry point -------------------------------------------------------------
def read_app(data, filename, extra_files=()):
    """extra_files: (name, bytes) pairs uploaded separately, such as QVD, CSV or Excel files."""
    app = _read_app(data, filename)
    for name, content in extra_files:
        app.data_files[PurePosixPath(name).name.lower()] = content
    return app


def _read_app(data, filename):
    name, ext = PurePosixPath(filename).stem, PurePosixPath(filename).suffix.lower()
    if ext in (".qvs", ".txt"):
        return QlikApp(name, script=decode(data), kind="script")
    if ext == ".qvf":
        return read_qvf(data, name)
    if ext == ".zip":
        return read_unbuild(data, name)
    raise QlikError("Upload a .zip of a qlik-cli unbuild folder, a .qvs load script or a .qvf file.")


def decode(data):
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(enc)
            if enc != "utf-16" or text.count("\x00") == 0:
                return text
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


# -- unbuild folders ---------------------------------------------------------
def read_unbuild(data, name):
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise QlikError("The file is not a valid zip.") from exc
    files, total = {}, 0
    for info in archive.infolist():
        if info.is_dir() or "__MACOSX" in info.filename or PurePosixPath(info.filename).name.startswith("."):
            continue
        if info.file_size > MAX_FILE:
            raise QlikError(f"{info.filename} is larger than 200 MB.")
        total += info.file_size
        if total > MAX_TOTAL:
            raise QlikError("The zip expands to more than 500 MB.")
        files[info.filename] = archive.read(info)
    scripts = sorted((p for p in files if p.lower().endswith(".qvs")), key=lambda p: (p.count("/"), p))
    jsons = [p for p in files if p.lower().endswith(".json")]
    if not scripts and not jsons:
        raise QlikError("The zip has no script.qvs or JSON files. Export the app with `qlik app unbuild` and zip the folder.")
    root = str(PurePosixPath(scripts[0]).parent) if scripts else common_root(jsons)
    root = "" if root == "." else root + "/"

    def get(rel):
        return files.get(root + rel)

    def load_json(path):
        try:
            return json.loads(decode(files[path]))
        except ValueError as exc:
            raise QlikError(f"{path} is not valid JSON ({exc}).") from exc

    app = QlikApp(name)
    app.script = decode(get("script.qvs") or files[scripts[0]]) if scripts else ""
    props = get("app-properties.json")
    if props:
        app.name = title(json.loads(decode(props))) if title(json.loads(decode(props))) != "Untitled" else name
    for key, target in (("measures.json", app.measures), ("dimensions.json", app.dimensions)):
        if get(key):
            target.extend(as_list(load_json(root + key)))
    # corectl also allows one file per item in m/ and d/ folders
    for path in sorted(files):
        rel = path[len(root):]
        if not path.startswith(root) or not rel.endswith(".json"):
            continue
        if rel.startswith(("measures/", "m/")):
            app.measures.extend(as_list(load_json(path)))
        elif rel.startswith(("dimensions/", "d/")):
            app.dimensions.extend(as_list(load_json(path)))
    if get("variables.json"):
        for v in as_list(load_json(root + "variables.json")):
            if v.get("qName"):
                app.variables.append({"name": v["qName"], "definition": str(v.get("qDefinition", "")),
                                      "comment": v.get("qComment", "")})
    raw_objects = []
    for path in sorted(files):
        rel = path[len(root):] if path.startswith(root) else path
        if rel in ("objects.json",) or rel.startswith(("objects/", "o/")) and rel.endswith(".json"):
            raw_objects.extend(as_list(load_json(path)))
    app.objects = flatten_objects(raw_objects)
    if get("connections.yml"):
        app.connections = parse_connections(decode(get("connections.yml")))
    for path, content in files.items():
        if path.lower().endswith(DATA_EXT) and not path.lower().endswith(".qvs"):
            app.data_files.setdefault(PurePosixPath(path).name.lower(), content)
    if not app.script:
        app.notes.append("The export has no load script, so the data model is built from the charts only.")
    return app


def common_root(paths):
    parts = [PurePosixPath(p).parts[:-1] for p in paths]
    out = []
    for level in zip(*parts):
        if len(set(level)) != 1 or level[0] in ("objects", "o", "m", "d", "measures", "dimensions"):
            break
        out.append(level[0])
    return "/".join(out) or "."


def as_list(doc):
    if isinstance(doc, list):
        return [d for d in doc if isinstance(d, dict)]
    return [doc] if isinstance(doc, dict) else []


def props_of(obj):
    """Unbuild files either wrap properties in qProperty (with qChildren) or are the properties themselves."""
    if "qProperty" in obj:
        return obj["qProperty"], obj.get("qChildren", [])
    return obj, obj.get("qChildren", [])


def flatten_objects(raw):
    """Turn property trees into {id, type, title, props, children[]}."""
    out, by_id = [], {}
    for obj in raw:
        props, kids = props_of(obj)
        info = props.get("qInfo", {})
        item = {"id": info.get("qId", ""), "type": info.get("qType", ""), "props": props,
                "title": text_of(props.get("qMetaDef", {}).get("title")) or text_of(props.get("title")) or info.get("qId", ""),
                "children": []}
        for kid in kids:
            kp, grandkids = props_of(kid)
            item["children"].append({"id": kp.get("qInfo", {}).get("qId", ""), "props": kp,
                                     "children": [props_of(g)[0] for g in grandkids]})
        out.append(item)
        by_id[item["id"]] = item
    return out


def parse_connections(text):
    """Small reader for the connections.yml that unbuild writes (no YAML library needed)."""
    out, current = {}, None
    for line in text.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        key, _, value = line.strip().partition(":")
        value = value.strip().strip("'\"")
        if indent == 0:
            continue
        if indent <= 2 and not value:
            current = out.setdefault(key.strip().strip("'\""), {})
        elif current is not None:
            current[key.strip().lower()] = value
    return out


# -- .qvf --------------------------------------------------------------------
def read_qvf(data, name):
    """A .qvf holds zlib-compressed blocks. The script and app title are stored as JSON blocks."""
    if len(data) > MAX_TOTAL:
        raise QlikError("The .qvf is larger than 500 MB.")
    app = QlikApp(name, kind="qvf")
    for match in re.finditer(rb"\x78[\x01\x5e\x9c\xda]", data):
        try:
            block = zlib.decompressobj().decompress(data[match.start():match.start() + 50_000_000], 20_000_000)
        except zlib.error:
            continue
        if block[:2] != b'{"':
            continue
        try:
            doc = json.loads(block.rstrip(b"\x00").decode("utf-8"))
        except ValueError:
            continue
        if "qScript" in doc and not app.script:
            app.script = doc["qScript"]
        if doc.get("qTitle"):
            app.name = doc["qTitle"]
    if not app.script:
        raise QlikError("No load script was found in this .qvf. Export the app with `qlik app unbuild` and upload the zip.")
    app.notes.append("Sheets and master items in a .qvf are stored in a binary format, so only the load script was read. "
                     "Use `qlik app unbuild` to migrate the sheets too.")
    return app
