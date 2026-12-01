import pytest

from mirador.rhythm import IV_MIN, plan, plan_portal, segundos_del_dia

H = 3600


def simula(cap, workers, start_h, end_h, tanda_s, corte=None, arranque_h=None):
    start_s, end_s = start_h * H, end_h * H
    t = (arranque_h if arranque_h is not None else start_h) * H
    used = 0
    max_adelanto = 0.0
    vueltas = 0
    while t < end_s and used < cap and vueltas < 200000:
        vueltas += 1
        if corte and corte[0] <= t < corte[1]:
            t = corte[1]
            continue
        modo, iv = plan(t, used, cap, workers, start_s, end_s)
        if modo != "RUN":
            t += iv
            continue
        t += tanda_s
        used = min(cap, used + workers)
        objetivo = cap * max(0.0, min(1.0, (t - start_s) / float(end_s - start_s)))
        max_adelanto = max(max_adelanto, used - objetivo)
        _, iv = plan(t, used, cap, workers, start_s, end_s)
        t += iv
    return used, max_adelanto


def techo(horas, tanda_s, workers, cap):
    return min(cap, int((horas * H) / (tanda_s + IV_MIN)) * workers)


@pytest.mark.parametrize("tanda", [30, 95, 150, 300, 310, 420])
def test_dia_normal_gasta_la_cuota(tanda):
    used, _ = simula(400, 3, 9, 23, tanda)
    assert used >= techo(14, tanda, 3, 400) - 3


@pytest.mark.parametrize("workers", [1, 2, 3, 5, 8])
def test_no_se_adelanta_a_la_recta(workers):
    _, adelanto = simula(400, workers, 9, 23, 95)
    assert adelanto <= workers + 0.5


@pytest.mark.parametrize("ini,fin", [(9, 13), (9, 17), (12, 20), (9, 21)])
def test_se_recupera_de_un_corte(ini, fin):
    used, _ = simula(400, 3, 9, 23, 95, corte=(ini * H, fin * H))
    assert used >= techo(23 - fin, 95, 3, 400) - 3


@pytest.mark.parametrize("h", [9, 12, 15, 18, 21, 22])
def test_arranque_a_media_franja(h):
    used, _ = simula(400, 3, 9, 23, 95, arranque_h=h)
    assert used >= techo(23 - h, 95, 3, 400) - 3


@pytest.mark.parametrize("nombre,args", [
    ("cap 0",            (12 * H, 0, 0, 3, 9 * H, 23 * H)),
    ("cap negativo",     (12 * H, 0, -5, 3, 9 * H, 23 * H)),
    ("used > cap",       (12 * H, 500, 400, 3, 9 * H, 23 * H)),
    ("used negativo",    (12 * H, -3, 400, 3, 9 * H, 23 * H)),
    ("workers 0",        (12 * H, 10, 400, 0, 9 * H, 23 * H)),
    ("workers enorme",   (12 * H, 10, 400, 999, 9 * H, 23 * H)),
    ("franja invertida", (12 * H, 10, 400, 3, 23 * H, 9 * H)),
    ("franja de 0s",     (12 * H, 10, 400, 3, 12 * H, 12 * H)),
    ("medianoche",       (0, 0, 400, 3, 9 * H, 23 * H)),
    ("justo al abrir",   (9 * H, 0, 400, 3, 9 * H, 23 * H)),
    ("justo al cerrar",  (23 * H, 399, 400, 3, 9 * H, 23 * H)),
    ("un segundo antes", (23 * H - 1, 399, 400, 3, 9 * H, 23 * H)),
    ("franja 24h",       (12 * H, 10, 400, 3, 0, 24 * H)),
])
def test_limites_no_revientan(nombre, args):
    modo, iv = plan(*args)
    assert modo in ("RUN", "IDLE_OUT", "IDLE_DONE"), nombre
    assert 0 <= iv <= 3600, nombre
    assert iv == iv, nombre


@pytest.mark.parametrize("cap", [6000, 4000, 3000, 600, 60])
def test_el_dia_cuadra_con_el_cupo(cap):
    used, _ = simula(cap, 3, 9, 23, 95)
    assert used >= techo(14, 95, 3, cap) - 3


def test_fuera_de_franja_duerme_sin_trabajar():
    assert plan(3 * H, 0, 400, 1, 9 * H, 23 * H)[0] == "IDLE_OUT"
    assert plan(23.5 * H, 10, 400, 1, 9 * H, 23 * H)[0] == "IDLE_OUT"


def test_cuota_agotada_duerme_media_hora():
    modo, iv = plan(12 * H, 400, 400, 1, 9 * H, 23 * H)
    assert modo == "IDLE_DONE" and iv == 1800


def test_franja_de_24h_nunca_cierra():
    assert plan(0, 0, 1000, 1, 0, 24 * H)[0] == "RUN"
    assert plan(23.9 * H, 10, 1000, 1, 0, 24 * H)[0] == "RUN"


def test_segundos_del_dia():
    from datetime import datetime
    assert segundos_del_dia(datetime(2026, 8, 26, 0, 0, 0)) == 0
    assert segundos_del_dia(datetime(2026, 8, 26, 9, 30, 0)) == 9.5 * H


def test_plan_portal_usa_la_config_del_portal(monkeypatch):
    from datetime import datetime

    monkeypatch.setenv("FOTOCASA_DAILY_CAP", "1234")
    monkeypatch.setenv("FOTOCASA_WORK_START", "10")
    monkeypatch.setenv("FOTOCASA_WORK_END", "20")
    modo, iv, cap, used, quedan = plan_portal(
        "fotocasa", used=0, ahora=datetime(2026, 8, 26, 12, 0, 0))
    assert cap == 1234 and quedan == 1234 and modo == "RUN"

    modo, iv, cap, used, quedan = plan_portal(
        "fotocasa", used=0, ahora=datetime(2026, 8, 26, 8, 0, 0))
    assert modo == "IDLE_OUT" and iv == 1800


def test_portales_distintos_tienen_cupos_distintos(monkeypatch):
    from datetime import datetime
    monkeypatch.setenv("DAILY_CAP", "100")
    monkeypatch.setenv("PISOS_DAILY_CAP", "9000")
    ahora = datetime(2026, 8, 26, 12, 0, 0)
    assert plan_portal("pisos", used=0, ahora=ahora)[2] == 9000
    assert plan_portal("habitaclia", used=0, ahora=ahora)[2] == 100


def test_en_turbo_no_se_cuenta_nada(monkeypatch):
    import mirador.rhythm as R
    from mirador import config

    llamadas = []

    class StoreEspia:
        def anuncios_hoy(self, portal):
            llamadas.append(portal)
            return 0

    monkeypatch.setattr("mirador.store.Store", lambda *a, **k: StoreEspia())
    monkeypatch.setattr(config, "turbo", lambda portal: True)

    modo, iv, cap, used, quedan = R.plan_portal("fotocasa")
    assert modo == "RUN"
    assert llamadas == []

    monkeypatch.setattr(config, "turbo", lambda portal: False)
    R.plan_portal("fotocasa")
    assert llamadas == ["fotocasa"]
