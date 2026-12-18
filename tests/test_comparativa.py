"""Pruebas unitarias offline para epe_tools.comparativa."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from epe_tools.comparativa import (
    COLUMNAS_COMPARATIVA,
    cargar_csv_por_id,
    construir_comparativa,
    escribir_comparativa_csv,
    evaluar_comparativa_registro,
    resumir_decisiones,
)


def _norm(estado="VINCULADO", distrito_id="10", **extra) -> dict[str, str]:
    base = {
        "id": "100",
        "caso": "2.5",
        "estado": estado,
        "estado_intranet": "Sin datos",
        "normalizado": "NO",
        "sucursal": "Sur",
        "area": "Area 1",
        "distrito": "Distrito A",
        "distrito_id": distrito_id,
        "calle": "Calle Demo",
        "altura": "123",
        "detalle": "",
    }
    base.update(extra)
    return base


def _sg(
    estado="VINCULADO",
    ficha_id_distrito="10",
    coincide_distrito="SI",
    area_completa="Sur / Area 1 / Distrito A",
    **extra,
) -> dict[str, str]:
    base = {
        "id": "100",
        "estado": estado,
        "id_sucursal": "1",
        "sucursal": "Sur",
        "id_area": "2",
        "area_tecnica": "Area 1",
        "id_distrito": "10",
        "distrito": "Distrito A",
        "ficha_id_sucursal": "1",
        "ficha_id_area": "2",
        "ficha_id_distrito": ficha_id_distrito,
        "ficha_distrito": "Distrito A",
        "coincide_distrito": coincide_distrito,
        "area_completa": area_completa,
    }
    base.update(extra)
    return base


class TestComparativa(unittest.TestCase):
    def test_matriz_decisiones_completa(self) -> None:
        # LISTO_CALCULAR_ALTURA (incluso con espacios en distrito_id)
        r_ok = evaluar_comparativa_registro(
            "1",
            _norm(distrito_id=" 10 "),
            _sg(ficha_id_distrito="10", coincide_distrito="SI"),
        )
        self.assertEqual(r_ok["decision"], "LISTO_CALCULAR_ALTURA")
        self.assertEqual(r_ok["coincide_vinculacion"], "SI")
        self.assertEqual(r_ok["coincide_ficha_distrito"], "SI")

        # CAMBIO_DISTRITO
        r_cam = evaluar_comparativa_registro(
            "2",
            _norm(),
            _sg(id_distrito="20", distrito="Distrito B", coincide_distrito="NO"),
        )
        self.assertEqual(r_cam["decision"], "CAMBIO_DISTRITO")

        # OMITIR_DESVINCULADO
        r_desv = evaluar_comparativa_registro(
            "3",
            _norm(estado="DESVINCULADO"),
            _sg(estado="DESVINCULADO", coincide_distrito="", area_completa=""),
        )
        self.assertEqual(r_desv["decision"], "OMITIR_DESVINCULADO")

        # REVISAR_CONFLICTO_VINCULACION
        r_cv = evaluar_comparativa_registro(
            "4",
            _norm(estado="VINCULADO"),
            _sg(estado="DESVINCULADO"),
        )
        self.assertEqual(r_cv["decision"], "REVISAR_CONFLICTO_VINCULACION")
        self.assertEqual(r_cv["coincide_vinculacion"], "NO")

        # REVISAR_CONFLICTO_FICHA (distintos y faltante)
        r_cf1 = evaluar_comparativa_registro(
            "5",
            _norm(distrito_id="10"),
            _sg(ficha_id_distrito="99"),
        )
        self.assertEqual(r_cf1["decision"], "REVISAR_CONFLICTO_FICHA")
        self.assertEqual(r_cf1["coincide_ficha_distrito"], "NO")

        r_cf2 = evaluar_comparativa_registro(
            "6",
            _norm(distrito_id=""),
            _sg(ficha_id_distrito="10"),
        )
        self.assertEqual(r_cf2["decision"], "REVISAR_CONFLICTO_FICHA")

        # REVISAR_INCOMPLETO (falta en alguna tabla, REVISAR o sin mapa)
        r_inc1 = evaluar_comparativa_registro("7", None, _sg(), caso="4")
        self.assertEqual(r_inc1["decision"], "REVISAR_INCOMPLETO")
        self.assertEqual(r_inc1["caso"], "4")

        r_inc2 = evaluar_comparativa_registro("8", _norm(), None)
        self.assertEqual(r_inc2["decision"], "REVISAR_INCOMPLETO")

        r_inc3 = evaluar_comparativa_registro(
            "9",
            _norm(estado="REVISAR (no devuelto por API)"),
            _sg(),
        )
        self.assertEqual(r_inc3["decision"], "REVISAR_INCOMPLETO")

        r_inc4 = evaluar_comparativa_registro(
            "10",
            _norm(),
            _sg(coincide_distrito="", area_completa="SIN GEOMETRIA EN MAPA"),
        )
        self.assertEqual(r_inc4["decision"], "REVISAR_INCOMPLETO")

    def test_escritura_atomica_y_lectura_csv_comparativa(self) -> None:
        ids = ["1", "2", "3"]
        por_norm = {"1": _norm(id="1"), "2": _norm(id="2")}
        por_sg = {
            "1": _sg(id="1"),
            "2": _sg(id="2", distrito="Distrito B", coincide_distrito="NO"),
            "3": _sg(id="3"),
        }
        filas = construir_comparativa(ids, por_norm, por_sg, caso="2.5")
        resumen = resumir_decisiones(filas)
        self.assertEqual(
            resumen,
            {"LISTO_CALCULAR_ALTURA": 1, "CAMBIO_DISTRITO": 1, "REVISAR_INCOMPLETO": 1},
        )

        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "resultados_comparativa.csv"
            escribir_comparativa_csv(ruta, filas)
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

            with ruta.open("r", newline="", encoding="utf-8-sig") as f:
                lector = csv.DictReader(f, delimiter=";")
                self.assertEqual(tuple(lector.fieldnames or ()), COLUMNAS_COMPARATIVA)

            leidas = cargar_csv_por_id(ruta)
            self.assertEqual(leidas["1"]["decision"], "LISTO_CALCULAR_ALTURA")
            self.assertEqual(leidas["2"]["decision"], "CAMBIO_DISTRITO")
            self.assertEqual(leidas["3"]["decision"], "REVISAR_INCOMPLETO")


if __name__ == "__main__":
    unittest.main()
