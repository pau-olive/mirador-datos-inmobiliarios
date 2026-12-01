from __future__ import annotations

from dataclasses import dataclass

from . import config

ZONAS_NACIONALES = ("españa", "espana")
HISTORIAL_PASADAS = 6


def ambito(scraper, area) -> dict | None:
    tipo = getattr(scraper, "ambito_retirada", None)
    if tipo is None:
        if (area.municipio or "").strip().lower() in ZONAS_NACIONALES:
            tipo = "portal"
        else:
            return None
    if tipo == "municipio":
        return None
    if tipo == "portal":
        return {}
    if tipo == "provincia":
        if not area.provincia:
            return None
        return {"provincia": "eq." + area.provincia}
    if tipo.startswith("raw."):
        return {"raw->>%s" % tipo[4:]: "eq." + (area.municipio or "")}
    raise ValueError("ambito_retirada desconocido: %r" % tipo)


def modo(portal: str) -> str:
    v = str(config._por_portal(portal, "RETIRA_AMBITO", "1")).strip().lower()
    if v in ("0", "no", "false", "off"):
        return "0"
    if v in ("dry", "medir", "dry-run"):
        return "dry"
    return "1"


@dataclass
class Umbrales:
    min_vistos: float = 0.85
    max_frac: float = 0.15
    min_abs: int = 2
    min_total: float = 0.90
    pasadas: int = 1

    @classmethod
    def de(cls, scraper) -> "Umbrales":
        p = scraper.portal
        return cls(
            min_vistos=config._por_portal(p, "RETIRA_MIN_VISTOS", cls.min_vistos),
            max_frac=config._por_portal(p, "RETIRA_MAX_FRAC", cls.max_frac),
            min_abs=config._por_portal(p, "RETIRA_MIN_ABS", cls.min_abs),
            pasadas=config._por_portal(p, "RETIRA_PASADAS",
                                       int(getattr(scraper, "retira_pasadas", 1) or 1)),
        )


def pasada_completa(info: dict, vistos: int, activos: int,
                    u: Umbrales, total_fiable: bool = True) -> tuple[bool, str]:
    if info.get("error"):
        return False, "error: %s" % str(info["error"])[:80]
    if info.get("bloqueado"):
        return False, "bloqueado"
    if info.get("limite_alcanzado"):
        return False, "tope de anuncios por zona alcanzado"
    if vistos <= 0:
        return False, "0 anuncios vistos"
    total = info.get("total_portal")
    if total_fiable and total and vistos < total * u.min_total:
        return False, "vio %d de %d que declara el portal" % (vistos, total)
    if activos and vistos < activos * u.min_vistos and activos - vistos > u.min_abs:
        return False, "vio %d de %d activos (<%d%%)" % (vistos, activos, u.min_vistos * 100)
    return True, "completa"


def puede_retirar(candidatos: int, activos: int, pasadas_hechas: int,
                  u: Umbrales) -> tuple[bool, str]:
    if pasadas_hechas < u.pasadas:
        return False, "llevo %d de %d pasadas completas" % (pasadas_hechas, u.pasadas)
    if candidatos > max(u.min_abs, activos * u.max_frac):
        return False, "retiraría %d de %d activos (>%d%%): sospechoso" % (
            candidatos, activos, u.max_frac * 100)
    return True, "ok"


def corte(pasadas: list[str], n: int) -> str | None:
    if n < 1 or len(pasadas) < n:
        return None
    return pasadas[n - 1]
