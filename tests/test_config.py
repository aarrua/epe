"""Pruebas unitarias para epe_tools.config."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from epe_tools.config import (
    ConfigError,
    asegurar_config_servicio,
    cargar_config,
    config_servicio_completa,
    guardar_config,
    obtener_ruta_config_por_defecto,
    obtener_ruta_perfil_chrome,
)


class TestConfig(unittest.TestCase):
    def test_archivo_inexistente_devuelve_plantilla_vacia(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "no_existe.json"
            cfg = cargar_config(ruta)
            self.assertEqual(
                cfg,
                {
                    "normalizer": {"url": "", "api_url": "", "usuario": "", "clave": ""},
                    "sitegis": {"url": "", "usuario": "", "clave": ""},
                },
            )
            self.assertFalse(config_servicio_completa(cfg, "normalizer"))

    def test_guardar_leer_y_actualizar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "sub" / "config.local.json"
            cfg = {
                "normalizer": {
                    "url": "https://intranet.ejemplo.local",
                    "usuario": "operador_demo",
                    "clave": "secreto_demo",
                }
            }
            guardar_config(cfg, ruta)
            self.assertTrue(ruta.exists())

            leida = cargar_config(ruta)
            self.assertEqual(leida["normalizer"]["url"], "https://intranet.ejemplo.local")
            self.assertEqual(leida["normalizer"]["usuario"], "operador_demo")
            self.assertEqual(leida["normalizer"]["clave"], "secreto_demo")
            self.assertIn("sitegis", leida)
            self.assertTrue(config_servicio_completa(leida, "normalizer"))

            leida["normalizer"]["usuario"] = "otro_operador"
            guardar_config(leida, ruta)
            actualizada = cargar_config(ruta)
            self.assertEqual(actualizada["normalizer"]["usuario"], "otro_operador")

    def test_json_invalido_lanza_config_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "roto.json"
            ruta.write_text("{esto no es json", encoding="utf-8")
            with self.assertRaises(ConfigError):
                cargar_config(ruta)

    def test_json_no_objeto_lanza_config_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "lista.json"
            ruta.write_text(json.dumps(["a", "b"]), encoding="utf-8")
            with self.assertRaises(ConfigError):
                cargar_config(ruta)

    def test_asegurar_config_pide_y_guarda_cuando_falta_y_reusa_despues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "config.local.json"
            respuestas_input = iter(["https://intranet.ejemplo.local", "usuario_demo"])
            respuestas_pass = iter(["clave_demo"])

            cfg, _ = asegurar_config_servicio(
                "normalizer",
                ruta,
                input_fn=lambda _: next(respuestas_input),
                getpass_fn=lambda _: next(respuestas_pass),
            )
            self.assertTrue(config_servicio_completa(cfg, "normalizer"))
            self.assertTrue(ruta.exists())

            # Segunda corrida con datos completos no debe volver a preguntar
            cfg2, _ = asegurar_config_servicio(
                "normalizer",
                ruta,
                input_fn=lambda _: self.fail("No debía pedir input"),
                getpass_fn=lambda _: self.fail("No debía pedir getpass"),
            )
            self.assertEqual(cfg2["normalizer"]["usuario"], "usuario_demo")

            # Con reconfigurar=True vuelve a pedir y actualiza
            resp_reconf_in = iter(["", "usuario_nuevo"])
            resp_reconf_pass = iter(["clave_nueva"])
            cfg3, _ = asegurar_config_servicio(
                "normalizer",
                ruta,
                reconfigurar=True,
                input_fn=lambda _: next(resp_reconf_in),
                getpass_fn=lambda _: next(resp_reconf_pass),
            )
            self.assertEqual(cfg3["normalizer"]["url"], "https://intranet.ejemplo.local")
            self.assertEqual(cfg3["normalizer"]["usuario"], "usuario_nuevo")
            self.assertEqual(cfg3["normalizer"]["clave"], "clave_nueva")

    def test_rutas_por_defecto_y_perfil_chrome(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                ruta_cfg = obtener_ruta_config_por_defecto()
                self.assertEqual(ruta_cfg, Path(tmp) / "EPE-Tools" / "config.local.json")
                perfil = obtener_ruta_perfil_chrome()
                self.assertEqual(perfil, Path(tmp) / "EPE-Tools" / "chrome_profile")
                self.assertTrue(perfil.is_dir())


if __name__ == "__main__":
    unittest.main()
