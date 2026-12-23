"""Hilo trabajador para interfaces: una tarea a la vez, comunicada por queue.Queue.

No importa tkinter. La interfaz lee la cola desde su propio hilo (con after()) y responde las
preguntas; Playwright se crea y se usa siempre dentro del hilo trabajador.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from typing import Any, Callable


class TareaCancelada(RuntimeError):
    """Se canceló mientras la tarea esperaba una respuesta."""


@dataclass
class Aviso:
    texto: str


@dataclass
class Progreso:
    evento: dict[str, Any]


@dataclass
class Pregunta:
    """Pregunta de sí/no: la tarea queda esperando hasta que la interfaz llame a responder()."""

    titulo: str
    texto: str
    es_login: bool = False
    respuesta: bool | None = None
    _lista: threading.Event = field(default_factory=threading.Event)

    def responder(self, valor: bool) -> None:
        self.respuesta = valor
        self._lista.set()


@dataclass
class Fin:
    """Cierre de la tarea: trae el resultado o el error."""

    resultado: Any = None
    error: BaseException | None = None


class ContextoTarea:
    """Lo que recibe la función que corre en el hilo trabajador."""

    def __init__(self, cola: queue.Queue[Any]) -> None:
        self._cola = cola
        self.cancelar = threading.Event()

    def avisar(self, texto: str) -> None:
        self._cola.put(Aviso(texto))

    def progreso(self, evento: dict[str, Any]) -> None:
        self._cola.put(Progreso(evento))

    def preguntar(self, titulo: str, texto: str, *, es_login: bool = False) -> bool:
        """Espera la respuesta de la persona atendiendo la cancelación."""
        pregunta = Pregunta(titulo, texto, es_login)
        self._cola.put(pregunta)
        while not pregunta._lista.wait(0.2):
            if self.cancelar.is_set():
                raise TareaCancelada("Cancelado.")
        return bool(pregunta.respuesta)

    def pedir_login(self, mensaje: str) -> str:
        """Reemplazo de input() para el login manual: rechazarlo cancela la tarea."""
        texto = mensaje.replace("apretá Enter acá", "apretá Aceptar")
        if not self.preguntar("Iniciar sesión", texto, es_login=True):
            self.cancelar.set()
            raise TareaCancelada("Cancelado al iniciar sesión.")
        return ""


class Trabajador:
    """Ejecuta de a una tarea por vez en un hilo propio."""

    def __init__(self) -> None:
        self.cola: queue.Queue[Any] = queue.Queue()
        self._contexto: ContextoTarea | None = None

    @property
    def ocupado(self) -> bool:
        return self._contexto is not None

    def iniciar(self, funcion: Callable[[ContextoTarea], Any]) -> bool:
        """Arranca la tarea; False si ya hay otra. Se llama siempre desde el hilo de la interfaz."""
        if self.ocupado:
            return False
        contexto = self._contexto = ContextoTarea(self.cola)

        def correr() -> None:
            try:
                fin = Fin(resultado=funcion(contexto))
            except BaseException as exc:
                fin = Fin(error=exc)
            self.cola.put(fin)

        threading.Thread(target=correr, name="trabajador", daemon=True).start()
        return True

    def cancelar(self) -> None:
        if self._contexto is not None:
            self._contexto.cancelar.set()

    def mensajes(self) -> list[Any]:
        """Mensajes pendientes. Al entregar el Fin, el trabajador queda libre."""
        lista: list[Any] = []
        while True:
            try:
                mensaje = self.cola.get_nowait()
            except queue.Empty:
                return lista
            if isinstance(mensaje, Fin):
                self._contexto = None
            lista.append(mensaje)
