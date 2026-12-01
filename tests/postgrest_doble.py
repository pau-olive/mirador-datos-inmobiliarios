from __future__ import annotations

import json
import re
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer


_FECHA_IMPOSIBLE = re.compile(r"^0{2,4}[-/]0{1,2}[-/]0{1,2}")


class Datos:
    def __init__(self):
        self.tablas: dict[str, list[dict]] = {}
        self.peticiones: list[tuple[str, str]] = []
        self.gzip_recibido = 0

    def tabla(self, nombre):
        return self.tablas.setdefault(nombre, [])


def _casa(fila: dict, col: str, cond: str) -> bool:
    op, _, val = cond.partition(".")
    v = fila.get(col)
    if op == "eq":
        return str(v) == val
    if op == "neq":
        return str(v) != val
    if op == "is":
        return (v is None) if val == "null" else (bool(v) is (val == "true"))
    if op == "in":
        crudos = val.strip("()").split(",")
        return str(v) in [c.strip().strip('"') for c in crudos]
    if op == "lt":
        return v is not None and str(v) < val
    if op == "gte":
        return v is not None and str(v) >= val
    return True


class _Handler(BaseHTTPRequestHandler):
    datos: Datos = None

    def log_message(self, *a):
        pass


    def _partes(self):
        u = urllib.parse.urlparse(self.path)
        tabla = u.path.replace("/rest/v1/", "").strip("/")
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        return tabla, q

    def _cuerpo(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return None
        crudo = self.rfile.read(n)
        if (self.headers.get("Content-Encoding") or "").lower() == "gzip":
            self.datos.gzip_recibido += 1
            self._responde({"code": "PGRST102", "details": None, "hint": None,
                            "message": "Empty or invalid json"}, 400)
            return None
        return json.loads(crudo or b"null")

    def _filtra(self, tabla, q):
        reservadas = ("select", "order", "limit", "offset", "on_conflict")
        filas = self.datos.tabla(tabla)
        for col, cond in q.items():
            if col in reservadas:
                continue
            filas = [f for f in filas if _casa(f, col, cond)]
        if "offset" in q:
            filas = filas[int(q["offset"]):]
        if "limit" in q:
            filas = filas[:int(q["limit"])]
        return filas

    def _responde(self, obj, codigo=200, cabeceras=None):
        cuerpo = json.dumps(obj, default=str).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        for k, v in (cabeceras or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(cuerpo)


    def do_GET(self):
        tabla, q = self._partes()
        self.datos.peticiones.append(("GET", tabla))
        filas = self._filtra(tabla, q)
        cab = {}
        if "count=exact" in (self.headers.get("Prefer") or ""):
            cab["Content-Range"] = "0-%d/%d" % (max(0, len(filas) - 1), len(filas))
        self._responde(filas, 200, cab)

    def do_POST(self):
        tabla, q = self._partes()
        self.datos.peticiones.append(("POST", tabla))
        cuerpo = self._cuerpo()
        entrantes = cuerpo if isinstance(cuerpo, list) else [cuerpo]
        prefer = self.headers.get("Prefer") or ""
        claves = [c.strip() for c in (q.get("on_conflict") or "").split(",") if c.strip()]

        if len(entrantes) > 1:
            juegos = {frozenset(f.keys()) for f in entrantes if isinstance(f, dict)}
            if len(juegos) > 1:
                self._responde(
                    {"code": "PGRST102", "details": None, "hint": None,
                     "message": "All object keys must match"}, 400)
                return

        if claves and "merge-duplicates" in prefer and len(entrantes) > 1:
            vistas = set()
            for f in entrantes:
                if not isinstance(f, dict):
                    continue
                k = tuple(f.get(c) for c in claves)
                if k in vistas:
                    self._responde(
                        {"code": "21000", "details": None,
                         "hint": "Ensure that no rows proposed for insertion within "
                                 "the same command have duplicate constrained values.",
                         "message": "ON CONFLICT DO UPDATE command cannot affect "
                                    "row a second time"}, 500)
                    return
                vistas.add(k)

        for f in entrantes:
            if not isinstance(f, dict):
                continue
            for col, v in f.items():
                if col.endswith("_at") and isinstance(v, str) and _FECHA_IMPOSIBLE.match(v):
                    self._responde(
                        {"code": "22008", "details": None, "hint": None,
                         "message": 'date/time field value out of range: "%s"' % v},
                        400)
                    return

        destino = self.datos.tabla(tabla)
        salida = []
        for nueva in entrantes:
            existente = None
            if claves and "merge-duplicates" in prefer:
                existente = next(
                    (f for f in destino if all(f.get(k) == nueva.get(k) for k in claves)), None)
            if existente is not None:
                existente.update(nueva)
                salida.append(existente)
            else:
                nueva.setdefault("id", str(uuid.uuid4()))
                destino.append(nueva)
                salida.append(nueva)
        if "return=minimal" in prefer:
            self._responde([], 201)
        else:
            self._responde(salida, 201)

    def do_PATCH(self):
        tabla, q = self._partes()
        self.datos.peticiones.append(("PATCH", tabla))
        cambios = self._cuerpo() or {}
        tocadas = self._filtra(tabla, q)
        for f in tocadas:
            f.update(cambios)
        prefer = self.headers.get("Prefer") or ""
        self._responde([] if "return=minimal" in prefer else tocadas, 200)

    def do_DELETE(self):
        tabla, q = self._partes()
        self.datos.peticiones.append(("DELETE", tabla))
        fuera = self._filtra(tabla, q)
        self.datos.tablas[tabla] = [f for f in self.datos.tabla(tabla) if f not in fuera]
        self._responde([], 200)


class DoblePostgrest:

    def __init__(self):
        self.datos = Datos()
        handler = type("H", (_Handler,), {"datos": self.datos})
        self._srv = HTTPServer(("127.0.0.1", 0), handler)
        self.url = "http://127.0.0.1:%d" % self._srv.server_address[1]
        self._hilo = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self):
        self._hilo.start()
        return self

    def __exit__(self, *a):
        self._srv.shutdown()
        self._srv.server_close()
