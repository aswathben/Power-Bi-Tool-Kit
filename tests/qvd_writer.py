"""Minimal QVD writer, used to make test files and samples (the app itself only reads QVDs)."""
import struct
from datetime import date


def write_qvd(table, columns):
    """columns: {name: list of values}; values may be int, float, str, datetime.date or None."""
    names = list(columns)
    rows = len(columns[names[0]]) if names else 0
    blobs, fields, indices, bit = [], [], {}, 0
    offset = 0
    for name in names:
        values = columns[name]
        symbols = list(dict.fromkeys(v for v in values if v is not None))
        is_date = all(isinstance(v, date) for v in symbols) and symbols
        is_int = all(isinstance(v, int) and not isinstance(v, bool) for v in symbols) and symbols
        is_num = all(isinstance(v, (int, float)) for v in symbols) and symbols
        blob = bytearray()
        for v in symbols:
            if is_date:
                serial = (v - date(1899, 12, 30)).days
                blob += b"\x05" + struct.pack("<i", serial) + v.isoformat().encode() + b"\x00"
            elif is_int:
                blob += b"\x01" + struct.pack("<i", v)
            elif is_num:
                blob += b"\x02" + struct.pack("<d", float(v))
            else:
                blob += b"\x04" + str(v).encode() + b"\x00"
        has_null = any(v is None for v in values)
        bias = -2 if has_null else 0
        lookup = {v: i for i, v in enumerate(symbols)}
        stored = [0 if v is None else lookup[v] - bias for v in values]
        width = max(stored, default=0).bit_length()
        indices[name] = (bit, stored)
        kind = "DATE" if is_date else "INTEGER" if is_int else "REAL" if is_num else "UNKNOWN"
        tags = "<String>$date</String>" if is_date else "<String>$numeric</String>" if is_num else "<String>$text</String>"
        fields.append(f"""<QvdFieldHeader><FieldName>{name}</FieldName><BitOffset>{bit}</BitOffset><BitWidth>{width}</BitWidth>
<Bias>{bias}</Bias><NumberFormat><Type>{kind}</Type><nDec>0</nDec><UseThou>0</UseThou><Fmt></Fmt><Dec></Dec><Thou></Thou>
</NumberFormat><NoOfSymbols>{len(symbols)}</NoOfSymbols><Offset>{offset}</Offset><Length>{len(blob)}</Length>
<Comment></Comment><Tags>{tags}</Tags></QvdFieldHeader>""")
        bit += width
        offset += len(blob)
        blobs.append(bytes(blob))
    size = (bit + 7) // 8
    records = bytearray()
    for r in range(rows):
        packed = 0
        for name in names:
            start, stored = indices[name]
            packed |= stored[r] << start
        records += packed.to_bytes(size, "little") if size else b""
    header = (f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<QvdTableHeader><QvBuildNo>50689</QvBuildNo><TableName>{table}</TableName><Fields>{''.join(fields)}</Fields>
<Compression></Compression><RecordByteSize>{size}</RecordByteSize><NoOfRecords>{rows}</NoOfRecords>
<Offset>{offset}</Offset><Length>{len(records)}</Length>
<Lineage><LineageInfo><Discriminator>DB</Discriminator><Statement>SQL SELECT * FROM dbo.OrdersArchive</Statement></LineageInfo></Lineage>
<Comment></Comment></QvdTableHeader>""").encode() + b"\r\n\0"
    return header + b"".join(blobs) + bytes(records)
