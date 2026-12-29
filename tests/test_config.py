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
    asegurar_url_servicio,
    guardar_accesos,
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
                    "sitegis": {"url": "", "usuario": "", "clave": "", "metodo": "", "simultaneas": "1"},
                    "cromo": {"url": ""},
                    "reportes": {"url": ""},
                    "coordinacion": {
                        "carpeta": "",
                        "alias": "",
                        "latido_s": "30",
                        "vencimiento_s": "180",
                    },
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

    def test_asegurar_url_pide_solo_la_url_y_conserva_el_resto(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "config.local.json"
            guardar_config({"normalizer": {"usuario": "operador_demo"}}, ruta)
            with self.assertRaises(ConfigError):
                asegurar_url_servicio("reportes", ruta, input_fn=lambda _: "")
            asegurar_url_servicio("reportes", ruta, input_fn=lambda _: "https://reportes.ejemplo.local")
            cfg, _ = asegurar_url_servicio("reportes", ruta, input_fn=lambda _: self.fail("No debía pedir"))
            self.assertEqual(cfg["reportes"]["url"], "https://reportes.ejemplo.local")
            self.assertEqual(cfg["normalizer"]["usuario"], "operador_demo")

    def test_guardar_accesos_mantiene_lo_vacio_y_no_guarda_si_hay_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "config.local.json"
            guardar_config({"coordinacion": {"alias": "PC 1"}}, ruta)
            url = "https://normalizer.ejemplo.local"
            guardar_accesos({"normalizer": (url, "usuario_demo", "clave_demo")}, {}, ruta)
            # La clave vacía mantiene la guardada; la URL de un acceso sí se puede borrar
            guardar_accesos({"normalizer": (url, "otro_demo", "")}, {"cromo": "https://cromo.ejemplo.local"}, ruta)
            cfg = guardar_accesos({}, {"cromo": ""}, ruta)
            self.assertEqual(cfg, cargar_config(ruta))
            self.assertEqual(cfg["normalizer"]["clave"], "clave_demo")
            self.assertEqual(cfg["normalizer"]["usuario"], "otro_demo")
            self.assertEqual((cfg["cromo"]["url"], cfg["coordinacion"]["alias"]), ("", "PC 1"))
            previo = ruta.read_bytes()
            with self.assertRaises(ConfigError) as ctx:
                guardar_accesos({"sitegis": ("sitio-demo", "u", "secreto_demo")}, {}, ruta)
            self.assertNotIn("demo", str(ctx.exception))
            self.assertEqual(ruta.read_bytes(), previo)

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
