"""Cliente por lotes, captura en memoria y parser conservador de la API de Normalizer."""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Sequence
from urllib.parse import urlsplit, urlunsplit

from epe_tools.fuentes import COLUMNAS_SALIDA

DEFAULT_BACKOFF_DELAYS = (1.5, 3.0, 6.0)
SELECTOR_BUSCADOR = 'input[formcontrolname="fsClientId"]'
SELECTOR_BOTON_BUSCAR = "#btnBuscar"


class SesionApiVencidaError(RuntimeError):
    """Indica que el token o sesión expiró (401/403 o respuesta HTML en lugar de JSON)."""


class ErrorTransitorioApi(RuntimeError):
    """Error temporal de red, timeout, 429 o 5xx susceptible de reintento."""


class ErrorPermanenteApi(RuntimeError):
    """Error de solicitud/respuesta no recuperable con reintento simple (p. ej. 400)."""


class ApiNoCapturadaError(RuntimeError):
    """No se pudo capturar la URL de la API o el header authorization desde el navegador."""


def limpiar_texto(valor: Any) -> str:
    """Convierte a string limpio con .strip(), devolviendo '' si es None."""
    if valor is None:
        return ""
    return str(valor).strip()


def dividir_en_lotes(ids: Sequence[str], tamano_lote: int) -> list[list[str]]:
    """Divide una secuencia de IDs en lotes de tamaño fijo."""
    if tamano_lote < 1:
        raise ValueError("El tamaño de lote debe ser mayor o igual a 1.")
    lista = list(ids)
    return [lista[i : i + tamano_lote] for i in range(0, len(lista), tamano_lote)]


def extraer_endpoint_base(url: str) -> str:
    """Quita query string y fragmento para conservar la URL base del endpoint."""
    partes = urlsplit(url.strip())
    return urlunsplit((partes.scheme, partes.netloc, partes.path, "", ""))


def es_peticion_clientes(url: str) -> bool:
    """Indica si una URL saliente corresponde a la consulta de clientes por fsClientIds."""
    partes = urlsplit(url)
    return "fsClientIds=" in partes.query


class CapturaCredencialesApi:
    """Captura en memoria (sin persistir en disco) la URL de API y el header authorization."""

    def __init__(self, api_url_configurada: str = "") -> None:
        self.api_url_fija = extraer_endpoint_base(api_url_configurada) if api_url_configurada.strip() else ""
        self.endpoint_url: str = self.api_url_fija
        self.token: str | None = None
        self._listener_instalado = False

    def instalar_en_pagina(self, pagina: Any) -> None:
        """Suscribe un interceptor liviano a las peticiones salientes del navegador."""
        if self._listener_instalado:
            return

        def on_request(request: Any) -> None:
            try:
                url = request.url
                if not es_peticion_clientes(url):
                    return
                auth = request.header_value("authorization")
                if not auth:
                    return
                self.token = str(auth).strip()
                if not self.api_url_fija:
                    self.endpoint_url = extraer_endpoint_base(url)
            except Exception:
                return

        pagina.on("request", on_request)
        self._listener_instalado = True

    def lista(self) -> bool:
        """Indica si ya se cuenta con endpoint y token listos en memoria."""
        return bool(self.endpoint_url and self.token)

    def invalidar_token(self) -> None:
        """Descarta el token en memoria manteniendo la URL configurada o descubierta."""
        self.token = None

    def asegurar_captura(
        self,
        pagina: Any,
        id_disparador: str,
        *,
        timeout_ms: int = 10000,
    ) -> tuple[str, str]:
        """Devuelve (endpoint_url, token), disparando una búsqueda única si aún falta."""
        self.instalar_en_pagina(pagina)
        if self.lista():
            return self.endpoint_url, str(self.token)

        pagina.fill(SELECTOR_BUSCADOR, id_disparador)
        pagina.click(SELECTOR_BOTON_BUSCAR)

        transcurrido = 0
        paso_ms = 200
        while transcurrido < timeout_ms:
            if self.lista():
                return self.endpoint_url, str(self.token)
            pagina.wait_for_timeout(paso_ms)
            transcurrido += paso_ms

        raise ApiNoCapturadaError(
            "No se capturó una petición con fsClientIds= y header authorization tras buscar el ID inicial."
        )


def construir_fila_resultado(
    id_cliente: str,
    *,
    caso: str | None = None,
    estado: str = "",
    estado_intranet: str = "",
    normalizado: str = "",
    sucursal: str = "",
    area: str = "",
    distrito: str = "",
    distrito_id: str = "",
    calle: str = "",
    altura: str = "",
    detalle: str = "",
) -> dict[str, str]:
    """Construye una fila con todas las columnas definidas y sin datos personales."""
    fila = {
        "id": id_cliente,
        "caso": limpiar_texto(caso),
        "estado": estado,
        "estado_intranet": estado_intranet,
        "normalizado": normalizado,
        "sucursal": sucursal,
        "area": area,
        "distrito": distrito,
        "distrito_id": distrito_id,
        "calle": calle,
        "altura": altura,
        "detalle": detalle,
    }
    return {col: fila[col] for col in COLUMNAS_SALIDA}


def parsear_registro_api(
    registro: dict[str, Any],
    *,
    caso: str | None = None,
) -> dict[str, str]:
    """Convierte un objeto JSON de la API a una fila normalizada y sin PII."""
    cid = limpiar_texto(registro.get("fsClientId"))
    vinc_raw = limpiar_texto(registro.get("vinculado"))
    vinc_upper = vinc_raw.upper()

    if vinc_upper == "SI":
        estado = "VINCULADO"
        detalle = ""
    elif vinc_upper == "NO":
        estado = "DESVINCULADO"
        detalle = ""
    else:
        etiqueta = vinc_raw or "VACIO"
        estado = f"REVISAR (vinculacion inesperada: {etiqueta})"
        detalle = f"Valor recibido en vinculado: {etiqueta}"

    estado_intranet = limpiar_texto(registro.get("estado")) or "NO_DISPONIBLE"
    altura = limpiar_texto(registro.get("streetNumber")) or limpiar_texto(registro.get("numero"))

    return construir_fila_resultado(
        cid,
        caso=caso,
        estado=estado,
        estado_intranet=estado_intranet,
        normalizado=limpiar_texto(registro.get("normalizado")),
        sucursal=limpiar_texto(registro.get("sucursal")),
        area=limpiar_texto(registro.get("area")),
        distrito=limpiar_texto(registro.get("distrito")),
        distrito_id=limpiar_texto(registro.get("distritoId")),
        calle=limpiar_texto(registro.get("streetName")),
        altura=altura,
        detalle=detalle,
    )


def parsear_respuesta_lote(
    lote: Sequence[str],
    registros: Sequence[dict[str, Any]],
    *,
    caso: str | None = None,
) -> list[dict[str, str]]:
    """Empareja los registros devueltos por fsClientId sin asumir orden y aplicando criterio conservador."""
    por_id: dict[str, list[dict[str, Any]]] = {}
    for registro in registros:
        if not isinstance(registro, dict):
            continue
        cid = limpiar_texto(registro.get("fsClientId"))
        if cid:
            por_id.setdefault(cid, []).append(registro)

    filas: list[dict[str, str]] = []
    for id_esperado in lote:
        encontrados = por_id.get(id_esperado, [])
        if not encontrados:
            filas.append(
                construir_fila_resultado(
                    id_esperado,
                    caso=caso,
                    estado="REVISAR (no devuelto por API)",
                    estado_intranet="NO_DISPONIBLE",
                    detalle="ID ausente en respuesta de API",
                )
            )
            continue

        normalizados = [parsear_registro_api(reg, caso=caso) for reg in encontrados]
        if len(normalizados) > 1:
            huellas = {tuple(sorted(item.items())) for item in normalizados}
            if len(huellas) > 1:
                filas.append(
                    construir_fila_resultado(
                        id_esperado,
                        caso=caso,
                        estado="REVISAR (duplicado en API)",
                        estado_intranet="REVISAR",
                        detalle=f"Registros duplicados con datos distintos ({len(normalizados)})",
                    )
                )
                continue

        filas.append(normalizados[0])

    return filas


def parsear_respuesta_http(status: int, texto: str) -> list[dict[str, Any]]:
    """Valida el código HTTP y decodifica el array JSON, detectando sesión vencida."""
    fragmento = texto.strip()[:160].replace("\n", " ")

    if status in (401, 403):
        raise SesionApiVencidaError(f"HTTP {status} al consultar API (token vencido o no autorizado).")

    if status == 429 or status >= 500:
        raise ErrorTransitorioApi(f"HTTP {status} del servidor: {fragmento}")

    if status >= 400:
        raise ErrorPermanenteApi(
            f"HTTP {status} al consultar API (posible rechazo de parámetros como distritos= vacío): {fragmento}"
        )

    if status < 200 or status >= 300:
        raise ErrorTransitorioApi(f"Código HTTP inesperado {status}: {fragmento}")

    try:
        datos = json.loads(texto)
    except json.JSONDecodeError as exc:
        raise SesionApiVencidaError(
            f"Respuesta HTTP {status} no es JSON válido (posible sesión vencida o HTML de login)."
        ) from exc

    if not isinstance(datos, list):
        raise ErrorPermanenteApi("La respuesta JSON de la API no tiene formato de lista.")

    return datos


def consultar_lote_api(
    request_context: Any,
    endpoint_url: str,
    token: str,
    lote: Sequence[str],
    *,
    timeout_ms: int = 30000,
) -> list[dict[str, Any]]:
    """Ejecuta el GET por lotes contra la API usando context.request.get."""
    try:
        respuesta = request_context.get(
            endpoint_url,
            params={
                "fsClientIds": ",".join(lote),
                "meterIds": "",
                "prf": "",
                "distritos": "",
            },
            headers={
                "accept": "application/json, text/plain, */*",
                "authorization": token,
            },
            timeout=timeout_ms,
        )
    except Exception as exc:
        raise ErrorTransitorioApi(f"Error de red o timeout al consultar lote: {exc}") from exc

    status = int(respuesta.status)
    texto = respuesta.text()
    return parsear_respuesta_http(status, texto)


def consultar_lote_con_resiliencia(
    lote: Sequence[str],
    *,
    obtener_credenciales: Callable[[], tuple[str, str]],
    reautenticar: Callable[[], tuple[str, str]],
    request_context: Any,
    timeout_ms: int = 30000,
    backoff_delays: Sequence[float] = DEFAULT_BACKOFF_DELAYS,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_reauth: int = 2,
    notificar_fn: Callable[[str], None] = print,
) -> list[dict[str, Any]]:
    """Consulta un lote manejando renovación de token (401/403/HTML) y backoff ante errores 5xx/red."""
    endpoint_url, token = obtener_credenciales()
    reauth_usados = 0
    intento_transitorio = 0

    while True:
        try:
            return consultar_lote_api(
                request_context,
                endpoint_url,
                token,
                lote,
                timeout_ms=timeout_ms,
            )
        except SesionApiVencidaError as exc:
            if reauth_usados >= max_reauth:
                raise
            reauth_usados += 1
            notificar_fn(f"{exc} Reautenticando para capturar un token nuevo...")
            endpoint_url, token = reautenticar()
        except ErrorTransitorioApi as exc:
            if intento_transitorio >= len(backoff_delays):
                raise
            espera = backoff_delays[intento_transitorio]
            intento_transitorio += 1
            notificar_fn(
                f"{exc}. Reintentando lote en {espera:.1f}s "
                f"(intento {intento_transitorio}/{len(backoff_delays)})..."
            )
            sleep_fn(espera)
