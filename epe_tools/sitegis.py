"""Cliente SiteGIS/CROMO por API interna en sesión, con criterio ADR 0002 y resiliencia."""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from epe_tools.estado_cliente import ResumenProcesamiento, formatear_tiempo
from epe_tools.navegador import NavegadorCerrado, abrir_sesion_chrome, preparar_sesion_pagina
from epe_tools.normalizer_api import dividir_en_lotes
from epe_tools.reportes import sanear_mensaje

COLUMNAS_MAPA: tuple[str, ...] = (
    "id",
    "estado",
    "id_sucursal",
    "sucursal",
    "id_area",
    "area_tecnica",
    "id_distrito",
    "distrito",
    "ficha_id_sucursal",
    "ficha_id_area",
    "ficha_id_distrito",
    "ficha_distrito",
    "coincide_distrito",
    "area_completa",
)

DEFAULT_BACKOFF_DELAYS: tuple[float, ...] = (1.5, 3.0, 6.0)
RE_HTML = re.compile(r"^\s*(?:<!doctype|<html\b)", re.IGNORECASE)

METODO_INDIVIDUAL = "individual"
METODO_LOTE = "lote"
METODOS = (METODO_INDIVIDUAL, METODO_LOTE)
METODO_POR_DEFECTO = METODO_INDIVIDUAL  # hasta validar "lote" contra datos reales (ADR 0014)
TAMANO_LOTE_CLIENT = 50
LIMITE_REGISTROS_LOTE = 500
MIN_SIMULTANEAS = 1
MAX_SIMULTANEAS = 4
TIMEOUT_MAPA_MS = 30000
MENSAJE_CHROME_CERRADO = (
    "Se cerró Chrome durante SiteGIS (TargetClosedError). Lo ya consultado quedó guardado."
)
# /client devuelve teléfonos, correo y otros datos personales: solo estos campos salen del navegador
CAMPOS_CLIENT = ("id", "vinculacion", "area1_id", "area2_id", "area3_id", "area3", "suministroId")


class SesionSiteGisVencidaError(RuntimeError):
    """La sesión de SiteGIS caducó (401/403, redirect o HTML inesperado en lugar de JSON/JS)."""


class ErrorTransitorioSiteGis(RuntimeError):
    """Error temporal de red, timeout, 429 o 5xx susceptible de backoff."""


@dataclass(slots=True)
class OpcionesSiteGis:
    """Parámetros de ejecución para consultar SiteGIS/CROMO."""

    pausa: float = 0.1
    max_errores: int = 5
    backoff_delays: tuple[float, ...] = DEFAULT_BACKOFF_DELAYS
    jitter_max: float = 0.4
    login_manual: bool = False
    ignorar_ssl: bool = False
    ruta_perfil: Path | None = None
    metodo: str | None = None  # None: sitegis.metodo de la configuración local
    simultaneas: int | None = None  # None: sitegis.simultaneas; solo aplica al método "lote"


def recortar_registro(registro: Any) -> Any:
    """Deja solo los campos que alimentan las 14 columnas; descarta los datos personales."""
    if not isinstance(registro, dict):
        return None
    return {campo: registro[campo] for campo in CAMPOS_CLIENT if campo in registro}


def recortar_payload(payload: Any) -> Any:
    """Recorta los registros que traiga una respuesta del navegador."""
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        return {"records": [recortar_registro(r) for r in payload["records"]]}
    return payload


def agrupar_registros_lote(
    lote: Sequence[str], respuesta: Any, limite: int = LIMITE_REGISTROS_LOTE
) -> dict[str, list[dict[str, Any]]]:
    """Reparte por ID la respuesta de /client por lote.

    Ante cualquier duda (cortada, sin total, estado distinto de éxito o registros de otros
    clientes) devuelve {} o deja el ID afuera, para que se consulte individualmente.
    """
    if not isinstance(respuesta, dict) or respuesta.get("status") not in (None, "success"):
        return {}
    registros, total = respuesta.get("records"), respuesta.get("total")
    if not isinstance(registros, list) or not isinstance(total, int):
        return {}
    if total != len(registros) or len(registros) >= limite:
        return {}
    pedidos = set(lote)
    por_id: dict[str, list[dict[str, Any]]] = {}
    for registro in registros:
        if not isinstance(registro, dict):
            return {}
        cid = str(registro.get("id", "")).strip()
        if cid not in pedidos:
            return {}
        por_id.setdefault(cid, []).append(recortar_registro(registro))
    return por_id


def resolver_metodo(
    pedido: str | None, config_sitegis: dict[str, Any], notificar_fn: Callable[[str], None]
) -> str:
    """Método pedido, o el de la configuración local. No muestra el valor configurado."""
    valor = str(pedido or config_sitegis.get("metodo") or "").strip().lower()
    if not valor:
        return METODO_POR_DEFECTO
    if valor in METODOS:
        return valor
    notificar_fn(f"sitegis.metodo no reconocido; se usa '{METODO_POR_DEFECTO}'.")
    return METODO_POR_DEFECTO


def resolver_simultaneas(
    pedidas: int | None, config_sitegis: dict[str, Any], notificar_fn: Callable[[str], None]
) -> int:
    """Consultas simultáneas entre 1 y 4; 1 si no se configuró o el valor no es un entero."""
    valor = pedidas if pedidas is not None else config_sitegis.get("simultaneas")
    if valor is None or str(valor).strip() == "":
        return MIN_SIMULTANEAS
    try:
        numero = int(str(valor).strip())
    except ValueError:
        notificar_fn("sitegis.simultaneas no es un número entero; se usa 1.")
        return MIN_SIMULTANEAS
    acotado = min(MAX_SIMULTANEAS, max(MIN_SIMULTANEAS, numero))
    if acotado != numero:
        notificar_fn(f"sitegis.simultaneas fuera del rango 1-4; se usa {acotado}.")
    return acotado


def es_navegador_cerrado(exc: BaseException) -> bool:
    """Indica si el error se debe a que se cerró la pestaña o Chrome."""
    if isinstance(exc, NavegadorCerrado) or type(exc).__name__ == "TargetClosedError":
        return True
    mensaje = str(exc)
    return any(
        texto in mensaje
        for texto in ("Target page, context or browser has been closed", "Target closed", "TargetClosedError")
    )


def motivo_seguro(exc: BaseException) -> str:
    """Motivo apto para el CSV y los avisos: nunca repite texto desconocido ni URLs."""
    mensaje = str(exc)
    if "HTTP_ERROR:" in mensaje:
        mensaje = mensaje[mensaje.index("HTTP_ERROR:") :]
    elif not isinstance(exc, (SesionSiteGisVencidaError, ErrorTransitorioSiteGis)):
        return type(exc).__name__
    # Tampoco direcciones sin protocolo (//servidor/...)
    return re.sub(r"(?<!:)//[^\s/]+", "//<servidor>", sanear_mensaje(mensaje))


def limpiar_id_ficha(valor: Any) -> str:
    """Normaliza IDs administrativos de ficha tratando '0' y None como vacío."""
    if valor is None:
        return ""
    texto = str(valor).strip()
    return "" if texto in ("", "0") else texto


def es_respuesta_html(texto: str) -> bool:
    """Detecta si una respuesta de texto corresponde a HTML de login/error."""
    return bool(RE_HTML.search(texto or ""))


def es_fila_sitegis_reintentable(fila: dict[str, str]) -> bool:
    """Indica si una fila de resultados_mapa.csv debe limpiarse y reintentarse al reanudar."""
    estado = (fila.get("estado") or "").strip()
    area_completa = (fila.get("area_completa") or "").strip()
    return (
        estado.startswith("ERROR")
        or estado == "REVISAR (no se pudo leer)"
        or area_completa == "SIN AREA EN COORDENADAS"
    )


def construir_fila_mapa(
    id_cliente: str,
    *,
    estado: str,
    id_sucursal: str = "",
    sucursal: str = "",
    id_area: str = "",
    area_tecnica: str = "",
    id_distrito: str = "",
    distrito: str = "",
    ficha_id_sucursal: str = "",
    ficha_id_area: str = "",
    ficha_id_distrito: str = "",
    ficha_distrito: str = "",
    coincide_distrito: str = "",
    area_completa: str = "",
) -> dict[str, str]:
    """Construye una fila con exactamente las 14 columnas esperadas por calcular_alturas.py."""
    fila = {
        "id": str(id_cliente).strip(),
        "estado": estado,
        "id_sucursal": str(id_sucursal),
        "sucursal": str(sucursal),
        "id_area": str(id_area),
        "area_tecnica": str(area_tecnica),
        "id_distrito": str(id_distrito),
        "distrito": str(distrito),
        "ficha_id_sucursal": str(ficha_id_sucursal),
        "ficha_id_area": str(ficha_id_area),
        "ficha_id_distrito": str(ficha_id_distrito),
        "ficha_distrito": str(ficha_distrito),
        "coincide_distrito": str(coincide_distrito),
        "area_completa": str(area_completa),
    }
    return {col: fila[col] for col in COLUMNAS_MAPA}


def evaluar_registros_client(
    id_cliente: str,
    data_client: dict[str, Any],
) -> tuple[str, dict[str, str], dict[str, Any] | None]:
    """Aplica el criterio conservador de ADR 0002 sobre los registros devueltos por /client."""
    id_objetivo = str(id_cliente).strip()
    registros = data_client.get("records") if isinstance(data_client, dict) else None
    if not isinstance(registros, list) or len(registros) == 0:
        return "REVISAR (no encontrado)", {}, None

    coincidentes = [
        reg
        for reg in registros
        if isinstance(reg, dict) and str(reg.get("id", "")).strip() == id_objetivo
    ]
    if not coincidentes:
        return "REVISAR (id distinto en respuesta)", {}, None

    huellas = {
        (
            "" if reg.get("vinculacion") is None else str(reg.get("vinculacion")).strip(),
            limpiar_id_ficha(reg.get("area1_id")),
            limpiar_id_ficha(reg.get("area2_id")),
            limpiar_id_ficha(reg.get("area3_id")),
            "" if reg.get("area3") is None else str(reg.get("area3")).strip(),
            "" if reg.get("suministroId") is None else str(reg.get("suministroId")).strip(),
        )
        for reg in coincidentes
    }
    if len(huellas) > 1:
        return "REVISAR (múltiples registros ambiguos)", {}, None

    registro = coincidentes[0]
    ficha = {
        "ficha_id_sucursal": limpiar_id_ficha(registro.get("area1_id")),
        "ficha_id_area": limpiar_id_ficha(registro.get("area2_id")),
        "ficha_id_distrito": limpiar_id_ficha(registro.get("area3_id")),
        "ficha_distrito": "" if registro.get("area3") is None else str(registro.get("area3")).strip(),
    }

    vinc_raw = "" if registro.get("vinculacion") is None else str(registro.get("vinculacion")).strip()
    if vinc_raw == "1":
        return "VINCULADO", ficha, registro
    if vinc_raw == "0":
        return "DESVINCULADO", ficha, registro

    etiqueta = vinc_raw or "VACIO"
    return f"REVISAR (vinculacion inesperada: {etiqueta})", ficha, registro


def normalizar_resultado_sitegis(id_cliente: str, payload: dict[str, Any]) -> dict[str, str]:
    """Convierte el payload devuelto por JS a una fila válida de 14 columnas."""
    if "records" in payload:
        estado_client, ficha, _ = evaluar_registros_client(id_cliente, payload)
        return construir_fila_mapa(
            id_cliente,
            estado=estado_client,
            **ficha,
        )

    return construir_fila_mapa(
        id_cliente,
        estado=str(payload.get("estado") or "REVISAR (no se pudo leer)"),
        id_sucursal=str(payload.get("id_sucursal") or ""),
        sucursal=str(payload.get("sucursal") or ""),
        id_area=str(payload.get("id_area") or ""),
        area_tecnica=str(payload.get("area_tecnica") or ""),
        id_distrito=str(payload.get("id_distrito") or ""),
        distrito=str(payload.get("distrito") or ""),
        ficha_id_sucursal=str(payload.get("ficha_id_sucursal") or ""),
        ficha_id_area=str(payload.get("ficha_id_area") or ""),
        ficha_id_distrito=str(payload.get("ficha_id_distrito") or ""),
        ficha_distrito=str(payload.get("ficha_distrito") or ""),
        coincide_distrito=str(payload.get("coincide_distrito") or ""),
        area_completa=str(payload.get("area_completa") or ""),
    )


def clasificar_error_evaluacion(exc: Exception) -> Exception:
    """Convierte errores JS/Playwright en SesionSiteGisVencidaError o ErrorTransitorioSiteGis."""
    if isinstance(exc, (SesionSiteGisVencidaError, ErrorTransitorioSiteGis)):
        return exc

    if es_navegador_cerrado(exc):
        return NavegadorCerrado(MENSAJE_CHROME_CERRADO)

    msg = str(exc)
    if "SESION_VENCIDA:" in msg:
        return SesionSiteGisVencidaError(msg.split("SESION_VENCIDA:", 1)[1].strip())
    if "TRANSITORIO:" in msg or "Timeout" in msg or "Execution context" in msg:
        return ErrorTransitorioSiteGis(msg.split("TRANSITORIO:", 1)[-1].strip())
    return exc


# Consulta /client. Los errores llevan textos fijos: nunca fragmentos de la respuesta.
JS_PEDIR_CLIENT = """
    const recortar = (r) => {
        if (!r || typeof r !== "object") return null;
        const limpio = {};
        for (const campo of %s) {
            if (campo in r) limpio[campo] = r[campo];
        }
        return limpio;
    };

    const pedirClient = async (search, searchLogic, limit) => {
        const payload = { cmd: "get", selected: [], limit, offset: 0, search, searchLogic };

        let respClient, bufferClient;
        try {
            respClient = await fetch("/client", {
                method: "POST",
                credentials: "include",
                headers: {
                    "accept": "text/plain, */*; q=0.01",
                    "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
                    "x-requested-with": "XMLHttpRequest"
                },
                body: "request=" + encodeURIComponent(JSON.stringify(payload)),
                signal: AbortSignal.timeout(30000)
            });
            bufferClient = await respClient.arrayBuffer();
        } catch (e) {
            throw new Error("TRANSITORIO: /client sin respuesta (red o timeout)");
        }

        if (respClient.status === 401 || respClient.status === 403) {
            throw new Error(`SESION_VENCIDA: HTTP ${respClient.status} en /client`);
        }
        if (respClient.status === 429 || respClient.status >= 500) {
            throw new Error(`TRANSITORIO: HTTP ${respClient.status} en /client`);
        }
        if (!respClient.ok) {
            throw new Error(`HTTP_ERROR: HTTP ${respClient.status} en /client`);
        }

        let textoClient = new TextDecoder("utf-8").decode(bufferClient);
        if (textoClient.includes("\\uFFFD")) {
            textoClient = new TextDecoder("windows-1252").decode(bufferClient);
        }

        if (/^\\s*(?:<!doctype|<html\\b)/i.test(textoClient)) {
            throw new Error("SESION_VENCIDA: /client devolvió HTML en lugar de JSON");
        }

        try {
            return JSON.parse(textoClient);
        } catch (e) {
            throw new Error("SESION_VENCIDA: /client devolvió contenido no JSON");
        }
    };
""" % (list(CAMPOS_CLIENT),)

JS_CONSULTAR_CLIENTE_SITEGIS = """
async (idCliente, registrosPrevios) => {""" + JS_PEDIR_CLIENT + """
    const iframe = document.querySelector('iframe[name="mapa_iframe"]') || document.querySelector('iframe');
    if (!iframe || !iframe.contentWindow) {
        throw new Error("TRANSITORIO: No se encontró el iframe del mapa.");
    }
    const fw = iframe.contentWindow;

    const generarCb = (ctx) => {
        ctx.__epeSeq = (ctx.__epeSeq || 0) + 1;
        return "__epe_cb_" + Date.now() + "_" + ctx.__epeSeq + "_" + Math.floor(Math.random() * 10000);
    };

    const limpiarId = (v) => {
        if (v == null) return "";
        const s = String(v).trim();
        return (s === "" || s === "0") ? "" : s;
    };

    const respuestaVacia = (estado, ficha = {}, areaCompleta = "") => ({
        estado,
        id_sucursal: "",
        sucursal: "",
        id_area: "",
        area_tecnica: "",
        id_distrito: "",
        distrito: "",
        ficha_id_sucursal: ficha.ficha_id_sucursal || "",
        ficha_id_area: ficha.ficha_id_area || "",
        ficha_id_distrito: ficha.ficha_id_distrito || "",
        ficha_distrito: ficha.ficha_distrito || "",
        coincide_distrito: "",
        area_completa: areaCompleta,
    });

    const ajaxJsonpVar = (ctx, jq, url, params) => new Promise((resolve, reject) => {
        const cbVar = generarCb(ctx);
        try { delete ctx[cbVar]; } catch (e) {}
        jq.ajax({
            url: url,
            dataType: "jsonp",
            data: { var: cbVar, ...params },
            timeout: 15000,
            success: () => {
                const dato = ctx[cbVar];
                try { delete ctx[cbVar]; } catch (e) {}
                resolve(dato);
            },
            error: (xhr, status, err) => {
                try { delete ctx[cbVar]; } catch (e) {}
                const httpCode = xhr ? Number(xhr.status || 0) : 0;
                if (httpCode === 401 || httpCode === 403 || status === "parsererror") {
                    reject(new Error(`SESION_VENCIDA: ${url} (${status} HTTP ${httpCode})`));
                    return;
                }
                if (status === "timeout" || status === "error" || httpCode === 0 || httpCode === 429 || httpCode >= 500) {
                    reject(new Error(`TRANSITORIO: ${url} (${status} HTTP ${httpCode} ${err || ""})`));
                    return;
                }
                reject(new Error(`HTTP_ERROR: ${url} (${status} HTTP ${httpCode})`));
            }
        });
    });

    // --- PASO 1: registros de /client (ya traídos por lote, o consulta individual) ---
    const dataClient = registrosPrevios
        ? { records: registrosPrevios }
        : await pedirClient([{ field: "id", type: "text", operator: "is", value: idCliente }], "AND", 100);

    const registrosRaw = (Array.isArray(dataClient.records) ? dataClient.records : []).map(recortar);
    const idObjetivo = String(idCliente).trim();
    const coincidentes = registrosRaw.filter(r => r && String(r.id ?? "").trim() === idObjetivo);

    if (registrosRaw.length === 0 || coincidentes.length === 0) {
        return { records: registrosRaw };
    }

    const huellas = new Set(coincidentes.map(r => JSON.stringify([
        r.vinculacion == null ? "" : String(r.vinculacion).trim(),
        limpiarId(r.area1_id),
        limpiarId(r.area2_id),
        limpiarId(r.area3_id),
        r.area3 == null ? "" : String(r.area3).trim(),
        r.suministroId == null ? "" : String(r.suministroId).trim(),
    ])));
    if (huellas.size > 1) {
        return { records: coincidentes };
    }

    const registro = coincidentes[0];
    const vincRaw = registro.vinculacion == null ? "" : String(registro.vinculacion).trim();
    if (vincRaw !== "1") {
        return { records: [registro] };
    }

    const ficha = {
        ficha_id_sucursal: limpiarId(registro.area1_id),
        ficha_id_area: limpiarId(registro.area2_id),
        ficha_id_distrito: limpiarId(registro.area3_id),
        ficha_distrito: registro.area3 ? String(registro.area3).trim() : "",
    };

    // --- PASO 2 y 3: Buscar objeto geográfico (attr_id 61 y fallback por name) y consultar polígono ---
    const buscarObjetos = async (params) => {
        const ret = await ajaxJsonpVar(window, window.$, "/server/db/search", params);
        return (ret && Array.isArray(ret.arr)) ? ret.arr : [];
    };

    const suministroId = registro.suministroId;
    const ordenarCandidatos = (lista) => {
        return lista
            .filter(o => o.pts && o.pts.length >= 2)
            .sort((a, b) => {
                const puntaje = (o) => {
                    let p = 0;
                    if (Number(o.is_geo) === 1) p += 100;
                    if (String(o.name || "").trim() === idObjetivo) p += 80;
                    if (Math.abs(o.pts[0]) > 100000 && Math.abs(o.pts[1]) > 100000) p += 50;
                    if (o.id === suministroId) p += 10;
                    return p;
                };
                return puntaje(b) - puntaje(a);
            });
    };

    const probarPoligono = async (candidatos) => {
        for (const objeto of candidatos) {
            const resp = await ajaxJsonpVar(fw, fw.$, fw.URLBASE + "coordinates/xy/", {
                x: objeto.pts[0],
                y: objeto.pts[1],
            });
            if (resp && resp.area) {
                return resp.area;
            }
        }
        return null;
    };

    const objetosAttr = await buscarObjetos({ name: idCliente, attr_id: 61 });
    const vistos = new Set(objetosAttr.map(o => o.id));
    let areaId = await probarPoligono(ordenarCandidatos(objetosAttr));

    if (!areaId) {
        const porNombre = await buscarObjetos({ name: idCliente });
        const exactos = porNombre.filter(o => String(o.name || "").trim() === idObjetivo);
        const pool = exactos.length > 0 ? exactos : porNombre;
        const nuevos = pool.filter(o => !vistos.has(o.id));
        if (nuevos.length > 0) {
            areaId = await probarPoligono(ordenarCandidatos(nuevos));
        }
        if (!areaId && objetosAttr.length === 0 && nuevos.length === 0) {
            return respuestaVacia("VINCULADO", ficha, "SIN GEOMETRIA EN MAPA");
        }
    }

    if (!areaId) {
        return respuestaVacia("VINCULADO", ficha, "SIN AREA EN COORDENADAS");
    }

    // Índice cacheado cromoId -> clave interna de AREANAMES
    const areanames = window.AREANAMES || fw.AREANAMES || {};
    const totalAreas = Object.keys(areanames).length;
    if (!window.__cromoIndex || window.__cromoIndexSize !== totalAreas) {
        window.__cromoIndex = {};
        for (const [k, v] of Object.entries(areanames)) {
            if (v && v.cromoId != null) {
                window.__cromoIndex[String(v.cromoId)] = k;
            }
        }
        window.__cromoIndexSize = totalAreas;
    }

    const internalId = areanames[areaId] ? String(areaId) : window.__cromoIndex[String(areaId)];

    const classesArea = (fw.Config && fw.Config.classes_area) || (window.Config && window.Config.classes_area) || null;
    const nombresFiltrados = [];
    const nombresTodos = [];

    let id_sucursal = "", sucursal = "";
    let id_area = "", area_tecnica = "";
    let id_distrito = "", distrito = "";

    let curId = internalId;
    let pasos = 0;

    while (curId && String(curId) !== "0" && areanames[curId] && pasos < 15) {
        const a = areanames[curId];
        const nombreLimpio = a.name ? String(a.name).trim() : "";
        const clase = String(a.class);

        if (clase === "8010" && !id_sucursal) {
            id_sucursal = String(curId);
            sucursal = nombreLimpio;
        } else if (clase === "8011" && !id_area) {
            id_area = String(curId);
            area_tecnica = nombreLimpio;
        } else if (clase === "8012" && !id_distrito) {
            id_distrito = String(curId);
            distrito = nombreLimpio;
        }

        if (nombreLimpio) {
            nombresTodos.push(nombreLimpio);
            if (!classesArea || classesArea[a.class]) {
                nombresFiltrados.push(nombreLimpio);
            }
        }
        curId = a.parent;
        pasos++;
    }

    const listaFinal = (nombresFiltrados.length > 0 ? nombresFiltrados : nombresTodos).reverse();
    const textoArea = listaFinal.join(" / ");

    let coincideDistrito = "";
    if (id_distrito) {
        coincideDistrito = (id_distrito === ficha.ficha_id_distrito) ? "SI" : "NO";
    }

    return {
        estado: "VINCULADO",
        id_sucursal,
        sucursal,
        id_area,
        area_tecnica,
        id_distrito,
        distrito,
        ...ficha,
        coincide_distrito: coincideDistrito,
        area_completa: textoArea || `AREA_ID:${areaId}`,
    };
}
"""


JS_CONSULTAR_LOTE_CLIENT = """
async ({ids, limite}) => {""" + JS_PEDIR_CLIENT + """
    const data = await pedirClient(
        ids.map((v) => ({ field: "id", type: "text", operator: "is", value: v })), "OR", limite);
    return {
        status: data.status,
        total: data.total,
        records: Array.isArray(data.records) ? data.records.map(recortar) : null,
    };
}
"""

# Grupo con hasta N consultas a la vez. Al primer error nadie toma un ID nuevo: lo que falte
# se resuelve desde Python, de a uno y con backoff.
JS_CONSULTAR_GRUPO = """
async ({ids, previos, simultaneas}) => {
    const una = """ + JS_CONSULTAR_CLIENTE_SITEGIS.strip() + """;
    const resultados = {};
    let siguiente = 0;
    let falla = "";
    const trabajador = async () => {
        while (!falla && siguiente < ids.length) {
            const id = ids[siguiente++];
            try {
                resultados[id] = await una(id, previos[id]);
            } catch (e) {
                falla = String((e && e.message) || e);
            }
        }
    };
    await Promise.all(Array.from({ length: simultaneas }, trabajador));
    return { resultados, falla };
}
"""

JS_MAPA_LISTO = """
() => {
    const iframe = document.querySelector('iframe[name="mapa_iframe"]') || document.querySelector('iframe');
    const fw = iframe && iframe.contentWindow;
    const areas = window.AREANAMES || (fw && fw.AREANAMES);
    return Boolean(fw && fw.$ && fw.URLBASE && window.$ && areas && Object.keys(areas).length > 0);
}
"""


def esperar_mapa_listo(pagina: Any, notificar_fn: Callable[[str], None] = print) -> None:
    """Espera el iframe del mapa antes de la primera consulta; con sesión ya lista tarda poco."""
    try:
        pagina.wait_for_function(JS_MAPA_LISTO, timeout=TIMEOUT_MAPA_MS)
    except Exception as exc:
        if es_navegador_cerrado(exc):
            raise NavegadorCerrado(MENSAJE_CHROME_CERRADO) from None
        notificar_fn("El mapa de SiteGIS tardó en quedar listo; se intenta igual.")


def verificar_mapa_listo_sitegis(pagina: Any) -> bool:
    """Comprueba que la sesión esté activa y que AREANAMES haya cargado en el mapa."""
    try:
        return bool(
            pagina.evaluate(
                """() => {
                    const pwd = document.querySelector('input[type="password"]');
                    if (pwd && pwd.offsetParent !== null) return false;
                    const iframe = document.querySelector('iframe[name="mapa_iframe"]') || document.querySelector('iframe');
                    const fw = iframe && iframe.contentWindow;
                    const areas = window.AREANAMES || (fw && fw.AREANAMES);
                    return Boolean(areas && Object.keys(areas).length > 0);
                }"""
            )
        )
    except Exception:
        return False


def consultar_cliente_sitegis_con_resiliencia(
    id_cliente: str,
    *,
    ejecutar_consulta: Callable[[str], dict[str, Any]],
    reautenticar: Callable[[], None],
    backoff_delays: Sequence[float] = DEFAULT_BACKOFF_DELAYS,
    jitter_max: float = 0.4,
    sleep_fn: Callable[[float], None] = time.sleep,
    random_fn: Callable[[float, float], float] = random.uniform,
    max_reauth: int = 2,
    notificar_fn: Callable[[str], None] = print,
) -> dict[str, str]:
    """Consulta un ID manejando renovación de sesión (reintentando el mismo ID) y backoff."""
    reauth_usados = 0
    intento_transitorio = 0

    while True:
        try:
            payload = ejecutar_consulta(id_cliente)
            return normalizar_resultado_sitegis(id_cliente, payload)
        except Exception as raw_exc:
            exc = clasificar_error_evaluacion(raw_exc)
            if isinstance(exc, NavegadorCerrado):
                raise exc from None
            if isinstance(exc, SesionSiteGisVencidaError):
                if reauth_usados >= max_reauth:
                    raise exc
                reauth_usados += 1
                notificar_fn(
                    f"Sesión de SiteGIS vencida al consultar {id_cliente}: {motivo_seguro(exc)}. "
                    "Renová la sesión en Chrome y reintento el mismo cliente..."
                )
                reautenticar()
                continue

            if isinstance(exc, ErrorTransitorioSiteGis):
                if intento_transitorio >= len(backoff_delays):
                    raise exc
                base = backoff_delays[intento_transitorio]
                jitter = random_fn(0.0, jitter_max) if jitter_max > 0 else 0.0
                espera = base + max(0.0, jitter)
                intento_transitorio += 1
                notificar_fn(
                    f"Error transitorio en {id_cliente}: {motivo_seguro(exc)}. "
                    f"Reintentando en {espera:.2f}s ({intento_transitorio}/{len(backoff_delays)})..."
                )
                sleep_fn(espera)
                continue

            raise exc


def _ejecutar_sitegis_sobre_pagina(
    pagina: Any,
    clientes: Sequence[str],
    config_sitegis: dict[str, Any],
    opciones: OpcionesSiteGis,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_result: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: Any | None = None,
    input_fn: Callable[[str], str] = input,
    notificar_fn: Callable[[str], None] = print,
) -> ResumenProcesamiento:
    """Recorre secuencialmente los clientes en SiteGIS manteniendo compatibilidad con calcular_alturas.py."""
    total = len(clientes)
    conteos: dict[str, int] = {}
    errores_seguidos = 0
    procesados = 0
    detenido_por_errores = False
    cancelado = False
    inicio = time.time()
    metodo = resolver_metodo(opciones.metodo, config_sitegis, notificar_fn)
    simultaneas = (
        resolver_simultaneas(opciones.simultaneas, config_sitegis, notificar_fn)
        if metodo == METODO_LOTE
        else 1
    )

    def degradar(exc: Exception) -> None:
        nonlocal simultaneas
        if isinstance(exc, ErrorTransitorioSiteGis) and simultaneas > 1:
            simultaneas = 1
            notificar_fn("SiteGIS respondió con error o timeout: se sigue con 1 consulta a la vez.")

    def ejecutar_consulta(cid: str) -> dict[str, Any]:
        try:
            return recortar_payload(pagina.evaluate(JS_CONSULTAR_CLIENTE_SITEGIS, cid))
        except Exception as exc:
            degradar(clasificar_error_evaluacion(exc))
            raise

    def reautenticar() -> None:
        try:
            pagina.reload(wait_until="domcontentloaded")
        except Exception:
            pass
        preparar_sesion_pagina(
            pagina,
            config_sitegis,
            login_manual=True,
            verificar_listo_fn=verificar_mapa_listo_sitegis,
            mensaje_manual=(
                "Sesión de SiteGIS vencida o interrumpida. Iniciá sesión en Chrome, "
                "asegurate de que cargue el mapa y apretá Enter acá para reintentar el mismo ID..."
            ),
            input_fn=input_fn,
            notificar_fn=notificar_fn,
        )
        esperar_mapa_listo(pagina, notificar_fn)

    def resolver_individual(id_cliente: str) -> tuple[dict[str, str], bool]:
        """Consulta un cliente con reintentos. Devuelve (fila, hubo_error)."""
        try:
            return consultar_cliente_sitegis_con_resiliencia(
                id_cliente,
                ejecutar_consulta=ejecutar_consulta,
                reautenticar=reautenticar,
                backoff_delays=opciones.backoff_delays,
                jitter_max=opciones.jitter_max,
                notificar_fn=notificar_fn,
            ), False
        except Exception as exc:
            if es_navegador_cerrado(exc):
                raise NavegadorCerrado(MENSAJE_CHROME_CERRADO) from None
            return construir_fila_mapa(id_cliente, estado=f"ERROR ({motivo_seguro(exc)[:120]})"), True

    def consultar_grupo(grupo: Sequence[str]) -> dict[str, dict[str, str]]:
        """/client por lote y geometrías en paralelo. Lo que no salga limpio queda afuera."""
        try:
            respuesta = pagina.evaluate(
                JS_CONSULTAR_LOTE_CLIENT, {"ids": list(grupo), "limite": LIMITE_REGISTROS_LOTE}
            )
            previos = agrupar_registros_lote(grupo, respuesta)
            if not previos:
                notificar_fn("La respuesta por lote no es confiable; el grupo se consulta de a uno.")
                return {}
            salida = pagina.evaluate(
                JS_CONSULTAR_GRUPO,
                {"ids": list(previos), "previos": previos, "simultaneas": simultaneas},
            )
            if salida.get("falla"):
                degradar(clasificar_error_evaluacion(RuntimeError(salida["falla"])))
            return {
                cid: normalizar_resultado_sitegis(cid, recortar_payload(payload))
                for cid, payload in salida["resultados"].items()
            }
        except Exception as raw_exc:
            exc = clasificar_error_evaluacion(raw_exc)
            if isinstance(exc, NavegadorCerrado):
                raise exc from None
            degradar(exc)
            notificar_fn(f"Falló la consulta por lote ({motivo_seguro(exc)}); el grupo se consulta de a uno.")
            return {}

    def filas() -> Iterator[tuple[str, dict[str, str], bool]]:
        if metodo != METODO_LOTE:
            for cid in clientes:
                yield (cid, *resolver_individual(cid))
            return
        for grupo in dividir_en_lotes(clientes, TAMANO_LOTE_CLIENT):
            listas = consultar_grupo(grupo)
            for cid in grupo:
                if cid in listas:
                    yield cid, listas[cid], False
                else:
                    yield (cid, *resolver_individual(cid))

    pendientes = filas()
    for indice in range(1, total + 1):
        if cancel_event is not None and cancel_event.is_set():
            cancelado = True
            break

        id_cliente, fila, hubo_error = next(pendientes)
        errores_seguidos = errores_seguidos + 1 if hubo_error else 0

        if on_result is not None:
            on_result(fila)

        procesados += 1
        estado = fila["estado"]
        conteos[estado] = conteos.get(estado, 0) + 1

        transcurrido = time.time() - inicio
        promedio = transcurrido / procesados
        eta = promedio * (total - indice)

        if on_progress is not None:
            on_progress(
                {
                    "indice": indice,
                    "total": total,
                    "porcentaje": indice / total if total else 1.0,
                    "id": id_cliente,
                    "estado": estado,
                    "area_completa": fila["area_completa"],
                    "coincide_distrito": fila["coincide_distrito"],
                    "ficha_id_distrito": fila["ficha_id_distrito"],
                    "ficha_distrito": fila["ficha_distrito"],
                    "id_sucursal": fila["id_sucursal"],
                    "id_area": fila["id_area"],
                    "id_distrito": fila["id_distrito"],
                    "transcurrido": transcurrido,
                    "eta": eta,
                    "duracion_formateada": formatear_tiempo(transcurrido),
                }
            )

        if opciones.max_errores > 0 and errores_seguidos >= opciones.max_errores:
            detenido_por_errores = True
            break

        if metodo == METODO_INDIVIDUAL and opciones.pausa > 0 and indice < total:
            time.sleep(opciones.pausa)

    return ResumenProcesamiento(
        total=total,
        procesados=procesados,
        conteos=conteos,
        detenido_por_errores=detenido_por_errores,
        cancelado=cancelado,
        duracion_s=time.time() - inicio,
    )


def procesar_sitegis(
    clientes: Sequence[str],
    config: dict[str, Any],
    opciones: OpcionesSiteGis | None = None,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_result: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: Any | None = None,
    page_factory: Any | None = None,
    input_fn: Callable[[str], str] = input,
    notificar_fn: Callable[[str], None] = print,
) -> ResumenProcesamiento:
    """Ejecuta las consultas en SiteGIS desacopladas del CLI."""
    opts = opciones or OpcionesSiteGis()
    lista_clientes = list(clientes)
    if not lista_clientes:
        return ResumenProcesamiento(total=0, procesados=0)

    config_sitegis = config.get("sitegis", {}) if isinstance(config, dict) else {}
    mensaje_manual = "Iniciá sesión en SiteGIS, dejá el mapa cargado y apretá Enter acá..."

    if page_factory is not None:
        with page_factory() as pagina:
            preparar_sesion_pagina(
                pagina,
                config_sitegis,
                login_manual=opts.login_manual,
                verificar_listo_fn=verificar_mapa_listo_sitegis,
                mensaje_manual=mensaje_manual,
                input_fn=input_fn,
                notificar_fn=notificar_fn,
            )
            esperar_mapa_listo(pagina, notificar_fn)
            return _ejecutar_sitegis_sobre_pagina(
                pagina,
                lista_clientes,
                config_sitegis,
                opts,
                on_progress=on_progress,
                on_result=on_result,
                cancel_event=cancel_event,
                input_fn=input_fn,
                notificar_fn=notificar_fn,
            )

    with abrir_sesion_chrome(
        ruta_perfil=opts.ruta_perfil,
        headless=False,
        ignore_https_errors=opts.ignorar_ssl,
    ) as (_, pagina):
        preparar_sesion_pagina(
            pagina,
            config_sitegis,
            login_manual=opts.login_manual,
            verificar_listo_fn=verificar_mapa_listo_sitegis,
            mensaje_manual=mensaje_manual,
            input_fn=input_fn,
            notificar_fn=notificar_fn,
        )
        esperar_mapa_listo(pagina, notificar_fn)
        return _ejecutar_sitegis_sobre_pagina(
            pagina,
            lista_clientes,
            config_sitegis,
            opts,
            on_progress=on_progress,
            on_result=on_result,
            cancel_event=cancel_event,
            input_fn=input_fn,
            notificar_fn=notificar_fn,
        )
