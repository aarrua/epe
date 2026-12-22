"""Pruebas unitarias offline para epe_tools.sheets_sync y sincronizar_sheets."""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from epe_tools.comparativa import COLUMNAS_COMPARATIVA
from epe_tools.fuentes import escribir_csv_atomico, leer_texto_con_fallback
from epe_tools.sheets_sync import (
    asegurar_hoja,
    cargar_config_sheets,
    construir_matriz_desde_csv,
    construir_rango_a1,
    escribir_entrada_csv,
    extraer_spreadsheet_id,
    filtrar_mapa_listos,
    guardar_config_sheets,
    leer_ids_desde_filas,
    reemplazar_hoja,
    validar_ruta_fuera_del_repo,
)
from epe_tools.sitegis import COLUMNAS_MAPA
from sincronizar_sheets import main as cli_main


class _ExecFake:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def execute(self) -> dict:
        return self._payload


class _ValuesFake:
    def __init__(self, registro: dict) -> None:
        self._registro = registro

    def get(self, *, spreadsheetId: str, range: str) -> _ExecFake:
        self._registro["calls"].append(("get", spreadsheetId, range))
        return _ExecFake({"values": self._registro.get("values", [])})

    def clear(self, *, spreadsheetId: str, range: str, body: dict) -> _ExecFake:
        self._registro["calls"].append(("clear", spreadsheetId, range, body))
        return _ExecFake({})

    def update(
        self,
        *,
        spreadsheetId: str,
        range: str,
        valueInputOption: str,
        body: dict,
    ) -> _ExecFake:
        self._registro["calls"].append(
            ("update", spreadsheetId, range, valueInputOption, body)
        )
        return _ExecFake({})


class _SpreadsheetsFake:
    def __init__(self, registro: dict) -> None:
        self._registro = registro

    def get(self, *, spreadsheetId: str, fields: str) -> _ExecFake:
        self._registro["calls"].append(("meta", spreadsheetId, fields))
        hojas = [{"properties": {"title": t}} for t in self._registro["tabs"]]
        return _ExecFake({"sheets": hojas})

    def batchUpdate(self, *, spreadsheetId: str, body: dict) -> _ExecFake:
        self._registro["calls"].append(("batchUpdate", spreadsheetId, body))
        for req in body.get("requests", []):
            titulo = req["addSheet"]["properties"]["title"]
            self._registro["tabs"].append(titulo)
        return _ExecFake({})

    def values(self) -> _ValuesFake:
        return _ValuesFake(self._registro)


class _ServicioFake:
    def __init__(self, tabs: list[str] | None = None, values: list[list[str]] | None = None) -> None:
        self.registro = {
            "tabs": list(tabs or []),
            "values": list(values or []),
            "calls": [],
        }

    def spreadsheets(self) -> _SpreadsheetsFake:
        return _SpreadsheetsFake(self.registro)


def _crear_csvs_ejemplo(carpeta: Path) -> tuple[Path, Path]:
    ruta_comp = carpeta / "comparativa.csv"
    ruta_mapa = carpeta / "mapa.csv"

    filas_comp = []
    for cid, decision in (
        ("100001", "LISTO_CALCULAR_ALTURA"),
        ("100002", "ERROR_COMERCIAL"),
        ("100003", "OMITIR_DESVINCULADO"),
        ("100004", "CAMBIO_DISTRITO"),
    ):
        fila = {col: "" for col in COLUMNAS_COMPARATIVA}
        fila["id"] = cid
        fila["caso"] = "2.5"
        fila["decision"] = decision
        filas_comp.append(fila)

    filas_mapa = []
    for cid, estado, coincide in (
        ("100001", "VINCULADO", "SI"),
        ("100002", "VINCULADO", "SI"),
        ("100003", "DESVINCULADO", ""),
        ("100004", "VINCULADO", "NO"),
    ):
        fila = {col: "" for col in COLUMNAS_MAPA}
        fila["id"] = cid
        fila["estado"] = estado
        fila["coincide_distrito"] = coincide
        filas_mapa.append(fila)

    escribir_csv_atomico(ruta_comp, COLUMNAS_COMPARATIVA, filas_comp, delimitador=";")
    escribir_csv_atomico(ruta_mapa, COLUMNAS_MAPA, filas_mapa, delimitador=";")
    return ruta_comp, ruta_mapa


class TestSheetsSync(unittest.TestCase):
    def test_extraer_spreadsheet_id_desde_url_y_id_directo(self) -> None:
        id_esperado = "1AbCdEfGhIjKlMnOpQrStUvWxYz1234567890"
        url = f"https://docs.google.com/spreadsheets/d/{id_esperado}/edit?gid=0#gid=0"
        self.assertEqual(extraer_spreadsheet_id(url), id_esperado)
        self.assertEqual(extraer_spreadsheet_id(id_esperado), id_esperado)
        with self.assertRaises(ValueError):
            extraer_spreadsheet_id("no-valido")

    def test_construir_rango_a1_escapa_comilla_simple(self) -> None:
        self.assertEqual(
            construir_rango_a1("Lote d'Oeste 2.5", "A:ZZ"),
            "'Lote d''Oeste 2.5'!A:ZZ",
        )
        self.assertEqual(construir_rango_a1("Comparativa"), "'Comparativa'")

    def test_leer_ids_desde_filas_autodeteccion_y_deduplicacion(self) -> None:
        filas = [
            ["Caso", "\ufeffFSCLIENTID", "Nota"],
            ["2.5", "100001", "a"],
            ["2.5", "100002", "b"],
            ["2.5", "100001", "duplicado"],
            ["2.5", "   ", "vacio"],
            ["2.5"],
        ]
        ids, col = leer_ids_desde_filas(filas)
        self.assertEqual(col, "FSCLIENTID")
        self.assertEqual(ids, ["100001", "100002"])

        with self.assertRaises(ValueError):
            leer_ids_desde_filas(filas, columna_id="INEXISTENTE")

    def test_validar_ruta_fuera_del_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            dentro = repo / "clave.json"
            fuera = base / "config" / "clave.json"

            with self.assertRaises(ValueError):
                validar_ruta_fuera_del_repo(dentro, repo)
            self.assertEqual(
                validar_ruta_fuera_del_repo(fuera, repo),
                fuera.resolve(),
            )

    def test_filtrar_mapa_listos_excluye_error_comercial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            comp, mapa = _crear_csvs_ejemplo(Path(tmp))
            listos = filtrar_mapa_listos(comp, mapa)
            self.assertEqual([r["id"] for r in listos], ["100001"])
            self.assertEqual(tuple(listos[0].keys()), COLUMNAS_MAPA)

    def test_construir_matriz_desde_csv_y_escribir_entrada(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            comp, _ = _crear_csvs_ejemplo(carpeta)
            matriz, total = construir_matriz_desde_csv(
                comp,
                delimitador=";",
                solo_decision="LISTO_CALCULAR_ALTURA",
            )
            self.assertEqual(total, 1)
            self.assertEqual(matriz[0], list(COLUMNAS_COMPARATIVA))
            self.assertEqual(matriz[1][0], "100001")

            entrada = carpeta / "entrada.csv"
            escribir_entrada_csv(entrada, ["100001", "100002"], columna_id="FSCLIENTID")
            texto = leer_texto_con_fallback(entrada)
            self.assertIn("FSCLIENTID", texto.splitlines()[0])
            self.assertEqual(len(texto.splitlines()), 3)

    def test_asegurar_y_reemplazar_hoja_con_raw_y_dry_run(self) -> None:
        servicio = _ServicioFake(tabs=["Entrada"])
        self.assertFalse(asegurar_hoja(servicio, "IDPLANILLA123456", "Entrada"))
        self.assertTrue(asegurar_hoja(servicio, "IDPLANILLA123456", "Comparativa"))

        matriz = [["id", "caso"], ["100001", "2.5"]]
        res_dry = reemplazar_hoja(
            servicio,
            "IDPLANILLA123456",
            "Listos_Altura",
            matriz,
            dry_run=True,
        )
        self.assertTrue(res_dry["dry_run"])
        self.assertEqual(res_dry["filas"], 1)
        self.assertNotIn("Listos_Altura", servicio.registro["tabs"])

        res_ok = reemplazar_hoja(
            servicio,
            "IDPLANILLA123456",
            "Listos_Altura",
            matriz,
            dry_run=False,
        )
        self.assertTrue(res_ok["hoja_creada"])
        self.assertEqual(res_ok["filas"], 1)
        updates = [c for c in servicio.registro["calls"] if c[0] == "update"]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][3], "RAW")

    def test_config_sheets_roundtrip_y_cli_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            ruta_cfg = carpeta / "sheets.local.json"
            guardar_config_sheets({"spreadsheet_id": "1AbCdEfGhIjKlMnOpQrStUvWxYz"}, ruta_cfg)
            cfg = cargar_config_sheets(ruta_cfg)
            self.assertEqual(cfg["spreadsheet_id"], "1AbCdEfGhIjKlMnOpQrStUvWxYz")
            self.assertEqual(cfg["hoja_listos"], "Listos_Altura")

            comp, mapa = _crear_csvs_ejemplo(carpeta)
            salida_listos = carpeta / "listos.csv"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(
                    [
                        "filtrar-listos",
                        "--comparativa",
                        str(comp),
                        "--mapa",
                        str(mapa),
                        "--salida",
                        str(salida_listos),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertIn("1 clientes en LISTO_CALCULAR_ALTURA", buf.getvalue())
            self.assertTrue(salida_listos.exists())

            buf_dry = io.StringIO()
            with redirect_stdout(buf_dry):
                rc_dry = cli_main(
                    [
                        "subir",
                        "--comparativa",
                        str(comp),
                        "--mapa",
                        str(mapa),
                        "--dry-run",
                    ]
                )
            self.assertEqual(rc_dry, 0)
            self.assertIn("[DRY-RUN] Pestaña 'Comparativa': 4 filas", buf_dry.getvalue())
            self.assertIn("[DRY-RUN] Pestaña 'Listos_Altura': 1 filas", buf_dry.getvalue())


if __name__ == "__main__":
    unittest.main()
