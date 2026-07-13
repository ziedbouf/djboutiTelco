-- ===========================================================================
-- 00_helpers.sql - general helper queries for the decoded CDR database
-- Run all:   make sql FILE=queries/00_helpers.sql
-- Run one:   copy a single statement into  make query SQL="..."  or the SQL viewer
-- These are read-only and safe on any loaded data (AIR + CCN).
-- ===========================================================================

-- Available tables and views
SELECT table_name, table_type
FROM information_schema.tables
ORDER BY (table_type = 'VIEW') DESC, table_name;

-- CCN dataset overview (records, distinct subscribers, time span)
SELECT count(*)                       AS cdrs,
       count(DISTINCT msisdn)         AS distinct_msisdn,
       count(DISTINCT imsi)           AS distinct_imsi,
       min(triggerTime)               AS first_event,
       max(triggerTime)               AS last_event,
       date_diff('minute', min(triggerTime), max(triggerTime)) AS span_minutes
FROM ccn;

-- Row counts of the CCN relational (star-schema) tables
SELECT 'ccn'                      AS "table", count(*) AS rows FROM ccn
UNION ALL SELECT 'ccn_subscriptions',        count(*) FROM ccn_subscriptions
UNION ALL SELECT 'ccn_credit_control',       count(*) FROM ccn_credit_control
UNION ALL SELECT 'ccn_credit_control_items', count(*) FROM ccn_credit_control_items
ORDER BY 1;

-- Which party / direction columns exist on the ccn view?
-- (OnlineCreditControlRecord has none; Diameter/RTC/SCFPDP/SCFSMS add
--  trafficCase, calledPartyNumber, callingPartyNumber, etc. - see 20_*.sql)
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_name = 'ccn'
  AND (lower(column_name) LIKE '%party%'
    OR lower(column_name) LIKE '%msisdn%'
    OR lower(column_name) LIKE '%imsi%'
    OR lower(column_name) LIKE '%number%'
    OR lower(column_name) LIKE '%serving%'
    OR lower(column_name) LIKE '%traffic%')
ORDER BY column_name;
