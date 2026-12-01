from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from . import config
from .base import Area
from .models import Listing, a_fecha

TABLA_LISTINGS = "portal_listings"
TABLA_PRECIOS = "portal_listing_prices"
TABLA_AREAS = "portal_scrape_areas"

REINTENTO_APARCADA_H = float(os.environ.get("REINTENTO_APARCADA_H", "24") or 24)
TABLA_ESTADO = "portal_scraper_state"
TABLA_LATIDO = "portal_scraper_latido"
TABLA_REWRITES = "portal_listing_rewrites"
TABLA_HOST = "portal_host_stats"

NO_PISAR = ("first_seen_at", "created_at", "id", "visibilidad")


def ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class StoreError(RuntimeError):
    pass


SUFIJO_FECHA = "_at"


def _fechas_saneadas(fila: dict) -> dict:
    for k, v in list(fila.items()):
        if k.endswith(SUFIJO_FECHA) and v is not None:
            fila[k] = a_fecha(v)
    return fila


def _area_de_slug(slug: str) -> Area:
    return Area(area_slug=slug, municipio=slug.replace("-", " ").title(),
                provincia=None, id=None, priority=50, meta={})


class Store:

    def __init__(self, url: str | None = None, key: str | None = None,
                 dry_run: bool | None = None, timeout: float = 45.0):
        self.url = (url if url is not None else config.SUPABASE_URL).rstrip("/")
        self.key = key if key is not None else config.SUPABASE_SERVICE_ROLE_KEY
        self.dry_run = config.DRY_RUN if dry_run is None else dry_run
        self.timeout = timeout
        self.clave_portales = os.environ.get("MIRADOR_GATEWAY_KEY", "").strip()
        if not self.dry_run and (not self.url or not self.key):
            raise StoreError("faltan SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY "
                             "(o usa dry_run=True)")
        self._cola: list = []
        self._ultimo_volcado: float = time.monotonic()
        self._ultimo_latido: dict = {}
        self._pausa_cache: dict = {}
        self._lock = threading.Lock()


    REQ_S = float(os.environ.get("SUPABASE_REQ_S") or 8.0)
    REINTENTOS = 4

    _caudal = threading.Semaphore(1)
    _siguiente_hueco = [0.0]
    _hueco_lock = threading.Lock()

    @classmethod
    def _espera_turno(cls) -> None:
        if cls.REQ_S <= 0:
            return
        intervalo = 1.0 / cls.REQ_S
        with cls._hueco_lock:
            ahora = time.monotonic()
            objetivo = max(ahora, cls._siguiente_hueco[0])
            cls._siguiente_hueco[0] = objetivo + intervalo
        espera = objetivo - time.monotonic()
        if espera > 0:
            time.sleep(espera)

    PASAJEROS = (408, 409, 425, 429, 500, 502, 503, 504)


    LENTO_S = 3.0
    MUESTRAS_MINIMAS = 5
    FALLOS_SEGUIDOS = 3
    FRENO_S = 30.0
    FRENO_MAX_S = 600.0

    _lat = []
    _fallos = [0]
    _pausa_hasta = [0.0]
    _pausa_actual = [0.0]
    _freno_lock = threading.Lock()

    @classmethod
    def _apunta(cls, segundos: float, fallo: bool) -> None:
        with cls._freno_lock:
            cls._lat.append(segundos)
            del cls._lat[:-20]
            cls._fallos[0] = cls._fallos[0] + 1 if fallo else 0
            media = sum(cls._lat) / len(cls._lat)
            sufre = ((len(cls._lat) >= cls.MUESTRAS_MINIMAS and media > cls.LENTO_S)
                     or cls._fallos[0] >= cls.FALLOS_SEGUIDOS)
            if not sufre:
                if len(cls._lat) >= cls.MUESTRAS_MINIMAS and media <= cls.LENTO_S:
                    cls._pausa_actual[0] = 0.0
                return
            cls._pausa_actual[0] = min(
                cls.FRENO_MAX_S, (cls._pausa_actual[0] or cls.FRENO_S / 2) * 2)
            cls._pausa_hasta[0] = time.monotonic() + cls._pausa_actual[0]
            cls._lat.clear()
            cls._fallos[0] = 0
            print("[freno] la base va lenta (media %.1fs): parando %ds"
                  % (media, cls._pausa_actual[0]), flush=True)

    @classmethod
    def _respeta_freno(cls) -> None:
        while True:
            with cls._freno_lock:
                queda = cls._pausa_hasta[0] - time.monotonic()
            if queda <= 0:
                return
            time.sleep(min(queda, 5.0))

    def _pide(self, metodo: str, path: str, params: dict | None = None,
              body=None, prefer: str | None = None):
        ultimo = None
        for intento in range(self.REINTENTOS):
            self._respeta_freno()
            self._espera_turno()
            t0 = time.monotonic()
            try:
                salida = self._pide_una_vez(metodo, path, params, body, prefer)
                self._apunta(time.monotonic() - t0, fallo=False)
                return salida
            except StoreError as e:
                ultimo = e
                lento = self._merece_reintento(e)
                self._apunta(time.monotonic() - t0, fallo=lento)
                if not lento or intento == self.REINTENTOS - 1:
                    raise
                time.sleep(2 ** intento)
        raise ultimo

    DETERMINISTAS = ("21000", "22007", "22008", "22P02",
                     "23502", "23505", "23514")

    @classmethod
    def _es_determinista(cls, e: "StoreError") -> bool:
        texto = str(e)
        return any('"code":"%s"' % c in texto.replace(" ", "")
                   for c in cls.DETERMINISTAS)

    @classmethod
    def _merece_reintento(cls, e: "StoreError") -> bool:
        texto = str(e)
        if cls._es_determinista(e):
            return False
        if "statement timeout" in texto or "57014" in texto or "40P01" in texto:
            return True
        return any("HTTP %d" % c in texto for c in cls.PASAJEROS)

    def _pide_una_vez(self, metodo: str, path: str, params: dict | None = None,
                      body=None, prefer: str | None = None):
        url = "%s/rest/v1/%s" % (self.url, path)
        if params:
            url += "?" + urllib.parse.urlencode(params, safe=",.*()")
        cab = {
            "apikey": self.key,
            "Authorization": "Bearer " + self.key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.clave_portales:
            cab["X-Gateway-Key"] = self.clave_portales
        if prefer:
            cab["Prefer"] = prefer
        datos = json.dumps(body, default=str).encode() if body is not None else None
        req = urllib.request.Request(url, data=datos, headers=cab, method=metodo)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                crudo = r.read()
        except urllib.error.HTTPError as e:
            detalle = e.read().decode("utf-8", "replace")[:600]
            raise StoreError("%s %s -> HTTP %d: %s" % (metodo, path, e.code, detalle))
        except Exception as e:
            raise StoreError("%s %s -> %s: %s" % (metodo, path, type(e).__name__, str(e)[:200]))
        if not crudo:
            return []
        try:
            return json.loads(crudo)
        except ValueError:
            return []

    def select(self, tabla: str, **params):
        return self._pide("GET", tabla, params=params)


    LOTE_UPSERT = 1000
    LOTE_MINIMO = 100

    VUELCA_FILAS = 2000
    VUELCA_SEGUNDOS = 120.0

    def existente(self, portal: str, listing_ids: Iterable[str]) -> dict:
        ids = [i for i in listing_ids if i]
        if not ids:
            return {}
        fuera = {}
        for i in range(0, len(ids), 500):
            trozo = ids[i:i + 500]
            lista = "(%s)" % ",".join('"%s"' % s.replace('"', '') for s in trozo)
            filas = self.select(
                TABLA_LISTINGS,
                select="id,portal_listing_id,precio,precio_anterior,precio_cambiado_at,first_seen_at,delisted_at",
                portal="eq." + portal,
                portal_listing_id="in." + lista,
                limit=str(len(trozo)),
            )
            for f in filas:
                fuera[f["portal_listing_id"]] = f
        return fuera

    def encola_listings(self, listings: list[Listing], area: Area | None = None) -> dict:
        res = {"vistos": 0, "nuevos": 0, "actualizados": 0, "cambios_precio": 0,
               "invalidos": 0, "errores": [], "encolados": 0}
        for l in listings:
            ok, motivo = l.is_valid()
            if not ok:
                res["invalidos"] += 1
                res["errores"].append("%s: %s" % (l.portal_listing_id or "?", motivo))
                continue
            res["vistos"] += 1
            with self._lock:
                self._cola.append(l)
        with self._lock:
            pendientes = len(self._cola)
            toca = (pendientes >= self.VUELCA_FILAS
                    or (pendientes and time.monotonic() - self._ultimo_volcado
                        >= self.VUELCA_SEGUNDOS))
        res["encolados"] = pendientes
        if toca:
            volcado = self.vuelca(area)
            for k in ("nuevos", "actualizados", "cambios_precio"):
                res[k] = volcado.get(k, 0)
            res["errores"].extend(volcado.get("errores") or [])
        return res

    def vuelca(self, area: Area | None = None) -> dict:
        with self._lock:
            pila, self._cola = self._cola, []
            self._ultimo_volcado = time.monotonic()
        if not pila:
            return {"vistos": 0, "nuevos": 0, "actualizados": 0,
                    "cambios_precio": 0, "invalidos": 0, "duplicados": 0,
                    "descartadas": 0, "errores": []}
        return self.guarda_listings(pila, area)

    def guarda_listings(self, listings: list[Listing], area: Area | None = None) -> dict:
        res = {"vistos": 0, "nuevos": 0, "actualizados": 0, "cambios_precio": 0,
               "invalidos": 0, "duplicados": 0, "descartadas": 0, "errores": []}
        buenos: list[Listing] = []
        for l in listings:
            ok, motivo = l.is_valid()
            if not ok:
                res["invalidos"] += 1
                res["errores"].append("%s: %s" % (l.portal_listing_id or "?", motivo))
                continue
            buenos.append(l)
        if not buenos:
            return res

        unicos: dict = {}
        for l in buenos:
            unicos[(l.portal, l.portal_listing_id)] = l
        res["duplicados"] = len(buenos) - len(unicos)
        buenos = list(unicos.values())
        res["vistos"] = len(buenos)

        portal = buenos[0].portal
        previos = {} if self.dry_run else self.existente(portal, (l.portal_listing_id for l in buenos))

        t = ahora_iso()
        filas = []
        for l in buenos:
            fila = l.to_row()
            prev = previos.get(l.portal_listing_id)
            fila["last_seen_at"] = t
            fila["first_seen_at"] = (prev or {}).get("first_seen_at") or t
            fila["delisted_at"] = None
            antes = None if prev is None else prev.get("precio")
            if antes is not None and l.precio is not None and float(antes) != float(l.precio):
                fila["precio_anterior"] = antes
                fila["precio_cambiado_at"] = t
            else:
                fila["precio_anterior"] = None if prev is None else prev.get("precio_anterior")
                fila["precio_cambiado_at"] = None if prev is None else prev.get("precio_cambiado_at")
            fila.pop("id", None)
            filas.append(_fechas_saneadas(fila))
            if prev is None:
                res["nuevos"] += 1
            else:
                res["actualizados"] += 1

        if self.dry_run:
            print("[dry-run] upsert %d anuncios en %s (%d nuevos)"
                  % (len(filas), TABLA_LISTINGS, res["nuevos"]))
            for f in filas[:3]:
                print("          %s %s %s€ %sm² %s" % (f["portal_listing_id"], f.get("municipio"),
                                                       f.get("precio"), f.get("superficie_construida"),
                                                       f.get("url") or ""))
            return res

        devueltas = []
        descartes: list = []
        for i in range(0, len(filas), self.LOTE_UPSERT):
            devueltas.extend(self._upsert_troceando(filas[i:i + self.LOTE_UPSERT],
                                                    descartes))
        if descartes:
            res["descartadas"] = len(descartes)
            res["errores"].extend("%s: %s" % (pid or "?", motivo)
                                  for pid, motivo in descartes)

        por_id = {d["portal_listing_id"]: d for d in devueltas or []}
        nuevas_precios = []
        for l in buenos:
            d = por_id.get(l.portal_listing_id)
            if not d:
                continue
            if l.precio is None:
                continue
            prev = previos.get(l.portal_listing_id)
            antes = None if prev is None else prev.get("precio")
            if antes is None or float(antes) != float(l.precio):
                nuevas_precios.append({"listing_id": d["id"], "precio": l.precio,
                                       "observed_at": t})
        if nuevas_precios:
            self._pide("POST", TABLA_PRECIOS, body=nuevas_precios,
                       prefer="return=minimal")
            res["cambios_precio"] = len(nuevas_precios)
        return res

    def _upsert_troceando(self, filas: list, descartes: list | None = None) -> list:
        if not filas:
            return []
        try:
            return self._pide(
                "POST", TABLA_LISTINGS,
                params={"on_conflict": "portal,portal_listing_id",
                        "select": "id,portal_listing_id,precio"},
                body=filas,
                prefer="resolution=merge-duplicates,return=representation",
            ) or []
        except StoreError as e:
            texto = str(e)
            demasiado = ("statement timeout" in texto or "57014" in texto
                         or "timed out" in texto or "HTTP 413" in texto
                         or "HTTP 504" in texto)
            mala = self._es_determinista(e)
            if len(filas) == 1:
                if not mala:
                    raise
                pid = filas[0].get("portal_listing_id")
                if descartes is not None:
                    descartes.append((pid, texto[:200]))
                print("[store] fila %s aislada y descartada: %s"
                      % (pid, texto[:160]), flush=True)
                return []
            if not (demasiado or mala):
                raise
            if demasiado and not mala and len(filas) <= self.LOTE_MINIMO:
                raise
            mitad = len(filas) // 2
            return (self._upsert_troceando(filas[:mitad], descartes)
                    + self._upsert_troceando(filas[mitad:], descartes))

    def marca_delistados(self, portal: str, operacion: str, municipio: str,
                         vistos_ids: Iterable[str], delist_after: int = 3,
                         cada_barrido_h: float = 24.0) -> int:
        if self.dry_run:
            print("[dry-run] marcaría delisted en %s/%s/%s los no vistos"
                  % (portal, operacion, municipio))
            return 0
        corte = (datetime.now(timezone.utc)
                 - timedelta(hours=cada_barrido_h * max(1, delist_after))).isoformat()
        params = {
            "portal": "eq." + portal,
            "operacion": "eq." + operacion,
            "municipio": "eq." + municipio,
            "delisted_at": "is.null",
            "last_seen_at": "lt." + corte,
            "select": "id",
        }
        filas = self._pide("PATCH", TABLA_LISTINGS, params=params,
                           body={"delisted_at": ahora_iso()},
                           prefer="return=representation")
        return len(filas or [])

    PAGINA_AMBITO = 1000
    LOTE_RETIRA = 150

    def activos_ambito(self, portal: str, operacion: str, filtro: dict) -> list[dict]:
        if self.dry_run:
            return []
        filas: list = []
        desde = 0
        while True:
            params = {"portal": "eq." + portal, "operacion": "eq." + operacion,
                      "delisted_at": "is.null",
                      "select": "id,portal_listing_id,last_seen_at",
                      "order": "id.asc", "limit": str(self.PAGINA_AMBITO),
                      "offset": str(desde)}
            params.update(filtro or {})
            trozo = self.select(TABLA_LISTINGS, **params) or []
            filas.extend(trozo)
            if len(trozo) < self.PAGINA_AMBITO:
                return filas
            desde += len(trozo)

    def retira_ids(self, ids: list[str]) -> int:
        if self.dry_run or not ids:
            return 0
        hechos = 0
        cuando = ahora_iso()
        for i in range(0, len(ids), self.LOTE_RETIRA):
            trozo = ids[i:i + self.LOTE_RETIRA]
            filas = self._pide("PATCH", TABLA_LISTINGS,
                               params={"id": "in.(%s)" % ",".join(trozo),
                                       "delisted_at": "is.null", "select": "id"},
                               body={"delisted_at": cuando},
                               prefer="return=representation")
            hechos += len(filas or [])
        return hechos

    def last_result_area(self, area: Area) -> dict:
        if self.dry_run or not area.id:
            return {}
        filas = self.select(TABLA_AREAS, id="eq." + area.id, select="last_result")
        return (filas[0].get("last_result") or {}) if filas else {}

    def anuncios_hoy(self, portal: str) -> int:
        if self.dry_run:
            return 0
        hoy = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0,
                                                 microsecond=0).isoformat()
        url = "%s/rest/v1/%s?portal=eq.%s&last_seen_at=gte.%s&select=id" % (
            self.url, TABLA_LISTINGS, portal, urllib.parse.quote(hoy))
        req = urllib.request.Request(url, headers=self._cab_cuenta())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                rango = r.headers.get("Content-Range", "*/0")
        except Exception:
            return 0
        try:
            return int(rango.split("/")[-1])
        except ValueError:
            return 0

    def _cab_cuenta(self) -> dict:
        cab = {"apikey": self.key, "Authorization": "Bearer " + self.key,
               "Prefer": "count=exact", "Range-Unit": "items", "Range": "0-0"}
        if self.clave_portales:
            cab["X-Gateway-Key"] = self.clave_portales
        return cab

    def patch_areas_aparcadas(self, portal: str) -> int:
        if self.dry_run:
            return 0
        filas = self._pide(
            "PATCH", TABLA_AREAS,
            params={"portal": "eq." + portal, "enabled": "is.true",
                    "consecutive_failures": "gte.5", "select": "id"},
            body={"consecutive_failures": 0, "last_scraped_at": None},
            prefer="return=representation")
        return len(filas or [])

    def vistos_desde(self, portal: str, horas: float, operacion: str | None = None) -> int:
        if self.dry_run:
            return 0
        corte = (datetime.now(timezone.utc) - timedelta(hours=horas)).isoformat()
        url = "%s/rest/v1/%s?portal=eq.%s&last_seen_at=gte.%s&select=id" % (
            self.url, TABLA_LISTINGS, portal, urllib.parse.quote(corte))
        if operacion:
            url += "&operacion=eq." + operacion
        req = urllib.request.Request(url, headers=self._cab_cuenta())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                rango = r.headers.get("Content-Range", "*/0")
        except Exception:
            return -1
        try:
            return int(rango.split("/")[-1])
        except ValueError:
            return -1


    COLS_AREA = "id,area_slug,municipio,provincia,codigo_ine,priority"

    def siguiente_areas(self, portal: str, operacion: str, limite: int = 1,
                        area_slug: str | None = None) -> list[Area]:
        if self.dry_run and area_slug and not (self.url and self.key):
            return [_area_de_slug(area_slug)]
        params = {
            "portal": "eq." + portal,
            "operacion": "eq." + operacion,
            "enabled": "is.true",
            "select": self.COLS_AREA + ",portal_meta",
            "order": "last_scraped_at.asc.nullsfirst,priority.desc",
            "limit": str(limite),
        }
        if area_slug:
            params["area_slug"] = "eq." + area_slug
            params.pop("order", None)
        else:
            corte = (datetime.now(timezone.utc)
                     - timedelta(hours=REINTENTO_APARCADA_H)).isoformat()
            params["or"] = "(consecutive_failures.lt.5,last_scraped_at.is.null,"\
                           "last_scraped_at.lt.%s)" % corte
        try:
            filas = self.select(TABLA_AREAS, **params)
        except StoreError:
            try:
                params["select"] = self.COLS_AREA
                filas = self.select(TABLA_AREAS, **params)
            except StoreError:
                if not (self.dry_run and area_slug):
                    raise
                filas = []
        if not filas and self.dry_run and area_slug:
            return [_area_de_slug(area_slug)]
        return [Area(area_slug=f["area_slug"], municipio=f["municipio"],
                     provincia=f.get("provincia"), codigo_ine=f.get("codigo_ine"),
                     id=f.get("id"), priority=f.get("priority", 50),
                     meta=f.get("portal_meta") or {}) for f in filas]

    def upsert_areas(self, filas: list[dict], lote: int = 500) -> int:
        if not filas:
            return 0
        claves = set()
        for f in filas:
            claves.update(f.keys())
        normalizadas = [{k: f.get(k) for k in sorted(claves)} for f in filas]

        if self.dry_run:
            print("[dry-run] upsert %d zonas en %s" % (len(normalizadas), TABLA_AREAS))
            return len(normalizadas)

        hechas = 0
        for i in range(0, len(normalizadas), lote):
            trozo = normalizadas[i:i + lote]
            self._pide(
                "POST", TABLA_AREAS,
                params={"on_conflict": "portal,operacion,area_slug"},
                body=trozo,
                prefer="resolution=merge-duplicates,return=minimal",
            )
            hechas += len(trozo)
        return hechas

    def cierra_area(self, area: Area, resultado: dict, ok: bool = True) -> None:
        if self.dry_run or not area.id:
            print("[dry-run] cerraría zona %s -> %s" % (area, resultado))
            return
        cuerpo = {"last_scraped_at": ahora_iso(), "last_result": resultado}
        if ok:
            cuerpo["consecutive_failures"] = 0
            self._pide("PATCH", TABLA_AREAS, params={"id": "eq." + area.id},
                       body=cuerpo, prefer="return=minimal")
        else:
            actual = self.select(TABLA_AREAS, id="eq." + area.id,
                                 select="consecutive_failures")
            n = (actual[0]["consecutive_failures"] if actual else 0) + 1
            cuerpo["consecutive_failures"] = n
            self._pide("PATCH", TABLA_AREAS, params={"id": "eq." + area.id},
                       body=cuerpo, prefer="return=minimal")


    def estado(self, portal: str) -> dict:
        if self.dry_run:
            return {"portal": portal, "paused": False, "stats": {}}
        filas = self.select(TABLA_ESTADO, portal="eq." + portal, select="*", limit="1")
        return filas[0] if filas else {"portal": portal, "paused": False, "stats": {}}

    PAUSA_CADA_S = 20.0

    def esta_pausado(self, portal: str) -> bool:
        ahora = time.monotonic()
        with self._lock:
            visto, cuando = self._pausa_cache.get(portal, (None, 0.0))
            if visto is not None and ahora - cuando < self.PAUSA_CADA_S:
                return visto
        pausado = bool(self.estado(portal).get("paused"))
        with self._lock:
            self._pausa_cache[portal] = (pausado, ahora)
        return pausado

    HEARTBEAT_CADA_S = 30.0

    _latido_op_parado_hasta = 0.0
    LATIDO_OP_REINTENTO_S = 600.0

    def heartbeat(self, portal: str, current_area: str | None = None,
                  stats: dict | None = None, forzar: bool = False,
                  operacion: str | None = None) -> None:
        if self.dry_run:
            return
        ahora = time.monotonic()
        clave = (portal, operacion)
        with self._lock:
            if not forzar and stats is None:
                ultimo = self._ultimo_latido.get(clave, 0.0)
                if ahora - ultimo < self.HEARTBEAT_CADA_S:
                    return
            self._ultimo_latido[clave] = ahora
        cuerpo = {"portal": portal, "last_heartbeat": ahora_iso()}
        if current_area is not None:
            cuerpo["current_area"] = current_area
        if stats is not None:
            cuerpo["stats"] = stats
        self._pide("POST", TABLA_ESTADO, params={"on_conflict": "portal"},
                   body=[cuerpo],
                   prefer="resolution=merge-duplicates,return=minimal")
        if operacion and time.monotonic() >= Store._latido_op_parado_hasta:
            try:
                self._pide("POST", TABLA_LATIDO, params={"on_conflict": "portal,operacion"},
                           body=[dict(cuerpo, operacion=operacion)],
                           prefer="resolution=merge-duplicates,return=minimal")
            except StoreError as e:
                if "HTTP 404" in str(e) or "PGRST205" in str(e) or "42P01" in str(e):
                    Store._latido_op_parado_hasta = time.monotonic() + self.LATIDO_OP_REINTENTO_S
                else:
                    raise

    def estado_operacion(self, portal: str, operacion: str) -> dict:
        e = self.estado(portal)
        if self.dry_run or not operacion:
            return e
        try:
            filas = self.select(TABLA_LATIDO, portal="eq." + portal,
                                operacion="eq." + operacion, select="*", limit="1")
        except StoreError:
            filas = []
        if filas:
            fila = dict(filas[0])
            fila["paused"] = e.get("paused")
            fila["_fuente"] = "operacion"
            return fila
        return dict(e, _fuente="portal")


    DIAS_HOST = 7

    def guarda_host_stats(self, fila: dict) -> None:
        if self.dry_run:
            print("[dry-run] host %s carga=%s ram=%s/%s scrapers=%s" % (
                fila.get("host"), fila.get("carga_1"), fila.get("ram_usada_mb"),
                fila.get("ram_total_mb"), fila.get("scrapers")))
            return
        self._pide("POST", TABLA_HOST, body=[fila], prefer="return=minimal")

    def purga_host_stats(self, dias: int | None = None) -> None:
        dias = self.DIAS_HOST if dias is None else dias
        corte = (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat()
        if self.dry_run:
            print("[dry-run] purga host_stats < %s" % corte)
            return
        self._pide("DELETE", TABLA_HOST, params={"medido_at": "lt." + corte},
                   prefer="return=minimal")


    def listings_sin_rewrite(self, limite: int = 20, portal: str | None = None) -> list[dict]:
        params = {
            "select": ("id,portal,url,operacion,tipo_inmueble,titulo,descripcion,precio,"
                       "precio_m2,superficie_construida,superficie_util,habitaciones,banos,"
                       "planta,ascensor,garaje,terraza,piscina,estado_conservacion,"
                       "ano_construccion,certificado_energetico,barrio,municipio,provincia,"
                       "anunciante_tipo,portal_listing_rewrites!left(listing_id)"),
            "portal_listing_rewrites": "is.null",
            "delisted_at": "is.null",
            "order": "last_seen_at.desc",
            "limit": str(limite),
        }
        if portal:
            params["portal"] = "eq." + portal
        return self.select(TABLA_LISTINGS, **params)

    def guarda_rewrite(self, fila: dict) -> None:
        if self.dry_run:
            print("[dry-run] rewrite %s: %s" % (fila.get("listing_id"), fila.get("titulo_ia")))
            return
        self._pide("POST", TABLA_REWRITES, params={"on_conflict": "listing_id"},
                   body=[fila], prefer="resolution=merge-duplicates,return=minimal")
