#!/usr/bin/env python3
"""Standalone eQSL debug tool.

Fetches from eQSL.cc and prints what it receives, without touching the store.

Usage:
    python tools/debug_eqsl.py --username DL1ABC --password secret
    python tools/debug_eqsl.py --username DL1ABC --password secret --since 2024-01-01
    python tools/debug_eqsl.py --username DL1ABC --password secret --since 30d
"""
from __future__ import annotations

import argparse
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

# Allow running from project root without installing the package
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adif_hub.core.adif_parser import AdifParser

_EQSL_URL = "https://www.eqsl.cc/qslcard/DownloadInBox.cfm"


def main() -> None:
    parser = argparse.ArgumentParser(description="Debug eQSL.cc inbox fetch")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument(
        "--since",
        default="30d",
        help="Date as YYYY-MM-DD or relative like '30d' (default: 30d)",
    )
    args = parser.parse_args()

    # Resolve --since
    if args.since.endswith("d"):
        days = int(args.since[:-1])
        since = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d")
    else:
        since = args.since

    params = {
        "UserName": args.username,
        "Password": args.password,
        "RcvdSince": since,
    }
    safe_params = {**params, "Password": "***"}
    url = _EQSL_URL + "?" + urllib.parse.urlencode(params)
    print(f"URL: {_EQSL_URL}?{urllib.parse.urlencode(safe_params)}")
    print(f"RcvdSince: {since}")
    print("-" * 60)

    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            http_status = getattr(resp, "status", "?")
            data = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        print(f"ERROR: Network request failed: {exc}")
        sys.exit(1)

    print(f"HTTP status : {http_status}")
    print(f"Response len: {len(data)} chars")
    print()

    # Check for server-side error messages
    first_line = data.strip().splitlines()[0] if data.strip() else ""
    if first_line.lower().startswith("error"):
        print(f"SERVER ERROR: {first_line}")
        print()
        print("Full response:")
        print(data[:2000])
        sys.exit(1)

    print("=== Response preview (first 500 chars) ===")
    print(data[:500])
    print("...")
    print()

    # Parse ADIF
    qsos = list(AdifParser.stream_string(data, source="eQSL"))
    print(f"=== Parsed QSOs: {len(qsos)} ===")
    for i, qso in enumerate(qsos, 1):
        print(
            f"  [{i:3d}] {qso.call:<12} {str(qso.qso_date):<10} {str(qso.time_on):<8} "
            f"band={qso.band:<6} mode={qso.mode:<8} eqsl_rcvd={qso.eqsl_qsl_rcvd!r}"
        )

    if not qsos:
        print()
        print("NOTE: 0 QSOs parsed.")
        print("  → Possible causes:")
        print("     1. No new eQSLs received since", since)
        print("     2. eQSL returned a non-ADIF response (check preview above)")
        print("     3. ADIF header present but no records")


if __name__ == "__main__":
    main()
