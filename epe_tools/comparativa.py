"""Comparativa pura (sin Playwright) entre Normalizer y SiteGIS/CROMO."""

from __future__ import annotations

import csv
import unicodedata
from pathlib import Path
from typing import Any, Sequence

from epe_tools.fuentes import (
    autodetectar_delimitador_csv,
    escribir_csv_atomico,
    leer_texto_con_fallback,
)

ESTADOS_VINCULACION_VALIDOS = ("VINCULADO", "DESVINCULADO")
ESTADO_SITEGIS_NO_ENCONTRADO = "REVISAR (no encontrado)"

DECISION_ERROR_COMERCIAL = "ERROR_COMERCIAL"

MENSAJES_ERROR_COMERCIAL: tuple[str, ...] = (
    "el usuario ya habia sido dado de baja en comercial",
    "el codigo de calle pertenece a un distrito distinto que el cliente",
    "no se encontro la calle en comercial",
)

COLUMNAS_COMPARATIVA: tuple[str, ...] = (
    "id",
    "caso",
    "decision",
    "motivo_decision",
    "estado_normalizer",
    "estado_sitegis",
    "coincide_vinculacion",
    "estado_intranet",
    "normalizado",
    "calle",
    "altura",
    "norm_sucursal",
    "norm_area",
    "norm_distrito",
    "norm_distrito_id",
    "ficha_id_sucursal",
    "ficha_id_area",
    "ficha_id_distrito",
    "ficha_distrito",
    "coincide_ficha_distrito",
    "mapa_id_sucursal",
    "mapa_sucursal",
    "mapa_id_area",
    "mapa_area_tecnica",
    "mapa_id_distrito",
    "mapa_distrito",
    "coincide_distrito_mapa",
    "area_completa",
)


def _limpiar(valor: Any) -> str:
    """Devuelve texto sin espacios extremos o '' si es None."""
    if valor is None:
        return ""
    return str(valor).strip()


def _normalizar_id_distrito(valor: Any) -> str:
    """Normaliza IDs numéricos de distrito evitando falsos conflictos por espacios o '0'."""
    texto = _limpiar(valor)
    return "" if texto in ("", "0") else texto


def _normalizar_texto_comparacion(valor: Any) -> str:
    """Pasa a minúsculas, quita tildes y colapsa espacios para comparar mensajes."""
    texto = " ".join(_limpiar(valor).lower().split())
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(ch)
    )


def es_error_comercial(estado_intranet: Any) -> bool:
    """Indica si estado_intranet corresponde a un error catalogado de Comercial."""
    normalizado = _normalizar_texto_comparacion(estado_intranet)
    if not normalizado:
        return False
    return any(patron in normalizado for patron in MENSAJES_ERROR_COMERCIAL)


def es_error_intranet_desconocido(estado_intranet: Any) -> bool:
    """Detecta otros mensajes que comienzan con ERROR en Normalizer."""
    normalizado = _normalizar_texto_comparacion(estado_intranet)
    if not normalizado or es_error_comercial(estado_intranet):
        return False
    return normalizado.startswith("error:") or normalizado.startswith("error ")


def cargar_csv_por_id(
    ruta: str | Path,
    *,
    delimitador: str | None = ";",
) -> dict[str, dict[str, str]]:
    """Lee un CSV indexando sus filas por 'id' limpio."""
    texto = leer_texto_con_fallback(ruta)
    delim = delimitador if delimitador is not None else autodetectar_delimitador_csv(texto)
    lector = csv.DictReader(texto.splitlines(), delimiter=delim)
    por_id: dict[str, dict[str, str]] = {}
    for fila in lector:
        cid = _limpiar(fila.get("id"))
        if cid:
            por_id[cid] = {k: _limpiar(v) for k, v in fila.items() if k is not None}
    return por_id


def evaluar_comparativa_registro(
    id_cliente: str,
    fila_norm: dict[str, str] | None,
    fila_sitegis: dict[str, str] | None,
    *,
    caso: str | None = None,
) -> dict[str, str]:
    """Cruza los datos de Normalizer y SiteGIS aplicando la matriz conservadora de decisión."""
    norm = fila_norm or {}
    sg = fila_sitegis or {}

    caso_val = _limpiar(norm.get("caso")) or _limpiar(caso)
    est_norm = _limpiar(norm.get("estado"))
    est_sg = _limpiar(sg.get("estado"))
    estado_intranet = _limpiar(norm.get("estado_intranet"))
    norm_did = _normalizar_id_distrito(norm.get("distrito_id"))
    sg_ficha_did = _normalizar_id_distrito(sg.get("ficha_id_distrito"))
    coincide_mapa = _limpiar(sg.get("coincide_distrito")).upper()

    sin_registro_sg_desvinculado = (
        est_norm == "DESVINCULADO" and est_sg == ESTADO_SITEGIS_NO_ENCONTRADO
    )

    coincide_vinc = ""
    coincide_ficha = ""

    if fila_norm is None:
        decision = "REVISAR_INCOMPLETO"
        motivo = "Falta registro en Normalizer"
    elif fila_sitegis is None:
        decision = "REVISAR_INCOMPLETO"
        motivo = "Falta registro en SiteGIS"
    elif est_norm not in ESTADOS_VINCULACION_VALIDOS:
        decision = "REVISAR_INCOMPLETO"
        motivo = f"Estado no concluyente en Normalizer: {est_norm or 'VACIO'}"
    elif est_sg not in ESTADOS_VINCULACION_VALIDOS and not sin_registro_sg_desvinculado:
        decision = "REVISAR_INCOMPLETO"
        motivo = f"Estado no concluyente en SiteGIS: {est_sg or 'VACIO'}"
    elif es_error_comercial(estado_intranet):
        coincide_vinc = (
            "SI" if est_norm == est_sg else ("NO" if est_sg in ESTADOS_VINCULACION_VALIDOS else "")
        )
        if est_norm == "VINCULADO" and est_sg == "VINCULADO" and norm_did and sg_ficha_did:
            coincide_ficha = "SI" if norm_did == sg_ficha_did else "NO"
        decision = DECISION_ERROR_COMERCIAL
        extras: list[str] = []
        if est_sg == ESTADO_SITEGIS_NO_ENCONTRADO:
            extras.append("sin registro en SiteGIS")
        elif est_norm != est_sg:
            extras.append(f"vinculación difiere ({est_norm} vs {est_sg})")
        if coincide_ficha == "NO":
            extras.append(f"ficha difiere ({norm_did} vs {sg_ficha_did})")
        if coincide_mapa == "NO":
            extras.append("distrito mapa difiere de ficha")
        sufijo = f" [{'; '.join(extras)}]" if extras else ""
        motivo = f"Error de Comercial: {estado_intranet}{sufijo}"
    elif es_error_intranet_desconocido(estado_intranet):
        coincide_vinc = (
            "SI" if est_norm == est_sg else ("NO" if est_sg in ESTADOS_VINCULACION_VALIDOS else "")
        )
        decision = "REVISAR_INCOMPLETO"
        motivo = f"Error no catalogado en Normalizer: {estado_intranet}"
    elif sin_registro_sg_desvinculado:
        coincide_vinc = ""
        decision = "OMITIR_DESVINCULADO"
        motivo = "Desvinculado en Normalizer y sin registro en SiteGIS"
    elif est_norm != est_sg:
        coincide_vinc = "NO"
        decision = "REVISAR_CONFLICTO_VINCULACION"
        motivo = f"Normalizer={est_norm} vs SiteGIS={est_sg}"
    elif est_norm == "DESVINCULADO":
        coincide_vinc = "SI"
        decision = "OMITIR_DESVINCULADO"
        motivo = "Desvinculado en ambas fuentes"
    else:
        # Ambos VINCULADO
        coincide_vinc = "SI"
        if not norm_did or not sg_ficha_did:
            decision = "REVISAR_CONFLICTO_FICHA"
            motivo = "Falta distrito_id de ficha en alguna de las dos fuentes"
        elif norm_did != sg_ficha_did:
            coincide_ficha = "NO"
            decision = "REVISAR_CONFLICTO_FICHA"
            motivo = f"Ficha Normalizer ({norm_did}) difiere de ficha SiteGIS ({sg_ficha_did})"
        else:
            coincide_ficha = "SI"
            if coincide_mapa == "SI":
                decision = "LISTO_CALCULAR_ALTURA"
                motivo = "Vinculado, ficha coincide y distrito en mapa coincide"
            elif coincide_mapa == "NO":
                decision = "CAMBIO_DISTRITO"
                mapa_dist = _limpiar(sg.get("distrito")) or _limpiar(sg.get("id_distrito")) or "SIN_DATO"
                ficha_dist = _limpiar(sg.get("ficha_distrito")) or sg_ficha_did
                motivo = f"Distrito real en mapa ({mapa_dist}) difiere de ficha ({ficha_dist})"
            else:
                decision = "REVISAR_INCOMPLETO"
                area_txt = _limpiar(sg.get("area_completa")) or "sin ubicación en mapa"
                motivo = f"Sin confirmación de distrito en mapa ({area_txt})"

    resultado = {
        "id": str(id_cliente).strip(),
        "caso": caso_val,
        "decision": decision,
        "motivo_decision": motivo,
        "estado_normalizer": est_norm,
        "estado_sitegis": est_sg,
        "coincide_vinculacion": coincide_vinc,
        "estado_intranet": estado_intranet,
        "normalizado": _limpiar(norm.get("normalizado")),
        "calle": _limpiar(norm.get("calle")),
        "altura": _limpiar(norm.get("altura")),
        "norm_sucursal": _limpiar(norm.get("sucursal")),
        "norm_area": _limpiar(norm.get("area")),
        "norm_distrito": _limpiar(norm.get("distrito")),
        "norm_distrito_id": norm_did,
        "ficha_id_sucursal": _normalizar_id_distrito(sg.get("ficha_id_sucursal")),
        "ficha_id_area": _normalizar_id_distrito(sg.get("ficha_id_area")),
        "ficha_id_distrito": sg_ficha_did,
        "ficha_distrito": _limpiar(sg.get("ficha_distrito")),
        "coincide_ficha_distrito": coincide_ficha,
        "mapa_id_sucursal": _limpiar(sg.get("id_sucursal")),
        "mapa_sucursal": _limpiar(sg.get("sucursal")),
        "mapa_id_area": _limpiar(sg.get("id_area")),
        "mapa_area_tecnica": _limpiar(sg.get("area_tecnica")),
        "mapa_id_distrito": _limpiar(sg.get("id_distrito")),
        "mapa_distrito": _limpiar(sg.get("distrito")),
        "coincide_distrito_mapa": coincide_mapa,
        "area_completa": _limpiar(sg.get("area_completa")),
    }
    return {col: resultado[col] for col in COLUMNAS_COMPARATIVA}


def construir_comparativa(
    ids_ordenados: Sequence[str],
    por_id_norm: dict[str, dict[str, str]],
    por_id_sitegis: dict[str, dict[str, str]],
    *,
    caso: str | None = None,
) -> list[dict[str, str]]:
    """Genera todas las filas de comparativa preservando el orden de ids_ordenados."""
    return [
        evaluar_comparativa_registro(
            cid,
            por_id_norm.get(cid),
            por_id_sitegis.get(cid),
            caso=caso,
        )
        for cid in ids_ordenados
    ]


def resumir_decisiones(filas: Sequence[dict[str, str]]) -> dict[str, int]:
    """Cuenta la cantidad de registros por cada valor de 'decision'."""
    conteos: dict[str, int] = {}
    for fila in filas:
        dec = fila.get("decision") or "SIN_DECISION"
        conteos[dec] = conteos.get(dec, 0) + 1
    return conteos


def escribir_comparativa_csv(
    ruta: str | Path,
    filas: Sequence[dict[str, str]],
    *,
    delimitador: str = ";",
) -> Path:
    """Escribe el CSV de comparativa de forma atómica (.tmp + os.replace)."""
    return escribir_csv_atomico(
        ruta,
        COLUMNAS_COMPARATIVA,
        filas,
        delimitador=delimitador,
    )
