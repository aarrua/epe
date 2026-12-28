"""Pruebas de la ventana con servicios falsos, sin Chrome y sin mostrarla en pantalla."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

import app_escritorio
from app_escritorio import COLORES, App, texto_celda
from epe_tools.config import cargar_config, guardar_config
from epe_tools.coordinacion import EN_CURSO, LIBRE, REVISADO, Coordinador, EstadoCaso
from epe_tools.reportes import (
    COLUMNAS_REQUERIDAS,
    DESCARGADA,
    DESCARGANDO,
    EN_ESPERA,
    FALLIDA,
    ReporteCasos,
    ResultadoSucursal,
    ruta_reporte,
    semana_iso,
)
from epe_tools.revision import HECHO, SALTEADO_EN_CURSO, ResultadoCaso, ResumenRevision

CENTRO = "Sucursal Tecnica Centro"
NORTE = "Sucursal Tecnica Norte"
OESTE = "Sucursal Tecnica Oeste"


class TestTextoCelda(unittest.TestCase):
    def test_textos_y_colores(self) -> None:
        en_curso = EstadoCaso(CENTRO, "1", EN_CURSO, "PC 2")
        revisado = EstadoCaso(CENTRO, "1", REVISADO, "PC 3")
        self.assertEqual(texto_celda(en_curso, 5), ("● PC 2", COLORES[EN_CURSO]))
        self.assertEqual(texto_celda(revisado, None), ("✓ PC 3", COLORES[REVISADO]))
        self.assertEqual(texto_celda(EstadoCaso(CENTRO, "1"), 5), ("5", COLORES[LIBRE]))
        self.assertEqual(texto_celda(EstadoCaso(CENTRO, "1", EN_CURSO, "PC Mesa Entradas 7"), 5)[0], "● PC Mesa En…")
        self.assertEqual(texto_celda(None, 0)[0], "–")
        self.assertEqual(texto_celda(None, None)[0], "")


class TestApp(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        entorno = patch.dict(os.environ, {"LOCALAPPDATA": str(self.base)})
        entorno.start()
        self.addCleanup(entorno.stop)
        self.semana = semana_iso()
        red = self.base / "red"
        red.mkdir()
        self.otra = Coordinador(red, "PC 2")
        config = cargar_config()
        config["coordinacion"] |= {"carpeta": str(red), "alias": "PC 1"}
        config["cromo"]["url"] = "https://cromo.ejemplo.local"
        guardar_config(config)
        self._reporte(CENTRO, "1", "1", "2.5")

        self.dialogos: list[tuple[str, str]] = []
        self.respuesta = True
        for nombre in ("askyesno", "askokcancel", "showwarning", "showerror", "showinfo"):
            parche = patch.object(app_escritorio.messagebox, nombre, side_effect=self._dialogo(nombre))
            parche.start()
            self.addCleanup(parche.stop)

    def _reporte(self, sucursal: str, *casos: str) -> None:
        ruta = ruta_reporte(sucursal, self.semana)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        filas = [f"10000{i},Caso {c}: demo,{sucursal},A,D,1,C,1,x" for i, c in enumerate(casos)]
        ruta.write_text("\n".join([",".join(COLUMNAS_REQUERIDAS), *filas]), encoding="utf-8-sig")

    def _dialogo(self, nombre: str) -> Callable[..., bool]:
        def responder(_titulo: str, texto: str, **_kw: Any) -> bool:
            self.dialogos.append((nombre, texto))
            return self.respuesta

        return responder

    def _abrir(self, **kwargs: Any) -> App:
        try:
            raiz = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Sin entorno gráfico: {exc}")
        raiz.withdraw()
        app = App(raiz, **kwargs)

        def destruir() -> None:
            try:
                app._destruir()
            except tk.TclError:
                pass

        self.addCleanup(destruir)
        self._hasta(app, lambda: bool(app.tablero.estados))
        return app

    def _hasta(self, app: App, condicion: Callable[[], bool]) -> None:
        limite = time.monotonic() + 8
        while not condicion():
            if time.monotonic() > limite:
                self.fail("La ventana no llegó al estado esperado")
            app.raiz.update()
            time.sleep(0.01)

    def test_grilla_accesos_y_estado_compartido(self) -> None:
        self.otra.adquirir(self.semana, CENTRO, "2.5")
        app = self._abrir()
        self.assertEqual(app._celdas[CENTRO, "1"]["text"], "2")
        self.assertEqual(app._celdas[CENTRO, "2.5"]["text"], "● PC 2")
        self.assertEqual(app._celdas[CENTRO, "3"]["text"], "–")
        self.assertEqual(str(app.botones_acceso["cromo"]["state"]), "normal")
        self.assertEqual(str(app.botones_acceso["normalizer"]["state"]), "disabled")
        app.elegir_celda(CENTRO, "2.5")
        self.assertEqual((app.var_sucursal.get(), app.var_caso.get()), (CENTRO, "2.5"))
        self.assertIn("en curso en 'PC 2'", app.var_resumen.get())

    def test_revisar_confirma_muestra_resumen_y_salteados(self) -> None:
        previo = EstadoCaso(CENTRO, "1", REVISADO, "PC 2", "2026-12-23T10:00:00-03:00")
        confirmaciones: list[bool] = []

        def revisar_falso(config, coordinador, semana, sucursal, caso, **kw) -> ResumenRevision:
            confirmaciones.append(kw["confirmar_repetir_fn"]([previo]))
            kw["notificar_fn"]("Falla en 900000123-00")
            kw["on_progress"](
                {"caso": "1", "fase": "SiteGIS", "hechos_fase": 1, "total_fase": 2,
                 "hechos": 3, "total": 4, "restante_s": 5.0}
            )
            casos = [
                ResultadoCaso("1", HECHO, {"CAMBIO_DISTRITO": 2}),
                ResultadoCaso("2.5", SALTEADO_EN_CURSO, otro=EstadoCaso(CENTRO, "2.5", EN_CURSO, "PC 2")),
            ]
            return ResumenRevision(semana, sucursal, casos)

        app = self._abrir(revisar_fn=revisar_falso)
        app.revisar()
        self.assertEqual(str(app.boton_revisar["state"]), "disabled")
        self.assertEqual(str(app.boton_cancelar["state"]), "normal")
        self._hasta(app, lambda: not app.trabajador.ocupado and len(self.dialogos) == 2)
        self.assertEqual(confirmaciones, [True])
        self.assertIn("Caso 1: revisado por 'PC 2'", self.dialogos[0][1])
        self.assertIn("lo tiene 'PC 2'", self.dialogos[1][1])
        filas = [(app.tabla.item(i, "text"), str(app.tabla.item(i, "values")[0])) for i in app.tabla.get_children()]
        self.assertEqual(filas, [("CAMBIO_DISTRITO", "2"), ("TOTAL", "2")])
        texto = app.consola.get("1.0", "end")
        self.assertIn("Falla en <id>", texto)
        self.assertNotIn("900000123", texto)
        self.assertEqual(str(app.boton_revisar["state"]), "normal")

    def test_descargar_faltantes_muestra_el_avance_en_la_grilla(self) -> None:
        paso = threading.Event()
        pedidos: list[tuple[Any, bool, bool]] = []

        def descargar(_config: Any, sucursales: Any, **kw: Any) -> list[ResultadoSucursal]:
            pedidos.append((sucursales, kw["solo_faltantes"], kw["reintentar_al_final"]))
            estado = kw["on_estado"]
            for sucursal in (NORTE, OESTE):
                estado(sucursal, EN_ESPERA)
            estado(NORTE, DESCARGANDO)
            paso.wait(5)
            self._reporte(NORTE, "3")
            estado(NORTE, DESCARGADA)
            bien = ResultadoSucursal(NORTE, reporte=ReporteCasos())
            kw["on_progress"]({"indice": 1, "total": 2, "resultado": bien})
            estado(OESTE, FALLIDA)
            return [bien, ResultadoSucursal(OESTE, error="demora")]

        app = self._abrir(descargar_fn=descargar)
        app.config["reportes"]["url"] = "https://reportes.ejemplo.local"
        self.assertEqual(app.boton_faltantes["text"], "Faltan 13 reportes de esta semana: descargarlos")
        self.assertIn("1 de 14 sucursales", app.var_coordinacion.get())
        app.boton_faltantes.invoke()
        self._hasta(app, lambda: NORTE in app._marcas and "descargando" in app._marcas[NORTE]["text"])
        self.assertEqual(app._marcas[OESTE]["text"], "en espera")
        self.assertEqual(app._marcas[CENTRO]["text"], "")
        for boton in (app.boton_faltantes, app.boton_revisar, app.boton_descargar_todas):
            self.assertEqual(str(boton["state"]), "disabled")
        app.descargar_faltantes()  # ocupada: no arranca otra
        paso.set()
        self._hasta(app, lambda: bool(self.dialogos) and app.tablero.faltantes == 12)
        self.assertEqual(pedidos, [(None, True, True)])
        self.assertEqual(app._celdas[NORTE, "3"]["text"], "1")
        self.assertEqual((app._marcas[NORTE]["text"], app._marcas[OESTE]["text"]), ("", "✗ falló"))
        self.assertIn("Sucursal Tecnica Oeste: demora", self.dialogos[0][1])

    def test_cancelar_la_descarga_y_no_arrancar_durante_una_revision(self) -> None:
        llamadas: list[str] = []

        def descargar(*_a: Any, **kw: Any) -> list[ResultadoSucursal]:
            llamadas.append("descarga")
            kw["on_estado"](NORTE, EN_ESPERA)
            kw["cancel_event"].wait(5)
            return [ResultadoSucursal(NORTE, error="cancelada")]

        def revisar_falso(*_a: Any, **kw: Any) -> None:
            kw["cancel_event"].wait(5)
            raise RuntimeError("cortada")

        app = self._abrir(descargar_fn=descargar, revisar_fn=revisar_falso)
        app.config["reportes"]["url"] = "https://reportes.ejemplo.local"
        app.revisar()
        self.assertEqual(str(app.boton_faltantes["state"]), "disabled")
        app.descargar_faltantes()
        app.cancelar()
        self._hasta(app, lambda: not app.trabajador.ocupado)
        self.assertEqual(llamadas, [])

        self.dialogos.clear()
        app.descargar_faltantes()
        self._hasta(app, lambda: NORTE in app._marcas)
        app.cancelar()
        self._hasta(app, lambda: not app.trabajador.ocupado)
        self.assertEqual((llamadas, self.dialogos, app._descargas), (["descarga"], [], {}))
        self.assertEqual(app.var_progreso.get(), "Cancelado.")

    def test_boton_de_faltantes_con_la_semana_completa(self) -> None:
        with patch("epe_tools.tablero.SUCURSALES_ESPERADAS", 1):
            app = self._abrir()
        self.assertIn("completos", app.boton_faltantes["text"])
        self.assertEqual(str(app.boton_faltantes["state"]), "disabled")

    def test_accesos_se_guardan_solo_en_la_config_local(self) -> None:
        app = self._abrir()

        def completar(dialogo: app_escritorio.DialogoAccesos, *_a: Any) -> None:
            self.assertEqual(dialogo.campos["sitegis", "clave"]["show"], "•")
            dialogo.campos["sitegis", "url"].insert(0, "sin-esquema")
            self.assertFalse(dialogo.validate())
            dialogo.campos["sitegis", "url"].delete(0, "end")
            dialogo.campos["sitegis", "url"].insert(0, "https://sitegis.ejemplo.local")
            dialogo.campos["sitegis", "usuario"].insert(0, "usuario_demo")
            dialogo.campos["sitegis", "clave"].insert(0, "clave_demo")
            dialogo.ok()

        with patch.object(app_escritorio.DialogoAccesos, "wait_window", completar):
            app.configurar_accesos()
        self.assertEqual(cargar_config()["sitegis"]["clave"], "clave_demo")
        self.assertEqual(app._url("sitegis"), "https://sitegis.ejemplo.local")
        registro = app.consola.get("1.0", "end")
        self.assertIn("Accesos guardados", registro)
        for secreto in ("clave_demo", "usuario_demo", "sitegis.ejemplo"):
            self.assertNotIn(secreto, registro)
        # Al reabrir, la clave guardada no se vuelca en la ventana
        with patch.object(
            app_escritorio.DialogoAccesos, "wait_window",
            lambda d, *_a: (self.assertEqual(d.campos["sitegis", "clave"].get(), ""), d.cancel()),
        ):
            app.configurar_accesos()

    def test_error_y_cierre_con_tarea_en_curso(self) -> None:
        def fallar(*_a: Any, **_kw: Any) -> None:
            raise RuntimeError("Falla en https://interno.ejemplo.local/x")

        app = self._abrir(revisar_fn=fallar)
        app.revisar()
        self._hasta(app, lambda: bool(self.dialogos))
        self.assertEqual(self.dialogos, [("showerror", "Falla en <url>")])

        def esperar(*_a: Any, **kw: Any) -> None:
            kw["cancel_event"].wait(5)
            raise RuntimeError("cortada")

        app.revisar_fn = esperar
        app.revisar()
        app.cerrar()

        def cerrada() -> bool:
            try:
                return not app.raiz.winfo_exists()
            except tk.TclError:
                return True

        limite = time.monotonic() + 8
        while not cerrada() and time.monotonic() < limite:
            try:
                app.raiz.update()
            except tk.TclError:
                break
            time.sleep(0.01)
        self.assertTrue(cerrada())
        self.assertEqual(len(self.dialogos), 2)  # solo la confirmación de cierre


if __name__ == "__main__":
    unittest.main()
