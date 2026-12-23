"""Cancelación ordenada con Ctrl+C para las herramientas de consola."""

from __future__ import annotations

import signal
import threading
from typing import Any


class CancelacionConCtrlC:
    """El primer Ctrl+C pide cancelar y deja cerrar Chrome y soltar el turno; el segundo corta.

    Sin esto, la interrupción cae en medio de una llamada de Playwright.
    """

    def __init__(self) -> None:
        self.evento = threading.Event()
        self._anterior: Any = None

    def _recibir(self, _senal: int, _marco: Any) -> None:
        if self.evento.is_set():
            raise KeyboardInterrupt
        self.evento.set()
        print("\nCancelando... (Ctrl+C otra vez para cortar ya)", flush=True)

    def __enter__(self) -> CancelacionConCtrlC:
        self._anterior = signal.signal(signal.SIGINT, self._recibir)
        return self

    def __exit__(self, *_exc: object) -> None:
        signal.signal(signal.SIGINT, self._anterior)

    def input(self, mensaje: str) -> str:
        """input() en el que Ctrl+C interrumpe enseguida, porque ahí no hay nada en curso."""
        previo = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            return input(mensaje)
        finally:
            signal.signal(signal.SIGINT, previo)
