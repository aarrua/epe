"""Descarga y lectura de los reportes "Casos Calles" del portal de reportes (visor BIRT).

La primera mitad del módulo es pura (sin navegador) y se prueba offline. La segunda maneja
el visor con Playwright. No importa tkinter: la usan tanto el CLI como la app de escritorio.
"""

from __future__ import annotations

import csv
import io
import os
import random
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from epe_tools.config import obtener_directorio_datos_local
from epe_tools.fuentes import leer_texto_con_fallback
from epe_tools.navegador import SELECTOR_PASSWORD, abrir_sesion_chrome, preparar_sesion_pagina

REPORTES_DIRNAME = "reportes"
CASOS_CANONICOS = ("1", "2", "2.5", "3", "4", "5", "6", "7")
CASO_TODOS = "Todos"
# Avance de cada sucursal durante la descarga
EN_ESPERA = "en espera"
DESCARGANDO = "descargando"
DESCARGADA = "descargada"
FALLIDA = "falló"
SUCURSALES_ESPERADAS = 14
COLUMNAS_REQUERIDAS = (
    "FSCLIENTID",
    "ANALISIS",
    "SUCURSAL",
    "AREA_TECNICA",
    "DISTRITO",
    "STREETID",
    "STREETNAME",
    "STREETNUMBER",
    "FULLADDRESS",
)

PATRON_CASO_ANALISIS = re.compile(r"^Caso\s+(\d+(?:\.\d+)?)\s*:", re.IGNORECASE)
PATRON_CASO_ETIQUETA = re.compile(r"^caso\s+(\d+(?:\.\d+)?)(?![\d.])", re.IGNORECASE)
# IDs comunes (solo dígitos) y de grandes clientes (dígitos-dígitos). El ID es siempre texto:
# el guion y los ceros forman parte del identificador y se conservan en todo el recorrido.
PATRON_ID_CLIENTE = re.compile(r"\d+(?:-\d+)?", re.ASCII)
RELLENO_ETIQUETA = " \t\r\n\u00a0-_\u2013\u2014"


class ErrorReporte(RuntimeError):
    """Falla de la descarga que puede resolverse reintentando."""


class ErrorReporteDefinitivo(ErrorReporte):
    """Falla que no se arregla reintentando (formato inesperado, sucursal inexistente)."""


class DescargaCancelada(RuntimeError):
    """El usuario pidió cancelar."""


class NavegadorCerrado(RuntimeError):
    """Chrome se cerró durante la descarga: no tiene sentido seguir con las demás sucursales."""


# --------------------------------------------------------------------------------------
# Parte pura: textos, casos, rutas y lectura del CSV
# --------------------------------------------------------------------------------------


def limpiar_etiqueta(texto: str | None) -> str:
    """Quita espacios y guiones de relleno de una opción y colapsa los espacios internos."""
    return re.sub(r"\s+", " ", (texto or "").strip(RELLENO_ETIQUETA))


def normalizar_texto(texto: str | None) -> str:
    """Forma comparable de una etiqueta: sin relleno, sin tildes y sin mayúsculas."""
    descompuesto = unicodedata.normalize("NFKD", limpiar_etiqueta(texto))
    return "".join(c for c in descompuesto if not unicodedata.combining(c)).casefold()


def nombre_corto_sucursal(texto: str | None) -> str:
    """Normaliza una sucursal descartando el prefijo 'Sucursal' / 'Sucursal Tecnica'."""
    return re.sub(r"^sucursal\s+(tecnica\s+)?", "", normalizar_texto(texto))


def caso_desde_analisis(analisis: str | None) -> str | None:
    """Extrae el caso canónico de la columna ANALISIS; None si el texto no lo informa."""
    coincidencia = PATRON_CASO_ANALISIS.match((analisis or "").strip())
    return coincidencia.group(1) if coincidencia else None


def caso_desde_etiqueta(etiqueta: str | None) -> str | None:
    """Traduce el texto visible del combo de casos ('--- Caso 2.5 ---') a '2.5' o 'Todos'."""
    if normalizar_texto(etiqueta) == normalizar_texto(CASO_TODOS):
        return CASO_TODOS
    coincidencia = PATRON_CASO_ETIQUETA.match(limpiar_etiqueta(etiqueta))
    return coincidencia.group(1) if coincidencia else None


def indice_opcion(opciones: Sequence[str], buscado: str) -> int | None:
    """Posición de la opción cuyo texto visible equivale al buscado (nunca mira el value)."""
    objetivo = normalizar_texto(buscado)
    for indice, texto in enumerate(opciones):
        if normalizar_texto(texto) == objetivo:
            return indice
    return None


def sucursales_desde_opciones(opciones: Sequence[str]) -> list[str]:
    """Etiquetas limpias de las sucursales reales, sin la opción vacía ni 'TODAS'."""
    excluidas = {"", "todas", "todos"}
    limpias = [limpiar_etiqueta(o) for o in opciones if normalizar_texto(o) not in excluidas]
    return list(dict.fromkeys(limpias))


def resolver_sucursal(buscada: str, disponibles: Sequence[str]) -> str:
    """Encuentra la sucursal pedida, aceptando el nombre completo o el corto ('Centro')."""
    objetivo = normalizar_texto(buscada)
    for disponible in disponibles:
        if normalizar_texto(disponible) == objetivo:
            return disponible
    cortas = [d for d in disponibles if nombre_corto_sucursal(d) == nombre_corto_sucursal(buscada)]
    if objetivo and len(cortas) == 1:
        return cortas[0]
    raise ErrorReporteDefinitivo(
        f"No se encontró la sucursal '{buscada}'. Disponibles: {', '.join(disponibles) or '(ninguna)'}"
    )


def semana_iso(fecha: date | None = None) -> str:
    """Semana ISO como '2026-W52'. Usa el año ISO, que puede diferir del calendario."""
    anio, semana, _ = (fecha or date.today()).isocalendar()
    return f"{anio}-W{semana:02d}"


def ruta_reporte(sucursal: str, semana: str, base: str | Path | None = None) -> Path:
    """Ruta local del reporte: <datos locales>\\reportes\\<semana>\\<sucursal>.csv."""
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", limpiar_etiqueta(sucursal)).rstrip(". ")
    if not nombre:
        raise ValueError("El nombre de la sucursal está vacío.")
    raiz = Path(base) if base is not None else obtener_directorio_datos_local() / REPORTES_DIRNAME
    return raiz / semana / f"{nombre}.csv"


@dataclass
class ReporteCasos:
    """Contenido útil de un reporte: IDs únicos por caso y contadores de calidad."""

    filas: int = 0
    clientes_por_caso: dict[str, list[str]] = field(default_factory=dict)
    sucursales: list[str] = field(default_factory=list)
    filas_sin_caso: int = 0
    filas_sin_id: int = 0
    ids_formato_inesperado: int = 0

    def ids(self, caso: str = CASO_TODOS) -> list[str]:
        """IDs únicos de un caso, o de todos los casos sin repetir clientes."""
        if caso != CASO_TODOS:
            return list(self.clientes_por_caso.get(caso, []))
        return list(dict.fromkeys(cid for ids in self.clientes_por_caso.values() for cid in ids))

    def conteos(self) -> dict[str, int]:
        """Cantidad de clientes por caso, ordenada por número de caso."""
        return {
            caso: len(self.clientes_por_caso[caso])
            for caso in sorted(self.clientes_por_caso, key=float)
        }

    def advertencias(self, sucursal: str | None = None) -> list[str]:
        """Señales para revisar a mano, sin mostrar IDs ni datos de clientes."""
        avisos: list[str] = []
        if self.filas == 0:
            avisos.append("el reporte no trae filas")
        if self.filas_sin_caso:
            avisos.append(f"{self.filas_sin_caso} filas con ANALISIS sin número de caso (no se usan)")
        if self.filas_sin_id:
            avisos.append(f"{self.filas_sin_id} filas sin FSCLIENTID (no se usan)")
        if self.ids_formato_inesperado:
            avisos.append(f"{self.ids_formato_inesperado} FSCLIENTID con formato inesperado")
        desconocidos = [c for c in self.conteos() if c not in CASOS_CANONICOS]
        if desconocidos:
            avisos.append(f"casos no catalogados: {', '.join(desconocidos)}")
        if sucursal is not None and not reporte_corresponde(self, sucursal):
            avisos.append(
                f"la columna SUCURSAL no coincide con '{sucursal}' "
                f"(trae: {', '.join(self.sucursales[:5]) or 'vacío'})"
            )
        return avisos


def _leer_filas(texto: str, delimitador: str) -> tuple[list[str], Iterator[list[str]]]:
    """Devuelve encabezado en mayúsculas e iterador de filas, respetando saltos entre comillas."""
    lector = csv.reader(io.StringIO(texto, newline=""), delimiter=delimitador)
    encabezado = next((fila for fila in lector if any(c.strip() for c in fila)), [])
    return [c.strip().upper() for c in encabezado], lector


def leer_reporte(ruta: str | Path) -> ReporteCasos:
    """Lee y valida un reporte exportado. Falla si falta alguna columna requerida."""
    texto = leer_texto_con_fallback(ruta)
    encabezado, filas = _leer_filas(texto, ",")
    if not set(COLUMNAS_REQUERIDAS) <= set(encabezado):
        # Tolerancia para archivos exportados a mano con ';'
        alternativo, filas_alternativas = _leer_filas(texto, ";")
        if len(alternativo) > len(encabezado):
            encabezado, filas = alternativo, filas_alternativas

    faltantes = [c for c in COLUMNAS_REQUERIDAS if c not in encabezado]
    if faltantes:
        # Si no apareció ninguna columna conocida, el archivo no es el reporte (p. ej. una página
        # HTML o un CSV sin encabezado): no se muestra la primera línea porque podría tener datos.
        conocidas = [c for c in COLUMNAS_REQUERIDAS if c in encabezado]
        detalle = (
            f"Se encontraron: {', '.join(conocidas)}"
            if conocidas
            else "No se reconoció ningún encabezado: no parece ser el reporte exportado"
        )
        raise ErrorReporteDefinitivo(
            f"Al reporte le faltan columnas: {', '.join(faltantes)}. {detalle}. "
            "Exportá con TODAS las columnas (botón '>>')."
        )

    i_id, i_analisis, i_sucursal = (
        encabezado.index(c) for c in ("FSCLIENTID", "ANALISIS", "SUCURSAL")
    )
    reporte = ReporteCasos()
    por_caso: dict[str, dict[str, None]] = {}
    sucursales: dict[str, None] = {}

    for fila in filas:
        if not any(c.strip() for c in fila):
            continue
        reporte.filas += 1

        def celda(indice: int, fila: list[str] = fila) -> str:
            return fila[indice].strip() if indice < len(fila) else ""

        if celda(i_sucursal):
            sucursales[celda(i_sucursal)] = None
        cid = celda(i_id)
        caso = caso_desde_analisis(celda(i_analisis))
        if not cid:
            reporte.filas_sin_id += 1
            continue
        if not PATRON_ID_CLIENTE.fullmatch(cid):
            reporte.ids_formato_inesperado += 1
        if caso is None:
            reporte.filas_sin_caso += 1
            continue
        por_caso.setdefault(caso, {})[cid] = None

    reporte.clientes_por_caso = {caso: list(ids) for caso, ids in por_caso.items()}
    reporte.sucursales = list(sucursales)
    return reporte


def reporte_corresponde(reporte: ReporteCasos, sucursal: str) -> bool:
    """True si el contenido es de esa sucursal. Uno sin filas no lo contradice."""
    if not reporte.filas:
        return True
    return [nombre_corto_sucursal(s) for s in reporte.sucursales] == [nombre_corto_sucursal(sucursal)]


def tiene_reporte_valido(sucursal: str, semana: str, base: str | Path | None = None) -> bool:
    """True si hay un reporte de esa semana, con todas las columnas y de la sucursal correcta."""
    try:
        return reporte_corresponde(leer_reporte(ruta_reporte(sucursal, semana, base)), sucursal)
    except (OSError, RuntimeError, ValueError):
        return False


def publicar_reporte(temporal: Path, destino: Path) -> ReporteCasos:
    """Valida el temporal y recién entonces reemplaza el destino de forma atómica."""
    try:
        reporte = leer_reporte(temporal)
        os.replace(temporal, destino)
        return reporte
    finally:
        temporal.unlink(missing_ok=True)


def sanear_mensaje(error: BaseException | str) -> str:
    """Primera línea de un error, sin URLs internas ni rutas, apta para consola y registros."""
    if isinstance(error, OSError) and error.strerror:
        # El texto completo de un OSError incluye la ruta, con el usuario de Windows
        archivo = f" ({Path(str(error.filename)).name})" if error.filename else ""
        return f"{error.strerror}{archivo}"
    lineas = str(error).strip().splitlines()
    primera = lineas[0] if lineas else type(error).__name__
    sin_urls = re.sub(r"\b(?:https?|wss?|file)://\S+", "<url>", primera, flags=re.IGNORECASE)
    # De una ruta de Windows o de red deja solo el nombre del archivo
    return re.sub(r"(?:\b[A-Za-z]:|\\)[\\/](?:[^\\/:*?\"'<>|]+[\\/])*", "", sin_urls)[:300]


# --------------------------------------------------------------------------------------
# Recorrido de sucursales con reintentos (sin depender del visor)
# --------------------------------------------------------------------------------------


@dataclass
class OpcionesReportes:
    """Tiempos y reintentos de la descarga."""

    login_manual: bool = False
    ignorar_ssl: bool = False
    timeout_paso_s: float = 45.0
    timeout_reporte_s: float = 300.0
    timeout_menu_s: float = 15.0  # tras el clic en Casos Calles; lo normal es menos de 1 s
    timeout_previo_s: float = 5.0
    backoff_delays: tuple[float, ...] = (2.0, 5.0)
    jitter_max: float = 1.0
    ruta_perfil: str | Path | None = None
    dir_reportes: str | Path | None = None


@dataclass
class ResultadoSucursal:
    """Resultado de una sucursal: ruta y reporte si salió bien, o el motivo de la falla."""

    sucursal: str
    ruta: Path | None = None
    reporte: ReporteCasos | None = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


def _esperar(segundos: float, cancel_event: Any | None, sleep_fn: Callable[[float], None]) -> None:
    """Espera en tramos cortos para que la cancelación responda enseguida."""
    restante = segundos
    while restante > 0:
        _verificar_cancelacion(cancel_event)
        tramo = min(0.25, restante)
        sleep_fn(tramo)
        restante -= tramo


def _verificar_cancelacion(cancel_event: Any | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise DescargaCancelada("Descarga cancelada por el usuario.")


def recorrer_sucursales(
    sucursales: Sequence[str],
    descargar_una: Callable[[str], tuple[Path, ReporteCasos]],
    *,
    opciones: OpcionesReportes | None = None,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_estado: Callable[[str, str], None] | None = None,
    reintentar_al_final: bool = False,
    cancel_event: Any | None = None,
    notificar_fn: Callable[[str], None] = print,
    sleep_fn: Callable[[float], None] = time.sleep,
    random_fn: Callable[[float, float], float] = random.uniform,
) -> list[ResultadoSucursal]:
    """Descarga cada sucursal con backoff y jitter; si una falla sigue con las demás.

    Con `reintentar_al_final`, las que fallaron se prueban una vez más después de las otras.
    """
    opts = opciones or OpcionesReportes()
    total = len(sucursales)
    resultados: list[ResultadoSucursal] = []

    def marcar(sucursal: str, estado: str) -> None:
        if on_estado is not None:
            on_estado(sucursal, estado)

    def intentar(sucursal: str, esperas: Sequence[float]) -> ResultadoSucursal:
        for intento in range(len(esperas) + 1):
            _verificar_cancelacion(cancel_event)
            try:
                ruta, reporte = descargar_una(sucursal)
                return ResultadoSucursal(sucursal, ruta, reporte)
            except (DescargaCancelada, NavegadorCerrado):
                raise
            except ErrorReporteDefinitivo as exc:
                return ResultadoSucursal(sucursal, error=sanear_mensaje(exc))
            except Exception as exc:
                motivo = sanear_mensaje(exc)
                if intento >= len(esperas):
                    return ResultadoSucursal(sucursal, error=motivo)
                espera = esperas[intento] + random_fn(0.0, opts.jitter_max)
                notificar_fn(
                    f"{sucursal}: {motivo} Reintento {intento + 1}/{len(esperas)} "
                    f"en {espera:.1f}s..."
                )
                _esperar(espera, cancel_event, sleep_fn)
        raise AssertionError("inalcanzable")

    for sucursal in sucursales:
        marcar(sucursal, EN_ESPERA)
    for indice, sucursal in enumerate(sucursales, start=1):
        marcar(sucursal, DESCARGANDO)
        try:
            resultado = intentar(sucursal, opts.backoff_delays)
        except (DescargaCancelada, NavegadorCerrado) as exc:
            # Las que faltan también se informan: ninguna queda sin reportar.
            resultados.extend(ResultadoSucursal(s, error=str(exc)) for s in sucursales[indice - 1 :])
            notificar_fn(str(exc))
            return resultados
        resultados.append(resultado)
        marcar(sucursal, DESCARGADA if resultado.ok else FALLIDA)
        if on_progress is not None:
            on_progress({"indice": indice, "total": total, "resultado": resultado})

    fallidas = [i for i, r in enumerate(resultados) if not r.ok] if reintentar_al_final else []
    for indice, posicion in enumerate(fallidas, start=1):
        sucursal = resultados[posicion].sucursal
        if indice == 1:
            notificar_fn(f"Último intento para las que fallaron ({len(fallidas)})...")
        marcar(sucursal, DESCARGANDO)
        try:
            resultados[posicion] = resultado = intentar(sucursal, ())
        except (DescargaCancelada, NavegadorCerrado) as exc:
            marcar(sucursal, FALLIDA)
            notificar_fn(str(exc))
            break  # las que faltaban conservan el motivo de su primera falla
        marcar(sucursal, DESCARGADA if resultado.ok else FALLIDA)
        if on_progress is not None:
            on_progress(
                {"indice": indice, "total": len(fallidas), "resultado": resultado, "reintento": True}
            )
    return resultados


# --------------------------------------------------------------------------------------
# Visor BIRT con Playwright
# --------------------------------------------------------------------------------------

_PREFIJO_CASCADA = "Parameter_SucursalAreaDistrito_"
SEL_SUCURSAL = f"#{_PREFIJO_CASCADA}Sucursal_selection"
SEL_AREA = f"#{_PREFIJO_CASCADA}Area_selection"
SEL_DISTRITO = f"#{_PREFIJO_CASCADA}Distrito_selection"
SEL_CASOS = "#Casos_selection"
SEL_EXPORTAR = 'input[name="export"]'
SEL_AGREGAR_TODAS = 'input[name="Addall"]'
SEL_PROGRESO = "#progressBar"
SEL_ERROR_VISOR = "#exceptionDialog"
SEL_DIALOGO_PARAMETROS = "#parameterDialog"
SEL_BOTON_MENU = 'button[aria-label="Menu" i]'

TEXTO_MENU = "Modelo"
TEXTO_REPORTE = "Casos Calles"
# El portal recuerda el último reporte abierto (también entre sesiones) e ignora el clic si es
# el mismo. Abrir antes otra opción del menú hace que "Casos Calles" vuelva a cargar.
TEXTO_REPORTE_PREVIO = "Comparación de GIS vs BDT"
TEXTO_EJECUTAR = "Run report"

JS_TEXTOS_OPCIONES = "s => Array.from(s.options).map(o => o.text)"
JS_TEXTO_SELECCIONADO = "s => s.selectedIndex >= 0 ? s.options[s.selectedIndex].text : ''"
# BIRT borra y vuelve a crear las opciones al recargar la cascada. Marcando las actuales se
# distingue "ya llegó la lista nueva" de "todavía se ve la de la sucursal anterior".
JS_MARCAR_VIEJAS = "s => { for (const o of s.options) o.setAttribute('data-epe-vieja', '1'); }"
JS_TIENE_VIEJAS = "s => Array.from(s.options).some(o => o.hasAttribute('data-epe-vieja'))"
JS_DOCUMENTO_VACIO = (
    "() => { const d = document.getElementById('Document'); "
    "return Boolean(d) && !d.children.length && !d.textContent.trim(); }"
)


def es_separador_coma(texto: str) -> bool:
    """Reconoce 'Comma (,)' o 'Coma (,)' sin confundirlo con 'Punto y coma (;)'."""
    return "(,)" in re.sub(r"\s", "", texto) or normalizar_texto(texto) in ("coma", "comma", ",")


class VisorReportes:
    """Maneja el portal y el visor. Debe usarse en el mismo hilo que creó Playwright."""

    def __init__(
        self,
        contexto: Any,
        pagina: Any,
        config_reportes: dict[str, Any],
        opciones: OpcionesReportes,
        *,
        cancel_event: Any | None = None,
        input_fn: Callable[[str], str] = input,
        notificar_fn: Callable[[str], None] = print,
    ) -> None:
        self.contexto = contexto
        self.pagina = pagina
        self.config = config_reportes
        self.opciones = opciones
        self.cancel_event = cancel_event
        self.input_fn = input_fn
        self.notificar_fn = notificar_fn

    # --- Utilidades de espera y búsqueda ---

    def _frames(self) -> Iterator[Any]:
        """Todos los frames de todas las pestañas: el visor puede abrirse en cualquiera."""
        for pagina in reversed(self.contexto.pages):
            yield from pagina.frames

    def _hasta(self, condicion: Callable[[], Any], timeout_s: float, paso: str) -> Any:
        """Sondea una condición atendiendo cancelación y cierre de Chrome."""
        limite = time.monotonic() + timeout_s
        while True:
            _verificar_cancelacion(self.cancel_event)
            if self.pagina.is_closed():
                raise NavegadorCerrado("Chrome se cerró durante la descarga.")
            try:
                valor = condicion()
            except (ErrorReporte, DescargaCancelada):
                raise
            except Exception:
                valor = None  # frame recargándose o desprendido: se vuelve a mirar
            if valor:
                return valor
            if time.monotonic() >= limite:
                raise ErrorReporte(f"Se agotó la espera en el paso '{paso}' ({timeout_s:.0f}s).")
            try:
                self.pagina.wait_for_timeout(250)
            except Exception:
                if self.pagina.is_closed():
                    raise NavegadorCerrado("Chrome se cerró durante la descarga.") from None
                raise

    def dormir(self, segundos: float) -> None:
        """Espera entre reintentos; si mientras tanto cierran Chrome, corta con un error claro."""
        try:
            self.pagina.wait_for_timeout(segundos * 1000)
        except Exception:
            raise NavegadorCerrado("Chrome se cerró durante la descarga.") from None

    @staticmethod
    def _primero_visible(locator: Any) -> Any | None:
        for indice in range(locator.count()):
            candidato = locator.nth(indice)
            if candidato.is_visible():
                return candidato
        return None

    def _visible(self, selector: str) -> tuple[Any, Any] | None:
        """Devuelve (frame, locator) del primer elemento visible con ese selector."""
        for frame in self._frames():
            try:
                encontrado = self._primero_visible(frame.locator(selector))
            except Exception:
                continue
            if encontrado is not None:
                return frame, encontrado
        return None

    @staticmethod
    def _patron(texto: str) -> re.Pattern[str]:
        return re.compile(rf"^\s*{re.escape(texto)}\s*$", re.IGNORECASE)

    def _visible_por_texto(self, texto: str) -> Any | None:
        """Busca un elemento visible por texto exacto, title, alt o value."""
        patron = self._patron(texto)
        atributos = ", ".join(f'[{a}="{texto}" i]' for a in ("title", "alt", "value", "aria-label"))
        for frame in self._frames():
            try:
                for locator in (frame.get_by_text(patron), frame.locator(atributos)):
                    encontrado = self._primero_visible(locator)
                    if encontrado is not None:
                        return encontrado
            except Exception:
                continue
        return None

    # --- Portal: sesión y menú ---

    def _portal_listo(self, _pagina: Any = None) -> bool:
        if self._visible(SELECTOR_PASSWORD) is not None:
            return False
        # El menú lateral se oculta solo al cargar: alcanza con que exista. Sin sesión está vacío.
        return self.pagina.get_by_text(self._patron(TEXTO_MENU)).count() > 0

    def _abrir_portal(self) -> None:
        """Carga el portal desde cero y pide login manual solo si hace falta."""
        for extra in list(self.contexto.pages):
            if extra is not self.pagina:
                extra.close()
        # Pasar por about:blank fuerza la recarga aunque la URL del portal solo cambie en '#...'
        self.pagina.goto("about:blank")
        self.pagina.goto(str(self.config.get("url", "")).strip(), wait_until="domcontentloaded")
        try:
            self._hasta(
                lambda: self._portal_listo() or self._visible(SELECTOR_PASSWORD),
                self.opciones.timeout_paso_s,
                "cargar el portal",
            )
        except ErrorReporte:
            pass  # pantalla desconocida: lo resuelve la persona en el login manual
        if self._portal_listo():
            return
        preparar_sesion_pagina(
            self.pagina,
            self.config,
            login_manual=self.opciones.login_manual,
            verificar_listo_fn=self._portal_listo,
            mensaje_manual=(
                "Iniciá sesión en el portal de reportes en Chrome, esperá a ver el menú "
                f"'{TEXTO_MENU}' y apretá Enter acá..."
            ),
            input_fn=self.input_fn,
            notificar_fn=self.notificar_fn,
        )

    def _en_menu(self, texto: str) -> Any | None:
        """Opción del menú realmente a la vista: con el menú oculto queda corrida a la izquierda."""
        locator = self.pagina.get_by_text(self._patron(texto))
        for indice in range(locator.count()):
            candidato = locator.nth(indice)
            caja = candidato.bounding_box() if candidato.is_visible() else None
            if caja is not None and caja["x"] >= 0:
                return candidato
        return None

    def _clic_menu(self, texto: str) -> None:
        """Hace clic en una opción de Modelo, abriendo antes el menú lateral y Modelo si hace falta."""
        # Pausa entre clics que abren y cierran, para no deshacer el anterior a mitad de la animación
        proximo = time.monotonic() + 0.5
        caja_previa: Any = None

        def paso() -> bool:
            nonlocal proximo, caja_previa
            opcion = self._en_menu(texto)
            objetivo = opcion or self._en_menu(TEXTO_MENU)
            if objetivo is not None:
                caja = objetivo.bounding_box()
                quieto, caja_previa = caja == caja_previa, caja
                if not quieto:
                    return False
            if opcion is None and time.monotonic() < proximo:
                return False
            proximo = time.monotonic() + 1.5
            (objetivo or self.pagina.locator(SEL_BOTON_MENU).first).click(timeout=3000)
            return opcion is not None

        self._hasta(paso, self.opciones.timeout_paso_s, f"menú {TEXTO_MENU} > {texto}")

    def _abrir_reporte_previo(self) -> None:
        """Abre la opción previa y cancela el diálogo de parámetros si muestra uno."""
        self._clic_menu(TEXTO_REPORTE_PREVIO)

        def cargado() -> bool:
            # Un iframe recién creado es about:blank "completo": todavía no es el reporte
            frames = [f for f in self.pagina.main_frame.child_frames if f.url not in ("", "about:blank")]
            return any(f.evaluate("() => document.readyState") == "complete" for f in frames)

        try:
            self._hasta(cargado, self.opciones.timeout_previo_s, TEXTO_REPORTE_PREVIO)
        except ErrorReporte:
            return  # si era el último reporte abierto no carga nada, y alcanza igual
        self.dormir(0.5)  # si va a mostrar su diálogo, lo hace apenas termina de cargar
        dialogo = self._visible(SEL_DIALOGO_PARAMETROS)
        if dialogo is not None and self._visible(SEL_SUCURSAL) is None:
            cancelar = dialogo[1].get_by_role(
                "button", name=re.compile(r"^\s*(cancel|cancelar)\s*$", re.IGNORECASE)
            )
            boton = self._primero_visible(cancelar)
            if boton is not None:
                boton.click(timeout=3000)

    def _frame_casos(self) -> Any | None:
        """Frame del visor de "Casos Calles", se vea o no su diálogo de parámetros."""
        for frame in self._frames():
            try:
                if frame.locator(SEL_SUCURSAL).count() and frame.evaluate(
                    "() => document.readyState === 'complete'"
                ):
                    return frame
            except Exception:
                continue
        return None

    def _cargar_casos_calles(self) -> Any:
        """Modelo -> opción previa -> Casos Calles. Repite la secuencia una vez si no carga."""
        for intento in (1, 2):
            self._abrir_reporte_previo()
            self._clic_menu(TEXTO_REPORTE)
            try:
                return self._hasta(self._frame_casos, self.opciones.timeout_menu_s, TEXTO_REPORTE)
            except ErrorReporte:
                if intento == 1:
                    self.notificar_fn(f"'{TEXTO_REPORTE}' no cargó; se repite la secuencia del menú.")
        raise ErrorReporte(
            f"El portal no cargó '{TEXTO_REPORTE}' después de dos intentos "
            f"({TEXTO_MENU} > {TEXTO_REPORTE_PREVIO} > {TEXTO_REPORTE})."
        )

    def _abrir_parametros(self) -> Any:
        """Llega al diálogo 'Parámetro' de Casos Calles y devuelve su frame."""
        espera = self.opciones.timeout_paso_s
        self._abrir_portal()
        frame = self._cargar_casos_calles()
        try:
            # El visor suele abrir los parámetros solo, apenas carga
            self._hasta(lambda: self._visible(SEL_SUCURSAL), 3.0, "diálogo Parámetro")
        except ErrorReporte:
            # Se busca en este frame: los demás reportes tienen su propio "Run report"
            ejecutar = frame.locator(f'[title="{TEXTO_EJECUTAR}" i], [alt="{TEXTO_EJECUTAR}" i]')
            self._hasta(lambda: self._primero_visible(ejecutar), espera, TEXTO_EJECUTAR).click()
            self._hasta(lambda: self._visible(SEL_SUCURSAL), espera, "diálogo Parámetro")
        self._hasta(
            lambda: sucursales_desde_opciones(self._opciones(frame, SEL_SUCURSAL)),
            espera,
            "lista de sucursales",
        )
        return frame

    # --- Diálogo de parámetros ---

    @staticmethod
    def _opciones(frame: Any, selector: str) -> list[str]:
        return frame.locator(selector).first.evaluate(JS_TEXTOS_OPCIONES)

    @staticmethod
    def _seleccionado(frame: Any, selector: str) -> str:
        return frame.locator(selector).first.evaluate(JS_TEXTO_SELECCIONADO)

    def _elegir(self, frame: Any, selector: str, texto: str, dependientes: Sequence[str] = ()) -> None:
        """Elige por texto visible y dispara 'change', marcando antes los combos dependientes."""
        opciones = self._opciones(frame, selector)
        indice = indice_opcion(opciones, texto)
        if indice is None:
            raise ErrorReporteDefinitivo(
                f"El combo {selector} no tiene la opción '{texto}' ({len(opciones)} opciones)."
            )
        for dependiente in dependientes:
            frame.locator(dependiente).first.evaluate(JS_MARCAR_VIEJAS)
        frame.locator(selector).first.select_option(index=indice)

    def _recargado_con(self, frame: Any, selector: str, texto: str) -> bool:
        """True si el combo ya tiene opciones nuevas y entre ellas la buscada."""
        if frame.locator(selector).first.evaluate(JS_TIENE_VIEJAS):
            return False
        return indice_opcion(self._opciones(frame, selector), texto) is not None

    def _completar_parametros(self, frame: Any, sucursal: str) -> None:
        espera = self.opciones.timeout_paso_s
        self._elegir(frame, SEL_SUCURSAL, sucursal, (SEL_AREA, SEL_DISTRITO))
        self._hasta(lambda: self._recargado_con(frame, SEL_AREA, "TODAS"), espera, "recarga de Área")
        if normalizar_texto(self._seleccionado(frame, SEL_AREA)) != "todas":
            self._elegir(frame, SEL_AREA, "TODAS", (SEL_DISTRITO,))
        try:
            self._hasta(
                lambda: self._recargado_con(frame, SEL_DISTRITO, "TODOS"), 10.0, "recarga de Distrito"
            )
        except ErrorReporte:
            # Distrito puede cargarse recién cuando Área dispara su propio 'change'
            self._elegir(frame, SEL_AREA, "TODAS", (SEL_DISTRITO,))
            self._hasta(
                lambda: self._recargado_con(frame, SEL_DISTRITO, "TODOS"), espera, "recarga de Distrito"
            )
        if normalizar_texto(self._seleccionado(frame, SEL_DISTRITO)) != "todos":
            self._elegir(frame, SEL_DISTRITO, "TODOS")
        self._elegir(frame, SEL_CASOS, CASO_TODOS)

        # Verificación final: nunca pedir un reporte con filtros distintos de los esperados
        esperados = {
            SEL_SUCURSAL: sucursal,
            SEL_AREA: "TODAS",
            SEL_DISTRITO: "TODOS",
            SEL_CASOS: CASO_TODOS,
        }
        for selector, texto in esperados.items():
            if normalizar_texto(self._seleccionado(frame, selector)) != normalizar_texto(texto):
                raise ErrorReporte(f"El combo {selector} no quedó en '{texto}'.")

    def _dialogo_con(self, frame: Any, selector_interno: str) -> Any:
        """Contenedor del diálogo BIRT que incluye ese control."""
        dialogo = frame.locator(".dialogBorder").filter(has=frame.locator(selector_interno))
        return dialogo.first if dialogo.count() else frame.locator("body")

    def _boton_ok(self, dialogo: Any) -> Any:
        boton = self._primero_visible(
            dialogo.get_by_role("button", name=re.compile(r"^\s*(ok|aceptar)\s*$", re.IGNORECASE))
        )
        if boton is None:
            raise ErrorReporte("No se encontró el botón OK del diálogo.")
        return boton

    # --- Reporte y exportación ---

    def _esperar_reporte(self) -> tuple[Any, Any]:
        """Espera a que termine de generarse y devuelve (frame, botón de exportar)."""
        estable_desde: list[float] = []

        def listo() -> tuple[Any, Any] | None:
            if self._visible(SEL_ERROR_VISOR) is not None:
                raise ErrorReporte("El visor mostró un error al generar el reporte.")
            encontrado = self._visible(SEL_EXPORTAR)
            ocupado = (
                encontrado is None
                or self._visible(SEL_SUCURSAL) is not None
                or self._visible(SEL_PROGRESO) is not None
                or not encontrado[1].is_enabled()
                or encontrado[0].evaluate(JS_DOCUMENTO_VACIO)
            )
            if ocupado:
                estable_desde.clear()
                return None
            # La barra de progreso aparece con demora: se exige un rato sin actividad
            if not estable_desde:
                estable_desde.append(time.monotonic())
            return encontrado if time.monotonic() - estable_desde[0] >= 1.5 else None

        return self._hasta(listo, self.opciones.timeout_reporte_s, "generar el reporte")

    def _preparar_exportacion(self, frame: Any) -> Any:
        """Pasa todas las columnas a seleccionadas y fija CSV, UTF-8 y coma."""
        espera = self.opciones.timeout_paso_s
        self._hasta(
            lambda: self._primero_visible(frame.locator(SEL_AGREGAR_TODAS)), espera, "diálogo Export Data"
        )
        dialogo = self._dialogo_con(frame, SEL_AGREGAR_TODAS)
        combos = dialogo.locator("select")
        # Orden fijo en BIRT: result sets, columnas disponibles, columnas seleccionadas
        conjuntos, disponibles, elegidas = combos.nth(0), combos.nth(1), combos.nth(2)

        def textos(combo: Any) -> list[str]:
            return combo.evaluate(JS_TEXTOS_OPCIONES)

        self._hasta(lambda: textos(conjuntos), espera, "columnas del reporte")
        faltantes: list[str] = []
        for indice in range(len(textos(conjuntos))):
            # El nombre del result set cambia siempre: se recorre por posición
            if indice > 0:
                conjuntos.select_option(index=indice)
            self._hasta(lambda: textos(disponibles) or textos(elegidas), espera, "columnas disponibles")
            if textos(disponibles):
                dialogo.locator(SEL_AGREGAR_TODAS).first.click()
            self._hasta(
                lambda: not textos(disponibles) and textos(elegidas), espera, "seleccionar columnas"
            )
            presentes = {t.strip().upper() for t in textos(elegidas)}
            faltantes = [c for c in COLUMNAS_REQUERIDAS if c not in presentes]
            if not faltantes:
                break
        if faltantes:
            raise ErrorReporteDefinitivo(
                f"El diálogo Export Data no ofrece las columnas: {', '.join(faltantes)}."
            )

        for posicion in range(3, combos.count()):
            combo = combos.nth(posicion)
            for indice, texto in enumerate(textos(combo)):
                if "csv" in texto.lower() or es_separador_coma(texto):
                    combo.select_option(index=indice)
                    break
        utf8 = dialogo.locator('input[type="radio"][value="UTF-8" i]')
        if utf8.count():
            utf8.first.check()
        return dialogo

    def describir_pantalla(self) -> str:
        """Qué controles conocidos se ven, sin URLs ni datos, para diagnosticar una falla."""
        claves = {
            "login": SELECTOR_PASSWORD,
            "parámetros": SEL_SUCURSAL,
            "progreso": SEL_PROGRESO,
            "error del visor": SEL_ERROR_VISOR,
            "botón exportar": SEL_EXPORTAR,
            "diálogo exportar": SEL_AGREGAR_TODAS,
        }
        vistos = [nombre for nombre, selector in claves.items() if self._visible(selector)]
        vistos += [f"'{t}'" for t in (TEXTO_MENU, TEXTO_REPORTE, TEXTO_EJECUTAR) if self._visible_por_texto(t)]
        frames = sum(1 for _ in self._frames())
        return f"pestañas: {len(self.contexto.pages)}, frames: {frames}, visible: {', '.join(vistos) or 'nada conocido'}"

    # --- Operaciones públicas ---

    def listar_sucursales(self) -> list[str]:
        """Lee del propio portal las sucursales disponibles."""
        return sucursales_desde_opciones(self._opciones(self._abrir_parametros(), SEL_SUCURSAL))

    def descargar(self, sucursal: str, semana: str) -> tuple[Path, ReporteCasos]:
        """Descarga el reporte de una sucursal con caso 'Todos' y lo publica validado."""
        destino = ruta_reporte(sucursal, semana, self.opciones.dir_reportes)
        try:
            frame = self._abrir_parametros()
            self._completar_parametros(frame, sucursal)
            self._boton_ok(self._dialogo_con(frame, SEL_SUCURSAL)).click()

            frame, exportar = self._esperar_reporte()
            exportar.click()
            boton = self._boton_ok(self._preparar_exportacion(frame))
            with frame.page.expect_download(
                timeout=self.opciones.timeout_reporte_s * 1000
            ) as descarga:
                boton.click()

            destino.parent.mkdir(parents=True, exist_ok=True)
            temporal = destino.with_name(f"{destino.name}.{os.getpid()}.tmp")
            descarga.value.save_as(temporal)
        except (DescargaCancelada, NavegadorCerrado):
            raise
        except Exception:
            if self.pagina.is_closed():
                raise NavegadorCerrado("Chrome se cerró durante la descarga.") from None
            self.notificar_fn(f"{sucursal}: diagnóstico -> {self.describir_pantalla()}")
            raise
        return destino, publicar_reporte(temporal, destino)


def descargar_reportes(
    config: dict[str, Any],
    sucursales: Sequence[str] | None = None,
    opciones: OpcionesReportes | None = None,
    *,
    semana: str | None = None,
    solo_faltantes: bool = False,
    reintentar_al_final: bool = False,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_estado: Callable[[str, str], None] | None = None,
    cancel_event: Any | None = None,
    input_fn: Callable[[str], str] = input,
    notificar_fn: Callable[[str], None] = print,
) -> list[ResultadoSucursal]:
    """Descarga las sucursales indicadas (o todas las del portal) en una sola sesión de Chrome.

    `solo_faltantes` saltea las que ya tienen un reporte válido de esa semana en esta PC.
    """
    opts = opciones or OpcionesReportes()
    config_reportes = config.get("reportes", {})
    if not str(config_reportes.get("url", "")).strip():
        raise ErrorReporteDefinitivo("Falta la URL del portal de reportes (clave reportes.url).")
    semana_destino = semana or semana_iso()

    with abrir_sesion_chrome(
        ruta_perfil=opts.ruta_perfil, ignore_https_errors=opts.ignorar_ssl
    ) as (contexto, pagina):
        visor = VisorReportes(
            contexto,
            pagina,
            config_reportes,
            opts,
            cancel_event=cancel_event,
            input_fn=input_fn,
            notificar_fn=notificar_fn,
        )
        try:
            disponibles = visor.listar_sucursales()
        except ErrorReporte:
            notificar_fn(f"Diagnóstico -> {visor.describir_pantalla()}")
            raise
        if sucursales is None:
            elegidas = disponibles
            if len(elegidas) != SUCURSALES_ESPERADAS:
                notificar_fn(
                    f"Aviso: el portal ofrece {len(elegidas)} sucursales y se esperaban "
                    f"{SUCURSALES_ESPERADAS}."
                )
        else:
            elegidas = list(dict.fromkeys(resolver_sucursal(s, disponibles) for s in sucursales))

        if solo_faltantes:
            elegidas = [
                s for s in elegidas if not tiene_reporte_valido(s, semana_destino, opts.dir_reportes)
            ]

        return recorrer_sucursales(
            elegidas,
            lambda sucursal: visor.descargar(sucursal, semana_destino),
            opciones=opts,
            on_progress=on_progress,
            on_estado=on_estado,
            reintentar_al_final=reintentar_al_final,
            cancel_event=cancel_event,
            notificar_fn=notificar_fn,
            # Con Playwright sync hay que esperar por la página para que siga atendiendo eventos
            sleep_fn=visor.dormir,
        )


def sucursal_del_reporte(reporte: ReporteCasos, conocidas: Sequence[str] = ()) -> str:
    """Deduce de la columna SUCURSAL a qué sucursal corresponde un CSV importado a mano."""
    if len(reporte.sucursales) != 1:
        raise ErrorReporteDefinitivo(
            f"El CSV debe ser de una sola sucursal y trae {len(reporte.sucursales)}. "
            "Exportalo eligiendo una sucursal por vez."
        )
    propia = limpiar_etiqueta(reporte.sucursales[0])
    iguales = [c for c in conocidas if nombre_corto_sucursal(c) == nombre_corto_sucursal(propia)]
    return iguales[0] if len(iguales) == 1 else propia


def importar_reporte(
    origen: str | Path, sucursal: str, semana: str, dir_reportes: str | Path | None = None
) -> tuple[Path, ReporteCasos]:
    """Copia un CSV exportado a mano al lugar de la semana, validándolo. No toca el original."""
    destino = ruta_reporte(sucursal, semana, dir_reportes)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_name(f"{destino.name}.{os.getpid()}.tmp")
    temporal.write_bytes(Path(origen).read_bytes())
    return destino, publicar_reporte(temporal, destino)
