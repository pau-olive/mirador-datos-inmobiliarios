from __future__ import annotations

VERSION = "comparables-1.0 (calibrado 1-sep-2026)"

ELASTICIDAD_SUPERFICIE = 0.536

FACTOR_TIPO = {
    "piso": 1.000,
    "casa": 1.055,
    "chalet": 1.151,
    "atico": 1.174,
    "duplex": 1.020,
    "planta-baja": 0.995,
    "estudio": 0.930,
    "triplex": 1.020,
    "masia": 1.151,
}

FACTOR_ASCENSOR = {True: 1.143, False: 0.785}

FACTOR_BANO = 1.208

FACTOR_HABITACION = 1.0

FACTOR_ESTADO: dict = {}

FACTOR_PLANTA: dict = {}

DISPERSION_IRREDUCIBLE_LOG = 0.357
