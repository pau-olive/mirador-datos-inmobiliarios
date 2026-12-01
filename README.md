<p align="center"><img src="docs/cover.png" alt="Mirador" width="100%"></p>

# Mirador

Plataforma de datos inmobiliarios en Python: recoge anuncios de portales de forma educada, junta el mismo inmueble publicado en varios portales y lo valora por comparables con una horquilla que se puede auditar.

![Licencia MIT](https://img.shields.io/badge/licencia-MIT-blue)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)
![Tests](https://img.shields.io/badge/tests-344%20en%20verde-2ea44f)
![Estado](https://img.shields.io/badge/estado-funcional-0ea5e9)

Desarrollado para una empresa del sector inmobiliario (anonimizada). Esta es una versión pública y reducida: sin credenciales, sin datos reales y con un modo demo que funciona sin red.

## Qué hace

- **Conectores de portal con un contrato común** (`PortalScraper`): cada portal solo implementa cómo se construyen las URL de búsqueda, cómo se leen las tarjetas del listado y cómo se lee la ficha. Paginación, reintentos, detección de bloqueos, ritmo y guardado son del núcleo. Incluye el conector de pisos.com y una plantilla para escribir otros.
- **Normalización a un modelo único** (`Listing`): tipos de inmueble, operación, anunciante, planta, certificado energético, extras y fotos llegan iguales vengan del portal que vengan, con historial de precios y marca de retirada.
- **Deduplicación entre portales**: une los anuncios del mismo inmueble por clave de anunciante compartida, por nombre de fichero de foto y por medidas, con topes para no fundir grupos enormes por una foto genérica, y elige un representante.
- **Retirada segura de anuncios**: solo da un anuncio por retirado si la pasada fue completa y si el número de retiradas no es sospechoso (protege contra un listado que devuelve cero por un fallo).
- **Valoración por comparables**: busca testigos cerca en una escalera de radios (vecindario, barrio, municipio...), homogeneiza por tipo, ascensor y baños, ajusta una recta log-log ponderada por distancia y tamaño, y devuelve valor, horquilla, calidad, avisos y la lista de comparables con su peso.
- **Ritmo diario por portal**: reparte el tope de anuncios del día a lo largo de la franja horaria en vez de ir a ráfagas.

## Capturas

Informe HTML que genera `python -m mirador.demo` (datos inventados, ciudad ficticia):

<p align="center"><img src="docs/screenshots/conector-y-grupos.png" alt="Conector y deduplicación" width="90%"></p>

<p align="center"><img src="docs/screenshots/valoracion.png" alt="Valoración por comparables" width="90%"></p>

## Arquitectura

```mermaid
flowchart LR
    subgraph Recogida
        R[runner.py<br/>cola de zonas y ritmo] --> S[PortalScraper<br/>conector del portal]
        S --> F[fetch.py<br/>HTTP educado:<br/>robots.txt, Retry-After]
        S --> M[models.Listing<br/>normalización]
    end
    M --> ST[store.py<br/>PostgREST]
    ST --> DB[(PostgreSQL<br/>sql/schema.sql)]
    DB --> G[grupos.py<br/>deduplicación]
    DB --> RT[retirada.py<br/>retiradas seguras]
    DB --> V[valoracion/<br/>motor por comparables]
    V --> CLI[CLI / informe]
```

- `mirador/base.py`, `mirador/fetch.py`: contrato de conector y cliente HTTP con reintentos, robots.txt y límite de caudal compartido entre hilos.
- `mirador/runner.py`, `mirador/rhythm.py`: recorre la cola de zonas de cada portal respetando el tope diario y la franja horaria.
- `mirador/store.py`: escritura por lotes en PostgREST (Supabase u otro) con historial de precios, latido y pausa por portal.
- `mirador/grupos.py`, `mirador/retirada.py`: deduplicación y retiradas.
- `mirador/valoracion/`: motor de valoración (rejilla geográfica, saneo de anuncios, coeficientes calibrados, geolocalización aproximada por calle).
- `mirador/rewrite.py`: opcional, reescribe fichas en un formato homogéneo con Claude, sin direcciones exactas ni contactos.

## Tecnologías

- Python 3.10+ (solo `httpx` y `selectolax` en el núcleo)
- PostgreSQL / PostgREST (compatible con Supabase), con RLS activado
- pytest (344 pruebas, con un doble de PostgREST en memoria)
- Anthropic SDK (opcional, para `mirador.rewrite`)
- Playwright solo para generar las capturas del README

## Puesta en marcha

Requisitos: Python 3.10 o superior.

```bash
git clone https://github.com/pau-olive/mirador-datos-inmobiliarios.git
cd mirador-datos-inmobiliarios
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### Modo demo (sin red ni claves)

```bash
python -m mirador.demo
# abre salida/informe.html en el navegador
```

La demo parsea un listado y una ficha de pisos.com guardados en `tests/fixtures/` (saneados, con texto inventado), deduplica cuatro anuncios de ejemplo y valora tres inmuebles contra un mercado sintético de 2.500 anuncios de una ciudad ficticia generado con semilla fija.

### Tests

```bash
python -m pytest
```

### Con base de datos real

1. Crea las tablas con `sql/schema.sql` en tu PostgreSQL / Supabase.
2. Copia `.env.example` a `.env` y rellena `SUPABASE_URL` y `SUPABASE_SERVICE_ROLE_KEY`.
3. Da de alta zonas en `portal_scrape_areas` y lanza el runner (primero en seco):

```bash
python -m mirador.runner --portal pisos --operacion venta --area madrid --limit 20 --dry-run
```

## Uso

Valorar un inmueble con el CSV de comparables que deja la demo:

```bash
python -m mirador.valoracion.cli --csv salida/comparables_demo.csv.gz \
    --lat 39.468 --lon -0.381 --m2 80 --habitaciones 3 --ascensor si
```

```
289,338 € (224,265–373,293) · 3,617 €/m² · 40 comparables a 277 m · nivel vecindario · calidad alta
  avisos:
   · valor de OFERTA (lo que se pide en los portales), no de cierre
   · sin número de baños: es el segundo rasgo más importante tras los metros y no se ha podido ajustar
  los 10 comparables que más pesan:
      dist portal       tipo             m²      precio     €/m²  €/m² hom.   peso
      69 m demo         piso             84     275,000    3,274      4,420   1.00
      ...
```

Con base de datos, `--vuelca comparables.csv.gz` saca los testigos de la tabla `portal_listings` (usa `DATABASE_URL` y `psql`).

Ver el ritmo de un portal para hoy:

```bash
python -m mirador.rhythm --portal pisos --used 1200
```

Escribir un conector nuevo: copia `mirador/portales/_ejemplo.py`, rellena `search_urls`, `parse_search_cards` y `parse_listing`, y añade sus fixtures y pruebas como en `tests/test_pisos.py`. `tests/test_contrato.py` comprueba lo que el núcleo espera de cualquier conector.

## Uso responsable

Este repositorio no incluye credenciales, cuentas, proxies, rotación de IP ni navegadores "sigilosos", y no se los añadas. El cliente HTTP se identifica con un User-Agent propio, respeta `robots.txt`, obedece `Retry-After`, limita el caudal y, si detecta un muro antibot o un captcha, se detiene en lugar de intentar saltárselo. Antes de usar un conector contra un portal real, lee sus condiciones de uso, pide permiso o usa su API oficial si la tiene, mantén volúmenes bajos y no publiques datos personales de anunciantes. Los nombres de portales del código sirven para normalizar datos; no implican ninguna relación con ellos.

## Estructura del repositorio

```
mirador/
  base.py fetch.py config.py      núcleo de conectores y configuración
  models.py                       modelo Listing y normalización
  runner.py rhythm.py             orquestación y ritmo diario
  store.py                        persistencia vía PostgREST
  grupos.py retirada.py           deduplicación y retiradas
  rewrite.py                      reescritura opcional con IA
  portales/pisos.py               conector de pisos.com
  portales/_ejemplo.py            plantilla para nuevos conectores
  valoracion/                     motor de valoración por comparables
  demo/                           modo demo e informe HTML
sql/schema.sql                    esquema de base de datos
tests/                            344 pruebas y fixtures saneadas
docs/                             portada y capturas
```

## Decisiones técnicas

- **El núcleo manda, el conector solo parsea.** Paginación, reintentos, detección de bloqueos, guardado y ritmo están en un único sitio con pruebas de contrato; añadir un portal es escribir tres funciones de parseo.
- **Retirar es más peligroso que no retirar.** Un listado vacío por un error de red no puede dar por vendidos cientos de inmuebles: la retirada exige pasadas completas consecutivas y un porcentaje máximo por ejecución, y si no se cumple deja constancia del motivo.
- **Deduplicar por señales independientes con topes.** Clave compartida, fichero de foto y medidas se combinan como grafo; los componentes demasiado grandes o con precios demasiado dispares se marcan como sospechosos en vez de fundirse.
- **Valoración explicable antes que precisa a ciegas.** Cada valoración trae los comparables con su distancia, su precio homogeneizado y su peso, el nivel geográfico al que tuvo que abrirse y avisos explícitos (valor de oferta, muestra corta, rasgos que faltan). Los coeficientes se calibraron con datos y los que no se pudieron medir con fiabilidad, como el estado de conservación, se dejan a 1 y se avisa.
- **Caudal compartido, no por hilo.** Subir el número de workers acelera el procesado pero no multiplica las peticiones por segundo al portal.

## Estado y siguientes pasos

Funcional. El sistema original corre en producción con varios conectores; en esta versión pública solo se publica el de pisos.com y la plantilla, porque los demás dependían de cuentas o de sortear protecciones de los portales y se han excluido a propósito. También se han dejado fuera las integraciones internas de la empresa (cliente de cálculo de rentas de referencia, consultas registrales y tareas de vigilancia) por no poder anonimizarse con seguridad.

Siguientes pasos posibles:

- Añadir conectores para fuentes con API oficial o datos abiertos.
- Calibrar el efecto del estado de conservación y la planta con una muestra mayor.
- Panel web sobre el informe de la demo para consultar valoraciones guardadas.

## Licencia

MIT. Ver [LICENSE](LICENSE).

## Autor

Pau Olivé - https://pau-olive.github.io - https://github.com/pau-olive
