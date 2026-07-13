#!/usr/bin/env python3
"""
Web SQL viewer backend for decoded CDR data ("duck viewer").

Serves the static viewer (viewer/sql.html) plus a small JSON API backed by
DuckDB, so you can type SQL in the browser and get results in a table:

    GET  /                 -> redirect to /viewer/sql.html
    GET  /api/schema       -> { tables: [{name, type, columns:[...]}, ...] }
    POST /api/query {sql}  -> { columns:[...], rows:[[...]], elapsed_ms, truncated }

The data is loaded into an in-memory DuckDB from the CSVs in --csv-dir at
startup, so the viewer always reflects the latest decode. Only read-only
statements (SELECT/WITH/PRAGMA/DESCRIBE/SHOW/EXPLAIN) are accepted.

Usage:
    python duck_server.py [--port 8000] [--csv-dir destination]
"""

import argparse
import json
import os
import sys
import threading
import time
from datetime import date, datetime
from decimal import Decimal
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import duckdb

from load_duckdb import build

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROW_CAP = 5000                       # max rows returned to the browser per query
READ_ONLY_PREFIXES = ("select", "with", "pragma", "describe", "show", "explain", "table", "from")

_LOCK = threading.Lock()             # DuckDB connection is shared across threads


def jsonable(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "0x" + bytes(v).hex()
    return str(v)


def is_read_only(sql):
    """True if the statement is a safe read. Leading SQL comments and opening
    parens are skipped first, so a query that starts with a `-- comment` (as the
    training query library does) is still recognised as read-only."""
    s = sql.strip()
    while s:
        if s.startswith("--"):                       # line comment
            nl = s.find("\n")
            s = "" if nl < 0 else s[nl + 1:]
        elif s.startswith("/*"):                     # block comment
            end = s.find("*/")
            s = "" if end < 0 else s[end + 2:]
        elif s.startswith("("):
            s = s[1:]
        else:
            break
        s = s.lstrip()
    return s.lower().startswith(READ_ONLY_PREFIXES)


class Handler(SimpleHTTPRequestHandler):
    con = None                       # set on the server instance below
    saved_path = None                # path to saved_queries.json

    def _send_json(self, obj, status=200):
        body = json.dumps(obj, default=jsonable).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/docs/index.html")   # training portal home
            self.end_headers()
            return
        if self.path in ("/favicon.ico", "/service-worker.js"):
            self.send_error(404)         # quiet: browser auto-probes these
            return
        if self.path.startswith("/api/schema"):
            return self._schema()
        if self.path.startswith("/api/queries"):
            return self._list_saved()
        return super().do_GET()          # static files (viewer/, destination/, ...)

    def do_POST(self):
        if self.path.rstrip("/") == "/api/query":
            return self._query()
        if self.path.rstrip("/") == "/api/queries/delete":
            return self._delete_saved()
        if self.path.rstrip("/") == "/api/queries":
            return self._save_query()
        self.send_error(404, "Unknown endpoint")

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length) or b"{}")

    def _schema(self):
        with _LOCK:
            tables = self.con.execute(
                "SELECT table_name, table_type FROM information_schema.tables "
                "ORDER BY (table_type = 'VIEW') DESC, table_name"   # family views first
            ).fetchall()
            out = []
            for name, ttype in tables:
                cols = self.con.execute(
                    "SELECT column_name, data_type FROM information_schema.columns "
                    "WHERE table_name = ? ORDER BY ordinal_position", [name]
                ).fetchall()
                out.append({"name": name, "type": ttype,
                            "columns": [{"name": c, "type": t} for c, t in cols]})
        self._send_json({"tables": out})

    def _query(self):
        try:
            payload = self._read_json()
            sql = (payload.get("sql") or "").strip()
        except Exception as exc:
            return self._send_json({"error": "bad request: %s" % exc}, 400)

        if not sql:
            return self._send_json({"error": "empty query"}, 400)
        if not is_read_only(sql):
            return self._send_json({"error": "only read-only queries (SELECT/WITH/…) are allowed"}, 400)

        t0 = time.perf_counter()
        try:
            with _LOCK:
                rel = self.con.sql(sql)
                columns = list(rel.columns)
                rows = rel.fetchmany(ROW_CAP + 1)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, 400)

        truncated = len(rows) > ROW_CAP
        rows = rows[:ROW_CAP]
        data = [[jsonable(v) for v in r] for r in rows]
        self._send_json({
            "columns": columns,
            "rows": data,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            "truncated": truncated,
            "row_cap": ROW_CAP,
        })

    # ---- saved queries (persisted to a JSON file) ----------------------------
    # tracked default library shipped with the repo; seeds the user's saved
    # queries on first run (or after `make clean` wipes destination/).
    DEFAULT_SAVED = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "viewer", "saved_queries.default.json")

    def _read_query_file(self, path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _load_saved(self):
        path = self.saved_path
        if path and os.path.exists(path):
            items = self._read_query_file(path)
            if items:
                return items
        # empty / missing -> seed from the tracked default and persist it
        seed = self._read_query_file(self.DEFAULT_SAVED)
        if seed and path:
            try:
                self._write_saved(seed)
            except Exception:
                pass
        return seed

    def _write_saved(self, items):
        with open(self.saved_path, "w", encoding="utf-8") as fh:
            json.dump(items, fh, indent=2, ensure_ascii=False)

    def _list_saved(self):
        self._send_json({"queries": self._load_saved()})

    def _save_query(self):
        try:
            payload = self._read_json()
            name = (payload.get("name") or "").strip()
            sql = (payload.get("sql") or "").strip()
        except Exception as exc:
            return self._send_json({"error": "bad request: %s" % exc}, 400)
        if not name or not sql:
            return self._send_json({"error": "name and sql are required"}, 400)
        with _LOCK:
            items = [q for q in self._load_saved() if q.get("name") != name]  # upsert
            items.append({"name": name, "sql": sql})
            items.sort(key=lambda q: q["name"].lower())
            self._write_saved(items)
        self._send_json({"queries": items})

    def _delete_saved(self):
        try:
            name = (self._read_json().get("name") or "").strip()
        except Exception as exc:
            return self._send_json({"error": "bad request: %s" % exc}, 400)
        with _LOCK:
            items = [q for q in self._load_saved() if q.get("name") != name]
            self._write_saved(items)
        self._send_json({"queries": items})

    def log_message(self, fmt, *args):   # quieter console, and crash-proof
        try:
            line = fmt % args
        except Exception:
            line = str(fmt)
        if "/api/query" in line or " 4" in line or " 5" in line:
            sys.stderr.write("%s - %s\n" % (self.address_string(), line))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Serve the DuckDB-backed web SQL viewer.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--csv-dir", default="destination", help="folder with decoded *.csv")
    parser.add_argument("--root", default=".", help="static file root (default: project dir)")
    parser.add_argument("--saved", default=None,
                        help="saved-queries JSON file (default: <csv-dir>/saved_queries.json)")
    args = parser.parse_args(argv)

    con = duckdb.connect()           # in-memory, rebuilt from CSVs each start
    loaded, views = build(con, args.csv_dir)
    if not loaded:
        sys.stderr.write(
            "WARNING: no CSVs in %s/. Decode with CSV output first "
            "(make sample FORMAT=all). Serving an empty database.\n" % args.csv_dir)

    Handler.con = con
    Handler.saved_path = args.saved or os.path.join(args.csv_dir, "saved_queries.json")
    handler = partial(Handler, directory=args.root)
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), handler)

    print("Training portal:    http://localhost:%d/docs/index.html" % args.port)
    print("SQL editor:         http://localhost:%d/viewer/sql.html" % args.port)
    print("Loaded %d table(s): %s" % (len(loaded), ", ".join(t for t, _p, _r in loaded) or "(none)"))
    if views:
        print("Family views: %s" % ", ".join(f for (f, *_rest) in views))
    print("(Ctrl-C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
