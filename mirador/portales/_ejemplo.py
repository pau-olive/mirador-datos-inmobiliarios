from __future__ import annotations

import json
import re
from typing import Optional

from ..base import Area, PortalScraper
from ..models import Listing


class EjemploScraper(PortalScraper):
    portal = ""

    needs_browser = False
    has_antibot = False
    max_pages = 30
    delay_s = 2.0
    keep_hosts = ()

    BASE = "https://www.ejemplo.com"


    def search_url(self, area: Area, operacion: str, page: int) -> str:
        seccion = "comprar" if operacion == "venta" else "alquiler"
        sufijo = "" if page <= 1 else "/pagina-%d" % page
        return "%s/%s/viviendas/%s%s" % (self.BASE, seccion, area.area_slug, sufijo)


    def parse_search_page(self, doc) -> list[str]:
        urls, vistas = [], set()
        for m in re.finditer(r'href="(/(?:comprar|alquiler)/[^"#?]+/\d+)"', doc.html):
            u = self.BASE + m.group(1)
            if u not in vistas:
                vistas.add(u)
                urls.append(u)
        return urls


    def parse_listing(self, doc) -> Optional[Listing]:
        datos = self._json_embebido(doc.html) or {}
        if not datos:
            return None

        return Listing(
            portal=self.portal,
            portal_listing_id=str(datos.get("id") or ""),
            url=doc.url,
            operacion="venta" if datos.get("transaction") == "sale" else "alquiler",
            tipo_inmueble=datos.get("propertyType"),
            titulo=datos.get("title"),
            descripcion=datos.get("description"),
            precio=datos.get("price"),
            superficie_construida=datos.get("surface"),
            superficie_util=datos.get("usableSurface"),
            habitaciones=datos.get("rooms"),
            banos=datos.get("bathrooms"),
            planta=datos.get("floor"),
            ascensor=datos.get("lift"),
            garaje=datos.get("parking"),
            terraza=datos.get("terrace"),
            piscina=datos.get("pool"),
            estado_conservacion=datos.get("conservation"),
            ano_construccion=datos.get("buildingYear"),
            certificado_energetico=(datos.get("energy") or {}).get("rating"),
            direccion=datos.get("address"),
            barrio=datos.get("neighborhood"),
            municipio=datos.get("municipality"),
            provincia=datos.get("province"),
            codigo_postal=datos.get("postalCode"),
            lat=(datos.get("coordinates") or {}).get("lat"),
            lon=(datos.get("coordinates") or {}).get("lon"),
            anunciante_tipo=(datos.get("advertiser") or {}).get("type"),
            anunciante_nombre=(datos.get("advertiser") or {}).get("name"),
            anunciante_telefono=(datos.get("advertiser") or {}).get("phone"),
            imagenes=[i.get("url") for i in (datos.get("images") or []) if i.get("url")],
            raw=datos,
            published_at=datos.get("publishedAt"),
        ).normalize()


    def listing_id_from_url(self, url: str) -> Optional[str]:
        m = re.search(r"/(\d{6,})/?$", url)
        return m.group(1) if m else None


    @staticmethod
    def _json_embebido(html: str) -> dict:
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        if not m:
            return {}
        try:
            return json.loads(m.group(1))
        except ValueError:
            return {}
