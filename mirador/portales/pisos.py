from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from typing import Iterable, Optional

from ..base import Area, PortalScraper
from ..models import Listing, a_entero, limpia_texto


ARTICULOS = ("la", "el", "los", "las", "l", "els", "les", "sa", "es", "a", "o", "ses")


def _base(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower().strip()


def a_slug(s: str) -> str:
    return re.sub(r"^_+|_+$", "", re.sub(r"[^a-z0-9]+", "_", s or ""))


def slug_of(raw: str) -> str:
    s = _base(raw).replace("(", " (")
    s = re.sub(r"\(.*?\)", "", s).strip()
    s = re.sub(r",\s*$", "", s)
    m = re.match(r"^(.*?),\s*(l'|[a-z]+)\.?$", s)
    if m and m.group(2).replace("'", "") in ARTICULOS:
        s = "%s %s" % (m.group(2), m.group(1))
    return a_slug(s)


def slugs_candidatos(raw: str) -> list[str]:
    s = _base(raw)
    sin_paren = re.sub(r"\(.*?\)", "", s).strip()
    m = re.search(r"\((.*?)\)", s)
    dentro = m.group(1) if m else ""
    sin_coma = sin_paren.split(",")[0].strip()
    fuera = re.sub(r"^(l'|el |la |los |las |els |les )", "", sin_coma)
    fuera = re.sub(r"^(l'|el |la |los |las |els |les )", "", fuera)
    cand = [slug_of(raw), a_slug(sin_coma), a_slug(fuera), a_slug(dentro), a_slug(sin_paren)]

    if dentro and dentro.replace("'", "").strip() in ARTICULOS:
        cand.append(a_slug("%s %s" % (dentro, sin_paren)))

    if "/" in s:
        for lado in s.split("/"):
            lado = lado.strip()
            if lado:
                cand.append(slug_of(lado))
                cand.append(a_slug(re.sub(r"^(l'|el |la |los |las |els |les )", "", lado)))
    cand += [a_slug(re.sub(r"\s+[dl]\s+", " ", " %s " % c.replace("_", " ")))
             for c in list(cand) if c]
    vistos, out = set(), []
    for c in cand:
        if c and c not in vistos:
            vistos.add(c)
            out.append(c)
    return out


_RE_CARD = re.compile(r'<div id="(?P<id>[\d.]+)" class="ad-preview[^"]*"(?P<attrs>[^>]*)>')
_RE_LDJSON = re.compile(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
_RE_RTB = re.compile(r'rtbHouseLayout\s*=\s*\{\s*"AdIds"\s*:\s*"([^"]*)"')
_RE_SEPARADOR = re.compile(r'class="grid__subtitle"')
_RE_TOTAL = re.compile(r"<span>\s*([\d.,]+)\s*resultados?\s*</span>", re.I)
_RE_URL_ANUNCIO = re.compile(r"/(comprar|alquilar)/([a-z0-9_]+)-([a-z0-9_]+)-(\d+)_(\d+)/")
_RE_PAGINA = re.compile(r"/(\d+)/?$")


class _GuardaListado:

    ESPERAS = (10, 30, 90)

    def __init__(self, fetcher, scraper: "PisosScraper"):
        self._f = fetcher
        self._s = scraper
        self.totales: dict = {}

    def _es_listado(self, url: str) -> bool:
        base = self._s.BASE
        return (url or "").startswith((base + "/venta/", base + "/alquiler/"))

    def _partes(self, url: str):
        u = (url or "").split("?", 1)[0]
        if not u.endswith("/"):
            u += "/"
        m = re.search(r"/(\d+)/$", u)
        if m:
            return u[:m.start() + 1], int(m.group(1))
        return u, 1

    def get(self, url, referer=None, **kw):
        doc = self._f.get(url, referer=referer, **kw) if referer is not None else self._f.get(url, **kw)
        if not self._es_listado(url):
            return doc
        base, pag = self._partes(url)
        tarjetas = self._mira(doc, base, pag)
        esperado = self.totales.get(base)
        if tarjetas or tarjetas is None or not esperado or pag > self._s.max_pages:
            return doc
        if (pag - 1) * self._s.POR_PAGINA >= esperado * 0.97 - self._s.POR_PAGINA:
            return doc
        for espera in self.ESPERAS:
            time.sleep(espera)
            doc = self._f.get(url, **kw)
            if self._mira(doc, base, pag):
                return doc
        from ..fetch import Documento
        return Documento(url=url, html=getattr(doc, "html", ""), ok=False,
                         status=getattr(doc, "status", 0),
                         error="pagina %d vacia y la busqueda declara %d" % (pag, esperado))

    def _mira(self, doc, base, pag):
        if not getattr(doc, "ok", False):
            return None
        t = self._s.total_resultados(doc)
        if t is not None and pag == 1:
            self.totales[base] = t
        return self._s.parse_search_cards(doc, incluir_vecinos=True)

    def close(self):
        getattr(self._f, "close", lambda: None)()

    def __getattr__(self, nombre):
        return getattr(self._f, nombre)


class PisosScraper(PortalScraper):

    portal = "pisos"
    needs_browser = False
    has_antibot = False
    max_pages = 100
    por_pagina = 30
    delay_s = 0.15
    keep_hosts = ("pisos.com", "imghs.net")

    BASE = "https://www.pisos.com"
    POR_PAGINA = 30
    TOPE_RESULTADOS = 3000

    FAMILIA = "pisos"

    TECHO_VENTA = 20_000_000
    TECHO_ALQUILER = 50_000

    detalle = True

    def __init__(self):
        self._slug_ok: dict[str, str] = {}
        self._tarjetas: dict[str, Listing] = {}
        self.detalle_ids: set = set()
        v = os.environ.get("PISOS_DETALLE", "").strip().lower()
        self.detalle = v not in ("0", "false", "no")


    def search_url(self, area: Area, operacion: str, page: int,
                   desde: int | None = None, hasta: int | None = None,
                   orden: str | None = None) -> str:
        seccion = "alquiler" if operacion == "alquiler" else "venta"
        slug = self.slug_para(area)
        partes = ["%s/%s/%s-%s" % (self.BASE, seccion, self.FAMILIA, slug)]
        if desde is not None:
            partes.append("desde-%d" % int(desde))
        if hasta is not None:
            partes.append("hasta-%d" % int(hasta))
        if orden in ("asc", "desc"):
            partes.append(orden)
        if page and page > 1:
            partes.append(str(int(page)))
        return "/".join(partes) + "/"

    def parse_search_listings(self, doc):
        if self.detalle:
            return None
        return self.parse_search_cards(doc)

    def parse_search_page(self, doc) -> list[str]:
        urls, vistas = [], set()
        for l in self.parse_search_cards(doc):
            self._tarjetas[l.portal_listing_id] = l
            if l.url and l.url not in vistas:
                vistas.add(l.url)
                urls.append(l.url)
        return urls

    def parse_listing(self, doc) -> Optional[Listing]:
        html = getattr(doc, "html", "") or ""
        if "data-ad-id" not in html:
            return None
        ident = self._primero(html, r'data-ad-id="([\d.]+)"')
        if not ident:
            return None

        url = getattr(doc, "url", None) or ""
        tipo_url, operacion = self._de_la_url(url)
        vtm = self._vtm_extra_vars(html)
        analytics = self._analytics(html)
        feats = self._features(html)
        cee, cee_extra = self._certificado(html)
        lat, lon = self._coords_ficha(html)
        geo_nombres = self._geografia(html)
        extras = [e for e in (vtm.get("caracteristicasInmueble") or "").split(",") if e]

        titulo = self._primero(html, r"<h1[^>]*>(.*?)</h1>", flags=re.S)
        subtitulo = self._primero(html, r"<h1[^>]*>.*?</h1>\s*<p[^>]*>(.*?)</p>", flags=re.S)
        descripcion = self._descripcion(html)

        precio = (self._primero(html, r'class="price__value[^"]*"[^>]*>(.*?)</div>', flags=re.S)
                  or self._primero(html, r'data-ad-price="(\d+)"'))

        raw = {
            "fuente": "ficha",
            "features": feats,
            "extras": extras,
            "vtm": vtm,
            "analytics": analytics,
            "energia": cee_extra,
            "referencia": feats.get("reference"),
            "superficie_solar": a_entero(feats.get("superficiesolar")),
            "antiguedad": feats.get("antiguedad"),
            "orientacion": feats.get("orientacion"),
            "calefaccion": feats.get("calefaccion"),
            "subtitulo": limpia_texto(self._texto(subtitulo)),
        }

        l = Listing(
            portal=self.portal,
            portal_listing_id=ident,
            url=url or None,
            operacion=operacion or "",
            tipo_inmueble=tipo_url,
            titulo=self._texto(titulo),
            descripcion=descripcion,
            precio=precio,
            superficie_construida=feats.get("superficiecontruida"),
            superficie_util=feats.get("superficieutil"),
            habitaciones=feats.get("numhabitaciones") or vtm.get("nHabitaciones"),
            banos=feats.get("numbanos") or vtm.get("nBanios"),
            planta=feats.get("planta"),
            ascensor=self._extra(extras, feats, "ascensor"),
            garaje=self._extra(extras, feats, "garaje"),
            terraza=self._extra(extras, feats, "terraza"),
            piscina=self._extra(extras, feats, "piscina"),
            estado_conservacion=feats.get("estadoconservacion"),
            ano_construccion=None,
            certificado_energetico=cee,
            municipio=geo_nombres.get("municipio"),
            provincia=geo_nombres.get("provincia"),
            barrio=geo_nombres.get("barrio") or geo_nombres.get("zona"),
            lat=lat, lon=lon,
            anunciante_tipo=analytics.get("anunciante_tipo"),
            anunciante_nombre=self._anunciante_nombre(html),
            anunciante_telefono=vtm.get("telefono") or self._primero(html, r'data-number="(\d[\d ]+)"'),
            imagenes=self._fotos(html),
            published_at=self._fecha(vtm.get("fechaPrimeraPublicacion")),
            raw=raw,
        )
        if analytics.get("codigo_ine"):
            l.raw["codigo_ine"] = analytics["codigo_ine"]
        if analytics.get("codigo_provincia"):
            l.raw["codigo_provincia"] = analytics["codigo_provincia"]
        if vtm.get("fechaModificacion"):
            l.raw["fecha_modificacion"] = self._fecha(vtm["fechaModificacion"])

        return self._fusiona(l, self._tarjetas.get(ident)).normalize()


    def listing_id_from_url(self, url: str) -> Optional[str]:
        m = _RE_URL_ANUNCIO.search(url or "")
        return "%s.%s" % (m.group(4), m.group(5)) if m else None

    def is_blocked(self, doc) -> bool:
        return super().is_blocked(doc)

    def enrich(self, listing: Listing, area: Area) -> Listing:
        listing = super().enrich(listing, area)
        if area.codigo_ine and not listing.raw.get("codigo_ine"):
            listing.raw["codigo_ine"] = area.codigo_ine

        ident = listing.portal_listing_id
        if (ident in self.detalle_ids and listing.raw.get("fuente") == "listado"
                and listing.url and self.fetcher is not None):
            self.detalle_ids.discard(ident)
            self._tarjetas[ident] = listing
            doc = self.fetcher.get(listing.url)
            if doc.ok and not self.is_blocked(doc):
                completo = self.parse_listing(doc)
                if completo is not None:
                    return super().enrich(completo, area)
        return listing


    def wrap_fetcher(self, fetcher):
        if isinstance(fetcher, _GuardaListado):
            return fetcher
        return _GuardaListado(fetcher, self)

    def parse_search_cards(self, doc, incluir_vecinos: bool = False) -> list[Listing]:
        html = getattr(doc, "html", "") or ""
        organicos = self._ids_organicos(html)
        out = []
        for inicio, fin, ident, attrs in self._trozos_de_tarjeta(html):
            if not incluir_vecinos and organicos is not None and ident not in organicos:
                continue
            l = self._tarjeta_a_listing(ident, attrs, html[inicio:fin])
            if l is not None:
                out.append(l)
        return out

    def total_resultados(self, doc) -> Optional[int]:
        m = _RE_TOTAL.search(getattr(doc, "html", "") or "")
        return a_entero(m.group(1)) if m else None

    def _tope_de_paginacion(self, doc, pagina: int) -> bool:
        if pagina <= 1:
            return False
        final = getattr(doc, "url", "") or ""
        m = _RE_PAGINA.search(final.rstrip("/") + "/")
        return not m or int(m.group(1)) != pagina


    def candidatos_para(self, area: Area) -> list[str]:
        cands, vistos = [], set()
        for c in [a_slug(_base(area.area_slug or ""))] + \
                 slugs_candidatos(area.municipio or area.area_slug or ""):
            if c and c not in vistos:
                vistos.add(c)
                cands.append(c)
        return cands

    def slug_para(self, area: Area) -> str:
        clave = area.municipio or area.area_slug
        if clave in self._slug_ok:
            return self._slug_ok[clave]
        cands = self.candidatos_para(area)
        return cands[0] if cands else ""

    def resuelve_slug(self, fetcher, area: Area, operacion: str):
        clave = area.municipio or area.area_slug
        seccion = "alquiler" if operacion == "alquiler" else "venta"
        gastadas = 0
        cands = ([self._slug_ok[clave]] if clave in self._slug_ok
                 else self.candidatos_para(area))
        for cand in cands:
            url = "%s/%s/%s-%s/" % (self.BASE, seccion, self.FAMILIA, cand)
            doc = fetcher.get(url)
            gastadas += 1
            if doc.ok and self.parse_search_cards(doc):
                self._slug_ok[clave] = cand
                return cand, gastadas, doc
        return None, gastadas, None

    def ventanas(self, area: Area, operacion: str, fetcher,
                 total: int | None = None, profundidad: int = 14) -> list[dict]:
        if total is None:
            slug, _gastadas, doc = self.resuelve_slug(fetcher, area, operacion)
            if doc is None:
                doc = fetcher.get(self.search_url(area, operacion, 1))
            total = self.total_resultados(doc)
            if total is None:
                return [{}]
        if total <= self.TOPE_RESULTADOS:
            return [{"desde": None, "hasta": None, "orden": None,
                     "_total": total, "_total_zona": total}]

        techo = self.TECHO_ALQUILER if operacion == "alquiler" else self.TECHO_VENTA
        out: list[dict] = []

        def parte(desde: int, hasta: Optional[int], n: Optional[int], nivel: int):
            if n is None:
                doc = fetcher.get(self.search_url(area, operacion, 1,
                                                  desde=desde, hasta=hasta))
                n = self.total_resultados(doc) or 0
            if n == 0:
                return
            if n <= self.TOPE_RESULTADOS:
                out.append({"desde": desde, "hasta": hasta, "orden": None, "_total": n})
                return
            if nivel >= profundidad or (hasta is not None and hasta - desde <= 1000):
                out.append({"desde": desde, "hasta": hasta, "orden": "asc",
                            "_total": n, "_no_cabe": n > 2 * self.TOPE_RESULTADOS})
                out.append({"desde": desde, "hasta": hasta, "orden": "desc", "_total": n})
                return
            medio = desde + (hasta - desde) // 2 if hasta is not None else max(techo, desde * 2)
            parte(desde, medio, None, nivel + 1)
            parte(medio, hasta, None, nivel + 1)

        parte(0, None, total, 0)
        if out:
            out[0]["_total_zona"] = total
        return out

    def sweep_area(self, fetcher, area: Area, operacion: str, *,
                   detalle: bool = False, detalle_ids: Optional[Iterable[str]] = None,
                   limite: Optional[int] = None, max_paginas: Optional[int] = None,
                   delay: Optional[float] = None, log=None) -> tuple[list[Listing], dict]:
        delay = self.delay_s if delay is None else delay
        tope_pag = min(max_paginas or self.max_pages, self.max_pages)
        pedir_detalle = set(detalle_ids or ())
        info = {"paginas": 0, "peticiones": 0, "ventanas": 0, "fichas": 0,
                "anuncios": 0, "fallos": 0, "bloqueado": False, "tope": False,
                "slug": None, "total_portal": None}
        decir = log or (lambda *a: None)

        slug, gastadas, doc1 = self.resuelve_slug(fetcher, area, operacion)
        info["peticiones"] += gastadas
        if not slug or doc1 is None:
            info["error"] = "ninguna variante del slug existe en pisos.com: %s" % (
                ", ".join(self.candidatos_para(area)))
            return [], info
        info["slug"] = slug

        if not doc1.ok:
            info["error"] = "listado p1: %s" % doc1.error
            return [], info
        if self.is_blocked(doc1):
            info["bloqueado"] = True
            info["error"] = "bloqueado en el listado"
            return [], info
        total = self.total_resultados(doc1)
        info["total_portal"] = total

        vent = self.ventanas(area, operacion, fetcher, total or 0)
        info["ventanas"] = len(vent)
        if len(vent) > 1:
            info["tope"] = True
            info["peticiones"] += len(vent)
            decir("  tope de 3.000 superado (%s): %d ventanas" % (total, len(vent)))

        porid: dict[str, Listing] = {}
        for v in vent:
            vistos_ventana: set = set()
            for pagina in range(1, tope_pag + 1):
                url = self.search_url(area, operacion, pagina,
                                      desde=v["desde"], hasta=v["hasta"], orden=v["orden"])
                doc = (doc1 if (pagina == 1 and len(vent) == 1)
                       else fetcher.get(url))
                if doc is not doc1:
                    info["peticiones"] += 1
                    time.sleep(delay)
                info["paginas"] += 1
                if not doc.ok:
                    info["fallos"] += 1
                    break
                if self._tope_de_paginacion(doc, pagina):
                    info["tope"] = True
                    break
                try:
                    tarjetas = self.parse_search_cards(doc)
                except Exception as e:
                    info["fallos"] += 1
                    info["error"] = "parse_search_cards p%d: %s" % (pagina, e)
                    break
                nuevas = [t for t in tarjetas if t.portal_listing_id not in vistos_ventana]
                for t in tarjetas:
                    self._tarjetas[t.portal_listing_id] = t
                    vistos_ventana.add(t.portal_listing_id)
                if not nuevas:
                    break
                for t in nuevas:
                    porid.setdefault(t.portal_listing_id, t)
                    if limite is not None and len(porid) >= limite:
                        break
                if limite is not None and len(porid) >= limite:
                    break
            if limite is not None and len(porid) >= limite:
                break

        objetivo = list(porid) if detalle else [i for i in porid if i in pedir_detalle]
        for ident in objetivo:
            t = porid[ident]
            if not t.url:
                continue
            time.sleep(delay)
            d = fetcher.get(t.url)
            info["peticiones"] += 1
            info["fichas"] += 1
            if not d.ok:
                info["fallos"] += 1
                continue
            try:
                completo = self.parse_listing(d)
            except Exception as e:
                info["fallos"] += 1
                decir("  ! ficha %s: %s" % (t.url, e))
                continue
            if completo is None:
                info["fallos"] += 1
                continue
            porid[ident] = completo

        listings = [self.enrich(l, area).normalize() for l in porid.values()]
        info["anuncios"] = len(listings)
        return listings, info


    @staticmethod
    def _ids_organicos(html: str) -> Optional[set]:
        m = _RE_RTB.search(html)
        if m:
            ids = {x.strip() for x in m.group(1).split(",") if x.strip()}
            if ids:
                return ids
        sep = _RE_SEPARADOR.search(html)
        if not sep:
            return None
        return {c.group("id") for c in _RE_CARD.finditer(html) if c.start() < sep.start()}

    @staticmethod
    def _trozos_de_tarjeta(html: str):
        marcas = list(_RE_CARD.finditer(html))
        for i, m in enumerate(marcas):
            fin = marcas[i + 1].start() if i + 1 < len(marcas) else len(html)
            yield m.end(), fin, m.group("id"), m.group("attrs")

    def _tarjeta_a_listing(self, ident: str, attrs: str, trozo: str) -> Optional[Listing]:
        href = self._primero(attrs, r'data-lnk-href="([^"]+)"')
        if not href:
            href = self._primero(trozo, r'href="(/(?:comprar|alquilar)/[^"]+)"')
        if not href:
            return None
        url = self.BASE + href if href.startswith("/") else href
        tipo, operacion = self._de_la_url(url)

        ld = self._ldjson_de(trozo)
        geo = (ld.get("geo") or {}) if isinstance(ld, dict) else {}
        addr = (ld.get("address") or {}) if isinstance(ld, dict) else {}

        chars = re.findall(r'class="ad-preview__char[^"]*">(.*?)</p>', trozo, re.S)
        habs = banos = m2 = None
        for c in chars:
            c = self._texto(c) or ""
            if re.search(r"\bhabs?\.?\b", c, re.I):
                habs = a_entero(c)
            elif re.search(r"\bba[nñ]os?\b", c, re.I):
                banos = a_entero(c)
            elif "m" in c and re.search(r"\d", c):
                m2 = a_entero(c)

        ga = self._analytics(trozo)
        tel = self._primero(trozo, r'data-number="([\d ]+)"')
        agencia = self._primero(trozo, r'data-lnk-href="/(?:inmobiliaria|microsite)-([^"/]+)/"')
        recorte = self._texto(self._primero(
            trozo, r'class="ad-preview__description">(.*?)</p>', flags=re.S))

        raw = {
            "fuente": "listado",
            "agencia_slug": agencia,
            "fotos_total": a_entero(self._primero(trozo, r"data-counter=(\d+)")),
            "descripcion_recorte": recorte,
            "subtitulo": self._texto(self._primero(
                trozo, r'class="p-sm ad-preview__subtitle">(.*?)</p>', flags=re.S)),
        }
        for k in ("codigo_ine", "codigo_provincia", "codigo_agencia"):
            if ga.get(k):
                raw[k] = ga[k]

        imagen = ld.get("image") if isinstance(ld, dict) else None

        return Listing(
            portal=self.portal,
            portal_listing_id=ident,
            url=url,
            operacion=operacion or "",
            tipo_inmueble=tipo,
            titulo=self._texto(self._primero(
                trozo, r'class="ad-preview__title">(.*?)</a>', flags=re.S)) or ld.get("name"),
            descripcion=None,
            precio=self._texto(self._primero(
                trozo, r'class="ad-preview__price">(.*?)</span>', flags=re.S))
                or self._primero(trozo, r'data-ad-price="(\d+)"'),
            superficie_construida=m2,
            habitaciones=habs,
            banos=banos,
            municipio=addr.get("addressLocality"),
            provincia=addr.get("addressRegion"),
            lat=self._coord(geo.get("latitude")),
            lon=self._coord(geo.get("longitude")),
            anunciante_tipo=ga.get("anunciante_tipo"),
            anunciante_telefono=tel,
            imagenes=[imagen] if imagen else [],
            raw=raw,
        ).normalize()

    @staticmethod
    def _ldjson_de(trozo: str) -> dict:
        for m in _RE_LDJSON.finditer(trozo):
            try:
                d = json.loads(m.group(1))
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("@type") == "SingleFamilyResidence":
                return PisosScraper._desescapa(d)
        return {}

    @staticmethod
    def _desescapa(v):
        if isinstance(v, dict):
            return {k: PisosScraper._desescapa(x) for k, x in v.items()}
        if isinstance(v, list):
            return [PisosScraper._desescapa(x) for x in v]
        if isinstance(v, str):
            return PisosScraper._entidades(v)
        return v


    @staticmethod
    def _vtm_extra_vars(html: str) -> dict:
        m = re.search(r"vtmExtraVars\"?[^>]*data-var='(\{.*?\})'", html, re.S)
        if not m:
            return {}
        try:
            d = json.loads(m.group(1))
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    @staticmethod
    def _analytics(html: str) -> dict:
        m = re.search(r'data-(?:analytics|ga-ecom)="([^"]+)"', html)
        if not m:
            return {}
        campos = m.group(1).split(",")
        out: dict = {"crudo": m.group(1)}
        for c in campos:
            if "profesional" in c or "particular" in c:
                out["anunciante_tipo"] = "profesional" if "profesional" in c else "particular"
            if re.match(r"^P\d+(/|$)", c.strip()):
                trozos = c.strip().split("/")
                for t in trozos:
                    if t.startswith("P") and t[1:].isdigit():
                        out["codigo_provincia"] = t[1:].zfill(2)
                    elif t.startswith("M") and t[1:].isdigit():
                        out["codigo_ine"] = t[1:].zfill(5)
                    elif t and t[0] in ("G", "L") and t[1:].isdigit():
                        out["codigo_agencia"] = t
        return out

    @staticmethod
    def _features(html: str) -> dict:
        out = {}
        for m in re.finditer(
                r'features__icon icon-([a-z0-9]+)"[^>]*></span>\s*<div>(.*?)</div>',
                html, re.S):
            clave = m.group(1)
            val = PisosScraper._texto(PisosScraper._primero(
                m.group(2), r'class="features__value">(.*?)</span>', flags=re.S))
            if val is not None:
                out[clave] = val
            elif clave not in out:
                out[clave] = True
        return out

    @staticmethod
    def _extra(extras: list, feats: dict, nombre: str):
        if any(e == nombre or e.startswith(nombre + "-") or e.endswith("-" + nombre)
               for e in extras):
            return True
        if nombre in feats:
            v = feats[nombre]
            return True if v is True else (None if v is None else v)
        return None

    @staticmethod
    def _certificado(html: str) -> tuple[Optional[str], dict]:
        m = re.search(r'class="details__block energy-certificate">(.*?)</div>\s*</div>',
                      html, re.S)
        bloque = m.group(1) if m else (
            html[html.find("energy-certificate"):html.find("energy-certificate") + 2500]
            if "energy-certificate" in html else "")
        if not bloque:
            return None, {}
        extra: dict = {}
        clasif = PisosScraper._texto(PisosScraper._primero(
            bloque, r"Clasificaci[oó]n:\s*(.*?)</p>", flags=re.S))
        if clasif:
            extra["clasificacion"] = clasif
        letras = re.findall(r"energy-certificate__tag--([a-g])", bloque)
        cons = PisosScraper._primero(bloque, r"Consumo:\s*<span>(.*?)</span>", flags=re.S)
        emis = PisosScraper._primero(bloque, r"Emisiones:\s*<span>(.*?)</span>", flags=re.S)
        if cons:
            extra["consumo"] = PisosScraper._texto(cons)
        if emis:
            extra["emisiones"] = PisosScraper._texto(emis)
        if letras:
            return letras[0].upper(), extra
        if clasif and clasif.lower() not in ("disponible",):
            return clasif, extra
        return None, extra

    @staticmethod
    def _geografia(html: str) -> dict:
        out = {}
        for m in re.finditer(
                r"data-ga-geoLevelName='([a-z]+)'.*?<span property=\"name\">(.*?)</span>",
                html, re.S):
            nivel = m.group(1).lower()
            valor = PisosScraper._texto(m.group(2))
            if valor and nivel not in out:
                out[nivel] = valor
        return out

    @staticmethod
    def _coords_ficha(html: str) -> tuple[Optional[float], Optional[float]]:
        m = re.search(r"latitude=([\d.,\-]+)&(?:amp;)?longitude=([\d.,\-]+)", html)
        if not m:
            return None, None
        return PisosScraper._coord(m.group(1)), PisosScraper._coord(m.group(2))

    @staticmethod
    def _coord(v) -> Optional[float]:
        if v is None or isinstance(v, (int, float)):
            return float(v) if isinstance(v, (int, float)) else None
        s = str(v).strip().replace(",", ".")
        if s.count(".") > 1:
            return None
        try:
            return float(s)
        except ValueError:
            return None

    @staticmethod
    def _descripcion(html: str) -> Optional[str]:
        m = re.search(r'class="description__content"[^>]*>(.*?)</div>', html, re.S)
        if not m:
            return None
        t = re.sub(r"<br\s*/?>", "\n", m.group(1))
        t = re.sub(r"<[^>]+>", "", t)
        t = PisosScraper._entidades(t)
        lineas = [x.strip() for x in t.split("\n")]
        return "\n".join(x for x in lineas if x) or None

    @staticmethod
    def _anunciante_nombre(html: str) -> Optional[str]:
        for pat in (r"Chatea con <span>(.*?)</span>",
                    r'class="owner-large-landlord[^"]*"[^>]*>(.*?)</',
                    r'class="professional__name"[^>]*>(.*?)<'):
            v = PisosScraper._texto(PisosScraper._primero(html, pat, flags=re.S))
            if v:
                return v
        return None

    @staticmethod
    def _fotos(html: str) -> list:
        vistas, out = set(), []
        for m in re.finditer(r"https://fotos\.imghs\.net/(?:fch|fchm|apps|appswm|mm|m)-wp/[^\"' )]+", html):
            u = m.group(0)
            clave = re.sub(r"/(?:fch|fchm|apps|appswm|mm|m)-wp/", "/", u)
            if clave in vistas:
                continue
            vistas.add(clave)
            out.append(u)
        return out

    @staticmethod
    def _fecha(v) -> Optional[str]:
        m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$", str(v or ""))
        return "%s-%02d-%02d" % (m.group(3), int(m.group(2)), int(m.group(1))) if m else None


    @staticmethod
    def _fusiona(ficha: Listing, tarjeta: Optional[Listing]) -> Listing:
        if tarjeta is None:
            return ficha
        for campo in ("url", "titulo", "precio", "superficie_construida", "habitaciones",
                      "banos", "tipo_inmueble", "municipio", "provincia", "lat", "lon",
                      "anunciante_tipo", "anunciante_telefono", "operacion"):
            if getattr(ficha, campo, None) in (None, "", 0):
                setattr(ficha, campo, getattr(tarjeta, campo, None))
        if not ficha.imagenes:
            ficha.imagenes = list(tarjeta.imagenes or [])
        for k, v in (tarjeta.raw or {}).items():
            ficha.raw.setdefault("listado_" + k if k == "fuente" else k, v)
        return ficha


    @staticmethod
    def _primero(texto: str, patron: str, flags=0) -> Optional[str]:
        m = re.search(patron, texto or "", flags)
        return m.group(1) if m else None

    @staticmethod
    def _entidades(s: str) -> str:
        import html as _h
        return _h.unescape(s)

    @staticmethod
    def _texto(s) -> Optional[str]:
        if s is None:
            return None
        t = re.sub(r"<[^>]+>", " ", str(s))
        return limpia_texto(PisosScraper._entidades(t))


    @staticmethod
    def _de_la_url(url: str) -> tuple[Optional[str], Optional[str]]:
        m = _RE_URL_ANUNCIO.search(url or "")
        if not m:
            return None, None
        return m.group(2), ("venta" if m.group(1) == "comprar" else "alquiler")
