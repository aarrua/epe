"""Motor de revisión: reporte descargado -> Normalizer -> SiteGIS -> comparativa, caso por caso.

Reutiliza los módulos existentes y coordina con las demás PCs tomando un turno por caso, que se
suelta apenas ese caso termina. No importa tkinter: la interfaz pasa funciones de progreso, de
aviso y de confirmación, y un threading.Event para cancelar.
"""

from __future__ import annotations

import argparse
import re
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from epe_tools.comparativa import (
    cargar_csv_por_id,
    construir_comparativa,
    escribir_comparativa_csv,
    resumir_decisiones,
)
from epe_tools.config import cargar_config, obtener_directorio_datos_local
from epe_tools.consola import CancelacionConCtrlC
from epe_tools.coordinacion import (
    EN_CURSO,
    REVISADO,
    Bloqueo,
    BloqueoPerdido,
    Coordinador,
    EnCursoEnOtraPC,
    ErrorCoordinacion,
    EstadoCaso,
    InstanciaUnica,
    YaRevisado,
)
from epe_tools.estado_cliente import OpcionesEstadoCliente, formatear_tiempo, procesar_clientes
from epe_tools.fuentes import DestinoCsvLocal, construir_columnas_salida, es_fila_reintentable
from epe_tools.navegador import abrir_sesion_chrome
from epe_tools.reportes import (
    CASO_TODOS,
    CASOS_CANONICOS,
    REPORTES_DIRNAME,
    ErrorReporte,
    NavegadorCerrado,
    ReporteCasos,
    leer_reporte,
    resolver_sucursal,
    ruta_reporte,
    sanear_mensaje,
    semana_iso,
)
from epe_tools.sitegis import COLUMNAS_MAPA, OpcionesSiteGis, es_fila_sitegis_reintentable, procesar_sitegis

REVISIONES_DIRNAME = "revisiones"
FASE_NORMALIZER = "Normalizer"
FASE_SITEGIS = "SiteGIS"
FASES = (FASE_NORMALIZER, FASE_SITEGIS)

# Cómo terminó cada caso pedido
HECHO = "revisado"
SALTEADO_EN_CURSO = "salteado_en_curso"
SALTEADO_REVISADO = "salteado_revisado"
SIN_CLIENTES = "sin_clientes"
FALLO = "fallo"
MENSAJE_CANCELADO = "Cancelado. Lo ya consultado quedó guardado."
CANCELADO = "cancelado"


class ErrorRevision(RuntimeError):
    """No se puede revisar o un caso no terminó bien."""


class RevisionCancelada(RuntimeError):
    """El usuario pidió cancelar."""


@dataclass
class OpcionesRevision:
    """Parámetros de la revisión."""

    tamano_lote: int = 50
    pausa: float = 0.1
    max_errores: int = 5
    login_manual: bool = False
    ignorar_ssl: bool = False
    ruta_perfil: Path | None = None
    dir_reportes: str | Path | None = None
    dir_revisiones: str | Path | None = None


@dataclass(frozen=True)
class ResultadoCaso:
    """Resultado de un caso. 'pc' y 'fecha' son de la otra PC cuando se salteó."""

    caso: str
    resultado: str
    conteos: dict[str, int] = field(default_factory=dict)
    otro: EstadoCaso | None = None
    detalle: str = ""

    def describir(self) -> str:
        """Texto para mostrar al final, sin datos de clientes."""
        prefijo = f"Caso {self.caso}: "
        if self.resultado == HECHO:
            texto = f"revisado, {sum(self.conteos.values())} clientes"
        elif self.resultado == SALTEADO_EN_CURSO and self.otro:
            texto = f"salteado, lo tiene '{self.otro.pc}' desde {self.otro.fecha_legible()}"
        elif self.resultado == SALTEADO_REVISADO and self.otro:
            texto = f"salteado, ya lo revisó '{self.otro.pc}' el {self.otro.fecha_legible()}"
        elif self.resultado == SIN_CLIENTES:
            texto = "sin clientes en el reporte"
        elif self.resultado == CANCELADO:
            texto = "no se terminó (cancelado)"
        else:
            texto = "falló"
        return prefijo + texto + (f". {self.detalle}" if self.detalle else "")


@dataclass
class ResumenRevision:
    """Resultado completo de un pedido de revisión."""

    semana: str
    sucursal: str
    casos: list[ResultadoCaso] = field(default_factory=list)

    @property
    def cancelado(self) -> bool:
        return any(c.resultado == CANCELADO for c in self.casos)

    @property
    def salteados(self) -> list[ResultadoCaso]:
        return [c for c in self.casos if c.resultado in (SALTEADO_EN_CURSO, SALTEADO_REVISADO)]

    @property
    def conteos(self) -> dict[str, int]:
        """Suma por decisión de los casos revisados (un cliente cuenta una vez por caso)."""
        total: dict[str, int] = {}
        for caso in self.casos:
            for decision, cantidad in caso.conteos.items():
                total[decision] = total.get(decision, 0) + cantidad
        return total


def sucursales_descargadas(semana: str, dir_reportes: str | Path | None = None) -> list[str]:
    """Sucursales con reporte local en esa semana."""
    base = Path(dir_reportes) if dir_reportes is not None else obtener_directorio_datos_local() / REPORTES_DIRNAME
    return sorted(ruta.stem for ruta in (base / semana).glob("*.csv"))


def carpeta_revision(semana: str, sucursal: str, caso: str, base: str | Path | None = None) -> Path:
    """Carpeta local con los tres CSV de un caso (contienen IDs: nunca van a la carpeta compartida)."""
    raiz = Path(base) if base is not None else obtener_directorio_datos_local() / REVISIONES_DIRNAME
    ruta = ruta_reporte(sucursal, semana, raiz)
    return ruta.parent / ruta.stem / f"caso_{caso}"


class _Corte:
    """Señal de corte para los módulos: canceló el usuario, se perdió el turno o se cerró Chrome."""

    def __init__(
        self, cancel_event: Any | None, bloqueo: Bloqueo, navegador_cerrado: Callable[[], bool]
    ) -> None:
        self._cancel_event = cancel_event
        self._bloqueo = bloqueo
        self.navegador_cerrado = navegador_cerrado

    def cancelado(self) -> bool:
        return self._cancel_event is not None and self._cancel_event.is_set()

    def is_set(self) -> bool:
        return self.cancelado() or self._bloqueo.perdido or self.navegador_cerrado()


class _Avance:
    """Hechos, total y tiempo restante de todo el pedido, midiendo la velocidad de cada fase."""

    def __init__(self, clientes: dict[str, int], on_progress: Callable[[dict[str, Any]], None] | None) -> None:
        self._pendientes = {(caso, fase): n for caso, n in clientes.items() for fase in FASES}
        self._on_progress = on_progress
        self._hechos = 0
        self._medidos = dict.fromkeys(FASES, 0)
        self._segundos = dict.fromkeys(FASES, 0.0)

    def descartar(self, caso: str) -> None:
        """Quita del total lo que falte de un caso salteado, fallido o cancelado."""
        for fase in FASES:
            self._pendientes.pop((caso, fase), None)

    def ya_estaban(self, caso: str, fase: str, cantidad: int) -> None:
        """Clientes ya resueltos en una corrida anterior interrumpida."""
        self._sumar(caso, fase, cantidad)

    def _sumar(self, caso: str, fase: str, cantidad: int) -> None:
        # En la segunda pasada los clientes ya se contaron: nunca baja de cero
        efectivos = min(cantidad, self._pendientes.get((caso, fase), 0))
        if efectivos:
            self._pendientes[caso, fase] -= efectivos
            self._hechos += efectivos

    def _restante_s(self) -> float | None:
        total = 0.0
        for fase in FASES:
            faltan = sum(n for (_, f), n in self._pendientes.items() if f == fase)
            if faltan and not self._medidos[fase]:
                return None  # todavía no se sabe cuánto tarda esta fase
            if faltan:
                total += faltan * self._segundos[fase] / self._medidos[fase]
        return total

    def seguir(self, caso: str, fase: str) -> Callable[[dict[str, Any]], None]:
        """Adaptador del progreso de un módulo; descarta el ID del cliente."""
        previo = 0.0

        def recibir(evento: dict[str, Any]) -> None:
            nonlocal previo
            transcurrido = float(evento["transcurrido"])
            self._segundos[fase] += max(0.0, transcurrido - previo)
            previo = transcurrido
            self._medidos[fase] += 1
            self._sumar(caso, fase, 1)
            if self._on_progress is not None:
                self._on_progress(
                    {
                        "caso": caso,
                        "fase": fase,
                        "hechos_fase": evento["indice"],
                        "total_fase": evento["total"],
                        "hechos": self._hechos,
                        "total": self._hechos + sum(self._pendientes.values()),
                        "restante_s": self._restante_s(),
                    }
                )

        return recibir


class _Revisor:
    """Procesa casos con una sola sesión de Chrome. Debe usarse en un único hilo."""

    def __init__(
        self,
        config: dict[str, Any],
        opciones: OpcionesRevision,
        avance: _Avance,
        pila: ExitStack,
        *,
        input_fn: Callable[[str], str],
        notificar_fn: Callable[[str], None],
        normalizer_fn: Callable[..., Any],
        sitegis_fn: Callable[..., Any],
        abrir_navegador: Callable[..., Any],
    ) -> None:
        self.config = config
        self.opciones = opciones
        self.avance = avance
        self.pila = pila
        self.input_fn = input_fn
        self.notificar_fn = notificar_fn
        self.normalizer_fn = normalizer_fn
        self.sitegis_fn = sitegis_fn
        self.abrir_navegador = abrir_navegador
        self._contexto: Any | None = None

    def navegador_cerrado(self) -> bool:
        return self._contexto is not None and not self._contexto.pages

    @contextmanager
    def _pestania(self) -> Iterator[Any]:
        """Pestaña nueva por fase; Chrome se abre recién cuando hay un turno tomado."""
        if self._contexto is None:
            self._contexto, _ = self.pila.enter_context(
                self.abrir_navegador(
                    ruta_perfil=self.opciones.ruta_perfil, ignore_https_errors=self.opciones.ignorar_ssl
                )
            )
        pagina = self._contexto.new_page()
        try:
            yield pagina
        finally:
            if not pagina.is_closed():
                pagina.close()

    @contextmanager
    def _contexto_y_pestania(self) -> Iterator[tuple[Any, Any]]:
        with self._pestania() as pagina:
            yield self._contexto, pagina

    def _fase(
        self,
        fase: str,
        caso: str,
        ids: Sequence[str],
        ruta: Path,
        columnas: Sequence[str],
        es_reintentable: Callable[[dict[str, str]], bool],
        ejecutar: Callable[..., Any],
        corte: _Corte,
        *,
        desde_cero: bool,
    ) -> tuple[dict[str, dict[str, str]], int]:
        """Corre una fase con reanudación y una segunda pasada para lo que no se pudo leer."""
        por_id: dict[str, dict[str, str]] = {}
        sin_leer: list[str] = []
        for pasada in (1, 2):
            destino = DestinoCsvLocal(
                ruta, columnas, sobrescribir=desde_cero and pasada == 1, es_reintentable=es_reintentable
            )
            try:
                listos = destino.cargar_procesados()
                pendientes = [cid for cid in ids if cid not in listos]
                if pasada == 1:
                    self.avance.ya_estaban(caso, fase, len(ids) - len(pendientes))
                if pendientes:
                    self.notificar_fn(
                        f"Caso {caso} - {fase}: {len(pendientes)} clientes"
                        + (" (segunda pasada)" if pasada == 2 else "")
                    )
                    resumen = ejecutar(
                        pendientes,
                        self.config,
                        on_progress=self.avance.seguir(caso, fase),
                        on_result=destino.escribir_fila,
                        cancel_event=corte,
                        input_fn=self.input_fn,
                        notificar_fn=self.notificar_fn,
                    )
                    if corte.cancelado():
                        raise RevisionCancelada("Revisión cancelada por el usuario.")
                    if corte.navegador_cerrado():
                        raise NavegadorCerrado("Se cerró Chrome.")
                    if corte.is_set():
                        raise BloqueoPerdido("Se perdió el turno durante la revisión.")
                    if resumen.detenido_por_errores:
                        raise ErrorRevision(
                            f"{fase} frenó tras {self.opciones.max_errores} errores seguidos. "
                            "Lo ya consultado quedó guardado para retomarlo."
                        )
            finally:
                destino.cerrar()
            por_id = cargar_csv_por_id(ruta)
            sin_leer = [cid for cid in ids if cid not in por_id or es_fila_reintentable(por_id[cid])]
            if not sin_leer:
                break
        if len(sin_leer) == len(ids):
            # Con pocos lotes el freno por errores seguidos no llega a actuar
            raise ErrorRevision(f"{fase} no pudo leer ningún cliente.")
        return por_id, len(sin_leer)

    def revisar_caso(self, caso: str, ids: Sequence[str], carpeta: Path, corte: _Corte, *, desde_cero: bool) -> tuple[dict[str, int], int]:
        """Ejecuta las dos fases y la comparativa. Devuelve (conteos por decisión, sin leer)."""
        opts = self.opciones
        comunes = {
            "pausa": opts.pausa,
            "max_errores": opts.max_errores,
            "login_manual": opts.login_manual,
            "ignorar_ssl": opts.ignorar_ssl,
        }

        def normalizer(clientes: Sequence[str], config: dict[str, Any], **kwargs: Any) -> Any:
            opciones = OpcionesEstadoCliente(modo="api", tamano_lote=opts.tamano_lote, caso=caso, **comunes)
            return self.normalizer_fn(
                clientes, config, opciones, page_factory=self._contexto_y_pestania, **kwargs
            )

        def sitegis(clientes: Sequence[str], config: dict[str, Any], **kwargs: Any) -> Any:
            return self.sitegis_fn(
                clientes, config, OpcionesSiteGis(**comunes), page_factory=self._pestania, **kwargs
            )

        norm, sin_norm = self._fase(
            FASE_NORMALIZER, caso, ids, carpeta / "resultados.csv", construir_columnas_salida(caso),
            es_fila_reintentable, normalizer, corte, desde_cero=desde_cero,
        )
        mapa, sin_mapa = self._fase(
            FASE_SITEGIS, caso, ids, carpeta / "resultados_mapa.csv", COLUMNAS_MAPA,
            es_fila_sitegis_reintentable, sitegis, corte, desde_cero=desde_cero,
        )
        filas = construir_comparativa(ids, norm, mapa, caso=caso)
        escribir_comparativa_csv(carpeta / "resultados_comparativa.csv", filas)
        return resumir_decisiones(filas), max(sin_norm, sin_mapa)


def _filtro_de_avisos(ids: set[str], notificar_fn: Callable[[str], None]) -> Callable[[str], None]:
    """Los módulos incluyen el ID en algunos avisos: se quita antes de llegar al registro."""

    def limpiar(texto: str) -> str:
        limpio = re.sub(r"(cookies de )\S+", r"\1<sitio>", sanear_mensaje(texto))
        return re.sub(r"\d+(?:-\d+)?", lambda m: "<id>" if m[0] in ids or len(m[0]) >= 6 else m[0], limpio)

    return lambda texto: notificar_fn(limpiar(texto))


def cargar_reporte_local(semana: str, sucursal: str, opciones: OpcionesRevision) -> ReporteCasos:
    """Lee el reporte ya descargado o explica que falta descargarlo."""
    ruta = ruta_reporte(sucursal, semana, opciones.dir_reportes)
    if not ruta.exists():
        raise ErrorRevision(f"No está descargado el reporte de '{sucursal}' de la semana {semana}.")
    return leer_reporte(ruta)


def revisar(
    config: dict[str, Any],
    coordinador: Coordinador,
    semana: str,
    sucursal: str,
    caso: str = CASO_TODOS,
    opciones: OpcionesRevision | None = None,
    *,
    confirmar_repetir_fn: Callable[[list[EstadoCaso]], bool],
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_caso: Callable[[ResultadoCaso], None] | None = None,
    cancel_event: Any | None = None,
    input_fn: Callable[[str], str] = input,
    notificar_fn: Callable[[str], None] = print,
    normalizer_fn: Callable[..., Any] = procesar_clientes,
    sitegis_fn: Callable[..., Any] = procesar_sitegis,
    abrir_navegador: Callable[..., Any] = abrir_sesion_chrome,
) -> ResumenRevision:
    """Revisa un caso, o todos de a uno, tomando y soltando un turno por caso.

    Si hay casos ya revisados esta semana llama una sola vez a confirmar_repetir_fn con la lista
    completa. Si responde que no, esos se saltean y se sigue con los demás.
    """
    opts = opciones or OpcionesRevision()
    if caso != CASO_TODOS and caso not in CASOS_CANONICOS:
        raise ErrorRevision(f"Caso no válido: '{caso}'.")
    for servicio in ("normalizer", "sitegis"):
        if not str(config.get(servicio, {}).get("url", "")).strip():
            raise ErrorRevision(
                f"Falta la URL de {servicio}. Cargala en la app (Configurar > Accesos) "
                "o con: py verificar_mapa.py --reconfigurar"
            )

    reporte = cargar_reporte_local(semana, sucursal, opts)
    for aviso in reporte.advertencias(sucursal):
        notificar_fn(f"Aviso del reporte: {aviso}")
    pedidos = CASOS_CANONICOS if caso == CASO_TODOS else (caso,)
    clientes = {c: ids for c in pedidos if (ids := reporte.ids(c))}
    avisar = _filtro_de_avisos({cid for ids in clientes.values() for cid in ids}, notificar_fn)

    previos = {c: e for c in clientes if (e := coordinador.estado(semana, sucursal, c)).estado == REVISADO}
    repetir = bool(previos) and confirmar_repetir_fn(list(previos.values()))

    resumen = ResumenRevision(semana, sucursal)
    avance = _Avance({c: len(ids) for c, ids in clientes.items()}, on_progress)

    def anotar(resultado: ResultadoCaso) -> None:
        if resultado.resultado != HECHO:
            avance.descartar(resultado.caso)
        resumen.casos.append(resultado)
        avisar(resultado.describir())
        if on_caso is not None:
            on_caso(resultado)

    def cancelado() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    def revisar_uno(actual: str, revisor: _Revisor) -> ResultadoCaso:
        confirmado = False
        if actual in previos:
            if not repetir:
                return ResultadoCaso(actual, SALTEADO_REVISADO, otro=previos[actual])
            # La confirmación vale para la revisión que se mostró, no para una hecha después
            vigente = coordinador.estado(semana, sucursal, actual)
            if vigente.estado != EN_CURSO and vigente != previos[actual]:
                return ResultadoCaso(actual, SALTEADO_REVISADO, otro=vigente)
            confirmado = True
        try:
            bloqueo = coordinador.adquirir(semana, sucursal, actual, repetir=confirmado)
        except EnCursoEnOtraPC as exc:
            return ResultadoCaso(actual, SALTEADO_EN_CURSO, otro=exc.estado)
        except YaRevisado as exc:
            return ResultadoCaso(actual, SALTEADO_REVISADO, otro=exc.estado)
        with bloqueo:
            carpeta = carpeta_revision(semana, sucursal, actual, opts.dir_revisiones)
            conteos, sin_leer = revisor.revisar_caso(
                actual, clientes[actual], carpeta, _Corte(cancel_event, bloqueo, revisor.navegador_cerrado), desde_cero=confirmado
            )
            bloqueo.completar(conteos)
        detalle = f"{sin_leer} no se pudieron leer y quedaron como REVISAR_INCOMPLETO" if sin_leer else ""
        return ResultadoCaso(actual, HECHO, conteos, detalle=detalle)

    chrome_cerrado = False
    with ExitStack() as pila:
        revisor = _Revisor(
            config, opts, avance, pila,
            input_fn=input_fn, notificar_fn=avisar,
            normalizer_fn=normalizer_fn, sitegis_fn=sitegis_fn, abrir_navegador=abrir_navegador,
        )
        for actual in pedidos:
            if actual not in clientes:
                anotar(ResultadoCaso(actual, SIN_CLIENTES))
                continue
            if chrome_cerrado or cancelado():
                anotar(ResultadoCaso(actual, CANCELADO))
                continue
            try:
                anotar(revisar_uno(actual, revisor))
            except RevisionCancelada:
                anotar(ResultadoCaso(actual, CANCELADO))
            except Exception as exc:
                chrome_cerrado = revisor.navegador_cerrado()
                if chrome_cerrado:
                    anotar(ResultadoCaso(actual, CANCELADO, detalle="Se cerró Chrome"))
                elif cancelado():
                    anotar(ResultadoCaso(actual, CANCELADO))
                else:
                    anotar(ResultadoCaso(actual, FALLO, detalle=sanear_mensaje(exc)))

    if any(c.resultado == HECHO for c in resumen.casos):
        try:
            coordinador.generar_resumen(semana, sucursales_descargadas(semana, opts.dir_reportes))
        except ErrorCoordinacion as exc:
            avisar(str(exc))
    return resumen


def main(argv: list[str] | None = None) -> int:
    """Prueba por consola del motor que usa la app de escritorio."""
    parser = argparse.ArgumentParser(description="Revisa una sucursal con el reporte ya descargado.")
    parser.add_argument("--sucursal", required=True, help="Nombre completo o corto (ej: Centro).")
    parser.add_argument("--caso", default=CASO_TODOS, choices=(*CASOS_CANONICOS, CASO_TODOS))
    parser.add_argument("--conteos", action="store_true", help="Solo muestra clientes por caso y estado.")
    parser.add_argument("--login-manual", action="store_true")
    parser.add_argument("--ignorar-ssl", action="store_true")
    parser.add_argument("--config", default=None, help="Ruta alternativa al JSON de configuración local.")
    args = parser.parse_args(argv)
    opciones = OpcionesRevision(login_manual=args.login_manual, ignorar_ssl=args.ignorar_ssl)

    def confirmar(previos: list[EstadoCaso]) -> bool:
        print("\nYa revisados esta semana:")
        for previo in previos:
            print(f"  - Caso {previo.caso}: '{previo.pc}' el {previo.fecha_legible()}")
        return ctrl_c.input("¿Repetir todos esos casos? [s/N]: ").strip().lower() in ("s", "si", "sí")

    def progreso(evento: dict[str, Any]) -> None:
        restante = evento["restante_s"]
        eta = "calculando" if restante is None else formatear_tiempo(restante)
        print(
            f"\r[{evento['hechos']}/{evento['total']}] caso {evento['caso']} {evento['fase']} "
            f"{evento['hechos_fase']}/{evento['total_fase']} | restante {eta}        ",
            end="",
            flush=True,
        )

    ctrl_c = CancelacionConCtrlC()
    instancia = InstanciaUnica()
    try:
        config = cargar_config(args.config)
        coordinador = Coordinador.desde_config(config)
        semana = semana_iso()
        disponibles = sucursales_descargadas(semana)
        if not disponibles:
            raise ErrorRevision(f"No hay reportes descargados de la semana {semana}.")
        sucursal = resolver_sucursal(args.sucursal, disponibles)
        if args.conteos:
            reporte = cargar_reporte_local(semana, sucursal, opciones)
            for caso in CASOS_CANONICOS:
                estado = coordinador.estado(semana, sucursal, caso).estado
                print(f"Caso {caso}: {len(reporte.ids(caso))} clientes - {estado}")
            return 0
        if not instancia.adquirir():
            raise ErrorRevision("Ya hay otra revisión o la app abierta en esta PC.")
        with ctrl_c:
            resumen = revisar(
                config, coordinador, semana, sucursal, args.caso, opciones,
                confirmar_repetir_fn=confirmar,
                on_progress=progreso,
                cancel_event=ctrl_c.evento,
                input_fn=ctrl_c.input,
                notificar_fn=lambda texto: print(f"\n{texto}", end=""),
            )
    except KeyboardInterrupt:
        print(f"\n{MENSAJE_CANCELADO}")
        return 130
    except (ErrorRevision, ErrorReporte, ErrorCoordinacion, ValueError, OSError) as exc:
        print(f"Error: {sanear_mensaje(exc)}")
        return 1
    finally:
        instancia.liberar()

    print(f"\n\n{resumen.sucursal} - semana {resumen.semana}")
    for resultado in resumen.casos:
        print(f"  {resultado.describir()}")
    for decision, cantidad in sorted(resumen.conteos.items(), key=lambda par: -par[1]):
        print(f"    {decision}: {cantidad}")
    if resumen.salteados:
        print("Salteados: " + ", ".join(f"{r.caso} ('{r.otro.pc}')" for r in resumen.salteados if r.otro))
    if resumen.cancelado:
        print(MENSAJE_CANCELADO)
        return 130
    return 1 if any(r.resultado == FALLO for r in resumen.casos) else 0


if __name__ == "__main__":
    raise SystemExit(main())
