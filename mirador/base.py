from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .models import Listing, compone_titulo


@dataclass
class Area:
    area_slug: str
    municipio: str
    provincia: Optional[str] = None
    codigo_ine: Optional[str] = None
    id: Optional[str] = None
    priority: int = 50
    meta: dict = field(default_factory=dict)

    def __str__(self) -> str:
        return self.area_slug


class PortalScraper(abc.ABC):


    portal: str = ""
    needs_browser: bool = False
    paginas_en_blanco = 1
    ambito_retirada: Optional[str] = None
    retira_pasadas: int = 1
    retira_total_fiable: bool = True

    has_antibot: bool = False
    max_pages: int = 30
    por_pagina: Optional[int] = None
    keep_hosts: tuple = ()
    delay_s: float = 2.0
    rate_limit: Optional[float] = None
    fetcher = None


    @abc.abstractmethod
    def search_url(self, area: Area, operacion: str, page: int) -> str:
        ...

    @abc.abstractmethod
    def parse_search_page(self, doc) -> list[str]:
        ...

    @abc.abstractmethod
    def parse_listing(self, doc) -> Optional[Listing]:
        ...


    def listing_id_from_url(self, url: str) -> Optional[str]:
        return None

    def accept_cookies(self, page) -> None:
        for sel in ("#didomi-notice-agree-button",
                    "button:has-text('Aceptar')",
                    "button:has-text('Aceptar y cerrar')",
                    "#onetrust-accept-btn-handler"):
            try:
                b = page.locator(sel).first
                if b.is_visible(timeout=2000):
                    b.click()
                    page.wait_for_timeout(400)
                    return
            except Exception:
                continue

    def is_blocked(self, doc) -> bool:
        h = (getattr(doc, "html", "") or "").lower()
        return ("captcha-delivery.com" in h or "datadome" in h
                or "just a moment" in h or "cf-challenge" in h
                or "access denied" in h)

    def parse_search_listings(self, doc) -> Optional[list]:
        return None

    def zona_vacia(self, doc) -> bool:
        return False

    def quedan_paginas(self) -> bool:
        return False


    @property
    def tope_resultados(self) -> Optional[int]:
        return self.max_pages * self.por_pagina if self.por_pagina else None

    def total_resultados(self, doc) -> Optional[int]:
        return None

    def ventanas(self, area: Area, operacion: str, fetcher) -> list[dict]:
        return [{}]

    @staticmethod
    def params_de_ventana(ventana: dict | None) -> dict:
        return {k: v for k, v in (ventana or {}).items() if not k.startswith("_")}

    def wrap_fetcher(self, fetcher):
        return fetcher

    def enrich(self, listing: Listing, area: Area) -> Listing:
        listing.municipio = listing.municipio or area.municipio
        listing.provincia = listing.provincia or area.provincia
        return self.pon_titulo(listing)

    @staticmethod
    def pon_titulo(listing: Listing) -> Listing:
        crudo = listing.raw if isinstance(listing.raw, dict) else {}
        if listing.titulo and not crudo.get("titulo_compuesto"):
            return listing
        titulo = compone_titulo(listing)
        if titulo:
            listing.titulo = titulo
            if isinstance(listing.raw, dict):
                listing.raw["titulo_compuesto"] = True
        return listing


    _registro: dict = {}

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if getattr(cls, "portal", ""):
            PortalScraper._registro[cls.portal] = cls

    @staticmethod
    def get(portal: str) -> "PortalScraper":
        if portal not in PortalScraper._registro:
            import importlib
            try:
                importlib.import_module("mirador.portales.%s" % portal)
            except ImportError:
                pass
        try:
            return PortalScraper._registro[portal]()
        except KeyError:
            raise SystemExit(
                "No hay scraper para %r. Crea mirador/portales/%s.py "
                "(copia _ejemplo.py) con una subclase de PortalScraper y portal=%r."
                % (portal, portal, portal))

    @staticmethod
    def disponibles() -> Iterable[str]:
        import importlib
        import pkgutil

        from . import portales
        for m in pkgutil.iter_modules(portales.__path__):
            if not m.name.startswith("_"):
                try:
                    importlib.import_module("mirador.portales." + m.name)
                except Exception:
                    pass
        return sorted(PortalScraper._registro)
