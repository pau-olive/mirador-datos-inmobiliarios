"""Genera un mercado sintético de anuncios para probar el motor de valoración.

Ciudad ficticia ("Villamar") con un centro caro y una periferia más barata,
elasticidad precio-superficie, prima por ascensor y por planta alta, estado de
conservación y ruido log-normal. Determinista (semilla fija): mismos datos en
cada ejecución.
"""
from __future__ import annotations

import csv
import gzip
import math
import random
from pathlib import Path

from ..valoracion.base import CAMPOS

CENTRO = (39.4700, -0.3800)
MUNICIPIO = "Villamar"
PROVINCIA = "Valencia"
KM_LAT = 1 / 111.0
KM_LON = 1 / (111.0 * math.cos(math.radians(CENTRO[0])))

ESTADOS = (("Reformado", 1.08), ("Buen estado", 1.0), ("A reformar", 0.82))


def eur_m2_base(dist_km: float) -> float:
    return 1150 + 2350 * math.exp(-dist_km / 2.2)


def anuncio(rng: random.Random, i: int) -> dict:
    ang = rng.uniform(0, 2 * math.pi)
    dist = abs(rng.gauss(0, 2.6))
    lat = CENTRO[0] + dist * math.sin(ang) * KM_LAT
    lon = CENTRO[1] + dist * math.cos(ang) * KM_LON
    r = rng.random()
    if r < 0.05:
        precio = round(rng.uniform(12000, 30000) * (1.4 if dist < 1.5 else 1.0), -2)
        return dict(id="demo-%05d" % i, portal=rng.choice(("pisos", "demo")), url="",
                    tipo_inmueble="garaje", precio=precio, superficie_construida=12,
                    habitaciones="", banos="", ascensor="", estado_conservacion="",
                    planta="-1", lat=round(lat, 6), lon=round(lon, 6),
                    municipio=MUNICIPIO, provincia=PROVINCIA)
    tipo = "casa" if r > 0.9 else ("atico" if r > 0.84 else "piso")
    m2 = max(32, int(rng.lognormvariate(math.log(85 if tipo != "casa" else 160), 0.32)))
    hab = max(1, min(6, round(m2 / 28)))
    banos = 1 if m2 < 85 else (2 if m2 < 150 else 3)
    planta = 0 if tipo == "casa" else rng.randint(0, 9)
    ascensor = tipo != "casa" and (planta > 3 or rng.random() < 0.6)
    estado, f_estado = rng.choices(ESTADOS, weights=(3, 5, 2))[0]
    f = eur_m2_base(dist) * (m2 / 85) ** -0.12 * f_estado
    f *= 1.06 if ascensor else (0.93 if planta >= 3 else 1.0)
    f *= 1.12 if tipo == "atico" else (0.9 if tipo == "casa" else 1.0)
    f *= rng.lognormvariate(0, 0.11)
    precio = round(f * m2, -3)
    return dict(id="demo-%05d" % i, portal=rng.choice(("pisos", "demo")),
                url="https://example.com/anuncio/%05d" % i, tipo_inmueble=tipo,
                precio=precio, superficie_construida=m2, habitaciones=hab, banos=banos,
                ascensor="true" if ascensor else "false", estado_conservacion=estado,
                planta=str(planta), lat=round(lat, 6), lon=round(lon, 6),
                municipio=MUNICIPIO, provincia=PROVINCIA)


def genera(destino: Path, n: int = 2500, semilla: int = 7) -> Path:
    rng = random.Random(semilla)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(destino, "wt", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(CAMPOS))
        w.writeheader()
        for i in range(n):
            w.writerow(anuncio(rng, i))
    return destino


if __name__ == "__main__":
    print(genera(Path("salida/comparables_demo.csv.gz")))
