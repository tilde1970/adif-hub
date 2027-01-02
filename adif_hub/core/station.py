"""Which of the user's station locations a QSO was made from.

LoTW (TQSL station locations) and Wavelog (station profiles) file every
uploaded QSO under the location it is sent with.  A portable contact sent with
the home location ends up there under the wrong callsign or locator.
"""

from __future__ import annotations

from dataclasses import dataclass

from .qso import QSO


@dataclass(frozen=True)
class Site:
    ident: str          # TQSL location name / Wavelog station id
    call: str = ""      # empty: any callsign without "/"
    grid: str = ""      # empty: any locator; several are comma separated


def _call_fits(call: str, site: Site) -> bool:
    if not call:
        return True
    own = site.call.strip().upper()
    return call == own if own else "/" not in call


def _grid_fits(grid: str, site: Site, tqsl: bool) -> bool:
    grids = [g.strip().upper() for g in site.grid.split(",") if g.strip()]
    if not grid or not grids:
        return True
    # JO41 and JO41CT agree, JO41CT and JO41DU do not.  TQSL only accepts a
    # log locator that is shorter than the location's if it has 4 characters,
    # and never a longer one (tqslconvert.cpp).
    if tqsl:
        return any(g == grid or (len(grid) == 4 and g.startswith(grid))
                   for g in grids)
    return any(g.startswith(grid) or grid.startswith(g) for g in grids)


def select_site(qso: QSO, sites: list[Site], preferred: str,
                tqsl: bool = False) -> str | None:
    """Ident of the site for *qso*, or None if none of them fits.

    *preferred* (the configured one) wins.  If it is not among *sites* nothing
    can be checked: it is used unless the callsign has a "/".
    """
    call = (qso.station_callsign or "").strip().upper()
    grid = (qso.my_gridsquare or "").strip().upper()
    configured = next((s for s in sites if s.ident == preferred), None)
    if configured is None:
        return None if "/" in call else preferred
    fitting = [s for s in [configured, *sites]
               if _call_fits(call, s) and _grid_fits(grid, s, tqsl)]
    return fitting[0].ident if fitting else None


def describe(qso: QSO) -> str:
    """'DL4YM/P in JO31' for messages."""
    call = (qso.station_callsign or "").strip().upper() or "eigenes Rufzeichen"
    grid = (qso.my_gridsquare or "").strip().upper()
    return f"{call} in {grid}" if grid else call
