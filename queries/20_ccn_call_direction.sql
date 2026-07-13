-- ===========================================================================
-- 20_ccn_call_direction.sql - entrant / sortant / received CALL analytics
-- Run all:   make sql FILE=queries/20_ccn_call_direction.sql
--
-- IMPORTANT: these need call DIRECTION, which the bundled OnlineCreditControl
-- sample does NOT have. They apply to the direction-carrying CCN record types:
--   DiameterCreditControlRecord, RTCCreditControlRecord, SCFPDPRecord,
--   SCFSMSMORecord  - which the decoder maps with a `trafficCase` column
--   (originating* / terminating* / forwarded*) and a `calledPartyNumber`.
-- Direction convention (spec TrafficCase enum):
--   originating* = SORTANT (outgoing)   terminating* = ENTRANT (incoming/received)
--   forwarded*   = forwarded
-- Served subscriber column differs per record type, so we COALESCE:
--   servedMSISDN (SMS) / subscriberID (Diameter,RTC) / subscriberNumber (SCFPDP).
-- Running these on the Online-only sample will report "column not found" - that
-- is expected; load a Diameter/RTC/SCFPDP/SCFSMS file first.
-- ===========================================================================

-- Overall call-direction breakdown
SELECT CASE
         WHEN trafficCase LIKE 'originating%' THEN 'sortant (outgoing)'
         WHEN trafficCase LIKE 'terminating%' THEN 'entrant (incoming)'
         WHEN trafficCase LIKE 'forwarded%'   THEN 'forwarded'
         ELSE 'other/unknown'
       END                        AS direction,
       count(*)                   AS calls
FROM ccn
GROUP BY 1
ORDER BY calls DESC;

-- Entrant / sortant / received counts PER SUBSCRIBER
-- ("received" = incoming/terminating calls the subscriber got)
WITH calls AS (
    SELECT COALESCE(servedMSISDN, subscriberID, subscriberNumber) AS msisdn,
           CASE
             WHEN trafficCase LIKE 'originating%' THEN 'sortant'
             WHEN trafficCase LIKE 'terminating%' THEN 'entrant'
             WHEN trafficCase LIKE 'forwarded%'   THEN 'forwarded'
             ELSE 'other'
           END AS direction
    FROM ccn
)
SELECT msisdn,
       count(*) FILTER (WHERE direction = 'sortant')   AS sortant_calls,
       count(*) FILTER (WHERE direction = 'entrant')   AS entrant_calls,
       count(*) FILTER (WHERE direction = 'entrant')   AS received_calls,   -- = entrant
       count(*) FILTER (WHERE direction = 'forwarded') AS forwarded_calls,
       count(*)                                        AS total_calls
FROM calls
GROUP BY msisdn
ORDER BY total_calls DESC
LIMIT 50;

-- All calls for ONE subscriber, with direction, called party and duration
-- (edit the MSISDN below)
SELECT triggerTime,
       CASE
         WHEN trafficCase LIKE 'originating%' THEN 'sortant'
         WHEN trafficCase LIKE 'terminating%' THEN 'entrant'
         WHEN trafficCase LIKE 'forwarded%'   THEN 'forwarded'
         ELSE 'other'
       END                            AS direction,
       callingPartyNumber             AS a_party,
       calledPartyNumber              AS b_party,
       chargedDuration                AS duration_sec,
       finalCharge,
       trafficCase
FROM ccn
WHERE COALESCE(servedMSISDN, subscriberID, subscriberNumber) = 25377214788   -- <-- edit
ORDER BY triggerTime;

-- Call duration / timespan by direction (chargedDuration is in seconds)
SELECT CASE
         WHEN trafficCase LIKE 'originating%' THEN 'sortant'
         WHEN trafficCase LIKE 'terminating%' THEN 'entrant'
         WHEN trafficCase LIKE 'forwarded%'   THEN 'forwarded'
         ELSE 'other'
       END                                AS direction,
       count(*)                           AS calls,
       sum(chargedDuration)               AS total_sec,
       round(avg(chargedDuration), 1)     AS avg_sec,
       max(chargedDuration)               AS max_sec
FROM ccn
GROUP BY 1
ORDER BY calls DESC;

-- Daily incoming vs outgoing (dates)
SELECT triggerTime::date                                              AS day,
       count(*) FILTER (WHERE trafficCase LIKE 'originating%')        AS sortant,
       count(*) FILTER (WHERE trafficCase LIKE 'terminating%')        AS entrant,
       count(*) FILTER (WHERE trafficCase LIKE 'forwarded%')          AS forwarded,
       count(*)                                                       AS total
FROM ccn
GROUP BY 1
ORDER BY 1;

-- Most-called destinations (top B-numbers)
SELECT calledPartyNumber                                              AS b_party,
       count(*)                                                       AS calls,
       count(DISTINCT COALESCE(servedMSISDN, subscriberID, subscriberNumber)) AS distinct_callers
FROM ccn
WHERE calledPartyNumber IS NOT NULL
GROUP BY 1
ORDER BY calls DESC
LIMIT 25;
