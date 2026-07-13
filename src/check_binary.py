#!/usr/bin/env python3
"""
Smart checker for CDR / binary input files.

Inspects a file and recommends how to decode it: detects gzip compression,
probes for an ASN.1 BER/DER structure (as used by AIR and most 3GPP CDRs),
recognises plain text / CSV, and prints the exact command to run next.

Usage:
    python check_binary.py FILE [FILE ...]
"""

import gzip
import os
import sys

# Make output robust regardless of the console code page (Windows defaults to cp1252).
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.0f %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0


def read_len(buf, i):
    """Read a BER length field starting at offset i. Returns (length, next_i) or (None, i)."""
    if i >= len(buf):
        return None, i
    first = buf[i]
    i += 1
    if first < 0x80:
        return first, i              # short form
    if first == 0x80:
        return -1, i                 # indefinite length
    nbytes = first & 0x7F
    if nbytes == 0 or i + nbytes > len(buf):
        return None, i
    return int.from_bytes(buf[i:i + nbytes], "big"), i + nbytes


TAG_CLASS = {0: "universal", 1: "application", 2: "context-specific", 3: "private"}


def scan_ber(buf, limit=10000):
    """Walk top-level BER TLVs. Returns a summary dict describing how well it parsed."""
    i, n, tags, constructed = 0, 0, [], 0
    while i < len(buf) and n < limit:
        tag = buf[i]
        pc = (tag & 0x20) != 0
        cls = (tag >> 6) & 0x03
        ln, j = read_len(buf, i + 1)
        if ln is None or ln < 0:        # bad / indefinite at top level: stop
            break
        if j + ln > len(buf):
            break                        # length overruns buffer -> not clean
        if n < 8:
            tags.append((cls, tag & 0x1F, pc))
        if pc:
            constructed += 1
        i = j + ln
        n += 1
    return {
        "records": n,
        "consumed": i,
        "total": len(buf),
        "clean": i == len(buf) and n > 0,
        "first_tags": tags,
        "constructed": constructed,
    }


def printable_ratio(buf):
    if not buf:
        return 0.0
    ok = sum(1 for b in buf if b in (9, 10, 13) or 0x20 <= b < 0x7F)
    return ok / len(buf)


def check(path):
    print("=" * 70)
    print("File : %s" % path)
    if not os.path.isfile(path):
        print("  -> not found")
        return
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        raw = fh.read()
    print("Size : %s (%d bytes)" % (human(size), size))

    payload, compressed = raw, False
    if raw[:2] == b"\x1f\x8b":
        compressed = True
        try:
            payload = gzip.decompress(raw)
            print("Gzip : yes  -> decompressed to %s (%d bytes)" % (human(len(payload)), len(payload)))
        except Exception as exc:
            print("Gzip : magic present but decompression failed: %s" % exc)
            payload = raw

    print("Magic: %s" % payload[:8].hex(" "))

    ber = scan_ber(payload)
    ratio = printable_ratio(payload)

    # ---- decision ----
    name = os.path.basename(path).upper()
    is_air = ".AIR" in name or "AIR" in name

    print("-" * 70)
    if ber["records"] > 0 and (ber["clean"] or ber["records"] >= 3):
        t0 = ber["first_tags"][0] if ber["first_tags"] else None
        cls = TAG_CLASS.get(t0[0], "?") if t0 else "?"
        print("Detected: ASN.1 BER/DER structure")
        print("  top-level records : %d%s" % (ber["records"], "" if ber["clean"] else " (buffer not fully consumed - may be truncated/multi-part)"))
        print("  first tag         : 0x%02x  (%s, %s)" % (
            payload[0], cls, "constructed" if (t0 and t0[2]) else "primitive"))
        print("  constructed/total : %d/%d" % (ber["constructed"], ber["records"]))
        print()
        if is_air:
            print("RECOMMENDATION: This is an AIR (Account Information Request) CDR file.")
        else:
            print("RECOMMENDATION: ASN.1-encoded CDR. The generic BER decoder handles it.")
        print("  Decode it with:")
        print("    make decode FILE=%s" % path)
        print("  or for CSV + viewer-ready output:")
        print("    make decode FILE=%s FORMAT=all" % path)
        if not ber["clean"]:
            print("  NOTE: bytes remain after the last clean record - verify the file is complete.")
    elif ratio > 0.95:
        head = payload[:200].lstrip(b"\xef\xbb\xbf").decode("ascii", "ignore").splitlines()[:1]
        looks_csv = b"," in payload[:1000] and b"\n" in payload[:2000]
        print("Detected: plain text%s" % (" (looks like CSV)" if looks_csv else ""))
        if head:
            print("  first line: %s" % head[0][:80])
        print()
        if looks_csv:
            print("RECOMMENDATION: Already CSV - open it directly in the web viewer:")
            print("    make viewer    then load %s" % os.path.basename(path))
        else:
            print("RECOMMENDATION: Plain text - inspect directly; no CDR decoding needed.")
    else:
        print("Detected: unrecognised binary (printable ratio %.0f%%)" % (ratio * 100))
        print()
        print("RECOMMENDATION: Not a clean BER stream from offset 0. Options:")
        print("  - confirm whether it's gzip/zip or another container")
        print("  - it may have a fixed-size header before the ASN.1 payload")
        print("  - try the decoder anyway: make decode FILE=%s" % path)
    if compressed:
        print("(analysis ran on the decompressed payload; the decoder also auto-gunzips)")


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        sys.stderr.write("usage: python check_binary.py FILE [FILE ...]\n")
        return 1
    for path in argv:
        check(path)
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
