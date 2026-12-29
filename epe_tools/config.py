"""Gestión de configuración local persistente y perfil de Chrome."""

from __future__ import annotations

import copy
import getpass
import json
import os
from pathlib import Path
from typing import Any, Callable

APP_DIR_NAME = "EPE-Tools"
CONFIG_FILENAME = "config.local.json"
CHROME_PROFILE_DIRNAME = "chrome_profile"

PLANTILLA_CONFIG: dict[str, dict[str, str]] = {
    "normalizer": {
        "url": "",
        "api_url": "",
        "usuario": "",
        "clave": "",
    },
    "sitegis": {
        "url": "",
        "usuario": "",
        "clave": "",
        "metodo": "",
        "simultaneas": "1",
    },
    "cromo": {
        "url": "",
    },
    "reportes": {
        "url": "",
    },
    "coordinacion": {
        "carpeta": "",
        "alias": "",
        "latido_s": "30",
        "vencimiento_s": "180",
    },
}


class ConfigError(ValueError):
    """Error al leer o validar el archivo de configuración local."""


def obtener_directorio_datos_local() -> Path:
    """Devuelve la carpeta local de configuración de usuario (%LOCALAPPDATA%\\EPE-Tools)."""
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / APP_DIR_NAME
    return Path.home() / "AppData" / "Local" / APP_DIR_NAME


def obtener_ruta_config_por_defecto() -> Path:
    """Devuelve la ruta por defecto de config.local.json."""
    return obtener_directorio_datos_local() / CONFIG_FILENAME


def obtener_ruta_perfil_chrome(ruta_base: str | Path | None = None) -> Path:
    """Devuelve y crea si hace falta la carpeta del perfil persistente de Chrome."""
    base = Path(ruta_base) if ruta_base is not None else obtener_directorio_datos_local()
    perfil = base / CHROME_PROFILE_DIRNAME
    perfil.mkdir(parents=True, exist_ok=True)
    return perfil


def _normalizar_config(raw: Any) -> dict[str, Any]:
    """Completa secciones y claves faltantes sin descartar valores existentes."""
    if not isinstance(raw, dict):
        raise ConfigError("El archivo de configuración debe ser un objeto JSON.")

    resultado: dict[str, Any] = copy.deepcopy(PLANTILLA_CONFIG)
    for clave, valor in raw.items():
        if clave in PLANTILLA_CONFIG and isinstance(valor, dict):
            for subclave in PLANTILLA_CONFIG[clave]:
                subval = valor.get(subclave, "")
                resultado[clave][subclave] = "" if subval is None else str(subval)
            for extra_k, extra_v in valor.items():
                if extra_k not in resultado[clave]:
                    resultado[clave][extra_k] = extra_v
        else:
            resultado[clave] = valor
    return resultado


def cargar_config(ruta_config: str | Path | None = None) -> dict[str, Any]:
    """Carga config.local.json o devuelve la estructura vacía si no existe."""
    ruta = Path(ruta_config) if ruta_config is not None else obtener_ruta_config_por_defecto()
    if not ruta.exists():
        return copy.deepcopy(PLANTILLA_CONFIG)

    try:
        contenido = ruta.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"No se pudo leer la configuración en '{ruta}': {exc}") from exc

    if not contenido.strip():
        raise ConfigError(f"El archivo de configuración '{ruta}' está vacío.")

    try:
        datos = json.loads(contenido)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"JSON inválido en '{ruta}': {exc}") from exc

    return _normalizar_config(datos)


def guardar_config(config: dict[str, Any], ruta_config: str | Path | None = None) -> Path:
    """Guarda la configuración de forma atómica en disco creando directorios padre."""
    ruta = Path(ruta_config) if ruta_config is not None else obtener_ruta_config_por_defecto()
    normalizada = _normalizar_config(config)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    tmp = ruta.with_name(f"{ruta.name}.tmp")
    tmp.write_text(json.dumps(normalizada, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, ruta)
    return ruta


def config_servicio_completa(config: dict[str, Any], servicio: str = "normalizer") -> bool:
    """Indica si el servicio tiene URL, usuario y clave cargados."""
    seccion = config.get(servicio)
    if not isinstance(seccion, dict):
        return False
    url = str(seccion.get("url", "")).strip()
    usuario = str(seccion.get("usuario", "")).strip()
    clave = str(seccion.get("clave", ""))
    return bool(url and usuario and clave)


def pedir_datos_servicio(
    config: dict[str, Any],
    servicio: str = "normalizer",
    *,
    input_fn: Callable[[str], str] = input,
    getpass_fn: Callable[[str], str] = getpass.getpass,
) -> dict[str, Any]:
    """Solicita por consola URL, usuario y clave para un servicio y actualiza el diccionario."""
    actual = config.get(servicio, {})
    url_actual = str(actual.get("url", "")).strip()
    usuario_actual = str(actual.get("usuario", "")).strip()
    clave_actual = str(actual.get("clave", ""))

    prompt_url = f"URL de {servicio}" + (f" [{url_actual}]" if url_actual else "") + ": "
    url_nueva = input_fn(prompt_url).strip() or url_actual

    prompt_usr = f"Usuario de {servicio}" + (f" [{usuario_actual}]" if usuario_actual else "") + ": "
    usuario_nuevo = input_fn(prompt_usr).strip() or usuario_actual

    prompt_clave = f"Clave de {servicio}" + (" [Enter para mantener actual]" if clave_actual else "") + ": "
    clave_nueva = getpass_fn(prompt_clave)
    if not clave_nueva and clave_actual:
        clave_nueva = clave_actual

    actualizada = _normalizar_config(config)
    actualizada[servicio]["url"] = url_nueva
    actualizada[servicio]["usuario"] = usuario_nuevo
    actualizada[servicio]["clave"] = clave_nueva
    return actualizada


def asegurar_config_servicio(
    servicio: str = "normalizer",
    ruta_config: str | Path | None = None,
    *,
    reconfigurar: bool = False,
    login_manual: bool = False,
    input_fn: Callable[[str], str] = input,
    getpass_fn: Callable[[str], str] = getpass.getpass,
) -> tuple[dict[str, Any], Path]:
    """Carga la configuración y pide datos por consola si faltan o se solicitó --reconfigurar."""
    ruta = Path(ruta_config) if ruta_config is not None else obtener_ruta_config_por_defecto()
    config = cargar_config(ruta)

    url_presente = bool(str(config.get(servicio, {}).get("url", "")).strip())
    completa = config_servicio_completa(config, servicio)
    config_custom_completa = ruta_config is not None and completa

    necesita_pedir = reconfigurar or (
        not config_custom_completa
        and not completa
        and not (login_manual and url_presente)
    )

    if necesita_pedir:
        config = pedir_datos_servicio(
            config,
            servicio,
            input_fn=input_fn,
            getpass_fn=getpass_fn,
        )
        guardar_config(config, ruta)

    return config, ruta


def asegurar_url_servicio(
    servicio: str,
    ruta_config: str | Path | None = None,
    *,
    reconfigurar: bool = False,
    input_fn: Callable[[str], str] = input,
) -> tuple[dict[str, Any], Path]:
    """Carga la configuración y pide solo la URL si falta (servicios con login manual)."""
    ruta = Path(ruta_config) if ruta_config is not None else obtener_ruta_config_por_defecto()
    config = cargar_config(ruta)
    actual = str(config[servicio].get("url", "")).strip()
    if actual and not reconfigurar:
        return config, ruta

    sufijo = " [Enter para mantener la actual]" if actual else ""
    nueva = _validar_url(servicio, input_fn(f"URL de {servicio}{sufijo}: ")) or actual
    if not nueva:
        raise ConfigError(f"Falta la URL de {servicio}.")
    config[servicio]["url"] = nueva
    guardar_config(config, ruta)
    return config, ruta


def _validar_url(servicio: str, url: str) -> str:
    """Acepta vacío o http(s). El mensaje no repite la URL para no mostrar direcciones internas."""
    limpia = url.strip()
    if limpia and not limpia.lower().startswith(("http://", "https://")):
        raise ConfigError(f"La URL de {servicio} debe empezar con http:// o https://")
    return limpia


def guardar_accesos(
    credenciales: dict[str, tuple[str, str, str]],
    urls: dict[str, str],
    ruta_config: str | Path | None = None,
) -> dict[str, Any]:
    """Guarda accesos cargados desde una interfaz, con las mismas reglas que --reconfigurar.

    credenciales: servicio -> (url, usuario, clave); un campo vacío mantiene el valor actual.
    urls: servicio que solo tiene URL -> url.
    """
    config = cargar_config(ruta_config)
    for servicio, (url, usuario, clave) in credenciales.items():
        respuestas = iter((_validar_url(servicio, url), usuario))
        config = pedir_datos_servicio(
            config, servicio, input_fn=lambda _: next(respuestas), getpass_fn=lambda _: clave
        )
    for servicio, url in urls.items():
        config[servicio]["url"] = _validar_url(servicio, url)
    guardar_config(config, ruta_config)
    return config
