from __future__ import annotations

import math
from typing import Iterable, Sequence

KM_POR_GRADO = 111.32


def proyecta(lat: float, lon: float) -> tuple:
    return (lon * math.cos(math.radians(lat)) * KM_POR_GRADO, lat * KM_POR_GRADO)


def distancia_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


class Rejilla:

    __slots__ = ("lado", "celdas", "puntos")

    def __init__(self, puntos: Sequence, lado_km: float = 1.0):
        self.lado = float(lado_km)
        self.puntos = list(puntos)
        self.celdas: dict = {}
        for i, p in enumerate(self.puntos):
            self.celdas.setdefault(self._celda(p.lat, p.lon), []).append(i)

    def _celda(self, lat: float, lon: float) -> tuple:
        x, y = proyecta(lat, lon)
        return (int(math.floor(x / self.lado)), int(math.floor(y / self.lado)))

    def __len__(self) -> int:
        return len(self.puntos)

    def cerca(self, lat: float, lon: float, radio_km: float) -> list:
        x0, y0 = proyecta(lat, lon)
        r = float(radio_km)
        cx, cy = self._celda(lat, lon)
        n = int(math.ceil(r / self.lado))
        fuera = []
        r2 = r * r
        get = self.celdas.get
        pts = self.puntos
        for dx in range(-n, n + 1):
            for dy in range(-n, n + 1):
                idxs = get((cx + dx, cy + dy))
                if not idxs:
                    continue
                for i in idxs:
                    p = pts[i]
                    px = p.lon * math.cos(math.radians(p.lat)) * KM_POR_GRADO
                    py = p.lat * KM_POR_GRADO
                    d2 = (px - x0) ** 2 + (py - y0) ** 2
                    if d2 <= r2:
                        fuera.append((i, math.sqrt(d2)))
        return fuera
