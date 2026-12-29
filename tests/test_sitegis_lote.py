"""Método por lote de SiteGIS: reglas puras y recorrido real en Chrome contra un SiteGIS falso."""

from __future__ import annotations

import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from unittest.mock import patch

from epe_tools import sitegis
from epe_tools.fuentes import DestinoCsvLocal
from epe_tools.navegador import NavegadorCerrado, abrir_sesion_chrome
from epe_tools.sitegis import (
    COLUMNAS_MAPA,
    ErrorTransitorioSiteGis,
    OpcionesSiteGis,
    agrupar_registros_lote,
    clasificar_error_evaluacion,
    motivo_seguro,
    procesar_sitegis,
    recortar_registro,
    resolver_metodo,
    resolver_simultaneas,
)
from tests.sitegis_falso import BASE, CLIENTES, DATOS_PERSONALES, SiteGisFalso, registro

CONFIG = {"sitegis": {"url": BASE}}


class TargetClosedError(Exception):
    """Mismo nombre que la excepción de Playwright."""


class TestReglasDelLote(unittest.TestCase):
    def test_recorta_los_datos_personales(self) -> None:
        limpio = recortar_registro(registro("900001"))
        self.assertLessEqual(set(limpio), set(sitegis.CAMPOS_CLIENT))
        for dato in DATOS_PERSONALES:
            self.assertNotIn(dato, str(limpio))

    def test_reparte_por_id_y_deja_afuera_lo_que_no_vino(self) -> None:
        respuesta = {"status": "success", "total": 2, "records": [registro("900001"), registro("900001", "0")]}
        por_id = agrupar_registros_lote(["900001", "900004"], respuesta)
        self.assertEqual(list(por_id), ["900001"])
        self.assertEqual(len(por_id["900001"]), 2)

    def test_ante_la_duda_no_usa_el_lote(self) -> None:
        uno = [registro("900001")]
        for respuesta in (
            {"status": "success", "total": 5, "records": uno},  # cortada
            {"status": "success", "records": uno},  # sin total
            {"status": "error", "total": 1, "records": uno},
            {"status": "success", "total": 1, "records": [registro("999999")]},  # otro cliente
            {"status": "success", "total": 1, "records": None},
            None,
        ):
            with self.subTest(respuesta=str(respuesta)[:60]):
                self.assertEqual(agrupar_registros_lote(["900001"], respuesta), {})
        lleno = {"status": "success", "total": 1, "records": uno}
        self.assertEqual(agrupar_registros_lote(["900001"], lleno, limite=1), {})

    def test_configuracion_de_metodo_y_simultaneas(self) -> None:
        avisos: list[str] = []
        self.assertEqual(resolver_metodo(None, {}, avisos.append), "lote")
        self.assertEqual(resolver_metodo(None, {"metodo": " Individual "}, avisos.append), "individual")
        self.assertEqual(resolver_metodo("individual", {"metodo": "lote"}, avisos.append), "individual")
        self.assertEqual(sitegis.METODO_POR_DEFECTO, "lote")
        self.assertEqual(resolver_simultaneas(None, {}, avisos.append), 1)
        self.assertEqual(resolver_simultaneas(None, {"simultaneas": "3"}, avisos.append), 3)
        self.assertEqual(resolver_simultaneas(2, {"simultaneas": "4"}, avisos.append), 2)
        self.assertEqual(avisos, [])
        self.assertEqual(resolver_simultaneas(None, {"simultaneas": "20"}, avisos.append), 4)
        self.assertEqual(resolver_simultaneas(None, {"simultaneas": "0"}, avisos.append), 1)
        self.assertEqual(resolver_simultaneas(None, {"simultaneas": "valor-raro"}, avisos.append), 1)
        self.assertEqual(resolver_metodo(None, {"metodo": "valor-raro"}, avisos.append), "lote")
        self.assertNotIn("valor-raro", " ".join(avisos))

    def test_chrome_cerrado_no_es_transitorio(self) -> None:
        for error in (TargetClosedError("x"), RuntimeError("Target page, context or browser has been closed")):
            self.assertIsInstance(clasificar_error_evaluacion(error), NavegadorCerrado)

    def test_los_mensajes_no_repiten_direcciones_ni_texto_desconocido(self) -> None:
        for texto in ("https://interno.ejemplo.local/server/xy (timeout)", "//interno.ejemplo.local/server/xy"):
            motivo = motivo_seguro(ErrorTransitorioSiteGis(texto))
            self.assertNotIn("interno", motivo)
        self.assertEqual(motivo_seguro(ValueError(DATOS_PERSONALES[1])), "ValueError")

    def test_datos_personales_no_salen_ni_con_errores(self) -> None:
        """Página falsa que devuelve registros completos o falla citando datos personales."""

        class PaginaFalsa:
            def goto(self, *_a: Any, **_k: Any) -> None:
                pass

            def wait_for_function(self, *_a: Any, **_k: Any) -> None:
                pass

            def wait_for_timeout(self, _ms: float) -> None:
                pass

            def evaluate(self, script: str, arg: Any = None) -> Any:
                if arg is None:
                    return True
                if arg == "900001":
                    return {"records": [registro("900001", "0")]}
                raise RuntimeError(f"falló leyendo {DATOS_PERSONALES}")

        filas: list[dict[str, str]] = []
        avisos: list[str] = []
        eventos: list[dict[str, Any]] = []
        for metodo in ("individual", "lote"):
            procesar_sitegis(
                ["900001", "900002"], CONFIG, OpcionesSiteGis(metodo=metodo, pausa=0),
                page_factory=lambda: nullcontext(PaginaFalsa()), on_result=filas.append,
                on_progress=eventos.append, notificar_fn=avisos.append,
            )
        self.assertEqual([f["estado"] for f in filas], ["DESVINCULADO", "ERROR (RuntimeError)"] * 2)
        for dato in DATOS_PERSONALES:
            self.assertNotIn(dato, f"{filas} {avisos} {eventos}")


class TestContraSiteGisFalso(unittest.TestCase):
    """Ejecuta el JavaScript real en Chrome sin ventana, con un perfil temporal."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls._tmp.cleanup)
        sesion = abrir_sesion_chrome(ruta_perfil=Path(cls._tmp.name) / "perfil", headless=True)
        try:
            cls.contexto, _ = sesion.__enter__()
        except Exception as exc:
            raise unittest.SkipTest(f"No se pudo abrir Chrome: {type(exc).__name__}") from exc
        cls.addClassCleanup(sesion.__exit__, None, None, None)

    def setUp(self) -> None:
        self.devuelto: list[Any] = []  # todo lo que pasa del navegador a Python

    def _correr(self, metodo: str, simultaneas: int = 1, ids: list[str] | None = None, **fallas: Any):
        pagina = self.contexto.new_page()
        self.addCleanup(pagina.close)
        falso = SiteGisFalso(pagina)
        for nombre, valor in fallas.items():
            setattr(falso, nombre, valor)
        evaluar = pagina.evaluate

        def anotar(*args: Any) -> Any:
            valor = evaluar(*args)
            self.devuelto.append(valor)
            return valor

        pagina.evaluate = anotar
        filas: list[dict[str, str]] = []
        avisos: list[str] = []
        procesar_sitegis(
            ids or list(CLIENTES), CONFIG,
            OpcionesSiteGis(metodo=metodo, simultaneas=simultaneas, pausa=0, backoff_delays=(0.05,), jitter_max=0),
            page_factory=lambda: nullcontext(pagina), on_result=filas.append, notificar_fn=avisos.append,
        )
        maximo = evaluar("() => window.__maximo || 0")
        return filas, avisos, falso, maximo

    def test_lote_da_las_mismas_filas_que_el_metodo_anterior(self) -> None:
        referencia, avisos, _, _ = self._correr("individual")
        self.assertEqual(avisos, [])  # el primer cliente espera a que el mapa esté listo
        estados = {f["id"]: f["estado"] for f in referencia}
        self.assertEqual(estados["900004"], "REVISAR (no encontrado)")
        self.assertEqual(estados["900005"], "REVISAR (múltiples registros ambiguos)")
        self.assertEqual({f["id"]: f["coincide_distrito"] for f in referencia}["900002"], "NO")
        for simultaneas in (1, 4):
            with self.subTest(simultaneas=simultaneas):
                filas, avisos, falso, maximo = self._correr("lote", simultaneas)
                self.assertEqual(filas, referencia)
                self.assertEqual(avisos, [])
                # Un lote y, aparte, solo el que no volvió
                self.assertEqual(falso.busquedas_client, [list(CLIENTES), ["900004"]])
                self.assertEqual(maximo > 1, simultaneas > 1)

    def test_datos_personales_no_salen_del_navegador_ni_llegan_al_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "resultados_mapa.csv"
            for metodo in ("individual", "lote"):
                destino = DestinoCsvLocal(ruta, COLUMNAS_MAPA, sobrescribir=True)
                destino.cargar_procesados()
                filas, avisos, _, _ = self._correr(metodo)
                for fila in filas:
                    destino.escribir_fila(fila)
                destino.cerrar()
                todo = f"{ruta.read_text(encoding='utf-8-sig')} {avisos} {self.devuelto}"
                for dato in DATOS_PERSONALES:
                    self.assertNotIn(dato, todo)

    def test_lote_cortado_o_con_error_se_consulta_de_a_uno(self) -> None:
        referencia, _, _, _ = self._correr("individual")
        for fallas in ({"cortar_lote": True}, {"fallar_lote": 1}):
            with self.subTest(**fallas):
                filas, avisos, falso, _ = self._correr("lote", 4, **fallas)
                self.assertEqual(filas, referencia)
                self.assertEqual(falso.busquedas_client[1:], [[cid] for cid in CLIENTES])
                for dato in DATOS_PERSONALES:
                    self.assertNotIn(dato, " ".join(avisos))

    def test_un_5xx_baja_a_una_consulta_a_la_vez(self) -> None:
        ids = ["900001", "900002", "900006", "900-9"]
        referencia, _, _, _ = self._correr("individual", ids=ids)
        with patch.object(sitegis, "TAMANO_LOTE_CLIENT", 2):
            filas, avisos, _, _ = self._correr("lote", 2, ids, fallar_xy=1)
        self.assertEqual(filas, referencia)
        self.assertTrue(any("1 consulta a la vez" in a for a in avisos))
        with patch.object(sitegis, "TAMANO_LOTE_CLIENT", 4):
            _, _, _, maximo = self._correr("lote", 4, ids * 2, fallar_lote=1)
        self.assertEqual(maximo, 1)

    def test_chrome_cerrado_corta_enseguida_y_sin_filas_de_error(self) -> None:
        for metodo in ("individual", "lote"):
            with self.subTest(metodo=metodo), patch.object(sitegis, "TAMANO_LOTE_CLIENT", 2):
                pagina = self.contexto.new_page()
                SiteGisFalso(pagina)
                filas: list[dict[str, str]] = []

                def cerrar_tras_la_segunda(fila: dict[str, str]) -> None:
                    filas.append(fila)
                    if len(filas) == 2:
                        pagina.close()

                inicio = time.monotonic()
                with self.assertRaisesRegex(NavegadorCerrado, "TargetClosedError"):
                    procesar_sitegis(
                        list(CLIENTES), CONFIG, OpcionesSiteGis(metodo=metodo, pausa=0),
                        page_factory=lambda: nullcontext(pagina), on_result=cerrar_tras_la_segunda,
                        notificar_fn=lambda _: None,
                    )
                self.assertLess(time.monotonic() - inicio, 10)
                self.assertEqual(len(filas), 2)


if __name__ == "__main__":
    unittest.main()
