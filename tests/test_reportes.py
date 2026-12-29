"""Pruebas unitarias offline para epe_tools.reportes (datos ficticios)."""

from __future__ import annotations

import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path

from epe_tools.reportes import (
    COLUMNAS_REQUERIDAS,
    DESCARGADA,
    DESCARGANDO,
    EN_ESPERA,
    FALLIDA,
    ErrorReporte,
    ErrorReporteDefinitivo,
    NavegadorCerrado,
    OpcionesReportes,
    ReporteCasos,
    caso_desde_analisis,
    caso_desde_etiqueta,
    es_separador_coma,
    indice_opcion,
    leer_reporte,
    publicar_reporte,
    recorrer_sucursales,
    resolver_sucursal,
    ruta_reporte,
    sanear_mensaje,
    semana_iso,
    sucursales_desde_opciones,
    tiene_reporte_valido,
)

ENCABEZADO = ",".join(COLUMNAS_REQUERIDAS)


def _fila(cid: str, analisis: str, sucursal: str = "Sucursal Tecnica Demo") -> str:
    return f'{cid},"{analisis}",{sucursal},Area Demo,Distrito Demo,10,Calle Demo,123,"Calle Demo 123, Demo"'


class TestTextosYRutas(unittest.TestCase):
    def test_caso_desde_analisis(self) -> None:
        self.assertEqual(caso_desde_analisis("Caso 1: algo"), "1")
        self.assertEqual(caso_desde_analisis("  Caso  2.5 : algo"), "2.5")
        for invalido in ("Caso 2.5 algo", "Sin caso", "Ver Caso 3: algo", "", None):
            self.assertIsNone(caso_desde_analisis(invalido))

    def test_caso_desde_etiqueta_con_relleno(self) -> None:
        self.assertEqual(caso_desde_etiqueta("  ---- Caso 2.5 ----  "), "2.5")
        self.assertEqual(caso_desde_etiqueta("\u00a0- Caso 7 - Descripcion"), "7")
        self.assertEqual(caso_desde_etiqueta("-- Todos --"), "Todos")
        self.assertIsNone(caso_desde_etiqueta("Otra cosa"))

    def test_indice_opcion_usa_texto_y_no_posicion_numerica(self) -> None:
        opciones = ["", "- Caso 1 -", "- Caso 2 -", "- Caso 2.5 -", "- Caso 3 -", " -- Todos -- "]
        self.assertEqual(indice_opcion(opciones, "Caso 2.5"), 3)
        self.assertEqual(indice_opcion(opciones, "Caso 2"), 2)
        self.assertEqual(indice_opcion(opciones, "TODOS"), 5)
        self.assertIsNone(indice_opcion(opciones, "Caso 9"))

    def test_sucursales_y_resolucion(self) -> None:
        disponibles = sucursales_desde_opciones(
            ["", "TODAS", " Sucursal Tecnica Centro ", "Sucursal Tecnica Norte", "Sucursal Tecnica Norte Este"]
        )
        self.assertEqual(len(disponibles), 3)
        self.assertEqual(resolver_sucursal("centro", disponibles), "Sucursal Tecnica Centro")
        self.assertEqual(resolver_sucursal("Sucursal Técnica Norte", disponibles), "Sucursal Tecnica Norte")
        for invalida in ("Nort", "", "Oeste"):
            with self.assertRaises(ErrorReporteDefinitivo):
                resolver_sucursal(invalida, disponibles)

    def test_semana_iso_en_cambio_de_anio(self) -> None:
        self.assertEqual(semana_iso(date(2026, 12, 23)), "2026-W52")
        self.assertEqual(semana_iso(date(2027, 1, 1)), "2026-W53")
        self.assertEqual(semana_iso(date(2027, 1, 4)), "2027-W01")

    def test_ruta_reporte(self) -> None:
        ruta = ruta_reporte(" Sucursal Tecnica Centro ", "2026-W52", "base")
        self.assertEqual(ruta, Path("base") / "2026-W52" / "Sucursal Tecnica Centro.csv")
        self.assertEqual(ruta_reporte("..\\x/y", "2026-W52", "base").parent, Path("base") / "2026-W52")
        with self.assertRaises(ValueError):
            ruta_reporte(" - ", "2026-W52", "base")

    def test_separador_coma(self) -> None:
        self.assertTrue(es_separador_coma("Comma (,)"))
        self.assertTrue(es_separador_coma("Coma"))
        self.assertFalse(es_separador_coma("Punto y coma (;)"))
        self.assertFalse(es_separador_coma("Semicolon (;)"))

    def test_sanear_mensaje_oculta_urls_y_detalle(self) -> None:
        texto = sanear_mensaje("Timeout en https://interno.ejemplo.local/x?y=1\nCall log: detalle")
        self.assertEqual(texto, "Timeout en <url>")
        error = PermissionError(13, "Permiso denegado", "carpeta_privada/reporte.csv")
        self.assertEqual(sanear_mensaje(error), "Permiso denegado (reporte.csv)")
        for ruta in (r"C:\Datos de prueba\EPE-Tools\config.json", r"\\servidor-demo\grupo\config.json"):
            self.assertEqual(sanear_mensaje(f"JSON inválido en '{ruta}': falta"), "JSON inválido en 'config.json': falta")


class TestLeerReporte(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ruta = Path(self._tmp.name) / "reporte.csv"

    def _escribir(self, *lineas: str, encoding: str = "utf-8-sig") -> Path:
        self.ruta.write_bytes("\r\n".join(lineas).encode(encoding))
        return self.ruta

    def test_clave_es_cliente_y_caso(self) -> None:
        reporte = leer_reporte(
            self._escribir(
                ENCABEZADO,
                _fila("100001", "Caso 1: demo"),
                _fila("100001", "Caso 2.5: demo"),
                _fila("100001", "Caso 1: demo"),
                _fila("100002", "Caso 1: demo"),
                "",
            )
        )
        self.assertEqual(reporte.filas, 4)
        self.assertEqual(reporte.conteos(), {"1": 2, "2.5": 1})
        self.assertEqual(reporte.ids("1"), ["100001", "100002"])
        self.assertEqual(reporte.ids(), ["100001", "100002"])
        self.assertEqual(reporte.ids("7"), [])
        self.assertEqual(reporte.advertencias("Sucursal Técnica Demo"), [])

    def test_salto_de_linea_entre_comillas_y_encabezado_en_minusculas(self) -> None:
        reporte = leer_reporte(
            self._escribir(
                ENCABEZADO.lower(),
                '100001,"Caso 3: linea uno\nlinea dos",Sucursal Tecnica Demo,A,D,1,C,1,"x"',
            )
        )
        self.assertEqual((reporte.filas, reporte.conteos()), (1, {"3": 1}))

    def test_acepta_punto_y_coma_y_windows_1252(self) -> None:
        reporte = leer_reporte(
            self._escribir(
                ENCABEZADO.replace(",", ";"),
                "100001;Caso 4: demostración;Sucursal Tecnica Demo;A;D;1;C;1;x",
                encoding="windows-1252",
            )
        )
        self.assertEqual(reporte.conteos(), {"4": 1})

    def test_falla_si_falta_una_columna(self) -> None:
        self._escribir(ENCABEZADO.replace("ANALISIS,", "").replace(",FULLADDRESS", ""), "100001,x")
        with self.assertRaises(ErrorReporteDefinitivo) as ctx:
            leer_reporte(self.ruta)
        self.assertIn("ANALISIS, FULLADDRESS", str(ctx.exception))

    def test_sin_encabezado_no_expone_la_primera_fila(self) -> None:
        self._escribir(_fila("100001", "Caso 1: demo"))
        with self.assertRaises(ErrorReporteDefinitivo) as ctx:
            leer_reporte(self.ruta)
        self.assertNotIn("100001", str(ctx.exception))

    def test_advertencias_no_incluyen_ids(self) -> None:
        reporte = leer_reporte(
            self._escribir(
                ENCABEZADO,
                _fila("100001", "sin numero"),
                _fila("", "Caso 1: demo"),
                _fila("100.002", "Caso 9: demo", "Sucursal Tecnica Otra"),
            )
        )
        avisos = " | ".join(reporte.advertencias("Sucursal Tecnica Demo"))
        for esperado in ("sin número de caso", "sin FSCLIENTID", "formato inesperado", "no catalogados: 9", "SUCURSAL"):
            self.assertIn(esperado, avisos)
        self.assertNotIn("100", avisos)

    def test_ids_de_grandes_clientes_conservan_el_guion(self) -> None:
        reporte = leer_reporte(
            self._escribir(
                ENCABEZADO,
                _fila("900000123-00", "Caso 1: demo"),
                _fila("900000123-01", "Caso 1: demo"),
                _fila("000900-07", "Caso 1: demo"),
                _fila("100001", "Caso 1: demo"),
            )
        )
        self.assertEqual(reporte.ids("1"), ["900000123-00", "900000123-01", "000900-07", "100001"])
        self.assertEqual(reporte.advertencias("Sucursal Tecnica Demo"), [])

        invalidos = ("9000A", "9000 01", "9000-", "-01", "9000-01-02", "9000.01", "1,234")
        filas = [f'"{cid}",Caso 1: demo,Sucursal Tecnica Demo,A,D,1,C,1,x' for cid in invalidos]
        reporte = leer_reporte(self._escribir(ENCABEZADO, *filas))
        self.assertEqual(reporte.ids_formato_inesperado, len(invalidos))

    def test_publicar_no_reemplaza_un_reporte_bueno_por_uno_invalido(self) -> None:
        destino = Path(self._tmp.name) / "final.csv"
        publicar_reporte(self._escribir(ENCABEZADO, _fila("100001", "Caso 1: demo")), destino)
        previo = destino.read_bytes()
        with self.assertRaises(ErrorReporteDefinitivo):
            publicar_reporte(self._escribir("<html>error</html>"), destino)
        self.assertEqual(destino.read_bytes(), previo)
        self.assertFalse(self.ruta.exists())


class TestReporteValido(unittest.TestCase):
    def test_solo_cuenta_el_reporte_completo_de_esa_sucursal_y_semana(self) -> None:
        sucursal, semana = "Sucursal Tecnica Demo", "2026-W52"
        with tempfile.TemporaryDirectory() as base:
            ruta = ruta_reporte(sucursal, semana, base)
            self.assertFalse(tiene_reporte_valido(sucursal, semana, base))
            ruta.parent.mkdir(parents=True)
            casos = (
                (f"{ENCABEZADO}\n{_fila('100001', 'Caso 1: demo')}", True),
                (f"{ENCABEZADO}\n{_fila('100001', 'Caso 1: demo', 'Sucursal Tecnica Otra')}", False),
                (ENCABEZADO.replace("ANALISIS,", ""), False),
                ("", False),
                (ENCABEZADO, True),  # sin clientes no es lo mismo que mal descargado
            )
            for contenido, esperado in casos:
                ruta.write_text(contenido, encoding="utf-8-sig")
                self.assertIs(tiene_reporte_valido(sucursal, semana, base), esperado, contenido[:20])
            self.assertFalse(tiene_reporte_valido(sucursal, "2026-W53", base))


class TestRecorrerSucursales(unittest.TestCase):
    def _recorrer(self, sucursales, descargar, **kwargs):
        esperas: list[float] = []
        resultados = recorrer_sucursales(
            sucursales,
            descargar,
            opciones=OpcionesReportes(backoff_delays=(2.0, 5.0), jitter_max=1.0),
            notificar_fn=lambda _: None,
            sleep_fn=esperas.append,
            random_fn=lambda _a, b: b,
            **kwargs,
        )
        return resultados, sum(esperas)

    def test_reintenta_y_sigue_con_las_demas(self) -> None:
        intentos: dict[str, int] = {}
        eventos: list[tuple[int, int]] = []

        def descargar(sucursal: str):
            intentos[sucursal] = intentos.get(sucursal, 0) + 1
            if sucursal == "B" or (sucursal == "A" and intentos["A"] == 1):
                raise ErrorReporte("demora")
            if sucursal == "C":
                raise ErrorReporteDefinitivo("faltan columnas")
            return Path(sucursal), ReporteCasos()

        resultados, espera = self._recorrer(
            ["A", "B", "C", "D"], descargar, on_progress=lambda e: eventos.append((e["indice"], e["total"]))
        )
        self.assertEqual([r.ok for r in resultados], [True, False, False, True])
        self.assertEqual(intentos, {"A": 2, "B": 3, "C": 1, "D": 1})
        self.assertEqual(eventos, [(1, 4), (2, 4), (3, 4), (4, 4)])
        self.assertAlmostEqual(espera, 3.0 + 3.0 + 6.0)

    def test_reintento_final_una_sola_vez_y_estados(self) -> None:
        intentos: list[str] = []
        estados: dict[str, list[str]] = {}
        eventos: list[tuple[int, int, bool, bool]] = []

        def descargar(sucursal: str):
            intentos.append(sucursal)
            if sucursal == "C" or (sucursal == "A" and intentos.count("A") <= 3):
                raise ErrorReporte("demora")
            return Path(sucursal), ReporteCasos()

        resultados, _ = self._recorrer(
            ["A", "B", "C"], descargar, reintentar_al_final=True,
            on_estado=lambda s, e: estados.setdefault(s, []).append(e),
            on_progress=lambda e: eventos.append(
                (e["indice"], e["total"], e["resultado"].ok, e.get("reintento", False))
            ),
        )
        self.assertEqual("".join(intentos), "AAABCCCAC")
        self.assertEqual([(r.sucursal, r.ok) for r in resultados], [("A", True), ("B", True), ("C", False)])
        self.assertEqual(estados["A"], [EN_ESPERA, DESCARGANDO, FALLIDA, DESCARGANDO, DESCARGADA])
        self.assertEqual(estados["B"], [EN_ESPERA, DESCARGANDO, DESCARGADA])
        self.assertEqual(estados["C"][-1], FALLIDA)
        self.assertEqual(eventos[-2:], [(1, 2, True, True), (2, 2, False, True)])

    def test_cancelar_en_el_reintento_conserva_el_motivo(self) -> None:
        cancelar = threading.Event()
        intentos: list[str] = []

        def descargar(sucursal: str):
            intentos.append(sucursal)
            if len(intentos) == 6:
                cancelar.set()
            raise ErrorReporte("demora")

        resultados, _ = self._recorrer(
            ["A", "B"], descargar, reintentar_al_final=True, cancel_event=cancelar
        )
        self.assertEqual((len(intentos), [r.error for r in resultados]), (6, ["demora", "demora"]))

    def test_cancelacion_informa_las_pendientes(self) -> None:
        cancelar = threading.Event()

        def descargar(sucursal: str):
            cancelar.set()
            return Path(sucursal), ReporteCasos()

        resultados, _ = self._recorrer(["A", "B", "C"], descargar, cancel_event=cancelar)
        self.assertEqual([r.ok for r in resultados], [True, False, False])

    def test_chrome_cerrado_no_reintenta(self) -> None:
        llamadas: list[str] = []

        def descargar(sucursal: str):
            llamadas.append(sucursal)
            raise NavegadorCerrado("Chrome se cerró")

        resultados, espera = self._recorrer(["A", "B"], descargar)
        self.assertEqual((llamadas, len(resultados), espera), (["A"], 2, 0))


if __name__ == "__main__":
    unittest.main()
