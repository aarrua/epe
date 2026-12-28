"""Navegación del portal de reportes contra un portal falso local.

Usa Chrome sin ventana y con un perfil temporal: no toca el perfil ni la sesión reales. Se
saltea si no hay Chrome o si hay una revisión, una descarga o la app abiertas en esta PC.
"""

from __future__ import annotations

import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from epe_tools.coordinacion import InstanciaUnica
from epe_tools.navegador import abrir_sesion_chrome
from epe_tools.reportes import ErrorReporte, OpcionesReportes, VisorReportes, descargar_reportes
from tests.portal_falso import PortalFalso


class TestMenuDelPortal(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        instancia = InstanciaUnica()
        if not instancia.adquirir():
            raise unittest.SkipTest("Hay una revisión, una descarga o la app abiertas en esta PC.")
        cls.addClassCleanup(instancia.liberar)
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(carpeta.cleanup)
        cls.carpeta = Path(carpeta.name)
        sesion = abrir_sesion_chrome(ruta_perfil=cls.carpeta / "perfil", headless=True)
        try:
            cls.contexto, cls.pagina = sesion.__enter__()
        except Exception as exc:
            raise unittest.SkipTest(f"No se pudo abrir Chrome ({type(exc).__name__}).") from None
        cls.addClassCleanup(sesion.__exit__, None, None, None)
        cls.portal = PortalFalso()
        cls.addClassCleanup(cls.portal.cerrar)

    def _visor(self, **cfg) -> VisorReportes:
        self.portal.reiniciar(**cfg)
        self.avisos: list[str] = []
        return VisorReportes(
            self.contexto,
            self.pagina,
            {"url": self.portal.url},
            OpcionesReportes(
                dir_reportes=self.carpeta / "reportes",
                timeout_paso_s=10,
                timeout_reporte_s=15,
                timeout_menu_s=1.5,
                timeout_previo_s=1.0,
            ),
            input_fn=lambda _: self.fail("No debía pedir login"),
            notificar_fn=self.avisos.append,
        )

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
