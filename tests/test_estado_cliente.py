"""Pruebas unitarias para epe_tools.estado_cliente."""

from __future__ import annotations

import threading
import unittest
from contextlib import contextmanager

from epe_tools.estado_cliente import (
    OpcionesEstadoCliente,
    clasificar_estado_intranet,
    clasificar_vinculacion,
    consultar_cliente_pagina,
    extraer_texto_aria_describedby,
    extraer_tooltip_crudo,
    procesar_clientes,
)


class _FakeElement:
    def __init__(self, attrs: dict[str, str | None] | None = None) -> None:
        self._attrs = attrs or {}

    def get_attribute(self, name: str) -> str | None:
        return self._attrs.get(name)


class _FakeLocator:
    def __init__(
        self,
        items: list[_FakeElement] | None = None,
        sublocators: dict[str, "_FakeLocator"] | None = None,
        wait_error: Exception | None = None,
    ) -> None:
        self._items = items or []
        self._sub = sublocators or {}
        self._wait_error = wait_error

    def count(self) -> int:
        return len(self._items)

    def nth(self, idx: int) -> "_FakeElement | _FakeLocator":
        return self._items[idx]

    @property
    def first(self) -> "_FakeLocator":
        return self

    def wait_for(self, timeout: int = 10000) -> None:
        if self._wait_error is not None:
            raise self._wait_error

    def locator(self, selector: str, **kwargs) -> "_FakeLocator":
        return self._sub.get(selector, _FakeLocator([]))

    def filter(self, **kwargs) -> "_FakeLocator":
        return self


class _FakePage:
    def __init__(
        self,
        *,
        aria_map: dict[str, str] | None = None,
        filas: list[_FakeLocator] | None = None,
        detalle_contenedores: dict[str, list[_FakeLocator]] | None = None,
        wait_error: Exception | None = None,
    ) -> None:
        self.aria_map = aria_map or {}
        self.filas = filas if filas is not None else []
        self.detalle_contenedores = detalle_contenedores or {}
        self.wait_error = wait_error
        self.busquedas: list[str] = []

    def goto(self, url: str, wait_until: str = "domcontentloaded") -> None:
        pass

    def fill(self, selector: str, value: str) -> None:
        self.busquedas.append(value)

    def click(self, selector: str) -> None:
        pass

    def wait_for_timeout(self, ms: int) -> None:
        pass

    def evaluate(self, script: str, arg: str) -> str | None:
        return self.aria_map.get(arg)

    def locator(self, selector: str, **kwargs) -> _FakeLocator:
        if selector == 'input[formcontrolname="fsClientId"]':
            return _FakeLocator([_FakeElement()], wait_error=None)
        if selector == "td":
            return _FakeLocator([_FakeElement()])
        if selector == "tr":
            return _FakeLocator(self.filas, wait_error=self.wait_error)
        if selector in self.detalle_contenedores:
            return _FakeLocator(self.detalle_contenedores[selector])
        return _FakeLocator([])


class TestEstadoCliente(unittest.TestCase):
    def test_extraer_aria_describedby_unico_multiple_e_inexistente(self) -> None:
        dom = {
            "cdk-describedby-message-12": "  Estado: Sin datos  ",
            "cdk-describedby-message-13": "Detalle extra",
        }
        resolver = dom.get

        self.assertEqual(
            extraer_texto_aria_describedby("cdk-describedby-message-12", resolver),
            "Estado: Sin datos",
        )
        self.assertEqual(
            extraer_texto_aria_describedby(
                "cdk-describedby-message-12 cdk-describedby-message-13",
                resolver,
            ),
            "Estado: Sin datos Detalle extra",
        )
        self.assertEqual(
            extraer_texto_aria_describedby("cdk-inexistente", resolver),
            "",
        )

    def test_extraer_tooltip_crudo_con_fallback_mattooltip(self) -> None:
        dom = {"cdk-describedby-message-99": "Estado: Sin datos"}
        # Caso normalizadoFont: prioriza aria-describedby
        txt_aria = extraer_tooltip_crudo(
            {"aria-describedby": "cdk-describedby-message-99", "mattooltip": "Respaldo"},
            dom.get,
            preferir_aria=True,
        )
        self.assertEqual(txt_aria, "Estado: Sin datos")

        # Fallback a mattooltip cuando aria-describedby no existe en el DOM
        txt_fb = extraer_tooltip_crudo(
            {"aria-describedby": "cdk-no-existe", "mattooltip": "Estado: Normalizado"},
            dom.get,
            preferir_aria=True,
        )
        self.assertEqual(txt_fb, "Estado: Normalizado")

        # Caso vinculadoFont: prioriza mattooltip y hace fallback a aria-describedby
        txt_vinc = extraer_tooltip_crudo(
            {"aria-describedby": "cdk-describedby-message-99", "mattooltip": ""},
            dom.get,
            preferir_aria=False,
        )
        self.assertEqual(txt_vinc, "Estado: Sin datos")

    def test_clasificacion_conservadora_vinculacion(self) -> None:
        self.assertEqual(
            clasificar_vinculacion(["Cliente Vinculado", "Cliente Vinculado"]),
            "VINCULADO",
        )
        self.assertEqual(
            clasificar_vinculacion(["Cliente Desvinculado"]),
            "DESVINCULADO",
        )
        self.assertEqual(
            clasificar_vinculacion(["Cliente Vinculado", "Cliente Desvinculado"]),
            "REVISAR (estados mezclados)",
        )
        self.assertEqual(
            clasificar_vinculacion(["Cliente Vinculado", None]),
            "REVISAR (estados mezclados)",
        )
        self.assertEqual(
            clasificar_vinculacion([]),
            "REVISAR (no se pudo leer)",
        )
        self.assertEqual(
            clasificar_vinculacion(["Otro texto"]),
            "REVISAR (estado desconocido)",
        )

    def test_clasificar_estado_intranet(self) -> None:
        self.assertEqual(
            clasificar_estado_intranet(["Estado: Sin datos"]),
            "Estado: Sin datos",
        )
        self.assertEqual(clasificar_estado_intranet([]), "NO_DISPONIBLE")
        self.assertEqual(
            clasificar_estado_intranet(["Estado: A", "Estado: B"]),
            "REVISAR (estados intranet mezclados)",
        )

    def test_consultar_cliente_pagina_lee_vinculacion_y_normalizado_en_fila(self) -> None:
        fila = _FakeLocator(
            sublocators={
                "i.vinculadoFont": _FakeLocator([_FakeElement({"mattooltip": "Cliente Vinculado"})]),
                "i.normalizadoFont": _FakeLocator(
                    [_FakeElement({"aria-describedby": "cdk-describedby-message-12"})]
                ),
            }
        )
        # Reutilizamos _FakeLocator pero simulando filas.first -> fila
        class _FilaWrapper(_FakeLocator):
            @property
            def first(self):
                return fila

        pagina = _FakePage(
            aria_map={"cdk-describedby-message-12": "Estado: Sin datos"},
            filas=[fila],
        )
        # Ajusta filas.first para que devuelva el sublocator de la fila
        orig_locator = pagina.locator

        def patched_locator(selector: str, **kwargs):
            if selector == "tr":
                return _FilaWrapper([fila], sublocators=fila._sub)
            return orig_locator(selector, **kwargs)

        pagina.locator = patched_locator  # type: ignore[method-assign]

        estado, intranet, error = consultar_cliente_pagina(pagina, "100001")
        self.assertEqual(estado, "VINCULADO")
        self.assertEqual(intranet, "Estado: Sin datos")
        self.assertFalse(error)

    def test_consultar_cliente_pagina_normalizado_en_panel_detalle_o_ambiguo(self) -> None:
        fila_sin_norm = _FakeLocator(
            sublocators={
                "i.vinculadoFont": _FakeLocator([_FakeElement({"mattooltip": "Cliente Desvinculado"})]),
                "i.normalizadoFont": _FakeLocator([]),
            }
        )

        class _FilaWrapper(_FakeLocator):
            @property
            def first(self):
                return fila_sin_norm

        panel_unico = _FakeLocator(
            sublocators={
                "i.normalizadoFont": _FakeLocator(
                    [_FakeElement({"aria-describedby": "cdk-describedby-message-7"})]
                ),
            }
        )

        def crear_pagina(paneles):
            pagina = _FakePage(
                aria_map={"cdk-describedby-message-7": "Estado: Normalizado"},
                filas=[fila_sin_norm],
                detalle_contenedores={".card": paneles},
            )
            orig_locator = pagina.locator

            def patched_locator(selector: str, **kwargs):
                if selector == "tr":
                    return _FilaWrapper([fila_sin_norm], sublocators=fila_sin_norm._sub)
                return orig_locator(selector, **kwargs)

            pagina.locator = patched_locator  # type: ignore[method-assign]
            return pagina

        # Panel único con ID coincide -> extrae texto
        estado, intranet, _ = consultar_cliente_pagina(crear_pagina([panel_unico]), "100002")
        self.assertEqual(estado, "DESVINCULADO")
        self.assertEqual(intranet, "Estado: Normalizado")

        # Dos paneles ambiguos -> marca REVISAR
        estado2, intranet2, _ = consultar_cliente_pagina(
            crear_pagina([panel_unico, panel_unico]),
            "100002",
        )
        self.assertEqual(estado2, "DESVINCULADO")
        self.assertEqual(intranet2, "REVISAR")

    def test_procesar_clientes_frena_por_errores_y_respeta_cancel_event(self) -> None:
        class _FailingPage(_FakePage):
            def __init__(self) -> None:
                super().__init__(wait_error=TimeoutError("timeout simulado"))

        @contextmanager
        def fake_factory():
            yield _FailingPage()

        # Freno por max_errores = 2 en modo dom
        resultados: list[dict] = []
        resumen = procesar_clientes(
            ["1", "2", "3", "4"],
            {"normalizer": {"url": ""}},
            OpcionesEstadoCliente(modo="dom", max_errores=2, login_manual=True),
            on_result=resultados.append,
            page_factory=fake_factory,
            input_fn=lambda _: "",
            notificar_fn=lambda _: None,
        )
        self.assertTrue(resumen.detenido_por_errores)
        self.assertEqual(resumen.procesados, 2)
        self.assertEqual(len(resultados), 2)
        self.assertEqual(resultados[0]["estado"], "REVISAR (no se pudo leer)")

        # Cancelación inmediata vía cancel_event
        ev = threading.Event()
        ev.set()
        resumen_cancel = procesar_clientes(
            ["1", "2"],
            {"normalizer": {"url": ""}},
            OpcionesEstadoCliente(modo="dom", login_manual=True),
            cancel_event=ev,
            page_factory=fake_factory,
            input_fn=lambda _: "",
            notificar_fn=lambda _: None,
        )
        self.assertTrue(resumen_cancel.cancelado)
        self.assertEqual(resumen_cancel.procesados, 0)

    def test_procesar_clientes_modo_api_por_lotes_con_interceptor(self) -> None:
        import json

        class _FakeApiResp:
            def __init__(self, status: int, body: str) -> None:
                self.status = status
                self._body = body

            def text(self) -> str:
                return self._body

        class _FakeReqCtx:
            def __init__(self) -> None:
                self.calls = 0

            def get(self, url: str, *, params=None, headers=None, timeout=30000):
                self.calls += 1
                ids = (params or {}).get("fsClientIds", "").split(",")
                payload = [
                    {
                        "fsClientId": cid,
                        "fullName": "Nombre Privado",
                        "vinculado": "SI",
                        "estado": "Sin datos",
                        "normalizado": "SI",
                        "area": "  Área Centro ",
                    }
                    for cid in reversed(ids)
                ]
                return _FakeApiResp(200, json.dumps(payload))

        class _FakeApiPage(_FakePage):
            def __init__(self) -> None:
                super().__init__()
                self._handlers: dict[str, list] = {}
                self.context = type("Ctx", (), {"request": _FakeReqCtx()})()

            def on(self, event: str, fn) -> None:
                self._handlers.setdefault(event, []).append(fn)

            def click(self, selector: str) -> None:
                req = type(
                    "Req",
                    (),
                    {
                        "url": "https://api.ejemplo.local/clientes?fsClientIds=501",
                        "header_value": staticmethod(
                            lambda k: "jwt-demo" if k.lower() == "authorization" else None
                        ),
                    },
                )()
                for fn in self._handlers.get("request", []):
                    fn(req)

        @contextmanager
        def fake_api_factory():
            p = _FakeApiPage()
            yield p.context, p

        resultados: list[dict] = []
        resumen = procesar_clientes(
            ["501", "502", "503"],
            {"normalizer": {"url": ""}},
            OpcionesEstadoCliente(modo="api", tamano_lote=2, caso="5", login_manual=True),
            on_result=resultados.append,
            page_factory=fake_api_factory,
            input_fn=lambda _: "",
            notificar_fn=lambda _: None,
        )
        self.assertEqual(resumen.procesados, 3)
        self.assertEqual([r["id"] for r in resultados], ["501", "502", "503"])
        self.assertEqual(resultados[0]["estado"], "VINCULADO")
        self.assertEqual(resultados[0]["estado_intranet"], "Sin datos")
        self.assertEqual(resultados[0]["area"], "Área Centro")
        self.assertEqual(resultados[0]["caso"], "5")


if __name__ == "__main__":
    unittest.main()
