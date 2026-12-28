"""Pruebas unitarias offline para epe_tools.coordinacion sobre carpetas temporales."""

from __future__ import annotations

import contextlib
import errno
import io
import json
import os
import re
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import patch

from epe_tools.config import cargar_config
from epe_tools.coordinacion import (
    EN_CURSO,
    LIBRE,
    PRUEBA,
    REVISADO,
    SEMANA_PRUEBA,
    BloqueoPerdido,
    Coordinador,
    EnCursoEnOtraPC,
    ErrorCoordinacion,
    InstanciaUnica,
    YaRevisado,
    clave_archivo,
    main,
    validar_alias,
)

SEMANA = "2026-W52"
CENTRO = "Sucursal Tecnica Centro"
NORTE = "Sucursal Tecnica Norte"


class BaseCoordinacion(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.pc1 = Coordinador(self.raiz, "PC 1")
        self.pc2 = Coordinador(self.raiz, "PC 2")

    def _envejecer(self, segundos: float, patron: str = "*") -> None:
        """Simula que pasó el tiempo atrasando las fechas de los turnos."""
        marca = time.time() - segundos
        for archivo in (self.raiz / SEMANA / "turnos").glob(patron):
            os.utime(archivo, (marca, marca))


class TestBloqueo(BaseCoordinacion):
    def test_adquirir_muestra_quien_y_doble_adquisicion_falla(self) -> None:
        self.assertEqual(self.pc1.estado(SEMANA, CENTRO, "2.5").estado, LIBRE)
        self.pc1.adquirir(SEMANA, CENTRO, "2.5")
        for coordinador in (self.pc2, self.pc1):
            with self.assertRaises(EnCursoEnOtraPC) as ctx:
                coordinador.adquirir(SEMANA, CENTRO, "2.5", repetir=True)
            self.assertEqual(ctx.exception.estado.pc, "PC 1")
            self.assertRegex(str(ctx.exception), r"'PC 1' desde \d\d/\d\d \d\d:\d\d")
        # Otro caso, sucursal o semana no quedan bloqueados
        self.pc2.adquirir(SEMANA, CENTRO, "2")
        self.pc2.adquirir(SEMANA, NORTE, "2.5")
        self.pc2.adquirir("2026-W51", CENTRO, "2.5")

    def test_liberar_deja_libre_y_permite_tomar(self) -> None:
        self.pc1.adquirir(SEMANA, CENTRO, "1").liberar()
        self.assertEqual(self.pc2.estado(SEMANA, CENTRO, "1").estado, LIBRE)
        self.assertEqual(self.pc2.adquirir(SEMANA, CENTRO, "1").turno, 2)

    def test_with_libera_ante_una_excepcion(self) -> None:
        with self.assertRaises(RuntimeError):
            with self.pc1.adquirir(SEMANA, CENTRO, "1"):
                raise RuntimeError("falla")
        self.assertEqual(self.pc2.estado(SEMANA, CENTRO, "1").estado, LIBRE)

    def test_revisado_exige_confirmacion_para_repetir(self) -> None:
        with self.pc1.adquirir(SEMANA, CENTRO, "1") as bloqueo:
            bloqueo.completar({"LISTO_CALCULAR_ALTURA": 10, "CAMBIO_DISTRITO": 2})
        estado = self.pc2.estado(SEMANA, CENTRO, "1")
        self.assertEqual((estado.estado, estado.pc), (REVISADO, "PC 1"))
        self.assertEqual(estado.conteos, {"LISTO_CALCULAR_ALTURA": 10, "CAMBIO_DISTRITO": 2})
        with self.assertRaises(YaRevisado):
            self.pc2.adquirir(SEMANA, CENTRO, "1")
        repeticion = self.pc2.adquirir(SEMANA, CENTRO, "1", repetir=True)
        self.assertEqual(self.pc1.estado(SEMANA, CENTRO, "1").estado, EN_CURSO)
        # Si la repetición se cancela, sigue valiendo la revisión anterior
        repeticion.liberar()
        self.assertEqual(self.pc1.estado(SEMANA, CENTRO, "1").pc, "PC 1")
        self.assertEqual(self.pc1.estado(SEMANA, CENTRO, "1").estado, REVISADO)

    def test_vence_sin_latido_y_la_duenia_anterior_lo_detecta(self) -> None:
        bloqueo = self.pc1.adquirir(SEMANA, CENTRO, "1")
        self._envejecer(170)
        self.assertEqual(self.pc2.estado(SEMANA, CENTRO, "1").estado, EN_CURSO)
        self._envejecer(200)
        self.assertEqual(self.pc2.estado(SEMANA, CENTRO, "1").estado, LIBRE)
        nuevo = self.pc2.adquirir(SEMANA, CENTRO, "1")
        for accion in (bloqueo.latir, lambda: bloqueo.completar({"CAMBIO_DISTRITO": 1})):
            with self.assertRaises(BloqueoPerdido):
                accion()
        self.assertTrue(bloqueo.perdido)
        bloqueo.liberar()  # cierra lo propio sin afectar el turno de la otra PC
        nuevo.latir()
        self.assertEqual(self.pc1.estado(SEMANA, CENTRO, "1").pc, "PC 2")

    def test_latido_renueva_el_turno(self) -> None:
        bloqueo = self.pc1.adquirir(SEMANA, CENTRO, "1")
        self._envejecer(200)
        bloqueo.latir()
        with self.assertRaises(EnCursoEnOtraPC):
            self.pc2.adquirir(SEMANA, CENTRO, "1")

    def test_hilo_de_latido_mantiene_y_avisa_si_se_pierde(self) -> None:
        rapido = Coordinador(self.raiz, "PC 1", latido_s=0.02, vencimiento_s=1.0)
        bloqueo = rapido.adquirir(SEMANA, CENTRO, "1")
        avisado = threading.Event()
        bloqueo.iniciar_latido(avisado.set)
        self.addCleanup(bloqueo.detener_latido)
        latido = next(iter(self._esperar_archivos("*.latido")))
        primera = latido.stat().st_mtime_ns
        limite = time.monotonic() + 5
        while latido.stat().st_mtime_ns == primera and time.monotonic() < limite:
            time.sleep(0.01)
        self.assertGreater(latido.stat().st_mtime_ns, primera)
        self.assertFalse(bloqueo.perdido)
        (self.raiz / SEMANA / "turnos" / "centro__1.0002.lock").touch()
        self.assertTrue(avisado.wait(5))
        self.assertTrue(bloqueo.perdido)

    def _esperar_archivos(self, patron: str) -> list[Path]:
        limite = time.monotonic() + 5
        while time.monotonic() < limite:
            archivos = list((self.raiz / SEMANA / "turnos").glob(patron))
            if archivos:
                return archivos
            time.sleep(0.01)
        self.fail(f"No apareció {patron}")

    def test_corte_de_red_prolongado_da_el_turno_por_perdido(self) -> None:
        rapido = Coordinador(self.raiz, "PC 1", latido_s=0.02, vencimiento_s=0.1)
        bloqueo = rapido.adquirir(SEMANA, CENTRO, "1")
        avisado = threading.Event()
        with patch("epe_tools.coordinacion._crear_en_disco", side_effect=OSError(53, "Sin red")):
            bloqueo.iniciar_latido(avisado.set)
            self.assertTrue(avisado.wait(5))
        self.assertTrue(bloqueo.perdido)
        # Al volver la red se libera igual, sin esperar el vencimiento
        bloqueo.liberar()
        self.assertEqual(self.pc2.estado(SEMANA, CENTRO, "1").estado, LIBRE)

    def test_concurrencia_con_hilos_un_solo_ganador(self) -> None:
        def competir() -> list[int]:
            barrera = threading.Barrier(12)

            def intentar(numero: int) -> int | None:
                coordinador = Coordinador(self.raiz, f"PC {numero}")
                barrera.wait()
                try:
                    return coordinador.adquirir(SEMANA, CENTRO, "3").turno
                except EnCursoEnOtraPC:
                    return None

            with ThreadPoolExecutor(12) as grupo:
                return [t for t in grupo.map(intentar, range(12)) if t is not None]

        self.assertEqual(competir(), [1])
        # También al disputar un turno vencido
        self._envejecer(500)
        self.assertEqual(competir(), [2])

    def test_lock_vacio_o_danado_no_rompe(self) -> None:
        turnos = self.raiz / SEMANA / "turnos"
        turnos.mkdir(parents=True)
        (turnos / "centro__1.0001.lock").touch()
        estado = self.pc1.estado(SEMANA, CENTRO, "1")
        self.assertEqual((estado.estado, estado.pc), (EN_CURSO, "desconocida"))
        (turnos / "centro__1.0001.fin").write_text("{roto", encoding="utf-8")
        self.assertEqual(self.pc1.estado(SEMANA, CENTRO, "1").estado, LIBRE)


class TestPrivacidadYResumen(BaseCoordinacion):
    def test_conteos_rechazan_cualquier_cosa_que_no_sea_decision_y_cantidad(self) -> None:
        bloqueo = self.pc1.adquirir(SEMANA, CENTRO, "1")
        for invalido in ({"100001": 1}, {"CAMBIO_DISTRITO": "100001"}, {"CAMBIO_DISTRITO": -1}, {"X": True}):
            with self.assertRaises(ValueError):
                bloqueo.completar(invalido)  # type: ignore[arg-type]
        self.assertEqual(self.pc2.estado(SEMANA, CENTRO, "1").estado, EN_CURSO)

    def test_solo_se_escriben_los_metadatos_previstos(self) -> None:
        self.pc1.adquirir(SEMANA, CENTRO, "1").completar({"CAMBIO_DISTRITO": 1})
        permitidas = {"pc", "desde", "fecha", "semana", "sucursal", "caso", "estado", "conteos"}
        archivos = [*self._turnos("*.lock"), *self._turnos("*.fin")]
        self.assertEqual(len(archivos), 2)
        for archivo in archivos:
            self.assertLessEqual(set(json.loads(archivo.read_text(encoding="utf-8"))), permitidas)

    def _turnos(self, patron: str) -> list[Path]:
        return list((self.raiz / SEMANA / "turnos").glob(patron))

    def test_cada_pc_escribe_solo_sus_archivos(self) -> None:
        self.pc1.adquirir(SEMANA, CENTRO, "1").completar({"CAMBIO_DISTRITO": 1})
        previos = {a: a.read_bytes() for a in self._turnos("*")}
        self.pc2.adquirir(SEMANA, CENTRO, "1", repetir=True).liberar()
        self.assertEqual({a: a.read_bytes() for a in previos}, previos)

    def test_resumen_sin_ids(self) -> None:
        self.pc1.adquirir(SEMANA, CENTRO, "2.5").completar({"LISTO_CALCULAR_ALTURA": 7, "DECISION_NUEVA": 2})
        self.pc2.adquirir(SEMANA, NORTE, "1")
        ruta = self.pc1.generar_resumen(SEMANA, [CENTRO, NORTE])
        self.assertEqual(ruta.name, "resumen_semanal.csv")
        texto = ruta.read_text(encoding="utf-8-sig")
        lineas = texto.splitlines()
        self.assertEqual(len(lineas), 1 + 2 * 8)
        columnas = lineas[0].split(";")
        self.assertNotIn("id", columnas)
        fila = dict(zip(columnas, next(l for l in lineas if "Centro;2.5" in l).split(";")))
        self.assertEqual((fila["estado"], fila["total"], fila["OTRAS"]), (REVISADO, "9", "2"))
        self.assertIn(f"Norte;1;{EN_CURSO};PC 2", texto)
        self.assertIsNone(re.search(r"\d{5,}", texto))

    def test_grilla_coincide_con_la_consulta_individual(self) -> None:
        self.pc1.adquirir(SEMANA, CENTRO, "2").completar({"CAMBIO_DISTRITO": 1})
        self.pc2.adquirir(SEMANA, CENTRO, "2.5")
        grilla = self.pc1.estados(SEMANA, [CENTRO, NORTE])
        self.assertEqual(len(grilla), 16)
        for (sucursal, caso), estado in grilla.items():
            self.assertEqual(estado, self.pc1.estado(SEMANA, sucursal, caso))


class TestCarpetaQueNiegaEscribirAtributos(BaseCoordinacion):
    """Carpeta de red real: deja crear, renombrar y borrar, pero no reabrir para escribir."""

    def setUp(self) -> None:
        super().setUp()
        self.reaperturas: list[str] = []
        abrir, abrir_os = io.open, os.open

        def negar(ruta: Any) -> None:
            if not isinstance(ruta, int) and self.raiz in Path(ruta).parents and Path(ruta).exists():
                self.reaperturas.append(Path(ruta).name)
                raise PermissionError(errno.EACCES, "Permission denied", str(ruta))

        def io_open(ruta: Any, modo: str = "r", *args: Any, **kwargs: Any) -> Any:
            if set(modo) & set("wa+"):
                negar(ruta)
            return abrir(ruta, modo, *args, **kwargs)

        def os_open(ruta: Any, banderas: int, *args: Any, **kwargs: Any) -> int:
            if banderas & (os.O_WRONLY | os.O_RDWR) and not banderas & os.O_EXCL:
                negar(ruta)
            return abrir_os(ruta, banderas, *args, **kwargs)

        for parche in (patch("io.open", io_open), patch("os.open", os_open)):
            parche.start()
            self.addCleanup(parche.stop)

    def test_el_simulador_reproduce_la_falla(self) -> None:
        archivo = self.raiz / "existente.txt"
        archivo.write_bytes(b"x")
        with self.assertRaises(PermissionError):
            archivo.write_bytes(b"y")

    def test_ciclo_completo_sin_reabrir_archivos(self) -> None:
        bloqueo = self.pc1.adquirir(SEMANA, CENTRO, "2")
        latido = self.raiz / SEMANA / "turnos" / "centro__2.0001.latido"
        for _ in range(3):
            bloqueo.latir()
            os.utime(latido, (time.time() - 100,) * 2)
        bloqueo.latir()
        self.assertLess(time.time() - latido.stat().st_mtime, 30)  # el reemplazo renueva la fecha
        with self.assertRaises(EnCursoEnOtraPC):
            self.pc2.adquirir(SEMANA, CENTRO, "2")
        bloqueo.completar({"CAMBIO_DISTRITO": 1})
        for _ in range(2):
            self.pc1.generar_resumen(SEMANA, [CENTRO])
        self.assertEqual(self.pc2.estados(SEMANA, [CENTRO])[CENTRO, "2"].estado, REVISADO)
        self.assertEqual(self.reaperturas, [])
        self.assertEqual([p for p in self.raiz.rglob("*.tmp")], [])

    def test_turno_nuevo_despues_de_uno_vencido(self) -> None:
        self.pc1.adquirir(SEMANA, CENTRO, "2").latir()
        self._envejecer(400_000)
        self.assertEqual(self.pc2.adquirir(SEMANA, CENTRO, "2").turno, 2)
        self.assertEqual(self.reaperturas, [])


class TestDiagnostico(BaseCoordinacion):
    def test_informa_operacion_y_codigo_sin_la_ruta(self) -> None:
        bloqueo = self.pc1.adquirir(SEMANA, CENTRO, "1")
        error = PermissionError(errno.EACCES, "Permission denied", str(self.raiz / "servidor_demo"))
        casos = (
            ("_crear_en_disco", lambda: self.pc1.estado(SEMANA, CENTRO, "1"), "leer la hora del servidor"),
            ("_publicar", bloqueo.latir, "renovar el latido"),
            ("_publicar", lambda: bloqueo.completar({}, esperas=()), "cerrar el turno"),
            ("escribir_csv_atomico", lambda: self.pc1.generar_resumen(SEMANA, [CENTRO]), "escribir el resumen"),
            ("os.listdir", lambda: self.pc1.estados(SEMANA, [CENTRO]), "listar los turnos"),
        )
        for funcion, accion, operacion in casos:
            error.__dict__.clear()
            with self.subTest(operacion), patch(f"epe_tools.coordinacion.{funcion}", side_effect=error):
                with self.assertRaises(ErrorCoordinacion) as ctx:
                    accion()
                self.assertIn(f"falló al {operacion} (EACCES 13: Permission denied)", str(ctx.exception))
                self.assertNotIn("servidor_demo", str(ctx.exception))
                self.assertNotIn(self.raiz.name, str(ctx.exception))

    def test_reintenta_si_el_archivo_esta_ocupado_un_instante(self) -> None:
        bloqueo = self.pc1.adquirir(SEMANA, CENTRO, "1")
        real, fallas = os.replace, [PermissionError(errno.EACCES, "ocupado")] * 2

        def ocupado(origen: Any, destino: Any) -> None:
            if fallas:
                raise fallas.pop()
            real(origen, destino)

        with patch("epe_tools.coordinacion.os.replace", ocupado):
            bloqueo.latir()
        self.assertEqual((fallas, list(self.raiz.rglob("*.tmp"))), ([], []))


class TestLimpiezaDeLaPrueba(BaseCoordinacion):
    def _correr(self, *extra: str) -> int:
        config = self.raiz.parent / f"{self.raiz.name}.json"
        config.write_text(json.dumps({"coordinacion": {"carpeta": str(self.raiz)}}), encoding="utf-8")
        self.addCleanup(config.unlink, missing_ok=True)
        with contextlib.redirect_stdout(io.StringIO()):
            return main(["--config", str(config), "--alias", "PC 2", "--segundos", "0", *extra])

    def test_la_prueba_no_deja_nada_y_no_toca_semanas_reales(self) -> None:
        self.assertEqual(self._correr(), 0)
        self.assertEqual(list(self.raiz.iterdir()), [])
        self.pc1.adquirir(SEMANA, CENTRO, "1").completar({"CAMBIO_DISTRITO": 1})
        previos = sorted(self.raiz.rglob("*"))
        self.assertEqual(self._correr(), 0)
        self.assertEqual(sorted(self.raiz.rglob("*")), previos)

    def test_restos_de_una_prueba_cortada(self) -> None:
        self.pc1.adquirir(SEMANA_PRUEBA, *PRUEBA)
        # Mientras el turno ajeno vive, se informa bloqueado y no se borra
        self.assertEqual(self._correr(), 2)
        self.assertEqual(self._correr("--limpiar"), 1)
        turnos = self.raiz / SEMANA_PRUEBA / "turnos"
        for archivo in turnos.iterdir():
            os.utime(archivo, (time.time() - 500,) * 2)
        self.assertEqual(self._correr("--limpiar"), 0)
        self.assertFalse((self.raiz / SEMANA_PRUEBA).exists())


class TestConfiguracion(BaseCoordinacion):
    def test_alias(self) -> None:
        self.assertEqual(validar_alias("  PC Mesa-3 "), "PC Mesa-3")
        with patch.dict(os.environ, {"USERNAME": "usuario_demo"}):
            for invalido in ("", None, "100001", "a/b", "..", "x" * 21, "Usuario_Demo"):
                with self.assertRaises(ValueError):
                    validar_alias(invalido)

    def test_clave_archivo(self) -> None:
        self.assertEqual(clave_archivo("Sucursal Técnica Santa Demo", "2.5"), "santa_demo__2.5")
        for sucursal, caso in ((CENTRO, "Todos"), (CENTRO, "9"), ("", "1")):
            with self.assertRaises(ValueError):
                clave_archivo(sucursal, caso)
        with self.assertRaises(ValueError):
            self.pc1.estado("..", CENTRO, "1")

    def test_desde_config_y_errores_sin_exponer_la_ruta(self) -> None:
        config = cargar_config(self.raiz / "no_existe.json")
        config["coordinacion"]["alias"] = "PC 1"
        with self.assertRaisesRegex(ErrorCoordinacion, "coordinacion.carpeta"):
            Coordinador.desde_config(config)
        config["coordinacion"]["carpeta"] = str(self.raiz / "servidor_demo")
        with self.assertRaises(ErrorCoordinacion) as ctx:
            Coordinador.desde_config(config)
        self.assertNotIn("servidor_demo", str(ctx.exception))
        config["coordinacion"]["carpeta"] = str(self.raiz)
        self.assertEqual(Coordinador.desde_config(config).vencimiento_s, 180.0)
        config["coordinacion"]["vencimiento_s"] = "40"
        with self.assertRaises(ErrorCoordinacion):
            Coordinador.desde_config(config)
        with self.assertRaisesRegex(ErrorCoordinacion, "repositorio"):
            Coordinador(Path(__file__).parent, "PC 1")

    @unittest.skipUnless(os.name == "nt", "El lock local usa msvcrt")
    def test_instancia_unica(self) -> None:
        primera, segunda = (InstanciaUnica(self.raiz / "app.lock") for _ in range(2))
        self.assertTrue(primera.adquirir())
        self.assertFalse(segunda.adquirir())
        primera.liberar()
        self.assertTrue(segunda.adquirir())
        segunda.liberar()


if __name__ == "__main__":
    unittest.main()
