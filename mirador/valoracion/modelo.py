from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Inmueble:
    lat: float
    lon: float
    superficie: float
    tipo: str = "piso"
    habitaciones: Optional[int] = None
    banos: Optional[int] = None
    estado: Optional[str] = None
    planta: Optional[str] = None
    ascensor: Optional[bool] = None
    terraza: Optional[bool] = None
    piscina: Optional[bool] = None
    plazas_garaje: int = 0
    trasteros: int = 0
    municipio: Optional[str] = None
    provincia: Optional[str] = None
    referencia: Optional[str] = None


@dataclass
class Comparable:
    id: str
    portal: str
    lat: float
    lon: float
    precio: float
    m2: float
    valor: float
    tipo: str
    cubo: str
    habitaciones: Optional[int] = None
    banos: Optional[int] = None
    estado: Optional[str] = None
    planta: Optional[int] = None
    ascensor: Optional[bool] = None
    municipio: str = ""
    provincia: str = ""
    url: Optional[str] = None
    origen_geo: str = "PORTAL"


@dataclass
class ComparableUsado:
    id: str
    portal: str
    url: Optional[str]
    distancia_m: int
    precio: float
    m2: float
    eur_m2: float
    eur_m2_homogeneizado: float
    tipo: str
    peso: float
    habitaciones: Optional[int] = None
    estado: Optional[str] = None


NIVELES = ("vecindario", "zona", "comarca", "municipio", "provincia")


@dataclass
class Valoracion:
    ok: bool
    motivo: Optional[str] = None

    valor: Optional[float] = None
    valor_vivienda: Optional[float] = None
    valor_extras: Optional[float] = None
    eur_m2: Optional[float] = None

    minimo: Optional[float] = None
    maximo: Optional[float] = None

    nivel: Optional[str] = None
    radio_m: Optional[int] = None
    n_comparables: int = 0
    n_candidatos: int = 0
    distancia_mediana_m: Optional[int] = None
    dispersion_pct: Optional[float] = None
    calidad: str = "sin_datos"
    confianza: float = 0.0

    comparables: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    ajustes: dict = field(default_factory=dict)
    version_motor: str = ""

    def resumen(self) -> str:
        if not self.ok:
            return f"sin valoración: {self.motivo}"
        return (f"{self.valor:,.0f} € ({self.minimo:,.0f}–{self.maximo:,.0f}) · "
                f"{self.eur_m2:,.0f} €/m² · {self.n_comparables} comparables a "
                f"{self.distancia_mediana_m} m · nivel {self.nivel} · calidad {self.calidad}")
