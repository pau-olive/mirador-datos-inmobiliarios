#!/usr/bin/env python3
from __future__ import annotations

import argparse
import random
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import config, retirada
from .base import Area, PortalScraper
from .fetch import fetcher_para
from .models import Listing
from .rhythm import plan_portal
from .store import Store, StoreError, ahora_iso


def log(*a):
    print("[%s]" % datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def _termina(scraper, listing, area, operacion, url_doc, vistos):
    listing.url = listing.url or url_doc
    listing.operacion = listing.operacion or operacion
    listing.portal = listing.portal or scraper.portal
    vistos.append(scraper.enrich(listing, area).normalize())


def barre_area(scraper: PortalScraper, fetcher, area: Area, operacion: str,
               limite: int | None, delay: float,
               latido=None) -> tuple[list[Listing], dict]:
    vistos: list[Listing] = []
    urls_vistas: set[str] = set()
    ids_vistos: set[str] = set()
    info = {"paginas": 0, "urls": 0, "anuncios": 0, "fallos": 0, "bloqueado": False}
    info["_latido"] = latido or (lambda: None)

    fetcher = scraper.wrap_fetcher(fetcher)
    scraper.fetcher = fetcher

    try:
        ventanas = scraper.ventanas(area, operacion, fetcher) or [{}]
    except Exception as e:                                   # noqa: BLE001
        log("  ! ventanas %s: %s — se barre la zona entera" % (area, e))
        ventanas = [{}]
    info["ventanas"] = len(ventanas)
    if ventanas and ventanas[0].get("_total_zona") is not None:
        info["total_portal"] = ventanas[0]["_total_zona"]
    if len(ventanas) > 1:
        info["troceada"] = True
        log("  zona partida en %d ventanas (tope del portal: %s)"
            % (len(ventanas), scraper.tope_resultados))

    for ventana in ventanas:
        fin_de_zona = _barre_ventana(scraper, fetcher, area, operacion, limite, delay,
                                     ventana, vistos, urls_vistas, ids_vistos, info)
        if fin_de_zona:
            break

    info["urls"] = len(urls_vistas) or len(ids_vistos)
    info["anuncios"] = len(vistos)
    info.pop("_latido", None)
    if limite is not None and len(vistos) >= limite:
        info["limite_alcanzado"] = True
    return vistos, info


def _barre_ventana(scraper, fetcher, area, operacion, limite, delay, ventana,
                   vistos, urls_vistas, ids_vistos, info) -> bool:
    params = scraper.params_de_ventana(ventana)
    nuevos_ventana: set = set()
    barrenas = 0

    for pagina in range(1, scraper.max_pages + 1):
        url = scraper.search_url(area, operacion, pagina, **params)
        doc = fetcher.get(url)
        info["paginas"] = info.get("paginas", 0) + 1
        try:
            info.get("_latido", lambda: None)()
        except Exception:                                    # noqa: BLE001
            pass
        if pagina == 1 and "total_portal" not in info:
            try:
                total = scraper.total_resultados(doc)
            except Exception:                                # noqa: BLE001
                total = None
            if total is not None:
                info["total_portal"] = total
        if not doc.ok:
            if pagina == 1 and scraper.zona_vacia(doc):
                info["vacia"] = True
                break
            info["error"] = "listado p%d: %s" % (pagina, doc.error)
            if scraper.is_blocked(doc):
                info["bloqueado"] = True
            break
        if scraper.is_blocked(doc):
            info["bloqueado"] = True
            info["error"] = "bloqueado en el listado p%d" % pagina
            break

        try:
            directos = scraper.parse_search_listings(doc)
        except Exception as e:
            info["error"] = "parse_search_listings p%d: %s" % (pagina, e)
            break
        if directos is not None:
            nuevos = 0
            for l in directos:
                if l is None or not getattr(l, "portal_listing_id", ""):
                    info["fallos"] += 1
                    continue
                if l.portal_listing_id in nuevos_ventana:
                    continue
                nuevos_ventana.add(l.portal_listing_id)
                nuevos += 1
                if l.portal_listing_id in ids_vistos:
                    continue
                ids_vistos.add(l.portal_listing_id)
                if limite is not None and len(vistos) >= limite:
                    break
                try:
                    _termina(scraper, l, area, operacion, l.url, vistos)
                except Exception as e:
                    info["fallos"] += 1
                    log("  ! enrich %s: %s" % (l.portal_listing_id, e))
            info["urls"] = len(ids_vistos)
            info["anuncios"] = len(vistos)
            if not nuevos and not scraper.quedan_paginas():
                if not directos:
                    break
                barrenas += 1
                total = info.get("total_portal")
                lejos = total is not None and len(vistos) < total * 0.9
                tope = scraper.paginas_en_blanco if lejos else 1
                if barrenas >= tope:
                    break
            else:
                barrenas = 0
            if limite is not None and len(vistos) >= limite:
                return True
            time.sleep(delay)
            continue

        try:
            urls = [u for u in (scraper.parse_search_page(doc) or []) if u]
        except Exception as e:
            info["error"] = "parse_search_page p%d: %s" % (pagina, e)
            break
        frescas = [u for u in urls if u not in nuevos_ventana]
        if not frescas:
            break
        nuevos_ventana.update(frescas)
        nuevas = [u for u in frescas if u not in urls_vistas]
        urls_vistas.update(nuevas)

        for u in nuevas:
            if limite is not None and len(vistos) >= limite:
                info["urls"] = len(urls_vistas)
                info["anuncios"] = len(vistos)
                return True
            time.sleep(delay + random.uniform(0, delay * 0.4))
            d = fetcher.get(u, referer=url) if not scraper.needs_browser else fetcher.get(u)
            if not d.ok:
                info["fallos"] += 1
                continue
            if scraper.is_blocked(d):
                info["bloqueado"] = True
                info["error"] = "bloqueado en la ficha"
                info["urls"] = len(urls_vistas)
                info["anuncios"] = len(vistos)
                return True
            try:
                l = scraper.parse_listing(d)
            except Exception as e:
                info["fallos"] += 1
                log("  ! parse_listing %s: %s" % (u, e))
                continue
            if l is None:
                info["fallos"] += 1
                continue
            _termina(scraper, l, area, operacion, d.url, vistos)

        time.sleep(delay)

    return bool(info.get("bloqueado"))


def una_tanda(scraper, store: Store, operacion: str, area: Area,
              cfg, limite: int | None) -> dict:
    delay = cfg.delay_s or scraper.delay_s
    log("zona %s (%s/%s, prioridad %d)" % (area.area_slug, scraper.portal, operacion, area.priority))
    zona = "%s/%s" % (operacion, area.area_slug)
    store.heartbeat(scraper.portal, current_area=zona, operacion=operacion)
    inicio = ahora_iso()

    def latido():
        store.heartbeat(scraper.portal, current_area=zona, operacion=operacion)

    fetcher = fetcher_para(scraper, perfil=operacion)
    try:
        listings, info = barre_area(scraper, fetcher, area, operacion, limite, delay,
                                    latido=latido)
    except Exception as e:
        traceback.print_exc()
        store.cierra_area(area, {"error": "%s: %s" % (type(e).__name__, str(e)[:200])}, ok=False)
        return {"anuncios": 0, "error": str(e)[:200]}
    finally:
        getattr(fetcher, "close", lambda: None)()

    res = store.encola_listings(listings, area)
    info.update(res)
    info.pop("errores", None)

    filtro = retirada.ambito(scraper, area)
    if filtro is not None:
        try:
            retira_ambito(scraper, store, operacion, area, listings, info, filtro, inicio)
        except StoreError as e:
            info["sin_retirar"] = "error leyendo el ámbito: %s" % str(e)[:120]
    else:
        completo = not info.get("error")
        declarado = info.get("total_portal")
        if declarado and len(listings) < declarado * 0.9:
            completo = False
            info["sin_retirar"] = "barrido parcial (%d de %d)" % (len(listings), declarado)
        if listings and not info.get("bloqueado") and completo:
            info["delistados"] = store.marca_delistados(
                scraper.portal, operacion, area.municipio,
                [l.portal_listing_id for l in listings], cfg.delist_after)

    ok = not info.get("bloqueado") and not info.get("error")
    store.cierra_area(area, info, ok=ok)
    log("  -> %d anuncios (%d nuevos, %d cambios de precio, %d fallos)%s"
        % (info.get("vistos", 0), info.get("nuevos", 0), info.get("cambios_precio", 0),
           info.get("fallos", 0), "  BLOQUEADO" if info.get("bloqueado") else ""))
    return info


def _fecha(v):
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def retira_ambito(scraper, store: Store, operacion: str, area: Area,
                  listings: list, info: dict, filtro: dict, inicio: str) -> None:
    m = retirada.modo(scraper.portal)
    if m == "0":
        return
    u = retirada.Umbrales.de(scraper)
    previas = list(store.last_result_area(area).get("pasadas_completas") or [])
    activos = store.activos_ambito(scraper.portal, operacion, filtro)
    vistos_ids = {l.portal_listing_id for l in listings}
    ok, motivo = retirada.pasada_completa(
        info, len(vistos_ids), len(activos), u,
        total_fiable=getattr(scraper, "retira_total_fiable", True))
    if not ok:
        info["pasadas_completas"] = []
        info["sin_retirar"] = motivo
        return
    pasadas = ([inicio] + previas)[:retirada.HISTORIAL_PASADAS]
    info["pasadas_completas"] = pasadas
    corte = retirada.corte(pasadas, u.pasadas)
    corte_dt = _fecha(corte)
    candidatos = [f["id"] for f in activos
                  if f.get("portal_listing_id") not in vistos_ids
                  and corte_dt and _fecha(f.get("last_seen_at"))
                  and _fecha(f.get("last_seen_at")) < corte_dt]
    info["retirables"] = len(candidatos)
    si, motivo = retirada.puede_retirar(len(candidatos), len(activos),
                                        len(pasadas), u)
    if not si:
        info["sin_retirar"] = motivo
        return
    if m == "dry":
        info["sin_retirar"] = "dry-run: retiraría %d de %d activos" % (
            len(candidatos), len(activos))
        log("  [retirada dry-run] %s/%s/%s: %d de %d activos"
            % (scraper.portal, operacion, area.area_slug, len(candidatos), len(activos)))
        return
    info["delistados"] = store.retira_ids(candidatos)
    if info["delistados"]:
        log("  retirados %d de %d activos en %s/%s/%s"
            % (info["delistados"], len(activos), scraper.portal, operacion, area.area_slug))


def bucle_continuo(a, fabrica, store: Store, cfg, limite, workers: int) -> int:
    from concurrent.futures import FIRST_COMPLETED, wait

    en_curso: dict = {}

    def _una(area):
        try:
            return una_tanda(fabrica(), store, a.operacion, area, cfg, limite)
        except StoreError as e:
            log("! error de Supabase: %s" % e)
        except Exception as e:                               # noqa: BLE001
            log("! zona %s: %s" % (area, e))
        return {"error": "excepcion"}

    ultimo_ritmo = 0.0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while True:
            espera = 60.0
            libres = workers - len(en_curso)
            if libres > 0:
                if store.esta_pausado(a.portal):
                    if not en_curso:
                        log("portal EN PAUSA (portal_scraper_state.paused). Nada que hacer.")
                    espera = 300
                else:
                    modo, iv, cap, hechos, quedan = plan_portal(a.portal, workers=workers)
                    if modo != "RUN" or iv > 5:
                        if not en_curso:
                            log("%s: %d/%d hechos hoy, duermo %ds" % (modo, hechos, cap, iv))
                            store.heartbeat(a.portal, current_area=None, operacion=a.operacion,
                                            stats={"modo": modo, "hoy": hechos, "cap": cap})
                            store.vuelca()
                        espera = max(5.0, iv)
                    else:
                        ocupadas = set(en_curso.values())
                        try:
                            areas = store.siguiente_areas(a.portal, a.operacion,
                                                          limite=libres + len(ocupadas))
                        except StoreError as e:
                            log("! error de Supabase: %s" % e)
                            areas = []
                        nuevas = [ar for ar in areas if ar.area_slug not in ocupadas][:libres]
                        for ar in nuevas:
                            en_curso[pool.submit(_una, ar)] = ar.area_slug
                        if not nuevas and not en_curso:
                            log("no hay zonas en la cola")
                            espera = 600
                        if time.monotonic() - ultimo_ritmo > 600:
                            ultimo_ritmo = time.monotonic()
                            log("ritmo: %s, %d/%d hoy · %d zona(s) en curso"
                                % (modo, hechos, cap, len(en_curso)))
            if en_curso:
                hechos_f, _ = wait(list(en_curso), timeout=espera,
                                   return_when=FIRST_COMPLETED)
                for f in hechos_f:
                    en_curso.pop(f, None)
            else:
                duerme(store, a.portal, a.operacion, espera)


LATIDO_DORMIDO_S = 600


def duerme(store: Store, portal: str, operacion: str, segundos: float) -> None:
    fin = time.monotonic() + max(0.0, segundos)
    while True:
        queda = fin - time.monotonic()
        if queda <= 0:
            return
        time.sleep(min(queda, LATIDO_DORMIDO_S))
        if fin - time.monotonic() > 1:
            try:
                store.heartbeat(portal, operacion=operacion, forzar=True)
            except Exception:                                # noqa: BLE001
                pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Runner de un scraper de portal")
    ap.add_argument("--portal", required=True,
                    help="idealista|fotocasa|pisos|habitaclia|milanuncios|yaencontre")
    ap.add_argument("--operacion", required=True, choices=("venta", "alquiler"))
    ap.add_argument("--area", help="un area_slug concreto (se salta la cola y el ritmo)")
    ap.add_argument("--limit", type=int, default=None,
                    help="tope de anuncios por zona (por defecto: BATCH del portal)")
    ap.add_argument("--areas", type=int, default=1, help="cuántas zonas en esta ejecución")
    ap.add_argument("--workers", type=int, default=None,
                    help="zonas EN PARALELO (por defecto: WORKERS del portal, o 1)")
    ap.add_argument("--dry-run", action="store_true", help="no escribe nada en Supabase")
    ap.add_argument("--once", action="store_true",
                    help="una tanda y salir, ignorando el ritmo del día")
    ap.add_argument("--loop", action="store_true",
                    help="bucle continuo respetando el ritmo (lo que usa systemd)")
    a = ap.parse_args(argv)

    def fabrica():
        return PortalScraper.get(a.portal)

    scraper = fabrica()
    cfg = config.portal_config(a.portal)
    store = Store(dry_run=a.dry_run)
    limite = a.limit if a.limit is not None else cfg.batch
    workers = a.workers if a.workers is not None else config.workers(a.portal)
    log("%s · %s · %r · %d worker(s)%s"
        % (a.portal, a.operacion, cfg, workers, " · TURBO" if config.turbo(a.portal) else ""))

    while True:
        if store.esta_pausado(a.portal):
            log("portal EN PAUSA (portal_scraper_state.paused). Nada que hacer.")
            if not a.loop:
                return 0
            duerme(store, a.portal, a.operacion, 300)
            continue

        if a.loop and not a.area:
            modo, iv, cap, hechos, quedan = plan_portal(a.portal, workers=workers)
            if modo != "RUN":
                log("%s: %d/%d hechos hoy, duermo %ds" % (modo, hechos, cap, iv))
                store.heartbeat(a.portal, current_area=None, operacion=a.operacion,
                                stats={"modo": modo, "hoy": hechos, "cap": cap})
                duerme(store, a.portal, a.operacion, iv)
                continue

        areas = store.siguiente_areas(a.portal, a.operacion, limite=a.areas,
                                      area_slug=a.area)
        if not areas:
            log("no hay zonas en la cola (¿aplicaste sql/006_seed_portal_scrape_areas.sql?)")
            if not a.loop:
                return 1
            time.sleep(600)
            continue

        if a.loop and not a.area and not a.once and workers > 1 and a.areas > 1:
            return bucle_continuo(a, fabrica, store, cfg, limite, workers)

        resultados = []
        if workers <= 1 or len(areas) <= 1:
            for area in areas:
                try:
                    resultados.append(una_tanda(scraper, store, a.operacion, area, cfg, limite))
                except StoreError as e:
                    log("! error de Supabase: %s" % e)
                    time.sleep(30)
        else:
            def _una(area):
                try:
                    return una_tanda(fabrica(), store, a.operacion, area, cfg, limite)
                except StoreError as e:
                    log("! error de Supabase: %s" % e)
                except Exception as e:                       # noqa: BLE001
                    log("! zona %s: %s" % (area, e))
                return {"error": "excepcion"}

            with ThreadPoolExecutor(max_workers=workers) as pool:
                resultados = list(pool.map(_una, areas))

        if not a.loop or a.once or a.area:
            store.vuelca()
            return 0

        modo, iv, cap, hechos, quedan = plan_portal(a.portal, workers=workers)
        iv = max(iv, config._por_portal(a.portal, "PAUSA_S", 0))
        if resultados and all(r.get("error") for r in resultados):
            iv = max(iv, 300)
        log("ritmo: %s, %d/%d hoy, siguiente en %ds" % (modo, hechos, cap, iv))
        if iv >= 30:
            store.vuelca()
        duerme(store, a.portal, a.operacion, iv)


if __name__ == "__main__":
    sys.exit(main())
