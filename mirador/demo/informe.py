"""Informe HTML autocontenido (sin CSS ni JS externos) con el resultado de la demo."""
from __future__ import annotations

from html import escape


def _eur(v) -> str:
    if v is None:
        return "-"
    return f"{v:,.0f} €".replace(",", ".")


def _t(v) -> str:
    return escape("-" if v is None or v == "" else str(v))


CSS = """
:root{--bg:#0f172a;--panel:#111c33;--borde:#1e2b47;--txt:#e2e8f0;--suave:#94a3b8;--acento:#38bdf8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font:15px/1.5 Inter,system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1120px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:28px;margin:0 0 4px}
h1 span{color:var(--acento)}
.sub{color:var(--suave);margin:0 0 28px}
h2{font-size:18px;margin:36px 0 12px;display:flex;gap:10px;align-items:center}
h2 b{background:var(--acento);color:var(--bg);border-radius:6px;padding:0 8px;font-size:14px}
.panel{background:var(--panel);border:1px solid var(--borde);border-radius:12px;padding:16px 18px}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--borde)}
th{color:var(--suave);font-weight:500}
td.n{text-align:right;font-variant-numeric:tabular-nums}
.chips span{display:inline-block;border:1px solid var(--borde);border-radius:999px;padding:1px 10px;margin:2px 4px 2px 0;font-size:13px;color:var(--suave)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:16px}
.valor{font-size:26px;font-weight:600;color:var(--acento)}
.horq{color:var(--suave);font-size:13px}
.kv{display:grid;grid-template-columns:auto 1fr;gap:2px 12px;font-size:13px;margin:10px 0}
.kv dt{color:var(--suave)}
.kv dd{margin:0}
.aviso{font-size:12px;color:var(--suave);margin:4px 0 0}
svg text{fill:var(--suave);font-size:10px}
footer{color:var(--suave);font-size:12px;margin-top:40px}
"""


def _dispersion(v: dict, ancho=320, alto=150) -> str:
    """Comparables: distancia (x) frente a €/m² homogeneizado (y); radio = peso."""
    comps = [c for c in v.get("comparables") or [] if c.get("eur_m2_homogeneizado")]
    if not comps:
        return ""
    xs = [c.get("distancia_m") or 0 for c in comps]
    ys = [c["eur_m2_homogeneizado"] for c in comps]
    xmax = max(max(xs), 1)
    ymin, ymax = min(ys + [v["eur_m2"]]), max(ys + [v["eur_m2"]])
    if ymax - ymin < 1:
        ymax = ymin + 1
    m = 28
    px = lambda x: m + (ancho - m - 8) * x / xmax
    py = lambda y: alto - 18 - (alto - 30) * (y - ymin) / (ymax - ymin)
    puntos = "".join(
        '<circle cx="%.1f" cy="%.1f" r="%.1f" fill="#38bdf8" fill-opacity=".55"/>'
        % (px(x), py(y), 2 + 3 * (c.get("peso") or 0)) for x, y, c in zip(xs, ys, comps))
    ref = py(v["eur_m2"])
    return (
        f'<svg viewBox="0 0 {ancho} {alto}" width="100%" role="img" '
        f'aria-label="Comparables por distancia y precio por metro cuadrado">'
        f'<line x1="{m}" y1="{alto-18}" x2="{ancho-8}" y2="{alto-18}" stroke="#1e2b47"/>'
        f'<line x1="{m}" y1="8" x2="{m}" y2="{alto-18}" stroke="#1e2b47"/>'
        f'<line x1="{m}" y1="{ref:.1f}" x2="{ancho-8}" y2="{ref:.1f}" stroke="#e2e8f0" '
        f'stroke-dasharray="4 3" stroke-opacity=".6"/>'
        f'{puntos}'
        f'<text x="{m}" y="{alto-4}">0 m</text>'
        f'<text x="{ancho-8}" y="{alto-4}" text-anchor="end">{xmax} m</text>'
        f'<text x="2" y="14">{ymax:,.0f}</text><text x="2" y="{alto-20}">{ymin:,.0f}</text>'
        f'<text x="{ancho-8}" y="{ref-4:.1f}" text-anchor="end">valor estimado €/m²</text>'
        f'</svg>')


def _conector(c: dict) -> str:
    filas = "".join(
        f"<tr><td>{_t(t['titulo'])}</td><td class=n>{_eur(t['precio'])}</td>"
        f"<td class=n>{_t(t['superficie_construida'])} m²</td><td class=n>{_t(t['habitaciones'])}</td>"
        f"<td class=n>{_t(t['banos'])}</td><td>{_t(t['municipio'])}</td>"
        f"<td>{_t(t['anunciante_tipo'])}</td></tr>" for t in c["tarjetas"])
    f = c["ficha"]
    extras = "".join(f"<span>{escape(e)}</span>" for e in c.get("ficha_extras") or [])
    return (
        '<div class="panel"><table><tr><th>Anuncio (tarjeta del listado)</th><th>Precio</th>'
        '<th>Superficie</th><th>Hab.</th><th>Baños</th><th>Municipio</th><th>Anunciante</th></tr>'
        f'{filas}</table>'
        f'<p style="margin:14px 0 4px"><b>Ficha completa:</b> {_t(f["titulo"])} · {_eur(f["precio"])} · '
        f'{_t(f["superficie_construida"])} m² · {c["ficha_fotos"]} fotos · certificado {_t(c["certificado"])}</p>'
        f'<div class="chips">{extras}</div></div>')


def _grupos(g: dict) -> str:
    filas = ("".join(
        f"<tr><td>{len(x['listing_ids'])}</td><td>{escape(', '.join(x['portales']))}</td>"
        f"<td>{escape(', '.join(x['reglas']))}</td><td>{escape(x['representante_id'])}</td>"
        f"<td class=n>{_eur(x['precio_min'])} - {_eur(x['precio_max'])}</td></tr>" for x in g["grupos"])
             if g["grupos"] else '<tr><td colspan="5">Sin grupos</td></tr>')
    return (
        '<div class="panel"><table><tr><th>Anuncios</th><th>Portales</th><th>Reglas que los unen</th>'
        f'<th>Representante</th><th>Precio</th></tr>{filas}</table>'
        f'<p class="aviso">Sospechosos descartados: {len(g.get("sospechosos") or [])}. '
        'Un anuncio que no comparte clave, foto ni medidas con nadie queda solo.</p></div>')


def _valoracion(item: dict) -> str:
    v, i = item["valoracion"], item["inmueble"]
    if not v.get("ok"):
        return f'<div class="panel"><h3>{escape(item["nombre"])}</h3><p>{_t(v.get("motivo"))}</p></div>'
    avisos = "".join(f'<p class="aviso">- {escape(a)}</p>' for a in v.get("avisos") or [])
    top = sorted(v.get("comparables") or [], key=lambda c: -(c.get("peso") or 0))[:5]
    filas = "".join(
        f"<tr><td>{_t(c.get('tipo'))}</td><td class=n>{_t(c.get('distancia_m'))} m</td>"
        f"<td class=n>{_t(c.get('m2'))}</td><td class=n>{_eur(c.get('eur_m2_homogeneizado'))}</td>"
        f"<td class=n>{(c.get('peso') or 0):.2f}</td></tr>" for c in top)
    return (
        f'<div class="panel"><h3 style="margin:0 0 6px">{escape(item["nombre"])}</h3>'
        f'<div class="chips"><span>{_t(i["tipo"])}</span><span>{_t(i["superficie"])} m²</span>'
        f'<span>{_t(i["habitaciones"])} hab.</span><span>planta {_t(i["planta"])}</span>'
        f'<span>{"con" if i.get("ascensor") else "sin"} ascensor</span></div>'
        f'<div class="valor" style="margin-top:10px">{_eur(v["valor"])}</div>'
        f'<div class="horq">horquilla {_eur(v["minimo"])} - {_eur(v["maximo"])} · {_eur(v["eur_m2"])}/m²</div>'
        f'<dl class="kv"><dt>Nivel</dt><dd>{_t(v["nivel"])} (radio {_t(v["radio_m"])} m)</dd>'
        f'<dt>Comparables</dt><dd>{v["n_comparables"]} de {v["n_candidatos"]} candidatos, '
        f'mediana a {_t(v["distancia_mediana_m"])} m</dd>'
        f'<dt>Dispersión</dt><dd>{_t(v["dispersion_pct"])} % · calidad {_t(v["calidad"])}</dd></dl>'
        f'{_dispersion(v)}'
        '<table style="margin-top:8px"><tr><th>Tipo</th><th>Dist.</th><th>m²</th><th>€/m² homog.</th>'
        f'<th>Peso</th></tr>{filas}</table>{avisos}</div>')


def genera(res: dict) -> str:
    vals = "".join(_valoracion(x) for x in res["valoraciones"])
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mirador · informe de la demo</title><style>{CSS}</style></head>
<body><main>
<h1><span>Mirador</span> · informe de la demo</h1>
<p class="sub">Recorrido completo sin red ni claves: conector de portal, deduplicación entre portales y
valoración por comparables sobre un mercado sintético (ciudad ficticia). Todos los datos son inventados.</p>
<h2><b>1</b> Conector: listado y ficha normalizados</h2>{_conector(res["conector"])}
<h2><b>2</b> Deduplicación entre portales</h2>{_grupos(res["grupos"])}
<h2><b>3</b> Valoración por comparables</h2><div class="grid">{vals}</div>
<footer>Generado por <code>python -m mirador.demo</code>. Valores de oferta, no de cierre.</footer>
</main></body></html>
"""
