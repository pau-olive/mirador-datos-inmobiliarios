from __future__ import annotations

import re
import unicodedata
from typing import Optional


RESIDENCIAL = frozenset((
    "piso", "casa", "chalet", "atico", "duplex", "planta-baja", "estudio",
    "triplex", "masia",
))
GARAJE = frozenset(("garaje", "trastero"))
LOCALES = frozenset(("local", "oficina", "nave", "industrial"))
SUELO = frozenset(("terreno", "solar", "suelo"))


def cubo(tipo_inmueble: Optional[str]) -> str:
    t = (tipo_inmueble or "").strip().lower()
    if t in GARAJE:
        return "garaje"
    if t in LOCALES:
        return "locales"
    if t in SUELO:
        return "urbanizable"
    if t in RESIDENCIAL:
        return "residencial"
    return "otro"


SUP_MIN, SUP_MAX = 15, 5000

EUR_M2_MIN, EUR_M2_MAX = 150, 15000

M2_POR_PLAZA = 25
GARAJE_MIN, GARAJE_MAX = 1000, 200000

PRECIO_MINIMO_POR_CUBO = {
    "garaje": 1000,
    "urbanizable": 500,
    "rustico": 300,
    "locales": 3000,
    "residencial": 5000,
}
PRECIO_MINIMO_POR_DEFECTO = 1000


def precio_creible(precio: Optional[float], cubo: Optional[str] = None) -> bool:
    if not precio or precio <= 0:
        return False
    return precio >= PRECIO_MINIMO_POR_CUBO.get(cubo or "", PRECIO_MINIMO_POR_DEFECTO)


VALOR_MAX = 3_000_000


def superficie_valida(m2: Optional[float]) -> bool:
    return m2 is not None and SUP_MIN <= m2 <= SUP_MAX


def eur_m2_valido(v: Optional[float]) -> bool:
    return v is not None and EUR_M2_MIN <= v <= EUR_M2_MAX


def _sin_acentos(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn")


def clave_texto(s: Optional[str]) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", _sin_acentos(s).strip().lower())


_PROVINCIA_CANONICA = {
    "alicante": "alicante", "alicante/alacant": "alicante",
    "alacant/alicante": "alicante", "alacant": "alicante",
    "valencia": "valencia", "valencia/valencia": "valencia",
    "valencia valencia": "valencia",
    "castellon": "castellon", "castellon/castello": "castellon",
    "castellon - castello": "castellon", "castello": "castellon",
    "castellon castello": "castellon", "castello/castellon": "castellon",
    "illes balears": "baleares", "islas baleares - illes balears": "baleares",
    "baleares": "baleares", "mallorca": "baleares", "ibiza / eivissa": "baleares",
    "bizkaia": "bizkaia", "vizcaya - bizkaia": "bizkaia", "vizcaya": "bizkaia",
    "gipuzkoa": "gipuzkoa", "guipuzcoa - gipuzkoa": "gipuzkoa",
    "guipuzcoa": "gipuzkoa",
    "araba - alava": "alava", "alava - araba": "alava", "araba/alava": "alava",
    "alava": "alava", "araba": "alava",
    "navarra": "navarra", "navarra - nafarroa": "navarra", "nafarroa": "navarra",
    "a coruna": "a coruna", "la coruna": "a coruna",
    "ourense": "ourense", "orense": "ourense",
    "lleida": "lleida", "lerida": "lleida",
    "girona": "girona", "gerona": "girona",
    "santa cruz de tenerife": "santa cruz de tenerife",
    "tenerife": "santa cruz de tenerife",
    "avila": "avila",
}

FUERA_DE_ESPANA = frozenset(("andorra",))


_ARTICULO_DETRAS = re.compile(r"^(.*?)\s*\((la|las|el|los|a|as|o|os|illes|les)\)$", re.I)

_ISLAS = {"la gomera": "santa cruz de tenerife", "la palma": "santa cruz de tenerife",
          "el hierro": "santa cruz de tenerife", "tenerife": "santa cruz de tenerife",
          "gran canaria": "las palmas", "lanzarote": "las palmas",
          "fuerteventura": "las palmas"}


def provincia_canonica(provincia: Optional[str]) -> str:
    k = clave_texto(provincia)
    if k in _PROVINCIA_CANONICA:
        return _PROVINCIA_CANONICA[k]
    m = _ARTICULO_DETRAS.match(k)
    if m:
        k = f"{m.group(2).lower()} {m.group(1)}".strip()
        k = re.sub(r"\s+", " ", k)
        if k in _PROVINCIA_CANONICA:
            return _PROVINCIA_CANONICA[k]
    if k in _ISLAS:
        return _ISLAS[k]
    return _PROVINCIA_CANONICA.get(k, k)


_ESTADO = {
    "a reformar": "reformar", "torestore": "reformar", "for_recovery": "reformar",
    "to_restore": "reformar", "a rehabilitar": "reformar", "obra": "reformar",
    "en buen estado": "bueno", "bien": "bueno", "used": "bueno", "buen estado": "bueno",
    "seminuevo": "bueno", "good": "bueno",
    "reformado": "nuevo", "casi nuevo": "nuevo", "a estrenar": "nuevo",
    "almost_new": "nuevo", "renovated": "nuevo", "obra nueva": "nuevo",
    "new": "nuevo", "nuevo": "nuevo",
}


def estado(v: Optional[str]) -> Optional[str]:
    return _ESTADO.get(clave_texto(v).replace("-", " "))


_PLANTA_PALABRA = {
    "bajo": 0, "baja": 0, "planta baja": 0, "bj": 0,
    "entreplanta": 0, "semisotano": -1, "sotano": -1, "subsuelo": -1,
    "principal": 1, "entresuelo": 1,
}


def planta(v: Optional[str]) -> Optional[int]:
    k = clave_texto(v).replace("ª", "").replace("º", "").strip()
    if not k:
        return None
    if k in _PLANTA_PALABRA:
        return _PLANTA_PALABRA[k]
    m = re.match(r"^-?\d{1,2}$", k)
    if m:
        n = int(k)
        return n if -2 <= n <= 40 else None
    return None
