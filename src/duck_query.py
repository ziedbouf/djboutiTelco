#!/usr/bin/env python3
"""
Run a SQL query against the decoded CDR data with DuckDB.

If a built database exists (default destination/cdr.duckdb) it is queried
read-only; otherwise an in-memory database is built from the CSVs in --csv-dir
so queries work even before `make duckdb`.

Usage:
    python duck_query.py "SELECT record_type, count(*) FROM air GROUP BY 1"
    python duck_query.py --tables                 # list tables/views
    python duck_query.py --format csv "SELECT ..."
"""

import argparse
import csv
import os
import sys

import duckdb

from load_duckdb import build, DEFAULT_CSV_DIR, DEFAULT_DB

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def get_connection(db, csv_dir):
    """Open the persistent DB read-only, or build an in-memory one from CSVs."""
    if db and os.path.exists(db):
        return duckdb.connect(db, read_only=True), "db:%s" % db
    con = duckdb.connect()
    loaded, _views = build(con, csv_dir)
    if not loaded:
        sys.stderr.write("No DuckDB file and no CSVs in %s/. Run `make sample FORMAT=all` first.\n" % csv_dir)
        sys.exit(1)
    return con, "memory(%d csv)" % len(loaded)


def print_table(columns, rows):
    """Pretty-print a result set as an aligned text table."""
    widths = [len(c) for c in columns]
    srows = []
    for r in rows:
        cells = ["" if v is None else str(v) for v in r]
        srows.append(cells)
        for i, c in enumerate(cells):
            widths[i] = max(widths[i], len(c))
    line = "  ".join(c.ljust(widths[i]) for i, c in enumerate(columns))
    print(line)
    print("  ".join("-" * widths[i] for i in range(len(columns))))
    for cells in srows:
        print("  ".join(c.ljust(widths[i]) for i, c in enumerate(cells)))


def split_statements(text):
    """Split a .sql script into individual statements on ';'.

    Semicolons inside '-- line comments' and inside '…'/"…" string literals are
    ignored, so a ';' in a comment doesn't wrongly split a statement. Chunks that
    are only blank lines / comments are dropped. Each statement keeps its leading
    comments (DuckDB parses them; the first comment line is used as a title).
    """
    stmts, buf = [], []
    in_comment = in_string = False
    string_ch = ""
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_comment:
            buf.append(ch)
            if ch == "\n":
                in_comment = False
        elif in_string:
            buf.append(ch)
            if ch == string_ch:
                in_string = False
        elif ch == "-" and nxt == "-":
            in_comment = True
            buf.append(ch)
        elif ch in ("'", '"'):
            in_string = True
            string_ch = ch
            buf.append(ch)
        elif ch == ";":
            stmts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    stmts.append("".join(buf))

    out = []
    for chunk in stmts:
        body = "\n".join(l for l in chunk.splitlines()
                         if l.strip() and not l.strip().startswith("--"))
        if body.strip():
            out.append(chunk.strip())
    return out


def statement_title(stmt, n):
    """Use the first meaningful '-- ...' comment line as a title, else 'query N'.

    Skips banner/decoration lines (e.g. '-- ======') that carry no words.
    """
    for line in stmt.splitlines():
        s = line.strip()
        if s.startswith("--"):
            t = s.lstrip("-").strip()
            if t and (set(t) - set("=- ")):   # has real words, not just a rule
                return t
    return "query %d" % n


def run_file(con, path, fmt):
    """Run every statement in a .sql file, printing each result; continue on error."""
    with open(path, "r", encoding="utf-8") as fh:
        stmts = split_statements(fh.read())
    if not stmts:
        sys.stderr.write("No SQL statements found in %s\n" % path)
        return 1
    errors = 0
    for i, stmt in enumerate(stmts, 1):
        print("\n=== [%d/%d] %s ===" % (i, len(stmts), statement_title(stmt, i)))
        try:
            rel = con.sql(stmt)
            if fmt == "csv":
                w = csv.writer(sys.stdout)
                w.writerow(rel.columns)
                w.writerows(rel.fetchall())
            else:
                rows = rel.fetchall()
                print_table(rel.columns, rows)
                print("(%d row%s)" % (len(rows), "" if len(rows) == 1 else "s"))
        except Exception as exc:
            errors += 1
            print("  SQL error (skipped): %s" % exc)
    if errors:
        print("\n(%d of %d statement(s) errored - see messages above)" % (errors, len(stmts)))
    # exploratory notebook runner: don't fail the make target on per-query errors
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Query decoded CDR data with DuckDB SQL.")
    parser.add_argument("sql", nargs="?", help="SQL query to run")
    parser.add_argument("--file", help="run all ;-separated statements from a .sql file")
    parser.add_argument("--db", default=DEFAULT_DB, help="DuckDB file (default: destination/cdr.duckdb)")
    parser.add_argument("--csv-dir", default=DEFAULT_CSV_DIR, help="CSV folder used if no DB exists")
    parser.add_argument("--format", choices=["table", "csv"], default="table", help="output format")
    parser.add_argument("--tables", action="store_true", help="list available tables and views, then exit")
    args = parser.parse_args(argv)

    con, src = get_connection(args.db, args.csv_dir)

    if args.file:
        return run_file(con, args.file, args.format)

    if args.tables or not args.sql:
        print("source: %s" % src)
        rels = con.execute(
            "SELECT table_name, table_type FROM information_schema.tables ORDER BY table_type, table_name"
        ).fetchall()
        print_table(["name", "type"], rels)
        if not args.sql:
            return 0
        print()

    try:
        rel = con.sql(args.sql)
        columns = rel.columns
        rows = rel.fetchall()
    except Exception as exc:
        sys.stderr.write("SQL error: %s\n" % exc)
        return 1

    if args.format == "csv":
        w = csv.writer(sys.stdout)
        w.writerow(columns)
        w.writerows(rows)
    else:
        print_table(columns, rows)
        print("\n(%d row%s)" % (len(rows), "" if len(rows) == 1 else "s"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
