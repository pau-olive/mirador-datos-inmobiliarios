"""Configuración por variables de entorno (o `.env` en la raíz). Ver `.env.example`."""
from __future__ import annotations

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _carga_env(path: Path = RAIZ / ".env") -> None:
    if not path.exists():
        return
    for linea in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        k, v = linea.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_carga_env()


def _por_portal(portal: str, sufijo: str, defecto):
    v = os.environ.get("%s_%s" % ((portal or "").upper(), sufijo))
    if v in (None, ""):
        v = os.environ.get(sufijo)
    if v in (None, ""):
        return defecto
    if isinstance(defecto, bool):
        return str(v).strip().lower() in ("1", "true", "si", "sí", "yes")
    try:
        return type(defecto)(v)
    except (TypeError, ValueError):
        return defecto


SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

GATEWAY_KEY = os.environ.get("MIRADOR_GATEWAY_KEY", "")


def rest_url(tabla: str) -> str:
    return "%s/rest/v1/%s" % (SUPABASE_URL, tabla)


def rest_headers(extra: dict | None = None) -> dict:
    h = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": "Bearer " + SUPABASE_SERVICE_ROLE_KEY,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if GATEWAY_KEY:
        h["X-Gateway-Key"] = GATEWAY_KEY
    if extra:
        h.update(extra)
    return h


ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
REWRITE_MODEL = os.environ.get("REWRITE_MODEL", "claude-haiku-4-5")
REWRITE_MAX_TOKENS = int(os.environ.get("REWRITE_MAX_TOKENS", "700"))
REWRITE_USD_IN_PER_MTOK = float(os.environ.get("REWRITE_USD_IN_PER_MTOK", "1.0"))
REWRITE_USD_OUT_PER_MTOK = float(os.environ.get("REWRITE_USD_OUT_PER_MTOK", "5.0"))
EUR_POR_USD = float(os.environ.get("EUR_POR_USD", "0.92"))




class PortalConfig:

    def __init__(self, portal: str):
        self.portal = portal
        self.work_start: int = _por_portal(portal, "WORK_START", 8)
        self.work_end: int = _por_portal(portal, "WORK_END", 23)
        self.daily_cap: int = _por_portal(portal, "DAILY_CAP", 3000)
        self.batch: int = _por_portal(portal, "BATCH", 100_000)
        self.delist_after: int = _por_portal(portal, "DELIST_AFTER", 3)
        self.delay_s: float = _por_portal(portal, "DELAY_S", 0.0)

    def __repr__(self):
        return "PortalConfig(%s, %d-%dh, cap=%d, batch=%d)" % (
            self.portal, self.work_start, self.work_end, self.daily_cap, self.batch)


def portal_config(portal: str) -> PortalConfig:
    return PortalConfig(portal)


USER_AGENT = os.environ.get(
    "MIRADOR_USER_AGENT", "MiradorBot/1.0 (+https://github.com/pau-olive/mirador-datos-inmobiliarios)")
RESPETA_ROBOTS = os.environ.get("MIRADOR_RESPETA_ROBOTS", "1").strip().lower() not in ("0", "false", "no")

HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT", "30"))
HTTP_RETRIES = int(os.environ.get("HTTP_RETRIES", "4"))
DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "si", "sí")


def turbo(portal: str) -> bool:
    return bool(_por_portal(portal, "TURBO", False))


def workers(portal: str) -> int:
    n = _por_portal(portal, "WORKERS", 1)
    return max(1, min(16, int(n)))
