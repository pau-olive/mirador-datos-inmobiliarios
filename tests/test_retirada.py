from datetime import datetime, timedelta, timezone

import pytest

from mirador import retirada, runner
from mirador.base import Area
from mirador.models import Listing
from mirador.store import Store
from tests.postgrest_doble import DoblePostgrest

U = retirada.Umbrales()


class _S:
    portal = "fotocasa"


def test_zona_espana_es_todo_el_portal():
    assert retirada.ambito(_S(), Area("espana", "España")) == {}
    assert retirada.ambito(_S(), Area("espana", "espana")) == {}


def test_zona_de_municipio_sigue_el_camino_clasico():
    assert retirada.ambito(_S(), Area("madrid", "Madrid", "Madrid")) is None


def test_ambito_por_provincia_y_por_entidad():
    class T:
        portal, ambito_retirada = "habitaclia", "provincia"

    class C:
        portal, ambito_retirada = "milanuncios", "raw.entidad"
    assert retirada.ambito(T(), Area("sevilla", "Sevilla", "Sevilla")) == {"provincia": "eq.Sevilla"}
    assert retirada.ambito(T(), Area("x", "X", None)) is None
    assert retirada.ambito(C(), Area("csur", "Cooperativa del Sur")) == {
        "raw->>entidad": "eq.Cooperativa del Sur"}


def test_pasada_buena_es_completa():
    assert retirada.pasada_completa({"total_portal": 1000}, 995, 1010, U)[0]


@pytest.mark.parametrize("info,vistos,activos", [
    ({"error": "listado p3: 503"}, 900, 1000),
    ({"bloqueado": True}, 900, 1000),
    ({"limite_alcanzado": True}, 900, 1000),
    ({}, 0, 1000),
    ({"total_portal": 1000}, 850, 850),
    ({}, 500, 1000),
])
def test_pasada_incompleta_no_retira(info, vistos, activos):
    assert not retirada.pasada_completa(info, vistos, activos, U)[0]


def test_contador_no_fiable_solo_mira_activos():
    info = {"total_portal": 1640}
    assert not retirada.pasada_completa(info, 1400, 1450, U)[0]
    assert retirada.pasada_completa(info, 1400, 1450, U, total_fiable=False)[0]


def test_ambito_pequeno_tolera_diferencia_absoluta():
    assert retirada.pasada_completa({}, 4, 5, U)[0]
    assert not retirada.pasada_completa({}, 2, 5, U)[0]


def test_no_retira_mas_del_15_por_ciento():
    assert retirada.puede_retirar(150, 1000, 1, U)[0]
    assert not retirada.puede_retirar(151, 1000, 1, U)[0]
    assert retirada.puede_retirar(2, 5, 1, U)[0]


def test_exige_n_pasadas():
    u3 = retirada.Umbrales(pasadas=3)
    assert not retirada.puede_retirar(1, 1000, 2, u3)[0]
    assert retirada.puede_retirar(1, 1000, 3, u3)[0]
    assert retirada.corte(["c", "b", "a"], 3) == "a"
    assert retirada.corte(["c", "b"], 3) is None


@pytest.fixture
def doble():
    with DoblePostgrest() as d:
        yield d


@pytest.fixture
def store(doble):
    return Store(url=doble.url, key="k", dry_run=False)


AREA = Area("espana", "España", id="22222222-2222-2222-2222-222222222222")


def _siembra(doble, n, viejos=(), portal="fotocasa"):
    madrid = timezone(timedelta(hours=2))
    hace = (datetime.now(madrid) - timedelta(days=2)).isoformat()
    ahora = datetime.now(madrid).isoformat()
    doble.datos.tabla("portal_listings").extend(
        {"id": "id-%03d" % i, "portal": portal, "portal_listing_id": str(i),
         "operacion": "venta", "municipio": "Sevilla", "delisted_at": None,
         "last_seen_at": hace if i in viejos else ahora} for i in range(n))
    doble.datos.tabla("portal_scrape_areas").append({"id": AREA.id, "last_result": {}})


def _vistos(ids):
    return [Listing(portal="fotocasa", portal_listing_id=str(i), operacion="venta")
            for i in ids]


def test_retira_los_no_vistos_en_pasada_completa(store, doble, monkeypatch):
    monkeypatch.delenv("RETIRA_AMBITO", raising=False)
    _siembra(doble, 20, viejos=(18, 19))
    info = {"total_portal": 18}
    inicio = datetime.now(timezone.utc).isoformat()
    runner.retira_ambito(_S(), store, "venta", AREA, _vistos(range(18)), info, {}, inicio)
    assert info["retirables"] == 2 and info["delistados"] == 2
    retirados = {f["portal_listing_id"] for f in doble.datos.tabla("portal_listings")
                 if f["delisted_at"]}
    assert retirados == {"18", "19"}


def test_pasada_vacia_no_toca_nada(store, doble):
    _siembra(doble, 20, viejos=range(20))
    info = {"total_portal": None}
    runner.retira_ambito(_S(), store, "venta", AREA, [], info, {},
                         datetime.now(timezone.utc).isoformat())
    assert "delistados" not in info and info["pasadas_completas"] == []
    assert not any(f["delisted_at"] for f in doble.datos.tabla("portal_listings"))


def test_dry_run_mide_sin_retirar(store, doble, monkeypatch):
    monkeypatch.setenv("FOTOCASA_RETIRA_AMBITO", "dry")
    _siembra(doble, 20, viejos=(19,))
    info = {}
    runner.retira_ambito(_S(), store, "venta", AREA, _vistos(range(19)), info, {},
                         datetime.now(timezone.utc).isoformat())
    assert info["retirables"] == 1 and "dry-run" in info["sin_retirar"]
    assert not any(f["delisted_at"] for f in doble.datos.tabla("portal_listings"))


def test_orden_inestable_espera_n_pasadas(store, doble, monkeypatch):
    monkeypatch.delenv("RETIRA_AMBITO", raising=False)

    class Uni:
        portal, retira_pasadas = "yaencontre", 3
    _siembra(doble, 20, viejos=(19,), portal="yaencontre")
    info = {}
    runner.retira_ambito(Uni(), store, "venta", AREA, _vistos(range(19)), info, {},
                         datetime.now(timezone.utc).isoformat())
    assert "delistados" not in info and "1 de 3" in info["sin_retirar"]
    hace1 = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    hace2 = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    doble.datos.tabla("portal_scrape_areas")[0]["last_result"] = {
        "pasadas_completas": [hace1, hace2]}
    info = {}
    runner.retira_ambito(Uni(), store, "venta", AREA, _vistos(range(19)), info, {},
                         datetime.now(timezone.utc).isoformat())
    assert info["delistados"] == 1


def test_latido_por_operacion_y_panel_intacto(store, doble):
    store.heartbeat("fotocasa", current_area="venta/madrid", operacion="venta", forzar=True)
    store.heartbeat("fotocasa", current_area="alquiler/avila", operacion="alquiler", forzar=True)
    estado = doble.datos.tabla("portal_scraper_state")
    assert len(estado) == 1 and estado[0]["current_area"] == "alquiler/avila"
    latidos = {f["operacion"]: f for f in doble.datos.tabla("portal_scraper_latido")}
    assert set(latidos) == {"venta", "alquiler"}
    assert latidos["venta"]["current_area"] == "venta/madrid"
    assert store.estado_operacion("fotocasa", "venta")["current_area"] == "venta/madrid"


def test_el_espaciado_es_por_operacion(store, doble):
    store.heartbeat("pisos", operacion="alquiler")
    store.heartbeat("pisos", operacion="venta")
    assert {f["operacion"] for f in doble.datos.tabla("portal_scraper_latido")} == {
        "venta", "alquiler"}


def test_sin_fila_de_operacion_cae_al_portal(store, doble):
    doble.datos.tabla("portal_scraper_state").append(
        {"portal": "idealista", "paused": False, "last_heartbeat": "2026-09-15T10:00:00+00:00"})
    e = store.estado_operacion("idealista", "venta")
    assert e["_fuente"] == "portal" and e["last_heartbeat"].startswith("2026-09-15")
