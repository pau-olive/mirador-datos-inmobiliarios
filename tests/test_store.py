from datetime import datetime, timedelta, timezone

import pytest

from mirador.base import Area
from mirador.models import Listing
from mirador.store import Store, StoreError
from tests.postgrest_doble import DoblePostgrest


@pytest.fixture
def doble():
    with DoblePostgrest() as d:
        yield d


@pytest.fixture
def store(doble):
    return Store(url=doble.url, key="clave-de-prueba", dry_run=False)


def anuncio(pid="1", precio=250000, **kw):
    base = dict(portal="fotocasa", portal_listing_id=pid, operacion="venta",
                municipio="Madrid", superficie_construida=85, habitaciones=3,
                precio=precio, url="https://ejemplo/%s" % pid)
    base.update(kw)
    return Listing(**base).normalize()


AREA = Area(area_slug="madrid", municipio="Madrid", provincia="Madrid",
            id="11111111-1111-1111-1111-111111111111")


def test_sin_credenciales_y_sin_dry_run_falla():
    with pytest.raises(StoreError):
        Store(url="", key="", dry_run=False)


def test_dry_run_no_escribe_nada(doble):
    s = Store(url=doble.url, key="k", dry_run=True)
    res = s.guarda_listings([anuncio()], AREA)
    assert res["vistos"] == 1
    assert doble.datos.tablas == {}


def test_guarda_nuevos(store, doble):
    res = store.guarda_listings([anuncio("1"), anuncio("2", precio=300000)], AREA)
    assert (res["nuevos"], res["actualizados"], res["vistos"]) == (2, 0, 2)
    filas = doble.datos.tabla("portal_listings")
    assert len(filas) == 2
    assert {f["portal_listing_id"] for f in filas} == {"1", "2"}
    assert all(f["first_seen_at"] == f["last_seen_at"] for f in filas)


def test_las_filas_invalidas_no_se_guardan(store, doble):
    malo = Listing(portal="fotocasa", portal_listing_id="9", operacion="venta",
                   precio=None).normalize()
    res = store.guarda_listings([anuncio("1"), malo], AREA)
    assert res["invalidos"] == 1 and res["nuevos"] == 1
    assert len(doble.datos.tabla("portal_listings")) == 1


def test_upsert_respeta_first_seen_at(store, doble):
    store.guarda_listings([anuncio("1")], AREA)
    primera = doble.datos.tabla("portal_listings")[0]["first_seen_at"]

    store.guarda_listings([anuncio("1", precio=240000)], AREA)
    fila = doble.datos.tabla("portal_listings")[0]
    assert len(doble.datos.tabla("portal_listings")) == 1
    assert fila["first_seen_at"] == primera
    assert fila["last_seen_at"] > primera
    assert fila["precio"] == 240000


def test_el_segundo_pase_cuenta_como_actualizado(store):
    store.guarda_listings([anuncio("1")], AREA)
    res = store.guarda_listings([anuncio("1")], AREA)
    assert (res["nuevos"], res["actualizados"]) == (0, 1)


def test_no_pisa_anuncios_de_otro_portal_con_el_mismo_id(store, doble):
    store.guarda_listings([anuncio("1")], AREA)
    store.guarda_listings([anuncio("1", portal="pisos")], AREA)
    assert len(doble.datos.tabla("portal_listings")) == 2


def test_existente_pide_en_bloque_no_uno_a_uno(store, doble):
    store.guarda_listings([anuncio(str(i)) for i in range(1200)], AREA)
    gets = [p for p in doble.datos.peticiones if p == ("GET", "portal_listings")]
    assert len(gets) == 3


def test_el_primer_precio_se_registra(store, doble):
    store.guarda_listings([anuncio("1", precio=250000)], AREA)
    precios = doble.datos.tabla("portal_listing_prices")
    assert len(precios) == 1 and precios[0]["precio"] == 250000


def test_el_precio_igual_no_genera_fila(store, doble):
    store.guarda_listings([anuncio("1", precio=250000)], AREA)
    for _ in range(4):
        store.guarda_listings([anuncio("1", precio=250000)], AREA)
    assert len(doble.datos.tabla("portal_listing_prices")) == 1


def test_cada_cambio_de_precio_genera_una_fila(store, doble):
    for p in (250000, 250000, 240000, 240000, 235000):
        store.guarda_listings([anuncio("1", precio=p)], AREA)
    precios = [f["precio"] for f in doble.datos.tabla("portal_listing_prices")]
    assert precios == [250000, 240000, 235000]


def test_el_historico_va_al_listing_correcto(store, doble):
    store.guarda_listings([anuncio("1", precio=100000), anuncio("2", precio=200000)], AREA)
    store.guarda_listings([anuncio("2", precio=190000)], AREA)
    ids = {f["portal_listing_id"]: f["id"] for f in doble.datos.tabla("portal_listings")}
    ultimo = doble.datos.tabla("portal_listing_prices")[-1]
    assert ultimo["listing_id"] == ids["2"] and ultimo["precio"] == 190000


def test_no_delista_a_los_que_se_acaban_de_ver(store, doble):
    store.guarda_listings([anuncio("1"), anuncio("2")], AREA)
    n = store.marca_delistados("fotocasa", "venta", "Madrid", ["1", "2"], delist_after=3)
    assert n == 0
    assert all(f["delisted_at"] is None for f in doble.datos.tabla("portal_listings"))


def test_delista_al_que_lleva_n_barridos_sin_verse(store, doble):
    store.guarda_listings([anuncio("1"), anuncio("2")], AREA)
    viejo = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    doble.datos.tabla("portal_listings")[1]["last_seen_at"] = viejo

    n = store.marca_delistados("fotocasa", "venta", "Madrid", ["1"], delist_after=3)
    assert n == 1
    por_id = {f["portal_listing_id"]: f for f in doble.datos.tabla("portal_listings")}
    assert por_id["1"]["delisted_at"] is None
    assert por_id["2"]["delisted_at"] is not None


def test_no_delista_por_un_solo_barrido_fallido(store, doble):
    store.guarda_listings([anuncio("1")], AREA)
    ayer = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    doble.datos.tabla("portal_listings")[0]["last_seen_at"] = ayer
    assert store.marca_delistados("fotocasa", "venta", "Madrid", [], delist_after=3) == 0


def test_el_reaparecido_deja_de_estar_delistado(store, doble):
    store.guarda_listings([anuncio("1")], AREA)
    doble.datos.tabla("portal_listings")[0]["delisted_at"] = "2026-01-01T00:00:00+00:00"
    store.guarda_listings([anuncio("1")], AREA)
    assert doble.datos.tabla("portal_listings")[0]["delisted_at"] is None


def test_no_delista_zonas_ajenas(store, doble):
    store.guarda_listings([anuncio("1", municipio="Barcelona")], AREA)
    viejo = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    doble.datos.tabla("portal_listings")[0]["last_seen_at"] = viejo
    assert store.marca_delistados("fotocasa", "venta", "Madrid", [], delist_after=3) == 0


def sembrar_areas(doble):
    doble.datos.tablas["portal_scrape_areas"] = [
        {"id": "a1", "portal": "fotocasa", "operacion": "venta", "area_slug": "madrid",
         "municipio": "Madrid", "provincia": "Madrid", "codigo_ine": None,
         "priority": 90, "enabled": True, "last_scraped_at": None,
         "consecutive_failures": 0},
        {"id": "a2", "portal": "fotocasa", "operacion": "venta", "area_slug": "avila",
         "municipio": "Ávila", "provincia": None, "codigo_ine": None,
         "priority": 50, "enabled": True, "last_scraped_at": None,
         "consecutive_failures": 0},
        {"id": "a3", "portal": "pisos", "operacion": "venta", "area_slug": "madrid",
         "municipio": "Madrid", "provincia": None, "codigo_ine": None,
         "priority": 90, "enabled": True, "last_scraped_at": None,
         "consecutive_failures": 0},
    ]


def test_siguiente_areas_filtra_por_portal_y_operacion(store, doble):
    sembrar_areas(doble)
    areas = store.siguiente_areas("fotocasa", "venta", limite=10)
    assert {a.area_slug for a in areas} == {"madrid", "avila"}
    assert all(isinstance(a, Area) for a in areas)


def test_siguiente_areas_respeta_el_limite(store, doble):
    sembrar_areas(doble)
    assert len(store.siguiente_areas("fotocasa", "venta", limite=1)) == 1


def test_siguiente_areas_con_slug_concreto(store, doble):
    sembrar_areas(doble)
    areas = store.siguiente_areas("fotocasa", "venta", limite=5, area_slug="avila")
    assert [a.municipio for a in areas] == ["Ávila"]


def test_siguiente_areas_ignora_las_deshabilitadas(store, doble):
    sembrar_areas(doble)
    doble.datos.tabla("portal_scrape_areas")[0]["enabled"] = False
    assert {a.area_slug for a in store.siguiente_areas("fotocasa", "venta", limite=10)} == {"avila"}


def test_cierra_area_ok_resetea_los_fallos(store, doble):
    sembrar_areas(doble)
    doble.datos.tabla("portal_scrape_areas")[0]["consecutive_failures"] = 3
    store.cierra_area(Area(area_slug="madrid", municipio="Madrid", id="a1"),
                      {"anuncios": 42}, ok=True)
    f = doble.datos.tabla("portal_scrape_areas")[0]
    assert f["consecutive_failures"] == 0
    assert f["last_result"] == {"anuncios": 42}
    assert f["last_scraped_at"]


def test_cierra_area_ko_suma_un_fallo(store, doble):
    sembrar_areas(doble)
    a = Area(area_slug="madrid", municipio="Madrid", id="a1")
    store.cierra_area(a, {"error": "bloqueado"}, ok=False)
    store.cierra_area(a, {"error": "bloqueado"}, ok=False)
    assert doble.datos.tabla("portal_scrape_areas")[0]["consecutive_failures"] == 2


def test_estado_por_defecto_no_esta_pausado(store):
    assert store.esta_pausado("fotocasa") is False


def test_pausa(store, doble):
    doble.datos.tablas["portal_scraper_state"] = [
        {"portal": "fotocasa", "paused": True, "stats": {}}]
    assert store.esta_pausado("fotocasa") is True
    assert store.esta_pausado("pisos") is False


def test_heartbeat_crea_y_actualiza(store, doble):
    store.heartbeat("fotocasa", current_area="venta/madrid", stats={"hoy": 10})
    fila = doble.datos.tabla("portal_scraper_state")[0]
    assert fila["current_area"] == "venta/madrid" and fila["stats"] == {"hoy": 10}
    primera = fila["last_heartbeat"]

    store.heartbeat("fotocasa", current_area="venta/avila", forzar=True)
    assert len(doble.datos.tabla("portal_scraper_state")) == 1
    assert doble.datos.tabla("portal_scraper_state")[0]["current_area"] == "venta/avila"
    assert doble.datos.tabla("portal_scraper_state")[0]["last_heartbeat"] >= primera


def test_el_latido_se_espacia(store, doble):
    store.heartbeat("fotocasa", current_area="venta/madrid")
    peticiones = len(doble.datos.peticiones)
    for zona in ("avila", "burgos", "cadiz", "leon"):
        store.heartbeat("fotocasa", current_area="venta/" + zona)
    assert len(doble.datos.peticiones) == peticiones

    store.heartbeat("fotocasa", stats={"modo": "RUN"})
    assert len(doble.datos.peticiones) > peticiones


def test_la_pausa_se_cachea(store, doble):
    assert store.esta_pausado("fotocasa") is False
    peticiones = len(doble.datos.peticiones)
    for _ in range(5):
        assert store.esta_pausado("fotocasa") is False
    assert len(doble.datos.peticiones) == peticiones


def test_anuncios_hoy_cuenta_los_de_hoy(store, doble):
    store.guarda_listings([anuncio("1"), anuncio("2"), anuncio("3")], AREA)
    doble.datos.tabla("portal_listings")[2]["last_seen_at"] = "2020-01-01T00:00:00+00:00"
    assert store.anuncios_hoy("fotocasa") == 2


def test_guarda_rewrite(store, doble):
    store.guarda_listings([anuncio("1")], AREA)
    lid = doble.datos.tabla("portal_listings")[0]["id"]
    store.guarda_rewrite({"listing_id": lid, "titulo_ia": "Piso de 85 m² en Madrid",
                          "descripcion_ia": "…", "modelo": "claude-haiku-4-5",
                          "tokens_in": 900, "tokens_out": 180, "coste_eur": 0.00111})
    filas = doble.datos.tabla("portal_listing_rewrites")
    assert len(filas) == 1 and filas[0]["listing_id"] == lid


def test_guarda_rewrite_no_duplica(store, doble):
    store.guarda_listings([anuncio("1")], AREA)
    lid = doble.datos.tabla("portal_listings")[0]["id"]
    for t in ("v1", "v2"):
        store.guarda_rewrite({"listing_id": lid, "titulo_ia": t, "descripcion_ia": "x",
                              "modelo": "m"})
    filas = doble.datos.tabla("portal_listing_rewrites")
    assert len(filas) == 1 and filas[0]["titulo_ia"] == "v2"


def test_el_original_nunca_se_toca_al_reescribir(store, doble):
    store.guarda_listings([anuncio("1", descripcion="Texto ORIGINAL del portal")], AREA)
    lid = doble.datos.tabla("portal_listings")[0]["id"]
    store.guarda_rewrite({"listing_id": lid, "titulo_ia": "t", "descripcion_ia": "otra cosa",
                          "modelo": "m"})
    assert doble.datos.tabla("portal_listings")[0]["descripcion"] == "Texto ORIGINAL del portal"


def test_el_lote_va_con_las_mismas_claves_en_todas_las_filas(store, doble):
    store.guarda_listings([anuncio("A", precio=100000)], AREA)
    res = store.guarda_listings([anuncio("A", precio=90000), anuncio("B", precio=200000)], AREA)

    assert not res.get("errores"), res
    filas = doble.datos.tabla("portal_listings")
    juegos = {frozenset(f.keys()) for f in filas}
    assert len(juegos) == 1, "las filas guardadas no comparten el juego de claves"
    bajada = next(f for f in filas if f["portal_listing_id"] == "A")
    assert float(bajada["precio_anterior"]) == 100000.0
    nueva = next(f for f in filas if f["portal_listing_id"] == "B")
    assert nueva["precio_anterior"] is None


def test_una_fecha_imposible_no_tumba_el_lote(store, doble):
    malo = anuncio("MALO")
    malo.published_at = "0000-00-00"
    res = store.guarda_listings([anuncio("A"), malo, anuncio("B")], AREA)

    assert not res["errores"], res
    assert len(doble.datos.tabla("portal_listings")) == 3
    fila = next(f for f in doble.datos.tabla("portal_listings")
                if f["portal_listing_id"] == "MALO")
    assert fila["published_at"] is None


def test_una_fecha_imposible_colada_en_la_fila_tampoco(store, doble):
    filas_vistas = []
    real = store._upsert_troceando

    def espia(filas, descartes=None):
        filas_vistas.extend(filas)
        return real(filas, descartes)

    store._upsert_troceando = espia
    l = anuncio("X")
    l.published_at = "0000-00-00 00:00:00"
    store.guarda_listings([l], AREA)
    assert filas_vistas and filas_vistas[0]["published_at"] is None


def test_el_mismo_anuncio_dos_veces_en_el_lote_no_rompe(store, doble):
    res = store.guarda_listings(
        [anuncio("A", precio=100000), anuncio("B"), anuncio("A", precio=90000)], AREA)

    assert not res["errores"], res
    assert res["duplicados"] == 1
    filas = doble.datos.tabla("portal_listings")
    assert len(filas) == 2
    a = next(f for f in filas if f["portal_listing_id"] == "A")
    assert float(a["precio"]) == 90000.0


def test_el_duplicado_no_se_cuenta_dos_veces(store, doble):
    res = store.guarda_listings([anuncio("A"), anuncio("A")], AREA)
    assert (res["vistos"], res["nuevos"], res["duplicados"]) == (1, 1, 1)


def test_una_fila_irrecuperable_se_aisla_y_el_resto_se_guarda(store, doble, monkeypatch):
    monkeypatch.setattr("mirador.store.time.sleep", lambda s: None)
    real = store._pide

    def rechaza_al_13(metodo, path, params=None, body=None, prefer=None):
        if metodo == "POST" and path == "portal_listings":
            if any(f["portal_listing_id"] == "13" for f in body):
                raise StoreError('POST portal_listings -> HTTP 400: '
                                 '{"code":"23514","message":"check constraint"}')
        return real(metodo, path, params=params, body=body, prefer=prefer)

    monkeypatch.setattr(store, "_pide", rechaza_al_13)
    res = store.guarda_listings([anuncio(str(i)) for i in range(20)], AREA)

    guardados = {f["portal_listing_id"] for f in doble.datos.tabla("portal_listings")}
    assert "13" not in guardados
    assert len(guardados) == 19
    assert res["descartadas"] == 1
    assert any("13" in e for e in res["errores"])


def test_un_error_de_los_datos_no_se_reintenta(store, monkeypatch):
    monkeypatch.setattr("mirador.store.time.sleep", lambda s: None)
    intentos = []

    def siempre_mal(metodo, path, params=None, body=None, prefer=None):
        intentos.append(1)
        raise StoreError('POST portal_listings -> HTTP 500: {"code":"21000",'
                         '"message":"ON CONFLICT DO UPDATE command cannot affect '
                         'row a second time"}')

    monkeypatch.setattr(store, "_pide_una_vez", siempre_mal)
    with pytest.raises(StoreError):
        store.select("portal_listings")
    assert len(intentos) == 1


def test_hay_un_tope_de_peticiones_por_segundo(store, doble, monkeypatch):
    esperas = []
    monkeypatch.setattr(Store, "REQ_S", 4.0)
    monkeypatch.setattr(Store, "_siguiente_hueco", [0.0])
    monkeypatch.setattr("mirador.store.time.sleep", lambda s: esperas.append(s))

    for _ in range(5):
        store.select("portal_listings", limit="1")

    reales = [e for e in esperas if e > 0]
    assert len(reales) >= 3
    pasos = [round(b - a, 3) for a, b in zip(reales, reales[1:])]
    assert all(abs(p - 0.25) < 0.01 for p in pasos), pasos


def test_un_fallo_pasajero_se_reintenta(store, doble, monkeypatch):
    monkeypatch.setattr("mirador.store.time.sleep", lambda s: None)
    intentos = []

    def falla_y_luego_va(metodo, path, params=None, body=None, prefer=None):
        intentos.append(1)
        if len(intentos) < 3:
            raise StoreError("GET %s -> HTTP 503: sobrecargado" % path)
        return [{"ok": True}]

    monkeypatch.setattr(store, "_pide_una_vez", falla_y_luego_va)
    assert store.select("portal_listings") == [{"ok": True}]
    assert len(intentos) == 3


def test_un_error_de_verdad_no_se_reintenta(store, monkeypatch):
    monkeypatch.setattr("mirador.store.time.sleep", lambda s: None)
    intentos = []

    def siempre_mal(metodo, path, params=None, body=None, prefer=None):
        intentos.append(1)
        raise StoreError("POST %s -> HTTP 400: All object keys must match" % path)

    monkeypatch.setattr(store, "_pide_una_vez", siempre_mal)
    with pytest.raises(StoreError):
        store.select("portal_listings")
    assert len(intentos) == 1


def test_encolar_no_escribe_hasta_que_toca(store, doble, monkeypatch):
    monkeypatch.setattr(Store, "VUELCA_FILAS", 100)
    monkeypatch.setattr(Store, "VUELCA_SEGUNDOS", 9999.0)

    for tanda in range(3):
        store.encola_listings([anuncio("%d-%d" % (tanda, i)) for i in range(20)], AREA)
    assert doble.datos.tablas == {}

    store.encola_listings([anuncio("x-%d" % i) for i in range(60)], AREA)
    assert len(doble.datos.tabla("portal_listings")) == 120


def test_el_tiempo_tambien_vuelca(store, doble, monkeypatch):
    monkeypatch.setattr(Store, "VUELCA_FILAS", 10_000)
    monkeypatch.setattr(Store, "VUELCA_SEGUNDOS", 0.0)
    store.encola_listings([anuncio("1")], AREA)
    assert len(doble.datos.tabla("portal_listings")) == 1


def test_vuelca_a_mano_no_deja_nada_colgando(store, doble, monkeypatch):
    monkeypatch.setattr(Store, "VUELCA_FILAS", 10_000)
    monkeypatch.setattr(Store, "VUELCA_SEGUNDOS", 9999.0)
    store.encola_listings([anuncio(str(i)) for i in range(7)], AREA)
    assert doble.datos.tablas == {}
    store.vuelca()
    assert len(doble.datos.tabla("portal_listings")) == 7
    store.vuelca()
    assert len(doble.datos.tabla("portal_listings")) == 7


def test_nunca_se_manda_el_cuerpo_comprimido(store, doble, monkeypatch):
    monkeypatch.setattr(Store, "VUELCA_FILAS", 1)
    store.encola_listings([anuncio(str(i)) for i in range(50)], AREA)
    assert doble.datos.gzip_recibido == 0
    assert len(doble.datos.tabla("portal_listings")) == 50

def test_lo_invalido_no_se_encola(store, doble, monkeypatch):
    monkeypatch.setattr(Store, "VUELCA_FILAS", 10_000)
    monkeypatch.setattr(Store, "VUELCA_SEGUNDOS", 9999.0)
    res = store.encola_listings([anuncio("1", precio=None), anuncio("2")], AREA)
    assert res["invalidos"] == 1 and res["vistos"] == 1 and res["encolados"] == 1


def test_un_lote_que_no_cabe_se_parte_en_vez_de_perderse(store, doble, monkeypatch):
    monkeypatch.setattr("mirador.store.time.sleep", lambda s: None)
    monkeypatch.setattr(Store, "LOTE_MINIMO", 25)
    tamanos = []
    real = store._pide

    def falla_si_es_gordo(metodo, path, params=None, body=None, prefer=None):
        if metodo == "POST" and path == "portal_listings":
            tamanos.append(len(body))
            if len(body) > 60:
                raise StoreError("POST portal_listings -> HTTP 500: statement timeout")
        return real(metodo, path, params=params, body=body, prefer=prefer)

    monkeypatch.setattr(store, "_pide", falla_si_es_gordo)
    store.guarda_listings([anuncio(str(i)) for i in range(200)], AREA)

    assert 200 in tamanos
    assert min(tamanos) <= 50
    assert len(doble.datos.tabla("portal_listings")) == 200


def _reinicia_freno(monkeypatch):
    monkeypatch.setattr(Store, "_lat", [])
    monkeypatch.setattr(Store, "_fallos", [0])
    monkeypatch.setattr(Store, "_pausa_hasta", [0.0])
    monkeypatch.setattr(Store, "_pausa_actual", [0.0])


def test_si_la_base_va_lenta_el_scraper_para_solo(store, monkeypatch):
    _reinicia_freno(monkeypatch)
    for _ in range(Store.MUESTRAS_MINIMAS - 1):
        Store._apunta(9.0, fallo=False)
    assert Store._pausa_hasta[0] == 0
    Store._apunta(9.0, fallo=False)
    assert Store._pausa_hasta[0] > 0
    assert Store._pausa_actual[0] >= Store.FRENO_S


def test_tres_timeouts_seguidos_tambien_frenan(monkeypatch):
    _reinicia_freno(monkeypatch)
    for _ in range(Store.FALLOS_SEGUIDOS):
        Store._apunta(0.1, fallo=True)
    assert Store._pausa_hasta[0] > 0


def test_un_fallo_suelto_no_frena(monkeypatch):
    _reinicia_freno(monkeypatch)
    Store._apunta(0.1, fallo=True)
    Store._apunta(0.1, fallo=False)
    Store._apunta(0.1, fallo=True)
    assert Store._pausa_hasta[0] == 0


def test_la_pausa_se_dobla_si_sigue_mal(monkeypatch):
    _reinicia_freno(monkeypatch)
    for _ in range(Store.MUESTRAS_MINIMAS):
        Store._apunta(9.0, fallo=False)
    primera = Store._pausa_actual[0]
    for _ in range(Store.MUESTRAS_MINIMAS):
        Store._apunta(9.0, fallo=False)
    assert Store._pausa_actual[0] == primera * 2


def test_si_responde_bien_se_olvida_el_freno(monkeypatch):
    _reinicia_freno(monkeypatch)
    for _ in range(Store.MUESTRAS_MINIMAS):
        Store._apunta(9.0, fallo=False)
    for _ in range(20):
        Store._apunta(0.2, fallo=False)
    assert Store._pausa_actual[0] == 0
