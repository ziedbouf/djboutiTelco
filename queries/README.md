# `queries/` — reusable SQL library

Version-controlled SQL helpers for the decoded CDR database. Kept **separate from
`source/` and `destination/`** (which are git-ignored, regenerable data) so the
queries are never lost to `make clean` and can be reviewed/shared like code.

## How to run

```bash
make sql FILE=queries/10_ccn_sessions.sql    # run every statement in a file
make query SQL="SELECT ... FROM ccn ..."     # run a single ad-hoc query
make duck                                    # paste any of these into the web SQL viewer
```

`make sql` runs each `;`-separated statement and prints its result (using the
first `-- comment` line as a title); a statement that errors is reported and the
rest keep running.

> Data must be loaded first: `make ccn && make duckdb` (CCN) / `make sample FORMAT=all && make duckdb` (AIR).

## Files

| File | Runs on the bundled CCN sample? | Contents |
|------|:--:|----------|
| **`00_helpers.sql`** | ✅ | tables/views list, CCN overview, star-schema row counts, party-column check |
| **`10_ccn_sessions.sql`** | ✅ | per-subscriber activity, timespan, dates, **session duration**, service breakdown, result codes, longest sessions |
| **`20_ccn_call_direction.sql`** | ⚠️ template | **entrant / sortant / received** call counts, direction by subscriber, called-party (B-number) analytics, duration by direction, daily in/out |

## Read this first — calls vs sessions in CCN

The bundled CCN sample is **100 % `OnlineCreditControlRecord`**: each record is a
charged **service session** for the *served subscriber*. It has **no call
direction and no called party** (`OnlineCreditControlRecord` defines neither in
the spec). So on this data:

- the party is the **served subscriber** (`msisdn`, `imsi`);
- there is **no entrant / sortant / received** split — use `10_ccn_sessions.sql`
  for per-subscriber activity, timespan and duration instead.

**Entrant / sortant / received** only become real for the CCN record types that
carry `trafficCase` (**Diameter, RTC, SCFPDP, SCFSMS**). `20_ccn_call_direction.sql`
holds those queries, ready to run the moment you decode such a file — the decoder
adds `trafficCase`, `calledPartyNumber`, `callingPartyNumber`, `chargedDuration`,
etc. as columns automatically. Direction mapping used there:

| `trafficCase` | Direction |
|---------------|-----------|
| `originating…` | **sortant** (outgoing) |
| `terminating…` | **entrant** (incoming / received) |
| `forwarded…` | forwarded |
