"""Bloqueos locales de esta PC: una sola app y un solo uso a la vez del perfil de Chrome."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from epe_tools.config import obtener_directorio_datos_local


class InstanciaUnica:
    """Lock local: una sola app por PC, porque el perfil de Chrome no se puede abrir dos veces.

    Windows lo suelta solo si el proceso muere, así que no quedan bloqueos huérfanos.
    """

    def __init__(self, ruta: str | Path | None = None) -> None:
        self.ruta = Path(ruta) if ruta is not None else obtener_directorio_datos_local() / "app.lock"
        self._archivo: Any | None = None

    def adquirir(self) -> bool:
        """True si esta es la única instancia."""
        import msvcrt

        if self._archivo is not None:
            return True
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        archivo = self.ruta.open("a+b")
        try:
            archivo.seek(0)
            msvcrt.locking(archivo.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            archivo.close()
            return False
        self._archivo = archivo
        return True

    def liberar(self) -> None:
        if self._archivo is not None:
            self._archivo.close()
            self._archivo = None
