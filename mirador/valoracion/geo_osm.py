from __future__ import annotations

import csv
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from .rejilla import KM_POR_GRADO, distancia_km, proyecta


_TIPOS = r"""
c|c/|cl|calle|carrer|carre|rua|rúa|karrika|kalea|kale|
av|avd|avda|avinguda|avenida|avgda|etorbidea|
pl|plz|pza|plaza|placa|plaça|praza|plazoleta|enparantza|
ps|pso|paseo|passeig|paseig|pasaje|passatge|pasadizo|
cr|ctra|carretera|carreterra|errepidea|
cno|camino|cami|camí|bidea|
trav|travesia|travessia|travesía|
ronda|rambla|gran via|gran vía|via|vía|
urb|urbanizacion|urbanización|urbanitzacio|
bda|barriada|barrio|barri|auzoa|
gta|glorieta|rotonda|
poligono|polígono|pol|pgno|poligon|
sector|parque|parc|jardines|
lugar|lg|aldea|paraje|partida|
subida|bajada|cuesta|costanilla|callejon|callejón|carreró
"""
_TIPOS_RE = re.compile(
    r"^(?:" + "|".join(t.strip() for t in _TIPOS.split("|") if t.strip()) + r")\.?\s+",
    re.I)

_PALABRAS_VACIAS = frozenset((
    "de", "del", "de la", "la", "el", "los", "las", "lo", "d", "dels", "des",
    "da", "do", "dos", "das", "i", "y", "e", "a", "al", "en",
))

_NUM_RE = re.compile(r"(?:^|[\s,])(?:n[ºo°]?\.?\s*)?(\d{1,4})\s*(?:[a-zA-Z]?)\s*$")


def _sin_acentos(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn")


def normaliza_via(nombre: Optional[str]) -> str:
    if not nombre:
        return ""
    s = _sin_acentos(str(nombre)).lower()
    s = s.replace("'", " ").replace("`", " ").replace("’", " ")
    s = re.sub(r"[^\w\s/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(2):
        s2 = _TIPOS_RE.sub("", s).strip()
        if s2 == s:
            break
        s = s2
    tokens = [t for t in s.split() if t and t not in _PALABRAS_VACIAS]
    return " ".join(tokens)


def parte_numero(direccion: Optional[str]) -> tuple:
    if not direccion:
        return "", None
    d = str(direccion).strip().rstrip(".,;")
    if " - " in d:
        d = d.rsplit(" - ", 1)[-1].strip()
    m = _NUM_RE.search(d)
    if not m:
        return _sin_rotulo_numero(d), None
    return _sin_rotulo_numero(d[:m.start()].strip().rstrip(",;-")), m.group(1)


_ROTULO_NUM = re.compile(r"[,\s]*(?:n[ºo°]|num|núm|numero|número)\.?\s*$", re.I)


def _sin_rotulo_numero(s: str) -> str:
    return _ROTULO_NUM.sub("", s).strip().rstrip(",;-")


@dataclass
class Punto:
    lat: float
    lon: float
    precision: str
    detalle: str = ""


class GeocodificadorOSM:

    RADIO_MUNICIPIO_KM = 25.0

    def __init__(self, portales_csv: str, viales_csv: str, centroides: dict):
        self.centroides = centroides
        self.portales: dict = {}
        self.viales: dict = {}
        with open(portales_csv, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                k = normaliza_via(r["calle"])
                if not k:
                    continue
                try:
                    lat, lon = float(r["lat"]), float(r["lon"])
                except ValueError:
                    continue
                num = re.sub(r"[^\d]", "", r["numero"] or "")
                self.portales.setdefault(k, []).append((lat, lon, num))
        with open(viales_csv, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                k = normaliza_via(r["calle"])
                if not k:
                    continue
                try:
                    lat, lon = float(r["lat"]), float(r["lon"])
                except ValueError:
                    continue
                self.viales.setdefault(k, []).append((lat, lon, int(r["n_nodos"] or 1)))

    def __len__(self) -> int:
        return len(self.portales) + len(self.viales)

    def _ancla(self, municipio: str, provincia: str):
        from . import saneo
        return self.centroides.get(
            (saneo.provincia_canonica(provincia), saneo.clave_texto(municipio)))

    def geocodifica(self, direccion: Optional[str], municipio: Optional[str],
                    provincia: Optional[str]) -> Optional[Punto]:
        ancla = self._ancla(municipio or "", provincia or "")
        if ancla is None:
            return None
        via, num = parte_numero(direccion)
        clave = normaliza_via(via)
        if not clave:
            return None

        cands = self.portales.get(clave)
        if cands:
            cerca = [(la, lo, n) for la, lo, n in cands
                     if distancia_km(la, lo, ancla[0], ancla[1]) <= self.RADIO_MUNICIPIO_KM]
            if cerca:
                if num:
                    exactos = [c for c in cerca if c[2] == num]
                    if exactos:
                        la, lo, _ = min(exactos, key=lambda c: distancia_km(
                            c[0], c[1], ancla[0], ancla[1]))
                        return Punto(la, lo, "PORTAL", f"nº {num}")
                la = sum(c[0] for c in cerca) / len(cerca)
                lo = sum(c[1] for c in cerca) / len(cerca)
                return Punto(la, lo, "VIAL", f"{len(cerca)} portales de la vía")

        vs = self.viales.get(clave)
        if vs:
            cerca = [(la, lo, n) for la, lo, n in vs
                     if distancia_km(la, lo, ancla[0], ancla[1]) <= self.RADIO_MUNICIPIO_KM]
            if cerca:
                tot = sum(c[2] for c in cerca)
                la = sum(c[0] * c[2] for c in cerca) / tot
                lo = sum(c[1] * c[2] for c in cerca) / tot
                return Punto(la, lo, "VIAL", f"{len(cerca)} tramos")
        return None
