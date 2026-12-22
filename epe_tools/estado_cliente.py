"""Lógica de negocio para consultar vinculación y estado de clientes (API por lotes y fallback DOM)."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from epe_tools.navegador import abrir_sesion_chrome, preparar_sesion_pagina
from epe_tools.normalizer_api import (
    CapturaCredencialesApi,
    construir_fila_resultado,
    consultar_lote_con_resiliencia,
    dividir_en_lotes,
    parsear_respuesta_lote,
)


def _limpiar_sesion_normalizer(
    pagina: Any,
    config_normalizer: dict[str, Any],
    *,
    notificar_fn: Callable[[str], None] = print,
) -> None:
    """Limpia almacenamiento web y cookies del origen de Normalizer para forzar un login limpio."""
    evaluar = getattr(pagina, "evaluate", None)
    if callable(evaluar):
        try:
            evaluar(
                """() => {
                    try { window.localStorage.clear(); } catch (e) {}
                    try { window.sessionStorage.clear(); } catch (e) {}
                }"""
            )
        except Exception as exc:
            notificar_fn(
                f"Advertencia: no se pudo limpiar el almacenamiento local de Normalizer ({exc})."
            )

    contexto = getattr(pagina, "context", None)
    limpiar_cookies = getattr(contexto, "clear_cookies", None) if contexto is not None else None
    if callable(limpiar_cookies):
        from urllib.parse import urlparse

        url_pagina = getattr(pagina, "url", "")
        candidatos = (
            config_normalizer.get("url", ""),
            config_normalizer.get("api_url", ""),
            url_pagina if isinstance(url_pagina, str) else "",
        )
        dominios: list[str] = []
        for candidato in candidatos:
            texto = str(candidato or "").strip()
            if not texto:
                continue
            host = urlparse(texto).hostname
            if host and host not in dominios:
                dominios.append(host)

        for host in dominios:
            try:
                limpiar_cookies(domain=host)
            except Exception as exc:
                notificar_fn(
                    f"Advertencia: no se pudieron limpiar cookies de {host} ({exc})."
                )


SELECTORES_ESTADO_CLIENTE: dict[str, Any] = {
    "campo_id": 'input[formcontrolname="fsClientId"]',
    "boton_buscar": "#btnBuscar",
    "icono_vinculado": "i.vinculadoFont",
    "icono_normalizado": "i.normalizadoFont",
    # Solo se consultan si i.normalizadoFont no aparece dentro de la fila <tr>.
    "contenedores_detalle": (
        ".card",
        ".panel",
        ".detalle-cliente",
        '[class*="detail" i]',
        '[class*="ficha" i]',
    ),
}


@dataclass(slots=True)
class OpcionesEstadoCliente:
    """Parámetros de ejecución desacoplados del CLI o interfaz gráfica."""

    modo: str = "api"
    tamano_lote: int = 50
    ignorar_ssl: bool = False
    caso: str | None = None
    pausa: float = 0.0
    max_errores: int = 5
    timeout_ms: int = 10000
    api_timeout_ms: int = 30000
    login_manual: bool = False
    ruta_perfil: Path | None = None


@dataclass(slots=True)
class ResumenProcesamiento:
    """Resumen cuantitativo de una corrida de verificación."""

    total: int
    procesados: int
    conteos: dict[str, int] = field(default_factory=dict)
    detenido_por_errores: bool = False
    cancelado: bool = False
    duracion_s: float = 0.0


def formatear_tiempo(segundos: float) -> str:
    """Formatea segundos como HH:MM:SS."""
    return time.strftime("%H:%M:%S", time.gmtime(max(0, int(segundos))))


def extraer_texto_aria_describedby(
    aria_describedby: str | None,
    resolver_por_id: Callable[[str], str | None],
) -> str:
    """Resuelve los IDs de aria-describedby y concatena sus textos no vacíos."""
    if not aria_describedby:
        return ""
    partes: list[str] = []
    for element_id in aria_describedby.split():
        texto = resolver_por_id(element_id)
        if texto is not None:
            limpio = texto.strip()
            if limpio:
                partes.append(limpio)
    return " ".join(partes)


def extraer_tooltip_crudo(
    atributos: dict[str, str | None],
    resolver_por_id: Callable[[str], str | None],
    *,
    preferir_aria: bool = True,
) -> str:
    """Extrae el texto del tooltip combinando aria-describedby y mattooltip."""
    texto_aria = extraer_texto_aria_describedby(
        atributos.get("aria-describedby"),
        resolver_por_id,
    )
    texto_attr = (atributos.get("mattooltip") or "").strip()

    if preferir_aria:
        return texto_aria or texto_attr
    return texto_attr or texto_aria


def clasificar_vinculacion(estados_iconos: Sequence[str | None]) -> str:
    """Aplica el criterio conservador de ADR 0002 sobre los candados de la fila."""
    if not estados_iconos:
        return "REVISAR (no se pudo leer)"

    limpios = [(valor or "").strip() for valor in estados_iconos]
    no_vacios = {valor for valor in limpios if valor}

    if not no_vacios:
        return "REVISAR (no se pudo leer)"
    if any(not valor for valor in limpios) or len(no_vacios) > 1:
        return "REVISAR (estados mezclados)"

    unico = next(iter(no_vacios))
    if unico == "Cliente Desvinculado":
        return "DESVINCULADO"
    if unico == "Cliente Vinculado":
        return "VINCULADO"
    return "REVISAR (estado desconocido)"


def clasificar_estado_intranet(textos_iconos: Sequence[str | None]) -> str:
    """Devuelve el texto crudo de i.normalizadoFont o marca ambigüedad."""
    unicos: list[str] = []
    for valor in textos_iconos:
        limpio = (valor or "").strip()
        if limpio and limpio not in unicos:
            unicos.append(limpio)

    if not unicos:
        return "NO_DISPONIBLE"
    if len(unicos) == 1:
        return unicos[0]
    return "REVISAR (estados intranet mezclados)"


def _leer_tooltips_locator(
    locator_iconos: Any,
    resolver_por_id: Callable[[str], str | None],
    *,
    preferir_aria: bool,
) -> list[str]:
    """Lee el texto de tooltip de todos los elementos de un locator."""
    total = locator_iconos.count()
    resultados: list[str] = []
    for idx in range(total):
        el = locator_iconos.nth(idx)
        atributos = {
            "aria-describedby": el.get_attribute("aria-describedby"),
            "mattooltip": el.get_attribute("mattooltip"),
        }
        resultados.append(
            extraer_tooltip_crudo(atributos, resolver_por_id, preferir_aria=preferir_aria)
        )
    return resultados


def _buscar_estado_intranet_en_detalle(
    pagina: Any,
    patron_id: re.Pattern[str],
    selectores: dict[str, Any],
    resolver_por_id: Callable[[str], str | None],
) -> str:
    """Busca i.normalizadoFont solo en un panel de detalle inequívocamente ligado al ID."""
    candidatos_validos: list[Any] = []
    for selector_cont in selectores["contenedores_detalle"]:
        contenedores = pagina.locator(selector_cont).filter(has_text=patron_id)
        try:
            total = contenedores.count()
        except Exception:
            continue
        for idx in range(total):
            cont = contenedores.nth(idx)
            # Evita contenedores generales que envuelven la tabla completa
            try:
                if cont.locator("table").count() > 0:
                    continue
                if cont.locator(selectores["icono_normalizado"]).count() > 0:
                    candidatos_validos.append(cont)
            except Exception:
                continue

    if not candidatos_validos:
        return "NO_DISPONIBLE"
    if len(candidatos_validos) > 1:
        return "REVISAR"

    iconos = candidatos_validos[0].locator(selectores["icono_normalizado"])
    textos = _leer_tooltips_locator(iconos, resolver_por_id, preferir_aria=True)
    return clasificar_estado_intranet(textos)


def consultar_cliente_pagina(
    pagina: Any,
    id_cliente: str,
    *,
    selectores: dict[str, Any] = SELECTORES_ESTADO_CLIENTE,
    timeout_ms: int = 10000,
) -> tuple[str, str, bool]:
    """Busca un ID por DOM (modo fallback) y devuelve (estado, estado_intranet, hubo_error_lectura)."""
    pagina.fill(selectores["campo_id"], id_cliente)
    pagina.click(selectores["boton_buscar"])

    patron_id = re.compile(rf"^\s*{re.escape(id_cliente)}\s*$")
    celda = pagina.locator("td", has_text=patron_id)
    filas = pagina.locator("tr").filter(has=celda)
    filas.locator(selectores["icono_vinculado"]).first.wait_for(timeout=timeout_ms)
    pagina.wait_for_timeout(300)

    cantidad_filas = filas.count()
    if cantidad_filas == 0:
        return "REVISAR (no se pudo leer)", "NO_DISPONIBLE", True
    if cantidad_filas > 1:
        return "REVISAR (múltiples filas)", "REVISAR", False

    fila = filas.first

    def resolver_por_id(element_id: str) -> str | None:
        return pagina.evaluate(
            "(eid) => { const el = document.getElementById(eid); return el ? el.textContent : null; }",
            element_id,
        )

    iconos_vinc = fila.locator(selectores["icono_vinculado"])
    textos_vinc = _leer_tooltips_locator(iconos_vinc, resolver_por_id, preferir_aria=False)
    estado = clasificar_vinculacion(textos_vinc)

    iconos_norm = fila.locator(selectores["icono_normalizado"])
    if iconos_norm.count() > 0:
        textos_norm = _leer_tooltips_locator(iconos_norm, resolver_por_id, preferir_aria=True)
        estado_intranet = clasificar_estado_intranet(textos_norm)
    else:
        estado_intranet = _buscar_estado_intranet_en_detalle(
            pagina,
            patron_id,
            selectores,
            resolver_por_id,
        )

    return estado, estado_intranet, False


def _notificar_item(
    fila: dict[str, str],
    *,
    indice: int,
    total: int,
    inicio: float,
    conteos: dict[str, int],
    on_result: Callable[[dict[str, Any]], None] | None,
    on_progress: Callable[[dict[str, Any]], None] | None,
) -> None:
    """Registra una fila, actualiza conteos y emite el evento de progreso."""
    if on_result is not None:
        on_result(fila)

    estado = fila["estado"]
    conteos[estado] = conteos.get(estado, 0) + 1

    transcurrido = time.time() - inicio
    promedio = transcurrido / indice
    eta = promedio * (total - indice)

    if on_progress is not None:
        on_progress(
            {
                "indice": indice,
                "total": total,
                "porcentaje": indice / total if total else 1.0,
                "id": fila["id"],
                "estado": estado,
                "estado_intranet": fila["estado_intranet"],
                "normalizado": fila.get("normalizado", ""),
                "transcurrido": transcurrido,
                "eta": eta,
            }
        )


def _ejecutar_modo_dom(
    pagina: Any,
    clientes: Sequence[str],
    opciones: OpcionesEstadoCliente,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_result: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: Any | None = None,
    notificar_fn: Callable[[str], None] = print,
) -> ResumenProcesamiento:
    """Ejecuta verificación uno a uno leyendo el DOM (fallback legacy)."""
    notificar_fn(
        "Aviso: --modo dom es un fallback de compatibilidad; i.normalizadoFont puede mostrar "
        "'Cliente Normalizado' en lugar del estado real devuelto por la API."
    )
    total = len(clientes)
    conteos: dict[str, int] = {}
    errores_seguidos = 0
    procesados = 0
    detenido_por_errores = False
    cancelado = False
    inicio = time.time()

    for indice, id_cliente in enumerate(clientes, start=1):
        if cancel_event is not None and cancel_event.is_set():
            cancelado = True
            break

        detalle = "modo_dom"
        try:
            estado, estado_intranet, error_lectura = consultar_cliente_pagina(
                pagina,
                id_cliente,
                timeout_ms=opciones.timeout_ms,
            )
            if error_lectura:
                errores_seguidos += 1
            else:
                errores_seguidos = 0
        except Exception as exc:
            estado = "REVISAR (no se pudo leer)"
            estado_intranet = "NO_DISPONIBLE"
            detalle = f"modo_dom: {str(exc).splitlines()[0][:120]}"
            errores_seguidos += 1

        fila = construir_fila_resultado(
            id_cliente,
            caso=opciones.caso,
            estado=estado,
            estado_intranet=estado_intranet,
            detalle=detalle,
        )
        procesados += 1
        _notificar_item(
            fila,
            indice=procesados,
            total=total,
            inicio=inicio,
            conteos=conteos,
            on_result=on_result,
            on_progress=on_progress,
        )

        if opciones.max_errores > 0 and errores_seguidos >= opciones.max_errores:
            detenido_por_errores = True
            break

        if opciones.pausa > 0 and indice < total:
            time.sleep(opciones.pausa)

    return ResumenProcesamiento(
        total=total,
        procesados=procesados,
        conteos=conteos,
        detenido_por_errores=detenido_por_errores,
        cancelado=cancelado,
        duracion_s=time.time() - inicio,
    )


def _ejecutar_modo_api(
    contexto: Any,
    pagina: Any,
    clientes: Sequence[str],
    config_normalizer: dict[str, Any],
    opciones: OpcionesEstadoCliente,
    captura: CapturaCredencialesApi,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_result: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: Any | None = None,
    input_fn: Callable[[str], str] = input,
    notificar_fn: Callable[[str], None] = print,
) -> ResumenProcesamiento:
    """Consulta clientes en lotes usando el endpoint JSON interno y token en memoria."""
    total = len(clientes)
    lotes = dividir_en_lotes(clientes, opciones.tamano_lote)
    conteos: dict[str, int] = {}
    errores_seguidos = 0
    procesados = 0
    detenido_por_errores = False
    cancelado = False
    inicio = time.time()

    for idx_lote, lote in enumerate(lotes):
        if cancel_event is not None and cancel_event.is_set():
            cancelado = True
            break

        id_disparador = lote[0]

        def obtener_credenciales() -> tuple[str, str]:
            return captura.asegurar_captura(
                pagina,
                id_disparador,
                timeout_ms=opciones.timeout_ms,
            )

        def reautenticar() -> tuple[str, str]:
            token_anterior = captura.token
            captura.invalidar_token()
            _limpiar_sesion_normalizer(
                pagina,
                config_normalizer,
                notificar_fn=notificar_fn,
            )
            pagina.reload(wait_until="domcontentloaded")
            preparar_sesion_pagina(
                pagina,
                config_normalizer,
                login_manual=opciones.login_manual,
                input_fn=input_fn,
                notificar_fn=notificar_fn,
            )
            endpoint_nuevo, token_nuevo = captura.asegurar_captura(
                pagina,
                id_disparador,
                timeout_ms=opciones.timeout_ms,
            )
            if token_anterior and token_nuevo == token_anterior:
                notificar_fn(
                    "Advertencia: tras reautenticar se recapturó el mismo token de sesión."
                )
            return endpoint_nuevo, token_nuevo

        try:
            registros = consultar_lote_con_resiliencia(
                lote,
                obtener_credenciales=obtener_credenciales,
                reautenticar=reautenticar,
                request_context=contexto.request,
                timeout_ms=opciones.api_timeout_ms,
                notificar_fn=notificar_fn,
            )
            filas_lote = parsear_respuesta_lote(lote, registros, caso=opciones.caso)
            errores_seguidos = 0
        except Exception as exc:
            motivo = str(exc).splitlines()[0][:180]
            notificar_fn(f"Error al consultar lote de {len(lote)} clientes: {motivo}")
            filas_lote = [
                construir_fila_resultado(
                    cid,
                    caso=opciones.caso,
                    estado="REVISAR (no se pudo leer)",
                    estado_intranet="NO_DISPONIBLE",
                    detalle=motivo,
                )
                for cid in lote
            ]
            errores_seguidos += 1

        for fila in filas_lote:
            procesados += 1
            _notificar_item(
                fila,
                indice=procesados,
                total=total,
                inicio=inicio,
                conteos=conteos,
                on_result=on_result,
                on_progress=on_progress,
            )

        if opciones.max_errores > 0 and errores_seguidos >= opciones.max_errores:
            detenido_por_errores = True
            break

        if opciones.pausa > 0 and idx_lote + 1 < len(lotes):
            time.sleep(opciones.pausa)

    return ResumenProcesamiento(
        total=total,
        procesados=procesados,
        conteos=conteos,
        detenido_por_errores=detenido_por_errores,
        cancelado=cancelado,
        duracion_s=time.time() - inicio,
    )


def _desempaquetar_contexto_y_pagina(recurso: Any) -> tuple[Any, Any]:
    """Permite que page_factory en tests devuelva solo pagina o (contexto, pagina)."""
    if isinstance(recurso, tuple) and len(recurso) == 2:
        return recurso[0], recurso[1]
    return getattr(recurso, "context", None), recurso


def procesar_clientes(
    clientes: Sequence[str],
    config: dict[str, Any],
    opciones: OpcionesEstadoCliente | None = None,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_result: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: Any | None = None,
    page_factory: Any | None = None,
    input_fn: Callable[[str], str] = input,
    notificar_fn: Callable[[str], None] = print,
) -> ResumenProcesamiento:
    """Ejecuta la verificación completa de clientes desacoplada del CLI."""
    opts = opciones or OpcionesEstadoCliente()
    lista_clientes = list(clientes)
    if not lista_clientes:
        return ResumenProcesamiento(total=0, procesados=0)

    config_normalizer = config.get("normalizer", {}) if isinstance(config, dict) else {}

    def _correr(contexto: Any, pagina: Any) -> ResumenProcesamiento:
        captura = CapturaCredencialesApi(str(config_normalizer.get("api_url", "")))
        if opts.modo == "api":
            captura.instalar_en_pagina(pagina)

        preparar_sesion_pagina(
            pagina,
            config_normalizer,
            login_manual=opts.login_manual,
            input_fn=input_fn,
            notificar_fn=notificar_fn,
        )

        if opts.modo == "dom":
            return _ejecutar_modo_dom(
                pagina,
                lista_clientes,
                opts,
                on_progress=on_progress,
                on_result=on_result,
                cancel_event=cancel_event,
                notificar_fn=notificar_fn,
            )

        return _ejecutar_modo_api(
            contexto,
            pagina,
            lista_clientes,
            config_normalizer,
            opts,
            captura,
            on_progress=on_progress,
            on_result=on_result,
            cancel_event=cancel_event,
            input_fn=input_fn,
            notificar_fn=notificar_fn,
        )

    if page_factory is not None:
        with page_factory() as recurso:
            contexto, pagina = _desempaquetar_contexto_y_pagina(recurso)
            return _correr(contexto, pagina)

    with abrir_sesion_chrome(
        ruta_perfil=opts.ruta_perfil,
        headless=False,
        ignore_https_errors=opts.ignorar_ssl,
    ) as (contexto, pagina):
        return _correr(contexto, pagina)
