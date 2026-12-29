"""SiteGIS falso servido dentro de Chrome, con clientes y datos personales inventados."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

BASE = "https://sitegis.ejemplo.local/"
TELEFONO = "000-TELEFONO-INVENTADO"
CORREO = "persona.inventada@ejemplo.local"
NOMBRE = "NOMBRE INVENTADO"
DATOS_PERSONALES = (TELEFONO, CORREO, NOMBRE)
AREAS = {
    "1": {"name": "Sucursal Demo", "class": 8010, "parent": 0},
    "2": {"name": "Area Demo", "class": 8011, "parent": 1},
    "10": {"name": "Distrito A", "class": 8012, "parent": 2},
    "11": {"name": "Distrito B", "class": 8012, "parent": 2},
}


def registro(cid: str, vinculacion: str = "1", distrito: str = "10") -> dict[str, Any]:
    return {
        "id": cid, "vinculacion": vinculacion, "area1_id": "1", "area2_id": "2", "area3_id": distrito,
        "area3": "Distrito A", "suministroId": int(cid.replace("-", "")),
        "nombre": NOMBRE, "tel1": TELEFONO, "correo": CORREO,
    }


# ID -> registros que devuelve /client
CLIENTES: dict[str, list[dict[str, Any]]] = {
    "900001": [registro("900001")],
    "900002": [registro("900002")],  # en el mapa cae en otro distrito
    "900003": [registro("900003", "0")],
    "900004": [],  # no encontrado
    "900005": [registro("900005", "1"), registro("900005", "0")],  # ambiguo
    "900006": [registro("900006"), registro("900006")],  # duplicado idéntico
    "900007": [registro("900007", "7")],
    "900008": [registro("900008")],  # sin geometría
    "900-9": [registro("900-9")],
}
# ID -> x de su geometría; la x decide el área
GEOMETRIAS = {"900001": 110000, "900002": 120000, "900005": 110000, "900006": 110000, "900-9": 110000}
AREA_POR_X = {"110000": "10", "120000": "11"}

_AJAX = """
window.$ = { ajax: (o) => {
    const t = window.top; t.__enVuelo = (t.__enVuelo || 0) + 1;
    t.__maximo = Math.max(t.__maximo || 0, t.__enVuelo);
    fetch(o.url + "?" + new URLSearchParams(o.data))
        .then(async (r) => {
            t.__enVuelo--;
            if (!r.ok) return o.error({ status: r.status }, "error", "");
            window[o.data.var] = await r.json();
            o.success();
        })
        .catch(() => { t.__enVuelo--; o.error({ status: 0 }, "error", ""); });
} };
"""
_PRINCIPAL = (
    f"<!doctype html><script>window.AREANAMES = {json.dumps(AREAS)};{_AJAX}</script>"
    '<iframe name="mapa_iframe" src="/mapa"></iframe>'
)
# El mapa queda listo un rato después que la página, como en el sistema real
_MAPA = f"<!doctype html><script>setTimeout(() => {{ window.URLBASE = '/server/';{_AJAX} }}, 1200);</script>"


class SiteGisFalso:
    """Atiende las peticiones de una pestaña y anota lo pedido."""

    def __init__(self, pagina: Any) -> None:
        self.busquedas_client: list[list[str]] = []
        self.fallar_lote = 0  # cuántas veces responder 500 a /client por lote
        self.fallar_xy = 0  # cuántas veces responder 500 a coordinates/xy
        self.cortar_lote = False
        pagina.route(f"{BASE}**", self._atender)

    def _atender(self, ruta: Any) -> None:
        url = urlsplit(ruta.request.url)
        consulta = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/client":
            return self._client(ruta)
        if url.path == "/server/db/search":
            x = GEOMETRIAS.get(consulta["name"])
            objetos = [] if x is None else [{"id": 1, "name": consulta["name"], "is_geo": 1, "pts": [x, 200000]}]
            return ruta.fulfill(json={"arr": objetos})
        if url.path == "/server/coordinates/xy/":
            if self.fallar_xy:
                self.fallar_xy -= 1
                return ruta.fulfill(status=500, body="error")
            return ruta.fulfill(json={"area": AREA_POR_X.get(consulta["x"])})
        cuerpo = _MAPA if url.path == "/mapa" else _PRINCIPAL
        return ruta.fulfill(content_type="text/html; charset=utf-8", body=cuerpo)

    def _client(self, ruta: Any) -> None:
        pedido = json.loads(parse_qs(ruta.request.post_data)["request"][0])
        ids = [busqueda["value"] for busqueda in pedido["search"]]
        self.busquedas_client.append(ids)
        por_lote = pedido["searchLogic"] == "OR"
        if por_lote and self.fallar_lote:
            self.fallar_lote -= 1
            return ruta.fulfill(status=500, body=CORREO)
        registros = [r for cid in ids for r in CLIENTES.get(cid, [])]
        total = len(registros) + (1 if por_lote and self.cortar_lote else 0)
        ruta.fulfill(json={"status": "success", "total": total, "records": registros})
