"""Coordinación entre PCs mediante una carpeta de red compartida, sin servidor.

Cada intento de revisar (semana, sucursal, caso) es un "turno" numerado con tres archivos,
que escribe únicamente la PC dueña del turno:

    <semana>/turnos/<sucursal>__<caso>.0001.lock     creación exclusiva: quién y desde cuándo
    <semana>/turnos/<sucursal>__<caso>.0001.latido   se reemplaza cada ~30 s; solo importa su fecha
    <semana>/turnos/<sucursal>__<caso>.0001.fin      cómo terminó (revisado con conteos, o liberado)

Nadie borra ni pisa archivos ajenos: si un turno terminó o venció, el siguiente se toma creando
el número que sigue. Como esa creación es exclusiva, dos PCs no pueden tomarlo a la vez, y la
dueña anterior descubre que perdió el turno al ver que existe uno posterior.

Nunca se reabre para escribir un archivo que ya existe: se crea uno nuevo y se reemplaza. Hay
carpetas de red que niegan "escribir atributos", y ahí Windows rechaza reabrir un archivo propio
aunque permita crear, renombrar y borrar.

Los vencimientos se miden con las fechas que pone el servidor de archivos, no con el reloj de
cada PC. Solo se guardan metadatos: nunca IDs ni datos de clientes. No importa tkinter.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from epe_tools.config import cargar_config, obtener_directorio_datos_local
from epe_tools.fuentes import escribir_csv_atomico
from epe_tools.reportes import CASOS_CANONICOS, limpiar_etiqueta, nombre_corto_sucursal

LIBRE = "libre"
EN_CURSO = "en_curso"
REVISADO = "revisado"
_LIBERADO = "liberado"
PC_DESCONOCIDA = "desconocida"

# Valores de la columna "decision" que produce epe_tools.comparativa
DECISIONES_RESUMEN = (
    "LISTO_CALCULAR_ALTURA",
    "CAMBIO_DISTRITO",
    "OMITIR_DESVINCULADO",
    "ERROR_COMERCIAL",
    "REVISAR_CONFLICTO_VINCULACION",
    "REVISAR_CONFLICTO_FICHA",
    "REVISAR_INCOMPLETO",
)
ARCHIVO_RESUMEN = "resumen_semanal.csv"
SEMANA_PRUEBA = "0000-W00"
PRUEBA = ("Sucursal Tecnica Prueba", "1")

_PATRON_ALIAS = re.compile(r"(?=.*[^\W\d_])[\w-]+(?: [\w-]+)*")
_PATRON_SEMANA = re.compile(r"\d{4}-W\d{2}")
_PATRON_DECISION = re.compile(r"[A-Z][A-Z_]*")
_PATRON_LOCK = re.compile(r"(?P<clave>.+__[\d.]+)\.(?P<turno>\d{4})\.lock")


class ErrorCoordinacion(RuntimeError):
    """La carpeta compartida no está configurada o no responde."""


class EnCursoEnOtraPC(ErrorCoordinacion):
    """Otra PC tiene tomado el caso."""

    def __init__(self, estado: EstadoCaso) -> None:
        super().__init__(f"En curso en '{estado.pc}' desde {estado.fecha_legible()}.")
        self.estado = estado


class YaRevisado(ErrorCoordinacion):
    """El caso ya se revisó esta semana: hace falta confirmación para repetirlo."""

    def __init__(self, estado: EstadoCaso) -> None:
        super().__init__(f"Ya lo revisó '{estado.pc}' el {estado.fecha_legible()}.")
        self.estado = estado


class BloqueoPerdido(ErrorCoordinacion):
    """El turno venció y otra PC lo tomó, o no se pudo mantener el latido."""


@dataclass(frozen=True)
class EstadoCaso:
    """Situación de una combinación (sucursal, caso) en una semana."""

    sucursal: str
    caso: str
    estado: str = LIBRE
    pc: str = ""
    fecha: str = ""
    conteos: dict[str, int] = field(default_factory=dict)

    def fecha_legible(self) -> str:
        try:
            return datetime.fromisoformat(self.fecha).strftime("%d/%m %H:%M")
        except ValueError:
            return "fecha desconocida"


def validar_alias(alias: str | None) -> str:
    """Valida el alias de la PC: corto, con alguna letra y distinto del usuario de Windows."""
    limpio = (alias or "").strip()
    if len(limpio) > 20 or not _PATRON_ALIAS.fullmatch(limpio):
        raise ValueError(
            "El alias debe tener hasta 20 caracteres (letras, números, espacios o guiones) "
            "y al menos una letra."
        )
    if limpio.casefold() == os.environ.get("USERNAME", "").strip().casefold():
        raise ValueError("El alias no puede ser el usuario de Windows. Usá algo como 'PC 3'.")
    return limpio


def clave_archivo(sucursal: str, caso: str) -> str:
    """Nombre de archivo estable para (sucursal, caso): 'Sucursal Tecnica Centro' -> 'centro__2.5'."""
    if caso not in CASOS_CANONICOS:
        raise ValueError(f"Caso no válido: '{caso}'. Válidos: {', '.join(CASOS_CANONICOS)}")
    slug = re.sub(r"[^a-z0-9]+", "_", nombre_corto_sucursal(sucursal)).strip("_")
    if not slug:
        raise ValueError("El nombre de la sucursal está vacío.")
    return f"{slug}__{caso}"


def validar_conteos(conteos: dict[str, int]) -> dict[str, int]:
    """Acepta solo {DECISION: cantidad}, para que nunca se cuele un ID en la carpeta compartida."""
    for decision, cantidad in conteos.items():
        valido = isinstance(cantidad, int) and not isinstance(cantidad, bool) and cantidad >= 0
        if not _PATRON_DECISION.fullmatch(str(decision)) or not valido:
            raise ValueError("Los conteos deben ser cantidades enteras por decisión.")
    return dict(conteos)


@contextmanager
def _operacion(nombre: str) -> Iterator[None]:
    """Anota en el OSError qué se estaba haciendo; vale la anotación más cercana a la falla."""
    try:
        yield
    except OSError as exc:
        if not hasattr(exc, "operacion"):
            exc.operacion = nombre  # type: ignore[attr-defined]
        raise


def _diagnostico(exc: OSError) -> str:
    """Operación y código de error, sin la ruta ni el nombre del servidor."""
    codigos = []
    if exc.errno is not None:
        codigos.append(f"{errno.errorcode.get(exc.errno, 'errno')} {exc.errno}")
    if getattr(exc, "winerror", None):
        codigos.append(f"Windows {exc.winerror}")
    operacion = getattr(exc, "operacion", "acceder a la carpeta")
    return f"falló al {operacion} ({', '.join(codigos) or 'sin código'}: {exc.strerror or type(exc).__name__})"


def _error_de_red(exc: OSError) -> ErrorCoordinacion:
    """Convierte un OSError en un mensaje con diagnóstico, sin exponer la ruta."""
    return ErrorCoordinacion(f"No se pudo usar la carpeta compartida: {_diagnostico(exc)}.")


def _iso(marca: float) -> str:
    return datetime.fromtimestamp(marca).astimezone().isoformat(timespec="seconds")


def _leer_json(ruta: Path) -> dict[str, Any]:
    """Lee un archivo de otra PC; si está vacío o dañado devuelve {} en lugar de fallar."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return datos if isinstance(datos, dict) else {}


def _alias_leido(datos: dict[str, Any]) -> str:
    alias = str(datos.get("pc", ""))
    return alias if len(alias) <= 20 and _PATRON_ALIAS.fullmatch(alias) else PC_DESCONOCIDA


class Coordinador:
    """Acceso de esta PC a la carpeta compartida."""

    def __init__(
        self,
        carpeta: str | Path,
        alias: str,
        *,
        latido_s: float = 30.0,
        vencimiento_s: float = 180.0,
    ) -> None:
        self.alias = validar_alias(alias)
        if not str(carpeta).strip():
            raise ErrorCoordinacion("Falta la carpeta compartida (clave coordinacion.carpeta).")
        if latido_s <= 0 or vencimiento_s <= 2 * latido_s:
            raise ErrorCoordinacion("El vencimiento debe ser mayor que dos latidos.")
        self.raiz = Path(carpeta)
        self.latido_s = latido_s
        self.vencimiento_s = vencimiento_s
        repo = Path(__file__).resolve().parents[1]
        try:
            # No se crea la raíz: si falta, casi seguro la ruta está mal o la red está caída
            with _operacion("ubicar la carpeta"):
                if not self.raiz.is_dir():
                    raise ErrorCoordinacion("La carpeta compartida no existe o no está accesible.")
                real = self.raiz.resolve()
        except OSError as exc:
            raise _error_de_red(exc) from None
        if real == repo or repo in real.parents:
            raise ErrorCoordinacion("La carpeta compartida no puede estar dentro del repositorio.")

    @classmethod
    def desde_config(cls, config: dict[str, Any]) -> Coordinador:
        """Crea el coordinador con la sección 'coordinacion' de config.local.json."""
        seccion = config.get("coordinacion", {})
        try:
            latido = float(str(seccion.get("latido_s") or 30))
            vencimiento = float(str(seccion.get("vencimiento_s") or 180))
        except ValueError:
            raise ErrorCoordinacion("latido_s y vencimiento_s deben ser números.") from None
        return cls(
            str(seccion.get("carpeta", "")).strip(),
            str(seccion.get("alias", "")),
            latido_s=latido,
            vencimiento_s=vencimiento,
        )

    # --- Archivos ---

    def _dir_turnos(self, semana: str) -> Path:
        if not _PATRON_SEMANA.fullmatch(semana):
            raise ValueError(f"Semana no válida: '{semana}' (formato 2026-W52).")
        return self.raiz / semana / "turnos"

    def _ahora_servidor(self) -> float:
        """Hora del servidor de archivos: la fecha que le pone a un archivo recién creado."""
        ruta = self.raiz / f"_reloj_{uuid.uuid4().hex}.tmp"
        try:
            with _operacion("leer la hora del servidor"):
                _crear_en_disco(ruta, b"reloj")
                return ruta.stat().st_mtime
        finally:
            _borrar_si_se_puede(ruta)

    @staticmethod
    def _ultimo_turno(directorio: Path, clave: str, conocido: int = 0) -> int:
        """Avanza desde el turno conocido: el listado de una carpeta de red puede estar demorado."""
        turno = conocido
        while (directorio / f"{clave}.{turno + 1:04d}.lock").exists():
            turno += 1
        return turno

    def _leer_estado(
        self, directorio: Path, clave: str, ultimo: int, ahora: float, sucursal: str, caso: str
    ) -> EstadoCaso:
        """El último turno manda si sigue vivo; si no, vale la revisión terminada más reciente."""
        for turno in range(ultimo, 0, -1):
            base = f"{clave}.{turno:04d}"
            lock, latido, fin = (directorio / f"{base}.{ext}" for ext in ("lock", "latido", "fin"))
            if fin.exists():
                with _operacion("leer un turno terminado"):
                    datos = _leer_json(fin)
                if datos.get("estado") != REVISADO:
                    continue
                crudos = datos.get("conteos")
                try:
                    conteos = validar_conteos(crudos if isinstance(crudos, dict) else {})
                except ValueError:
                    conteos = {}
                return EstadoCaso(
                    sucursal, caso, REVISADO, _alias_leido(datos), str(datos.get("fecha", "")), conteos
                )
            if turno == ultimo:
                with _operacion("leer un turno en curso"):
                    inicio = lock.stat().st_mtime
                    actividad = max(inicio, latido.stat().st_mtime if latido.exists() else 0.0)
                    if ahora - actividad <= self.vencimiento_s:
                        return EstadoCaso(sucursal, caso, EN_CURSO, _alias_leido(_leer_json(lock)), _iso(inicio))
        return EstadoCaso(sucursal, caso)

    # --- Consultas ---

    def estado(self, semana: str, sucursal: str, caso: str) -> EstadoCaso:
        """Estado actual de una combinación."""
        clave, directorio = clave_archivo(sucursal, caso), self._dir_turnos(semana)
        try:
            ultimo = self._ultimo_turno(directorio, clave)
            if not ultimo:
                return EstadoCaso(sucursal, caso)
            return self._leer_estado(directorio, clave, ultimo, self._ahora_servidor(), sucursal, caso)
        except OSError as exc:
            raise _error_de_red(exc) from None

    def estados(self, semana: str, sucursales: Sequence[str]) -> dict[tuple[str, str], EstadoCaso]:
        """Estado de la grilla sucursal x caso, con un solo listado de la carpeta."""
        directorio = self._dir_turnos(semana)
        try:
            ultimos: dict[str, int] = {}
            if directorio.is_dir():
                with _operacion("listar los turnos"):
                    nombres = os.listdir(directorio)
                for nombre in nombres:
                    partes = _PATRON_LOCK.fullmatch(nombre)
                    if partes:
                        clave = partes["clave"]
                        ultimos[clave] = max(ultimos.get(clave, 0), int(partes["turno"]))
            ahora = self._ahora_servidor() if ultimos else 0.0
            grilla: dict[tuple[str, str], EstadoCaso] = {}
            for sucursal in sucursales:
                for caso in CASOS_CANONICOS:
                    clave = clave_archivo(sucursal, caso)
                    grilla[sucursal, caso] = (
                        self._leer_estado(directorio, clave, ultimos[clave], ahora, sucursal, caso)
                        if clave in ultimos
                        else EstadoCaso(sucursal, caso)
                    )
            return grilla
        except OSError as exc:
            raise _error_de_red(exc) from None

    # --- Bloqueo ---

    def adquirir(self, semana: str, sucursal: str, caso: str, *, repetir: bool = False) -> Bloqueo:
        """Toma el turno o explica por qué no: EnCursoEnOtraPC, o YaRevisado si no se pidió repetir."""
        clave, directorio = clave_archivo(sucursal, caso), self._dir_turnos(semana)
        try:
            with _operacion("crear la carpeta de la semana"):
                directorio.mkdir(parents=True, exist_ok=True)
            ultimo = 0
            for _ in range(5):
                ultimo = self._ultimo_turno(directorio, clave, ultimo)
                ahora = self._ahora_servidor()
                if ultimo:
                    actual = self._leer_estado(directorio, clave, ultimo, ahora, sucursal, caso)
                    if actual.estado == EN_CURSO:
                        raise EnCursoEnOtraPC(actual)
                    if actual.estado == REVISADO and not repetir:
                        raise YaRevisado(actual)
                lock = directorio / f"{clave}.{ultimo + 1:04d}.lock"
                datos = {"pc": self.alias, "desde": _iso(ahora), **_ident(semana, sucursal, caso)}
                try:
                    with _operacion("tomar el turno"):
                        _crear_en_disco(lock, _a_json(datos))
                except FileExistsError:
                    continue  # otra PC ganó por un instante: se vuelve a leer quién es
                return Bloqueo(self, directorio, clave, ultimo + 1, semana, sucursal, caso)
        except OSError as exc:
            raise _error_de_red(exc) from None
        raise ErrorCoordinacion("Otra PC está tomando el mismo caso. Probá de nuevo.")

    # --- Resumen para los jefes ---

    def generar_resumen(self, semana: str, sucursales: Sequence[str]) -> Path:
        """Escribe el agregado semanal (sin IDs) en la subcarpeta propia de esta PC."""
        columnas = ["semana", "sucursal", "caso", "estado", "pc", "fecha", "total", *DECISIONES_RESUMEN, "OTRAS"]
        filas = []
        for est in self.estados(semana, sucursales).values():
            total = sum(est.conteos.values())
            conocidas = {d: est.conteos.get(d, 0) for d in DECISIONES_RESUMEN}
            fila: dict[str, Any] = {**_ident(semana, est.sucursal, est.caso), "estado": est.estado}
            if est.estado != LIBRE:
                fila |= {"pc": est.pc, "fecha": est.fecha}
            if est.estado == REVISADO:
                fila |= {**conocidas, "total": total, "OTRAS": total - sum(conocidas.values())}
            filas.append(fila)
        destino = self.raiz / semana / "resumen" / self.alias / ARCHIVO_RESUMEN
        try:
            with _operacion("escribir el resumen"):
                return escribir_csv_atomico(destino, columnas, filas)
        except OSError as exc:
            raise ErrorCoordinacion(
                "No se pudo escribir el resumen semanal (¿está abierto en Excel?): "
                f"{_diagnostico(exc)}."
            ) from None


def _ident(semana: str, sucursal: str, caso: str) -> dict[str, str]:
    return {"semana": semana, "sucursal": limpiar_etiqueta(sucursal), "caso": caso}


def _a_json(datos: dict[str, Any]) -> bytes:
    return json.dumps(datos, ensure_ascii=False, indent=1).encode("utf-8")


def _crear_en_disco(ruta: Path, contenido: bytes) -> None:
    """Crea un archivo nuevo (falla si ya existe) y fuerza el envío al servidor."""
    descriptor = os.open(ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0))
    with os.fdopen(descriptor, "wb") as archivo:
        archivo.write(contenido)
        archivo.flush()
        os.fsync(archivo.fileno())


def _borrar_si_se_puede(ruta: Path) -> None:
    try:
        ruta.unlink(missing_ok=True)
    except OSError:
        pass


def _publicar(ruta: Path, contenido: bytes, *, esperas: Sequence[float] = (0.05, 0.2, 0.5)) -> None:
    """Crea o actualiza un archivo propio con un temporal y os.replace, sin reabrir el existente.

    Reintenta un instante porque otra PC o el antivirus pueden estar leyéndolo justo ahora.
    """
    temporal = ruta.with_name(f"{ruta.name}.{uuid.uuid4().hex}.tmp")
    try:
        _crear_en_disco(temporal, contenido)
        for espera in (*esperas, None):
            try:
                os.replace(temporal, ruta)
                return
            except PermissionError:
                if espera is None:
                    raise
                time.sleep(espera)
    finally:
        _borrar_si_se_puede(temporal)


class Bloqueo:
    """Turno tomado por esta PC. Como 'with', mantiene el latido y se libera solo al salir."""

    def __init__(
        self, coordinador: Coordinador, directorio: Path, clave: str, turno: int, semana: str, sucursal: str, caso: str
    ) -> None:
        self._coordinador = coordinador
        self._base = directorio / f"{clave}.{turno:04d}"
        self._siguiente = directorio / f"{clave}.{turno + 1:04d}.lock"
        self._ident = _ident(semana, sucursal, caso)
        self._detener = threading.Event()
        self._hilo: threading.Thread | None = None
        self._ultimo_ok = time.monotonic()
        self.turno = turno
        self.perdido = False
        self.terminado = False
        self.on_perdido: Callable[[], None] | None = None

    def _archivo(self, extension: str) -> Path:
        return self._base.with_name(f"{self._base.name}.{extension}")

    def _verificar_vigente(self) -> None:
        if self.perdido or self._siguiente.exists():
            self.perdido = True
            raise BloqueoPerdido("Se perdió el turno: venció sin latido y pudo tomarlo otra PC.")

    def latir(self) -> None:
        """Renueva el turno. Lanza BloqueoPerdido si otra PC ya tomó el siguiente."""
        try:
            self._verificar_vigente()
            with _operacion("renovar el latido"):
                _publicar(self._archivo("latido"), b"latido")
        except OSError as exc:
            raise _error_de_red(exc) from None
        self._ultimo_ok = time.monotonic()

    def _bucle_latido(self) -> None:
        intervalo = self._coordinador.latido_s
        espera = intervalo
        while not self._detener.wait(espera):
            try:
                self.latir()
                espera = intervalo
            except BloqueoPerdido:
                break
            except ErrorCoordinacion:
                # Corte de red: se insiste más seguido hasta que el turno vencería para las demás
                if time.monotonic() - self._ultimo_ok > self._coordinador.vencimiento_s:
                    self.perdido = True
                    break
                espera = intervalo / 3
        if self.perdido and self.on_perdido is not None:
            self.on_perdido()

    def iniciar_latido(self, on_perdido: Callable[[], None] | None = None) -> None:
        """Late en un hilo propio. on_perdido se llama desde ese hilo (p. ej. para cancelar)."""
        if self._hilo is None:
            self.on_perdido = on_perdido
            self._hilo = threading.Thread(target=self._bucle_latido, name="latido", daemon=True)
            self._hilo.start()

    def detener_latido(self) -> None:
        self._detener.set()
        if self._hilo is not None and self._hilo is not threading.current_thread():
            self._hilo.join(timeout=10)

    def _finalizar(self, datos: dict[str, Any], esperas: Sequence[float], *, exigir_vigente: bool) -> None:
        """Publica el cierre del turno; reintenta para no perder una revisión larga por un corte breve."""
        for espera in (*esperas, None):
            try:
                if exigir_vigente:
                    self._verificar_vigente()
                contenido = {
                    "pc": self._coordinador.alias,
                    "fecha": _iso(self._coordinador._ahora_servidor()),
                    **self._ident,
                    **datos,
                }
                with _operacion("cerrar el turno"):
                    _publicar(self._archivo("fin"), _a_json(contenido))
                self.terminado = True
                break
            except OSError as exc:
                if espera is None:
                    raise _error_de_red(exc) from None
                time.sleep(espera)
        self.detener_latido()

    def completar(self, conteos: dict[str, int], *, esperas: Sequence[float] = (1.0, 3.0, 8.0)) -> None:
        """Marca el caso como revisado, guardando solo cantidades por decisión."""
        if self.terminado:
            raise ErrorCoordinacion("El turno ya estaba terminado.")
        self._finalizar({"estado": REVISADO, "conteos": validar_conteos(conteos)}, esperas, exigir_vigente=True)

    def liberar(self) -> None:
        """Deja el caso libre (cancelación o error), aunque el turno ya se haya dado por perdido.

        Solo cierra el archivo propio, así que no afecta a otra PC que haya tomado el turno
        siguiente. Si la red sigue caída, vence solo.
        """
        if not self.terminado:
            self._finalizar({"estado": _LIBERADO}, (0.5, 1.5), exigir_vigente=False)

    def __enter__(self) -> Bloqueo:
        self.iniciar_latido()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.detener_latido()
        try:
            self.liberar()
        except ErrorCoordinacion:
            pass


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


def limpiar_prueba(coordinador: Coordinador) -> bool:
    """Borra lo que crea la prueba manual, incluidos restos de una prueba cortada en otra PC.

    Es la única operación que borra archivos ajenos, y solo dentro de la semana ficticia: nunca
    toca una semana real. Devuelve False si otra PC está usando la prueba o quedó algo sin borrar.
    """
    base = coordinador.raiz / SEMANA_PRUEBA
    sucursal, caso = PRUEBA
    clave = clave_archivo(sucursal, caso)
    if coordinador.estado(SEMANA_PRUEBA, sucursal, caso).estado == EN_CURSO:
        return False
    # Los .lock van primero para no dejar a la vista turnos a medio borrar
    archivos = [
        *sorted(base.glob(f"turnos/{clave}.*.lock")),
        *base.glob(f"turnos/{clave}.*.latido*"),
        *base.glob(f"turnos/{clave}.*.fin*"),
        *base.glob(f"resumen/*/{ARCHIVO_RESUMEN}"),
    ]
    for ruta in (*archivos, *base.glob("resumen/*"), base / "resumen", base / "turnos", base):
        try:
            ruta.unlink() if ruta in archivos else ruta.rmdir()
        except OSError:
            continue  # ya no estaba, o la carpeta tiene algo que no es de la prueba
    return not base.exists()


def main(argv: list[str] | None = None) -> int:
    """Prueba manual entre dos PCs: toma un turno ficticio, lo mantiene y limpia lo que creó."""
    parser = argparse.ArgumentParser(description="Prueba la carpeta compartida con un turno ficticio.")
    parser.add_argument("--alias", help="Alias de esta PC (si no está en config.local.json).")
    parser.add_argument("--segundos", type=float, default=60.0, help="Cuánto mantener el turno.")
    parser.add_argument("--limpiar", action="store_true", help="Solo borra restos de una prueba cortada.")
    parser.add_argument("--config", default=None, help="Ruta alternativa al JSON de configuración local.")
    args = parser.parse_args(argv)

    def limpiar(coordinador: Coordinador) -> bool:
        limpio = limpiar_prueba(coordinador)
        print(
            "Archivos de prueba borrados."
            if limpio
            else "Quedaron archivos de prueba: otra PC los está usando o el turno cortado todavía no "
            "venció. Cuando termine, corré: py -m epe_tools.coordinacion --limpiar"
        )
        return limpio

    try:
        config = cargar_config(args.config)
        if args.alias:
            config["coordinacion"]["alias"] = args.alias
        coordinador = Coordinador.desde_config(config)
        if args.limpiar:
            return 0 if limpiar(coordinador) else 1
        desfase = coordinador._ahora_servidor() - time.time()
        print(f"Carpeta accesible. Diferencia de reloj con el servidor: {desfase:+.0f}s")
        try:
            with coordinador.adquirir(SEMANA_PRUEBA, *PRUEBA, repetir=True) as bloqueo:
                print(f"Turno {bloqueo.turno} tomado por '{coordinador.alias}' durante {args.segundos:.0f}s.")
                print("Corré ahora el mismo comando en otra PC: debe decir que está en curso acá.")
                limite = time.monotonic() + args.segundos
                while time.monotonic() < limite and not bloqueo.perdido:
                    time.sleep(0.5)
                bloqueo.completar({DECISIONES_RESUMEN[0]: 1})
            coordinador.generar_resumen(SEMANA_PRUEBA, [PRUEBA[0]])
            print("OK: turno cerrado como revisado y resumen generado, todo en una semana ficticia.")
        except EnCursoEnOtraPC as exc:
            print(f"BLOQUEADO (es lo esperado en la segunda PC): {exc}")
            return 2
        except KeyboardInterrupt:
            print("\nInterrumpido: el turno de prueba quedó liberado.")
            limpiar(coordinador)
            return 130
        except ErrorCoordinacion:
            limpiar(coordinador)
            raise
        return 0 if limpiar(coordinador) else 1
    except (ErrorCoordinacion, ValueError, OSError) as exc:
        print(f"Error: {_error_de_red(exc) if isinstance(exc, OSError) else exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
