import math

import pytest

from mirador.valoracion import Inmueble, Motor, saneo
from mirador.valoracion import coeficientes as C
from mirador.valoracion import motor as M
from mirador.valoracion.base import desde_filas
from mirador.valoracion.modelo import Comparable
from mirador.valoracion.rejilla import Rejilla, distancia_km, proyecta


def test_cubos():
    assert saneo.cubo("atico") == "residencial"
    assert saneo.cubo("garaje") == "garaje"
    assert saneo.cubo("trastero") == "garaje"
    assert saneo.cubo("nave") == "locales"
    assert saneo.cubo("solar") == "urbanizable"
    assert saneo.cubo("hotel") == "otro"


def test_provincia_canonica_junta_las_grafias():
    for s in ("Alicante", "Alicante/Alacant", "Alacant/Alicante", "ALACANT"):
        assert saneo.provincia_canonica(s) == "alicante"
    for s in ("Illes Balears", "Islas Baleares - Illes Balears", "Mallorca"):
        assert saneo.provincia_canonica(s) == "baleares"
    assert saneo.provincia_canonica("Castellón - Castelló") == "castellon"


def test_andorra_no_es_espana():
    assert saneo.provincia_canonica("Andorra") in saneo.FUERA_DE_ESPANA


def test_estado_y_planta():
    assert saneo.estado("A reformar") == "reformar"
    assert saneo.estado("toRestore") == "reformar"
    assert saneo.estado("cualquier cosa") is None
    assert saneo.planta("Bajo") == 0
    assert saneo.planta("3ª") == 3
    assert saneo.planta("entreplanta") == 0
    assert saneo.planta("ni idea") is None


def test_longitud_negativa_no_se_pierde():
    x, _ = proyecta(40.4, -3.7)
    assert x < 0


def test_distancia_conocida():
    assert 110 < distancia_km(40.0, -3.7, 41.0, -3.7) < 112
    assert distancia_km(40.0, -3.7, 40.0, -3.7) == 0


class P:
    def __init__(self, lat, lon):
        self.lat, self.lon = lat, lon


def test_rejilla_encuentra_lo_que_hay_dentro_y_nada_de_fuera():
    pts = [P(40.0 + i * 0.01, -3.7) for i in range(20)]
    r = Rejilla(pts, lado_km=1.0)
    dentro = r.cerca(40.0, -3.7, 2.5)
    assert {i for i, _ in dentro} == {0, 1, 2}
    for i, d in dentro:
        assert d <= 2.5


def test_rejilla_vacia_no_revienta():
    assert Rejilla([], 1.0).cerca(40.0, -3.7, 5.0) == []


def _fila(**kw):
    f = dict(id="x", portal="fotocasa", url=None, tipo_inmueble="piso",
             precio=200000, superficie_construida=80, habitaciones=3, banos=1,
             ascensor="t", estado_conservacion=None, planta="2ª",
             lat=40.0, lon=-3.7, municipio="Madrid", provincia="Madrid")
    f.update(kw)
    return f


def test_descarta_lo_imposible():
    filas = [
        _fila(id="ok"),
        _fila(id="sup_enana", superficie_construida=5),
        _fila(id="sup_finca", superficie_construida=9000),
        _fila(id="regalado", precio=100),
        _fila(id="ceros_de_mas", precio=99000000),
        _fila(id="andorra", provincia="Andorra"),
        _fila(id="sin_geo", lat=None, lon=None),
        _fila(id="hotel", tipo_inmueble="hotel"),
    ]
    assert {c.id for c in desde_filas(filas)} == {"ok"}


def test_ni_deuda_ni_remate_hacen_de_testigo():
    filas = [
        _fila(id="mercado"),
        _fila(id="reo", modalidad="reo"),
        _fila(id="REO_mayus", modalidad="REO"),
        _fila(id="npl", modalidad="npl"),
        _fila(id="cdr", modalidad="cdr"),
        _fila(id="subasta", modalidad="subasta"),
        _fila(id="npl_sucio", modalidad=" NPL "),
    ]
    assert {c.id for c in desde_filas(filas)} == {"mercado", "reo", "REO_mayus"}


def test_la_consulta_de_la_bd_tambien_tapa_las_modalidades():
    from mirador.valoracion.base import CONSULTA, MODALIDADES_NO_TESTIGO
    assert "subType" in CONSULTA and "modalidad" in CONSULTA
    for m in MODALIDADES_NO_TESTIGO:
        assert "'%s'" % m in CONSULTA
    assert "'reo'" not in CONSULTA


def test_garaje_se_valora_por_plaza_no_por_metro():
    c = next(iter(desde_filas([_fila(tipo_inmueble="garaje", precio=12000,
                                     superficie_construida=735)])))
    assert c.cubo == "garaje"
    assert c.valor == 12000


def _nube(n=40, lat=40.0, lon=-3.7, eur_m2=2000.0, m2=80.0, tipo="piso", **kw):
    out = []
    for i in range(n):
        out.append(Comparable(
            id=f"c{i}", portal="test", lat=lat + i * 0.0005, lon=lon + i * 0.0003,
            precio=eur_m2 * m2, m2=m2, valor=eur_m2, tipo=tipo, cubo=saneo.cubo(tipo),
            municipio="m", provincia="p", **kw))
    return out


def test_una_nube_uniforme_devuelve_su_propio_precio():
    m = Motor(_nube())
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, tipo="piso"))
    assert v.ok
    assert v.valor == pytest.approx(160000, rel=0.02)
    assert v.nivel == "vecindario"
    assert v.minimo < v.valor < v.maximo


def test_sin_material_dice_que_no_en_vez_de_inventar():
    m = Motor(_nube(n=3))
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80))
    assert not v.ok and "comparables" in v.motivo
    assert v.valor is None


def test_lejos_de_todo_no_se_inventa_nada():
    m = Motor(_nube())
    v = m.valora(Inmueble(lat=43.5, lon=-7.5, superficie=80))
    assert not v.ok


def test_fuera_de_espana():
    m = Motor(_nube())
    assert not m.valora(Inmueble(lat=48.8, lon=2.3, superficie=80)).ok


def test_superficie_imposible():
    m = Motor(_nube())
    assert not m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=4)).ok
    assert not m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=99000)).ok


def test_el_eur_m2_baja_con_el_tamano():
    comps = []
    for i in range(60):
        m2 = 50 + i * 3
        precio = 2000 * (80 ** (1 - C.ELASTICIDAD_SUPERFICIE)) * m2 ** C.ELASTICIDAD_SUPERFICIE
        comps.append(Comparable(id=f"c{i}", portal="t", lat=40.0 + i * 0.0002,
                                lon=-3.7, precio=precio, m2=m2, valor=precio / m2,
                                tipo="piso", cubo="residencial"))
    m = Motor(comps)
    chico = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=60))
    grande = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=200))
    assert chico.ok and grande.ok
    assert chico.eur_m2 > grande.eur_m2 * 1.3


def test_el_atico_vale_mas_que_el_piso_de_al_lado():
    m = Motor(_nube(tipo="piso"))
    piso = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, tipo="piso"))
    atico = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, tipo="atico"))
    assert atico.valor > piso.valor
    assert atico.valor / piso.valor == pytest.approx(C.FACTOR_TIPO["atico"], rel=0.05)


def test_el_ajuste_por_rasgos_tiene_tope():
    m = Motor(_nube(tipo="piso", ascensor=False, banos=1))
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, tipo="atico",
                          ascensor=True, banos=3))
    base_ = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, tipo="piso",
                              ascensor=False, banos=1))
    assert v.valor / base_.valor <= M.AJUSTE_MAX * 1.02


def test_un_rasgo_solo_ajusta_si_lo_tienen_LOS_DOS():
    m = Motor(_nube(tipo="piso", ascensor=None))
    con = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, ascensor=True))
    sin = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, ascensor=False))
    assert con.valor == sin.valor


def test_la_horquilla_nunca_es_mas_estrecha_que_la_dispersion_real():
    m = Motor(_nube())
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80))
    ancho = (v.maximo - v.minimo) / v.valor
    assert ancho > 0.2


def test_excluir_tapa_el_anuncio_y_se_nota():
    comps = _nube(n=20)
    m = Motor(comps)
    todos = {c.id for c in comps}
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80), excluir=todos)
    assert not v.ok


def test_el_resultado_dice_siempre_con_que_esta_hecho():
    m = Motor(_nube())
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80))
    assert v.n_comparables >= M.MIN_COMPARABLES
    assert v.nivel in ("vecindario", "zona", "comarca", "municipio", "provincia")
    assert v.calidad in ("alta", "media", "baja")
    assert 0 <= v.confianza <= 1
    assert len(v.comparables) == v.n_comparables
    assert v.version_motor
    assert any("OFERTA" in a for a in v.avisos)


def test_los_comparables_son_auditables():
    m = Motor(_nube())
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, tipo="atico"))
    c = v.comparables[0]
    assert c.id and c.distancia_m >= 0 and c.precio > 0
    assert c.eur_m2_homogeneizado > c.eur_m2


def test_garaje_por_plaza_y_no_por_metro():
    comps = [Comparable(id=f"g{i}", portal="t", lat=40.0 + i * 0.0004, lon=-3.7,
                        precio=15000, m2=700, valor=15000, tipo="garaje",
                        cubo="garaje") for i in range(20)]
    m = Motor(comps)
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=735, tipo="garaje",
                          plazas_garaje=1))
    assert v.ok
    assert v.valor == pytest.approx(15000, rel=0.1)
    assert any("PLAZA" in a for a in v.avisos)


def test_las_plazas_que_van_con_el_piso_se_suman_aparte():
    comps = _nube(n=30) + [
        Comparable(id=f"g{i}", portal="t", lat=40.0 + i * 0.0004, lon=-3.7,
                   precio=12000, m2=25, valor=12000, tipo="garaje", cubo="garaje")
        for i in range(20)]
    m = Motor(comps)
    sin = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80))
    con = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, plazas_garaje=2))
    assert con.valor - sin.valor == pytest.approx(24000, rel=0.05)
    assert con.valor_extras == pytest.approx(24000, rel=0.05)


def test_el_tope_de_cordura_corta_en_vez_de_firmar_un_disparate():
    m = Motor(_nube(eur_m2=14000, m2=400))
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=400))
    assert not v.ok and "tope" in v.motivo


def test_el_estado_no_se_aplica_y_se_dice():
    assert C.FACTOR_ESTADO == {}
    m = Motor(_nube())
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80, estado="A reformar"))
    assert any("estado de conservación NO se ha aplicado" in a for a in v.avisos)


def test_baja_de_nivel_y_lo_dice():
    m = Motor(_nube(lat=40.05, lon=-3.7))
    v = m.valora(Inmueble(lat=40.0, lon=-3.7, superficie=80))
    assert v.ok
    assert v.nivel != "vecindario"
    assert any("vecindario" in a for a in v.avisos)


from mirador.valoracion.geo_osm import (
    GeocodificadorOSM, normaliza_via, parte_numero)


def test_el_mismo_nombre_de_calle_escrito_de_seis_formas_es_la_misma_clave():
    assert normaliza_via("C/ Antoni Gaudi") == normaliza_via("Carrer d'Antoni Gaudí")
    assert normaliza_via("Av Can Canyameres") == normaliza_via("Avinguda de Can Canyameres")
    assert normaliza_via("Calle de la Paz") == normaliza_via("Calle Paz") == "paz"
    assert normaliza_via("DOCTOR CELESTINO VERDIER") == "doctor celestino verdier"
    assert normaliza_via(parte_numero("C/ Sant Roc Mitja, Nº 70")[0]) == "sant roc mitja"


def test_el_numero_se_separa_de_la_via():
    assert parte_numero("Calle Ave Fénix 5")[1] == "5"
    assert parte_numero("Avenida de Ramón y Cajal, 3")[1] == "3"
    assert parte_numero("C/ Sant Roc Mitja, Nº 70")[1] == "70"
    assert parte_numero("C/ Obradores")[1] is None


def _geocodificador(tmp_path):
    p = tmp_path / "portales.csv"
    v = tmp_path / "viales.csv"
    p.write_text("calle,numero,municipio,cp,lat,lon\n"
                 "Carrer d'Antoni Gaudí,7,,,41.3400000,2.0400000\n"
                 "Carrer d'Antoni Gaudí,9,,,41.3401000,2.0401000\n"
                 "Calle Antoni Gaudi,7,,,37.3800000,-5.9800000\n", encoding="utf-8")
    v.write_text("calle,municipio,lat,lon,n_nodos\n"
                 "Carrer Nou,,41.3410000,2.0410000,12\n", encoding="utf-8")
    return GeocodificadorOSM(str(p), str(v),
                             {("barcelona", "sant boi de llobregat"): (41.34, 2.04)})


def test_acierta_el_portal_exacto(tmp_path):
    g = _geocodificador(tmp_path)
    r = g.geocodifica("C/ Antoni Gaudi, Nº 9", "Sant Boi de Llobregat", "Barcelona")
    assert r is not None and r.precision == "PORTAL"
    assert abs(r.lat - 41.3401) < 1e-4


def test_sin_numero_devuelve_la_via_no_el_portal(tmp_path):
    g = _geocodificador(tmp_path)
    r = g.geocodifica("C/ Antoni Gaudi", "Sant Boi de Llobregat", "Barcelona")
    assert r is not None and r.precision == "VIAL"


def test_no_se_lleva_el_piso_a_otra_provincia(tmp_path):
    g = _geocodificador(tmp_path)
    r = g.geocodifica("C/ Antoni Gaudi, 7", "Sant Boi de Llobregat", "Barcelona")
    assert r.lat > 40


def test_sin_ancla_de_municipio_no_se_inventa_nada(tmp_path):
    g = _geocodificador(tmp_path)
    assert g.geocodifica("C/ Antoni Gaudi, 7", "Villa Inventada", "Cuenca") is None


def test_calle_desconocida_devuelve_nada_en_vez_del_centro_del_pueblo(tmp_path):
    g = _geocodificador(tmp_path)
    assert g.geocodifica("C/ Que No Existe, 4", "Sant Boi de Llobregat",
                         "Barcelona") is None


from datetime import datetime as _dt, timedelta as _td, timezone as _tz

from mirador.valoracion import retiradas as RT


def test_un_barrido_bloqueado_o_vacio_NO_prueba_nada():
    assert RT.barrido_bueno(120, 10, 0, False)
    assert not RT.barrido_bueno(120, 10, 0, True)
    assert not RT.barrido_bueno(0, 10, 0, False)
    assert not RT.barrido_bueno(120, 10, 5, False)
    assert RT.barrido_bueno(120, 100, 10, False)


def test_sin_barridos_suficientes_la_retirada_es_INDETERMINADA():
    motivo, conf = RT.clasifica(30.0, RT.MIN_BARRIDOS - 1, None, False)
    assert motivo == "indeterminada" and conf == 0.0


def test_lo_que_reaparece_al_lado_no_se_vendio():
    motivo, _ = RT.clasifica(30.0, 5, None, True)
    assert motivo == "republicado"


def test_subir_el_precio_y_desaparecer_no_es_vender():
    motivo, _ = RT.clasifica(30.0, 5, +8.0, False)
    assert motivo == "retirada_sin_venta"


def test_aparecer_y_esfumarse_en_horas_tampoco():
    motivo, _ = RT.clasifica(0.3, 5, None, False)
    assert motivo == "retirada_sin_venta"


def test_la_venta_probable_se_cree_mas_cuanta_mas_evidencia_hay():
    _, poca = RT.clasifica(20.0, 3, -3.0, False, 1)
    _, mucha = RT.clasifica(200.0, 8, -3.0, False, 3)
    assert mucha > poca and mucha <= 0.9


def test_el_historial_cuenta_subidas_Y_bajadas():
    t0 = _dt(2026, 1, 1, tzinfo=_tz.utc)
    i = RT.indicadores("x", [(100000, t0), (90000, t0 + _td(days=10)),
                             (95000, t0 + _td(days=20))])
    assert i.n_movimientos == 2 and i.n_bajadas == 1 and i.n_subidas == 1
    assert i.bajada_max_pct == 10.0
    assert i.precio_salida == 100000 and i.precio_actual == 95000
    assert i.variacion_pct == -5.0
    assert i.dias_publicado == 20.0
    assert i.velocidad_pct_dia == -0.25


def test_un_precio_quieto_no_es_un_movimiento():
    t0 = _dt(2026, 1, 1, tzinfo=_tz.utc)
    i = RT.indicadores("x", [(100000, t0), (100000, t0 + _td(days=5))])
    assert i.n_movimientos == 0 and i.variacion_pct == 0.0


def test_sin_observaciones_no_revienta():
    assert RT.indicadores("x", []).n_observaciones == 0


def test_sin_muestra_manda_el_prior_y_se_DICE():
    m = RT.desde_filas([])
    v, fuente = m.meses_hasta_vender("madrid", "residencial", 16.0)
    assert v == 16.0 and "prior" in fuente and "hacen falta" in fuente


def test_con_muestra_suficiente_manda_la_medida():
    filas = [dict(motivo="venta_probable", confianza=0.7, provincia="madrid",
                  cubo="residencial", dias=120, ajuste=-6.0) for _ in range(120)]
    v, fuente = RT.desde_filas(filas).meses_hasta_vender("madrid", "residencial", 16.0)
    assert v == 4.0 and "medido" in fuente


def test_el_paso_de_prior_a_medida_es_GRADUAL():
    assert RT.peso_por_muestra("tiempo_venta_zona", 40) == 0.0
    medio = RT.peso_por_muestra("tiempo_venta_zona", 75)
    assert 0 < medio < 1
    assert RT.peso_por_muestra("tiempo_venta_zona", 100) == 1.0


def test_una_retirada_INDETERMINADA_no_alimenta_ningun_numero():
    filas = [dict(motivo="indeterminada", confianza=0.0, provincia="madrid",
                  cubo="residencial", dias=120, ajuste=-6.0) for _ in range(500)]
    m = RT.desde_filas(filas)
    assert m.tiempo_venta == {} and m.ajuste_cierre_nacional == (None, 0)


def test_una_venta_probable_de_confianza_baja_tampoco():
    filas = [dict(motivo="venta_probable", confianza=0.2, provincia="madrid",
                  cubo="residencial", dias=120, ajuste=-6.0) for _ in range(500)]
    assert RT.desde_filas(filas).tiempo_venta == {}


def test_el_articulo_detras_del_INE_se_entiende():
    assert saneo.provincia_canonica("Rioja (La)") == saneo.provincia_canonica("La Rioja")
    assert saneo.provincia_canonica("Coruña (A)") == saneo.provincia_canonica("A Coruña")
    assert saneo.provincia_canonica("Balears (Illes)") == "baleares"
    assert saneo.provincia_canonica("Palmas (Las)") == saneo.provincia_canonica("Las Palmas")


def test_una_isla_no_es_una_provincia():
    assert saneo.provincia_canonica("Gomera (La)") == "santa cruz de tenerife"
    assert saneo.provincia_canonica("Palma (La)") == "santa cruz de tenerife"
    assert saneo.provincia_canonica("Gran Canaria") == "las palmas"


def test_el_suelo_de_un_precio_depende_de_lo_que_sea_el_activo():
    assert saneo.precio_creible(2584, "garaje")
    assert not saneo.precio_creible(2584, "residencial")
    assert saneo.precio_creible(2458, "urbanizable")
    assert not saneo.precio_creible(0.01, "residencial")
    assert not saneo.precio_creible(0.01, "garaje")
    assert not saneo.precio_creible(None, "garaje")
    assert saneo.precio_creible(2584, None)
