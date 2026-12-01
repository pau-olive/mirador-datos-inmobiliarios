"""Descarga de páginas: un cliente HTTP educado.

- Se identifica con un User-Agent configurable (`MIRADOR_USER_AGENT`).
- Respeta robots.txt (`MIRADOR_RESPETA_ROBOTS=1` por defecto).
- Limita el caudal con un `RateLimiter` compartido por proceso, de modo que
  subir el número de workers no multiplica las peticiones por segundo.
- Reintenta con espera exponencial y obedece `Retry-After` en los 429.

No incluye proxies, rotación de identidades ni navegadores "sigilosos": si un
sitio pone un muro antibot, la respuesta correcta es parar, no saltárselo.
"""
from __future__ import annotations

import random
import threading
import time
import urllib.parse
import urllib.robotparser
from dataclasses import dataclass, field

from . import config


@dataclass
class Documento:
    """Lo que devuelve cualquier fetcher: el HTML y cómo fue la petición."""
    url: str
    html: str = ""
    status: int = 0
    ok: bool = False
    error: str = ""
    page: object = None
    meta: dict = field(default_factory=dict)

    def __bool__(self):
        return self.ok


_LIMITADORES: dict = {}
_LIMITADORES_LOCK = threading.Lock()


def limitador_compartido(nombre: str, por_segundo: float | None) -> "RateLimiter":
    """Un limitador por (nombre, caudal) y por proceso, compartido entre hilos."""
    clave = "%s@%s" % (nombre, por_segundo)
    with _LIMITADORES_LOCK:
        lim = _LIMITADORES.get(clave)
        if lim is None:
            lim = RateLimiter(por_segundo)
            _LIMITADORES[clave] = lim
        return lim


class RateLimiter:
    """Reparte las peticiones a intervalos fijos. `penaliza` aplaza la siguiente."""

    def __init__(self, por_segundo: float | None):
        self.intervalo = (1.0 / por_segundo) if por_segundo and por_segundo > 0 else 0.0
        self._siguiente = 0.0
        self._lock = threading.Lock()

    def espera(self) -> float:
        if not self.intervalo:
            return 0.0
        with self._lock:
            ahora = time.monotonic()
            objetivo = max(ahora, self._siguiente)
            self._siguiente = objetivo + self.intervalo
        dormir = objetivo - ahora
        if dormir > 0:
            time.sleep(dormir)
        return max(0.0, dormir)

    def penaliza(self, segundos: float) -> None:
        with self._lock:
            self._siguiente = max(self._siguiente, time.monotonic() + segundos)


class Robots:
    """Caché de robots.txt por host. Si no se puede leer, se permite (como hacen los buscadores)."""

    def __init__(self, user_agent: str):
        self.ua = user_agent
        self._cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._lock = threading.Lock()

    def permite(self, url: str) -> bool:
        p = urllib.parse.urlsplit(url)
        base = "%s://%s" % (p.scheme, p.netloc)
        with self._lock:
            if base not in self._cache:
                rp = urllib.robotparser.RobotFileParser(base + "/robots.txt")
                try:
                    rp.read()
                except Exception:
                    rp = None
                self._cache[base] = rp
            rp = self._cache[base]
        return True if rp is None else rp.can_fetch(self.ua, url)


class HttpFetcher:
    """Cliente httpx con reintentos, `Retry-After` y robots.txt."""

    def __init__(self, timeout: float | None = None, retries: int | None = None,
                 keep_hosts: tuple = (), respeta_robots: bool | None = None):
        import httpx

        self.timeout = timeout if timeout is not None else config.HTTP_TIMEOUT
        self.retries = retries if retries is not None else config.HTTP_RETRIES
        self.ua = config.USER_AGENT
        respeta = config.RESPETA_ROBOTS if respeta_robots is None else respeta_robots
        self.robots = Robots(self.ua) if respeta else None
        self._c = httpx.Client(timeout=self.timeout, follow_redirects=True,
                               headers=self._headers())

    def _headers(self) -> dict:
        return {
            "User-Agent": self.ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.4",
        }

    def get(self, url: str, referer: str | None = None) -> Documento:
        if self.robots and not self.robots.permite(url):
            return Documento(url=url, ok=False, status=0, error="bloqueado por robots.txt")
        espera = 1.5
        ultimo = ""
        for intento in range(self.retries + 1):
            try:
                h = {"Referer": referer} if referer else None
                r = self._c.get(url, headers=h)
                if r.status_code < 400:
                    return Documento(url=str(r.url), html=r.text, status=r.status_code, ok=True)
                ultimo = "HTTP %d" % r.status_code
                if r.status_code in (404, 410, 403):
                    return Documento(url=url, html=r.text, status=r.status_code,
                                     ok=False, error=ultimo)
                if r.status_code == 429:
                    ra = r.headers.get("Retry-After", "")
                    espera = max(espera, float(ra) if ra.isdigit() else espera)
            except Exception as e:
                ultimo = "%s: %s" % (type(e).__name__, str(e)[:120])
            if intento < self.retries:
                time.sleep(espera + random.uniform(0, espera * 0.4))
                espera = min(espera * 2, 60)
        return Documento(url=url, ok=False, error=ultimo or "sin respuesta")

    def close(self) -> None:
        try:
            self._c.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class FixtureFetcher:
    """Fetcher sin red para el modo demo: sirve ficheros locales según la URL.

    `rutas` es un dict {fragmento_de_url: ruta_de_fichero}; gana el fragmento más largo.
    """

    def __init__(self, rutas: dict):
        self.rutas = dict(rutas)

    def get(self, url: str, referer: str | None = None) -> Documento:
        for frag in sorted(self.rutas, key=len, reverse=True):
            if frag in url:
                with open(self.rutas[frag], encoding="utf-8") as f:
                    return Documento(url=url, html=f.read(), status=200, ok=True)
        return Documento(url=url, status=404, ok=False, error="HTTP 404")

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def fetcher_para(scraper, perfil: str = "default"):
    """El fetcher que corresponde a un scraper. Los que necesitan navegador no se incluyen."""
    if getattr(scraper, "needs_browser", False):
        raise RuntimeError(
            "%s necesita navegador; Mirador solo incluye conectores HTTP sin antibot" % scraper.portal)
    return HttpFetcher(keep_hosts=getattr(scraper, "keep_hosts", ()))
