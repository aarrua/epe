"""Gestión del navegador Chrome con perfil persistente y autenticación."""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from playwright.sync_api import BrowserContext, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

from epe_tools.config import obtener_ruta_perfil_chrome
from epe_tools.instancia import InstanciaUnica

SELECTOR_BUSCADOR = 'input[formcontrolname="fsClientId"]'
SELECTOR_PASSWORD = 'input[type="password"]'
SELECTORES_USUARIO = (
    'input[formcontrolname*="user" i]',
    'input[formcontrolname*="mail" i]',
    'input[name*="user" i]',
    'input[name*="mail" i]',
    'input[name*="login" i]',
    'input[type="email"]',
    'input[type="text"]',
)
SELECTORES_BOTON_LOGIN = (
    'button[type="submit"]',
    'input[type="submit"]',
    'button:has-text("Ingresar")',
    'button:has-text("Iniciar")',
    'button:has-text("Acceder")',
    'button:has-text("Login")',
)
SELECTORES_CAPTCHA_O_2FA = (
    'iframe[src*="recaptcha" i]',
    'iframe[src*="hcaptcha" i]',
    'iframe[src*="turnstile" i]',
    '[class*="captcha" i]',
    'input[name*="otp" i]',
    'input[name*="2fa" i]',
    'input[autocomplete="one-time-code"]',
)


class NavegadorCerrado(RuntimeError):
    """Se cerró Chrome: no tiene sentido seguir consultando ni reintentar."""


class PerfilEnUso(RuntimeError):
    """Otra tarea de esta PC está usando el perfil de Chrome de la herramienta."""


def _primer_visible(pagina: Page, selectores: tuple[str, ...]) -> Any | None:
    """Devuelve el primer locator visible dentro de la lista de selectores."""
    for selector in selectores:
        loc = pagina.locator(selector)
        try:
            cantidad = loc.count()
        except Exception:
            continue
        for idx in range(cantidad):
            candidato = loc.nth(idx)
            try:
                if candidato.is_visible():
                    return candidato
            except Exception:
                continue
    return None


def _hay_captcha_o_2fa(pagina: Page) -> bool:
    """Detecta señales visibles de captcha o verificación en dos pasos."""
    return _primer_visible(pagina, SELECTORES_CAPTCHA_O_2FA) is not None


def _esta_listo(
    pagina: Page,
    *,
    selector_listo: str = SELECTOR_BUSCADOR,
    verificar_listo_fn: Callable[[Page], bool] | None = None,
    timeout_ms: int = 2000,
) -> bool:
    """Verifica si la aplicación destino ya terminó de cargar tras el login."""
    if verificar_listo_fn is not None:
        pasos = max(1, timeout_ms // 250)
        for _ in range(pasos):
            try:
                if verificar_listo_fn(pagina):
                    return True
            except Exception:
                pass
            try:
                pagina.wait_for_timeout(250)
            except Exception:
                break
        return False

    try:
        pagina.locator(selector_listo).first.wait_for(state="visible", timeout=timeout_ms)
        return True
    except Exception:
        return False


def _intentar_login_automatico(
    pagina: Page,
    usuario: str,
    clave: str,
    *,
    selector_listo: str = SELECTOR_BUSCADOR,
    verificar_listo_fn: Callable[[Page], bool] | None = None,
    timeout_login_ms: int = 8000,
) -> tuple[bool, str]:
    """Intenta completar un formulario de login estándar si está visible."""
    if _hay_captcha_o_2fa(pagina):
        return False, "Se detectó captcha o verificación en dos pasos."

    campo_clave = _primer_visible(pagina, (SELECTOR_PASSWORD,))
    if campo_clave is None:
        return False, "No se detectó el formulario de login."

    campo_usuario = _primer_visible(pagina, SELECTORES_USUARIO)
    if campo_usuario is None:
        return False, "No se encontró el campo de usuario."

    campo_usuario.fill(usuario)
    campo_clave.fill(clave)

    boton = _primer_visible(pagina, SELECTORES_BOTON_LOGIN)
    if boton is not None:
        boton.click()
    else:
        campo_clave.press("Enter")

    if _esta_listo(
        pagina,
        selector_listo=selector_listo,
        verificar_listo_fn=verificar_listo_fn,
        timeout_ms=timeout_login_ms,
    ):
        return True, "Sesión iniciada automáticamente."

    if _hay_captcha_o_2fa(pagina):
        return False, "La aplicación pidió captcha o verificación en dos pasos."

    return False, "No se confirmó el acceso tras intentar iniciar sesión."


def preparar_sesion_pagina(
    pagina: Page,
    config_servicio: dict[str, Any],
    *,
    login_manual: bool = False,
    selector_listo: str = SELECTOR_BUSCADOR,
    verificar_listo_fn: Callable[[Page], bool] | None = None,
    mensaje_manual: str = "Iniciá sesión, andá al buscador de clientes y apretá Enter acá...",
    input_fn: Callable[[str], str] = input,
    notificar_fn: Callable[[str], None] = print,
) -> None:
    """Navega al sistema configurado y resuelve el login automático o manual."""
    url = str(config_servicio.get("url", "")).strip()
    usuario = str(config_servicio.get("usuario", "")).strip()
    clave = str(config_servicio.get("clave", ""))

    if url:
        pagina.goto(url, wait_until="domcontentloaded")

    if _esta_listo(
        pagina,
        selector_listo=selector_listo,
        verificar_listo_fn=verificar_listo_fn,
        timeout_ms=2500,
    ):
        return

    if not login_manual and usuario and clave:
        try:
            try:
                pagina.locator(SELECTOR_PASSWORD).first.wait_for(state="visible", timeout=2500)
            except PlaywrightTimeoutError:
                pass

            if _esta_listo(
                pagina,
                selector_listo=selector_listo,
                verificar_listo_fn=verificar_listo_fn,
                timeout_ms=500,
            ):
                return

            ok, motivo = _intentar_login_automatico(
                pagina,
                usuario,
                clave,
                selector_listo=selector_listo,
                verificar_listo_fn=verificar_listo_fn,
            )
            if ok:
                notificar_fn(motivo)
                return
            notificar_fn(f"Login automático no completado: {motivo}")
        except Exception as exc:
            notificar_fn(f"Login automático falló ({exc}); se pasa a login manual.")

    input_fn(mensaje_manual)


def configurar_entorno_certificados_sistema() -> str:
    """Habilita el almacén de certificados del sistema para el proceso Node.js de Playwright."""
    return os.environ.setdefault("NODE_USE_SYSTEM_CA", "1")


@contextmanager
def _perfil_reservado(perfil: Path) -> Iterator[None]:
    """Evita que una revisión y una descarga abran a la vez el mismo perfil de Chrome."""
    reserva = InstanciaUnica(perfil.with_name(f"{perfil.name}.lock"))
    if not reserva.adquirir():
        raise PerfilEnUso(
            "Ya hay una revisión o una descarga usando Chrome en esta PC. Esperá a que termine."
        )
    try:
        yield
    finally:
        reserva.liberar()


@contextmanager
def abrir_sesion_chrome(
    *,
    ruta_perfil: str | Path | None = None,
    headless: bool = False,
    ignore_https_errors: bool = False,
) -> Iterator[tuple[BrowserContext, Page]]:
    """Abre Chrome con perfil persistente y devuelve el contexto y la pestaña principal."""
    perfil = Path(ruta_perfil) if ruta_perfil is not None else obtener_ruta_perfil_chrome()
    perfil.mkdir(parents=True, exist_ok=True)
    configurar_entorno_certificados_sistema()

    with _perfil_reservado(perfil), sync_playwright() as p:
        contexto = p.chromium.launch_persistent_context(
            user_data_dir=str(perfil),
            channel="chrome",
            headless=headless,
            ignore_https_errors=ignore_https_errors,
            # Si no, ante Ctrl+C el driver mata a Chrome antes de que se pueda cerrar en orden
            handle_sigint=False,
        )
        try:
            pagina = contexto.pages[0] if contexto.pages else contexto.new_page()
            yield contexto, pagina
        finally:
            try:
                contexto.close()
            except Exception:
                pass  # Chrome ya se cerró: no tapar el motivo original con un error de cierre
