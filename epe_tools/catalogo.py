"""Catálogo de áreas técnicas y distritos por sucursal, leído del diálogo de "Casos Calles".

    py -m epe_tools.catalogo --actualizar          # lo lee del portal y lo guarda en esta PC
    py -m epe_tools.catalogo                       # muestra cantidades del catálogo guardado
    py -m epe_tools.catalogo --exportar-nombres    # versión solo con nombres, para el repo

El catálogo completo incluye los identificadores internos del portal: queda en
%LOCALAPPDATA%\\EPE-Tools\\catalogo\\ y nunca va al repositorio.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from epe_tools.config import ConfigError, asegurar_url_servicio, obtener_directorio_datos_local
from epe_tools.consola import CancelacionConCtrlC
from epe_tools.instancia import InstanciaUnica
from epe_tools.navegador import abrir_sesion_chrome
from epe_tools.reportes import (
    JS_TIENE_VIEJAS,
    SEL_AREA,
    SEL_DISTRITO,
    SEL_SUCURSAL,
    SUCURSALES_ESPERADAS,
    DescargaCancelada,
    ErrorReporte,
    NavegadorCerrado,
    OpcionesReportes,
    VisorReportes,
    normalizar_texto,
    sanear_mensaje,
)

VERSION = 1
RUTA_NOMBRES = Path(__file__).resolve().parent / "datos" / "catalogo.json"
NOTA = (
    "Nombres tal como los muestra el portal, que corta los de área a unos 30 caracteres: "
    "no completarlos a mano ni compararlos por igualdad con nombres completos."
)
INTENTOS_POR_SUCURSAL = 2
JS_OPCIONES = "s => Array.from(s.options).map(o => ({nombre: o.text, id: o.value}))"

Opcion = dict[str, Any]


def ruta_catalogo() -> Path:
    """Catálogo completo de esta PC, con identificadores internos."""
    return obtener_directorio_datos_local() / "catalogo" / "catalogo.json"


def opciones_reales(opciones: Sequence[Opcion]) -> list[Opcion]:
    """Descarta la opción vacía y 'TODAS' / 'TODOS'. No modifica los nombres."""
    return [o for o in opciones if normalizar_texto(o["nombre"]) not in ("", "todas", "todos")]


class LectorCatalogo(VisorReportes):
    """Recorre la cascada Sucursal -> Área -> Distrito sin ejecutar el reporte."""

    def _leer(self, frame: Any, selector: str) -> list[Opcion]:
        return frame.locator(selector).first.evaluate(JS_OPCIONES)

    def _elegir_y_leer(
        self, frame: Any, selector: str, nombre: str, dependiente: str, total: str, detalle: str
    ) -> list[Opcion]:
        """Elige por texto y devuelve la lista nueva del combo dependiente.

        La lista se da por completa cuando no queda ninguna opción anterior y está la de `total`
        ('TODAS' / 'TODOS'), que el portal siempre incluye.
        """
        otros = (SEL_AREA, SEL_DISTRITO) if selector == SEL_SUCURSAL else (SEL_DISTRITO,)
        self._elegir(frame, selector, nombre, otros)

        def nuevas() -> list[Opcion] | None:
            if frame.locator(dependiente).first.evaluate(JS_TIENE_VIEJAS):
                return None
            opciones = self._leer(frame, dependiente)
            return opciones if any(normalizar_texto(o["nombre"]) == total for o in opciones) else None

        opciones = self._hasta(nuevas, self.opciones.timeout_paso_s, detalle)
        if normalizar_texto(self._seleccionado(frame, selector)) != normalizar_texto(nombre):
            raise ErrorReporte(f"La selección cambió sola en el paso '{detalle}'.")
        return opciones_reales(opciones)

    def leer_sucursal(self, frame: Any, sucursal: Opcion) -> Opcion:
        """Áreas de una sucursal con sus distritos."""
        areas = self._elegir_y_leer(
            frame, SEL_SUCURSAL, sucursal["nombre"], SEL_AREA, "todas", "lista de áreas"
        )
        if not areas:
            raise ErrorReporte("El portal no informó ninguna área.")
        for area in areas:
            area["distritos"] = self._elegir_y_leer(
                frame, SEL_AREA, area["nombre"], SEL_DISTRITO, "todos", f"distritos de {area['nombre']}"
            )
        return {**sucursal, "areas": areas}

    def leer_catalogo(self, on_progress: Callable[[int, int, Opcion], None] | None = None) -> dict[str, Any]:
        """Lee todas las sucursales. Falla si alguna no se pudo leer completa."""
        frame = self._abrir_parametros()
        sucursales = opciones_reales(self._leer(frame, SEL_SUCURSAL))
        leidas: list[Opcion] = []
        fallidas: list[str] = []
        for indice, sucursal in enumerate(sucursales, start=1):
            for intento in range(1, INTENTOS_POR_SUCURSAL + 1):
                try:
                    if frame is None:
                        # Portal desde cero: así no llega tarde una lista del intento anterior
                        frame = self._abrir_parametros()
                    leida = self.leer_sucursal(frame, sucursal)
                    leidas.append(leida)
                    if on_progress is not None:
                        on_progress(indice, len(sucursales), leida)
                    break
                except (DescargaCancelada, NavegadorCerrado):
                    raise
                except Exception as exc:
                    frame = None
                    ultimo = intento == INTENTOS_POR_SUCURSAL
                    self.notificar_fn(
                        f"{sucursal['nombre']}: {sanear_mensaje(exc)}"
                        + ("" if ultimo else " Se vuelve a abrir el portal y se reintenta.")
                    )
                    if ultimo:
                        fallidas.append(sucursal["nombre"])
        if fallidas:
            raise ErrorReporte(
                f"No se pudo leer completo: {', '.join(fallidas)}. El catálogo anterior no se modificó."
            )
        return {
            "version": VERSION,
            "actualizado": datetime.now().astimezone().isoformat(timespec="seconds"),
            "nota": NOTA,
            "sucursales": leidas,
        }


def guardar_json(ruta: Path, contenido: dict[str, Any]) -> None:
    """Escribe en un temporal y lo reemplaza de forma atómica."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(f"{ruta.name}.{os.getpid()}.tmp")
    try:
        texto = json.dumps(contenido, ensure_ascii=False, indent=2) + "\n"
        temporal.write_text(texto, encoding="utf-8", newline="\n")
        os.replace(temporal, ruta)
    finally:
        temporal.unlink(missing_ok=True)


def cargar_catalogo(ruta: Path | None = None) -> dict[str, Any]:
    """Lee el catálogo guardado en esta PC."""
    try:
        catalogo = json.loads((ruta or ruta_catalogo()).read_text(encoding="utf-8"))
        if catalogo["version"] == VERSION and catalogo["sucursales"]:
            return catalogo
    except FileNotFoundError:
        raise ErrorReporte("Todavía no hay catálogo en esta PC. Usá --actualizar.") from None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise ErrorReporte("El catálogo guardado no se puede leer. Volvé a generarlo con --actualizar.")


def solo_nombres(catalogo: dict[str, Any]) -> dict[str, Any]:
    """Versión para el repositorio: arma la salida campo por campo, sin identificadores."""
    return {
        "version": catalogo["version"],
        "actualizado": catalogo["actualizado"][:10],
        "nota": NOTA,
        "sucursales": [
            {
                "nombre": sucursal["nombre"],
                "areas": [
                    {"nombre": area["nombre"], "distritos": [d["nombre"] for d in area["distritos"]]}
                    for area in sucursal["areas"]
                ],
            }
            for sucursal in catalogo["sucursales"]
        ],
    }


def resumir(catalogo: dict[str, Any]) -> list[str]:
    """Cantidades por sucursal y señales para revisar a mano."""
    lineas, avisos = [], []
    sucursales = catalogo["sucursales"]
    ancho = max(len(s["nombre"]) for s in sucursales)
    for sucursal in sucursales:
        areas = sucursal["areas"]
        distritos = sum(len(a["distritos"]) for a in areas)
        lineas.append(f"{sucursal['nombre']:<{ancho}}  {len(areas):>3} áreas  {distritos:>4} distritos")
        vacias = sum(not a["distritos"] for a in areas)
        if vacias:
            avisos.append(f"{sucursal['nombre']}: {vacias} áreas sin distritos.")
        if len({normalizar_texto(a["nombre"]) for a in areas}) < len(areas):
            avisos.append(f"{sucursal['nombre']}: hay áreas con el mismo nombre (puede ser por el corte).")
    todas = [a for s in sucursales for a in s["areas"]]
    total = sum(len(a["distritos"]) for a in todas)
    lineas.append(f"{'TOTAL':<{ancho}}  {len(todas):>3} áreas  {total:>4} distritos")
    if len(sucursales) != SUCURSALES_ESPERADAS:
        avisos.append(f"hay {len(sucursales)} sucursales y se esperaban {SUCURSALES_ESPERADAS}.")
    return lineas + [f"Aviso: {a}" for a in avisos]


def actualizar_catalogo(
    config: dict[str, Any],
    ruta: Path | None = None,
    opciones: OpcionesReportes | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Lee el catálogo del portal y lo guarda solo si está completo."""
    opts = opciones or OpcionesReportes(timeout_paso_s=20.0)
    on_progress = kwargs.pop("on_progress", None)
    with abrir_sesion_chrome(
        ruta_perfil=opts.ruta_perfil, ignore_https_errors=opts.ignorar_ssl
    ) as (contexto, pagina):
        lector = LectorCatalogo(contexto, pagina, config["reportes"], opts, **kwargs)
        catalogo = lector.leer_catalogo(on_progress)
    guardar_json(ruta or ruta_catalogo(), catalogo)
    return catalogo


def _actualizar_por_consola(args: argparse.Namespace) -> dict[str, Any]:
    config, _ = asegurar_url_servicio("reportes", args.config)
    ctrl_c = CancelacionConCtrlC()
    print("Abriendo el portal de reportes...")
    with ctrl_c:
        return actualizar_catalogo(
            config,
            opciones=OpcionesReportes(
                login_manual=args.login_manual, ignorar_ssl=args.ignorar_ssl, timeout_paso_s=20.0
            ),
            on_progress=lambda i, total, s: print(f"[{i}/{total}] {s['nombre']}"),
            cancel_event=ctrl_c.evento,
            input_fn=ctrl_c.input,
        )


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada. Devuelve 0 si se completó lo pedido."""
    parser = argparse.ArgumentParser(
        prog="py -m epe_tools.catalogo", description="Catálogo de áreas técnicas y distritos por sucursal."
    )
    accion = parser.add_mutually_exclusive_group()
    accion.add_argument("--actualizar", action="store_true", help="Lee el catálogo del portal de reportes.")
    accion.add_argument(
        "--exportar-nombres",
        action="store_true",
        help="Genera epe_tools/datos/catalogo.json solo con nombres, sin identificadores internos.",
    )
    parser.add_argument("--login-manual", action="store_true", help="Omite el login automático.")
    parser.add_argument("--ignorar-ssl", action="store_true", help="Ignora errores HTTPS del portal.")
    parser.add_argument("--config", default=None, help="Ruta alternativa al JSON de configuración local.")
    args = parser.parse_args(argv)

    instancia = InstanciaUnica()
    try:
        if args.actualizar:
            if not instancia.adquirir():
                print("Ya hay una revisión, una descarga o la app abierta en esta PC.")
                return 1
            catalogo = _actualizar_por_consola(args)
        else:
            catalogo = cargar_catalogo()
        print("\n".join(resumir(catalogo)))
        if args.actualizar:
            print(r"Guardado en %LOCALAPPDATA%\EPE-Tools\catalogo (con identificadores: no va al repo).")
        if args.exportar_nombres:
            guardar_json(RUTA_NOMBRES, solo_nombres(catalogo))
            print("Nombres exportados a epe_tools/datos/catalogo.json, sin identificadores.")
        return 0
    except ConfigError as exc:
        print(f"Error de configuración: {exc}")
    except (KeyboardInterrupt, NavegadorCerrado, DescargaCancelada):
        print("\nCancelado. El catálogo anterior no se modificó.")
        return 130
    except (RuntimeError, OSError) as exc:
        print(f"No se pudo completar: {sanear_mensaje(exc)}")
    finally:
        instancia.liberar()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
