"""CLI para verificar vinculación y estado intranet de clientes en Normalizer."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from epe_tools.config import ConfigError, asegurar_config_servicio
from epe_tools.estado_cliente import (
    OpcionesEstadoCliente,
    formatear_tiempo,
    procesar_clientes,
)
from epe_tools.fuentes import (
    DestinoCsvLocal,
    FuenteArchivoLocal,
    construir_columnas_salida,
)


def construir_parser() -> argparse.ArgumentParser:
    """Define los argumentos de línea de comandos para verificar.py."""
    parser = argparse.ArgumentParser(
        description="Verifica vinculación y estado de clientes desde .txt o .csv.",
    )
    parser.add_argument(
        "--entrada",
        default="clientes.txt",
        help="Archivo de entrada (.txt o .csv exportado de Google Sheets). Default: clientes.txt",
    )
    parser.add_argument(
        "--salida",
        default="resultados.csv",
        help="Archivo CSV de salida. Default: resultados.csv",
    )
    parser.add_argument(
        "--columna-id",
        default=None,
        help="Nombre de columna o índice (base 0) cuando la entrada es .csv con varias columnas.",
    )
    parser.add_argument(
        "--delimitador-entrada",
        default=None,
        help="Delimitador del CSV de entrada (',' o ';'). Si se omite, se autodetecta.",
    )
    parser.add_argument(
        "--delimitador",
        default=";",
        help="Delimitador del CSV de salida. Default: ';'",
    )
    parser.add_argument(
        "--caso",
        default=None,
        help="Etiqueta de caso opcional (ej: 2.5, 4, 5, 6) para incluir en la columna 'caso'.",
    )
    parser.add_argument(
        "--modo",
        choices=("api", "dom"),
        default="api",
        help=(
            "Modo de consulta: 'api' (lotes JSON con estado real, default) o 'dom' "
            "(fallback legacy; el tooltip puede mostrar 'Cliente Normalizado' en vez de estado)."
        ),
    )
    parser.add_argument(
        "--lote",
        type=int,
        default=50,
        help="Cantidad de clientes por consulta en --modo api. Default: 50",
    )
    parser.add_argument(
        "--ignorar-ssl",
        action="store_true",
        help="Ignora errores de certificado HTTPS en el navegador y consultas de red internas.",
    )
    parser.add_argument(
        "--limite",
        type=int,
        default=0,
        help="Procesar como máximo N clientes pendientes (0 = sin límite).",
    )
    parser.add_argument(
        "--ids",
        default=None,
        help="Lista de IDs separados por coma para prueba rápida (ignora --entrada).",
    )
    parser.add_argument(
        "--pausa",
        type=float,
        default=0.0,
        help="Pausa en segundos entre lotes (modo api) o entre clientes (modo dom). Default: 0.0",
    )
    parser.add_argument(
        "--max-errores",
        type=int,
        default=5,
        help="Cantidad de errores consecutivos para frenar automáticamente. Default: 5",
    )
    parser.add_argument(
        "--login-manual",
        action="store_true",
        help="Omite el login automático y espera confirmación manual en consola.",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Ruta alternativa al archivo JSON de configuración local.",
    )
    parser.add_argument(
        "--reconfigurar",
        action="store_true",
        help="Solicita nuevamente URL, usuario y clave de normalizer y los guarda.",
    )
    return parser


def _imprimir_progreso(evento: dict[str, Any]) -> None:
    """Muestra por consola el avance de cada cliente verificado."""
    norm = f" | norm: {evento['normalizado']}" if evento.get("normalizado") else ""
    print(
        f"[{evento['indice']}/{evento['total']}] {evento['porcentaje']:.0%}  "
        f"{evento['id']}: {evento['estado']}  |  estado: {evento['estado_intranet']}{norm}  |  "
        f"van {formatear_tiempo(evento['transcurrido'])}, "
        f"faltan aprox. {formatear_tiempo(evento['eta'])}"
    )


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada principal del CLI."""
    parser = construir_parser()
    args = parser.parse_args(argv)

    if args.lote < 1:
        print("El argumento --lote debe ser mayor o igual a 1.")
        return 1

    try:
        config, _ = asegurar_config_servicio(
            "normalizer",
            args.config,
            reconfigurar=args.reconfigurar,
            login_manual=args.login_manual,
        )
    except ConfigError as exc:
        print(f"Error de configuración: {exc}")
        return 1

    if args.ids:
        ids_brutos = [item.strip() for item in args.ids.split(",") if item.strip()]
        ids_unicos = list(dict.fromkeys(ids_brutos))
        modo_ids = True
    else:
        ruta_entrada = Path(args.entrada)
        if not ruta_entrada.exists():
            print(f"No se encontró el archivo de entrada: {ruta_entrada}")
            return 1
        try:
            fuente = FuenteArchivoLocal(
                ruta_entrada,
                columna_id=args.columna_id,
                delimitador=args.delimitador_entrada,
            )
            ids_unicos = fuente.cargar_ids()
        except Exception as exc:
            print(f"No se pudo leer '{ruta_entrada}': {exc}")
            return 1
        modo_ids = False

    if not ids_unicos:
        print("No hay IDs para procesar.")
        return 0

    columnas = construir_columnas_salida(args.caso)
    destino = DestinoCsvLocal(
        args.salida,
        columnas,
        delimitador=args.delimitador,
        sobrescribir=modo_ids,
    )

    try:
        ya_procesados = destino.cargar_procesados()
        if destino.backup_creado is not None:
            print(
                f"Esquema previo distinto detectado; se resguardó en '{destino.backup_creado}'."
            )
        if destino.reintentables_limpiados > 0:
            print(
                f"Se limpiaron {destino.reintentables_limpiados} filas previas con error para reintentarlas."
            )

        pendientes = [cid for cid in ids_unicos if cid not in ya_procesados]
        if args.limite > 0:
            pendientes = pendientes[: args.limite]

        if not pendientes:
            print(f"Todos los {len(ids_unicos)} clientes ya están procesados en '{args.salida}'.")
            return 0

        print(
            f"Modo: {args.modo.upper()} | Total únicos: {len(ids_unicos)} | "
            f"Ya procesados: {len(ya_procesados)} | A procesar: {len(pendientes)}"
        )

        opciones = OpcionesEstadoCliente(
            modo=args.modo,
            tamano_lote=args.lote,
            ignorar_ssl=args.ignorar_ssl,
            caso=args.caso,
            pausa=args.pausa,
            max_errores=args.max_errores,
            login_manual=args.login_manual,
        )

        resumen = procesar_clientes(
            pendientes,
            config,
            opciones,
            on_progress=_imprimir_progreso,
            on_result=destino.escribir_fila,
        )

        if resumen.detenido_por_errores:
            print(f"{args.max_errores} errores seguidos: freno para que revisen la página.")

        print(
            f"\nResumen ({resumen.procesados}/{resumen.total} clientes en "
            f"{formatear_tiempo(resumen.duracion_s)}):"
        )
        for estado, cantidad in sorted(resumen.conteos.items(), key=lambda par: (-par[1], par[0])):
            print(f"  - {estado}: {cantidad}")
    except KeyboardInterrupt:
        print("\nEjecución interrumpida por el usuario. El avance hasta acá quedó guardado.")
        return 130
    finally:
        destino.cerrar()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
