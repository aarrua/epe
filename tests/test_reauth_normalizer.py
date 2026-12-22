"""Pruebas unitarias para la limpieza de sesión al reautenticar Normalizer."""

import unittest

from epe_tools.estado_cliente import _limpiar_sesion_normalizer


class _ContextoFake:
    def __init__(self, *, fallar: bool = False) -> None:
        self.dominios: list[str] = []
        self.fallar = fallar

    def clear_cookies(self, *, domain: str | None = None) -> None:
        if self.fallar:
            raise RuntimeError("boom cookies")
        if domain is not None:
            self.dominios.append(domain)


class _PaginaFake:
    def __init__(
        self,
        url: str = "https://normalizer.ejemplo.invalid/clientes",
        *,
        contexto: _ContextoFake | None = None,
        fallar_eval: bool = False,
    ) -> None:
        self.url = url
        self.context = contexto
        self.fallar_eval = fallar_eval
        self.scripts: list[str] = []

    def evaluate(self, script: str) -> None:
        if self.fallar_eval:
            raise RuntimeError("boom eval")
        self.scripts.append(script)


class TestLimpiarSesionNormalizer(unittest.TestCase):
    def test_limpia_storage_y_cookies_solo_de_dominios_normalizer(self) -> None:
        ctx = _ContextoFake()
        pagina = _PaginaFake(contexto=ctx)
        avisos: list[str] = []

        _limpiar_sesion_normalizer(
            pagina,
            {
                "url": "https://normalizer.ejemplo.invalid/clientes",
                "api_url": "https://api.ejemplo.invalid/v1/clientes",
            },
            notificar_fn=avisos.append,
        )

        self.assertEqual(len(pagina.scripts), 1)
        self.assertIn("localStorage.clear()", pagina.scripts[0])
        self.assertIn("sessionStorage.clear()", pagina.scripts[0])
        self.assertEqual(
            ctx.dominios,
            ["normalizer.ejemplo.invalid", "api.ejemplo.invalid"],
        )
        self.assertEqual(avisos, [])

    def test_deduplica_host_y_tolera_pagina_sin_contexto(self) -> None:
        pagina = _PaginaFake(url="https://normalizer.ejemplo.invalid/otro", contexto=None)
        avisos: list[str] = []

        _limpiar_sesion_normalizer(
            pagina,
            {"url": "https://normalizer.ejemplo.invalid/clientes", "api_url": ""},
            notificar_fn=avisos.append,
        )

        self.assertEqual(len(pagina.scripts), 1)
        self.assertEqual(avisos, [])

    def test_errores_de_eval_y_cookies_no_rompen_y_notifican(self) -> None:
        ctx = _ContextoFake(fallar=True)
        pagina = _PaginaFake(contexto=ctx, fallar_eval=True)
        avisos: list[str] = []

        _limpiar_sesion_normalizer(
            pagina,
            {"url": "https://normalizer.ejemplo.invalid/clientes"},
            notificar_fn=avisos.append,
        )

        self.assertEqual(len(avisos), 2)
        self.assertIn("almacenamiento local", avisos[0])
        self.assertIn("cookies de normalizer.ejemplo.invalid", avisos[1])


if __name__ == "__main__":
    unittest.main()
