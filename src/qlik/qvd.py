"""Read Qlik QVD files offline, and turn them into Parquet that Power BI can load.

A QVD file is an XML header, then one symbol table per field (the distinct values),
then an index table: one bit-packed record per row that points into the symbol tables.
"""
import io
import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import numpy as np

DELIMITER = b"\r\n\0"
MAX_HEADER = 50 * 1024 * 1024
DATE_TYPES = {"DATE"}
TIME_TYPES = {"TIMESTAMP"}
NUMBER_TYPES = {"INTEGER", "REAL", "FIX", "MONEY", "DATE", "TIMESTAMP", "TIME", "INTERVAL"}
QLIK_EPOCH = datetime(1899, 12, 30)


class QvdError(ValueError):
    pass


@dataclass
class QvdField:
    name: str
    bit_offset: int
    bit_width: int
    bias: int
    symbols: int
    offset: int
    length: int
    number_type: str = "UNKNOWN"
    tags: list = field(default_factory=list)

    @property
    def kind(self):
        """num | date | datetime | str, as Power BI should see the column."""
        if self.number_type in DATE_TYPES or "$date" in self.tags:
            return "date"
        if self.number_type in TIME_TYPES or "$timestamp" in self.tags:
            return "datetime"
        if "$numeric" in self.tags or self.number_type in NUMBER_TYPES:
            return "num"
        return "str"


@dataclass
class QvdHeader:
    table: str
    rows: int
    record_size: int
    index_offset: int
    index_length: int
    fields: list
    data_start: int
    lineage: list = field(default_factory=list)

    @property
    def columns(self):
        return [f.name for f in self.fields]

    @property
    def unique(self):
        """Fields with one distinct value per row and no nulls (key candidates)."""
        return {f.name for f in self.fields if f.symbols == self.rows and f.bias >= 0 and self.rows > 0}


def text(node, tag, default=""):
    found = node.find(tag)
    return found.text if found is not None and found.text is not None else default


def read_header(data):
    end = data.find(DELIMITER, 0, MAX_HEADER)
    if end < 0 or not data.lstrip()[:5] in (b"<?xml", b"<QvdT"):
        raise QvdError("This is not a QVD file (no XML header).")
    raw = data[:end].decode("utf-8", errors="replace")
    if "<!DOCTYPE" in raw or "<!ENTITY" in raw:
        raise QvdError("The QVD header contains a DOCTYPE, which is not allowed.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise QvdError(f"The QVD header could not be read ({exc}).") from None
    fields = []
    for f in root.find("Fields") or []:
        fmt = f.find("NumberFormat")
        tags = [t.text for t in (f.find("Tags") or []) if t.text]
        fields.append(QvdField(text(f, "FieldName"), int(text(f, "BitOffset", "0")), int(text(f, "BitWidth", "0")),
                               int(text(f, "Bias", "0")), int(text(f, "NoOfSymbols", "0")), int(text(f, "Offset", "0")),
                               int(text(f, "Length", "0")), text(fmt, "Type", "UNKNOWN") if fmt is not None else "UNKNOWN",
                               tags))
    lineage = [text(x, "Statement") for x in (root.find("Lineage") or [])]
    return QvdHeader(text(root, "TableName"), int(text(root, "NoOfRecords", "0")), int(text(root, "RecordByteSize", "0")),
                     int(text(root, "Offset", "0")), int(text(root, "Length", "0")), fields, end + len(DELIMITER), lineage)


def read_symbols(data, start, f):
    out, p, end = [], start + f.offset, start + f.offset + f.length
    if end > len(data):
        raise QvdError(f"The symbol table of '{f.name}' is cut off; the file may be damaged.")
    numeric = f.kind != "str"
    while p < end:
        t = data[p]
        p += 1
        if t == 1:
            out.append(struct.unpack_from("<i", data, p)[0])
            p += 4
        elif t == 2:
            out.append(struct.unpack_from("<d", data, p)[0])
            p += 8
        elif t == 4:
            z = data.index(0, p)
            out.append(data[p:z].decode("utf-8", errors="replace"))
            p = z + 1
        elif t in (5, 6):
            size = 4 if t == 5 else 8
            number = struct.unpack_from("<i" if t == 5 else "<d", data, p)[0]
            z = data.index(0, p + size)
            label = data[p + size:z].decode("utf-8", errors="replace")
            out.append(number if numeric else label)
            p = z + 1
        else:
            raise QvdError(f"Unknown value type {t} in field '{f.name}'; the file may be damaged.")
    if len(out) != f.symbols:
        raise QvdError(f"Field '{f.name}' should have {f.symbols} values but has {len(out)}.")
    return out


def read_columns(data, header=None):
    """Return {column: list of values} for the whole table."""
    header = header or read_header(data)
    start = header.data_start
    index_start = start + header.index_offset
    n, size = header.rows, header.record_size
    if index_start + n * size > len(data):
        raise QvdError("The QVD file is shorter than its header says; it may be damaged.")
    if size:
        records = np.frombuffer(data, dtype=np.uint8, count=n * size, offset=index_start).reshape(n, size)
    else:
        records = np.zeros((n, 0), dtype=np.uint8)
    out = {}
    for f in header.fields:
        symbols = read_symbols(data, start, f)
        if f.bit_width:
            first, last = f.bit_offset // 8, (f.bit_offset + f.bit_width - 1) // 8
            window = np.zeros(n, dtype=np.uint64)
            for i, b in enumerate(range(first, last + 1)):
                window |= records[:, b].astype(np.uint64) << np.uint64(8 * i)
            raw = (window >> np.uint64(f.bit_offset % 8)) & np.uint64((1 << f.bit_width) - 1)
            index = raw.astype(np.int64) + f.bias
        else:
            index = np.full(n, f.bias, dtype=np.int64)
        table = np.empty(len(symbols) + 1, dtype=object)
        table[:-1] = symbols
        table[-1] = None
        bad = (index < 0) | (index >= len(symbols))
        index[bad] = len(symbols)
        out[f.name] = table[index]
    return out, header


def to_parquet(data):
    """QVD bytes -> (parquet bytes, header). Dates become real dates, numbers stay numbers."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    columns, header = read_columns(data)
    arrays, names = [], []
    for f in header.fields:
        values = columns[f.name]
        kind = f.kind
        if kind in ("date", "datetime"):
            converted = [None if v is None or isinstance(v, str) else QLIK_EPOCH + timedelta(days=float(v)) for v in values]
            arr = pa.array([c.date() if c and kind == "date" else c for c in converted],
                           type=pa.date32() if kind == "date" else pa.timestamp("ms"))
        elif kind == "num":
            arr = pa.array([None if v is None or isinstance(v, str) else float(v) for v in values], type=pa.float64())
        else:
            arr = pa.array([None if v is None else str(v) for v in values], type=pa.string())
        arrays.append(arr)
        names.append(f.name)
    buffer = io.BytesIO()
    pq.write_table(pa.Table.from_arrays(arrays, names=names), buffer, compression="snappy")
    return buffer.getvalue(), header


def safe_name(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
