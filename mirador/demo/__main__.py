"""python -m mirador.demo  ->  recorre el flujo completo sin red y deja un informe en salida/.

1. Conector: parsea un listado y una ficha de pisos.com guardados en disco
   (fixtures saneadas, sin datos reales) y los normaliza a `Listing`.
2. Deduplicación: agrupa el mismo inmueble publicado en varios portales.
3. Valoración: genera un mercado sintético y valora tres inmuebles de ejemplo
   por comparables, con horquilla, nivel geográfico y comparables auditables.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from ..fetch import Documento
from ..grupos import agrupa
from ..portales.pisos import PisosScraper
from ..valoracion import Inmueble, Motor
from ..valoracion.base import desde_csv
from . import generar, informe

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = RAIZ / "tests" / "fixtures" / "pisos"

OBJETIVOS = (
    ("Piso céntrico con ascensor", Inmueble(lat=39.4712, lon=-0.3791, superficie=92, tipo="piso",
                                           habitaciones=3, banos=2, ascensor=True, planta="4",
                                           estado="Buen estado", plazas_garaje=1)),
    ("Ático en el ensanche", Inmueble(lat=39.4790, lon=-0.3700, superficie=110, tipo="atico",
                                      habitaciones=3, banos=2, ascensor=True, planta="8")),
    ("Piso de periferia a reformar", Inmueble(lat=39.4420, lon=-0.4120, superficie=68, tipo="piso",
                                              habitaciones=2, banos=1, ascensor=False, planta="3",
                                              estado="A reformar")),
)


def paso_conector() -> dict:
    s = PisosScraper()
    s.detalle = False
    listado = Documento(url="https://www.pisos.com/venta/pisos-la_jonquera/",
                        html=(FIXTURES / "resultados_venta.html").read_text(encoding="utf-8"),
                        status=200, ok=True)
    ficha = Documento(url="https://www.pisos.com/comprar/casa-la_jonquera_centro_urbano-10000003334_100500/",
                      html=(FIXTURES / "ficha_venta.html").read_text(encoding="utf-8"),
                      status=200, ok=True)
    tarjetas = s.parse_search_cards(listado)
    detalle = s.parse_listing(ficha)
    fila = lambda l: {k: getattr(l, k) for k in (
        "portal", "portal_listing_id", "tipo_inmueble", "titulo", "precio", "superficie_construida",
        "habitaciones", "banos", "municipio", "provincia", "anunciante_tipo", "dedupe_key")}
    return {"tarjetas": [fila(t) for t in tarjetas], "ficha": fila(detalle),
            "ficha_extras": detalle.raw.get("extras"), "ficha_fotos": len(detalle.imagenes),
            "certificado": detalle.certificado_energetico}


def paso_grupos() -> dict:
    foto = "https://cdn.example.com/fotos/7f3a91c2e8d04b55a1c9e2f0b7d6a3c4.jpg"
    anuncios = [
        dict(id="p-1", portal="pisos", precio=214000.0, n_fotos=12, primera_foto=foto,
             last_seen_at="2026-11-30T10:00:00+00:00", dedupe_key="k-a", raw={}),
        dict(id="f-7", portal="fotocasa", precio=209000.0, n_fotos=18, primera_foto=foto + "?w=800",
             last_seen_at="2026-11-30T12:00:00+00:00", dedupe_key=None, raw={}),
        dict(id="h-3", portal="habitaclia", precio=214000.0, n_fotos=9, primera_foto=None,
             last_seen_at="2026-11-29T09:00:00+00:00", dedupe_key="k-a", raw={}),
        dict(id="m-9", portal="milanuncios", precio=99000.0, n_fotos=4, primera_foto=None,
             last_seen_at="2026-11-30T08:00:00+00:00", dedupe_key="k-b", raw={}),
    ]
    return agrupa(anuncios)


def paso_valoracion(salida: Path) -> list:
    csv_path = generar.genera(salida / "comparables_demo.csv.gz")
    motor = Motor(desde_csv(str(csv_path)))
    out = []
    for nombre, obj in OBJETIVOS:
        v = motor.valora(obj)
        out.append({"nombre": nombre, "inmueble": asdict(obj), "valoracion": asdict(v),
                    "resumen": v.resumen()})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Demo de Mirador sin red ni claves")
    ap.add_argument("--salida", default=str(RAIZ / "salida"))
    a = ap.parse_args(argv)
    salida = Path(a.salida)
    salida.mkdir(parents=True, exist_ok=True)

    res = {"conector": paso_conector(), "grupos": paso_grupos(), "valoraciones": paso_valoracion(salida)}

    print("== 1. Conector pisos.com (fixtures saneadas)")
    for t in res["conector"]["tarjetas"]:
        print("  %-28s %9s EUR  %4s m2  %s" % ((t["titulo"] or "")[:28], f"{t['precio']:,.0f}",
                                             t["superficie_construida"], t["municipio"]))
    f = res["conector"]["ficha"]
    print("  ficha: %s · %d fotos · certificado %s · extras %s" % (
        f["titulo"], res["conector"]["ficha_fotos"], res["conector"]["certificado"],
        ", ".join(res["conector"]["ficha_extras"] or [])))
    print("\n== 2. Deduplicación entre portales")
    for g in res["grupos"]["grupos"]:
        print("  grupo de %d anuncios %s · reglas %s · representante %s" % (
            g["n_anuncios"], g["portales"], g["reglas"], g["representante_id"]))
    print("\n== 3. Valoración por comparables (mercado sintético)")
    for v in res["valoraciones"]:
        print("  %-30s %s" % (v["nombre"], v["resumen"]))

    (salida / "demo.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str),
                                      encoding="utf-8")
    html = informe.genera(res)
    (salida / "informe.html").write_text(html, encoding="utf-8")
    print("\nInforme: %s" % (salida / "informe.html"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
