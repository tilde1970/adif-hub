#!/usr/bin/env python3
"""Standalone eQSL debug tool.

Fetches from eQSL.cc and prints what it receives, without touching the store.
Reads credentials from config.yaml by default — no arguments needed if the
config is already set up.

Usage:
    python tools/debug_eqsl.py
    python tools/debug_eqsl.py --config /path/to/config.yaml
    python tools/debug_eqsl.py --username DL1ABC --password secret
    python tools/debug_eqsl.py --since 2024-01-01
    python tools/debug_eqsl.py --since 90d
"""
from __future__ import annotations

import argparse
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Allow running from project root without installing the package
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adif_hub.core.adif_parser import AdifParser
from adif_hub.sources.lotw_eqsl import _extract_adi_link

_EQSL_URL = "https://www.eqsl.cc/qslcard/DownloadInBox.cfm"
_DEFAULT_CONFIG = Path.home() / ".config" / "adif_hub" / "config.yaml"
_FALLBACK_CONFIG = Path(__file__).resolve().parent.parent / "config" / "config.yaml"


def _load_config(path: Path) -> dict:
    try:
        import yaml
        with open(path) as fh:
            return yaml.safe_load(fh) or {}
    except FileNotFoundError:
        return {}
    except Exception as exc:
        print(f"WARNING: could not load config {path}: {exc}")
        return {}


def main() -> None:
    parser = argparse.ArgumentParser(description="Debug eQSL.cc inbox fetch")
    parser.add_argument("--config", type=Path, default=None,
                        help="Path to config.yaml (default: ~/.config/adif_hub/config.yaml)")
    parser.add_argument("--username", default=None,
                        help="eQSL username (overrides config)")
    parser.add_argument("--password", default=None,
                        help="eQSL password (overrides config)")
    parser.add_argument(
        "--since",
        default=None,
        help="Date as YYYY-MM-DD or relative like '30d' (default: from state file or config since_days)",
    )
    args = parser.parse_args()

    # Load config
    cfg_path = args.config or (_DEFAULT_CONFIG if _DEFAULT_CONFIG.exists() else _FALLBACK_CONFIG)
    cfg = _load_config(cfg_path)
    eqsl_cfg = cfg.get("sources", {}).get("eqsl", {})

    username = args.username or eqsl_cfg.get("username", "")
    password = args.password or eqsl_cfg.get("password", "")

    if not username or not password:
        print("ERROR: No eQSL credentials found.")
        print(f"  Config checked: {cfg_path}")
        print("  Set sources.eqsl.username / .password in the config,")
        print("  or pass --username / --password on the command line.")
        sys.exit(1)

    # Resolve --since
    if args.since:
        since_arg = args.since
    else:
        since_arg = f"{eqsl_cfg.get('since_days', 30)}d"

    state_file = Path.home() / ".local" / "share" / "adif_hub" / "eqsl_since.txt"
    if state_file.exists() and not args.since:
        since = state_file.read_text().strip()
        print(f"State file   : {state_file}")
        print(f"Since (saved): {since}")
    else:
        if since_arg.endswith("d"):
            days = int(since_arg[:-1])
            since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        else:
            since = since_arg
        print(f"Since (calc) : {since}  ({since_arg})")

    print(f"Config       : {cfg_path}")
    print(f"eQSL enabled : {eqsl_cfg.get('enabled', False)}")
    print(f"Username     : {username}")
    print("-" * 60)

    params = {
        "UserName": username,
        "Password": password,
        "RcvdSince": since,
    }
    safe_params = {**params, "Password": "***"}
    url = _EQSL_URL + "?" + urllib.parse.urlencode(params)
    print(f"GET {_EQSL_URL}?{urllib.parse.urlencode(safe_params)}")
    print()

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

    stripped = data.strip()
    first_line = stripped.splitlines()[0] if stripped else ""

    # eQSL changed their API: DownloadInBox.cfm returns an HTML page with
    # a link to the actual .ADI file. Detect and follow automatically.
    if "<html" in stripped[:200].lower() or "<title>" in stripped[:200].lower():
        adif_url = _extract_adi_link(stripped, base_url=url)
        if adif_url:
            print(f"HTML index page detected — following ADI link:")
            print(f"  {adif_url}")
            print()
            try:
                with urllib.request.urlopen(adif_url, timeout=60) as resp2:
                    data = resp2.read().decode("utf-8", errors="replace")
                stripped = data.strip()
                print(f"ADI file length: {len(data)} chars")
                print()
            except Exception as exc:
                print(f"ERROR: Could not download ADI file: {exc}")
                sys.exit(1)
        else:
            # No ADI link → show full page text for diagnosis
            body_text = re.sub(r'<[^>]+>', ' ', stripped)
            body_text = re.sub(r'[ \t]+', ' ', body_text)
            body_text = re.sub(r'\n\s*\n+', '\n', body_text).strip()
            print("ERROR: eQSL returned HTML but no .ADI download link found.")
            print("       Credentials may be wrong.")
            print()
            print("=== Full page text (tags removed) ===")
            print(body_text[:3000])
            print()
            print(f"  → After fixing: rm ~/.local/share/adif_hub/eqsl_since.txt")
            sys.exit(1)

    # Plain-text error line
    if first_line.lower().startswith("error"):
        print(f"SERVER ERROR: {first_line}")
        print()
        print("Full response:")
        print(data[:2000])
        sys.exit(1)

    print("=== Response preview (first 500 chars) ===")
    print(stripped[:500])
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
        print("  → Mögliche Ursachen:")
        print(f"     1. Keine neuen eQSLs seit {since}")
        print("     2. eQSL hat eine Nicht-ADIF-Antwort zurückgegeben (siehe Preview oben)")
        print("     3. ADIF-Header vorhanden, aber keine Records")
        print()
        print("  → Tipp: anderen Zeitraum versuchen:")
        print("       python tools/debug_eqsl.py --since 365d")


if __name__ == "__main__":
    main()
