from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Any, Iterable, Optional

FOTO_INSERVIBLE = re.compile(
    r"(no[-_]?disponible|sin[-_]?foto|no[-_]?photo|placeholder|"
    r"/default[-_.]|[-_/]logo[-_.]|blank\.|dummy)",
    re.I,
)

_FICHERO_IDENTIFICADOR = re.compile(r"^(?=.*\d)[a-z0-9][a-z0-9._~-]{15,}$")

CAP_FOTO = 6

CAP_DISPERSION_PRECIO = 1.5

CAP_COMPONENTE = 80


def clave_adevinta(portal: str, raw: Any) -> Optional[str]:
    if not isinstance(raw, dict):
        return None
    v = raw.get("realEstateAdId") or raw.get("realestateadid")
    v = (str(v).strip().lower() if v is not None else "")
    if len(v) < 16:
        return None
    return "adevinta|" + v


def _sin_query(url: str) -> str:
    return url.split("?", 1)[0].split("#", 1)[0]


def claves_foto(url: Optional[str]) -> list:
    if not url or not isinstance(url, str):
        return []
    limpia = _sin_query(url.strip())
    if not limpia or FOTO_INSERVIBLE.search(limpia):
        return []

    claves = ["foto|" + limpia.lower()]
    fichero = limpia.rsplit("/", 1)[-1].lower()
    if _FICHERO_IDENTIFICADOR.match(fichero.rsplit(".", 1)[0] or fichero):
        claves.append("fichero|" + fichero)
    return claves


def clave_dedupe(dedupe_key: Optional[str]) -> Optional[str]:
    if not dedupe_key:
        return None
    return "dedupe|" + str(dedupe_key)


CAP_TITULO = 4

_TITULO_RELLENO = frozenset((
    "piso", "casa", "chalet", "atico", "duplex", "estudio", "apartamento",
    "vivienda", "adosado", "pareado", "unifamiliar", "planta", "obra", "nueva",
    "en", "venta", "de", "la", "el", "los", "las", "y", "a", "con", "para",
    "se", "vende", "del", "por", "un", "una", "al",
))


def clave_titulo(titulo: Any, precio: Any, superficie: Any,
                 lat: Any = None, lon: Any = None) -> Optional[str]:
    if precio is None or superficie is None or lat is None or lon is None:
        return None
    t = str(titulo or "").strip().lower()
    if not t:
        return None
    t = "".join(c for c in unicodedata.normalize("NFD", t)
                if unicodedata.category(c) != "Mn")
    palabras = [w for w in re.split(r"[^a-z0-9]+", t) if w]
    propias = [w for w in palabras if w not in _TITULO_RELLENO and len(w) > 2]
    if len(propias) < 2:
        return None
    try:
        p = int(round(float(precio)))
        m = int(round(float(superficie)))
    except (TypeError, ValueError):
        return None
    if p <= 0 or m <= 0:
        return None
    try:
        y, x = round(float(lat), 3), round(float(lon), 3)
    except (TypeError, ValueError):
        return None
    return "titulo|%s|%d|%d|%.3f|%.3f" % ("-".join(palabras), p, m, y, x)


def claves_de(anuncio: dict) -> list:
    claves = []
    ad = clave_adevinta(anuncio.get("portal") or "", anuncio.get("raw"))
    if ad:
        claves.append(ad)
    claves.extend(claves_foto(anuncio.get("primera_foto")))
    de = clave_dedupe(anuncio.get("dedupe_key"))
    if de:
        claves.append(de)
    ti = clave_titulo(anuncio.get("titulo"), anuncio.get("precio"),
                      anuncio.get("superficie_construida"),
                      anuncio.get("lat"), anuncio.get("lon"))
    if ti:
        claves.append(ti)
    return claves


def _orden_representante(anuncio: dict) -> tuple:
    return (
        -int(anuncio.get("n_fotos") or 0),
        anuncio.get("precio") if anuncio.get("precio") is not None else float("inf"),
        -_marca_de_tiempo(anuncio.get("last_seen_at")),
        str(anuncio.get("id") or ""),
    )


def _marca_de_tiempo(v: Any) -> float:
    if not v:
        return 0.0
    try:
        s = str(v).replace("Z", "+00:00")
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return 0.0


def elige_representante(anuncios: list) -> dict:
    return min(anuncios, key=_orden_representante)


class _UnionFind:
    def __init__(self):
        self.padre = {}

    def raiz(self, x):
        r = x
        while self.padre.setdefault(r, r) != r:
            r = self.padre[r]
        while self.padre[x] != r:
            self.padre[x], x = r, self.padre[x]
        return r

    def une(self, a, b):
        ra, rb = self.raiz(a), self.raiz(b)
        if ra != rb:
            if rb < ra:
                ra, rb = rb, ra
            self.padre[rb] = ra


def agrupa(anuncios: Iterable[dict]) -> dict:
    lista = list(anuncios)
    por_id = {str(a.get("id")): a for a in lista}

    por_clave: dict = {}
    for a in lista:
        for c in claves_de(a):
            por_clave.setdefault(c, []).append(str(a.get("id")))

    uf = _UnionFind()
    reglas: dict = {}
    for clave, ids in por_clave.items():
        if len(ids) < 2:
            continue
        if clave.startswith(("foto|", "fichero|")) and len(ids) > CAP_FOTO:
            continue
        if clave.startswith("titulo|") and len(ids) > CAP_TITULO:
            continue
        cabeza = ids[0]
        for otro in ids[1:]:
            uf.une(cabeza, otro)
        senal = clave.split("|", 1)[0]
        for i in ids:
            reglas.setdefault(i, set()).add("foto" if senal == "fichero" else senal)

    componentes: dict = {}
    for i in por_id:
        if i in uf.padre:
            componentes.setdefault(uf.raiz(i), []).append(i)

    grupos, sospechosos = [], []
    for ids in componentes.values():
        if len(ids) < 2:
            continue
        ids.sort()
        if len(ids) > CAP_COMPONENTE:
            sospechosos.append(ids)
            continue
        miembros = [por_id[i] for i in ids]
        precios = [m["precio"] for m in miembros if m.get("precio") is not None]
        if precios:
            bajo, alto = min(precios), max(precios)
            if bajo and bajo > 0 and alto > bajo * CAP_DISPERSION_PRECIO:
                sospechosos.append(ids)
                continue
        usadas = set()
        for i in ids:
            usadas |= reglas.get(i, set())
        grupos.append({
            "representante_id": str(elige_representante(miembros)["id"]),
            "listing_ids": ids,
            "portales": sorted({str(m.get("portal") or "") for m in miembros}),
            "n_anuncios": len(ids),
            "precio_min": min(precios) if precios else None,
            "precio_max": max(precios) if precios else None,
            "reglas": sorted(usadas),
        })

    grupos.sort(key=lambda g: g["representante_id"])
    return {"grupos": grupos, "sospechosos": sospechosos}


def cuentas(resultado: dict, total_filas: int) -> dict:
    grupos = resultado.get("grupos") or []
    agrupadas = sum(g["n_anuncios"] for g in grupos)
    return {
        "filas": total_filas,
        "grupos": len(grupos),
        "filas_agrupadas": agrupadas,
        "filas_ocultas": agrupadas - len(grupos),
        "inmuebles": total_filas - (agrupadas - len(grupos)),
        "sospechosos": len(resultado.get("sospechosos") or []),
    }
