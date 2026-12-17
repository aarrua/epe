"""Pruebas unitarias para epe_tools.fuentes."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from epe_tools.fuentes import (
    DestinoCsvLocal,
    FuenteArchivoLocal,
    cargar_clientes_archivo,
    cargar_progreso_csv,
    construir_columnas_salida,
)


class TestFuentes(unittest.TestCase):
    def test_cargar_txt_deduplica_preservando_orden(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "clientes.txt"
            ruta.write_text("\ufeff100001\n\n  100002  \n100001\n100003\n", encoding="utf-8")
            ids = FuenteArchivoLocal(ruta).cargar_ids()
            self.assertEqual(ids, ["100001", "100002", "100003"])

    def test_cargar_csv_sheets_coma_y_columna_por_nombre_o_indice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "hoja.csv"
            ruta.write_text(
                "caso,Cliente ID,Observación\n"
                "2.5,200001,primero\n"
                "2.5,200002,segundo\n"
                "2.5,200001,duplicado\n",
                encoding="utf-8",
            )
            por_nombre = cargar_clientes_archivo(ruta, columna_id="Cliente ID")
            por_indice = cargar_clientes_archivo(ruta, columna_id="1")
            self.assertEqual(por_nombre, ["200001", "200002"])
            self.assertEqual(por_indice, ["200001", "200002"])

    def test_cargar_csv_punto_y_coma_con_windows_1252(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "clientes_win.csv"
            contenido = "nro_caso;id_cliente;descripción\n4;300001;Ubicación válida\n4;300002;Señal\n"
            ruta.write_bytes(contenido.encode("windows-1252"))
            ids = cargar_clientes_archivo(ruta)
            self.assertEqual(ids, ["300001", "300002"])

    def test_cargar_csv_multicolumna_sin_columna_obvia_falla_con_detalle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "ambiguo.csv"
            ruta.write_text("col_a,col_b\n1,2\n", encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                cargar_clientes_archivo(ruta)
            self.assertIn("columna-id", str(ctx.exception))

    def test_construir_columnas_con_y_sin_caso(self) -> None:
        esperadas = [
            "id",
            "caso",
            "estado",
            "estado_intranet",
            "normalizado",
            "sucursal",
            "area",
            "distrito",
            "distrito_id",
            "calle",
            "altura",
            "detalle",
        ]
        self.assertEqual(construir_columnas_salida(), esperadas)
        self.assertEqual(construir_columnas_salida("2.5"), esperadas)

    def test_reanudacion_y_limpieza_atomica_de_errores(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "resultados.csv"
            columnas = construir_columnas_salida("4")
            with ruta.open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=columnas, delimiter=";")
                w.writeheader()
                w.writerow({"id": "101", "caso": "4", "estado": "VINCULADO", "estado_intranet": "Sin datos"})
                w.writerow({"id": "102", "caso": "4", "estado": "ERROR (timeout)", "estado_intranet": "NO_DISPONIBLE"})
                w.writerow({"id": "103", "caso": "4", "estado": "REVISAR (no se pudo leer)", "estado_intranet": "NO_DISPONIBLE"})
                w.writerow({"id": "104", "caso": "4", "estado": "REVISAR (no devuelto por API)", "estado_intranet": "NO_DISPONIBLE"})

            procesados, escribir_header, limpiados, backup = cargar_progreso_csv(ruta, columnas)
            self.assertFalse(escribir_header)
            self.assertIsNone(backup)
            self.assertEqual(limpiados, 2)
            self.assertEqual(procesados, {"101", "104"})

            # Verifica que no hayan quedado temporales y que las filas válidas sigan intactas
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])
            with ruta.open("r", newline="", encoding="utf-8-sig") as f:
                filas = list(csv.DictReader(f, delimiter=";"))
            self.assertEqual([r["id"] for r in filas], ["101", "104"])

    def test_destino_csv_respalda_formato_anterior(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "resultados.csv"
            ruta.write_text("id;estado;estado_intranet\n101;VINCULADO;Sin datos\n", encoding="utf-8-sig")
            destino = DestinoCsvLocal(ruta, construir_columnas_salida(), delimitador=";")
            try:
                procesados = destino.cargar_procesados()
                self.assertEqual(procesados, set())
                self.assertIsNotNone(destino.backup_creado)
                self.assertTrue(destino.backup_creado.exists())
                destino.escribir_fila(
                    {
                        "id": "101",
                        "caso": "",
                        "estado": "VINCULADO",
                        "estado_intranet": "Sin datos",
                    }
                )
            finally:
                destino.cerrar()


if __name__ == "__main__":
    unittest.main()
