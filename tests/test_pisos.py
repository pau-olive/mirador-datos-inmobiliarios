from pathlib import Path

import pytest

from mirador.base import Area
from mirador.fetch import Documento
from mirador.portales.pisos import (PisosScraper, a_slug, slug_of,
                                           slugs_candidatos)

FIXTURES = Path(__file__).parent / "fixtures" / "pisos"

URL_LISTADO = "https://www.pisos.com/venta/pisos-la_jonquera/"
URL_ALQUILER = "https://www.pisos.com/alquiler/pisos-figueres/"
URL_FICHA = ("https://www.pisos.com/comprar/"
             "casa-la_jonquera_centro_urbano-10000003334_100500/")


def doc(nombre: str, url: str) -> Documento:
    return Documento(url=url, html=(FIXTURES / nombre).read_text(encoding="utf-8"),
                     status=200, ok=True)


@pytest.fixture
def s():
    e = PisosScraper()
    e.detalle = False
    return e


@pytest.fixture
def listado():
    return doc("resultados_venta.html", URL_LISTADO)


@pytest.fixture
def ficha():
    return doc("ficha_venta.html", URL_FICHA)


@pytest.mark.parametrize("crudo,esperado", [
    ("JONQUERA, LA", "la_jonquera"),
    ("HOSPITALET DE LLOBREGAT, L'", "l_hospitalet_de_llobregat"),
    ("La Jonquera", "la_jonquera"),
    ("Cadaqués", "cadaques"),
    ("VIESCA, LA (LANGREO)", "la_viesca"),
    ("Sant Joan d'Alacant", "sant_joan_d_alacant"),
])
def test_slug_of_mueve_el_articulo_delante(crudo, esperado):
    assert slug_of(crudo) == esperado


def test_a_slug_usa_guion_bajo_que_es_lo_que_quiere_pisos():
    assert a_slug("vilanova i la geltru") == "vilanova_i_la_geltru"
    assert a_slug("  --hola--  ") == "hola"


def test_las_variantes_van_en_cascada_y_sin_repetir():
    v = slugs_candidatos("VIESCA, LA (LANGREO)")
    assert v[0] == "la_viesca"
    assert "langreo" in v
    assert len(v) == len(set(v))


def test_la_cascada_cubre_la_preposicion_elidida():
    assert "sant_joan_alacant" in slugs_candidatos("Sant Joan d'Alacant")


def test_el_area_slug_de_la_cola_se_prueba_el_primero(s):
    area = Area(area_slug="alt_emporda_cabanes", municipio="Cabanes")
    assert s.candidatos_para(area)[0] == "alt_emporda_cabanes"
    assert "cabanes" in s.candidatos_para(area)


def test_search_url_venta_y_alquiler(s):
    a = Area(area_slug="la_jonquera", municipio="La Jonquera")
    assert s.search_url(a, "venta", 1) == "https://www.pisos.com/venta/pisos-la_jonquera/"
    assert s.search_url(a, "alquiler", 1) == "https://www.pisos.com/alquiler/pisos-la_jonquera/"
    assert s.search_url(a, "venta", 3) == "https://www.pisos.com/venta/pisos-la_jonquera/3/"


def test_search_url_con_banda_de_precio_y_orden(s):
    a = Area(area_slug="madrid", municipio="Madrid")
    assert s.search_url(a, "venta", 2, desde=50000, hasta=80000, orden="desc") == \
        "https://www.pisos.com/venta/pisos-madrid/desde-50000/hasta-80000/desc/2/"


def test_el_id_sale_de_la_url_sin_abrirla(s):
    assert s.listing_id_from_url(URL_FICHA) == "10000003334.100500"
    assert s.listing_id_from_url("https://www.pisos.com/venta/pisos-madrid/") is None


def test_la_tarjeta_trae_el_anuncio_casi_entero(s, listado):
    tarjetas = {t.portal_listing_id: t for t in s.parse_search_cards(listado)}
    t = tarjetas["10000003334.100500"]
    assert t.url == URL_FICHA
    assert t.operacion == "venta" and t.tipo_inmueble == "casa"
    assert t.titulo == "Casa en Urbanización Ejemplo"
    assert t.precio == 412000.0
    assert t.superficie_construida == 236
    assert t.habitaciones == 4 and t.banos == 3
    assert t.municipio == "La Jonquera" and t.provincia == "Girona"
    assert (round(t.lat, 6), round(t.lon, 6)) == (42.418274, 2.871635)
    assert t.anunciante_telefono == "910000014"
    assert t.anunciante_tipo == "agencia"
    assert t.raw["codigo_ine"] == "17086"
    assert t.raw["agencia_slug"] == "inmobiliaria_ejemplo_100001_0"
    assert t.raw["fotos_total"] == 96


def test_la_tarjeta_no_guarda_la_descripcion_porque_viene_recortada(s, listado):
    t = s.parse_search_cards(listado)[0]
    assert t.descripcion is None
    assert t.raw["descripcion_recorte"].endswith("...")


def test_los_anuncios_de_zonas_vecinas_no_entran(s, listado):
    propios = s.parse_search_cards(listado)
    todos = s.parse_search_cards(listado, incluir_vecinos=True)
    assert len(propios) == 3 and len(todos) == 4


def test_el_total_del_portal_se_lee_del_listado(s, listado):
    assert s.total_resultados(listado) == 25


def test_parse_search_page_devuelve_urls_absolutas(s, listado):
    urls = s.parse_search_page(listado)
    assert len(urls) == 3
    assert all(u.startswith("https://www.pisos.com/comprar/") for u in urls)


def test_las_coordenadas_llegan_con_punto_y_con_coma(s):
    d = doc("resultados_alquiler_coma.html", URL_ALQUILER)
    crudo = d.html
    assert '"latitude":"42.261938457"' in crudo
    assert '"latitude":"42,358120774"' in crudo
    tarjetas = s.parse_search_cards(d)
    assert len(tarjetas) == 3
    assert all(t.lat is not None and t.lon is not None for t in tarjetas)
    assert round(tarjetas[0].lat, 6) == 42.261938
    assert round(tarjetas[1].lat, 6) == 42.358121


def test_a_numero_no_vale_para_coordenadas(s):
    from mirador.models import a_numero
    assert a_numero("41.123456789") != pytest.approx(41.123456789)
    assert s._coord("41.123456789") == pytest.approx(41.123456789)
    assert s._coord("41,2452349") == pytest.approx(41.2452349)
    assert s._coord("1.234.5") is None


def test_la_ficha_completa(s, ficha):
    l = s.parse_listing(ficha)
    assert l.portal == "pisos" and l.portal_listing_id == "10000003334.100500"
    assert l.operacion == "venta" and l.tipo_inmueble == "casa"
    assert l.precio == 412000.0
    assert l.superficie_construida == 236 and l.superficie_util == 198
    assert l.habitaciones == 4 and l.banos == 3
    assert l.estado_conservacion == "Reformado"
    assert l.municipio == "La Jonquera" and l.provincia == "Girona"
    assert (round(l.lat, 6), round(l.lon, 6)) == (42.418274, 2.871635)
    assert l.certificado_energetico == "F"
    assert l.raw["energia"]["consumo"] == "214 kWh/m² año"
    assert l.published_at == "2026-02-03"
    assert l.raw["fecha_modificacion"] == "2026-10-14"
    assert len(l.imagenes) == 96


def test_el_telefono_esta_en_el_html_plano_sin_pedir_nada_mas(s, ficha):
    l = s.parse_listing(ficha)
    assert l.anunciante_telefono == "910000011"
    assert l.anunciante_nombre == "INMOBILIARIA EJEMPLO, SL"
    assert l.anunciante_tipo == "agencia"


def test_el_codigo_ine_del_municipio_sale_de_data_analytics(s, ficha):
    l = s.parse_listing(ficha)
    assert l.raw["codigo_ine"] == "17086"
    assert l.raw["codigo_provincia"] == "17"


def test_los_extras_salen_de_vtmextravars_no_de_adivinar(s, ficha):
    l = s.parse_listing(ficha)
    assert l.raw["extras"] == ["garaje", "piscina-propia", "terraza", "trastero"]
    assert l.garaje is True and l.terraza is True and l.piscina is True
    assert l.ascensor is None


def test_la_antiguedad_es_una_franja_y_no_se_convierte_en_un_ano(s, ficha):
    l = s.parse_listing(ficha)
    assert l.ano_construccion is None
    assert l.raw["antiguedad"] == "Entre 30 y 50 años"


def test_la_descripcion_es_el_original_entero(s, ficha):
    l = s.parse_listing(ficha)
    assert l.descripcion.startswith("Casa de ejemplo con datos inventados")
    assert not l.descripcion.endswith("...")
    assert len(l.descripcion) > 800
    assert "<br" not in l.descripcion and "&" not in l.descripcion


def test_una_pagina_que_no_es_un_anuncio_devuelve_none(s):
    assert s.parse_listing(Documento(url="https://www.pisos.com/", html="<h1>hola</h1>",
                                     ok=True, status=200)) is None


def test_el_302_a_la_pagina_1_se_detecta_como_tope(s, listado):
    tope = Documento(url="https://www.pisos.com/venta/pisos-madrid/",
                     html=listado.html, status=200, ok=True)
    assert s._tope_de_paginacion(tope, 101) is True
    normal = Documento(url="https://www.pisos.com/venta/pisos-madrid/7/",
                       html=listado.html, status=200, ok=True)
    assert s._tope_de_paginacion(normal, 7) is False
    assert s._tope_de_paginacion(listado, 1) is False


def test_una_zona_pequena_no_se_trocea(s):
    a = Area(area_slug="la_jonquera", municipio="La Jonquera")
    v = s.ventanas(a, "venta", None, 25)
    assert v == [{"desde": None, "hasta": None, "orden": None,
                  "_total": 25, "_total_zona": 25}]


def test_una_zona_grande_se_trocea_en_bandas_de_precio_que_si_caben(s):
    a = Area(area_slug="madrid", municipio="Madrid")

    class FetcherDeMentira:
        def __init__(self):
            self.pedidas = []

        def get(self, url, **kw):
            self.pedidas.append(url)
            import re as _re
            d = int(_re.search(r"desde-(\d+)", url).group(1))
            m = _re.search(r"hasta-(\d+)", url)
            h = int(m.group(1)) if m else s.TECHO_VENTA
            n = int(14228 * (h - d) / s.TECHO_VENTA)
            return Documento(url=url, ok=True, status=200,
                             html="<span>%d resultados</span>" % n)

    f = FetcherDeMentira()
    v = s.ventanas(a, "venta", f, 14228)
    assert len(v) > 1
    assert sum(x["_total"] for x in v) >= 14228 - len(v)
    assert any("hasta-" not in u for u in f.pedidas)
    assert all(x["_total"] <= s.TOPE_RESULTADOS or x["orden"] in ("asc", "desc") for x in v)
    assert all("desde-" in u for u in f.pedidas)


def test_el_tope_de_una_busqueda_son_3000_resultados(s):
    assert s.tope_resultados == s.TOPE_RESULTADOS == 3000


def test_sin_total_a_mano_se_sondea_la_pagina_1(s):
    a = Area(area_slug="pontevedra", municipio="Pontevedra")

    class Sonda:
        pedidas = []

        def get(self, url, **kw):
            self.pedidas.append(url)
            n = 3737 if url.endswith("pisos-pontevedra/") else 1200
            return Documento(url=url, ok=True, status=200,
                             html="<span>%s resultados</span>" % n)

    f = Sonda()
    v = s.ventanas(a, "venta", f)
    assert f.pedidas[0].endswith("/venta/pisos-pontevedra/")
    assert len(v) > 1 and all(x["_total"] <= s.TOPE_RESULTADOS for x in v)


def test_si_el_portal_no_dice_cuantos_hay_no_se_trocea(s):
    a = Area(area_slug="la_jonquera", municipio="La Jonquera")

    class Mudo:
        def get(self, url, **kw):
            return Documento(url=url, ok=True, status=200, html="<html></html>")

    assert s.ventanas(a, "venta", Mudo()) == [{}]


def test_al_fondo_de_la_biseccion_se_duplica_la_ventana_con_el_orden(s):
    a = Area(area_slug="madrid", municipio="Madrid")

    class Terco:
        def get(self, url, **kw):
            return Documento(url=url, ok=True, status=200,
                             html="<span>9.000 resultados</span>")

    v = s.ventanas(a, "venta", Terco(), 9000, profundidad=1)
    ordenes = {x["orden"] for x in v}
    assert ordenes == {"asc", "desc"}


def test_normalize_deja_el_anuncio_listo_para_guardar(s, ficha):
    l = s.parse_listing(ficha)
    assert l.is_valid() == (True, "")
    assert l.precio_m2 == pytest.approx(412000 / 236, rel=1e-3)
    assert l.dedupe_key and len(l.dedupe_key) == 24
    assert l.imagenes == list(dict.fromkeys(l.imagenes))
    assert l.normalize().dedupe_key == l.dedupe_key


def test_la_tarjeta_y_la_ficha_dan_LA_MISMA_dedupe_key(s, listado, ficha):
    tarjeta = {t.portal_listing_id: t for t in s.parse_search_cards(listado)}
    s.parse_search_page(listado)
    completo = s.parse_listing(ficha)
    assert completo.dedupe_key == tarjeta["10000003334.100500"].dedupe_key


def test_la_ficha_hereda_de_la_tarjeta_lo_que_no_dice(s, listado, ficha):
    s.parse_search_page(listado)
    l = s.parse_listing(ficha)
    assert l.raw["agencia_slug"] == "inmobiliaria_ejemplo_100001_0"
    assert l.raw["fotos_total"] == 96


def test_enrich_completa_la_zona_desde_la_cola(s, ficha):
    area = Area(area_slug="la_jonquera", municipio="La Jonquera",
                provincia="Girona", codigo_ine="17086")
    l = s.enrich(s.parse_listing(ficha), area)
    assert l.municipio == "La Jonquera" and l.provincia == "Girona"
    assert l.raw["codigo_ine"] == "17086"


def test_pisos_no_necesita_navegador_ni_tiene_antibot(s):
    assert s.needs_browser is False
    assert s.has_antibot is False
    assert s.max_pages == 100
    assert s.portal == "pisos"


def test_el_scraper_se_registra_solo():
    from mirador.base import PortalScraper
    assert isinstance(PortalScraper.get("pisos"), PisosScraper)


def test_la_capa_a_va_por_parse_search_listings_y_no_abre_fichas(s, listado):
    directos = s.parse_search_listings(listado)
    assert directos is not None and len(directos) == 3
    assert all(l.precio and l.portal_listing_id for l in directos)


def test_con_detalle_el_runner_vuelve_al_camino_clasico(s, listado):
    s.detalle = True
    assert s.parse_search_listings(listado) is None


def test_solo_se_abre_la_ficha_de_los_ids_pedidos(s, listado, ficha):
    class FetcherContador:
        def __init__(self):
            self.pedidas = []

        def get(self, url, **kw):
            self.pedidas.append(url)
            return ficha

    f = FetcherContador()
    s.fetcher = f
    s.detalle_ids = {"10000003334.100500"}
    area = Area(area_slug="la_jonquera", municipio="La Jonquera", provincia="Girona")

    salida = [s.enrich(t, area) for t in s.parse_search_listings(listado)]
    assert f.pedidas == [URL_FICHA]
    completo = [l for l in salida if l.portal_listing_id == "10000003334.100500"][0]
    assert completo.raw["fuente"] == "ficha"
    assert completo.descripcion and completo.superficie_util == 198
    otros = [l for l in salida if l.portal_listing_id != "10000003334.100500"]
    assert all(l.raw["fuente"] == "listado" and l.descripcion is None for l in otros)


def test_un_id_no_se_pide_dos_veces_en_la_misma_tanda(s, listado, ficha):
    class FetcherContador:
        def __init__(self):
            self.n = 0

        def get(self, url, **kw):
            self.n += 1
            return ficha

    f = FetcherContador()
    s.fetcher = f
    s.detalle_ids = {"10000003334.100500"}
    area = Area(area_slug="la_jonquera", municipio="La Jonquera")
    tarjeta = s.parse_search_listings(listado)[0]
    s.enrich(tarjeta, area)
    s.enrich(tarjeta, area)
    assert f.n == 1
