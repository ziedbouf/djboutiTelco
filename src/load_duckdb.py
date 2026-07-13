#!/usr/bin/env python3
"""
Load decoded CDR CSVs into DuckDB so they can be analysed with SQL.

Each ``<name>.csv`` in the source folder (default: ./destination) becomes a table
named after the file (sanitised), and a convenience view is created per CDR
family (air/ccn/occ) unioning all tables of that family by column name.

Used both as a CLI (build a persistent ``cdr.duckdb``) and as a library by
``duck_query.py`` / ``duck_server.py`` (build an in-memory DB on the fly).

Usage:
    python load_duckdb.py [--csv-dir destination] [--db destination/cdr.duckdb]
"""

import argparse
import glob
import os
import re
import sys

import duckdb

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_CSV_DIR = "destination"
DEFAULT_DB = os.path.join("destination", "cdr.duckdb")
FAMILIES = ("air", "ccn", "occ")


def sanitize(stem):
    """Turn a file stem into a safe SQL identifier (lowercase, _-separated)."""
    name = re.sub(r"[^0-9a-zA-Z]+", "_", stem).strip("_").lower()
    if not name:
        name = "t"
    if name[0].isdigit():
        name = "t_" + name
    return name


def family_of(name):
    """Infer the CDR family from a file/table name, if recognisable."""
    up = name.upper()
    for fam in FAMILIES:
        if fam.upper() in up:
            return fam
    return None


def load_csvs(con, csv_dir):
    """Create one table per CSV in ``csv_dir``. Returns [(table, path, rows), ...]."""
    loaded = []
    used = {}
    for path in sorted(glob.glob(os.path.join(csv_dir, "*.csv"))):
        stem = os.path.splitext(os.path.basename(path))[0]
        table = sanitize(stem)
        if table in used:                       # avoid collisions
            used[table] += 1
            table = "%s_%d" % (table, used[table])
        else:
            used[table] = 1
        # all_varchar keeps decoding lossless; cast in SQL with TRY_CAST as needed
        con.execute(
            "CREATE OR REPLACE TABLE %s AS "
            "SELECT * FROM read_csv_auto(?, header=true, all_varchar=true)" % table,
            [path],
        )
        rows = con.execute("SELECT count(*) FROM %s" % table).fetchone()[0]
        loaded.append((table, path, rows))
    return loaded


def quote_ident(name):
    """Quote an identifier so columns like tag[18] are valid in SQL."""
    return '"%s"' % name.replace('"', '""')


# Regexes (RE2 / DuckDB syntax) used to sniff a text column's real type.
_RE_TS = r'^(19|20|21)[0-9]{12}([+-][0-9]{4})?$'   # 14-digit datetime (+tz)
_RE_DEC = r'^-?[0-9]+\.[0-9]+$'
_RE_INT = r'^-?[0-9]+$'


def infer_cast(con, raw_view, col, where=""):
    """Decide the best type for a text column and return its SELECT cast expr.

    Numeric/timestamp columns become DOUBLE/BIGINT/TIMESTAMP so WHERE/aggregations
    work naturally; identifier-like columns (leading zeros, non-numeric) stay text.
    Inference is strict (all non-null values must match), so it is most precise on
    a homogeneous (single record-type) subset.
    """
    q = quote_ident(col)
    stats = con.execute(
        "SELECT count(%(c)s) n_nn, "
        "count(*) FILTER (WHERE regexp_full_match(%(c)s, ?)) n_ts, "
        "count(*) FILTER (WHERE regexp_full_match(%(c)s, ?)) n_dec, "
        "count(*) FILTER (WHERE regexp_full_match(%(c)s, ?)) n_int, "
        "count(*) FILTER (WHERE length(%(c)s) > 1 AND %(c)s LIKE '0%%' AND %(c)s NOT LIKE '0.%%') n_lz "
        "FROM %(v)s %(w)s" % {"c": q, "v": raw_view, "w": where},
        [_RE_TS, _RE_DEC, _RE_INT],
    ).fetchone()
    nn, ts, dec, i, lz = stats
    if nn == 0:
        return "%s AS %s" % (q, q)                                   # all NULL -> keep text
    if ts == nn:
        return "try_strptime(substr(%s, 1, 14), '%%Y%%m%%d%%H%%M%%S') AS %s" % (q, q)
    if dec > 0 and dec + i == nn:
        return "TRY_CAST(%s AS DOUBLE) AS %s" % (q, q)
    if i == nn and lz == 0:
        return "TRY_CAST(%s AS BIGINT) AS %s" % (q, q)
    return "%s AS %s" % (q, q)


def typed_view(con, name, raw_view, cols, where=""):
    """Create a typed view over raw_view, optionally filtered by ``where``."""
    exprs = [infer_cast(con, raw_view, c, where) for c in cols]
    con.execute("CREATE OR REPLACE VIEW %s AS SELECT %s FROM %s %s"
                % (name, ", ".join(exprs), raw_view, where))


def rectype_suffix(record_type):
    """Short identifier for a record type, e.g. 'AIR record (type A6)' -> 'a6'."""
    m = re.search(r"type\s+([0-9A-Za-z]+)", record_type or "")
    return (m.group(1) if m else sanitize(record_type or "rec")).lower()


def create_family_views(con, loaded):
    """Build per-family views.

    For each family (air/ccn/occ):
      * ``<fam>_raw``       - text union of all same-family files (lossless)
      * ``<fam>``           - typed view over all records (strict inference)
      * ``<fam>_<rectype>`` - typed view per record type (e.g. air_a6, air_a4),
                              where columns type cleanly because the subset is
                              homogeneous (this is where e.g. air_a6.amount is DOUBLE)
    Returns [(family, tables, [view_names]), ...].
    """
    views = []
    for fam in FAMILIES:
        tables = [t for (t, _p, _r) in loaded if family_of(t) == fam]
        if not tables:
            continue
        raw = "%s_raw" % fam
        union = " UNION ALL BY NAME ".join("SELECT * FROM %s" % t for t in tables)
        con.execute("CREATE OR REPLACE VIEW %s AS %s" % (raw, union))
        cols = [r[0] for r in con.execute("DESCRIBE %s" % raw).fetchall()]

        created = [raw]
        typed_view(con, fam, raw, cols)                              # combined typed view
        created.append(fam)

        rectypes = [r[0] for r in con.execute(
            "SELECT DISTINCT record_type FROM %s WHERE record_type IS NOT NULL ORDER BY 1" % raw
        ).fetchall()] if "record_type" in cols else []
        if len(rectypes) > 1:
            for rt in rectypes:
                suf = rectype_suffix(rt)
                where = "WHERE record_type = '%s'" % rt.replace("'", "''")
                typed_view(con, "%s_%s" % (fam, suf), raw, cols, where)
                created.append("%s_%s" % (fam, suf))

        views.append((fam, tables, created))
    return views


def create_recon_views(con):
    """Training aid for the SQL course: a *simulated* billing-system export to
    reconcile the network refills against, so JOIN-based revenue assurance can be
    demonstrated (the decoded data is otherwise a single table).

    Builds two views:
      * ``network_refills`` - the source of truth: one row per refill, with a
                              stable unique ``txn_id`` (the network/mediation view)
      * ``billing_export``  - what a billing system 'received', with deterministic,
                              explainable discrepancies injected:
                                * ~1/40 network events are missing  -> collection leakage
                                * ~1/55 amounts reduced by 100       -> mis-rating / delta
                                * 5 phantom rows with no network event -> over-billing

    Only created when a refill view (``air_a6``, else ``air``) exists; the delta is
    reproducible run-to-run. Returns the created view names (or [] if skipped).
    """
    src = None
    for cand in ("air_a6", "air"):
        n = con.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = ?",
            [cand]).fetchone()[0]
        if n:
            src = cand
            break
    if not src:
        return []

    # Materialise as a TABLE (not a view): the source has no naturally-unique
    # column, so we mint a surrogate txn_id with row_number(). Freezing it in a
    # table makes txn_id stable, so billing_export (which references it) aligns
    # deterministically on every join.
    con.execute(
        "CREATE OR REPLACE TABLE network_refills AS "
        "SELECT row_number() OVER (ORDER BY fileName, record_index, msisdn, timeStamp, amount) AS txn_id, "
        "       msisdn, channel, timeStamp, amount AS network_amount "
        "FROM %s" % src)

    con.execute(
        "CREATE OR REPLACE VIEW billing_export AS "
        # billing rows actually held: most network events, minus a few never
        # received (leakage), with a few amounts mis-rated (delta)
        "SELECT txn_id, msisdn, "
        "       CASE WHEN txn_id % 55 = 0 THEN network_amount - 100 "
        "            ELSE network_amount END AS billing_amount, "
        "       timeStamp AS billed_at "
        "FROM network_refills WHERE txn_id % 40 <> 0 "
        "UNION ALL "
        # phantom billing rows with no matching network event (over-billing)
        "SELECT 900000 + i AS txn_id, 77000000 + i AS msisdn, "
        "       500.0 AS billing_amount, "
        "       (SELECT max(timeStamp) FROM network_refills) AS billed_at "
        "FROM range(1, 6) t(i)")

    return ["network_refills", "billing_export"]


# CCN star-schema child tables emitted by ccn_decode.py into <csv_dir>/ccn/.
# (glob pattern -> combined typed view). Kept OUT of the ccn family union because
# they live in a subfolder that load_csvs() does not scan.
CCN_CHILD_SPECS = [
    ("*.subscriptions.csv", "ccn_subscriptions"),
    ("*.creditcontrol.csv", "ccn_credit_control"),
    ("*.creditcontrol_items.csv", "ccn_credit_control_items"),
]


def create_ccn_child_tables(con, csv_dir):
    """Load the CCN child CSVs (subscriptions / credit-control) as flat tables.

    Each group is unioned across files into a ``<name>_raw`` text table and a
    typed view ``<name>`` (timestamps/ints inferred, identifiers kept as text),
    so servedSubscriptionID and creditControlRecords are queryable relationally
    instead of as JSON. Returns [(view, rows, files), ...].
    """
    child_dir = os.path.join(csv_dir, "ccn")
    created = []
    for pattern, name in CCN_CHILD_SPECS:
        paths = sorted(glob.glob(os.path.join(child_dir, pattern)))
        if not paths:
            continue
        raw = "%s_raw" % name
        con.execute(
            "CREATE OR REPLACE TABLE %s AS SELECT * FROM "
            "read_csv_auto(?, header=true, all_varchar=true, union_by_name=true)" % raw,
            [paths])
        cols = [r[0] for r in con.execute("DESCRIBE %s" % raw).fetchall()]
        typed_view(con, name, raw, cols)
        rows = con.execute("SELECT count(*) FROM %s" % name).fetchone()[0]
        created.append((name, rows, len(paths)))
    return created


def build(con, csv_dir):
    """Populate a connection from a CSV directory. Returns (loaded, views)."""
    loaded = load_csvs(con, csv_dir)
    views = create_family_views(con, loaded)
    create_recon_views(con)          # training aid: network vs billing reconciliation
    create_ccn_child_tables(con, csv_dir)   # CCN relational star-schema children
    return loaded, views


def main(argv=None):
    parser = argparse.ArgumentParser(description="Load decoded CDR CSVs into a DuckDB database.")
    parser.add_argument("--csv-dir", default=DEFAULT_CSV_DIR, help="folder with decoded *.csv (default: destination)")
    parser.add_argument("--db", default=DEFAULT_DB, help="output DuckDB file (default: destination/cdr.duckdb)")
    args = parser.parse_args(argv)

    csvs = glob.glob(os.path.join(args.csv_dir, "*.csv"))
    if not csvs:
        sys.stderr.write(
            "No CSVs in %s/. Decode with CSV output first, e.g.:\n"
            "    make sample FORMAT=all   (or  make decode FILE=... FORMAT=csv)\n" % args.csv_dir)
        return 1

    if os.path.exists(args.db):
        os.remove(args.db)                       # rebuild fresh
    con = duckdb.connect(args.db)
    loaded, views = build(con, args.csv_dir)
    # report the CCN child tables (created inside build) before closing
    children = [
        (name, con.execute("SELECT count(*) FROM %s" % name).fetchone()[0])
        for _pat, name in CCN_CHILD_SPECS
        if con.execute("SELECT count(*) FROM information_schema.tables "
                       "WHERE table_name = ?", [name]).fetchone()[0]
    ]
    con.close()

    print("DuckDB database: %s" % args.db)
    print("Tables:")
    for table, path, rows in loaded:
        print("  %-40s %6d rows   (%s)" % (table, rows, os.path.basename(path)))
    if views:
        print("Family views (query these):")
        for fam, tables, created in views:
            vlist = [v for v in created if not v.endswith("_raw")]
            print("  %-6s -> %s   (over %d file table%s)"
                  % (fam, ", ".join(vlist), len(tables), "" if len(tables) == 1 else "s"))
    if children:
        print("CCN relational children (join on record_index):")
        for name, rows in children:
            print("  %-28s %6d rows" % (name, rows))
    print("\nQuery it:")
    first_view = views[0][2][1] if views else loaded[0][0]
    print('  make query SQL="SELECT record_type, count(*) FROM %s GROUP BY 1"' % first_view)
    print("  make duck            # web SQL viewer")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
