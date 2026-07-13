# CDR Decoding Toolkit

Python utilities to decode telecom **CDR** (Call/Charging Detail Record) files.
First target: **AIR** (Account Information Request) records, as produced by the
Ericsson charging system.

Decoding is done with [pycrate](https://github.com/pycrate-org/pycrate)'s generic
ASN.1 **BER** codec (`ASN1CodecBER.decode_tlv`). AIR files are a flat
concatenation of BER-encoded records; the codec walks each one as a
Tag-Length-Value tree **without** needing the proprietary ASN.1 spec, so it works
out of the box and you can layer field names on top as you learn the format.

## Layout

```
cdrDecoding/
├── Makefile            # command shortcuts (see `make help`)
├── SETUP.md            # step-by-step Windows setup guide
├── requirements.txt    # pinned dependencies: pycrate, duckdb
├── scripts/
│   └── bootstrap.ps1   # Windows one-shot installer (make bootstrap)
├── src/
│   ├── cdr_decode.py   # the generic AIR decoder CLI
│   ├── ccn_decode.py   # dedicated spec-driven CCN decoder (DRPL CDRCCN v4.4)
│   ├── check_binary.py # smart input checker (recommends how to decode a file)
│   ├── scaffold_map.py # generate a field map from a sample (make map)
│   ├── load_duckdb.py  # load decoded CSVs into DuckDB
│   ├── duck_query.py   # SQL query CLI (make query)
│   ├── duck_server.py  # DuckDB-backed web SQL viewer backend (make duck)
│   └── mapping/
│       ├── air_fields.json # tag-number -> field-name map for AIR records
│       ├── ccn_fields.json # CCN CHOICE/field labels (generic fallback only)
│       └── occ_fields.json # template (fill from an OCC sample)
├── specs/              # format specifications (e.g. DRPL CDRCCN Version 4.4.pdf)
├── queries/            # reusable, version-controlled SQL library (make sql FILE=…)
│   ├── 00_helpers.sql
│   ├── 10_ccn_sessions.sql
│   └── 20_ccn_call_direction.sql
├── viewer/
│   ├── index.html      # self-contained web CSV viewer (no build, no deps)
│   ├── sql.html        # web SQL console (DuckDB) — the "duck viewer"
│   └── saved_queries.default.json # tracked query library, seeds the SQL viewer
├── data/               # sample input (the provided AIR.gz)
├── source/             # drop files here for batch decoding
└── destination/        # decoded output (.json / .txt / .csv / cdr.duckdb)
```

## Setup (local virtual environment)

**New Windows workstation?** See **[SETUP.md](SETUP.md)** for a full step-by-step
guide (Git, Python, Make, folders). The short version:

```bash
make bootstrap    # (Windows) install git+python+make via winget, then build .venv
make doctor       # verify the required tools are installed and on PATH
```

If you already have Git, Python 3.9+ and Make, just build the environment:

```bash
make install      # creates ./.venv and installs pycrate + duckdb from requirements.txt
```

This uses a project-local `.venv` so the system Python stays clean and the
dependency set is reproducible from `requirements.txt`.

## Usage

```bash
make check  FILE=data/your.AIR.gz # inspect a file & get a decoding recommendation
make sample                       # decode the bundled AIR sample in ./data -> ./destination
make ccn                          # decode the bundled CCN sample in ./source -> ./destination
make decode FILE=data/AIROUTPUTCDR_4007_6320_20260512-235715.AIR.gz
make decode-ccn FILE=source/your.CCN          # decode a CCN file with the CCN decoder
make batch  SRC=source            # decode every file in ./source -> ./destination
make decode FILE=x.AIR DEST=out FORMAT=csv    # override output dir / format
make viewer                       # open the web CSV viewer at localhost:8000
make duckdb                       # load decoded CSVs into destination/cdr.duckdb
make query SQL="SELECT ..."       # run a single ad-hoc SQL query
make sql FILE=queries/10_ccn_sessions.sql  # run a .sql file from the query library
make duck                         # web SQL viewer (DuckDB) at localhost:8000
make clean                        # delete decoded output
```

`FILE`/`SRC` accept both compressed (`.gz`) and raw `.AIR` files. `FORMAT` is
`json`, `text`, `csv`, `both` (json+text, default), or `all` (json+text+csv).

You can also call the script directly (handy for scripting / other shells):

```bash
.venv/Scripts/python src/cdr_decode.py data/*.AIR.gz --out destination --format both
```

## Output

For each input file `NAME.AIR.gz` two artefacts land in `destination/`:

* **`NAME.json`** — structured decode: every record as a nested tree of
  `{tag, class, field?, value|children}`. Each primitive `value` carries `hex`
  plus a best-effort `text` and/or `int`, and recognised timestamps get an ISO
  `timestamp`.
* **`NAME.txt`** — the same data as an indented, human-readable tree:

  ```
  ===== record 0 =====
  [6] AIR record (type A6):
    [3] subscriberId = '46149305'
    [5] timeStamp = 20260512235723+0300  (2026-05-12T23:57:23+03:00)
    [13] amount = '500.000000'
    [14] currency = 'DJF'
    [22] msisdn = '77853942'
    ...
  ```

* **`NAME.csv`** (with `FORMAT=csv` or `all`) — one row per record. Top-level
  fields become columns (`subscriberId`, `amount`, `currency`, `msisdn`, …);
  the column set is the union across all records. Nested structures
  (`accountBalanceList`, `validityList`, …) are kept as compact JSON in a single
  cell, which the web viewer can expand. Written UTF-8-BOM so it opens cleanly in
  Excel.

## Web CSV viewer

A dependency-free, single-file viewer at `viewer/index.html`:

```bash
make viewer          # serves http://localhost:8000/viewer/  (set PORT=… to change)
```

Then either **drag a CSV onto the page** / click **Open CSV**, or auto-load one
from the destination folder via a query string:

```
http://localhost:8000/viewer/?file=AIROUTPUTCDR_4007_6320_20260512-235715.csv
```

It gives you sortable columns (click a header), a live row filter, row/column
counts, and click-to-expand pretty-printed JSON for the nested cells. It also
works by just opening the HTML file directly (file picker / drag-and-drop only;
the `?file=` auto-load needs the server because browsers block `file://` fetches).

## SQL analysis with DuckDB ("duck viewer")

Once you've decoded to CSV (`FORMAT=csv` or `all`), you can run SQL over the
records with [DuckDB](https://duckdb.org/) — no database server, it queries the
CSVs in place.

```bash
make duckdb                       # build destination/cdr.duckdb from the CSVs
make tables                       # list available tables & views
make query SQL="SELECT record_type, count(*) n, round(sum(amount),2) total
                FROM air_a6 GROUP BY 1 ORDER BY n DESC"
```

Tables & views:

* one **table per CSV file** (named after the file) — useful for provenance;
* `<fam>_raw` — text union of all same-family files (lossless);
* `<fam>` — typed view over **all** records of a family (e.g. `air`);
* **`<fam>_<recordtype>`** — typed view per record type, e.g. **`air_a6`** and
  **`air_a4`**.

**Use the per-record-type views (`air_a6`) for analysis.** Column types are
inferred from the data: numeric fields become `DOUBLE`/`BIGINT`, 14-digit
datetimes become `TIMESTAMP`, and identifier fields with leading zeros (account
numbers) stay text — so `WHERE amount > 100`, `WHERE msisdn = 77853942` and
`date_trunc('day', timeStamp)` all just work. (Type inference is per record
type, because A4 and A6 reuse the same column names for different fields — on the
combined `air` view a mixed column like `amount` stays text.)

Queries work even before `make duckdb` — the CLI/viewer build an in-memory DB
from the CSVs on the fly.

### Web SQL viewer ("duck viewer")

```bash
make duck            # serves http://localhost:8000/viewer/sql.html (set PORT=…)
```

A browser SQL console backed by DuckDB:

* **SQL editor** (Ctrl/Cmd+Enter to run); results in a sortable table with
  click-to-expand JSON cells;
* **Chart tab** — pick a chart type (bar / line / area / pie / scatter) and the
  X / Y columns and Draw; charts are rendered as dependency-free SVG;
* **Save query** — name and persist queries (stored in
  `destination/saved_queries.json`); they appear in the sidebar to re-run or
  delete;
* **Export CSV** of the current result;
* sidebar lists every view/table + columns (click to insert) and one-click
  sample queries.

Only read-only statements (`SELECT`/`WITH`/`PRAGMA`/…) are accepted; results are
capped at 5000 rows.

> Example findings on the bundled batch: 1,573 type-A6 refill records,
> 1,520 distinct MSISDNs, ~967,239 DJF total.

## Training portal (Revenue Assurance & Fraud)

A self-contained web portal for a 4-hour revenue-assurance / fraud workshop ships in
`docs/`, served by the same DuckDB backend as the SQL editor:

```bash
make train                        # http://localhost:8000/docs/  (set PORT=… to change)
# (make duck also serves it; the root URL now lands on the portal home)
```

Branded for **Djibouti Telecom** (navy + orange) with an **EN / FR language switch** in the
nav (translations via co-located `data-fr` attributes; English is the default). Top-level menu:
**Home · Platform · Decoding · SQL & Data · Dashboard · Fraud**, where *Decoding* and *SQL & Data*
are clusters with their own sub-navigation (Decoding = CDR decoding + the pycrate library). It
contains:

* A static **Revenue Assurance Dashboard** (`docs/dashboard.html`, shared `docs/assets/charts.js`):
  fixed-layout KPI tiles + charts computed live; click **SQL** on any chart to see the query behind
  it and open it in the editor.

* **Home + agenda** (`docs/index.html`) with a live environment status pulled from the DB.
* **Module pages** — the data platform (`platform.html`), the ASN.1-BER decoders
  (`decoders.html`), a **pycrate deep dive** covering the library's full ASN.1 / telecom
  capabilities (`pycrate.html`), and fraud management (`fraud.html`).
* A consolidated **“SQL & Data”** cluster with its own sub-navigation: an overview/learning
  path (`academy.html`), **Foundations** (`sql-foundations.html` — what SQL is, keys &
  relationships), a two-level **SQL course** — Basics (`sql-basics.html`) and Intermediate
  (`sql-intermediate.html`, up to window functions & CTEs) — a **reconciliation capstone**
  (`sql-reconciliation.html` — revenue assurance as JOIN-based reconciliation), a hands-on lab
  (`lab.html`), storage design (`storage.html`) and polyglot persistence (`polyglot.html`).
* Two **reconciliation views** built by `load_duckdb.py` for the JOIN lessons:
  `network_refills` (source of truth, stable `txn_id`) and `billing_export` (a *simulated*
  billing extract with deterministic discrepancies — ~24 missing = leakage, 16 mis-rated,
  5 phantom), so anti-join / delta queries return real, explainable results.
* A curated **Revenue-Assurance & Fraud query library** (`docs/assets/queries.js`) — the
  single source of truth shared by the pages' *“Try it”* buttons and the editor's panel.

The **SQL editor** (`viewer/sql.html`) is a full IDE running native DuckDB SQL: syntax
highlighting, schema-aware autocomplete (`Ctrl/Cmd+Space`), query history, one-click
**Format** / **Explain**, run-selection, comment toggle (`Ctrl+/`), **CSV & JSON export**, charts
(bar/line/area/pie/**donut**/scatter), saved queries and an EN/FR switch. The **Revenue-Assurance
& Fraud query panel** sits on the right and is toggled by the header **hamburger** (☰). Pages hand
a query to it via `?q=<sql>&run=1`.

Everything is dependency-free static HTML/JS/CSS (no CDN, no build). Decode with CSV output
first so the DB has data (`make sample FORMAT=all` or `make batch SRC=source FORMAT=all`).

## Smart input checker

Not sure what a file is or how to decode it? Ask the checker:

```bash
make check FILE=data/your.AIR.gz   # one file
make check-all SRC=source          # everything in SRC + data/
```

It detects gzip compression, probes for an ASN.1 BER/DER structure (counting
top-level records and reporting the first tag), recognises plain text / CSV, and
prints the exact next command — e.g. for the sample it reports *“ASN.1 BER/DER
structure, 125 records, first tag 0xa6 (context-specific, constructed) → AIR
CDR”* and tells you to run `make decode`. If a file doesn't cleanly parse from
offset 0 it flags that (possible header, truncation, or different container).

## Field names & CDR families (AIR / CCN / OCC)

Field labels live in `src/mapping/<type>_fields.json` and map context-specific
**tag numbers** to readable names for a record's direct fields. The decoder
**auto-selects the map by file name**: a file containing `AIR`/`CCN`/`OCC` uses
`air_fields.json` / `ccn_fields.json` / `occ_fields.json` respectively (override
with `--field-map`). Each run prints which map it used: `[map: air_fields.json]`.

* `air_fields.json` is populated (best-effort, inferred from the sample — not an
  official spec).
* `occ_fields.json` ships as an **empty template**. OCC is a proprietary Ericsson
  format with its **own, independent tag numbering** — AIR's numbers do not carry
  over — so it must be filled from a real sample or the operator's spec.
* `ccn_fields.json` is a labelling hint for the **generic fallback only**; CCN has
  a proper decoder — see below.

Unmapped tags are always still decoded and shown by their raw number (`tag[N]`),
and nested structures are intentionally left unlabelled (the same tag numbers
mean different things at different depths).

### CCN records — dedicated spec-driven decoder

CCN (Charging Control Node) records **cannot** be handled by the flat tag→name
map approach above: the file is a flat concatenation of BER records where every
record is one alternative of the `ChargingDataOutputRecord` **CHOICE**
(`SCFPDPRecord`, `SCFSMSMORecord`, `DiameterCreditControlRecord`,
`FBCRatingRecord`, `RTCCreditControlRecord`, `OnlineCreditControlRecord`), and
each alternative **reuses the same context tag numbers for different fields**
with type-specific leaf encodings. So CCN gets its own decoder,
`src/ccn_decode.py`, whose schema is transcribed from the ASN.1 in
`specs/DRPL CDRCCN Version 4.4.pdf`. It knows how to decode:

* **TimeStamp** (9-octet nibble-swapped BCD + ASCII sign) → `YYYYMMDDHHMMSS+ZZZZ`
  (same compact form as AIR, so DuckDB casts it to `TIMESTAMP`);
* **AddressString / IMSI** (TBCD digits) → plain phone-number / IMSI strings;
* **ChargedDuration / DataVolume / …** (32-bit unsigned octet strings) → integers;
* **MoneyAmount** (ASCII) and the spec's **enumerations** (`cdrReason`,
  `trafficCase`, `teleServiceCode`, `currencyType`, `subscriptionIDType`, …);
* nested `SEQUENCE` / `SEQUENCE OF` / `CHOICE` structures (servedSubscriptionID,
  correlationID, servingElement, accumulator & dedicated-account info, …).

The `creditControlRecords` field (an SDP sub-record whose layout lives in a
separate document, Ref [4], not shipped here) is decoded generically as a
tag-labelled tree so no data is lost.

**Relational (star-schema) output for SQL.** The JSON / text outputs keep the
full nested tree, but for CSV / DuckDB the one-to-many and CHOICE fields are
**exploded** so every column is a plain scalar (no JSON dicts to dig through).
The decoder writes a fact CSV plus child CSVs under `destination/ccn/`, and
`load_duckdb.py` turns them into these tables — all joinable on
`(source_file, record_index)`:

| Table | Grain | Notes |
|-------|-------|-------|
| **`ccn`** | one row per CDR | scalar columns only; `correlationID`/`servingElement` flattened to `*_type` / `*_value`; `msisdn`/`imsi` lifted from `servedSubscriptionID`; `resultCodeName` label; `subscription_count` / `credit_control_count` |
| **`ccn_subscriptions`** | one row per served identity | `id_type` (`endUserE164`/`endUserIMSI`/…), `id_value` |
| **`ccn_credit_control`** | one row per SDP sub-record | scalar leaves as `f<tag>` columns (`f3`/`f4` are event `TIMESTAMP`s) |
| **`ccn_credit_control_items`** | one row per SDP leaf | tall `(path, value)`, e.g. `path='10.16.1.7'` → served MSISDN — for the deep, external-spec SDP internals |

```bash
make ccn                              # decode -> destination/*.{json,txt,csv} + destination/ccn/*.csv
make decode-ccn FILE=source/your.CCN  # any CCN file
make duckdb                           # load the fact + child tables
make query SQL="SELECT resultCodeName, count(*) FROM ccn GROUP BY 1"

# joins are now trivial, e.g. each CDR with its served IMSI and event time:
make query SQL="SELECT f.msisdn, s.id_value AS imsi, c.f3 AS event_time
                FROM ccn f
                JOIN ccn_subscriptions s USING(source_file, record_index)
                JOIN ccn_credit_control c USING(source_file, record_index)
                WHERE s.id_type='endUserIMSI' LIMIT 10"
```

#### Parties in CCN data (calling vs called)

The **`OnlineCreditControlRecord`** type — 100 % of the bundled CCN sample — has
**no `calledPartyNumber`** (no dialled B-number). It charges a *service session*,
so the party it carries is the **served / charged subscriber**: `msisdn` (E.164)
and `imsi`, with `servingElement` (the MSC / service node) and
`serviceContextID` / `chargingContextID` identifying *what* was used. A scan of
the exploded SDP internals confirms no distinct B-number is present.

`calledPartyNumber` (and `callingPartyNumber`, `destinationNumber`,
`redirectingPartyNumber`) **are** defined for the other CCN record types
(`DiameterCreditControlRecord`, `RTCCreditControlRecord`, `SCFPDPRecord`,
`SCFSMSMORecord`) and the decoder maps them automatically — so if you decode one
of those files, the called party simply appears as a column:

```sql
-- only for Diameter/RTC/SCFPDP/SCFSMS CCN files (not OnlineCreditControlRecord):
SELECT msisdn AS calling_party, calledPartyNumber AS called_party FROM ccn;
```

#### Query library

Two complementary libraries ship with the repo:

* **`queries/*.sql`** — version-controlled SQL files (kept out of `source/` and
  `destination/` so `make clean` never touches them). Run a whole file with
  `make sql FILE=queries/10_ccn_sessions.sql` (each `;`-separated statement is run
  and titled), or copy one query into `make query SQL="…"` / the web viewer:
  * `00_helpers.sql` — tables list, CCN overview, star-schema row counts, party-column check
  * `10_ccn_sessions.sql` — **runs on the sample**: per-subscriber activity,
    timespan, dates, **session duration**, service breakdown, result codes
  * `20_ccn_call_direction.sql` — **entrant / sortant / received** call analytics;
    a template for direction-carrying CCN files (Diameter/RTC/SCFPDP/SCFSMS) whose
    records have `trafficCase` + `calledPartyNumber` (see `queries/README.md`)
* **`viewer/saved_queries.default.json`** — seeds the **SQL viewer's** *Saved*
  panel on first run (and re-seeds after `make clean`); open them in `make duck` /
  `make train`.

### Generating a CCN/OCC map from a sample

Don't hand-write the numbers — derive them from data:

```bash
make map FILE=source/your.CCN TYPE=ccn      # writes src/mapping/ccn_fields.json
make map FILE=source/your.OCC TYPE=occ [FORCE=1]
```

The scaffolder decodes the sample and fills the file with **every observed
record type and field tag**, each annotated under `_observed` with a sample
value, inferred kind (string/integer/timestamp/group) and how often it was seen
— e.g. `tag 5 -> {kind: timestamp, sample: 20260512235723+0300, seen: 85}`. You
then just fill in the `fields` names (pick from the bundled
`_field_name_catalog`) and re-run `make decode`; labels apply automatically. Use
`FORCE=1` to overwrite an existing map.

## Notes

* The decoder is format-agnostic at the BER level, so it also handles the other
  record types present in AIR files (e.g. type-A4 records) — only the field
  labels are AIR-specific.
* Bad/truncated records in a batch are reported to stderr and skipped so one
  corrupt file doesn't abort the whole run.
