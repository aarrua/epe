"""Pruebas offline del catálogo de áreas y distritos (nombres e identificadores ficticios)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from epe_tools import catalogo as cat
from epe_tools.reportes import ErrorReporte
from tests.portal_falso import CasoConPortal

CENTRO, NORTE = "Sucursal Tecnica Centro", "Sucursal Tecnica Norte"
CORTADO = "Area Demo Con Un Nombre Muy La"  # 30 caracteres: así corta el portal
AREAS = {
    CENTRO: {"Area Uno": ["Distrito A", "Distrito B"], CORTADO: ["Distrito C"]},
    NORTE: {"Area Uno": ["Distrito D"], "Area Vacia": []},
}


def _nombres(catalogo: dict) -> dict:
    """Forma compacta: sucursal -> área -> distritos."""
    return {
        s["nombre"]: {a["nombre"]: [d["nombre"] for d in a["distritos"]] for a in s["areas"]}
        for s in catalogo["sucursales"]
    }


def _catalogo() -> dict:
    return {
        "version": 1,
        "actualizado": "2026-12-28T10:00:00-03:00",
        "sucursales": [
            {"nombre": s, "id": "901", "areas": [
                {"nombre": a, "id": "902", "distritos": [{"nombre": d, "id": "903"} for d in distritos]}
                for a, distritos in areas.items()
            ]}
            for s, areas in AREAS.items()
        ],
    }


class TestCatalogoGuardado(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        entorno = patch.dict(os.environ, {"LOCALAPPDATA": str(self.base)})
        entorno.start()
        self.addCleanup(entorno.stop)

    def _main(self, *args: str) -> tuple[int, str]:
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            codigo = cat.main(list(args))
        return codigo, salida.getvalue()

    def test_opciones_reales_no_toca_los_nombres(self) -> None:
        nombres = ["", " ", "TODAS", "- Todos -", "Area  con-", CORTADO]
        reales = cat.opciones_reales([{"nombre": n, "id": "1"} for n in nombres])
        self.assertEqual([o["nombre"] for o in reales], ["Area  con-", CORTADO])

    def test_exportar_solo_nombres_no_lleva_identificadores(self) -> None:
        destino = self.base / "datos" / "catalogo.json"
        cat.guardar_json(cat.ruta_catalogo(), _catalogo())
        with patch.object(cat, "RUTA_NOMBRES", destino):
            self.assertEqual(self._main("--exportar-nombres")[0], 0)
        texto = destino.read_text(encoding="utf-8")
        for interno in ('"id"', "901", "902", "903"):
            self.assertNotIn(interno, texto)
        datos = json.loads(texto)
        self.assertIn("corta", datos["nota"])
        self.assertEqual(
            {s["nombre"]: {a["nombre"]: a["distritos"] for a in s["areas"]} for s in datos["sucursales"]}, AREAS
        )

    def test_resumen_con_cantidades_y_avisos(self) -> None:
        texto = "\n".join(cat.resumir(_catalogo()))
        self.assertRegex(texto, rf"{CENTRO} +2 áreas +3 distritos")
        self.assertRegex(texto, r"TOTAL +4 áreas +4 distritos")
        self.assertIn(f"{NORTE}: 1 áreas sin distritos", texto)
        self.assertIn("hay 2 sucursales y se esperaban 14", texto)

    def test_sin_catalogo_o_danado(self) -> None:
        codigo, texto = self._main()
        self.assertEqual(codigo, 1)
        self.assertIn("Usá --actualizar", texto)
        cat.ruta_catalogo().parent.mkdir(parents=True)
        for contenido in ("{", "[]", '{"version": 1, "sucursales": []}'):
            cat.ruta_catalogo().write_text(contenido, encoding="utf-8")
            self.assertIn("no se puede leer", self._main()[1])

    def test_escritura_atomica(self) -> None:
        ruta = cat.ruta_catalogo()
        cat.guardar_json(ruta, _catalogo())
        previo = ruta.read_bytes()
        with patch("epe_tools.catalogo.os.replace", side_effect=PermissionError("ocupado")):
            with self.assertRaises(PermissionError):
                cat.guardar_json(ruta, {})
        self.assertEqual((ruta.read_bytes(), list(ruta.parent.iterdir())), (previo, [ruta]))


class TestLeerDelPortal(CasoConPortal):
    clase_visor = cat.LectorCatalogo

    def test_cada_area_con_sus_distritos(self) -> None:
        avance: list[tuple[int, int]] = []
        catalogo = self._visor(areas=AREAS).leer_catalogo(lambda i, total, _s: avance.append((i, total)))
        self.assertEqual(_nombres(catalogo), AREAS)
        self.assertEqual(catalogo["sucursales"][0]["areas"][1]["id"], f"id {CORTADO}")
        self.assertEqual((avance, self.avisos), ([(1, 2), (2, 2)], []))
        self.assertEqual(self.portal.clics, ["previo", "casos"])  # nunca ejecuta el reporte

    def test_reintenta_si_la_cascada_no_carga(self) -> None:
        visor = self._visor(areas=AREAS, area_muda=CORTADO, cargas_mudas=1)
        visor.opciones.timeout_paso_s = 4
        self.assertEqual(_nombres(visor.leer_catalogo()), AREAS)
        self.assertEqual(len(self.avisos), 1)
        self.assertIn(f"{CENTRO}: Se agotó la espera en el paso 'distritos de {CORTADO}'", self.avisos[0])

    def test_si_falta_una_sucursal_no_entrega_un_catalogo_incompleto(self) -> None:
        visor = self._visor(areas=AREAS, area_muda=CORTADO)
        visor.opciones.timeout_paso_s = 4
        with self.assertRaisesRegex(ErrorReporte, f"No se pudo leer completo: {CENTRO}. El catálogo anterior"):
            visor.leer_catalogo()


if __name__ == "__main__":
    unittest.main()
