#!/usr/bin/env python3
"""
CDR decoder for Ericsson AIR (Account Information Request) charging records.

AIR CDR files are a flat concatenation of ASN.1 BER-encoded records. The record
layout is operator/spec specific and proprietary, so we use pycrate's *generic*
BER decoder (``ASN1CodecBER.decode_tlv``), which walks any BER/CER/DER stream as
a Tag-Length-Value tree without needing the formal ASN.1 specification.

For each input file we emit, into the destination folder:
  * ``<name>.json`` - structured, machine-readable decode (one entry per record)
  * ``<name>.txt``  - indented, human-readable tree
  * ``<name>.csv``  - one row per record; top-level fields as columns, nested
                      structures kept as compact JSON cells

Field tag numbers are mapped to human labels via ``air_fields.json`` (editable);
unknown tags are still decoded and shown with their raw number.

Usage:
    python cdr_decode.py INPUT [INPUT ...] --out DESTINATION [options]

INPUT may be a single file or a directory (every file inside is decoded).
"""

import argparse
import csv
import gzip
import json
import os
import sys
from datetime import datetime

try:
    from pycrate_core.charpy import Charpy
    from pycrate_asn1rt.codecs import ASN1CodecBER
except ImportError as exc:  # pragma: no cover - environment guard
    sys.stderr.write(
        "ERROR: pycrate is not importable (%s).\n"
        "Install dependencies first, e.g.:\n"
        "    python -m venv .venv && .venv/Scripts/pip install -r requirements.txt\n"
        % exc
    )
    raise SystemExit(2)


# ASN.1 tag classes (the first element of each decoded TLV tuple).
TAG_CLASS = {0: "UNIVERSAL", 1: "APPLICATION", 2: "CONTEXT", 3: "PRIVATE"}


# --------------------------------------------------------------------------- #
# Field-label map
# --------------------------------------------------------------------------- #
MAPPING_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mapping")

# CDR families recognised from the file name -> mapping file in src/mapping/.
KNOWN_TYPES = ("AIR", "CCN", "OCC")


def load_field_map(path):
    """Load the optional human-label map; degrade gracefully if absent."""
    if not path or not os.path.isfile(path):
        return {"records": {}, "fields": {}}
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return {"records": raw.get("records", {}), "fields": raw.get("fields", {})}


def detect_type(path):
    """Infer the CDR family (air/ccn/occ) from the file name, if recognisable."""
    name = os.path.basename(path).upper()
    for t in KNOWN_TYPES:
        if t in name:
            return t.lower()
    return None


class MapResolver:
    """Pick (and cache) the right field map per file.

    If ``explicit`` is given it is used for every file. Otherwise the CDR family
    is detected from each file name and the matching ``<type>_fields.json`` in
    src/mapping/ is loaded (falling back to an empty map when none exists).
    """

    def __init__(self, explicit=None):
        self.explicit = explicit
        self._cache = {}

    def _load_cached(self, key, path):
        if key not in self._cache:
            self._cache[key] = load_field_map(path)
        return self._cache[key]

    def resolve(self, path):
        if self.explicit:
            return self._load_cached("__explicit__", self.explicit), os.path.basename(self.explicit)
        cdr_type = detect_type(path)
        if cdr_type:
            map_path = os.path.join(MAPPING_DIR, "%s_fields.json" % cdr_type)
            return self._load_cached(cdr_type, map_path), "%s_fields.json" % cdr_type
        return self._load_cached("__none__", None), "(no map)"


# --------------------------------------------------------------------------- #
# Raw bytes -> structured tree (via pycratep)
# --------------------------------------------------------------------------- #
def split_records(buf):
    """Decode a buffer of concatenated BER records into a list of TLV trees.

    pycrate's ``decode_tlv`` consumes exactly one TLV from the Charpy cursor, so
    we loop until the buffer is exhausted - that naturally splits the file into
    individual CDRs.
    """
    char = Charpy(buf)
    records = []
    # ``_len_bit`` is the total size in bits, ``_cur`` the cursor in bits.
    while char._len_bit - char._cur >= 16:
        records.append(ASN1CodecBER.decode_tlv(char))
    return records


def decode_value(raw):
    """Render a primitive byte string into the most useful representation.

    Returns a dict with a ``hex`` view always, plus a best-effort ``text`` and/or
    ``int`` interpretation when the bytes look like one.
    """
    out = {"hex": raw.hex()}
    if raw == b"":
        out["text"] = ""
        return out
    # Printable ASCII (typical for ids, MSISDNs, amounts, timestamps, currency).
    if all(0x20 <= b < 0x7F for b in raw):
        text = raw.decode("ascii")
        out["text"] = text
        ts = parse_timestamp(text)
        if ts:
            out["timestamp"] = ts
        return out
    # Otherwise treat as a big-endian integer (counters, sequence numbers, flags).
    if len(raw) <= 8:
        out["int"] = int.from_bytes(raw, "big")
    return out


def parse_timestamp(text):
    """Recognise AIR timestamp strings like '20260512235723+0300' -> ISO 8601."""
    digits = text[:14]
    if len(text) >= 14 and digits.isdigit():
        try:
            dt = datetime.strptime(digits, "%Y%m%d%H%M%S")
        except ValueError:
            return None
        iso = dt.strftime("%Y-%m-%dT%H:%M:%S")
        tz = text[14:]
        if len(tz) == 5 and tz[0] in "+-" and tz[1:].isdigit():
            iso += "%s:%s" % (tz[:3], tz[3:])
        return iso
    return None


def tlv_to_dict(node, fmap, depth):
    """Convert one decoded TLV tuple into a labelled dict.

    ``node`` is ``[(class, tag[, univ_name]), value]`` where ``value`` is either
    ``bytes`` (primitive) or a ``list`` of child TLVs (constructed).

    Field labels from the map are only meaningful for the record's *direct*
    fields (``depth == 1``); nested structures reuse the same tag numbers with
    different semantics, so we leave those unlabelled rather than mislabel them.
    """
    tag_info, value = node[0], node[1]
    tag_cls, tag_val = tag_info[0], tag_info[1]

    entry = {
        "tag": tag_val,
        "class": TAG_CLASS.get(tag_cls, str(tag_cls)),
    }
    if depth == 1:
        label = fmap["fields"].get(str(tag_val))
        if label:
            entry["field"] = label

    if isinstance(value, list):
        entry["children"] = [
            tlv_to_dict(child, fmap, depth + 1) for child in value
        ]
    else:
        entry["value"] = decode_value(value)
    return entry


def decode_record(record_tlv, fmap):
    """Top-level record -> dict, tagging it with its record-type label."""
    tag_val = record_tlv[0][1]
    rec = tlv_to_dict(record_tlv, fmap, depth=0)
    rec_label = fmap["records"].get(str(tag_val))
    if rec_label:
        rec["record"] = rec_label
    return rec


# --------------------------------------------------------------------------- #
# Human-readable rendering
# --------------------------------------------------------------------------- #
def render_text(rec, indent=0):
    """Render a decoded record dict as an indented tree."""
    pad = "  " * indent
    name = rec.get("field") or rec.get("record") or "tag[%d]" % rec["tag"]
    head = "%s[%d] %s" % (pad, rec["tag"], name)
    lines = []
    if "children" in rec:
        lines.append("%s:" % head)
        for child in rec["children"]:
            lines.extend(render_text(child, indent + 1))
    else:
        v = rec["value"]
        if "timestamp" in v:
            shown = "%s  (%s)" % (v["text"], v["timestamp"])
        elif "text" in v:
            shown = repr(v["text"])
        elif "int" in v:
            shown = "%d  (0x%s)" % (v["int"], v["hex"])
        else:
            shown = "0x%s" % v["hex"]
        lines.append("%s = %s" % (head, shown))
    return lines


# --------------------------------------------------------------------------- #
# CSV flattening (one row per record)
# --------------------------------------------------------------------------- #
def scalar_value(value):
    """Pick the single best scalar representation of a primitive value."""
    if "text" in value:
        return value["text"]
    if "int" in value:
        return value["int"]
    return "0x" + value["hex"]


def cell_value(entry):
    """Recursively reduce an entry to plain scalars / nested lists for JSON cells."""
    if "children" in entry:
        return [{"tag": c["tag"], "value": cell_value(c)} for c in entry["children"]]
    return scalar_value(entry["value"])


def column_name(entry):
    """Column header for a top-level field: its label if known, else tag[N]."""
    return entry.get("field") or ("tag[%d]" % entry["tag"])


def flatten_record(rec, index):
    """Flatten one record into an ordered {column: value} dict for CSV output."""
    row = {
        "record_index": index,
        "record_type": rec.get("record") or ("tag[%d]" % rec["tag"]),
    }
    seen = {}
    for child in rec.get("children", []):
        col = column_name(child)
        # disambiguate a column that legitimately repeats at the top level
        if col in row:
            seen[col] = seen.get(col, 1) + 1
            col = "%s#%d" % (col, seen[col])
        if "children" in child:
            row[col] = json.dumps(cell_value(child), ensure_ascii=False, separators=(",", ":"))
        else:
            row[col] = scalar_value(child["value"])
    return row


def write_csv(records, csv_path):
    """Write all records to a CSV, with the column set being the union of fields."""
    rows = [flatten_record(rec, i) for i, rec in enumerate(records)]
    columns = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    # newline="" is required for the csv module to avoid blank lines on Windows
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


# --------------------------------------------------------------------------- #
# File-level driver
# --------------------------------------------------------------------------- #
def read_bytes(path):
    """Read a file, transparently decompressing .gz inputs."""
    if path.lower().endswith(".gz"):
        with gzip.open(path, "rb") as fh:
            return fh.read()
    with open(path, "rb") as fh:
        return fh.read()


def output_stem(path):
    """Strip .gz and the AIR extension to build a clean output base name."""
    base = os.path.basename(path)
    if base.lower().endswith(".gz"):
        base = base[:-3]
    stem, _ = os.path.splitext(base)
    return stem


def decode_file(path, out_dir, fmap, fmt):
    """Decode one CDR file and write the requested artefacts to ``out_dir``."""
    buf = read_bytes(path)
    records_tlv = split_records(buf)
    records = [decode_record(r, fmap) for r in records_tlv]

    os.makedirs(out_dir, exist_ok=True)
    stem = output_stem(path)
    written = []

    if fmt in ("json", "both", "all"):
        doc = {
            "source_file": os.path.basename(path),
            "record_count": len(records),
            "records": records,
        }
        json_path = os.path.join(out_dir, stem + ".json")
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2, ensure_ascii=False)
        written.append(json_path)

    if fmt in ("csv", "all"):
        csv_path = os.path.join(out_dir, stem + ".csv")
        write_csv(records, csv_path)
        written.append(csv_path)

    if fmt in ("text", "both", "all"):
        txt_path = os.path.join(out_dir, stem + ".txt")
        with open(txt_path, "w", encoding="utf-8") as fh:
            fh.write("# Decoded CDR: %s\n" % os.path.basename(path))
            fh.write("# Records: %d\n\n" % len(records))
            for i, rec in enumerate(records):
                fh.write("===== record %d =====\n" % i)
                fh.write("\n".join(render_text(rec)))
                fh.write("\n\n")
        written.append(txt_path)

    return len(records), written


def gather_inputs(paths):
    """Expand directories into their contained files; keep files as-is."""
    files = []
    for p in paths:
        if os.path.isdir(p):
            for name in sorted(os.listdir(p)):
                full = os.path.join(p, name)
                if os.path.isfile(full):
                    files.append(full)
        elif os.path.isfile(p):
            files.append(p)
        else:
            sys.stderr.write("WARNING: skipping missing path: %s\n" % p)
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Decode Ericsson AIR CDR files using pycrate's generic BER codec."
    )
    parser.add_argument("inputs", nargs="+", help="CDR file(s) or folder(s) to decode")
    parser.add_argument(
        "-o", "--out", default="destination", help="destination folder (default: destination)"
    )
    parser.add_argument(
        "-f", "--format", choices=["json", "text", "csv", "both", "all"], default="both",
        help="output format: json | text | csv | both (json+text) | all (default: both)",
    )
    parser.add_argument(
        "--field-map", default=None,
        help="force a specific tag->name JSON map (default: auto-select "
             "src/mapping/<air|ccn|occ>_fields.json by file name)",
    )
    args = parser.parse_args(argv)

    resolver = MapResolver(explicit=args.field_map)
    files = gather_inputs(args.inputs)
    if not files:
        sys.stderr.write("ERROR: no input files found.\n")
        return 1

    total_records = 0
    for path in files:
        fmap, map_name = resolver.resolve(path)
        try:
            n, written = decode_file(path, args.out, fmap, args.format)
        except Exception as exc:  # keep batch going on a bad file
            sys.stderr.write("ERROR decoding %s: %s\n" % (path, exc))
            continue
        total_records += n
        print("decoded %-55s -> %d records [map: %s] -> %s"
              % (os.path.basename(path), n, map_name,
                 ", ".join(os.path.basename(w) for w in written)))

    print("\nDone: %d file(s), %d record(s) total, output in %s/"
          % (len(files), total_records, args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
