from datetime import datetime, timezone

import pytest

from mirador.models import (Listing, a_bool, a_entero, a_fecha, a_numero,
                                   compone_titulo, limpia_texto, slugify)


def anuncio(**kw):
    base = dict(portal="fotocasa", portal_listing_id="1", operacion="venta")
    base.update(kw)
    return Listing(**base).normalize()


@pytest.mark.parametrize("entrada,esperado", [
    ("250.000 €", 250000.0),
    ("250000", 250000.0),
    ("1.250,50 €", 1250.5),
    ("1,250.50", 1250.5),
    ("85 m²", 85.0),
    ("85,5 m²", 85.5),
    ("1.200 €/mes", 1200.0),
    (1234, 1234.0),
    (1234.5, 1234.5),
    ("a consultar", None),
    ("", None),
    (None, None),
    (True, None),
    ("-500", -500.0),
])
def test_a_numero(entrada, esperado):
    assert a_numero(entrada) == esperado


def test_a_entero_redondea():
    assert a_entero("85,5 m²") == 86
    assert a_entero("85,4 m²") == 85
    assert a_entero(None) is None


@pytest.mark.parametrize("entrada,esperado", [
    ("sí", True), ("si", True), ("1", True), ("true", True), ("con", True),
    ("no", False), ("0", False), ("false", False), ("sin", False),
    (True, True), (False, False),
    (None, None), ("", None), ("quizás", None),
])
def test_a_bool(entrada, esperado):
    assert a_bool(entrada) is esperado


def test_limpia_texto_colapsa_y_quita_vacios():
    assert limpia_texto("  Piso   luminoso \n en  Madrid ") == "Piso luminoso en Madrid"
    assert limpia_texto("   ") is None
    assert limpia_texto(None) is None
    assert limpia_texto("l’àtic") == "l'àtic"


def test_slugify():
    assert slugify("Vilanova i la Geltrú") == "vilanova-i-la-geltru"
    assert slugify("A Cañiza") == "a-caniza"
    assert slugify("L'Hospitalet de Llobregat") == "l-hospitalet-de-llobregat"


def test_normalize_operacion_y_portal():
    l = Listing(portal="Fotocasa", portal_listing_id="x", operacion="sale").normalize()
    assert l.portal == "fotocasa"
    assert l.operacion == "venta"
    assert Listing(portal="pisos", portal_listing_id="x", operacion="RENT").normalize().operacion == "alquiler"


def test_normalize_tipo_inmueble_a_vocabulario_comun():
    assert anuncio(tipo_inmueble="Ático").tipo_inmueble == "atico"
    assert anuncio(tipo_inmueble="Apartamento").tipo_inmueble == "piso"
    assert anuncio(tipo_inmueble="Casa o chalet independiente").tipo_inmueble == "casa"
    assert anuncio(tipo_inmueble="Plaza de garaje").tipo_inmueble == "garaje"


def test_normalize_anunciante():
    assert anuncio(anunciante_tipo="Profesional").anunciante_tipo == "agencia"
    assert anuncio(anunciante_tipo="particular").anunciante_tipo == "particular"
    assert anuncio(anunciante_tipo="Entidad bancaria").anunciante_tipo == "banco"
    assert anuncio(anunciante_tipo="vete a saber").anunciante_tipo is None


def test_normalize_telefono_y_cp():
    assert anuncio(anunciante_telefono="+34 911 22 33 44").anunciante_telefono == "911223344"
    assert anuncio(anunciante_telefono="911223344").anunciante_telefono == "911223344"
    assert anuncio(anunciante_telefono="123").anunciante_telefono is None
    assert anuncio(codigo_postal="8800").codigo_postal == "08800"
    assert anuncio(codigo_postal="99999").codigo_postal is None


def test_normalize_precio_m2_se_calcula_si_falta():
    l = anuncio(precio="250.000 €", superficie_construida="85 m²")
    assert l.precio == 250000
    assert l.superficie_construida == 85
    assert l.precio_m2 == pytest.approx(2941.18, abs=0.01)


def test_normalize_precio_m2_del_portal_se_respeta():
    assert anuncio(precio=250000, superficie_construida=85, precio_m2="3.000 €/m²").precio_m2 == 3000


def test_normalize_topes_de_cordura():
    assert anuncio(ano_construccion=9999).ano_construccion is None
    assert anuncio(ano_construccion="1975").ano_construccion == 1975
    assert anuncio(superficie_construida=999999).superficie_construida is None
    assert anuncio(habitaciones=99).habitaciones is None
    assert anuncio(precio=0).precio is None


def test_normalize_coordenadas_fuera_de_espana_se_tiran():
    assert anuncio(lat=41.38, lon=2.17).lat == 41.38
    assert anuncio(lat=28.1, lon=-15.4).lat == 28.1
    assert anuncio(lat=51.5, lon=-0.12).lat is None
    assert anuncio(lat=41.38, lon=None).lat is None


def test_normalize_imagenes_unicas_y_con_esquema():
    l = anuncio(imagenes=["//cdn/a.jpg", "https://cdn/b.jpg", "//cdn/a.jpg", "", None])
    assert l.imagenes == ["https://cdn/a.jpg", "https://cdn/b.jpg"]


def test_normalize_es_idempotente():
    l = anuncio(precio="250.000 €", superficie_construida="85 m²", municipio="Madrid")
    antes = l.to_row()
    l.normalize()
    assert l.to_row() == antes


def test_descripcion_original_no_se_toca_mas_que_en_espacios():
    texto = "PISAZO!!!   Llame ya al 911223344"
    assert anuncio(descripcion=texto).descripcion == "PISAZO!!! Llame ya al 911223344"


def test_is_valid():
    assert anuncio(precio=1000).is_valid()[0]
    assert not Listing(portal="ebay", portal_listing_id="1", operacion="venta",
                       precio=1).normalize().is_valid()[0]
    assert not anuncio(precio=None).is_valid()[0]
    assert not Listing(portal="pisos", portal_listing_id="", operacion="venta",
                       precio=1).normalize().is_valid()[0]
    assert not Listing(portal="pisos", portal_listing_id="1", operacion="traspaso",
                       precio=1).normalize().is_valid()[0]


def clave(**kw):
    base = dict(municipio="Madrid", superficie_construida=85, habitaciones=3, precio=250000)
    base.update(kw)
    return anuncio(**base).dedupe_key


def test_dedupe_mismo_piso_en_dos_portales():
    a = Listing(portal="fotocasa", portal_listing_id="1", operacion="venta",
                municipio="L'Hospitalet de Llobregat", superficie_construida=85,
                habitaciones=3, precio=249000, lat=41.35991, lon=2.10001).normalize()
    b = Listing(portal="idealista", portal_listing_id="9", operacion="venta",
                municipio="HOSPITALET DE LLOBREGAT (L)", superficie_construida=85,
                habitaciones=3, precio=250000, lat=41.3601, lon=2.1002).normalize()
    c = Listing(portal="pisos", portal_listing_id="7", operacion="venta",
                municipio="Hospitalet de Llobregat, L", superficie_construida=85,
                habitaciones=3, precio=252000, lat=41.3599, lon=2.1000).normalize()
    assert a.dedupe_key == b.dedupe_key == c.dedupe_key


def test_dedupe_distingue_pisos_distintos():
    base = clave()
    assert clave(municipio="Barcelona") != base
    assert clave(superficie_construida=95) != base
    assert clave(habitaciones=2) != base
    assert clave(precio=400000) != base


def test_dedupe_venta_y_alquiler_no_se_mezclan():
    v = anuncio(operacion="venta", municipio="Madrid", superficie_construida=70, precio=1200)
    a = anuncio(operacion="alquiler", municipio="Madrid", superficie_construida=70, precio=1200)
    assert v.dedupe_key != a.dedupe_key


def test_dedupe_sin_municipio_o_sin_superficie_no_hay_clave():
    assert clave(municipio=None) is None
    assert clave(superficie_construida=None) is None


def test_dedupe_es_estable_entre_ejecuciones():
    assert clave() == clave()
    assert len(clave()) == 24


def test_dedupe_coordenadas_cercanas_caen_juntas():
    assert clave(lat=41.3801, lon=2.1701) == clave(lat=41.38014, lon=2.17009)
    assert clave(lat=41.3801, lon=2.1701) != clave(lat=41.3901, lon=2.1701)


def _con_precio(precio, m2=100):
    return Listing(portal="fotocasa", portal_listing_id="x", operacion="venta",
                   municipio="Madrid", superficie_construida=m2, precio=precio)


def test_un_precio_normal_no_se_marca():
    assert _con_precio(300000).precio_imposible() is False
    assert _con_precio(9200, m2=1).precio_imposible() is False


def test_el_consultar_precio_convertido_en_un_euro_se_marca():
    assert _con_precio(1).precio_imposible() is True
    assert _con_precio(296).precio_imposible() is True


def test_los_ceros_de_mas_del_anunciante_se_marcan():
    assert _con_precio(1284000000, m2=361).precio_imposible() is True


def test_sin_superficie_solo_se_mira_el_minimo():
    assert _con_precio(50000000, m2=None).precio_imposible() is False
    assert _con_precio(100, m2=None).precio_imposible() is True


def test_sin_precio_no_es_sospechoso():
    assert _con_precio(None).precio_imposible() is False


def test_la_marca_viaja_en_la_fila():
    assert _con_precio(1284000000, m2=361).to_row()["precio_sospechoso"] is True
    assert _con_precio(300000).to_row()["precio_sospechoso"] is False


def _con_sitio(**kw):
    base = dict(portal="fotocasa", portal_listing_id="1", operacion="venta")
    base.update(kw)
    return Listing(**base).normalize()


def test_el_rotulo_junta_tipo_habitaciones_calle_y_municipio():
    l = _con_sitio(tipo_inmueble="Piso", habitaciones=3,
                   direccion="Calle Mayor", municipio="Alcalá de Guadaíra")
    assert compone_titulo(l) == "Piso de 3 habitaciones en Calle Mayor, Alcalá de Guadaíra"


def test_el_rotulo_usa_el_singular_con_una_habitacion():
    l = _con_sitio(tipo_inmueble="Piso", habitaciones=1, municipio="Madrid")
    assert compone_titulo(l) == "Piso de 1 habitación en Madrid"


def test_sin_calle_el_rotulo_tira_del_barrio():
    l = _con_sitio(tipo_inmueble="Ático", habitaciones=3, barrio="Goya",
                   municipio="Madrid")
    assert compone_titulo(l) == "Ático de 3 habitaciones en Goya, Madrid"


def test_sin_habitaciones_el_rotulo_dice_los_metros():
    l = _con_sitio(tipo_inmueble="Chalet", superficie_construida=180,
                   direccion="Pino Gallego", municipio="Alcalá de Guadaíra")
    assert compone_titulo(l) == "Chalet de 180 m² en Pino Gallego, Alcalá de Guadaíra"


def test_el_rotulo_no_repite_el_sitio_que_ya_ha_dicho():
    l = _con_sitio(tipo_inmueble="Ático", habitaciones=3,
                   direccion="Alcalá, Barrio de Salamanca", barrio="Barrio de Salamanca",
                   municipio="Madrid")
    assert compone_titulo(l) == "Ático de 3 habitaciones en Alcalá, Barrio de Salamanca, Madrid"
    l = _con_sitio(tipo_inmueble="Piso", municipio="Madrid", barrio="Madrid Capital")
    assert compone_titulo(l) == "Piso en Madrid Capital"


def test_con_solo_el_tipo_el_rotulo_dice_que_no_hay_mas():
    assert compone_titulo(_con_sitio(tipo_inmueble="Piso")) == "Piso sin ubicación publicada"


def test_sin_tipo_pero_con_sitio_el_rotulo_no_se_lo_inventa():
    l = _con_sitio(direccion="Calle Mayor", municipio="Madrid")
    assert compone_titulo(l) == "Inmueble en Calle Mayor, Madrid"


def test_sin_nada_no_hay_rotulo():
    assert compone_titulo(_con_sitio()) is None


def test_el_rotulo_no_inventa_habitaciones_ni_metros():
    l = _con_sitio(tipo_inmueble="Piso", habitaciones=0, superficie_construida=0,
                   municipio="Madrid")
    assert compone_titulo(l) == "Piso en Madrid"


def test_la_fecha_cero_de_mysql_no_es_una_fecha():
    for basura in ("0000-00-00", "0000-00-00 00:00:00", "00/00/0000", "0000/00/00"):
        assert a_fecha(basura) is None


def test_la_fecha_buena_llega_entera():
    assert a_fecha("2025-10-27") == "2025-10-27"
    assert a_fecha("2025-10-27 08:30:00") == "2025-10-27 08:30:00"
    assert a_fecha("27/10/2025") == "2025-10-27T00:00:00"
    assert a_fecha(datetime(2025, 10, 27, tzinfo=timezone.utc)) == "2025-10-27T00:00:00+00:00"


def test_lo_que_no_es_fecha_se_queda_a_none():
    for basura in (None, "", "a consultar", "13/13/2025", "0999-01-01", "3025-01-01"):
        assert a_fecha(basura) is None


def test_el_anuncio_no_guarda_una_fecha_imposible():
    l = Listing(portal="pisos", portal_listing_id="1", operacion="venta",
                precio=100000, published_at="0000-00-00").normalize()
    assert l.published_at is None
