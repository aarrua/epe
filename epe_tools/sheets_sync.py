"""Utilidades de sincronización con Google Sheets (lógica pura + wrapper API v4)."""

from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path
from typing import Any, Sequence

from epe_tools.comparativa import cargar_csv_por_id
from epe_tools.fuentes import (
    autodetectar_delimitador_csv,
    escribir_csv_atomico,
    leer_texto_con_fallback,
)
from epe_tools.sitegis import COLUMNAS_MAPA

SCOPES_SHEETS: tuple[str, ...] = ("https://www.googleapis.com/auth/spreadsheets",)
COLUMNAS_ID_DEFECTO: tuple[str, ...] = (
    "fsclientid",
    "id",
    "id_cliente",
    "cliente",
    "nro_cliente",
)

ARCHIVO_CONFIG_SHEETS = "sheets.local.json"
ARCHIVO_SERVICE_ACCOUNT = "google_service_account.json"
ARCHIVO_OAUTH_CLIENT = "google_oauth_client.json"
ARCHIVO_OAUTH_TOKEN = "google_token.json"
DECISION_LISTO = "LISTO_CALCULAR_ALTURA"

CONFIG_SHEETS_DEFECTO: dict[str, str] = {
    "spreadsheet_id": "",
    "hoja_entrada": "Entrada",
    "columna_id": "FSCLIENTID",
    "hoja_comparativa": "Comparativa",
    "hoja_listos": "Listos_Altura",
    "hoja_mapa": "Mapa",
    "modo_auth": "service_account",
    "ruta_credenciales": "",
}

_RE_SPREADSHEET_URL = re.compile(r"/spreadsheets/d/([a-zA-Z0-9_-]{15,})")
_RE_SPREADSHEET_ID = re.compile(r"^[a-zA-Z0-9_-]{15,}$")


def obtener_dir_config_local() -> Path:
    """Devuelve %LOCALAPPDATA%\\EPE-Tools (fuera del repositorio)."""
    local = os.environ.get("LOCALAPPDATA", "").strip()
    base = Path(local) if local else (Path.home() / "AppData" / "Local")
    return base / "EPE-Tools"


def resolver_ruta_config_sheets(ruta_explicita: str | Path | None = None) -> Path:
    """Resuelve la ruta de sheets.local.json."""
    if ruta_explicita:
        return Path(ruta_explicita).expanduser()
    return obtener_dir_config_local() / ARCHIVO_CONFIG_SHEETS


def resolver_ruta_credenciales(
    ruta_explicita: str | Path | None = None,
    *,
    modo: str = "service_account",
) -> Path:
    """Resuelve la ruta de credenciales fuera del repositorio."""
    if ruta_explicita and str(ruta_explicita).strip():
        return Path(str(ruta_explicita).strip()).expanduser()
    if modo == "service_account":
        return obtener_dir_config_local() / ARCHIVO_SERVICE_ACCOUNT
    if modo == "oauth":
        return obtener_dir_config_local() / ARCHIVO_OAUTH_CLIENT
    raise ValueError(f"Modo de autenticación no soportado: {modo}")


def validar_ruta_fuera_del_repo(ruta: str | Path, raiz_repo: str | Path) -> Path:
    """Rechaza rutas ubicadas dentro del repositorio para evitar subir claves por error."""
    ruta_res = Path(ruta).expanduser().resolve()
    repo_res = Path(raiz_repo).expanduser().resolve()
    try:
        ruta_res.relative_to(repo_res)
    except ValueError:
        return ruta_res
    raise ValueError(
        "Por seguridad, las credenciales de Google no pueden estar dentro del repositorio. "
        "Guardalas en %LOCALAPPDATA%\\EPE-Tools\\ (fuera del repo)."
    )


def extraer_spreadsheet_id(valor: str) -> str:
    """Extrae el ID de planilla desde una URL completa de Google Sheets o un ID directo."""
    texto = str(valor or "").strip()
    if not texto:
        raise ValueError("El ID o URL de Google Sheets está vacío.")
    coincidencia = _RE_SPREADSHEET_URL.search(texto)
    if coincidencia:
        return coincidencia.group(1)
    if _RE_SPREADSHEET_ID.match(texto):
        return texto
    raise ValueError("No se reconoció un ID o URL válida de Google Sheets.")


def normalizar_nombre_columna(texto: Any) -> str:
    """Normaliza encabezados quitando BOM, espacios extremos y pasando a minúsculas."""
    return str(texto or "").replace("\ufeff", "").strip().lower()


def construir_rango_a1(nombre_hoja: str, celdas: str = "") -> str:
    """Arma un rango A1 escapando comillas simples en el nombre de la pestaña."""
    limpio = str(nombre_hoja or "").strip()
    if not limpio:
        raise ValueError("El nombre de la hoja no puede estar vacío.")
    escapado = limpio.replace("'", "''")
    return f"'{escapado}'!{celdas}" if celdas else f"'{escapado}'"


def leer_ids_desde_filas(
    filas: Sequence[Sequence[Any]],
    columna_id: str | None = None,
) -> tuple[list[str], str]:
    """Extrae IDs únicos preservando orden desde una matriz leída de Sheets."""
    if not filas:
        raise ValueError("La hoja no contiene filas.")

    encabezados = [str(c or "").replace("\ufeff", "").strip() for c in filas[0]]
    encabezados_norm = [normalizar_nombre_columna(c) for c in encabezados]

    idx = -1
    if columna_id and str(columna_id).strip():
        objetivo = normalizar_nombre_columna(columna_id)
        if objetivo in encabezados_norm:
            idx = encabezados_norm.index(objetivo)
        else:
            disponibles = ", ".join(h for h in encabezados if h) or "(sin encabezados)"
            raise ValueError(
                f"No se encontró la columna '{columna_id}' en la hoja. "
                f"Columnas disponibles: {disponibles}"
            )
    else:
        for candidato in COLUMNAS_ID_DEFECTO:
            if candidato in encabezados_norm:
                idx = encabezados_norm.index(candidato)
                break
        if idx < 0:
            disponibles = ", ".join(h for h in encabezados if h) or "(sin encabezados)"
            raise ValueError(
                "No se pudo detectar la columna de ID automáticamente. "
                f"Indicá --columna-id. Columnas disponibles: {disponibles}"
            )

    ids: list[str] = []
    vistos: set[str] = set()
    for fila in filas[1:]:
        if idx >= len(fila):
            continue
        cid = str(fila[idx] if fila[idx] is not None else "").strip()
        if cid and cid not in vistos:
            vistos.add(cid)
            ids.append(cid)

    return ids, encabezados[idx]


def escribir_entrada_csv(
    ruta: str | Path,
    ids: Sequence[str],
    *,
    columna_id: str = "FSCLIENTID",
    delimitador: str = ";",
) -> Path:
    """Guarda los IDs bajados de Sheets en un CSV atómico listo para verificar_mapa.py."""
    filas = [{columna_id: str(cid).strip()} for cid in ids if str(cid).strip()]
    return escribir_csv_atomico(ruta, (columna_id,), filas, delimitador=delimitador)


def construir_matriz_desde_csv(
    ruta_csv: str | Path,
    *,
    delimitador: str | None = None,
    solo_decision: str | None = None,
    columnas_orden: Sequence[str] | None = None,
) -> tuple[list[list[str]], int]:
    """Convierte un CSV local a matriz (encabezado + filas) preservando esquema."""
    texto = leer_texto_con_fallback(ruta_csv)
    delim = delimitador if delimitador is not None else autodetectar_delimitador_csv(texto)
    lector = csv.DictReader(texto.splitlines(), delimiter=delim)

    campos_limpios = [
        str(c).replace("\ufeff", "").strip() for c in (lector.fieldnames or [])
    ]
    if not campos_limpios:
        raise ValueError(f"El archivo '{ruta_csv}' no tiene encabezados.")

    columnas = list(columnas_orden) if columnas_orden is not None else campos_limpios
    filas_salida: list[list[str]] = []

    for fila_raw in lector:
        fila_limpia = {
            str(k).replace("\ufeff", "").strip(): ("" if v is None else str(v).strip())
            for k, v in fila_raw.items()
            if k is not None
        }
        if solo_decision is not None:
            if fila_limpia.get("decision", "") != solo_decision:
                continue
        filas_salida.append([fila_limpia.get(col, "") for col in columnas])

    return [columnas] + filas_salida, len(filas_salida)


def filtrar_mapa_listos(
    ruta_comparativa: str | Path,
    ruta_mapa: str | Path,
    *,
    delimitador: str = ";",
) -> list[dict[str, str]]:
    """Devuelve solo las filas de resultados_mapa.csv clasificadas como LISTO_CALCULAR_ALTURA."""
    comp = cargar_csv_por_id(ruta_comparativa, delimitador=delimitador)
    sg = cargar_csv_por_id(ruta_mapa, delimitador=delimitador)
    return [
        sg[cid]
        for cid, fila in comp.items()
        if (fila.get("decision") or "").strip() == DECISION_LISTO and cid in sg
    ]


def matriz_desde_filas_mapa(filas_mapa: Sequence[dict[str, str]]) -> list[list[str]]:
    """Convierte filas de mapa (14 columnas exactas) a matriz lista para Sheets."""
    columnas = list(COLUMNAS_MAPA)
    return [columnas] + [
        [str(fila.get(col, "") or "").strip() for col in columnas]
        for fila in filas_mapa
    ]


def cargar_config_sheets(ruta_config: str | Path | None = None) -> dict[str, Any]:
    """Lee sheets.local.json si existe y completa valores faltantes con defaults."""
    ruta = resolver_ruta_config_sheets(ruta_config)
    config: dict[str, Any] = dict(CONFIG_SHEETS_DEFECTO)
    if ruta.exists():
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if isinstance(datos, dict):
            config.update(datos)
    return config


def guardar_config_sheets(
    config: dict[str, Any],
    ruta_config: str | Path | None = None,
) -> Path:
    """Escribe sheets.local.json de forma atómica (.tmp + os.replace)."""
    destino = resolver_ruta_config_sheets(ruta_config)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    tmp.write_text(
        json.dumps(config, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, destino)
    return destino


def _guardar_texto_atomico(destino: Path, contenido: str) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    tmp.write_text(contenido, encoding="utf-8")
    os.replace(tmp, destino)


def crear_servicio_sheets(
    ruta_credenciales: str | Path,
    *,
    modo: str = "service_account",
    ruta_token: str | Path | None = None,
    raiz_repo: str | Path | None = None,
) -> Any:
    """Construye el cliente oficial de Google Sheets API v4 (imports opcionales diferidos)."""
    cred_path = Path(ruta_credenciales).expanduser()
    if raiz_repo is not None:
        cred_path = validar_ruta_fuera_del_repo(cred_path, raiz_repo)
    if not cred_path.exists():
        raise FileNotFoundError(
            f"No se encontró el archivo de credenciales: {cred_path}"
        )

    try:
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError(
            "Faltan dependencias opcionales de Google Sheets. "
            "Instalalas con: py -m pip install --user -r requirements-sheets.txt"
        ) from exc

    if modo == "service_account":
        from google.oauth2.service_account import Credentials as SaCredentials

        creds = SaCredentials.from_service_account_file(
            str(cred_path),
            scopes=list(SCOPES_SHEETS),
        )
    elif modo == "oauth":
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials as UserCredentials
        from google_auth_oauthlib.flow import InstalledAppFlow

        token_path = (
            Path(ruta_token).expanduser()
            if ruta_token
            else (obtener_dir_config_local() / ARCHIVO_OAUTH_TOKEN)
        )
        if raiz_repo is not None:
            token_path = validar_ruta_fuera_del_repo(token_path, raiz_repo)

        creds = None
        if token_path.exists():
            creds = UserCredentials.from_authorized_user_file(
                str(token_path),
                list(SCOPES_SHEETS),
            )
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(cred_path),
                    list(SCOPES_SHEETS),
                )
                creds = flow.run_local_server(port=0)
            _guardar_texto_atomico(token_path, creds.to_json())
    else:
        raise ValueError(f"Modo de autenticación no soportado: {modo}")

    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def leer_valores_hoja(
    servicio: Any,
    spreadsheet_id: str,
    nombre_hoja: str,
    rango_celdas: str = "A:ZZ",
) -> list[list[Any]]:
    """Lee las celdas de una pestaña completa en formato matriz."""
    rango = construir_rango_a1(nombre_hoja, rango_celdas)
    resp = (
        servicio.spreadsheets()
        .values()
        .get(spreadsheetId=spreadsheet_id, range=rango)
        .execute()
    )
    return list(resp.get("values") or [])


def asegurar_hoja(
    servicio: Any,
    spreadsheet_id: str,
    nombre_hoja: str,
) -> bool:
    """Crea la pestaña si no existe. Devuelve True si la creó."""
    meta = (
        servicio.spreadsheets()
        .get(spreadsheetId=spreadsheet_id, fields="sheets.properties.title")
        .execute()
    )
    titulos = {
        str(hoja.get("properties", {}).get("title", "")).strip()
        for hoja in (meta.get("sheets") or [])
    }
    if nombre_hoja in titulos:
        return False

    servicio.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"requests": [{"addSheet": {"properties": {"title": nombre_hoja}}}]},
    ).execute()
    return True


def reemplazar_hoja(
    servicio: Any,
    spreadsheet_id: str,
    nombre_hoja: str,
    matriz: Sequence[Sequence[Any]],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Reemplaza el contenido de una pestaña usando RAW (sin alterar IDs ni fórmulas)."""
    total_datos = max(0, len(matriz) - 1)
    if dry_run:
        return {
            "hoja": nombre_hoja,
            "filas": total_datos,
            "columnas": len(matriz[0]) if matriz else 0,
            "dry_run": True,
            "hoja_creada": False,
        }

    hoja_creada = asegurar_hoja(servicio, spreadsheet_id, nombre_hoja)
    rango_limpiar = construir_rango_a1(nombre_hoja, "A:ZZ")
    servicio.spreadsheets().values().clear(
        spreadsheetId=spreadsheet_id,
        range=rango_limpiar,
        body={},
    ).execute()

    rango_escribir = construir_rango_a1(nombre_hoja, "A1")
    servicio.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=rango_escribir,
        valueInputOption="RAW",
        body={"values": [list(fila) for fila in matriz]},
    ).execute()

    return {
        "hoja": nombre_hoja,
        "filas": total_datos,
        "columnas": len(matriz[0]) if matriz else 0,
        "dry_run": False,
        "hoja_creada": hoja_creada,
    }
