"""CLI para descargar los reportes "Casos Calles" del portal de reportes."""

from __future__ import annotations

import argparse
from typing import Any

from epe_tools.config import ConfigError, asegurar_url_servicio
from epe_tools.consola import CancelacionConCtrlC
from epe_tools.coordinacion import InstanciaUnica
from epe_tools.reportes import (
    DescargaCancelada,
    ErrorReporte,
    NavegadorCerrado,
    OpcionesReportes,
    ResultadoSucursal,
    descargar_reportes,
    sanear_mensaje,
    semana_iso,
)


def construir_parser() -> argparse.ArgumentParser:
    """Define los argumentos de línea de comandos."""
    parser = argparse.ArgumentParser(
        description="Descarga un CSV por sucursal (caso 'Todos') desde el portal de reportes.",
    )
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument(
        "--sucursal",
        action="append",
        help="Sucursal por nombre completo o corto (ej: Centro). Se puede repetir.",
    )
    grupo.add_argument("--todas", action="store_true", help="Descarga todas las sucursales del portal.")
    parser.add_argument(
        "--login-manual",
        action="store_true",
        help="Omite el login automático y espera confirmación manual en consola.",
    )
    parser.add_argument(
        "--ignorar-ssl",
        action="store_true",
        help="Fallback para ignorar errores HTTPS si no alcanza con NODE_USE_SYSTEM_CA=1.",
    )
    parser.add_argument("--config", default=None, help="Ruta alternativa al JSON de configuración local.")
    parser.add_argument(
        "--reconfigurar", action="store_true", help="Vuelve a pedir la URL del portal de reportes."
    )
    return parser


def _imprimir_progreso(evento: dict[str, Any]) -> None:
    """Muestra el avance n/total solo con cantidades, sin datos de clientes."""
    res: ResultadoSucursal = evento["resultado"]
    prefijo = f"[{evento['indice']}/{evento['total']}] {res.sucursal}:"
    if not res.ok or res.reporte is None:
        print(f"{prefijo} FALLÓ - {res.error}")
        return
    casos = ", ".join(f"caso {caso}: {cant}" for caso, cant in res.reporte.conteos().items())
    print(f"{prefijo} OK - {res.reporte.filas} filas, {len(res.reporte.ids())} clientes únicos ({casos})")
    for aviso in res.reporte.advertencias(res.sucursal):
        print(f"    Aviso: {aviso}")


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada. Devuelve 0 solo si se descargaron todas las sucursales pedidas."""
    args = construir_parser().parse_args(argv)
    ctrl_c = CancelacionConCtrlC()
    instancia = InstanciaUnica()
    try:
        config, _ = asegurar_url_servicio("reportes", args.config, reconfigurar=args.reconfigurar)
        if not instancia.adquirir():
            print("Ya hay una revisión, otra descarga o la app abierta en esta PC.")
            return 1
        semana = semana_iso()
        print(f"Semana {semana}. Abriendo el portal de reportes...")
        with ctrl_c:
            resultados = descargar_reportes(
                config,
                None if args.todas else args.sucursal,
                OpcionesReportes(login_manual=args.login_manual, ignorar_ssl=args.ignorar_ssl),
                semana=semana,
                on_progress=_imprimir_progreso,
                cancel_event=ctrl_c.evento,
                input_fn=ctrl_c.input,
            )
    except ConfigError as exc:
        print(f"Error de configuración: {exc}")
        return 1
    except (KeyboardInterrupt, NavegadorCerrado, DescargaCancelada):
        print("\nCancelado. Los reportes ya descargados quedaron guardados.")
        return 130
    except ErrorReporte as exc:
        print(f"No se pudo descargar: {sanear_mensaje(exc)}")
        return 1
    finally:
        instancia.liberar()

    fallidas = [r for r in resultados if not r.ok]
    print(f"\nDescargadas {len(resultados) - len(fallidas)}/{len(resultados)} sucursales.")
    for res in resultados:
        if res.ok and res.ruta is not None:
            print(rf"Carpeta: %LOCALAPPDATA%\EPE-Tools\reportes\{res.ruta.parent.name}")
            break
    for res in fallidas:
        print(f"  - Falló {res.sucursal}: {res.error}")
    if fallidas:
        print("Para reintentar solo esas: py descargar_reportes.py --sucursal \"<nombre>\"")
    return 1 if fallidas or not resultados else 0


if __name__ == "__main__":
    raise SystemExit(main())
