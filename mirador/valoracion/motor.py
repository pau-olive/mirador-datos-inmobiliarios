from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

from . import coeficientes as C
from . import saneo
from .modelo import Comparable, ComparableUsado, Inmueble, Valoracion
from .rejilla import Rejilla, distancia_km


ESCALERA = (
    (0.5, "vecindario"),
    (1.0, "vecindario"),
    (2.0, "zona"),
    (5.0, "zona"),
    (10.0, "comarca"),
    (25.0, "municipio"),
    (60.0, "provincia"),
)

MIN_COMPARABLES = 8

BANDAS_SUPERFICIE = ((0.95, 1.06), (0.85, 1.18), (0.70, 1.45), (0.40, 2.6))

MAX_COMPARABLES = 40

EXP_DISTANCIA = 2.0
DIST_SUELO_KM = 0.08

GEMELO_DIST_KM = 0.15

AJUSTE_MAX = 1.35

N_PARA_PENDIENTE_PROPIA = 25

PENDIENTE_MIN, PENDIENTE_MAX = 0.25, 1.05

Z_HORQUILLA = 1.2816

CALIBRA_HORQUILLA = 1.0


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


class Motor:

    def __init__(self, comparables: Sequence[Comparable], lado_km: float = 1.0):
        self.comparables = list(comparables)
        self.por_cubo: dict = {}
        for c in self.comparables:
            self.por_cubo.setdefault(c.cubo, []).append(c)
        self.rejillas = {k: Rejilla(v, lado_km) for k, v in self.por_cubo.items()}


    @staticmethod
    def _factor(obj: Inmueble, c: Comparable) -> tuple:
        det = {}
        f = 1.0
        ft = C.FACTOR_TIPO.get(saneo.clave_texto(obj.tipo))
        fc = C.FACTOR_TIPO.get(saneo.clave_texto(c.tipo))
        if ft and fc:
            det["tipo"] = ft / fc
            f *= det["tipo"]
        if obj.ascensor is not None and c.ascensor is not None and obj.ascensor != c.ascensor:
            det["ascensor"] = C.FACTOR_ASCENSOR[bool(obj.ascensor)] / C.FACTOR_ASCENSOR[bool(c.ascensor)]
            f *= det["ascensor"]
        if obj.banos is not None and c.banos is not None:
            d = max(-2, min(2, int(obj.banos) - int(c.banos)))
            if d:
                det["banos"] = C.FACTOR_BANO ** d
                f *= det["banos"]
        f = max(1.0 / AJUSTE_MAX, min(AJUSTE_MAX, f))
        return f, det


    def _busca(self, obj: Inmueble, cubo: str, sup: float, excluir=None):
        rej = self.rejillas.get(cubo)
        if rej is None:
            return [], None, None, 0
        pts = rej.puntos
        n_cand_max = 0
        for radio, nivel in ESCALERA:
            crudos = rej.cerca(obj.lat, obj.lon, radio)
            if not crudos:
                continue
            if excluir:
                crudos = [(i, d) for i, d in crudos if pts[i].id not in excluir]
            n_cand_max = max(n_cand_max, len(crudos))
            for lo, hi in BANDAS_SUPERFICIE:
                sel = [(pts[i], d) for i, d in crudos
                       if sup * lo <= pts[i].m2 <= sup * hi]
                if len(sel) >= MIN_COMPARABLES:
                    sel.sort(key=lambda t: t[1])
                    return sel[:MAX_COMPARABLES], radio, nivel, n_cand_max
        return [], None, None, n_cand_max


    @staticmethod
    def _recta(xs, ys, ws):
        sw = sum(ws)
        mx = sum(w * x for w, x in zip(ws, xs)) / sw
        my = sum(w * y for w, y in zip(ws, ys)) / sw
        sxx = sum(w * (x - mx) ** 2 for w, x in zip(ws, xs))
        sxy = sum(w * (x - mx) * (y - my) for w, x, y in zip(ws, xs, ys))
        b = C.ELASTICIDAD_SUPERFICIE
        if sxx > 1e-9:
            b_local = sxy / sxx
            n = len(xs)
            lam = min(1.0, max(0.0, (n - MIN_COMPARABLES) / float(N_PARA_PENDIENTE_PROPIA)))
            b = lam * b_local + (1 - lam) * C.ELASTICIDAD_SUPERFICIE
        b = max(PENDIENTE_MIN, min(PENDIENTE_MAX, b))
        a = my - b * mx
        return a, b


    def valora(self, obj: Inmueble, excluir: Optional[set] = None) -> Valoracion:
        v = Valoracion(ok=False, version_motor=C.VERSION)
        sup = _num(obj.superficie)
        lat, lon = _num(obj.lat), _num(obj.lon)
        if lat is None or lon is None:
            v.motivo = "sin coordenadas"
            return v
        if not (27 <= lat <= 44 and -19 <= lon <= 5):
            v.motivo = "coordenadas fuera de España"
            return v
        cubo = saneo.cubo(obj.tipo)
        if cubo == "otro":
            v.motivo = f"tipo no valorable por comparables: {obj.tipo!r}"
            return v
        if cubo == "garaje":
            return self._valora_garaje(obj, v)
        if not saneo.superficie_valida(sup):
            v.motivo = (f"superficie fuera de rango ({sup} m²): por debajo de "
                        f"{saneo.SUP_MIN} no es una vivienda y por encima de "
                        f"{saneo.SUP_MAX} es la finca entera")
            return v

        sel, radio, nivel, n_cand = self._busca(obj, cubo, sup, excluir)
        v.n_candidatos = n_cand
        if not sel:
            v.motivo = (f"no hay {MIN_COMPARABLES} comparables de tipo {cubo} y "
                        f"tamaño parecido ni abriendo a {ESCALERA[-1][0]:.0f} km")
            return v

        xs, ys, ws, usados = [], [], [], []
        for c, km in sel:
            f, det = self._factor(obj, c)
            precio_hom = c.precio * f
            xs.append(math.log(c.m2))
            ys.append(math.log(precio_hom))
            w = 1.0 / (km + DIST_SUELO_KM) ** EXP_DISTANCIA
            w *= 1.0 / (1.0 + abs(math.log(c.m2 / sup)))
            ws.append(w)
            usados.append((c, km, f, precio_hom, det))

        a, b = self._recta(xs, ys, ws)
        pred_log = a + b * math.log(sup)

        sw = sum(ws)
        res2 = sum(w * (y - (a + b * x)) ** 2 for w, x, y in zip(ws, xs, ys)) / sw
        gl = max(1.0, len(xs) - 2)
        sd = math.sqrt(res2 * len(xs) / gl)
        sd = max(sd, C.DISPERSION_IRREDUCIBLE_LOG * 0.55)
        sd_pred = CALIBRA_HORQUILLA * sd * math.sqrt(1.0 + 1.0 / len(xs))

        valor_viv = math.exp(pred_log)
        v.eur_m2 = valor_viv / sup
        if valor_viv > saneo.VALOR_MAX:
            v.motivo = (f"estimación de {valor_viv:,.0f} € por encima del tope de "
                        f"{saneo.VALOR_MAX:,.0f} €: un motor de comparables no "
                        f"tiene comparables para eso")
            return v

        extras = self._extras(obj, lat, lon)
        v.valor_vivienda = round(valor_viv)
        v.valor_extras = round(extras)
        v.valor = round(valor_viv + extras)
        v.minimo = round(math.exp(pred_log - Z_HORQUILLA * sd_pred) + extras)
        v.maximo = round(math.exp(pred_log + Z_HORQUILLA * sd_pred) + extras)

        dists = sorted(km for _, km in sel)
        v.nivel = nivel
        v.radio_m = int(radio * 1000)
        v.n_comparables = len(sel)
        v.distancia_mediana_m = int(dists[len(dists) // 2] * 1000)
        eur = sorted(p / c.m2 for c, _, _, p, _ in usados)
        q1, q3 = eur[len(eur) // 4], eur[(3 * len(eur)) // 4]
        med = eur[len(eur) // 2]
        v.dispersion_pct = round((q3 - q1) / med * 100, 1) if med else None

        wmax = max(ws) or 1.0
        v.comparables = [
            ComparableUsado(
                id=c.id, portal=c.portal, url=c.url, distancia_m=int(km * 1000),
                precio=c.precio, m2=c.m2, eur_m2=round(c.precio / c.m2, 1),
                eur_m2_homogeneizado=round(p / c.m2, 1), tipo=c.tipo,
                peso=round(w / wmax, 4), habitaciones=c.habitaciones, estado=c.estado,
            )
            for (c, km, f, p, det), w in zip(usados, ws)
        ]
        v.ajustes = {"pendiente_superficie": round(b, 4),
                     "elasticidad_nacional": C.ELASTICIDAD_SUPERFICIE,
                     "sd_log": round(sd, 4)}
        v.calidad, v.confianza = self._calidad(v)
        v.avisos = self._avisos(obj, v)
        v.ok = True
        return v


    def _valora_garaje(self, obj: Inmueble, v: Valoracion) -> Valoracion:
        rej = self.rejillas.get("garaje")
        if rej is None:
            v.motivo = "no hay base de garajes"
            return v
        pts = rej.puntos
        for radio, nivel in ESCALERA:
            crudos = rej.cerca(obj.lat, obj.lon, radio)
            if len(crudos) < MIN_COMPARABLES:
                continue
            crudos.sort(key=lambda t: t[1])
            crudos = crudos[:MAX_COMPARABLES]
            ws = [1.0 / (d + DIST_SUELO_KM) ** EXP_DISTANCIA for _, d in crudos]
            ys = [math.log(pts[i].precio) for i, _ in crudos]
            sw = sum(ws)
            mu = sum(w * y for w, y in zip(ws, ys)) / sw
            sd = math.sqrt(max(1e-6, sum(w * (y - mu) ** 2 for w, y in zip(ws, ys)) / sw))
            plazas = max(1, int(obj.plazas_garaje) or 1)
            unidad = math.exp(mu)
            v.ok = True
            v.nivel, v.radio_m = nivel, int(radio * 1000)
            v.n_comparables = len(crudos)
            v.distancia_mediana_m = int(crudos[len(crudos) // 2][1] * 1000)
            v.valor_vivienda = round(unidad * plazas)
            v.valor_extras = 0
            v.valor = v.valor_vivienda
            v.eur_m2 = None
            v.minimo = round(math.exp(mu - Z_HORQUILLA * sd) * plazas)
            v.maximo = round(math.exp(mu + Z_HORQUILLA * sd) * plazas)
            v.comparables = [
                ComparableUsado(id=pts[i].id, portal=pts[i].portal, url=pts[i].url,
                                distancia_m=int(d * 1000), precio=pts[i].precio,
                                m2=pts[i].m2, eur_m2=0.0, eur_m2_homogeneizado=0.0,
                                tipo=pts[i].tipo, peso=1.0)
                for i, d in crudos]
            v.avisos.append("valorado por PLAZA, no por m²")
            v.calidad, v.confianza = self._calidad(v)
            return v
        v.motivo = "no hay comparables de garaje ni a 60 km"
        return v


    def _extras(self, obj: Inmueble, lat: float, lon: float) -> float:
        n = int(obj.plazas_garaje or 0) + int(obj.trasteros or 0)
        if n <= 0:
            return 0.0
        rej = self.rejillas.get("garaje")
        if rej is None:
            return 0.0
        for radio, _ in ESCALERA:
            crudos = rej.cerca(lat, lon, radio)
            if len(crudos) >= MIN_COMPARABLES:
                pr = sorted(rej.puntos[i].precio for i, _ in crudos)
                return pr[len(pr) // 2] * n
        return 0.0


    @staticmethod
    def _calidad(v: Valoracion) -> tuple:
        n = v.n_comparables
        d = v.distancia_mediana_m or 99999
        disp = v.dispersion_pct if v.dispersion_pct is not None else 60.0
        s_n = min(1.0, n / 25.0)
        s_d = 1.0 if d <= 400 else (0.7 if d <= 1200 else (0.4 if d <= 5000 else 0.15))
        s_p = 1.0 if disp <= 30 else (0.7 if disp <= 50 else (0.4 if disp <= 80 else 0.2))
        conf = round(s_n * 0.3 + s_d * 0.45 + s_p * 0.25, 3)
        if v.nivel in ("vecindario",) and conf >= 0.72:
            cal = "alta"
        elif conf >= 0.5:
            cal = "media"
        else:
            cal = "baja"
        return cal, conf

    @staticmethod
    def _avisos(obj: Inmueble, v: Valoracion) -> list:
        av = list(v.avisos)
        av.append("valor de OFERTA (lo que se pide en los portales), no de cierre")
        if v.nivel not in ("vecindario",):
            av.append(f"sin comparables en el vecindario: se ha bajado al nivel «{v.nivel}» "
                      f"({v.radio_m} m)")
        if v.n_comparables < 12:
            av.append(f"muestra corta: solo {v.n_comparables} comparables")
        if (v.dispersion_pct or 0) > 60:
            av.append(f"la zona es muy dispersa (IQR {v.dispersion_pct}% del precio "
                      f"mediano): la horquilla es ancha porque el mercado lo es")
        if obj.estado:
            av.append("el estado de conservación NO se ha aplicado: medido sobre los "
                      "portales, no mueve el precio (ver coeficientes.FACTOR_ESTADO)")
        if obj.banos is None:
            av.append("sin número de baños: es el segundo rasgo más importante tras "
                      "los metros y no se ha podido ajustar")
        return av
