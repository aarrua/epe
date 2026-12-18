"""Pruebas unitarias offline para epe_tools.sitegis."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from epe_tools.fuentes import DestinoCsvLocal, cargar_progreso_csv
from epe_tools.sitegis import (
    COLUMNAS_MAPA,
    ErrorTransitorioSiteGis,
    SesionSiteGisVencidaError,
    clasificar_error_evaluacion,
    construir_fila_mapa,
    consultar_cliente_sitegis_con_resiliencia,
    es_fila_sitegis_reintentable,
    es_respuesta_html,
    evaluar_registros_client,
)


class TestSiteGis(unittest.TestCase):
    def test_validacion_exacta_id_en_client(self) -> None:
        # records vacío -> REVISAR
        est_vacio, _, _ = evaluar_registros_client("100001", {"records": []})
        self.assertTrue(est_vacio.startswith("REVISAR"))

        # distinto ID devuelto -> REVISAR
        est_distinto, _, _ = evaluar_registros_client(
            "100001",
            {"records": [{"id": "999999", "vinculacion": "1"}]},
        )
        self.assertEqual(est_distinto, "REVISAR (id distinto en respuesta)")

        # múltiples registros conflictivos -> REVISAR
        est_amb, _, _ = evaluar_registros_client(
            "100001",
            {
                "records": [
                    {"id": "100001", "vinculacion": "1", "area3_id": "10"},
                    {"id": "100001", "vinculacion": "0", "area3_id": "10"},
                ]
            },
        )
        self.assertEqual(est_amb, "REVISAR (múltiples registros ambiguos)")

        # múltiples idénticos -> válido
        est_ok, ficha_ok, _ = evaluar_registros_client(
            "100001",
            {
                "records": [
                    {"id": "100001", "vinculacion": "1", "area1_id": "1", "area3_id": "10", "area3": "Distrito X"},
                    {"id": "100001", "vinculacion": "1", "area1_id": "1", "area3_id": "10", "area3": "Distrito X"},
                ]
            },
        )
        self.assertEqual(est_ok, "VINCULADO")
        self.assertEqual(ficha_ok["ficha_id_distrito"], "10")

    def test_clasificacion_vinculacion(self) -> None:
        for raw, esperado in [
            ("1", "VINCULADO"),
            (1, "VINCULADO"),
            ("0", "DESVINCULADO"),
            (0, "DESVINCULADO"),
            ("2", "REVISAR (vinculacion inesperada: 2)"),
            (None, "REVISAR (vinculacion inesperada: VACIO)"),
            ("", "REVISAR (vinculacion inesperada: VACIO)"),
        ]:
            estado, _, _ = evaluar_registros_client(
                "200001",
                {"records": [{"id": "200001", "vinculacion": raw}]},
            )
            self.assertEqual(estado, esperado)

    def test_deteccion_html_sesion_vencida_y_reintento_mismo_id(self) -> None:
        self.assertTrue(es_respuesta_html("  <!DOCTYPE html><html><body>Login</body></html>"))
        self.assertFalse(es_respuesta_html('{"records": []}'))
        self.assertIsInstance(
            clasificar_error_evaluacion(RuntimeError("SESION_VENCIDA: html")),
            SesionSiteGisVencidaError,
        )
        self.assertIsInstance(
            clasificar_error_evaluacion(RuntimeError("TRANSITORIO: timeout")),
            ErrorTransitorioSiteGis,
        )

        intentos = 0
        reauths = 0
        sleeps: list[float] = []

        def fake_eval(cid: str):
            nonlocal intentos
            intentos += 1
            if intentos == 1:
                raise RuntimeError("SESION_VENCIDA: /client devolvió HTML en lugar de JSON")
            if intentos == 2:
                raise RuntimeError("TRANSITORIO: /server/db/search (timeout HTTP 0)")
            return {
                "estado": "VINCULADO",
                "id_sucursal": "1",
                "sucursal": "Sur",
                "id_area": "2",
                "area_tecnica": "Area 2",
                "id_distrito": "10",
                "distrito": "Distrito Demo",
                "ficha_id_sucursal": "1",
                "ficha_id_area": "2",
                "ficha_id_distrito": "10",
                "ficha_distrito": "Distrito Demo",
                "coincide_distrito": "SI",
                "area_completa": "Sur / Area 2 / Distrito Demo",
            }

        def fake_reauth() -> None:
            nonlocal reauths
            reauths += 1

        fila = consultar_cliente_sitegis_con_resiliencia(
            "300001",
            ejecutar_consulta=fake_eval,
            reautenticar=fake_reauth,
            backoff_delays=(1.5, 3.0),
            jitter_max=0.2,
            sleep_fn=sleeps.append,
            random_fn=lambda a, b: 0.1,
            notificar_fn=lambda _: None,
        )
        self.assertEqual(intentos, 3)
        self.assertEqual(reauths, 1)
        self.assertEqual(sleeps, [1.6])
        self.assertEqual(fila["id"], "300001")
        self.assertEqual(fila["estado"], "VINCULADO")
        self.assertEqual(fila["coincide_distrito"], "SI")

    def test_reanudacion_y_escritura_atomica_resultados_mapa(self) -> None:
        self.assertEqual(len(COLUMNAS_MAPA), 14)
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "resultados_mapa.csv"
            destino = DestinoCsvLocal(
                ruta,
                COLUMNAS_MAPA,
                delimitador=";",
                es_reintentable=es_fila_sitegis_reintentable,
            )
            destino.cargar_procesados()
            destino.escribir_fila(
                construir_fila_mapa("101", estado="VINCULADO", coincide_distrito="SI", area_completa="A / B")
            )
            destino.escribir_fila(
                construir_fila_mapa("102", estado="ERROR (timeout)")
            )
            destino.escribir_fila(
                construir_fila_mapa("103", estado="VINCULADO", area_completa="SIN AREA EN COORDENADAS")
            )
            destino.escribir_fila(
                construir_fila_mapa("104", estado="REVISAR (no encontrado)")
            )
            destino.cerrar()

            procesados, escribir_header, limpiados, backup = cargar_progreso_csv(
                ruta,
                COLUMNAS_MAPA,
                delimitador=";",
                es_reintentable=es_fila_sitegis_reintentable,
            )
            self.assertFalse(escribir_header)
            self.assertIsNone(backup)
            self.assertEqual(limpiados, 2)
            self.assertEqual(procesados, {"101", "104"})
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

            with ruta.open("r", newline="", encoding="utf-8-sig") as f:
                lector = csv.DictReader(f, delimiter=";")
                self.assertEqual(tuple(lector.fieldnames or ()), COLUMNAS_MAPA)
                ids_restantes = [r["id"] for r in lector]
            self.assertEqual(ids_restantes, ["101", "104"])


if __name__ == "__main__":
    unittest.main()
