from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


_ESPACIOS = re.compile(r"[\s ​]+")
_NUM = re.compile(r"-?\d[\d., \s]*")


def limpia_texto(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = _ESPACIOS.sub(" ", str(v)).strip()
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return s or None


def a_numero(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = _NUM.search(str(v))
    if not m:
        return None
    s = _ESPACIOS.sub("", m.group(0))
    neg = s.startswith("-")
    s = s.lstrip("-")
    ult = max(s.rfind("."), s.rfind(","))
    if ult == -1:
        ent, dec = s, ""
    else:
        cola = s[ult + 1:]
        if len(cola) in (1, 2) and cola.isdigit():
            ent, dec = s[:ult], cola
        else:
            ent, dec = s, ""
    ent = re.sub(r"[.,]", "", ent)
    if not ent.isdigit():
        return None
    n = float(ent + ("." + dec if dec else ""))
    return -n if neg else n


def a_entero(v: Any) -> Optional[int]:
    n = a_numero(v)
    return None if n is None else int(round(n))


def a_bool(v: Any) -> Optional[bool]:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("1", "true", "si", "sí", "yes", "y", "s", "con"):
        return True
    if s in ("0", "false", "no", "n", "sin"):
        return False
    return None


_FECHA_CERO = re.compile(r"^0{2,4}[-/]0{1,2}[-/]0{1,2}")

_FORMATOS_FECHA = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S",
                   "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d")


def a_fecha(v: Any) -> Optional[str]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).isoformat()
    s = limpia_texto(v)
    if not s or _FECHA_CERO.match(s):
        return None
    tal_cual = True
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        tal_cual = False
        d = None
        for f in _FORMATOS_FECHA:
            try:
                d = datetime.strptime(s, f)
                break
            except ValueError:
                continue
        if d is None:
            return None
    if not (1900 <= d.year <= 2100):
        return None
    return s if tal_cual else d.isoformat()


def slugify(nombre: str) -> str:
    s = unicodedata.normalize("NFD", nombre or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.lower().replace("ñ", "n").replace("ç", "c")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def _normaliza_municipio(v: Optional[str]) -> str:
    s = limpia_texto(v) or ""
    s = re.sub(r"\s*\(([lLeE][lLaAsS]?|[dD]e[lL]?)\)\s*$", "", s)
    s = re.sub(r",\s*(el|la|los|las|l|els|les|a|o|os|as)\s*$", "", s, flags=re.I)
    s = slugify(s)
    s = re.sub(r"^(el|la|los|las|l|els|les|a|o|os|as)-", "", s)
    return s


TIPO_ETIQUETA = {
    "piso": "Piso", "atico": "Ático", "duplex": "Dúplex", "estudio": "Estudio",
    "casa": "Casa", "chalet": "Chalet", "local": "Local", "nave": "Nave",
    "oficina": "Oficina", "garaje": "Plaza de garaje", "trastero": "Trastero",
    "terreno": "Terreno", "edificio": "Edificio",
}

SIN_UBICACION = "sin ubicación publicada"


def _ya_dicho(trozos: list, txt: str) -> bool:
    clave = slugify(txt)
    if not clave:
        return True
    return "-%s-" % clave in "-%s-" % slugify(", ".join(trozos))


def compone_titulo(l) -> Optional[str]:
    t = slugify(getattr(l, "tipo_inmueble", None) or "")
    tipo = TIPO_ETIQUETA.get(t) or (t.replace("-", " ").capitalize() if t else None)

    habs = getattr(l, "habitaciones", None)
    sup = getattr(l, "superficie_construida", None)
    detalle = ""
    if isinstance(habs, int) and habs >= 1:
        detalle = " de %d %s" % (habs, "habitación" if habs == 1 else "habitaciones")
    elif isinstance(sup, int) and sup >= 1:
        detalle = " de %d m²" % sup

    sitio: list = []
    for campo in (("direccion", "barrio"), ("municipio",)):
        for nombre in campo:
            v = limpia_texto(getattr(l, nombre, None))
            if v and not _ya_dicho(sitio, v):
                sitio.append(v)
                break

    base = tipo or ("Inmueble" if (sitio or detalle) else None)
    if base is None:
        return None
    if sitio:
        return "%s%s en %s" % (base, detalle, ", ".join(sitio))
    if detalle:
        return "%s%s" % (base, detalle)
    return "%s %s" % (base, SIN_UBICACION)


PORTALES = (
    "idealista", "fotocasa", "pisos", "habitaclia", "milanuncios", "yaencontre",
    "demo",
)


@dataclass
class Listing:

    portal: str = ""
    portal_listing_id: str = ""
    url: Optional[str] = None

    operacion: str = ""
    tipo_inmueble: Optional[str] = None
    titulo: Optional[str] = None
    descripcion: Optional[str] = None

    precio: Optional[float] = None
    precio_m2: Optional[float] = None
    superficie_construida: Optional[int] = None
    superficie_util: Optional[int] = None
    habitaciones: Optional[int] = None
    banos: Optional[int] = None
    planta: Optional[str] = None
    ascensor: Optional[bool] = None
    garaje: Optional[bool] = None
    terraza: Optional[bool] = None
    piscina: Optional[bool] = None
    estado_conservacion: Optional[str] = None
    ano_construccion: Optional[int] = None
    certificado_energetico: Optional[str] = None

    direccion: Optional[str] = None
    barrio: Optional[str] = None
    municipio: Optional[str] = None
    provincia: Optional[str] = None
    codigo_postal: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None

    anunciante_tipo: Optional[str] = None
    anunciante_nombre: Optional[str] = None
    anunciante_telefono: Optional[str] = None

    imagenes: list = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    published_at: Optional[str] = None
    dedupe_key: Optional[str] = None


    _TIPOS = {
        "piso": "piso", "apartamento": "piso", "flat": "piso", "atico": "atico",
        "ático": "atico", "duplex": "duplex", "dúplex": "duplex", "estudio": "estudio",
        "loft": "estudio", "casa": "casa", "chalet": "chalet", "chalé": "chalet",
        "villa": "chalet", "adosado": "casa", "pareado": "casa", "unifamiliar": "casa",
        "casa-chalet": "casa", "local": "local", "nave": "nave", "industrial": "nave",
        "oficina": "oficina", "garaje": "garaje", "parking": "garaje", "plaza-de-garaje": "garaje",
        "trastero": "trastero", "terreno": "terreno", "solar": "terreno", "finca": "terreno",
        "edificio": "edificio",
    }
    _ANUNCIANTES = {
        "particular": "particular", "privado": "particular", "private": "particular",
        "profesional": "agencia", "agencia": "agencia", "inmobiliaria": "agencia",
        "agency": "agencia", "promotora": "agencia",
        "banco": "banco", "bank": "banco", "entidad": "banco",
    }
    _CEE = re.compile(r"^[A-G]$")

    def normalize(self) -> "Listing":
        self.portal = (limpia_texto(self.portal) or "").lower()
        self.portal_listing_id = limpia_texto(self.portal_listing_id) or ""
        self.operacion = (limpia_texto(self.operacion) or "").lower()
        if self.operacion in ("sale", "venta", "comprar", "compra"):
            self.operacion = "venta"
        elif self.operacion in ("rent", "alquiler", "alquilar", "renta"):
            self.operacion = "alquiler"

        for campo in ("url", "titulo", "descripcion", "planta", "estado_conservacion",
                      "direccion", "barrio", "municipio", "provincia", "anunciante_nombre"):
            setattr(self, campo, limpia_texto(getattr(self, campo)))

        t = slugify(self.tipo_inmueble or "")
        if t:
            self.tipo_inmueble = self._TIPOS.get(t) or next(
                (v for k, v in self._TIPOS.items() if k in t), t)

        a = slugify(self.anunciante_tipo or "")
        self.anunciante_tipo = self._ANUNCIANTES.get(a) or next(
            (v for k, v in self._ANUNCIANTES.items() if a and k in a), None)

        if self.anunciante_telefono:
            tel = re.sub(r"\D", "", str(self.anunciante_telefono))
            tel = tel[2:] if tel.startswith("34") and len(tel) == 11 else tel
            self.anunciante_telefono = tel if len(tel) == 9 else None

        if self.codigo_postal:
            cp = re.sub(r"\D", "", str(self.codigo_postal)).zfill(5)[:5]
            self.codigo_postal = cp if cp.isdigit() and 1 <= int(cp[:2]) <= 52 else None

        self.precio = a_numero(self.precio)
        self.superficie_construida = a_entero(self.superficie_construida)
        self.superficie_util = a_entero(self.superficie_util)
        self.habitaciones = a_entero(self.habitaciones)
        self.banos = a_entero(self.banos)
        self.ano_construccion = a_entero(self.ano_construccion)
        if self.ano_construccion is not None and not (1700 <= self.ano_construccion <= 2100):
            self.ano_construccion = None
        for c in ("superficie_construida", "superficie_util"):
            v = getattr(self, c)
            if v is not None and not (1 <= v <= 100000):
                setattr(self, c, None)
        for c in ("habitaciones", "banos"):
            v = getattr(self, c)
            if v is not None and not (0 <= v <= 60):
                setattr(self, c, None)
        if self.precio is not None and self.precio <= 0:
            self.precio = None

        self.precio_m2 = a_numero(self.precio_m2)
        if self.precio_m2 is None and self.precio and self.superficie_construida:
            self.precio_m2 = round(self.precio / self.superficie_construida, 2)

        for c in ("ascensor", "garaje", "terraza", "piscina"):
            setattr(self, c, a_bool(getattr(self, c)))

        if self.certificado_energetico:
            cee = (limpia_texto(self.certificado_energetico) or "").strip()
            self.certificado_energetico = cee.upper() if self._CEE.match(cee.upper()) else cee.lower() or None

        self.lat = a_numero(self.lat)
        self.lon = a_numero(self.lon)
        if self.lat is None or self.lon is None or not (27.0 <= self.lat <= 44.5) or not (-19.0 <= self.lon <= 5.0):
            self.lat = self.lon = None

        vistas, imgs = set(), []
        for u in (self.imagenes or []):
            u = limpia_texto(u)
            if not u:
                continue
            if u.startswith("//"):
                u = "https:" + u
            if u not in vistas:
                vistas.add(u)
                imgs.append(u)
        self.imagenes = imgs

        self.published_at = a_fecha(self.published_at)

        if not isinstance(self.raw, dict):
            self.raw = {"raw": self.raw}

        self.dedupe_key = self.compute_dedupe_key()
        return self


    def compute_dedupe_key(self) -> Optional[str]:
        mun = _normaliza_municipio(self.municipio)
        if not mun or not self.superficie_construida:
            return None
        precio = ""
        if self.precio:
            orden = len(str(int(self.precio)))
            paso = float(10 ** max(2, orden - 2))
            precio = str(int(round(self.precio / paso) * paso))
        coords = ""
        if self.lat is not None and self.lon is not None:
            coords = "%.3f,%.3f" % (round(self.lat, 3), round(self.lon, 3))
        partes = [mun, str(self.superficie_construida),
                  str(self.habitaciones if self.habitaciones is not None else ""),
                  precio, coords, self.operacion or ""]
        return hashlib.sha1("|".join(partes).encode("utf-8")).hexdigest()[:24]


    PRECIO_MINIMO = 5000
    PRECIO_M2_MAXIMO = 20000

    def precio_imposible(self) -> bool:
        if self.precio is None:
            return False
        if self.precio < self.PRECIO_MINIMO:
            return True
        m2 = self.superficie_construida
        return bool(m2 and m2 > 0 and self.precio / m2 > self.PRECIO_M2_MAXIMO)

    def to_row(self) -> dict:
        d = asdict(self)
        d["imagenes"] = d.get("imagenes") or []
        d["raw"] = d.get("raw") or {}
        d["precio_sospechoso"] = self.precio_imposible()
        return d

    def is_valid(self) -> tuple[bool, str]:
        if self.portal not in PORTALES:
            return False, "portal desconocido: %r" % self.portal
        if not self.portal_listing_id:
            return False, "sin portal_listing_id"
        if self.operacion not in ("venta", "alquiler"):
            return False, "operacion invalida: %r" % self.operacion
        if not self.precio:
            return False, "sin precio"
        return True, ""
