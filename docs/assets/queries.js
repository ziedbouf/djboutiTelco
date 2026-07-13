/* =============================================================================
 * queries.js — canonical Revenue-Assurance & Fraud query library.
 *
 * SINGLE SOURCE OF TRUTH. Loaded by both the training pages (docs/*.html via
 * site.js) and the SQL IDE (viewer/sql.html via <script src="/docs/assets/queries.js">).
 *
 * Every query below was validated against the bundled dataset (992 AIR type-A6
 * refill records, ~619,160 DJF, window 2026-05-12 23:57 -> 2026-05-13 01:17).
 * Numbers in the notes reflect that dataset; they update automatically if you
 * decode a larger batch (make batch).
 *
 * Each entry: { id, title, note, sql, expect }
 *   expect — a one-liner describing the result you should see, used in the
 *            training pages and the "control check" framing.
 * ========================================================================== */
(function (global) {
  "use strict";

  const RA = [
    {
      id: "ra-reconcile",
      title: "Period reconciliation (control total)",
      note: "The RA starting point: how many refills, and how much money, per hour. Reconcile this against the billing system's own totals — any difference is leakage.",
      expect: "3 hours (23,00,01); ~619,160 DJF total across 992 refills.",
      sql:
`-- Control totals per hour: count + value of refills
SELECT date_trunc('hour', timeStamp) AS hour,
       count(*)                       AS refills,
       round(sum(amount), 2)          AS total_djf
FROM air_a6
GROUP BY 1
ORDER BY 1;`
    },
    {
      id: "ra-by-channel",
      title: "Revenue by channel (attribution leakage)",
      note: "Every dollar should be attributable to a sales channel. Rows with an empty channel are revenue you cannot attribute — a classic assurance gap.",
      expect: "Evatis ~351,500 DJF; an '(unattributed)' bucket of ~170,160 DJF (28% of revenue).",
      sql:
`-- Revenue split by channel, with an explicit bucket for missing attribution
SELECT coalesce(nullif(channel, ''), '(unattributed)') AS channel,
       count(*)                                         AS refills,
       round(sum(amount), 2)                            AS total_djf,
       round(100.0 * sum(amount) / sum(sum(amount)) OVER (), 1) AS pct_of_revenue
FROM air_a6
GROUP BY 1
ORDER BY total_djf DESC;`
    },
    {
      id: "ra-unattributed",
      title: "Unattributed / unbillable records (amount at risk)",
      note: "Quantify the leakage: records missing the channel that should carry them. In this data the same 330 records are also missing account number and voucher type.",
      expect: "330 records, ~170,160 DJF at risk (33% of records).",
      sql:
`-- Records missing the fields needed to attribute/bill them
SELECT count(*)              AS records_at_risk,
       round(sum(amount), 2) AS amount_at_risk_djf,
       round(100.0 * count(*) / (SELECT count(*) FROM air_a6), 1) AS pct_of_records
FROM air_a6
WHERE channel = '' OR channel IS NULL;`
    },
    {
      id: "ra-sequence",
      title: "Sequence continuity — dropped-record check",
      note: "Each file numbers its records sequentially. A gap means a record was lost between the switch and the mediation layer = uncollected revenue. IMPORTANT: reconcile over ALL record types (the air view), not a filtered subset — filtering A6 only would show false gaps where A4 records sit.",
      expect: "0 gaps, 1,558 contiguous — collection is clean (a good control result).",
      sql:
`-- Per-file gaps in the record sequence number (over the full air view)
WITH seq AS (
  SELECT fileName,
         sequenceNumber
           - lag(sequenceNumber) OVER (PARTITION BY fileName ORDER BY sequenceNumber) AS step
  FROM air
  WHERE sequenceNumber IS NOT NULL
)
SELECT count(*) FILTER (WHERE step > 1) AS gaps_missing_records,
       count(*) FILTER (WHERE step = 1) AS contiguous,
       count(*) FILTER (WHERE step < 1) AS duplicates_or_resets
FROM seq;`
    },
    {
      id: "ra-duplicates",
      title: "Duplicate charging events (double-credit control)",
      note: "The same subscriber, amount and instant appearing twice would mean a replayed/duplicated CDR — the customer credited twice, revenue understated. This should return nothing in clean data.",
      expect: "0 rows — no double-crediting detected (a healthy control check).",
      sql:
`-- Exact-duplicate refill events (same msisdn + timestamp + amount)
SELECT msisdn, timeStamp, amount, count(*) AS occurrences
FROM air_a6
GROUP BY 1, 2, 3
HAVING count(*) > 1
ORDER BY occurrences DESC;`
    },
    {
      id: "ra-amount-sanity",
      title: "Amount sanity & outliers",
      note: "Refill amounts should sit inside a sane band. Zero/negative values or amounts far outside the norm are either errors (leakage) or fraud.",
      expect: "No zero/negative; a single 10,000 DJF value stands out (100x the 100 DJF floor).",
      sql:
`-- Distribution plus explicit out-of-band flag
SELECT amount,
       count(*) AS refills,
       CASE WHEN amount <= 0 OR amount > 5000 THEN 'OUT OF BAND' ELSE 'ok' END AS band
FROM air_a6
GROUP BY 1
ORDER BY amount DESC;`
    }
  ];

  const FRAUD = [
    {
      id: "fr-velocity",
      title: "Refill velocity (same MSISDN, short window)",
      note: "A single number receiving many top-ups in a tight window can signal voucher/reseller abuse or a compromised account. The whole dataset spans ~80 minutes, so 2+ refills here already means repeat activity in the window.",
      expect: "28 MSISDNs with 2+ refills; the busiest has 4.",
      sql:
`-- Numbers refilled 2+ times within the collection window
SELECT msisdn,
       count(*)              AS refills,
       round(sum(amount), 2) AS total_djf,
       min(timeStamp)        AS first_seen,
       max(timeStamp)        AS last_seen
FROM air_a6
GROUP BY 1
HAVING count(*) >= 2
ORDER BY refills DESC, total_djf DESC;`
    },
    {
      id: "fr-top-spenders",
      title: "Top value by MSISDN",
      note: "Rank subscribers by total top-up value. High rollers are legitimate VIPs or mules moving value — either way they deserve a look.",
      expect: "Led by the 10,000 DJF single refill; a handful clear 4,000+ DJF.",
      sql:
`-- Highest total refill value per number
SELECT msisdn,
       count(*)              AS refills,
       round(sum(amount), 2) AS total_djf,
       round(max(amount), 2) AS biggest_djf
FROM air_a6
GROUP BY 1
ORDER BY total_djf DESC
LIMIT 20;`
    },
    {
      id: "fr-highvalue",
      title: "High-value outlier refills",
      note: "Single large top-ups are rare and high-impact — worth a manual review each. Note which channel carried them.",
      expect: "5 refills >= 3,000 DJF, topped by a 10,000 DJF top-up on the CAC channel.",
      sql:
`-- Individual refills at or above 3,000 DJF
SELECT msisdn, amount AS amount_djf,
       coalesce(nullif(channel, ''), '(unattributed)') AS channel,
       timeStamp
FROM air_a6
WHERE amount >= 3000
ORDER BY amount_djf DESC;`
    },
    {
      id: "fr-structuring",
      title: "Structuring (many small refills)",
      note: "Splitting value into several small top-ups can be an attempt to stay under a review threshold. Flag numbers taking repeated sub-500 DJF refills.",
      expect: "2 MSISDNs with multiple sub-500 DJF refills (tighten/loosen the threshold to explore).",
      sql:
`-- Numbers with several small (< 500 DJF) refills
SELECT msisdn,
       count(*)              AS small_refills,
       round(sum(amount), 2) AS total_djf
FROM air_a6
WHERE amount < 500
GROUP BY 1
HAVING count(*) >= 2
ORDER BY small_refills DESC, total_djf DESC;`
    },
    {
      id: "fr-offhours",
      title: "Off-hours concentration",
      note: "When does activity happen? A spike in the small hours can indicate automated/scripted abuse rather than real customers.",
      expect: "100% of refills fall in 23:00–01:59 — hour 00 alone is 791 refills / ~500,300 DJF.",
      sql:
`-- Refill volume and value by hour of day
SELECT hour(timeStamp) AS hour_of_day,
       count(*)              AS refills,
       round(sum(amount), 2) AS total_djf
FROM air_a6
GROUP BY 1
ORDER BY refills DESC;`
    },
    {
      id: "fr-rare-channel",
      title: "Rare-channel anomaly",
      note: "Channels that almost never appear are worth scrutiny — a mis-configured or rogue channel can leak or launder value.",
      expect: "Low-volume channels such as Fleex (1) and SabaAB (2) surface.",
      sql:
`-- Channels responsible for very few refills
SELECT coalesce(nullif(channel, ''), '(unattributed)') AS channel,
       count(*)              AS refills,
       round(sum(amount), 2) AS total_djf
FROM air_a6
GROUP BY 1
HAVING count(*) <= 3
ORDER BY refills ASC;`
    },
    {
      id: "fr-currency",
      title: "Currency anomaly (control)",
      note: "This is a single-currency (DJF) operation, so any other currency would be an anomaly. Returns nothing here — a control that proves the rule is wired correctly.",
      expect: "0 rows — all refills are DJF (a healthy control check).",
      sql:
`-- Any refill not in the expected currency
SELECT msisdn, amount, currency, timeStamp
FROM air_a6
WHERE currency <> 'DJF'
ORDER BY timeStamp;`
    }
  ];

  // Progressive hands-on exercises for the lab page (each opens in the editor).
  const LAB = [
    {
      id: "lab-1",
      title: "1 · Your first query",
      note: "Return the first 20 refills. Click a table in the sidebar to see its columns.",
      expect: "20 rows across the air_a6 columns.",
      sql: `SELECT * FROM air_a6 LIMIT 20;`
    },
    {
      id: "lab-2",
      title: "2 · Filter & sort",
      note: "Show refills of 2,000 DJF or more, newest first.",
      expect: "The high-value refills, ordered by time.",
      sql:
`SELECT msisdn, amount, channel, timeStamp
FROM air_a6
WHERE amount >= 2000
ORDER BY timeStamp DESC;`
    },
    {
      id: "lab-3",
      title: "3 · Aggregate",
      note: "Total refill value per channel. Add round(...) to tidy the money column.",
      expect: "One row per channel with counts and totals.",
      sql:
`SELECT channel, count(*) AS refills, round(sum(amount), 2) AS total_djf
FROM air_a6
GROUP BY 1
ORDER BY total_djf DESC;`
    },
    {
      id: "lab-4",
      title: "4 · HAVING (find repeats)",
      note: "Keep only numbers refilled more than once — your first fraud signal.",
      expect: "MSISDNs with 2+ refills.",
      sql:
`SELECT msisdn, count(*) AS refills, round(sum(amount), 2) AS total_djf
FROM air_a6
GROUP BY 1
HAVING count(*) > 1
ORDER BY refills DESC;`
    },
    {
      id: "lab-5",
      title: "5 · Time functions",
      note: "Use hour(timeStamp) to see when activity concentrates.",
      expect: "Refills bucketed by hour of day.",
      sql:
`SELECT hour(timeStamp) AS hour_of_day, count(*) AS refills
FROM air_a6
GROUP BY 1
ORDER BY 1;`
    },
    {
      id: "lab-6",
      title: "6 · Window functions",
      note: "Rank each channel's biggest refills with row_number(). A taste of analytics SQL.",
      expect: "Top 3 refills within each channel.",
      sql:
`SELECT * FROM (
  SELECT channel, msisdn, amount,
         row_number() OVER (PARTITION BY channel ORDER BY amount DESC) AS rnk
  FROM air_a6
  WHERE channel <> ''
) WHERE rnk <= 3
ORDER BY channel, rnk;`
    }
  ];

  global.CDR_QUERIES = { ra: RA, fraud: FRAUD, lab: LAB };
})(typeof window !== "undefined" ? window : this);
