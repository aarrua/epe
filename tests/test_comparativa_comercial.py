"""Pruebas unitarias para la clasificación de errores de Comercial en comparativa."""

import unittest

from epe_tools.comparativa import (
    DECISION_ERROR_COMERCIAL,
    es_error_comercial,
    es_error_intranet_desconocido,
    evaluar_comparativa_registro,
)


def _norm(estado: str, estado_intranet: str, distrito_id: str = "100") -> dict[str, str]:
    return {
        "id": "100001",
        "caso": "2.5",
        "estado": estado,
        "estado_intranet": estado_intranet,
        "normalizado": "SI",
        "sucursal": "Sucursal Demo",
        "area": "Area Demo",
        "distrito": "Distrito Demo",
        "distrito_id": distrito_id,
        "calle": "CALLE FALSA",
        "altura": "123",
    }


def _sg(estado: str, ficha_did: str = "100", coincide: str = "SI") -> dict[str, str]:
    return {
        "id": "100001",
        "estado": estado,
        "id_sucursal": "1",
        "sucursal": "Sucursal Demo",
        "id_area": "10",
        "area_tecnica": "Area Demo",
        "id_distrito": ficha_did if coincide == "SI" else "200",
        "distrito": "Distrito Demo" if coincide == "SI" else "Otro Distrito",
        "ficha_id_sucursal": "1",
        "ficha_id_area": "10",
        "ficha_id_distrito": ficha_did,
        "ficha_distrito": "Distrito Demo",
        "coincide_distrito": coincide,
        "area_completa": "Sucursal Demo / Area Demo / Distrito Demo",
    }


class TestComparativaErrorComercial(unittest.TestCase):
    def test_tres_mensajes_comerciales_se_clasifican_error_comercial(self) -> None:
        mensajes = [
            "ERROR: el usuario ya había sido dado de baja en Comercial",
            "ERROR: el código de calle pertenece a un distrito distinto que el cliente",
            "ERROR: no se encontró la calle en Comercial",
            "error:   EL CODIGO DE CALLE pertenece a un distrito distinto que el cliente ",
        ]
        for msg in mensajes:
            with self.subTest(msg=msg):
                self.assertTrue(es_error_comercial(msg))
                self.assertFalse(es_error_intranet_desconocido(msg))
                fila = evaluar_comparativa_registro("100001", _norm("VINCULADO", msg), _sg("VINCULADO"))
                self.assertEqual(fila["decision"], DECISION_ERROR_COMERCIAL)
                self.assertIn("Error de Comercial:", fila["motivo_decision"])
                self.assertEqual(fila["coincide_vinculacion"], "SI")
                self.assertEqual(fila["coincide_ficha_distrito"], "SI")

    def test_error_comercial_agrega_notas_si_hay_conflicto(self) -> None:
        msg = "ERROR: el código de calle pertenece a un distrito distinto que el cliente"
        fila = evaluar_comparativa_registro(
            "100001",
            _norm("VINCULADO", msg, distrito_id="100"),
            _sg("VINCULADO", ficha_did="200", coincide="NO"),
        )
        self.assertEqual(fila["decision"], DECISION_ERROR_COMERCIAL)
        self.assertEqual(fila["coincide_ficha_distrito"], "NO")
        self.assertIn("ficha difiere", fila["motivo_decision"])
        self.assertIn("distrito mapa difiere de ficha", fila["motivo_decision"])

    def test_error_comercial_no_se_oculta_en_desvinculado(self) -> None:
        msg = "ERROR: el usuario ya había sido dado de baja en Comercial"
        fila = evaluar_comparativa_registro("100001", _norm("DESVINCULADO", msg), _sg("DESVINCULADO"))
        self.assertEqual(fila["decision"], DECISION_ERROR_COMERCIAL)

    def test_error_no_catalogado_marca_revisar_incompleto(self) -> None:
        msg = "ERROR: inconsistencia no vista antes"
        self.assertFalse(es_error_comercial(msg))
        self.assertTrue(es_error_intranet_desconocido(msg))
        fila = evaluar_comparativa_registro("100001", _norm("VINCULADO", msg), _sg("VINCULADO"))
        self.assertEqual(fila["decision"], "REVISAR_INCOMPLETO")
        self.assertIn("Error no catalogado en Normalizer:", fila["motivo_decision"])

    def test_procesado_ok_sigue_listo_calcular_altura(self) -> None:
        fila = evaluar_comparativa_registro("100001", _norm("VINCULADO", "Procesado OK"), _sg("VINCULADO"))
        self.assertEqual(fila["decision"], "LISTO_CALCULAR_ALTURA")


if __name__ == "__main__":
    unittest.main()
