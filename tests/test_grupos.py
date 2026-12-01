import pytest

from mirador.grupos import (CAP_COMPONENTE, CAP_FOTO, agrupa,
                                   clave_adevinta, clave_dedupe, claves_de,
                                   claves_foto, cuentas, elige_representante)


def anuncio(id, portal="fotocasa", **kw):
    base = dict(id=id, portal=portal, precio=100000.0, n_fotos=3,
                last_seen_at="2026-08-28T10:00:00+00:00",
                dedupe_key=None, primera_foto=None, raw={})
    base.update(kw)
    return base


def test_foto_da_la_url_sin_querystring():
    assert claves_foto("https://cdn.es/uploaded/img_9B0A2AC2-2868.jpg?w=800") == [
        "foto|https://cdn.es/uploaded/img_9b0a2ac2-2868.jpg",
        "fichero|img_9b0a2ac2-2868.jpg",
    ]


def test_foto_casa_el_mismo_fichero_en_cdn_distintos():
    a = claves_foto("https://cdn-uno.es/x/50842952_4a1e217c8c8e63d33c8c452.jpg")
    b = claves_foto("https://otro.cdn.net/y/50842952_4a1e217c8c8e63d33c8c452.jpg")
    assert a[0] != b[0]
    assert a[1] == b[1]


@pytest.mark.parametrize("url", [
    "https://static.habimg.com/hab_images/nodisponible.jpg",
    "https://x.es/img/sin-foto.png",
    "https://x.es/assets/placeholder.jpg",
    "https://x.es/logo.png",
    None, "", "   ",
])
def test_foto_inservible_no_da_clave(url):
    assert claves_foto(url) == []


def test_nombre_de_fichero_generico_no_es_identificador():
    assert claves_foto("https://x.es/fotos/1.jpg") == ["foto|https://x.es/fotos/1.jpg"]
    assert claves_foto("https://x.es/fotos/fachada.jpg") == [
        "foto|https://x.es/fotos/fachada.jpg"]


def test_adevinta_casa_fotocasa_con_habitaclia():
    uuid = "f021c621-73b9-47d8-bde4-2360bc7833b0"
    assert (clave_adevinta("fotocasa", {"realEstateAdId": uuid})
            == clave_adevinta("habitaclia", {"realestateadid": uuid.upper()}))


@pytest.mark.parametrize("raw", [{}, None, "texto", {"realEstateAdId": None},
                                 {"realEstateAdId": "123"}])
def test_adevinta_sin_id_no_da_clave(raw):
    assert clave_adevinta("fotocasa", raw) is None


def test_dedupe_key():
    assert clave_dedupe("abc123") == "dedupe|abc123"
    assert clave_dedupe(None) is None
    assert clave_dedupe("") is None


def test_el_titulo_no_es_una_senal():
    a = anuncio("1")
    a["titulo"] = "Apartamento en venta en Alhama de Murcia"
    b = anuncio("2", portal="milanuncios")
    b["titulo"] = "Apartamento en venta en Alhama de Murcia"
    assert agrupa([a, b])["grupos"] == []


def test_dos_portales_una_foto_un_grupo():
    foto = "https://cdn.example.com/fotos/r-00381/50842952_4a1e21.jpg"
    r = agrupa([anuncio("a", portal="habitaclia", primera_foto=foto),
                anuncio("b", portal="yaencontre", primera_foto=foto)])
    assert len(r["grupos"]) == 1
    g = r["grupos"][0]
    assert g["listing_ids"] == ["a", "b"]
    assert g["portales"] == ["habitaclia", "yaencontre"]
    assert g["reglas"] == ["foto"]


def test_sin_senal_compartida_no_hay_grupo():
    r = agrupa([anuncio("a", primera_foto="https://x.es/uno-9f3a2b1c7d.jpg"),
                anuncio("b", primera_foto="https://x.es/dos-4e8c1a9b2f.jpg")])
    assert r["grupos"] == []


def test_la_union_es_transitiva():
    foto = "https://x.es/fotos/50842952_4a1e217c8c8e.jpg"
    r = agrupa([
        anuncio("a", portal="habitaclia", primera_foto=foto),
        anuncio("b", portal="yaencontre", primera_foto=foto, dedupe_key="k1"),
        anuncio("c", portal="pisos", dedupe_key="k1"),
    ])
    assert len(r["grupos"]) == 1
    assert r["grupos"][0]["listing_ids"] == ["a", "b", "c"]
    assert r["grupos"][0]["reglas"] == ["dedupe", "foto"]


def test_una_foto_muy_repetida_no_agrupa():
    foto = "https://x.es/fotos/render-promocion-9f3a2b1c7d.jpg"
    muchos = [anuncio("a%d" % i, primera_foto=foto) for i in range(CAP_FOTO + 1)]
    assert agrupa(muchos)["grupos"] == []
    justos = muchos[:CAP_FOTO]
    assert len(agrupa(justos)["grupos"]) == 1


def test_componente_desbocado_va_a_sospechosos():
    muchos = [anuncio("a%03d" % i, dedupe_key="k") for i in range(CAP_COMPONENTE + 1)]
    r = agrupa(muchos)
    assert r["grupos"] == []
    assert len(r["sospechosos"]) == 1
    assert len(r["sospechosos"][0]) == CAP_COMPONENTE + 1


def test_el_grupo_guarda_los_dos_precios():
    r = agrupa([anuncio("a", precio=137000.0, dedupe_key="k"),
                anuncio("b", portal="pisos", precio=145000.0, dedupe_key="k")])
    g = r["grupos"][0]
    assert (g["precio_min"], g["precio_max"]) == (137000.0, 145000.0)


def test_es_estable_pase_lo_que_pase_con_el_orden():
    filas = [anuncio("c", dedupe_key="k"), anuncio("a", dedupe_key="k"),
             anuncio("b", dedupe_key="k")]
    uno = agrupa(filas)
    otro = agrupa(list(reversed(filas)))
    assert uno == otro


def test_representante_el_de_mas_fotos():
    elegido = elige_representante([anuncio("a", n_fotos=2), anuncio("b", n_fotos=9)])
    assert elegido["id"] == "b"


def test_representante_a_igualdad_de_fotos_el_mas_barato():
    elegido = elige_representante([anuncio("a", n_fotos=5, precio=145000.0),
                                   anuncio("b", n_fotos=5, precio=137000.0)])
    assert elegido["id"] == "b"


def test_representante_desempata_por_visto_mas_reciente():
    elegido = elige_representante([
        anuncio("a", n_fotos=5, precio=100.0, last_seen_at="2026-08-01T00:00:00+00:00"),
        anuncio("b", n_fotos=5, precio=100.0, last_seen_at="2026-08-28T00:00:00+00:00"),
    ])
    assert elegido["id"] == "b"


def test_representante_desempata_por_id_para_no_parpadear():
    iguales = [anuncio("b"), anuncio("a")]
    assert elige_representante(iguales)["id"] == "a"


def test_un_anuncio_sin_fecha_no_revienta():
    elegido = elige_representante([anuncio("a", last_seen_at=None),
                                   anuncio("b", last_seen_at="no es una fecha")])
    assert elegido["id"] in ("a", "b")


def test_cuentas_distingue_filas_de_inmuebles():
    r = agrupa([anuncio("a", dedupe_key="k"), anuncio("b", portal="pisos", dedupe_key="k"),
                anuncio("c", portal="pisos", dedupe_key="k")])
    c = cuentas(r, total_filas=10)
    assert c["filas"] == 10
    assert c["grupos"] == 1
    assert c["filas_agrupadas"] == 3
    assert c["filas_ocultas"] == 2
    assert c["inmuebles"] == 8


def test_cuentas_sin_grupos_no_cambia_nada():
    assert cuentas({"grupos": [], "sospechosos": []}, 254379)["inmuebles"] == 254379


def test_claves_de_ordena_por_fuerza():
    a = anuncio("a", raw={"realEstateAdId": "f021c621-73b9-47d8-bde4-2360bc7833b0"},
                primera_foto="https://x.es/f/50842952_4a1e217c8c.jpg", dedupe_key="k")
    assert [c.split("|", 1)[0] for c in claves_de(a)] == [
        "adevinta", "foto", "fichero", "dedupe"]
