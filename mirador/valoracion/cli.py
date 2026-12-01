from __future__ import annotations

import argparse
import json
import sys

from . import base
from .modelo import Inmueble
from .motor import Motor


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Mirador: motor de precio justo por comparables")
    ap.add_argument("--vuelca", metavar="DESTINO",
                    help="saca los comparables de la BD a un CSV comprimido y sale")
    ap.add_argument("--csv", help="volcado de comparables")
    ap.add_argument("--lat", type=float)
    ap.add_argument("--lon", type=float)
    ap.add_argument("--m2", type=float)
    ap.add_argument("--tipo", default="piso")
    ap.add_argument("--habitaciones", type=int)
    ap.add_argument("--banos", type=int)
    ap.add_argument("--ascensor", choices=("si", "no"))
    ap.add_argument("--plazas", type=int, default=0, help="plazas de garaje que van con él")
    ap.add_argument("--trasteros", type=int, default=0)
    ap.add_argument("--json", action="store_true", help="salida en JSON")
    a = ap.parse_args(argv)

    if a.vuelca:
        print(base.vuelca_csv(a.vuelca))
        return 0
    if not (a.csv and a.lat is not None and a.lon is not None and a.m2):
        ap.error("hacen falta --csv, --lat, --lon y --m2")

    mot = Motor(base.desde_csv(a.csv))
    v = mot.valora(Inmueble(
        lat=a.lat, lon=a.lon, superficie=a.m2, tipo=a.tipo,
        habitaciones=a.habitaciones, banos=a.banos,
        ascensor=None if a.ascensor is None else (a.ascensor == "si"),
        plazas_garaje=a.plazas, trasteros=a.trasteros))

    if a.json:
        d = dict(v.__dict__)
        d["comparables"] = [c.__dict__ for c in v.comparables]
        print(json.dumps(d, ensure_ascii=False, indent=1, default=str))
        return 0 if v.ok else 1

    if not v.ok:
        print(f"SIN VALORACIÓN — {v.motivo}")
        return 1
    print(v.resumen())
    print(f"  vivienda {v.valor_vivienda:,.0f} €" +
          (f"  ·  extras (plazas/trasteros) {v.valor_extras:,.0f} €" if v.valor_extras else ""))
    print(f"  radio {v.radio_m} m · dispersión de la zona {v.dispersion_pct}% · "
          f"confianza {v.confianza}")
    print("\n  avisos:")
    for x in v.avisos:
        print(f"   · {x}")
    print(f"\n  los {min(10, len(v.comparables))} comparables que más pesan:")
    print(f"   {'dist':>7} {'portal':<12} {'tipo':<12} {'m²':>6} {'precio':>11} "
          f"{'€/m²':>8} {'€/m² hom.':>10} {'peso':>6}")
    for c in sorted(v.comparables, key=lambda c: -c.peso)[:10]:
        print(f"   {c.distancia_m:>5} m {c.portal:<12} {c.tipo:<12} {c.m2:>6.0f} "
              f"{c.precio:>11,.0f} {c.eur_m2:>8,.0f} {c.eur_m2_homogeneizado:>10,.0f} "
              f"{c.peso:>6.2f}")
        if c.url:
            print(f"           {c.url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
