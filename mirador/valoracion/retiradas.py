from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence


MAX_FRACCION_FALLOS = 0.20


def barrido_bueno(anuncios: Optional[int], urls: Optional[int],
                  fallos: Optional[int], bloqueado: Optional[bool]) -> bool:
    if bloqueado:
        return False
    if not anuncios or anuncios <= 0:
        return False
    if urls and fallos is not None and urls > 0:
        if fallos / float(urls) > MAX_FRACCION_FALLOS:
            return False
    return True


MIN_BARRIDOS = 3

MIN_DIAS_EN_MERCADO = 2.0


@dataclass
class Indicadores:
    listing_id: str
    n_observaciones: int = 0
    n_movimientos: int = 0
    n_bajadas: int = 0
    n_subidas: int = 0
    precio_salida: Optional[float] = None
    precio_actual: Optional[float] = None
    variacion_pct: Optional[float] = None
    bajada_max_pct: Optional[float] = None
    subida_max_pct: Optional[float] = None
    dias_publicado: Optional[float] = None
    velocidad_pct_dia: Optional[float] = None


def indicadores(listing_id: str, observaciones: Sequence,
                first_seen=None, last_seen=None) -> Indicadores:
    obs = sorted(((float(p), t) for p, t in observaciones if p and float(p) > 0),
                 key=lambda x: x[1])
    ind = Indicadores(listing_id=listing_id, n_observaciones=len(obs))
    if not obs:
        return ind
    ind.precio_salida = obs[0][0]
    ind.precio_actual = obs[-1][0]
    subidas, bajadas = [], []
    for (p0, _), (p1, _) in zip(obs, obs[1:]):
        if p1 == p0:
            continue
        d = (p1 - p0) / p0 * 100.0
        ind.n_movimientos += 1
        (subidas if d > 0 else bajadas).append(abs(d))
    ind.n_subidas, ind.n_bajadas = len(subidas), len(bajadas)
    ind.subida_max_pct = round(max(subidas), 2) if subidas else None
    ind.bajada_max_pct = round(max(bajadas), 2) if bajadas else None
    if ind.precio_salida:
        ind.variacion_pct = round(
            (ind.precio_actual - ind.precio_salida) / ind.precio_salida * 100.0, 2)
    ini = first_seen or obs[0][1]
    fin = last_seen or obs[-1][1]
    try:
        dias = (fin - ini).total_seconds() / 86400.0
    except Exception:
        dias = None
    if dias is not None and dias >= 0:
        ind.dias_publicado = round(dias, 2)
        if dias >= 1 and ind.variacion_pct is not None:
            ind.velocidad_pct_dia = round(ind.variacion_pct / dias, 4)
    return ind


REPUBLICACION_DIAS = 21
REPUBLICACION_METROS = 150
REPUBLICACION_BANDA_SUP = 0.05


@dataclass
class Retirada:
    grupo_id: str
    motivo: str
    confianza: float
    barridos_sin_ver: int
    dias_en_mercado: Optional[float] = None
    precio_salida: Optional[float] = None
    precio_final: Optional[float] = None
    ajuste_pct: Optional[float] = None
    notas: dict = field(default_factory=dict)


def clasifica(dias_en_mercado: Optional[float], barridos_sin_ver: int,
              variacion_pct: Optional[float], hay_republicacion: bool,
              n_portales: int = 1) -> tuple:
    notas = []
    if barridos_sin_ver < MIN_BARRIDOS:
        return "indeterminada", 0.0
    if hay_republicacion:
        return "republicado", 0.75
    if dias_en_mercado is not None and dias_en_mercado < MIN_DIAS_EN_MERCADO:
        return "retirada_sin_venta", 0.6
    if variacion_pct is not None and variacion_pct > 2:
        return "retirada_sin_venta", 0.5

    conf = 0.35
    conf += min(0.25, 0.05 * (barridos_sin_ver - MIN_BARRIDOS))
    if dias_en_mercado and dias_en_mercado >= 14:
        conf += 0.15
    if dias_en_mercado and dias_en_mercado >= 60:
        conf += 0.10
    if n_portales >= 2:
        conf += 0.10
    return "venta_probable", round(min(0.9, conf), 2)


MUESTRA_MINIMA = {
    "ajuste_cierre_provincia": 200,
    "ajuste_cierre_nacional": 500,
    "tiempo_venta_zona": 100,
    "tiempo_venta_nacional": 300,
    "tendencia_provincia": 500,
    "senal_bajada_tiempo": 1000,
}


def hay_muestra(clave: str, n: int) -> bool:
    return n >= MUESTRA_MINIMA.get(clave, 10 ** 9)


def peso_por_muestra(clave: str, n: int) -> float:
    m = MUESTRA_MINIMA.get(clave)
    if not m or n <= 0:
        return 0.0
    if n >= m:
        return 1.0
    if n < m / 2:
        return 0.0
    return round(math.sqrt((n - m / 2) / (m / 2)), 3)


def mezcla_con_prior(clave: str, medido: Optional[float], prior: float,
                     n: int) -> tuple:
    if medido is None or n <= 0:
        return prior, f"prior (sin muestra; hacen falta {MUESTRA_MINIMA.get(clave, '?')})"
    w = peso_por_muestra(clave, n)
    if w <= 0:
        return prior, f"prior (n={n}, hacen falta {MUESTRA_MINIMA.get(clave, '?')})"
    if w >= 1:
        return medido, f"medido (n={n})"
    return (w * medido + (1 - w) * prior,
            f"mezcla {w:.0%} medido (n={n}) / {1-w:.0%} prior")


@dataclass
class Medidas:
    tiempo_venta: dict = field(default_factory=dict)
    ajuste_cierre: dict = field(default_factory=dict)
    tiempo_venta_nacional: tuple = (None, 0)
    ajuste_cierre_nacional: tuple = (None, 0)

    def meses_hasta_vender(self, provincia: Optional[str], cubo: str,
                           prior_meses: float) -> tuple:
        clave = (provincia or "", cubo)
        dias, n = self.tiempo_venta.get(clave, (None, 0))
        if n:
            v, fuente = mezcla_con_prior("tiempo_venta_zona",
                                         dias / 30.0 if dias else None,
                                         prior_meses, n)
            if "prior (sin" not in fuente:
                return v, f"{fuente} · {provincia}/{cubo}"
        dias, n = self.tiempo_venta_nacional
        return mezcla_con_prior("tiempo_venta_nacional",
                                dias / 30.0 if dias else None, prior_meses, n)

    def factor_cierre(self, provincia: Optional[str], prior: float = 1.0) -> tuple:
        pctv, n = self.ajuste_cierre.get(provincia or "", (None, 0))
        if n:
            v, fuente = mezcla_con_prior("ajuste_cierre_provincia",
                                         1 + (pctv / 100.0) if pctv is not None else None,
                                         prior, n)
            if "prior (sin" not in fuente:
                return v, f"{fuente} · {provincia}"
        pctv, n = self.ajuste_cierre_nacional
        return mezcla_con_prior("ajuste_cierre_nacional",
                                1 + (pctv / 100.0) if pctv is not None else None,
                                prior, n)


CONFIANZA_MINIMA = 0.5


def _mediana(xs):
    s = sorted(xs)
    n = len(s)
    if not n:
        return None
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def desde_filas(filas: Sequence) -> Medidas:
    m = Medidas()
    buenas = [f for f in filas
              if f.get("motivo") == "venta_probable"
              and (f.get("confianza") or 0) >= CONFIANZA_MINIMA]
    por_zona, por_prov, dias_nac, aj_nac = defaultdict(list), defaultdict(list), [], []
    for f in buenas:
        prov = f.get("provincia") or ""
        if f.get("dias") is not None:
            por_zona[(prov, f.get("cubo") or "residencial")].append(f["dias"])
            dias_nac.append(f["dias"])
        if f.get("ajuste") is not None:
            por_prov[prov].append(f["ajuste"])
            aj_nac.append(f["ajuste"])
    m.tiempo_venta = {k: (_mediana(v), len(v)) for k, v in por_zona.items()}
    m.ajuste_cierre = {k: (_mediana(v), len(v)) for k, v in por_prov.items()}
    m.tiempo_venta_nacional = (_mediana(dias_nac), len(dias_nac))
    m.ajuste_cierre_nacional = (_mediana(aj_nac), len(aj_nac))
    return m


SIN_MEDIDAS = Medidas()
