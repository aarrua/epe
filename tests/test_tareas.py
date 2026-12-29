"""Pruebas unitarias offline para epe_tools.tareas, epe_tools.tablero y la importación de CSV."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from epe_tools.coordinacion import REVISADO, Coordinador
from epe_tools.reportes import (
    COLUMNAS_REQUERIDAS,
    ErrorReporteDefinitivo,
    importar_reporte,
    leer_reporte,
    sucursal_del_reporte,
)
from epe_tools.tablero import LectorTablero
from epe_tools.tareas import Aviso, Fin, Pregunta, TareaCancelada, Trabajador

SEMANA = "2026-W52"
CENTRO = "Sucursal Tecnica Centro"


def _csv(ruta: Path, *sucursales: str) -> Path:
    filas = [f"10000{i},Caso 1: demo,{s},A,D,1,C,1,x" for i, s in enumerate(sucursales)]
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("\n".join([",".join(COLUMNAS_REQUERIDAS), *filas]), encoding="utf-8-sig")
    return ruta


class TestTrabajador(unittest.TestCase):
    def setUp(self) -> None:
        self.trabajador = Trabajador()

    def _hasta(self, tipo: type) -> Any:
        limite = time.monotonic() + 5
        while time.monotonic() < limite:
            for mensaje in self.trabajador.mensajes():
                if isinstance(mensaje, tipo):
                    return mensaje
            time.sleep(0.01)
        self.fail(f"No llegó {tipo.__name__}")

    def test_una_tarea_a_la_vez_con_pregunta(self) -> None:
        self.assertTrue(self.trabajador.iniciar(lambda ctx: ctx.preguntar("t", "¿seguir?")))
        self.assertFalse(self.trabajador.iniciar(lambda ctx: None))
        self._hasta(Pregunta).responder(True)
        self.assertIs(self._hasta(Fin).resultado, True)
        self.assertFalse(self.trabajador.ocupado)
        self.assertTrue(self.trabajador.iniciar(lambda ctx: ctx.avisar("hola")))
        self.assertEqual(self._hasta(Aviso).texto, "hola")

    def test_cancelar_destraba_una_pregunta(self) -> None:
        self.trabajador.iniciar(lambda ctx: ctx.preguntar("t", "¿?"))
        self._hasta(Pregunta)
        self.trabajador.cancelar()
        self.assertIsInstance(self._hasta(Fin).error, TareaCancelada)

    def test_rechazar_el_login_cancela(self) -> None:
        vistos: list[bool] = []

        def tarea(ctx) -> None:
            try:
                ctx.pedir_login("Iniciá sesión y apretá Enter acá...")
            finally:
                vistos.append(ctx.cancelar.is_set())

        self.trabajador.iniciar(tarea)
        pregunta = self._hasta(Pregunta)
        self.assertIn("apretá Aceptar", pregunta.texto)
        pregunta.responder(False)
        self.assertIsInstance(self._hasta(Fin).error, TareaCancelada)
        self.assertEqual(vistos, [True])

    def test_la_logica_no_importa_tkinter(self) -> None:
        codigo = (
            "import sys, epe_tools.revision, epe_tools.tablero, epe_tools.tareas;"
            "sys.exit('tkinter' in sys.modules)"
        )
        raiz = Path(__file__).resolve().parents[1]
        self.assertEqual(subprocess.run([sys.executable, "-c", codigo], cwd=raiz).returncode, 0)


class TestTableroEImportacion(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.reportes = self.base / "reportes"

    def test_tablero_combina_reportes_y_estado(self) -> None:
        _csv(self.reportes / SEMANA / f"{CENTRO}.csv", CENTRO, CENTRO)
        _csv(self.reportes / "2026-W51" / "Sucursal Tecnica Norte.csv", "Sucursal Tecnica Norte")
        lector = LectorTablero(self.reportes)
        sin_red = lector.leer({}, SEMANA)
        self.assertTrue(sin_red.error_coordinacion)
        self.assertEqual(sin_red.sucursales, [CENTRO, "Sucursal Tecnica Norte"])
        self.assertEqual(sin_red.clientes, {CENTRO: {"1": 2}})
        self.assertEqual(sin_red.faltantes, 13)  # se esperan 14 aunque la PC conozca solo 2
        # Un archivo de otra sucursal no cuenta como reporte de Norte
        _csv(self.reportes / SEMANA / "Sucursal Tecnica Norte.csv", CENTRO)
        self.assertEqual(lector.leer({}, SEMANA).faltantes, 13)
        (self.reportes / SEMANA / "Sucursal Tecnica Norte.csv").unlink()

        red = self.base / "red"
        red.mkdir()
        Coordinador(red, "PC 2").adquirir(SEMANA, CENTRO, "1").completar({"CAMBIO_DISTRITO": 2})
        config = {"coordinacion": {"carpeta": str(red), "alias": "PC 1"}}
        tablero = lector.leer(config, SEMANA)
        self.assertEqual(tablero.error_coordinacion, "")
        self.assertEqual(tablero.estados[CENTRO, "1"].estado, REVISADO)

    def test_importar_deduce_la_sucursal_y_no_toca_el_original(self) -> None:
        origen = _csv(self.base / "descarga.csv", "Centro")
        previo = origen.read_bytes()
        sucursal = sucursal_del_reporte(leer_reporte(origen), [CENTRO, "Sucursal Tecnica Norte"])
        self.assertEqual(sucursal, CENTRO)
        destino, reporte = importar_reporte(origen, sucursal, SEMANA, self.reportes)
        self.assertEqual((destino.name, reporte.filas), (f"{CENTRO}.csv", 1))
        self.assertEqual(origen.read_bytes(), previo)
        self.assertEqual([a.name for a in destino.parent.iterdir()], [destino.name])
        with self.assertRaises(ErrorReporteDefinitivo):
            sucursal_del_reporte(leer_reporte(_csv(self.base / "dos.csv", "Centro", "Norte")))


if __name__ == "__main__":
    unittest.main()
