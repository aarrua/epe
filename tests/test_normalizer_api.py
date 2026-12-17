"""Pruebas unitarias offline para epe_tools.normalizer_api."""

from __future__ import annotations

import json
import unittest

from epe_tools.normalizer_api import (
    CapturaCredencialesApi,
    ErrorPermanenteApi,
    SesionApiVencidaError,
    consultar_lote_con_resiliencia,
    dividir_en_lotes,
    es_peticion_clientes,
    extraer_endpoint_base,
    parsear_respuesta_http,
    parsear_respuesta_lote,
)


class _FakeResponse:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body

    def text(self) -> str:
        return self._body


class _FakeRequestContext:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    def get(self, url: str, *, params=None, headers=None, timeout=30000) -> _FakeResponse:
        self.calls.append(
            {
                "url": url,
                "params": dict(params or {}),
                "headers": dict(headers or {}),
                "timeout": timeout,
            }
        )
        return self._responses.pop(0)


class _FakeOutgoingRequest:
    def __init__(self, url: str, auth: str | None) -> None:
        self.url = url
        self._auth = auth

    def header_value(self, name: str) -> str | None:
        if name.lower() == "authorization":
            return self._auth
        return None


class _FakeBrowserPage:
    def __init__(self, trigger_url: str, trigger_auth: str) -> None:
        self._handlers: dict[str, list] = {}
        self._trigger_url = trigger_url
        self._trigger_auth = trigger_auth

    def on(self, event: str, fn) -> None:
        self._handlers.setdefault(event, []).append(fn)

    def fill(self, selector: str, value: str) -> None:
        pass

    def click(self, selector: str) -> None:
        for fn in self._handlers.get("request", []):
            fn(_FakeOutgoingRequest(self._trigger_url, self._trigger_auth))

    def wait_for_timeout(self, ms: int) -> None:
        pass


class TestNormalizerApi(unittest.TestCase):
    def test_dividir_en_lotes(self) -> None:
        self.assertEqual(dividir_en_lotes(["1", "2", "3", "4", "5"], 2), [["1", "2"], ["3", "4"], ["5"]])
        with self.assertRaises(ValueError):
            dividir_en_lotes(["1"], 0)

    def test_captura_dinamica_y_disparo_inicial_en_memoria(self) -> None:
        url_saliente = "https://api.ejemplo.local/clientes/buscar?fsClientIds=1001&meterIds=&prf=&distritos="
        self.assertTrue(es_peticion_clientes(url_saliente))
        self.assertEqual(
            extraer_endpoint_base(url_saliente),
            "https://api.ejemplo.local/clientes/buscar",
        )

        pagina = _FakeBrowserPage(url_saliente, "token-jwt-ficticio")
        captura = CapturaCredencialesApi()
        endpoint, token = captura.asegurar_captura(pagina, "1001")
        self.assertEqual(endpoint, "https://api.ejemplo.local/clientes/buscar")
        self.assertEqual(token, "token-jwt-ficticio")

        captura.invalidar_token()
        self.assertFalse(captura.lista())

    def test_parsear_lote_desordenado_limpieza_y_sin_pii(self) -> None:
        lote = ["100001", "100002", "100003", "100004"]
        registros = [
            {
                "fsClientId": "100002",
                "fullName": "Persona Ficticia Dos",
                "planRutaFolio": "99/99/99",
                "fullAddress": "Calle Falsa 456",
                "vinculado": " no ",
                "estado": " Sin datos ",
                "normalizado": " NO ",
                "sucursal": " Centro ",
                "area": "   Área Norte ",
                "distrito": " Distrito A ",
                "distritoId": 12,
                "streetName": " Av. Ejemplo ",
                "streetNumber": "456",
            },
            {
                "fsClientId": "100001",
                "fullName": "Persona Ficticia Uno",
                "planRutaFolio": "11/22/33",
                "fullAddress": "Calle Demo 123",
                "vinculado": "SI",
                "estado": "Sin datos",
                "normalizado": "SI",
                "sucursal": "Sur",
                "area": "  Área Sur",
                "distrito": "Distrito B",
                "distritoId": "34",
                "streetName": "Calle Demo",
                "streetNumber": "",
                "numero": "123",
            },
            {
                "fsClientId": "100003",
                "vinculado": "QUIZAS",
                "estado": "Pendiente",
                "normalizado": "NO",
            },
        ]

        filas = parsear_respuesta_lote(lote, registros, caso="2.5")
        self.assertEqual([f["id"] for f in filas], lote)

        # 100001 emparejado aunque vino segundo en el JSON
        f1 = filas[0]
        self.assertEqual(f1["caso"], "2.5")
        self.assertEqual(f1["estado"], "VINCULADO")
        self.assertEqual(f1["estado_intranet"], "Sin datos")
        self.assertEqual(f1["normalizado"], "SI")
        self.assertEqual(f1["area"], "Área Sur")
        self.assertEqual(f1["altura"], "123")
        self.assertNotIn("fullName", f1)
        self.assertNotIn("planRutaFolio", f1)
        self.assertNotIn("fullAddress", f1)

        # 100002 con espacios limpiados en area y estado
        f2 = filas[1]
        self.assertEqual(f2["estado"], "DESVINCULADO")
        self.assertEqual(f2["area"], "Área Norte")
        self.assertEqual(f2["estado_intranet"], "Sin datos")
        self.assertEqual(f2["calle"], "Av. Ejemplo")
        self.assertEqual(f2["altura"], "456")

        # 100003 valor inesperado en vinculado -> REVISAR
        f3 = filas[2]
        self.assertTrue(f3["estado"].startswith("REVISAR (vinculacion inesperada: QUIZAS)"))

        # 100004 ausente -> REVISAR
        f4 = filas[3]
        self.assertEqual(f4["estado"], "REVISAR (no devuelto por API)")

    def test_duplicado_conflictivo_e_identico(self) -> None:
        lote = ["200001", "200002"]
        registros = [
            {"fsClientId": "200001", "vinculado": "SI", "estado": "Sin datos"},
            {"fsClientId": "200001", "vinculado": "NO", "estado": "Sin datos"},
            {"fsClientId": "200002", "vinculado": "SI", "estado": "Ok"},
            {"fsClientId": "200002", "vinculado": "SI", "estado": "Ok"},
        ]
        filas = parsear_respuesta_lote(lote, registros)
        self.assertEqual(filas[0]["estado"], "REVISAR (duplicado en API)")
        self.assertEqual(filas[1]["estado"], "VINCULADO")

    def test_html_en_200_y_reautenticacion_y_backoff(self) -> None:
        with self.assertRaises(SesionApiVencidaError):
            parsear_respuesta_http(200, "<!DOCTYPE html><html><body>Login</body></html>")

        with self.assertRaises(ErrorPermanenteApi):
            parsear_respuesta_http(400, "distritos required")

        # Secuencia: 401 -> reautentica -> 500 -> backoff -> 200 JSON válido
        ctx = _FakeRequestContext(
            [
                _FakeResponse(401, "Unauthorized"),
                _FakeResponse(500, "Server busy"),
                _FakeResponse(200, json.dumps([{"fsClientId": "300001", "vinculado": "SI", "estado": "Sin datos"}])),
            ]
        )
        reauth_calls = 0
        sleeps: list[float] = []

        def fake_reauth() -> tuple[str, str]:
            nonlocal reauth_calls
            reauth_calls += 1
            return "https://api.ejemplo.local/clientes", "token-nuevo"

        datos = consultar_lote_con_resiliencia(
            ["300001"],
            obtener_credenciales=lambda: ("https://api.ejemplo.local/clientes", "token-viejo"),
            reautenticar=fake_reauth,
            request_context=ctx,
            backoff_delays=(1.5, 3.0),
            sleep_fn=sleeps.append,
            notificar_fn=lambda _: None,
        )

        self.assertEqual(reauth_calls, 1)
        self.assertEqual(sleeps, [1.5])
        self.assertEqual(len(ctx.calls), 3)
        self.assertEqual(ctx.calls[0]["headers"]["authorization"], "token-viejo")
        self.assertNotIn("if-none-match", {k.lower() for k in ctx.calls[0]["headers"]})
        self.assertEqual(ctx.calls[2]["headers"]["authorization"], "token-nuevo")
        self.assertEqual(ctx.calls[2]["params"], {"fsClientIds": "300001", "meterIds": "", "prf": "", "distritos": ""})
        self.assertEqual(datos[0]["fsClientId"], "300001")


if __name__ == "__main__":
    unittest.main()
