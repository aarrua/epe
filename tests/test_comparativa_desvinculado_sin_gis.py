"""Pruebas unitarias para DESVINCULADO cuando SiteGIS no tiene registro."""

import unittest

from epe_tools.comparativa import (
    DECISION_ERROR_COMERCIAL,
    ESTADO_SITEGIS_NO_ENCONTRADO,
    evaluar_comparativa_registro,
)


def _norm(estado: str, estado_intranet: str = "Sin datos") -> dict[str, str]:
    return {
        "id": "100001",
        "caso": "2.5",
        "estado": estado,
        "estado_intranet": estado_intranet,
        "normalizado": "SI",
        "sucursal": "Sucursal Demo",
        "area": "Area Demo",
        "distrito": "Distrito Demo",
        "distrito_id": "100",
        "calle": "CALLE FALSA",
        "altura": "0",
    }


def _sg(estado: str) -> dict[str, str]:
    return {
        "id": "100001",
        "estado": estado,
        "id_sucursal": "",
        "sucursal": "",
        "id_area": "",
        "area_tecnica": "",
        "id_distrito": "",
        "distrito": "",
        "ficha_id_sucursal": "",
        "ficha_id_area": "",
        "ficha_id_distrito": "",
        "ficha_distrito": "",
        "coincide_distrito": "",
        "area_completa": "",
    }


class TestComparativaDesvinculadoSinSiteGis(unittest.TestCase):
    def test_desvinculado_no_encontrado_en_sitegis_es_omitir(self) -> None:
        fila = evaluar_comparativa_registro(
            "100001",
            _norm("DESVINCULADO"),
            _sg(ESTADO_SITEGIS_NO_ENCONTRADO),
        )
        self.assertEqual(fila["decision"], "OMITIR_DESVINCULADO")
        self.assertEqual(fila["coincide_vinculacion"], "")
        self.assertIn("sin registro en SiteGIS", fila["motivo_decision"])

    def test_desvinculado_sin_fila_sitegis_sigue_revisar_incompleto(self) -> None:
        fila = evaluar_comparativa_registro("100001", _norm("DESVINCULADO"), None)
        self.assertEqual(fila["decision"], "REVISAR_INCOMPLETO")
        self.assertEqual(fila["motivo_decision"], "Falta registro en SiteGIS")

    def test_vinculado_no_encontrado_en_sitegis_sigue_revisar_incompleto(self) -> None:
        fila = evaluar_comparativa_registro(
            "100001",
            _norm("VINCULADO"),
            _sg(ESTADO_SITEGIS_NO_ENCONTRADO),
        )
        self.assertEqual(fila["decision"], "REVISAR_INCOMPLETO")

    def test_desvinculado_error_red_sitegis_sigue_revisar_incompleto(self) -> None:
        fila = evaluar_comparativa_registro(
            "100001",
            _norm("DESVINCULADO"),
            _sg("REVISAR (no se pudo leer)"),
        )
        self.assertEqual(fila["decision"], "REVISAR_INCOMPLETO")

    def test_desvinculado_no_encontrado_con_error_comercial_prioriza_comercial(self) -> None:
        fila = evaluar_comparativa_registro(
            "100001",
            _norm("DESVINCULADO", "ERROR: el usuario ya había sido dado de baja en Comercial"),
            _sg(ESTADO_SITEGIS_NO_ENCONTRADO),
        )
        self.assertEqual(fila["decision"], DECISION_ERROR_COMERCIAL)
        self.assertEqual(fila["coincide_vinculacion"], "")
        self.assertIn("[sin registro en SiteGIS]", fila["motivo_decision"])

    def test_desvinculado_no_encontrado_con_error_desconocido_es_revisar(self) -> None:
        fila = evaluar_comparativa_registro(
            "100001",
            _norm("DESVINCULADO", "ERROR: mensaje no catalogado"),
            _sg(ESTADO_SITEGIS_NO_ENCONTRADO),
        )
        self.assertEqual(fila["decision"], "REVISAR_INCOMPLETO")
        self.assertEqual(fila["coincide_vinculacion"], "")


if __name__ == "__main__":
    unittest.main()
