# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

ADIF Hub is a Python/PyQt6 desktop app that aggregates amateur radio QSOs from many sources (WSJT-X UDP, file watches, logbook DBs, online services), deduplicates and merges them into a local SQLite store, and republishes them to outputs (ADIF files, UDP feed, online uploaders). User-facing strings and the bulk of docs are in German; code/comments are English.

## Commands

Run / develop (uses project `.venv`):

```bash
./run.sh                              # creates .venv on first run, then python main.py
./run.sh --no-gui                     # headless mode
./run.sh --config /path/to.yaml       # override config path
./run.sh --log-level DEBUG

# Manual equivalent:
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[cqrlog,dev]"
python main.py
```

Tests (always invoke pytest via the venv so the editable install resolves):

```bash
.venv/bin/pytest tests/ -v
.venv/bin/pytest tests/test_store.py -v
.venv/bin/pytest tests/test_store.py::TestInsert::test_new_qso_is_inserted -v
```

CI also runs `.venv/bin/python -m pyflakes adif_hub main.py tools` (errors only; keep it clean).

There is no lint/format config in the repo — don't introduce one unless asked.

## Config & runtime paths

- User config: `~/.config/adif_hub/config.yaml` (auto-seeded from `config/config.yaml` on first run by `_bootstrap_config` in `main.py`).
- QSO store: `~/.local/share/adif_hub/qsos.db` (SQLite).
- Log: `~/adif_hub.log` (rotating; `logging.file` in the config, `~/.local/share/adif_hub/adif_hub.log` only if that is empty).
- Peer sync key: `~/.config/adif_hub/sync_key.txt`.
- Sources/outputs all start **inactive** on launch; the GUI toggles them on and persists state back to `config.yaml`. The config file is the runtime state file, not just a seed — the GUI writes to it.

## Architecture

Data flow is **Source → Hub → Store → Outputs**, all mediated by `AdifHub` (`adif_hub/core/hub.py`).

- **`AdifHub`** owns a worker thread and a `queue.Queue`. Sources call `hub.post(qso)` from any thread; the worker pulls QSOs, calls `store.insert_or_merge()`, then dispatches the result to every registered output callback. Outputs always run on the hub worker thread — they must not block it.
- **`QsoStore`** (`core/store.py`; merge rules in `core/merge_rules.py`, clean-up and migrations in `core/store_maintenance.py`) is the single source of truth. `insert_or_merge()` returns `("inserted" | "merged" | "duplicate" | "skipped", qso)`. Dedup key is `CALL+BAND+MODE` within `dedup_window_s` (default 120s). Rows that differ in station callsign, own locator, satellite or propagation mode stay separate. Deleted contacts are remembered (table `deleted`) so re-read logs do not restore them. `_normalize_mode()` runs in the hub *before* dedup to collapse generic modes (MODE=DATA + SUBMODE=FT8 → MODE=FT8) and apply `_MODE_ALIASES`.
- **Source tiers** (`_SOURCE_TIER` in `core/merge_rules.py`) rank authority: tier 1 = radio/modem (WSJT-X, MSHV, FLdigi, ADIF imports), tier 2 = logbook programs (QLog, Log4OM, CQRLOG), tier 3 = online services (LoTW, eQSL, Club Log, QRZ.com). Tiers control:
  - **Merge precedence**: `_PRIORITY_FIELDS` (mode, submode, freq, rst_*) let a lower-tier-number source overwrite an existing value. `_CONTACT_FIELDS` let tier 2+ overwrite tier 1 for name/QTH/DXCC. `_ALWAYS_UPDATE` (QSL + upload status) always takes the latest non-empty. `_LONGER_WINS` (gridsquare) keeps the more precise value.
  - **Loading barrier** (`begin_loading` / `end_loading` / `on_tier_complete` / `on_loading_complete` on the hub): higher-tier sources block in `_begin_loading()` (see `sources/base.py`) until all lower-tier-number tiers finish their initial bulk import. This prevents e.g. LoTW from inserting incomplete records before QLog fills the contact fields. Sources that import a local log set `loads_history = True`: they are registered synchronously in `start()` and must call `_end_loading()` on every path; the barrier is released only after the hub worker has stored their QSOs. Upload outputs derive from `UploadOutput` (`outputs/base.py`) for a persistent retry queue. `_wait_loading_complete()` is a stronger variant — it also aborts if the store is still empty (used by remote sources to skip pointless online fetches).
- **`BaseSource`** (`sources/base.py`) is the abstract contract: subclasses implement `_start`/`_stop`/`label`, call `hub.post(qso)` and `_set_status()`. `remote = True` marks internet sources (drives the loading barrier and UI behaviour). `_stop_event` is a `threading.Event` polling loops should `.wait()` on so `stop()` interrupts them immediately.
- **Outputs** register via `hub.add_output(callback)` and implement `set_enabled()` for the GUI toggle. A merged QSO arrives with `_live=False` so GUI/UDP outputs can update in place instead of treating it as a new contact.

## Building sources/outputs

`adif_hub/builder.py` is the single translator from config dict to source/output instances — `build_sources()`, `build_outputs()`, `build_sync_server()`. When adding a new source or output:

1. Implement the class in `adif_hub/sources/` or `adif_hub/outputs/`.
2. Wire it up in `builder.py` behind an `enabled` flag and any required-field guards.
3. Add the default config block to `config/config.yaml` (this is both the template for new installs and the fallback).
4. If it's a new source, decide its tier (`_SOURCE_TIER` in `core/merge_rules.py`) — this affects merge precedence and the loading barrier.
5. For GUI toggle + badge, update the source-badge map in `gui/qso_table.py` (`_SOURCE_BADGE_MAP`) and the config dialog.

## GUI specifics

- `main_window.py` builds the window and keeps the table in step with the hub; its menu actions live in mixins (`window_records.py`, `window_delete.py`, `window_online.py`, `window_database.py`, `window_help.py`). The table is a `QTableView` on `QsoTableModel` (`qso_table.py`), which sorts itself; the search hides rows in the view. QSL status cells show marks (`_QSL_MARKS`), band and mode are drawn as pills; colours come from `design.py`, which derives them from the palette for light and dark. Key figures and filter chips above the table are in `dashboard.py`. The Source column renders per-source badges via `_SourceBadgeDelegate` — add new sources to `_SOURCE_BADGE_MAP` to get a badge. The config dialog's pages are in `config_pages.py`.
- System tray: if available, a click on the icon hides/shows the window. Closing the window (X) quits the application.
- Log viewer (`Strg+L`) tails the RotatingFileHandler set up in `main.py:setup_logging`. Subsequent calls to `setup_logging` (from config reloads) only adjust levels — they don't re-attach handlers.

## Peer sync

`sync/peer.py` implements a tiny HTTP server with HMAC-signed requests using a shared key file. Both ends must have the same `sync_key.txt`. The GUI entry point is *Sync → Jetzt synchronisieren* (`Strg+Shift+S`).

## Conventions worth knowing

- `QSO` (`core/qso.py`) is a dataclass mirroring ADIF 3.1.4 field names in lower-case. `class` is reserved, so it's stored as `class_` and mapped back in `adif_fields`. Unknown ADIF fields go into `extra`. Private meta fields prefixed with `_` (`_source`, `_live`, `_from_update`, `_db_id`, `_merged`) never serialise to ADIF.
- When enriching existing QSOs (e.g. QLog writing back, callsign lookup), set `_from_update=True` so the merge logic prefers the incoming value over the stored one for non-identity fields.
- Online/tier-3 sources must self-throttle using persisted `last_fetch` timestamps so `poll_hours` is honoured across restarts — see `sources/lotw_eqsl.py` and `sources/qrz_logbook.py` for the pattern.
- Passwords, API keys and upload codes are stored in the OS keyring via `adif_hub/core/secrets.py` (uses the `keyring` package). `config.yaml` is secret-free on disk; `main.py` calls `secrets.resolve()` to fill the runtime cfg and `gui/main_window.py:_save_config` calls `secrets.strip_and_persist()` before `yaml.dump`. The canonical list of secret paths is `SECRET_FIELDS` in `secrets.py` — add new secrets there. If the keyring backend is unavailable (e.g. headless w/o DBus), both helpers fall back to no-ops and the old plaintext YAML path still works; `chmod 600` remains the recommendation for that case.
- There is no packaging step in this repo beyond the editable install; AppImage / Windows builds live in `.github/workflows/`.