# ADIF Hub

A central ADIF aggregator for Linux amateur radio logging, written in Python with a PyQt6 GUI.

Collects QSOs from multiple sources in real time, normalises them into a common data model, and dispatches them to multiple outputs simultaneously.

---

## Sources

| Source | Transport | Notes |
|--------|-----------|-------|
| **WSJT-X** | UDP | Decodes `QSO Logged` packets (schema v2) |
| **FLdigi** | File watch | Tails `~/.fldigi/logs/fldigi.adif` for new records |
| **CQRLOG** | MySQL poll | Reads `cqrlog_main` table via `pymysql` |
| **QLog** | SQLite poll | Reads `log` table (read-only URI) |
| **ADIF files** | File import/watch | One-shot bulk import or continuous tail |
| **LoTW** | HTTPS API | Fetches confirmed QSLs periodically |
| **eQSL** | HTTPS API | Fetches incoming QSLs periodically |

## Outputs

| Output | Description |
|--------|-------------|
| **ADIF file** | Appends each QSO to a rolling `.adi` log |
| **UDP feed** | Broadcasts each QSO as an ADIF record via UDP |
| **UAAC export** | Maintains a UAAC-compatible ADIF file |
| **LoTW upload** | Batch-uploads QSOs via `tqsl` |

---

## Requirements

- Python 3.11+
- PyQt6
- PyYAML
- `pymysql` (optional, for CQRLOG)
- `tqsl` binary (optional, for LoTW upload)

---

## Quick Start

```bash
git clone https://github.com/tilde1970/adif-hub.git
cd adif-hub
./run.sh          # creates .venv, installs deps, launches GUI
```

Or manually:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[cqrlog]"
python main.py
```

Headless mode:

```bash
python main.py --no-gui
```

---

## Configuration

On first run, copy the template and edit it:

```bash
mkdir -p ~/.config/adif_hub
cp config/config.yaml ~/.config/adif_hub/config.yaml
```

Or use **File → Configure…** in the GUI.

The config file lives at `~/.config/adif_hub/config.yaml`.  
Passwords are stored there in plain text — keep the file permissions tight (`chmod 600`).

---

## Project Structure

```
adif_hub/
├── core/
│   ├── qso.py           # Typed QSO dataclass (ADIF 3.x fields)
│   ├── adif_parser.py   # Streaming ADIF parser + writer
│   └── hub.py           # Thread-safe event bus
├── sources/
│   ├── base.py          # Abstract BaseSource (start/stop/status)
│   ├── wsjtx.py         # WSJT-X UDP listener
│   ├── fldigi.py        # FLdigi file tail
│   ├── cqrlog.py        # CQRLOG MySQL poller
│   ├── qlog.py          # QLog SQLite poller
│   ├── adif_file.py     # ADIF file import/watch
│   └── lotw_eqsl.py     # LoTW + eQSL API pollers
├── outputs/
│   ├── adif_writer.py   # Append to ADIF file
│   ├── udp_feed.py      # Real-time UDP broadcast
│   ├── uaac.py          # UAAC ADIF export
│   └── lotw_upload.py   # LoTW upload via tqsl
└── gui/
    ├── main_window.py   # Main window, tray icon, menu
    ├── status_widget.py # Traffic-light status indicators
    └── config_dialog.py # Full configuration dialog
```

---

## Running Tests

```bash
.venv/bin/pytest tests/ -v
```

---

## License

MIT
