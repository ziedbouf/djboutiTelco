-- ===========================================================================
-- 10_ccn_sessions.sql - per-subscriber activity, timespan, dates & duration
-- Run all:   make sql FILE=queries/10_ccn_sessions.sql
--
-- These RUN on the bundled CCN sample. Note: every record is an
-- OnlineCreditControlRecord = one charged SERVICE SESSION for the served
-- subscriber. There is no A->B call direction here (no calledPartyNumber /
-- trafficCase), so "entrant / sortant / received" queries live in
-- 20_ccn_call_direction.sql (for Diameter/RTC/SCFPDP/SCFSMS CCN files).
-- ===========================================================================

-- Per-subscriber activity summary: sessions, active days, first/last, span
-- (join-free so session counts are exact - one ccn row per CDR)
SELECT msisdn,
       count(*)                                   AS sessions,
       count(DISTINCT triggerTime::date)          AS active_days,
       min(triggerTime)                           AS first_seen,
       max(triggerTime)                           AS last_seen,
       date_diff('minute', min(triggerTime), max(triggerTime)) AS span_minutes
FROM ccn
GROUP BY msisdn
ORDER BY sessions DESC, span_minutes DESC
LIMIT 50;

-- Drill-down for ONE subscriber: every session with its charged duration
-- (edit the MSISDN below). A session may have >1 charged leg (cc_index).
SELECT f.record_index,
       f.triggerTime,
       f.serviceContextID,
       f.servingElement_value                     AS service_node,
       c.f4                                        AS charge_start,
       c.f3                                        AS charge_end,
       date_diff('second', c.f4, c.f3)            AS duration_sec,
       f.resultCodeName
FROM ccn f
LEFT JOIN ccn_credit_control c USING (source_file, record_index)
WHERE f.msisdn = 25377632171                       -- <-- change to your MSISDN
ORDER BY f.triggerTime, c.cc_index;

-- Sessions per day (dates)
SELECT triggerTime::date            AS day,
       count(*)                     AS sessions,
       count(DISTINCT msisdn)       AS distinct_subscribers
FROM ccn
GROUP BY 1
ORDER BY 1;

-- Session volume over time (per minute) - busy-period / timespan view
SELECT date_trunc('minute', triggerTime) AS minute,
       count(*)                          AS sessions
FROM ccn
GROUP BY 1
ORDER BY 1;

-- Session / charged-event DURATION distribution (seconds)
-- Duration = charge_end (f3) - charge_start (f4) from the SDP credit-control leg
SELECT count(*)                                          AS charged_legs,
       round(avg(date_diff('second', f4, f3)), 1)        AS avg_sec,
       min(date_diff('second', f4, f3))                  AS min_sec,
       median(date_diff('second', f4, f3))               AS median_sec,
       max(date_diff('second', f4, f3))                  AS max_sec
FROM ccn_credit_control
WHERE f3 IS NOT NULL AND f4 IS NOT NULL;

-- What was charged: service / charging context + serving node breakdown
SELECT serviceContextID,
       chargingContextID,
       servingElement_value          AS service_node,
       count(*)                      AS sessions,
       count(DISTINCT msisdn)        AS subscribers
FROM ccn
GROUP BY 1, 2, 3
ORDER BY sessions DESC;

-- Result-code distribution (RA/fraud angle: success vs failure share)
SELECT resultCode,
       resultCodeName,
       count(*)                                             AS sessions,
       round(100.0 * count(*) / sum(count(*)) OVER (), 2)   AS pct
FROM ccn
GROUP BY 1, 2
ORDER BY sessions DESC;

-- Longest charged sessions (top 20) - candidates for RA/fraud review
SELECT f.msisdn,
       f.triggerTime,
       date_diff('second', c.f4, c.f3) AS duration_sec,
       f.serviceContextID
FROM ccn f
JOIN ccn_credit_control c USING (source_file, record_index)
WHERE c.f3 IS NOT NULL AND c.f4 IS NOT NULL
ORDER BY duration_sec DESC
LIMIT 20;
