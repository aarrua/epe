"""Pruebas unitarias para epe_tools.navegador."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from epe_tools.navegador import configurar_entorno_certificados_sistema


class TestNavegador(unittest.TestCase):
    def test_establece_node_use_system_ca_si_no_esta_definida(self) -> None:
        entorno = {k: v for k, v in os.environ.items() if k != "NODE_USE_SYSTEM_CA"}
        with patch.dict(os.environ, entorno, clear=True):
            valor = configurar_entorno_certificados_sistema()
            self.assertEqual(valor, "1")
            self.assertEqual(os.environ.get("NODE_USE_SYSTEM_CA"), "1")

    def test_respeta_valor_previo_de_node_use_system_ca(self) -> None:
        with patch.dict(os.environ, {"NODE_USE_SYSTEM_CA": "0"}, clear=False):
            valor = configurar_entorno_certificados_sistema()
            self.assertEqual(valor, "0")
            self.assertEqual(os.environ.get("NODE_USE_SYSTEM_CA"), "0")


if __name__ == "__main__":
    unittest.main()
