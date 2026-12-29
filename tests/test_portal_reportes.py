"""Navegación del portal de reportes contra el portal falso local (ver tests/portal_falso.py)."""

from __future__ import annotations

import unittest
from contextlib import nullcontext
from unittest.mock import patch

from epe_tools.reportes import ErrorReporte, descargar_reportes
from tests.portal_falso import CasoConPortal


class TestMenuDelPortal(CasoConPortal):
    def test_el_portal_falso_reproduce_el_bug(self) -> None:
        visor = self._visor(ultimo="casos")
        visor._abrir_portal()
        visor._clic_menu("Casos Calles")
        with self.assertRaises(ErrorReporte):
            visor._hasta(visor._frame_casos, 1.0, "Casos Calles")
        self.assertEqual(self.portal.clics, ["casos"])

    def test_pasa_por_la_opcion_previa(self) -> None:
        # Sin importar cuál fue el último reporte abierto, ni si es la primera vez
        for ultimo in ("casos", "previo", ""):
            with self.subTest(ultimo=ultimo):
                visor = self._visor(ultimo=ultimo)
                self.assertEqual(
                    visor.listar_sucursales(), ["Sucursal Tecnica Centro", "Sucursal Tecnica Norte"]
                )
                self.assertEqual(self.portal.clics, ["previo", "casos"])
                self.assertEqual(self.avisos, [])

    def test_cancela_el_dialogo_de_la_opcion_previa(self) -> None:
        self._visor(dialogo_previo=True).listar_sucursales()
        self.assertEqual(self.portal.clics, ["previo", "cancelar_previo", "casos"])

    def test_usa_el_run_report_de_casos_calles_y_no_el_del_previo(self) -> None:
        self._visor(dialogo_casos=False).listar_sucursales()
        self.assertEqual(self.portal.clics, ["previo", "casos", "run_casos"])

    def test_repite_la_secuencia_una_vez(self) -> None:
        self._visor(ignorar_casos=1).listar_sucursales()
        self.assertEqual(self.portal.clics, ["previo", "casos", "previo", "casos"])
        self.assertEqual(len(self.avisos), 1)

    def test_falla_con_mensaje_claro_al_segundo_intento(self) -> None:
        visor = self._visor(ignorar_casos=99)
        with self.assertRaisesRegex(ErrorReporte, "no cargó 'Casos Calles' después de dos intentos"):
            visor.listar_sucursales()
        self.assertEqual(self.portal.clics, ["previo", "casos"] * 2)

    def test_descarga_completa(self) -> None:
        ruta, reporte = self._visor().descargar("Sucursal Tecnica Norte", "2026-W52")
        self.assertEqual((ruta.name, reporte.conteos()), ("Sucursal Tecnica Norte.csv", {"1": 1}))
        self.assertEqual(
            self.portal.exportaciones,
            [{"filtros": "Sucursal Tecnica Norte|TODAS|TODOS|-- Todos --", "formato": "csv",
              "separador": "coma", "utf": "true"}],
        )

    def test_solo_faltantes_saltea_los_validos(self) -> None:
        visor = self._visor()
        semana, estados = "2026-W53", []

        def bajar() -> list[str]:
            sesion = nullcontext((self.contexto, self.pagina))
            with patch("epe_tools.reportes.abrir_sesion_chrome", return_value=sesion):
                resultados = descargar_reportes(
                    {"reportes": visor.config}, None, visor.opciones, semana=semana, solo_faltantes=True,
                    on_estado=lambda s, e: estados.append((s, e)), notificar_fn=self.avisos.append,
                )
            self.assertTrue(all(r.ok for r in resultados))
            return [r.sucursal for r in resultados]

        visor.descargar("Sucursal Tecnica Centro", semana)
        self.assertEqual(bajar(), ["Sucursal Tecnica Norte"])
        self.assertEqual({s for s, _ in estados}, {"Sucursal Tecnica Norte"})
        self.assertEqual(bajar(), [])


if __name__ == "__main__":
    unittest.main()
