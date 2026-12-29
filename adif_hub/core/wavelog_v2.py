"""Change existing QSOs in Wavelog through its REST API v2.

Needs its own token ("wl2_…", scopes qso:read and qso:write); the v1 API key
used for uploading is not accepted.  Deleting needs the scope qso:delete on top.
Nothing here creates QSOs.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from .mojibake import repair
from .qso import QSO

log = logging.getLogger(__name__)

FIELDS = ("name", "qth", "gridsquare")
_MATCH_WINDOW_S = 120


class WavelogV2:
    def __init__(self, base_url: str, token: str, verify_ssl: bool = True,
                 timeout: int = 60) -> None:
        self._url = base_url.rstrip("/") + "/index.php/api/v2/qso"
        self._token = token
        self._verify_ssl = verify_ssl
        self._timeout = timeout

    def _request(self, method: str, path: str = "", body: dict | None = None) -> dict:
        from ..outputs.wavelog import _make_ssl_context

        request = urllib.request.Request(
            self._url + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self._token}",
                     "Content-Type": "application/json",
                     "Accept": "application/json", "User-Agent": "ADIF-Hub"})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(
                        request, timeout=self._timeout,
                        context=_make_ssl_context(self._verify_ssl)) as resp:
                    return {} if resp.status == 204 else json.load(resp)
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < 4:
                    time.sleep(min(int(exc.headers.get("Retry-After") or 30), 120))
                    continue
                try:
                    message = json.load(exc)["error"]["message"]
                except Exception:
                    message = exc.reason
                raise RuntimeError(f"Wavelog HTTP {exc.code}: {message}") from exc
        raise RuntimeError("Wavelog: zu viele Anfragen")

    def list_qsos(self, callsign: str | None = None) -> list[dict]:
        rows: list[dict] = []
        for page in range(1, 1000):
            query = {"per_page": 5000, "page": page}
            if callsign:
                query["callsign"] = callsign
            answer = self._request("GET", "?" + urllib.parse.urlencode(query))
            rows += answer["data"]
            if not answer["meta"].get("has_more"):
                break
        return rows

    def delete(self, qso_id: int) -> None:
        self._request("DELETE", f"/{int(qso_id)}")

    def update(self, qso_id: int, fields: dict[str, str]) -> None:
        self._request("PATCH", f"/{int(qso_id)}", fields)


def _change(row: dict, field: str, new: str) -> dict:
    return {"id": row["id"], "call": row["call"], "date": row["qso_date"][:10],
            "field": field, "old": row.get(field) or "", "new": new}


def plan_encoding_fixes(rows: list[dict]) -> list[dict]:
    """Changes that repair mis-decoded text in the given Wavelog rows."""
    return [_change(row, field, repair(row[field]))
            for row in rows for field in FIELDS
            if isinstance(row.get(field), str) and repair(row[field]) != row[field]]


def _find(rows: list[dict], qso: QSO) -> dict | None:
    """The row with the same band closest in time (within the dedup window)."""
    if not (qso.qso_date and qso.time_on):
        return None
    wanted = datetime.combine(qso.qso_date, qso.time_on)
    near = [(abs((datetime.fromisoformat(r["qso_date"]) - wanted).total_seconds()), r)
            for r in rows if (r.get("band") or "").lower() == qso.band.lower()]
    near = [item for item in near if item[0] <= _MATCH_WINDOW_S]
    return min(near, key=lambda item: item[0])[1] if near else None


def plan_from_hub(client: WavelogV2, qsos: list[QSO]) -> list[dict]:
    """Changes that bring name, QTH and grid in Wavelog up to the hub's values."""
    rows_by_call: dict[str, list[dict]] = {}
    changes: dict[tuple[int, str], dict] = {}
    for qso in qsos:
        call = qso.call.upper()
        if call not in rows_by_call:
            rows_by_call[call] = client.list_qsos(callsign=call)
        row = _find([r for r in rows_by_call[call] if r["call"].upper() == call], qso)
        if row is None:
            continue
        for field in FIELDS:
            old = (row.get(field) or "").strip()
            new = (getattr(qso, field) or "").strip()
            if not new or new == old:
                continue
            # A locator differing only in case or precision is no gain.
            if field == "gridsquare" and old.upper().startswith(new.upper()):
                continue
            changes[row["id"], field] = _change(row, field, new)
    return list(changes.values())


def save_old_values(changes: list[dict], folder: Path) -> Path:
    """Keep what is about to be overwritten, so it can be restored."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"wavelog_vorher_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(changes, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def apply_changes(client: WavelogV2, changes: list[dict],
                  progress=None) -> tuple[int, list[str]]:
    """Send the changes, one request per QSO.  Returns (QSOs done, errors).

    Stops after three failures in a row (wrong token, server down).
    """
    by_id: dict[int, list[dict]] = {}
    for change in changes:
        by_id.setdefault(change["id"], []).append(change)
    done, errors, in_a_row = 0, [], 0
    for number, (qso_id, items) in enumerate(by_id.items(), 1):
        try:
            client.update(qso_id, {c["field"]: c["new"] for c in items})
            done, in_a_row = done + 1, 0
        except Exception as exc:
            log.warning("Wavelog: %s (id %s) nicht geändert: %s",
                        items[0]["call"], qso_id, exc)
            errors.append(f"{items[0]['call']} {items[0]['date']}: {exc}")
            in_a_row += 1
            if in_a_row >= 3:
                errors.append("Abgebrochen nach drei Fehlern in Folge.")
                break
        if progress:
            progress(number, len(by_id))
    return done, errors
