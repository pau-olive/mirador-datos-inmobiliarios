from __future__ import annotations

import csv
import gzip
import os
import subprocess
from typing import Iterable, Iterator, Optional

from . import saneo
from .modelo import Comparable

CAMPOS = (
    "id", "portal", "url", "tipo_inmueble", "precio", "superficie_construida",
    "habitaciones", "banos", "ascensor", "estado_conservacion", "planta",
    "lat", "lon", "municipio", "provincia",
)

MODALIDADES_NO_TESTIGO = ("npl", "cdr", "subasta")

MODALIDAD_SQL = "lower(p.raw->'_operation'->>'subType')"

_LISTA_NO_TESTIGO = ", ".join("'%s'" % m for m in MODALIDADES_NO_TESTIGO)

CONSULTA = """
SELECT p.id::text, p.portal, p.url, p.tipo_inmueble, p.precio,
       p.superficie_construida, p.habitaciones, p.banos, p.ascensor,
       p.estado_conservacion, p.planta,
       COALESCE(p.lat, geo.lat) AS lat,
       COALESCE(p.lon, geo.lon) AS lon,
       p.municipio, p.provincia,
       CASE WHEN p.lat IS NULL THEN COALESCE(geo.precision, 'PORTAL')
            ELSE 'PORTAL' END AS origen_geo,
       %s AS modalidad
FROM public.portal_listings p
LEFT JOIN public.portal_listing_grupos g ON g.listing_id = p.id
LEFT JOIN public.valoracion_listing_geo geo
       ON geo.listing_id = p.id AND geo.usable
WHERE p.operacion = 'venta'
  AND p.delisted_at IS NULL
  AND (g.listing_id IS NULL OR g.es_representante)
  AND COALESCE(p.lat, geo.lat) BETWEEN 27 AND 44
  AND COALESCE(p.lon, geo.lon) BETWEEN -19 AND 5
  AND p.precio > 0
  -- ni deuda ni remate: ver MODALIDADES_NO_TESTIGO, arriba
  AND (%s IS NULL OR %s NOT IN (%s))
""" % (MODALIDAD_SQL, MODALIDAD_SQL, MODALIDAD_SQL, _LISTA_NO_TESTIGO)


def _b(v) -> Optional[bool]:
    s = str(v).strip().lower()
    if s in ("t", "true", "1", "yes", "si", "sí"):
        return True
    if s in ("f", "false", "0", "no"):
        return False
    return None


def _i(v) -> Optional[int]:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def desde_filas(filas: Iterable[dict]) -> Iterator[Comparable]:
    for r in filas:
        if (r.get("modalidad") or "").strip().lower() in MODALIDADES_NO_TESTIGO:
            continue
        cubo = saneo.cubo(r.get("tipo_inmueble"))
        if cubo == "otro":
            continue
        try:
            precio = float(r["precio"])
        except (TypeError, ValueError, KeyError):
            continue
        if precio <= 0:
            continue
        try:
            m2 = float(r.get("superficie_construida") or 0)
        except (TypeError, ValueError):
            m2 = 0.0
        try:
            lat, lon = float(r["lat"]), float(r["lon"])
        except (TypeError, ValueError, KeyError):
            continue
        prov = saneo.provincia_canonica(r.get("provincia"))
        if prov in saneo.FUERA_DE_ESPANA:
            continue

        if cubo == "garaje":
            if not (saneo.GARAJE_MIN <= precio <= saneo.GARAJE_MAX):
                continue
            valor = precio
        else:
            if not saneo.superficie_valida(m2):
                continue
            valor = precio / m2
            if not saneo.eur_m2_valido(valor):
                continue

        yield Comparable(
            id=str(r["id"]), portal=r.get("portal") or "", lat=lat, lon=lon,
            precio=precio, m2=m2, valor=valor,
            tipo=(r.get("tipo_inmueble") or "").lower(), cubo=cubo,
            habitaciones=_i(r.get("habitaciones")), banos=_i(r.get("banos")),
            estado=saneo.estado(r.get("estado_conservacion")),
            planta=saneo.planta(r.get("planta")), ascensor=_b(r.get("ascensor")),
            municipio=saneo.clave_texto(r.get("municipio")), provincia=prov,
            url=r.get("url") or None,
            origen_geo=r.get("origen_geo") or "PORTAL",
        )


def desde_csv(path: str) -> list:
    abrir = gzip.open if path.endswith(".gz") else open
    with abrir(path, "rt", newline="", encoding="utf-8") as f:
        return list(desde_filas(csv.DictReader(f)))


def vuelca_csv(destino: str, psql: str | None = None) -> str:
    psql = psql or os.environ.get("MIRADOR_PSQL", "psql \"$DATABASE_URL\"")
    sql = f"COPY ({CONSULTA}) TO STDOUT WITH (FORMAT csv, HEADER true)"
    cmd = f'{psql} -c "{sql}"'
    with gzip.open(destino, "wb") as f:
        p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, check=True)
        f.write(p.stdout)
    return destino


def desde_bd(conexion) -> list:
    cur = conexion.cursor()
    cur.execute(CONSULTA)
    cols = [d[0] for d in cur.description]
    return list(desde_filas(dict(zip(cols, row)) for row in cur.fetchall()))
