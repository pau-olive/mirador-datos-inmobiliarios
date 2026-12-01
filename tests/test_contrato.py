import pytest

from mirador.base import Area, PortalScraper
from mirador.fetch import Documento
from mirador.models import Listing
from mirador.runner import barre_area

HTML_LISTADO_1 = """
<a href="/comprar/piso/100001">uno</a>
<a href="/comprar/piso/100002">dos</a>
"""
HTML_LISTADO_2 = ""

HTML_FICHA = """
<h1>Piso en venta en Madrid</h1>
<span class="precio">250.000 €</span>
<span class="m2">85 m²</span>
"""


class PortalDePrueba(PortalScraper):
    portal = "fotocasa"
    needs_browser = False
    has_antibot = False
    max_pages = 5
    delay_s = 0.0

    def search_url(self, area, operacion, page):
        return "https://prueba/%s/%s/p%d" % (operacion, area.area_slug, page)

    def parse_search_page(self, doc):
        import re
        return ["https://prueba" + m for m in re.findall(r'href="(/comprar/piso/\d+)"', doc.html)]

    def parse_listing(self, doc):
        return Listing(
            portal=self.portal,
            portal_listing_id=doc.url.rsplit("/", 1)[-1],
            url=doc.url,
            operacion="venta",
            titulo="Piso en venta en Madrid",
            precio="250.000 €",
            superficie_construida="85 m²",
            habitaciones=3,
            raw={"html_len": len(doc.html)},
        ).normalize()

    def listing_id_from_url(self, url):
        return url.rsplit("/", 1)[-1]


class FetcherFalso:

    def __init__(self, paginas=2):
        self.paginas = paginas
        self.pedidas = []

    def get(self, url, referer=None, **kw):
        import re
        self.pedidas.append(url)
        m = re.search(r"/p(\d+)$", url)
        if m:
            n = int(m.group(1))
            html = HTML_LISTADO_1 if n <= self.paginas - 1 else HTML_LISTADO_2
            return Documento(url=url, html=html, status=200, ok=True)
        return Documento(url=url, html=HTML_FICHA, status=200, ok=True)

    def close(self):
        pass


AREA = Area(area_slug="madrid", municipio="Madrid", provincia="Madrid", id="a1")


def test_la_subclase_se_registra_sola():
    assert PortalScraper.get("fotocasa").__class__ is PortalDePrueba


def test_pedir_un_portal_sin_scraper_avisa_de_como_crearlo():
    with pytest.raises(SystemExit) as e:
        PortalScraper.get("portal-que-no-existe")
    assert "_ejemplo.py" in str(e.value)


def test_barrido_completo_de_una_zona():
    s = PortalDePrueba()
    listings, info = barre_area(s, FetcherFalso(paginas=2), AREA, "venta", None, 0.0)
    assert len(listings) == 2
    assert {l.portal_listing_id for l in listings} == {"100001", "100002"}
    assert info["anuncios"] == 2 and info["fallos"] == 0


def test_el_limite_corta_el_barrido():
    listings, _ = barre_area(PortalDePrueba(), FetcherFalso(), AREA, "venta", 1, 0.0)
    assert len(listings) == 1


def test_la_paginacion_para_cuando_no_hay_novedades():
    f = FetcherFalso(paginas=2)
    _, info = barre_area(PortalDePrueba(), f, AREA, "venta", None, 0.0)
    assert info["paginas"] == 2
    assert not any(url.endswith("p3") for url in f.pedidas)


def test_enrich_rellena_la_zona_desde_el_listado():
    listings, _ = barre_area(PortalDePrueba(), FetcherFalso(), AREA, "venta", None, 0.0)
    assert all(l.municipio == "Madrid" and l.provincia == "Madrid" for l in listings)


def test_enrich_compone_el_rotulo_cuando_el_portal_no_da_titular():
    s = PortalDePrueba()
    l = Listing(portal="x", portal_listing_id="1", operacion="venta",
                tipo_inmueble="Piso", habitaciones=3,
                direccion="Calle Mayor").normalize()
    l = s.enrich(l, AREA)
    assert l.titulo == "Piso de 3 habitaciones en Calle Mayor, Madrid"
    assert l.raw["titulo_compuesto"] is True


def test_enrich_no_pisa_el_titular_que_sí_da_el_portal():
    s = PortalDePrueba()
    l = Listing(portal="x", portal_listing_id="1", operacion="venta",
                tipo_inmueble="Piso", titulo="Estupendo dúplex en Torrefarrera").normalize()
    l = s.enrich(l, AREA)
    assert l.titulo == "Estupendo dúplex en Torrefarrera"
    assert "titulo_compuesto" not in l.raw


def test_un_rotulo_nuestro_se_rehace_si_una_segunda_capa_añade_datos():
    s = PortalDePrueba()
    l = Listing(portal="x", portal_listing_id="1", operacion="venta",
                tipo_inmueble="Piso").normalize()
    l = s.enrich(l, AREA)
    assert l.titulo == "Piso en Madrid"
    l.direccion, l.habitaciones = "Calle Mayor", 3
    l = s.enrich(l, AREA)
    assert l.titulo == "Piso de 3 habitaciones en Calle Mayor, Madrid"


def test_todo_lo_que_sale_del_barrido_esta_normalizado_y_es_valido():
    listings, _ = barre_area(PortalDePrueba(), FetcherFalso(), AREA, "venta", None, 0.0)
    for l in listings:
        assert l.is_valid()[0]
        assert l.precio == 250000 and l.superficie_construida == 85
        assert l.dedupe_key and len(l.dedupe_key) == 24


def test_is_blocked_detecta_los_muros_habituales():
    s = PortalDePrueba()
    assert s.is_blocked(Documento(url="u", html="<div>captcha-delivery.com</div>"))
    assert s.is_blocked(Documento(url="u", html="<title>Just a moment...</title>"))
    assert not s.is_blocked(Documento(url="u", html=HTML_FICHA))


def test_un_bloqueo_en_el_listado_para_la_zona():
    class Bloqueado(FetcherFalso):
        def get(self, url, referer=None, **kw):
            return Documento(url=url, html="datadome", status=200, ok=True)

    listings, info = barre_area(PortalDePrueba(), Bloqueado(), AREA, "venta", None, 0.0)
    assert listings == [] and info["bloqueado"] is True


def test_una_ficha_que_revienta_no_tumba_la_zona():
    class Rompe(PortalDePrueba):
        def parse_listing(self, doc):
            if doc.url.endswith("100001"):
                raise ValueError("DOM cambiado")
            return super().parse_listing(doc)

    listings, info = barre_area(Rompe(), FetcherFalso(), AREA, "venta", None, 0.0)
    assert len(listings) == 1 and info["fallos"] == 1


def test_una_ficha_que_devuelve_none_cuenta_como_fallo():
    class Nada(PortalDePrueba):
        def parse_listing(self, doc):
            return None

    listings, info = barre_area(Nada(), FetcherFalso(), AREA, "venta", None, 0.0)
    assert listings == [] and info["fallos"] == 2


def test_la_plantilla_de_ejemplo_no_se_registra_como_portal():
    from mirador.portales import _ejemplo
    assert _ejemplo.EjemploScraper.portal == ""
    assert "" not in PortalScraper._registro


class PortalConVentanas(PortalDePrueba):

    portal = ""
    por_pagina = 2

    def ventanas(self, area, operacion, fetcher):
        return [{"desde": 0, "hasta": 100, "_total": 5},
                {"desde": 100, "hasta": 200, "_total": 5},
                {"desde": 200, "hasta": None, "_total": 5}]

    def search_url(self, area, operacion, page, desde=None, hasta=None):
        return "https://prueba/%s/%s/d%s-h%s/p%d" % (
            operacion, area.area_slug, desde, hasta, page)


class FetcherPorVentana(FetcherFalso):

    def get(self, url, referer=None, **kw):
        import re
        self.pedidas.append(url)
        m = re.search(r"/d(\w+)-h(\w+)/p(\d+)$", url)
        if not m:
            return Documento(url=url, html=HTML_FICHA, status=200, ok=True)
        banda, pagina = m.group(1), int(m.group(3))
        if pagina > 2:
            return Documento(url=url, html=HTML_LISTADO_2, status=200, ok=True)
        html = "".join('<a href="/comprar/piso/%s%d">x</a>' % (banda, i) for i in (1, 2))
        return Documento(url=url, html=html, status=200, ok=True)


def test_por_defecto_una_zona_es_UNA_busqueda_y_nadie_se_entera():
    s = PortalDePrueba()
    assert s.ventanas(AREA, "venta", None) == [{}]
    f = FetcherFalso(paginas=2)
    _, info = barre_area(s, f, AREA, "venta", None, 0.0)
    assert info["ventanas"] == 1
    listados = [u for u in f.pedidas if u.startswith("https://prueba/venta/madrid/")]
    assert listados == ["https://prueba/venta/madrid/p1", "https://prueba/venta/madrid/p2"]


def test_el_runner_recorre_TODAS_las_ventanas_de_la_zona():
    s = PortalConVentanas()
    f = FetcherPorVentana()
    listings, info = barre_area(s, f, AREA, "venta", None, 0.0)
    assert info["ventanas"] == 3 and info["troceada"] is True
    assert len(listings) == 6
    bandas = {u.split("/")[-2] for u in f.pedidas if "/d" in u}
    assert bandas == {"d0-h100", "d100-h200", "d200-hNone"}


def test_un_anuncio_que_sale_en_dos_ventanas_se_guarda_una_vez():

    class Solapadas(PortalConVentanas):
        def ventanas(self, area, operacion, fetcher):
            return [{"desde": 0, "hasta": 100}, {"desde": 0, "hasta": 100}]

    listings, info = barre_area(Solapadas(), FetcherPorVentana(), AREA, "venta", None, 0.0)
    assert info["ventanas"] == 2
    assert len(listings) == 2
    assert len({l.portal_listing_id for l in listings}) == 2


def test_el_limite_corta_aunque_queden_ventanas():
    listings, _ = barre_area(PortalConVentanas(), FetcherPorVentana(), AREA, "venta", 3, 0.0)
    assert len(listings) == 3


def test_las_claves_con_guion_bajo_son_apuntes_y_no_llegan_a_search_url():
    assert PortalScraper.params_de_ventana(
        {"desde": 0, "_total": 900, "_etiqueta": "barato"}) == {"desde": 0}
    assert PortalScraper.params_de_ventana(None) == {}


def test_el_tope_de_resultados_sale_de_las_paginas_por_los_de_cada_pagina():
    assert PortalConVentanas().tope_resultados == 5 * 2
    assert PortalDePrueba().tope_resultados is None


def test_un_portal_que_no_dice_cuantos_hay_no_se_puede_auditar():
    assert PortalDePrueba().total_resultados(
        Documento(url="u", html=HTML_LISTADO_1)) is None


def test_si_ventanas_revienta_se_barre_la_zona_entera_igual():

    class Rota(PortalDePrueba):
        def ventanas(self, area, operacion, fetcher):
            raise RuntimeError("el sondeo se ha caído")

    listings, info = barre_area(Rota(), FetcherFalso(), AREA, "venta", None, 0.0)
    assert len(listings) == 2 and info["ventanas"] == 1


def test_un_fallo_en_una_ventana_no_deja_sin_barrer_las_demas():

    class Cojo(FetcherPorVentana):
        def get(self, url, referer=None, **kw):
            if "/d100-h200/" in url:
                self.pedidas.append(url)
                return Documento(url=url, html="", status=500, ok=False,
                                 error="HTTP 500")
            return super().get(url, referer, **kw)

    listings, info = barre_area(PortalConVentanas(), Cojo(), AREA, "venta", None, 0.0)
    assert info["error"] and not info["bloqueado"]
    assert len(listings) == 4


def test_un_muro_en_una_ventana_si_para_la_zona():

    class Muro(FetcherPorVentana):
        def get(self, url, referer=None, **kw):
            if "/d100-h200/" in url:
                return Documento(url=url, html="datadome", status=200, ok=True)
            return super().get(url, referer, **kw)

    listings, info = barre_area(PortalConVentanas(), Muro(), AREA, "venta", None, 0.0)
    assert info["bloqueado"] is True
    assert len(listings) == 2
