#!/usr/bin/env python3
"""
Spec-driven decoder for Ericsson CCN (Charging Control Node) CDR files.

Unlike the AIR decoder (``cdr_decode.py``), which walks the BER tree generically
and applies a flat tag->name map, CCN records are *polymorphic*: the file is a
flat concatenation of ASN.1 BER records where each top-level record is one
alternative of the ``ChargingDataOutputRecord`` CHOICE (SCFPDPRecord,
SCFSMSMORecord, DiameterCreditControlRecord, FBCRatingRecord,
RTCCreditControlRecord, OnlineCreditControlRecord). Every alternative reuses the
same context tag numbers ([0], [1], ...) for *different* fields, and the leaf
values need type-aware decoding (BCD timestamps, TBCD phone numbers, 32-bit
duration octet-strings, ASCII money amounts, enumerations).

So this decoder carries the ASN.1 schema from the specification
(``specs/DRPL CDRCCN Version 4.4.pdf``) as data: a per-record-type field table
plus nested SEQUENCE / CHOICE sub-schemas, and a small set of value codecs that
match the "Charging Data Parameter Types" section of the spec.

The ``creditControlRecords`` field ([13] of OnlineCreditControlRecord) is a
SEQUENCE OF SDPCreditControlRecord, whose layout is defined in a *separate*
document (Detail Record Parameter List Credit Control Record, Ref [4]) that is
not shipped here; those sub-records are therefore decoded generically as a
tag-labelled tree so no information is lost.

For each input file we emit, into the destination folder (same as AIR):
  * ``<name>.json`` - one clean, named object per record
  * ``<name>.txt``  - indented, human-readable tree
  * ``<name>.csv``  - one row per record; scalar fields as columns, nested
                      structures kept as compact JSON cells, plus convenience
                      ``msisdn`` / ``imsi`` columns lifted from servedSubscriptionID

Timestamps are emitted in the same compact ``YYYYMMDDHHMMSS+ZZZZ`` form the AIR
pipeline uses, so ``load_duckdb.py`` type-inference casts them to TIMESTAMP.

Usage:
    python ccn_decode.py INPUT [INPUT ...] --out DESTINATION [--format all]

INPUT may be a single file or a directory (every file inside is decoded).
"""

import argparse
import csv
import gzip
import json
import os
import sys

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


# --------------------------------------------------------------------------- #
# Enumerations (section 2.4 of the spec)
# --------------------------------------------------------------------------- #
E_SUBSCRIPTION_ID_TYPE = {
    0: "endUserE164", 1: "endUserIMSI", 2: "endUserSIPURI",
    3: "endUserNAI", 4: "endUserPrivate",
}
E_CDR_REASON = {
    0: "serviceClassRequested", 1: "firstInterrogationUnsuccessful",
    2: "invokeIntermediateInterrogationFinalReportUnsucc", 3: "internalError",
    4: "subscriberTemporaryBlocked", 5: "partialDeduction",
}
E_CURRENCY_TYPE = {0: "localCurrency", 1: "eURO"}
E_SMS_DELIVERY_STATUS = {1: "delivered", 2: "expired"}
E_RECOVERY_STATE = {1: "normal", 2: "provisioningRecovery", 3: "cdrRecovery"}
E_ABNORMAL_TERMINATION = {0: "serviceElementTermination", 1: "connectionToUserBroken"}
E_TARIFF_CHANGE_USAGE = {0: "before", 1: "after", 2: "indeterminate"}
E_TELE_SERVICE_CODE = {
    0: "voice", 1: "fax", 2: "data", 3: "unknown", 4: "sMS", 5: "gPRS",
    6: "content", 7: "videoTelephony", 8: "videoConference",
    65526: "extensionTSC1", 65527: "extensionTSC2", 65528: "extensionTSC3",
    65529: "extensionTSC4", 65530: "extensionTSC5", 65531: "extensionTSC6",
    65532: "extensionTSC7", 65533: "extensionTSC8", 65534: "extensionTSC9",
    65535: "extensionTSC10",
}
E_TRAFFIC_CASE = {
    0: "originatingInsideHPLMN", 1: "forwardedInsideHPLMN",
    2: "terminatingInsideHPLMN", 3: "originatingOutsideHPLMNCAPv1",
    4: "forwardedOutsideHPLMNCAPv1", 5: "terminatingOutsideHPLMN",
    6: "roamingCallBackOutsideHPLMN", 7: "originatingOutsideHPLMNCAPv2",
    8: "forwardedOutsideHPLMNCAPv2", 9: "terminatingOutsideHPLMNCAPv2",
    10: "originatingOutsideHPLMNCAPv3", 11: "forwardedOutsideHPLMNCAPv3",
    12: "terminatingOutsideHPLMNCAPv3", 20: "originatingServiceCharging",
    21: "terminatingServiceCharging",
}
E_CALL_SETUP_RESULT = {
    0: "successful-ReleasedByService", 1: "successful-DisconnectByCallingParty",
    2: "successful-DisconnectByCalledParty", 3: "successful-OngoingTollFree",
    4: "non-Successful-CalledPartyRouteSelectFailure",
    5: "non-Successful-CalledPartyBusy", 6: "non-Successful-CalledPartyNotReachable",
    7: "non-Successful-CalledPartyNoAnswer", 8: "non-Successful-CallingPartyAbandon",
    14: "non-Successful-OtherReason",
    15: "callForwardingHasBeenInvoked-ChargingCancelled",
}

# Common Diameter/CCN result codes seen in OnlineCreditControlRecord.resultCode.
RESULT_CODE_NAMES = {
    2001: "DIAMETER_SUCCESS",
    4010: "DIAMETER_END_USER_SERVICE_DENIED",
    4011: "DIAMETER_CREDIT_CONTROL_NOT_APPLICABLE",
    4012: "DIAMETER_CREDIT_LIMIT_REACHED",
    5003: "DIAMETER_AUTHORIZATION_REJECTED",
    5012: "DIAMETER_UNABLE_TO_COMPLY",
    5030: "DIAMETER_USER_UNKNOWN",
    5031: "DIAMETER_RATING_FAILED",
}


# --------------------------------------------------------------------------- #
# Leaf value codecs (section 2.4 "Charging Data Parameter Types")
# --------------------------------------------------------------------------- #
def _tbcd_digits(raw, digit_map=None):
    """Decode telephony BCD (TBCD): low nibble first, 0xF = filler (dropped)."""
    out = []
    for b in raw:
        for nib in (b & 0x0F, b >> 4):
            if nib == 0x0F:            # filler for odd digit counts
                continue
            out.append((digit_map or {}).get(nib, str(nib)) if nib > 9 else str(nib))
    return "".join(out)


_ADDR_DIGIT_MAP = {0x0B: "*", 0x0C: "#"}   # AddressString special digits


def dec_int(raw):
    """BER INTEGER: signed, big-endian, minimal (spec Integer32/Unsigned32/...)."""
    if raw == b"":
        return 0
    return int.from_bytes(raw, "big", signed=True)


def dec_uint(raw):
    """OCTET STRING (SIZE 1..4) holding a 32-bit unsigned int, big-endian.

    Covers ChargedDuration, DataVolume, ChargingID, LocalSequenceNumber,
    RecordSequenceNumber, RecordIdentificationNumber, SubscriberGroup,
    UsedUnchargedDuration/Event (all "the 4 octets represent a 32 bit unsigned
    integer" in the spec).
    """
    return int.from_bytes(raw, "big") if raw else 0


def dec_bool(raw):
    """BER BOOLEAN: 0x00 = false, anything else (0xFF) = true."""
    return any(raw)


def dec_timestamp(raw):
    """TimeStamp OCTET STRING(9) -> compact 'YYYYMMDDHHMMSS+ZZZZ'.

    Layout (spec 2.4.54) is 'YYMMDDhhmmssShhmm' where every date/time octet is
    nibble-swapped BCD (low nibble = first digit) and octet 7 is an ASCII sign
    ('0' = '+', '1' = '-'). Verified against a real record:
    62 50 02 12 93 75 30 30 00 -> 2026-05-20 21:39:57 +03:00.
    """
    if len(raw) != 9:
        return raw.hex()

    def bcd(b):
        return "%d%d" % (b & 0x0F, b >> 4)   # low nibble first

    yy, mm, dd = bcd(raw[0]), bcd(raw[1]), bcd(raw[2])
    hh, mi, ss = bcd(raw[3]), bcd(raw[4]), bcd(raw[5])
    sign = "+" if raw[6] == 0x30 else ("-" if raw[6] == 0x31 else "+")
    tzh, tzm = bcd(raw[7]), bcd(raw[8])
    # 2-digit year -> 20xx (CCN 5 is a post-2000 product); compact AIR-style form
    return "20%s%s%s%s%s%s%s%s%s" % (yy, mm, dd, hh, mi, ss, sign, tzh, tzm)


def dec_money(raw):
    """MoneyAmount OCTET STRING(1..17): ASCII decimal string, e.g. '-1234.567'."""
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError:
        return raw.hex()


def dec_ascii(raw):
    """ASCII-encoded octet string (NodeID, ExtText, AccessPointName body...)."""
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError:
        return raw.hex()


def dec_utf8(raw):
    """UTF8String (SessionID, SubscriptionIDData, UserName, ...)."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.hex()


def dec_addr(raw):
    """AddressString OCTET STRING(1..20): octet 1 = NoA/NPI, rest = TBCD digits.

    Returns the dialled digit string (bit 8 of octet 1 is the extension bit and
    is ignored here; the numbering-plan nibble is not prefixed onto the number).
    """
    if not raw:
        return ""
    return _tbcd_digits(raw[1:], _ADDR_DIGIT_MAP)


def dec_imsi(raw):
    """IMSI OCTET STRING(3..8): TBCD digits (MCC+MNC+MSIN), 0xF filler dropped."""
    return _tbcd_digits(raw)


def dec_ipv4(raw):
    """IPBinaryAddress iPBinV4Address: 4 octets -> dotted quad."""
    if len(raw) == 4:
        return ".".join(str(b) for b in raw)
    return raw.hex()


def dec_ipv6(raw):
    """IPBinaryAddress iPBinV6Address: 16 octets -> colon-hex groups."""
    if len(raw) == 16:
        return ":".join("%02x%02x" % (raw[i], raw[i + 1]) for i in range(0, 16, 2))
    return raw.hex()


def dec_octet(raw):
    """Opaque octet string (CallReferenceNumber, CellID, ...): hex string."""
    return raw.hex()


# name -> primitive codec
PRIMITIVE_CODECS = {
    "int": dec_int,
    "uint": dec_uint,
    "bool": dec_bool,
    "time": dec_timestamp,
    "money": dec_money,
    "ascii": dec_ascii,
    "utf8": dec_utf8,
    "addr": dec_addr,
    "imsi": dec_imsi,
    "ipv4": dec_ipv4,
    "ipv6": dec_ipv6,
    "octet": dec_octet,
}


# --------------------------------------------------------------------------- #
# Nested type schemas: tag -> (field-name, kind)
#   kind is a primitive name (above), ("enum", {...}), or a structural tuple:
#     ("seq", "SchemaName")   single SEQUENCE
#     ("seqof", "SchemaName") SEQUENCE OF (None -> generic decode of each item)
#     ("choice", "SchemaName") CHOICE / EXPLICIT-wrapped CHOICE
# --------------------------------------------------------------------------- #
NESTED_SCHEMAS = {
    "SubscriptionID": {
        0: ("subscriptionIDType", ("enum", E_SUBSCRIPTION_ID_TYPE)),
        1: ("subscriptionIDValue", "utf8"),
    },
    "CorrelationID": {   # CHOICE
        0: ("callReference", "octet"),
        1: ("chargingID", "uint"),
        2: ("accountingCorrelationID", "utf8"),
        3: ("dccCorrelationId", ("seq", "DccCorrelationID")),
    },
    "DccCorrelationID": {
        0: ("acctMultiSessionID", "octet"),
        1: ("ccCorrelationId", "octet"),
        2: ("sessionId", "utf8"),
        3: ("ccRequestNumber", "int"),
    },
    "ServingElement": {   # CHOICE
        0: ("originInfo", ("seq", "OriginInfo")),
        1: ("mSCAddress", "addr"),
        2: ("ggsnAddress", ("choice", "IPBinaryAddress")),
        3: ("sgsnAddress", ("choice", "IPBinaryAddress")),
    },
    "OriginInfo": {
        0: ("originRealm", "utf8"),
        1: ("originHost", "utf8"),
    },
    "IPBinaryAddress": {   # CHOICE
        0: ("iPBinV4Address", "ipv4"),
        1: ("iPBinV6Address", "ipv6"),
    },
    "AccumulatorValueInfo": {
        0: ("accumulatorID", "int"),
        1: ("accumulatorValue", "int"),
        2: ("accumulatorDeltaValue", "int"),
    },
    "DedicatedAccountInfo": {
        1: ("identity", "int"),
        2: ("valueBefore", "money"),
        3: ("valueAfter", "money"),
        4: ("campaignIdentifier", "int"),
        5: ("accumulatedDuration", "int"),
    },
    "CategorizationInformation": {
        1: ("categoryType1", "int"),
        2: ("categoryType2", "int"),
        3: ("categoryType3", "int"),
        4: ("categoryType4", "int"),
    },
    "RatedDurations": {
        0: ("debitDuration", "uint"),
        1: ("creditDuration", "uint"),
        2: ("freeDuration", "uint"),
    },
    "CommunityDataInfo": {
        0: ("selectedCommunityIndicator", "int"),
        1: ("communityIDCharged", ("seqof", None)),
        2: ("communityIDNonCharged", ("seqof", None)),
        3: ("communityDataNonChargedNotAvailable", "bool"),
    },
    "IndividualPriceFactorHistory": {
        0: ("individualPriceFactor1", "int"),
        1: ("individualPriceFactor2", "int"),
        2: ("individualPriceFactor1Units", ("seq", "Units")),
    },
    "Units": {
        0: ("duration", "uint"),
        1: ("numberOfEvents", "int"),
    },
    "MonetaryUnits": {
        0: ("amount", "int"),
        1: ("decimals", "int"),
        2: ("currency", "int"),
    },
    "UsedServiceUnit": {
        0: ("tariffChangeUsage", ("enum", E_TARIFF_CHANGE_USAGE)),
        1: ("timeUnit", "int"),
        2: ("moneyUnit", ("seq", "MonetaryUnits")),
        3: ("totalOctetsUnit", "int"),
        4: ("uplinkOctetsUnit", "int"),
        5: ("downlinkOctetsUnit", "int"),
        6: ("serviceSpecificUnit", "int"),
    },
    "ServiceClassInfo": {
        0: ("serviceClass", "int"),
        1: ("volumeULAccumulated", "uint"),
        2: ("volumeDLAccumulated", "uint"),
    },
    "ServiceClassExtendedInfo": {
        0: ("serviceClass", "int"),
        1: ("timeAccumulated", "uint"),
    },
    "StartOfUsageInfo": {
        0: ("serviceClass", "int"),
        1: ("startOfUsage", "time"),
    },
    "RecoveryServiceClassInfo": {
        0: ("serviceClass", "int"),
        1: ("deltaTime", "uint"),
        2: ("deltaVolumeUL", "uint"),
        3: ("deltaVolumeDL", "uint"),
    },
    "RecoveryRecord": {
        0: ("ccnTimeStamp", "time"),
        1: ("accumulatorModificationDate", "time"),
        2: ("recoveryState", ("enum", E_RECOVERY_STATE)),
        3: ("globalDeltaVolumeUL", "uint"),
        4: ("globalDeltaVolumeDL", "uint"),
        5: ("serviceClassDeltaValueList", ("seqof", "RecoveryServiceClassInfo")),
    },
}


# --------------------------------------------------------------------------- #
# Top-level record schemas: the seven ChargingDataOutputRecord alternatives.
#   top-level CHOICE tag -> (record-type name, field schema)
# --------------------------------------------------------------------------- #
SCFPDP_RECORD = {
    0: ("chargingID", "uint"),
    1: ("ggsnAddressUsed", ("choice", "IPBinaryAddress")),
    2: ("accessPointName", "ascii"),
    3: ("recordSequenceNumber", "uint"),
    4: ("nodeID", "ascii"),
    5: ("localSequenceNumber", "uint"),
    6: ("lastPartialOutput", "bool"),
    7: ("trafficCase", ("enum", E_TRAFFIC_CASE)),
    8: ("subscriberNumber", "addr"),
    9: ("serviceClass", "int"),
    10: ("accountValueBefore", "money"),
    11: ("accountValueAfter", "money"),
    12: ("finalCharge", "money"),
    13: ("chargedDuration", "uint"),
    14: ("cdrReason", ("enum", E_CDR_REASON)),
    15: ("teleServiceCode", ("enum", E_TELE_SERVICE_CODE)),
    16: ("startOfChargingOfContext", "time"),
    17: ("familyAndFriendsIndicator", "int"),
    18: ("numberOfSDPInterrogations", "int"),
    19: ("dataVolume", "uint"),
    20: ("currencyType", ("enum", E_CURRENCY_TYPE)),
    21: ("callingPartyNumber", "addr"),
    22: ("originatingLocationInfo", "addr"),
    23: ("accountNumber", "addr"),
    24: ("terminatingLocationInfo", "addr"),
    25: ("calledPartyNumber", "addr"),
    26: ("accumulatorValueInfo", ("seqof", "AccumulatorValueInfo")),
    27: ("dedicatedAccountInfo", ("seqof", "DedicatedAccountInfo")),
    28: ("accountGroupID", "int"),
    29: ("serviceOfferings", "int"),
    30: ("communityDataInfo", ("seqof", "CommunityDataInfo")),
    31: ("triggerTime", "time"),
    32: ("cellID", "octet"),
    33: ("locationAreaID", "octet"),
    34: ("categorizationInformation", ("seq", "CategorizationInformation")),
    35: ("ratedDurations", ("seq", "RatedDurations")),
    36: ("servedIMSI", "imsi"),
}

SCFSMSMO_RECORD = {
    0: ("servedIMSI", "imsi"),
    1: ("servedMSISDN", "addr"),
    2: ("serviceCenter", "addr"),
    3: ("nodeID", "ascii"),
    4: ("localSequenceNumber", "uint"),
    5: ("trafficCase", ("enum", E_TRAFFIC_CASE)),
    6: ("serviceClass", "int"),
    7: ("accountValueBefore", "money"),
    8: ("accountValueAfter", "money"),
    9: ("finalCharge", "money"),
    10: ("cdrReason", ("enum", E_CDR_REASON)),
    11: ("teleServiceCode", ("enum", E_TELE_SERVICE_CODE)),
    12: ("startOfChargingOfEvent", "time"),
    13: ("familyAndFriendsIndicator", "int"),
    14: ("numberOfSDPInterrogations", "int"),
    15: ("currencyType", ("enum", E_CURRENCY_TYPE)),
    16: ("originatingLocationInfo", "addr"),
    17: ("accountNumber", "addr"),
    18: ("destinationNumber", "addr"),
    19: ("accumulatorValueInfo", ("seqof", "AccumulatorValueInfo")),
    20: ("dedicatedAccountInfo", ("seqof", "DedicatedAccountInfo")),
    21: ("eventTimeStamp", "time"),
    22: ("networkID", "int"),
    23: ("smsReferenceNumber", "octet"),
    24: ("mscAddress", "addr"),
    25: ("sgsn-Number", "addr"),
    26: ("accountGroupID", "int"),
    27: ("serviceOfferings", "int"),
    28: ("communityDataInfo", ("seqof", "CommunityDataInfo")),
    29: ("calledPartyNumber", "addr"),
    30: ("cellID", "octet"),
    31: ("locationAreaID", "octet"),
    32: ("categorizationInformation", ("seq", "CategorizationInformation")),
    33: ("ratedDurations", ("seq", "RatedDurations")),
    34: ("individualPriceFactorHistory", ("seq", "IndividualPriceFactorHistory")),
}

DIAMETER_RECORD = {
    0: ("cdrReason", ("enum", E_CDR_REASON)),
    1: ("nodeID", "ascii"),
    2: ("recordSequenceNumber", "uint"),
    3: ("lastPartialOutput", "bool"),
    4: ("trafficCase", ("enum", E_TRAFFIC_CASE)),
    5: ("teleServiceCode", ("enum", E_TELE_SERVICE_CODE)),
    6: ("subscriberID", "addr"),
    7: ("callingPartyNumber", "addr"),
    8: ("calledPartyNumber", "addr"),
    9: ("triggerTime", "time"),
    10: ("chargedDuration", "uint"),
    11: ("dataVolume", "uint"),
    12: ("numberOfEvents", "int"),
    13: ("finalCharge", "money"),
    14: ("accountValueBefore", "money"),
    15: ("accountValueAfter", "money"),
    16: ("sessionID", "octet"),
    17: ("userName", "utf8"),
    18: ("numberOfSDPInterrogations", "int"),
    19: ("originRealm", "utf8"),
    20: ("originHost", "utf8"),
    21: ("serviceClass", "int"),
    22: ("accountNumber", "addr"),
    23: ("localSequenceNumber", "uint"),
    24: ("familyAndFriendsIndicator", "int"),
    25: ("currencyType", ("enum", E_CURRENCY_TYPE)),
    26: ("accumulatorValueInfo", ("seqof", "AccumulatorValueInfo")),
    27: ("dedicatedAccountInfo", ("seqof", "DedicatedAccountInfo")),
    28: ("serviceProviderID", "int"),
    29: ("extInt1", "int"),
    30: ("extInt2", "int"),
    31: ("extInt3", "int"),
    32: ("extInt4", "int"),
    33: ("extText", "ascii"),
    34: ("gprsQoS", "int"),
    35: ("redirectingPartyNumber", "addr"),
    36: ("originatingLocationInfo", "addr"),
    37: ("terminatingLocationInfo", "addr"),
    38: ("networkID", "int"),
    39: ("subscriptionType", "int"),
    40: ("smsDeliveryStatus", ("enum", E_SMS_DELIVERY_STATUS)),
    41: ("calledPartyNumber2", "addr"),
    42: ("calledPartyNumber3", "addr"),
    43: ("radiusSessionID", "octet"),
    44: ("multiSessionID", "utf8"),
    45: ("originalSubscriptionIDData", "utf8"),
    46: ("originalSubscriptionIDType", ("enum", E_SUBSCRIPTION_ID_TYPE)),
    47: ("accountingCorrelationID", "utf8"),
    48: ("abnormalTerminationReason", ("enum", E_ABNORMAL_TERMINATION)),
    49: ("accountGroupID", "int"),
    50: ("serviceOfferings", "int"),
    51: ("communityDataInfo", ("seqof", "CommunityDataInfo")),
    52: ("usedAmountLastInterval", "money"),
    53: ("deductedAmountLastInterval", "money"),
    54: ("categorizationInformation", ("seq", "CategorizationInformation")),
    55: ("ratedDurations", ("seq", "RatedDurations")),
}

FBC_RECORD = {
    0: ("serviceClassInfo", ("seqof", "ServiceClassInfo")),
    1: ("ggsnAddressUsed", ("choice", "IPBinaryAddress")),
    2: ("chargingID", ("seqof", None)),
    3: ("timeStamp", "time"),
    4: ("volumeULAccumulatedTotal", "uint"),
    5: ("volumeDLAccumulatedTotal", "uint"),
    6: ("subscriberGroup", "uint"),
    7: ("nodeID", "ascii"),
    8: ("localSequenceNumber", "uint"),
    9: ("servedIMSI", "imsi"),
    10: ("servedMSISDN", "addr"),
    11: ("userName", "utf8"),
    12: ("recoveryData", ("seq", "RecoveryRecord")),
    13: ("serviceClassExtendedInfo", ("seqof", "ServiceClassExtendedInfo")),
    14: ("ratingRequested", "bool"),
    15: ("ratingSuccessful", "bool"),
    16: ("startOfUsageInfo", ("seqof", "StartOfUsageInfo")),
}

RTC_RECORD = {
    0: ("cdrReason", ("enum", E_CDR_REASON)),
    1: ("nodeID", "ascii"),
    2: ("recordSequenceNumber", "uint"),
    3: ("lastPartialOutput", "bool"),
    4: ("trafficCase", ("enum", E_TRAFFIC_CASE)),
    5: ("teleServiceCode", ("enum", E_TELE_SERVICE_CODE)),
    6: ("subscriberID", "addr"),
    7: ("callingPartyNumber", "addr"),
    8: ("calledPartyNumber", "addr"),
    9: ("triggerTime", "time"),
    10: ("chargedDuration", "uint"),
    11: ("servedIMSI", "imsi"),
    12: ("numberOfEvents", "int"),
    13: ("finalCharge", "money"),
    14: ("accountValueBefore", "money"),
    15: ("accountValueAfter", "money"),
    16: ("accountingCorrelationID", "utf8"),
    17: ("numberOfSDPInterrogations", "int"),
    18: ("serviceClass", "int"),
    19: ("accountNumber", "addr"),
    20: ("localSequenceNumber", "uint"),
    21: ("familyAndFriendsIndicator", "int"),
    22: ("currencyType", ("enum", E_CURRENCY_TYPE)),
    23: ("accumulatorValueInfo", ("seqof", "AccumulatorValueInfo")),
    24: ("dedicatedAccountInfo", ("seqof", "DedicatedAccountInfo")),
    25: ("redirectingPartyNumber", "addr"),
    26: ("originatingLocationInfo", "addr"),
    27: ("terminatingLocationInfo", "addr"),
    28: ("networkID", "int"),
    29: ("subscriptionType", "int"),
    30: ("calledPartyNumber2", "addr"),
    31: ("calledPartyNumber3", "addr"),
    32: ("accountGroupID", "int"),
    33: ("serviceOfferings", "int"),
    34: ("communityDataInfo", ("seqof", "CommunityDataInfo")),
    35: ("serviceCenter", "addr"),
    36: ("startOfCharging", "time"),
    37: ("callSetUpResultCode", ("enum", E_CALL_SETUP_RESULT)),
    38: ("usedUnchargedDuration", "uint"),
    39: ("usedUnchargedEvent", "uint"),
    40: ("categorizationInformation", ("seq", "CategorizationInformation")),
    41: ("ratedDurations", ("seq", "RatedDurations")),
    42: ("individualPriceFactorHistory", ("seq", "IndividualPriceFactorHistory")),
}

ONLINE_RECORD = {
    0: ("resultCode", "int"),
    1: ("resultCodeExtension", "int"),
    2: ("triggerTime", "time"),
    3: ("nodeName", "utf8"),
    4: ("serviceContextID", "utf8"),
    5: ("chargingContextID", "utf8"),
    6: ("serviceSessionID", "utf8"),
    7: ("recordIdentificationNumber", "uint"),
    8: ("partialSequenceNumber", "int"),
    9: ("lastPartialOutput", "bool"),
    10: ("servedSubscriptionID", ("seqof", "SubscriptionID")),
    11: ("correlationID", ("choice", "CorrelationID")),      # EXPLICIT wrapper
    12: ("servingElement", ("choice", "ServingElement")),    # EXPLICIT wrapper
    13: ("creditControlRecords", ("seqof", None)),           # SDP, external spec
    14: ("usedUnchargedServiceUnits", ("seqof", "UsedServiceUnit")),
    16: ("chargedDuration", ("seqof", "UsedServiceUnit")),   # PC
    17: ("usedStartPulses", "octet"),                        # PC
}

# top-level CHOICE tag -> (human record-type name, field schema)
RECORD_TYPES = {
    0: ("SCFPDPRecord", SCFPDP_RECORD),
    1: ("SCFSMSPSMORecord", SCFSMSMO_RECORD),
    2: ("SCFSMSCSMORecord", SCFSMSMO_RECORD),
    3: ("DiameterCreditControlRecord", DIAMETER_RECORD),
    4: ("FBCRatingRecord", FBC_RECORD),
    5: ("RTCCreditControlRecord", RTC_RECORD),
    6: ("OnlineCreditControlRecord", ONLINE_RECORD),
}


# --------------------------------------------------------------------------- #
# Raw bytes -> individual BER records
# --------------------------------------------------------------------------- #
def split_records(buf):
    """Split a buffer of concatenated BER records into TLV trees (like AIR)."""
    char = Charpy(buf)
    records = []
    while char._len_bit - char._cur >= 16:
        records.append(ASN1CodecBER.decode_tlv(char))
    return records


# --------------------------------------------------------------------------- #
# Schema-driven value decoding
# --------------------------------------------------------------------------- #
def decode_primitive(raw, kind):
    """Decode a primitive leaf according to its spec ``kind``."""
    if isinstance(kind, tuple) and kind[0] == "enum":
        val = dec_int(raw)
        name = kind[1].get(val)
        return {"value": val, "name": name} if name else val
    codec = PRIMITIVE_CODECS.get(kind, dec_octet)
    return codec(raw)


def decode_by_schema(children, schema):
    """Decode a list of TLV children against a {tag: (name, kind)} schema.

    Unknown tags (not in the schema) are still emitted, keyed by ``tag[N]`` and
    decoded generically, so nothing is silently dropped.
    """
    out = {}
    for node in children:
        tag = node[0][1]
        value = node[1]
        spec = schema.get(tag)
        if spec is None:                      # not in schema -> keep, generic
            out["tag[%d]" % tag] = generic_value(node)
            continue
        name, kind = spec
        out[name] = decode_field(value, kind)
    return out


def decode_field(value, kind):
    """Decode one field value given its ``kind`` (primitive or structural)."""
    # structural kinds
    if isinstance(kind, tuple) and kind[0] in ("seq", "seqof", "choice"):
        struct, ref = kind
        if not isinstance(value, list):       # malformed; fall back to raw
            return decode_primitive(value, "octet")
        if struct == "seqof":
            sub = NESTED_SCHEMAS.get(ref) if ref else None
            items = []
            for item in value:
                if sub is not None and isinstance(item[1], list):
                    items.append(decode_by_schema(item[1], sub))
                else:
                    items.append(generic_value(item))
            return items
        # single SEQUENCE or a CHOICE / EXPLICIT-wrapped CHOICE
        sub = NESTED_SCHEMAS.get(ref, {})
        return decode_by_schema(value, sub)
    # primitive / enum
    return decode_primitive(value, kind)


# --------------------------------------------------------------------------- #
# Generic fallback for structures with no shipped schema (SDP sub-records)
# --------------------------------------------------------------------------- #
def generic_value(node):
    """Decode an unknown TLV generically as {tag: value} / nested lists.

    Mirrors the AIR decoder's best-effort rendering: printable bytes -> text,
    short bytes -> int, otherwise hex; constructed nodes -> list of children.
    """
    tag, value = node[0][1], node[1]
    if isinstance(value, list):
        return {"tag": tag, "children": [generic_value(c) for c in value]}
    if value == b"":
        return {"tag": tag, "value": ""}
    if all(0x20 <= b < 0x7F for b in value):
        return {"tag": tag, "value": value.decode("ascii")}
    if len(value) <= 8:
        return {"tag": tag, "value": int.from_bytes(value, "big")}
    return {"tag": tag, "value": "0x" + value.hex()}


# --------------------------------------------------------------------------- #
# Record decode
# --------------------------------------------------------------------------- #
def decode_record(record_tlv, index):
    """Decode one top-level CDR into a named dict.

    Returns a dict with ``record_index``, ``record_type`` and every decoded
    field, plus a couple of convenience scalars (``msisdn`` / ``imsi``) lifted
    from servedSubscriptionID and a ``resultCodeName`` when applicable.
    """
    tag = record_tlv[0][1]
    rtype, schema = RECORD_TYPES.get(tag, ("UnknownRecord(tag[%d])" % tag, {}))
    fields = decode_by_schema(record_tlv[1], schema) if schema else {
        "raw": generic_value(record_tlv)
    }

    rec = {"record_index": index, "record_type": rtype}
    rec.update(fields)

    # friendly result-code label (Online record)
    if isinstance(rec.get("resultCode"), int):
        name = RESULT_CODE_NAMES.get(rec["resultCode"])
        if name:
            rec["resultCodeName"] = name

    # lift MSISDN / IMSI out of servedSubscriptionID for easy analytics
    msisdn, imsi = subscription_scalars(fields.get("servedSubscriptionID"))
    if msisdn is not None:
        rec.setdefault("msisdn", msisdn)
    if imsi is not None:
        rec.setdefault("imsi", imsi)
    return rec


def subscription_scalars(sub_list):
    """Pick (msisdn, imsi) from a decoded servedSubscriptionID list."""
    msisdn = imsi = None
    if not isinstance(sub_list, list):
        return msisdn, imsi
    for item in sub_list:
        t = item.get("subscriptionIDType")
        tname = t.get("name") if isinstance(t, dict) else None
        val = item.get("subscriptionIDValue")
        if tname == "endUserE164" and msisdn is None:
            msisdn = val
        elif tname == "endUserIMSI" and imsi is None:
            imsi = val
    return msisdn, imsi


# --------------------------------------------------------------------------- #
# Human-readable rendering
# --------------------------------------------------------------------------- #
def render_value(val, indent):
    pad = "  " * indent
    lines = []
    if isinstance(val, dict):
        for k, v in val.items():
            if isinstance(v, (dict, list)):
                lines.append("%s%s:" % (pad, k))
                lines.extend(render_value(v, indent + 1))
            else:
                lines.append("%s%s = %s" % (pad, k, v))
    elif isinstance(val, list):
        for i, item in enumerate(val):
            lines.append("%s- [%d]" % (pad, i))
            lines.extend(render_value(item, indent + 1))
    else:
        lines.append("%s%s" % (pad, val))
    return lines


def render_record(rec):
    lines = ["record %d: %s" % (rec["record_index"], rec["record_type"])]
    for k, v in rec.items():
        if k in ("record_index", "record_type"):
            continue
        if isinstance(v, (dict, list)):
            lines.append("  %s:" % k)
            lines.extend(render_value(v, 2))
        else:
            lines.append("  %s = %s" % (k, v))
    return lines


# --------------------------------------------------------------------------- #
# Relational (star-schema) flattening for CSV / SQL
#
# The JSON and text outputs keep the full nested truth. For CSV / DuckDB we
# instead explode the one-to-many and CHOICE fields so every column holds a
# plain scalar (no dicts), which makes SQL trivial:
#   * <name>.csv                     - fact table, one row per CDR
#   * ccn/<name>.subscriptions.csv   - one row per servedSubscriptionID entry
#   * ccn/<name>.creditcontrol.csv   - one row per SDP sub-record (scalar leaves)
#   * ccn/<name>.creditcontrol_items.csv - tall (path,value) for deep SDP internals
# All child rows carry (source_file, record_index) to join back to the fact row.
# --------------------------------------------------------------------------- #
# nested fields lifted out of the fact table into flat columns / child tables
_NESTED_FIELDS = {
    "servedSubscriptionID", "correlationID", "servingElement", "creditControlRecords",
}


def _scalar_or_json(v):
    """Reduce a decoded value to a CSV cell: enum -> name, scalar as-is."""
    if isinstance(v, dict) and set(v.keys()) == {"value", "name"}:
        return v["name"] if v["name"] is not None else v["value"]
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return v


def _flatten_choice(v):
    """Single-alternative CHOICE dict {alt: value} -> (alt_name, scalar_value)."""
    if not isinstance(v, dict) or not v:
        return None, None
    alt = next(iter(v))
    return alt, _scalar_or_json(v[alt])


def fact_row(rec, source_file):
    """Build the flat fact-table row for one CDR (no dict/list columns)."""
    row = {
        "source_file": source_file,
        "record_index": rec["record_index"],
        "record_type": rec["record_type"],
    }
    for k, v in rec.items():
        if k in ("record_index", "record_type") or k in _NESTED_FIELDS:
            continue
        row[k] = _scalar_or_json(v)           # scalars incl. msisdn/imsi/enums

    # single-valued CHOICE fields -> type/value columns
    row["correlation_type"], row["correlation_value"] = \
        _flatten_choice(rec.get("correlationID"))
    row["servingElement_type"], row["servingElement_value"] = \
        _flatten_choice(rec.get("servingElement"))

    # convenience counts for the one-to-many children
    row["subscription_count"] = len(rec.get("servedSubscriptionID") or [])
    row["credit_control_count"] = len(rec.get("creditControlRecords") or [])
    return row


def subscription_rows(rec, source_file):
    """Explode servedSubscriptionID into one row per identity."""
    out = []
    for i, item in enumerate(rec.get("servedSubscriptionID") or []):
        t = item.get("subscriptionIDType")
        out.append({
            "source_file": source_file,
            "record_index": rec["record_index"],
            "seq": i,
            "id_type": t.get("name") if isinstance(t, dict) else t,
            "id_type_code": t.get("value") if isinstance(t, dict) else None,
            "id_value": item.get("subscriptionIDValue"),
        })
    return out


def _leaves(node, prefix, out):
    """Collect (tag-path, value) for every leaf under a generic TLV node."""
    if "children" in node:
        for c in node["children"]:
            _leaves(c, "%s.%d" % (prefix, c["tag"]), out)
    else:
        out.append((prefix, node.get("value")))


def credit_control_rows(rec, source_file):
    """Explode creditControlRecords into a header row + tall detail rows.

    Each SDP sub-record becomes one header row (its depth-1 scalar leaves as
    ``f<tag>`` columns, e.g. f3/f4 are event timestamps) plus one detail row per
    leaf (path like '9.7.16.1.0') for the deeper, external-spec internals.
    """
    headers, items = [], []
    for ci, sdp in enumerate(rec.get("creditControlRecords") or []):
        children = sdp.get("children") or []      # sdp = {tag:0, children:[...]}
        hdr = {
            "source_file": source_file,
            "record_index": rec["record_index"],
            "cc_index": ci,
        }
        for c in children:
            if "children" not in c:               # depth-1 scalar leaf -> column
                hdr["f%d" % c["tag"]] = c.get("value")
            leaves = []
            _leaves(c, str(c["tag"]), leaves)
            for path, val in leaves:
                items.append({
                    "source_file": source_file,
                    "record_index": rec["record_index"],
                    "cc_index": ci,
                    "path": path,
                    "value": val,
                })
        headers.append(hdr)
    return headers, items


def write_rows_csv(rows, csv_path):
    """Write a list of (variably-keyed) dict rows as CSV; column union order."""
    columns = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_star_schema(records, source_file, out_dir, stem):
    """Write the fact CSV plus the CCN child CSVs; return the paths written."""
    facts, subs, ccs, cc_items = [], [], [], []
    for rec in records:
        facts.append(fact_row(rec, source_file))
        subs.extend(subscription_rows(rec, source_file))
        h, it = credit_control_rows(rec, source_file)
        ccs.extend(h)
        cc_items.extend(it)

    fact_path = os.path.join(out_dir, stem + ".csv")
    write_rows_csv(facts, fact_path)
    written = [fact_path]

    # child tables live in a subfolder so the loader keeps them out of the
    # `ccn` family union (which unions only top-level *.csv by column name)
    child_dir = os.path.join(out_dir, "ccn")
    os.makedirs(child_dir, exist_ok=True)
    for rows, suffix in ((subs, ".subscriptions.csv"),
                         (ccs, ".creditcontrol.csv"),
                         (cc_items, ".creditcontrol_items.csv")):
        p = os.path.join(child_dir, stem + suffix)
        write_rows_csv(rows, p)
        written.append(p)
    return written


# --------------------------------------------------------------------------- #
# File-level driver
# --------------------------------------------------------------------------- #
def read_bytes(path):
    if path.lower().endswith(".gz"):
        with gzip.open(path, "rb") as fh:
            return fh.read()
    with open(path, "rb") as fh:
        return fh.read()


def output_stem(path):
    base = os.path.basename(path)
    if base.lower().endswith(".gz"):
        base = base[:-3]
    stem, _ = os.path.splitext(base)
    return stem


def decode_file(path, out_dir, fmt):
    buf = read_bytes(path)
    records_tlv = split_records(buf)
    records = [decode_record(r, i) for i, r in enumerate(records_tlv)]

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
        written.extend(write_star_schema(records, os.path.basename(path),
                                         out_dir, stem))

    if fmt in ("text", "both", "all"):
        txt_path = os.path.join(out_dir, stem + ".txt")
        with open(txt_path, "w", encoding="utf-8") as fh:
            fh.write("# Decoded CCN CDR: %s\n" % os.path.basename(path))
            fh.write("# Records: %d\n\n" % len(records))
            for rec in records:
                fh.write("===== record %d =====\n" % rec["record_index"])
                fh.write("\n".join(render_record(rec)))
                fh.write("\n\n")
        written.append(txt_path)

    return len(records), written


def gather_inputs(paths):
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
        description="Decode Ericsson CCN CDR files (DRPL CDRCCN v4.4)."
    )
    parser.add_argument("inputs", nargs="+", help="CCN file(s) or folder(s) to decode")
    parser.add_argument("-o", "--out", default="destination",
                        help="destination folder (default: destination)")
    parser.add_argument("-f", "--format",
                        choices=["json", "text", "csv", "both", "all"], default="all",
                        help="output format (default: all = json+text+csv)")
    args = parser.parse_args(argv)

    files = gather_inputs(args.inputs)
    if not files:
        sys.stderr.write("ERROR: no input files found.\n")
        return 1

    total = 0
    for path in files:
        try:
            n, written = decode_file(path, args.out, args.format)
        except Exception as exc:  # keep the batch going on a bad file
            sys.stderr.write("ERROR decoding %s: %s\n" % (path, exc))
            continue
        total += n
        print("decoded %-55s -> %d records -> %s"
              % (os.path.basename(path), n,
                 ", ".join(os.path.basename(w) for w in written)))

    print("\nDone: %d file(s), %d record(s) total, output in %s/"
          % (len(files), total, args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
