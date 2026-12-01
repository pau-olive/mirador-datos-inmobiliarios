#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from datetime import datetime

IV_MIN, IV_MAX = 5, 3600


def plan(now_s: float, used: int, cap: int, workers: int,
         start_s: float, end_s: float) -> tuple[str, float]:
    if cap <= 0 or used >= cap:
        return ("IDLE_DONE", 1800)
    if end_s <= start_s:
        return ("IDLE_OUT", 1800)
    if now_s >= end_s:
        return ("IDLE_OUT", 1800)
    if now_s < start_s:
        espera = start_s - now_s
        return ("IDLE_OUT", espera if espera < 1800 else 1800)

    franja = max(1.0, end_s - start_s)
    objetivo_s = start_s + franja * min(max(used, 0), cap) / float(cap)
    iv = objetivo_s - now_s
    return ("RUN", max(IV_MIN, min(IV_MAX, iv)))


def segundos_del_dia(ahora: datetime | None = None) -> float:
    ahora = ahora or datetime.now()
    medianoche = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    return (ahora - medianoche).total_seconds()


def plan_portal(portal: str, used: int | None = None, ahora: datetime | None = None,
                workers: int = 1) -> tuple[str, float, int, int, int]:
    from . import config

    cfg = config.portal_config(portal)
    cap = cfg.daily_cap
    if config.turbo(portal):
        return ("RUN", IV_MIN, cap, used or 0, cap)
    if used is None:
        from .store import Store
        used = Store().anuncios_hoy(portal)
    mode, iv = plan(segundos_del_dia(ahora), used, cap, workers,
                    cfg.work_start * 3600, cfg.work_end * 3600)
    return mode, iv, cap, used, max(0, cap - used)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ritmo del día de un portal")
    ap.add_argument("--portal", required=True)
    ap.add_argument("--used", type=int, default=None,
                    help="anuncios ya hechos hoy (por defecto: los lee de Supabase)")
    ap.add_argument("--workers", type=int, default=1)
    a = ap.parse_args(argv)
    mode, iv, cap, used, rem = plan_portal(a.portal, used=a.used, workers=a.workers)
    print("%s %d %d %d %d" % (mode, int(iv), cap, used, rem))
    return 0


if __name__ == "__main__":
    sys.exit(main())
