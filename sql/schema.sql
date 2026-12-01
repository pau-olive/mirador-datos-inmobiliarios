-- Mirador: esquema PostgreSQL (compatible con Supabase / PostgREST).
-- Todas las tablas con RLS activado y sin políticas: solo escribe la service role.

-- portal listings
create extension if not exists pgcrypto;
create table if not exists public.portal_listings (
  id                    uuid primary key default gen_random_uuid(),
  portal                text not null,
  portal_listing_id     text not null,
  url                   text,
  operacion             text not null check (operacion in ('venta','alquiler')),
  tipo_inmueble         text,
  titulo                text,
  descripcion           text,
  precio                numeric,
  precio_m2             numeric,
  superficie_construida integer,
  superficie_util       integer,
  habitaciones          integer,
  banos                 integer,
  planta                text,
  ascensor              boolean,
  garaje                boolean,
  terraza               boolean,
  piscina               boolean,
  estado_conservacion   text,
  ano_construccion      integer,
  certificado_energetico text,
  direccion             text,
  barrio                text,
  municipio             text,
  provincia             text,
  codigo_postal         text,
  lat                   double precision,
  lon                   double precision,
  anunciante_tipo       text check (anunciante_tipo is null or anunciante_tipo in ('particular','agencia','banco')),
  anunciante_nombre     text,
  anunciante_telefono   text,
  imagenes              jsonb not null default '[]'::jsonb,
  raw                   jsonb not null default '{}'::jsonb,
  published_at          timestamptz,
  first_seen_at         timestamptz not null default now(),
  last_seen_at          timestamptz not null default now(),
  delisted_at           timestamptz,
  dedupe_key            text,
  visibilidad           text not null default 'interno'
                          check (visibilidad in ('interno','publico')),
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  constraint portal_listings_portal_id_uk unique (portal, portal_listing_id)
);
create index if not exists portal_listings_mun_op_idx
  on public.portal_listings (municipio, operacion, delisted_at);
create index if not exists portal_listings_prov_op_idx
  on public.portal_listings (provincia, operacion);
create index if not exists portal_listings_dedupe_idx
  on public.portal_listings (dedupe_key) where dedupe_key is not null;
create index if not exists portal_listings_last_seen_idx
  on public.portal_listings (last_seen_at desc);
create index if not exists portal_listings_portal_area_idx
  on public.portal_listings (portal, operacion, municipio, last_seen_at);
create index if not exists portal_listings_visibilidad_idx
  on public.portal_listings (visibilidad);
create index if not exists portal_listings_raw_gin
  on public.portal_listings using gin (raw jsonb_path_ops);
create index if not exists portal_listings_latlon_idx
  on public.portal_listings (lat, lon) where lat is not null and lon is not null;
create or replace function public.portal_listings_touch_updated_at()
returns trigger language plpgsql as $$
begin
  new.updated_at = now();
  return new;
end $$;
drop trigger if exists portal_listings_touch on public.portal_listings;
create trigger portal_listings_touch before update on public.portal_listings
  for each row execute function public.portal_listings_touch_updated_at();
alter table public.portal_listings enable row level security;
comment on table  public.portal_listings is
  'Anuncios de portales inmobiliarios (venta/alquiler). Uso interno: visibilidad=interno siempre.';
comment on column public.portal_listings.descripcion is
  'Texto ORIGINAL del portal. Nunca se sobrescribe: la versión IA vive en portal_listing_rewrites.';
comment on column public.portal_listings.dedupe_key is
  'Hash estable municipio+superficie+habitaciones+precio redondeado+coords redondeadas. Casa el mismo piso entre portales.';

-- portal listing prices
create table if not exists public.portal_listing_prices (
  id          bigserial primary key,
  listing_id  uuid not null references public.portal_listings(id) on delete cascade,
  precio      numeric not null,
  observed_at timestamptz not null default now()
);
create index if not exists portal_listing_prices_listing_idx
  on public.portal_listing_prices (listing_id, observed_at desc);
alter table public.portal_listing_prices enable row level security;
comment on table public.portal_listing_prices is
  'Una fila por CAMBIO de precio de un anuncio. store.py compara con la última antes de insertar.';

-- portal scrape areas
create table if not exists public.portal_scrape_areas (
  id                   uuid primary key default gen_random_uuid(),
  portal               text not null,
  operacion            text not null check (operacion in ('venta','alquiler')),
  area_slug            text not null,
  municipio            text not null,
  provincia            text,
  codigo_ine           text,
  priority             integer not null default 50,
  enabled              boolean not null default true,
  last_scraped_at      timestamptz,
  last_result          jsonb,
  consecutive_failures integer not null default 0,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  constraint portal_scrape_areas_uk unique (portal, operacion, area_slug)
);
create index if not exists portal_scrape_areas_queue_idx
  on public.portal_scrape_areas (portal, operacion, priority desc, last_scraped_at nulls first)
  where enabled;
create index if not exists portal_scrape_areas_mun_idx
  on public.portal_scrape_areas (municipio);
drop trigger if exists portal_scrape_areas_touch on public.portal_scrape_areas;
create trigger portal_scrape_areas_touch before update on public.portal_scrape_areas
  for each row execute function public.portal_listings_touch_updated_at();
alter table public.portal_scrape_areas enable row level security;
comment on table public.portal_scrape_areas is
  'Cola de cobertura: qué zona toca barrer en cada portal y operación. NO publica nada por sí sola: solo dice qué se lee.';
comment on column public.portal_scrape_areas.area_slug is
  'Slug genérico de la zona. El scraper de cada portal lo traduce a su URL en search_url().';

-- portal scraper state
create table if not exists public.portal_scraper_state (
  portal         text primary key,
  paused         boolean not null default false,
  last_heartbeat timestamptz,
  current_area   text,
  stats          jsonb not null default '{}'::jsonb,
  updated_at     timestamptz not null default now()
);
drop trigger if exists portal_scraper_state_touch on public.portal_scraper_state;
create trigger portal_scraper_state_touch before update on public.portal_scraper_state
  for each row execute function public.portal_listings_touch_updated_at();
alter table public.portal_scraper_state enable row level security;
comment on table public.portal_scraper_state is
  'Un portal, una fila. paused=true detiene el runner de ese portal sin tocar systemd.';

-- portal listing rewrites
create table if not exists public.portal_listing_rewrites (
  id            uuid primary key default gen_random_uuid(),
  listing_id    uuid not null unique references public.portal_listings(id) on delete cascade,
  titulo_ia     text,
  descripcion_ia text,
  modelo        text not null,
  tokens_in     integer,
  tokens_out    integer,
  coste_eur     numeric(10,6),
  generated_at  timestamptz not null default now()
);
create index if not exists portal_listing_rewrites_generated_idx
  on public.portal_listing_rewrites (generated_at desc);
alter table public.portal_listing_rewrites enable row level security;
comment on table public.portal_listing_rewrites is
  'Resumen IA de un anuncio para lectura interna. El original vive intacto en portal_listings.';

-- portal scrape areas portal meta
alter table public.portal_scrape_areas
  add column if not exists portal_meta jsonb not null default '{}'::jsonb;
comment on column public.portal_scrape_areas.portal_meta is
  'Datos propios del portal para pedir esta zona (ids internos, segmentos de URL, tramo de precio). Lo rellena el recorredor geográfico de cada portal; el núcleo solo lo transporta a Area.meta.';

-- portal listings precio anterior
alter table public.portal_listings
  add column if not exists precio_anterior numeric,
  add column if not exists precio_cambiado_at timestamptz;
comment on column public.portal_listings.precio_anterior is
  'Precio de la observación anterior. NULL = nunca ha cambiado desde que lo vemos.';
comment on column public.portal_listings.precio_cambiado_at is
  'Cuándo se vio el último cambio de precio.';
create index if not exists portal_listings_bajadas_idx
  on public.portal_listings (portal, last_seen_at desc)
  where precio_anterior is not null and delisted_at is null;
alter table public.portal_listings
  add column if not exists precio_bajado boolean
    generated always as (precio_anterior is not null and precio < precio_anterior) stored;
comment on column public.portal_listings.precio_bajado is
  'True si el precio actual es menor que el de la observacion anterior. La señal mas util del inventario.';
drop index if exists portal_listings_bajadas_idx;
create index if not exists portal_listings_bajadas_idx
  on public.portal_listings (portal, last_seen_at desc)
  where precio_bajado and delisted_at is null;

-- precio sospechoso
alter table public.portal_listings
  add column if not exists precio_sospechoso boolean;
comment on column public.portal_listings.precio_sospechoso is
  'Precio imposible tal y como lo publica el portal (<5.000 EUR o >20.000 EUR/m2). No se corrige: se excluye de medias y comparables.';

-- portal host stats
create table if not exists public.portal_host_stats (
	id              bigserial primary key,
	medido_at       timestamptz not null default now(),
	host            text        not null,
	nucleos         integer     not null,
	carga_1         numeric(8,2) not null,
	carga_5         numeric(8,2) not null,
	carga_15        numeric(8,2) not null,
	cpu_pct         numeric(5,1),
	ram_total_mb    integer     not null,
	ram_usada_mb    integer     not null,
	ram_libre_mb    integer     not null,
	swap_usada_mb   integer,
	disco_libre_gb  integer,
	scrapers        integer     not null default 0,
	scrapers_detalle jsonb      not null default '[]'::jsonb
);
create index if not exists portal_host_stats_medido_idx
	on public.portal_host_stats (host, medido_at desc);
alter table public.portal_host_stats enable row level security;
comment on table public.portal_host_stats is
	'Pulso de la máquina que ejecuta los scrapers, una fila por minuto.';

-- portal grupos
create table if not exists public.portal_grupos (
  grupo_id          uuid primary key default gen_random_uuid(),
  representante_id  uuid not null references public.portal_listings(id) on delete cascade,
  n_anuncios        integer not null check (n_anuncios >= 2),
  portales          text[] not null,
  precio_min        numeric,
  precio_max        numeric,
  reglas            text[] not null default '{}',
  calculado_at      timestamptz not null default now()
);
create unique index if not exists portal_grupos_representante_uk
  on public.portal_grupos (representante_id);
create table if not exists public.portal_listing_grupos (
  listing_id        uuid primary key references public.portal_listings(id) on delete cascade,
  grupo_id          uuid not null references public.portal_grupos(grupo_id) on delete cascade,
  es_representante  boolean not null default false
);
create index if not exists portal_listing_grupos_grupo_idx
  on public.portal_listing_grupos (grupo_id);
create index if not exists portal_listing_grupos_ocultos_idx
  on public.portal_listing_grupos (listing_id) where not es_representante;
alter table public.portal_grupos enable row level security;
alter table public.portal_listing_grupos enable row level security;
create or replace view public.portal_listings_grupos_src as
select
  l.id,
  l.portal,
  l.precio,
  l.last_seen_at,
  l.dedupe_key,
  l.imagenes ->> 0                                              as primera_foto,
  jsonb_array_length(l.imagenes)                                as n_fotos,
  coalesce(l.raw ->> 'realEstateAdId', l.raw ->> 'realestateadid') as adevinta_id
from public.portal_listings l
where l.visibilidad = 'interno';
comment on view public.portal_listings_grupos_src is
  'Solo lo que la deduplicación necesita de cada anuncio. Evita arrastrar raw e imagenes enteros por la red.';
comment on table public.portal_grupos is
  'Un inmueble anunciado en varios sitios. NO borra nada: agrupa filas de portal_listings y dice cuál las representa. Lo recalcula mirador.grupos.';
comment on table public.portal_listing_grupos is
  'Qué anuncio pertenece a qué grupo y cuál preside. `not es_representante` = fila tapada en el listado y el mapa (pero viva y consultable).';

-- portal scraper latido
create table if not exists public.portal_scraper_latido (
  portal         text not null,
  operacion      text not null check (operacion in ('venta', 'alquiler')),
  last_heartbeat timestamptz,
  current_area   text,
  stats          jsonb not null default '{}'::jsonb,
  updated_at     timestamptz not null default now(),
  primary key (portal, operacion)
);
drop trigger if exists portal_scraper_latido_touch on public.portal_scraper_latido;
create trigger portal_scraper_latido_touch before update on public.portal_scraper_latido
  for each row execute function public.portal_listings_touch_updated_at();
alter table public.portal_scraper_latido enable row level security;
grant select, insert, update, delete on public.portal_scraper_latido to service_role;
comment on table public.portal_scraper_latido is
  'Latido por portal y operación para el vigilante.';
notify pgrst, 'reload schema';

-- valoracion listing geo
create table if not exists public.valoracion_listing_geo (
  listing_id  uuid primary key references public.portal_listings(id) on delete cascade,
  lat         double precision not null,
  lon         double precision not null,
  precision   text not null,
  usable      boolean not null default false,
  calculado_at timestamptz not null default now()
);
alter table public.valoracion_listing_geo enable row level security;
comment on table public.valoracion_listing_geo is
  'Coordenadas geocodificadas para anuncios que el portal publica sin ellas. Solo las usables entran como comparables.';
