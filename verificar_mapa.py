"""CLI para auditar clientes en SiteGIS/CROMO y cruzarlos con Normalizer."""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

from epe_tools.comparativa import (
    cargar_csv_por_id,
    construir_comparativa,
    escribir_comparativa_csv,
    resumir_decisiones,
)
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
from epe_tools.navegador import NavegadorCerrado
from epe_tools.sitegis import (
    COLUMNAS_MAPA,
    METODOS,
    OpcionesSiteGis,
    es_fila_sitegis_reintentable,
    procesar_sitegis,
)


def construir_parser() -> argparse.ArgumentParser:
    """Define los argumentos de línea de comandos para verificar_mapa.py."""
    parser = argparse.ArgumentParser(
        description="Audita clientes en SiteGIS/CROMO y genera comparativa con Normalizer.",
    )
    parser.add_argument(
        "--entrada",
        default="clientes.txt",
        help="Archivo de entrada (.txt o .csv exportado de Google Sheets). Default: clientes.txt",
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
        help="Delimitador de los CSV de salida. Default: ';'",
    )
    parser.add_argument(
        "--salida-mapa",
        default="resultados_mapa.csv",
        help="CSV de salida de SiteGIS compatible con calcular_alturas.py. Default: resultados_mapa.csv",
    )
    parser.add_argument(
        "--salida-comparativa",
        default="resultados_comparativa.csv",
        help="CSV final con la comparativa Normalizer vs SiteGIS. Default: resultados_comparativa.csv",
    )
    parser.add_argument(
        "--salida-normalizer",
        default="resultados.csv",
        help="CSV intermedio de Normalizer cuando no se pasa --normalizer-csv. Default: resultados.csv",
    )
    parser.add_argument(
        "--normalizer-csv",
        default=None,
        help="Reutiliza un CSV ya generado por verificar.py en lugar de volver a consultar Normalizer.",
    )
    parser.add_argument(
        "--solo-sitegis",
        action="store_true",
        help="Ejecuta únicamente SiteGIS (--salida-mapa) sin consultar ni cruzar con Normalizer.",
    )
    parser.add_argument(
        "--modo-normalizer",
        choices=("api", "dom"),
        default="api",
        help="Modo de consulta para Normalizer ('api' por defecto o 'dom' fallback).",
    )
    parser.add_argument(
        "--lote",
        type=int,
        default=50,
        help="Cantidad de clientes por lote en Normalizer (--modo-normalizer api). Default: 50",
    )
    parser.add_argument(
        "--pausa",
        type=float,
        default=0.1,
        help="Pausa en segundos entre consultas de SiteGIS (y lotes de Normalizer). Default: 0.1",
    )
    parser.add_argument(
        "--metodo-sitegis",
        choices=METODOS,
        default=None,
        help="'lote' (por defecto) o 'individual' (método anterior). Si se omite: sitegis.metodo.",
    )
    parser.add_argument(
        "--simultaneas",
        type=int,
        choices=(1, 2, 3, 4),
        default=None,
        help="Consultas simultáneas a SiteGIS con el método 'lote'. Si se omite: sitegis.simultaneas o 1.",
    )
    parser.add_argument(
        "--max-errores",
        type=int,
        default=5,
        help="Cantidad de errores consecutivos para frenar automáticamente. Default: 5",
    )
    parser.add_argument(
        "--limite",
        type=int,
        default=0,
        help="Procesar como máximo N clientes pendientes por etapa (0 = sin límite).",
    )
    parser.add_argument(
        "--ids",
        default=None,
        help="Lista de IDs separados por coma para prueba rápida (ignora --entrada).",
    )
    parser.add_argument(
        "--caso",
        default=None,
        help="Etiqueta de caso opcional (ej: 2.5, 4, 5, 6).",
    )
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
    parser.add_argument(
        "--config",
        default=None,
        help="Ruta alternativa al archivo JSON de configuración local.",
    )
    parser.add_argument(
        "--reconfigurar",
        action="store_true",
        help="Solicita nuevamente URL, usuario y clave de los servicios necesarios.",
    )
    return parser


def _imprimir_progreso_normalizer(evento: dict[str, Any]) -> None:
    """Muestra avance de la etapa Normalizer."""
    norm = f" | norm: {evento['normalizado']}" if evento.get("normalizado") else ""
    print(
        f"[Normalizer {evento['indice']}/{evento['total']} | {evento['porcentaje']:.0%}] "
        f"{evento['id']}: {evento['estado']} | estado: {evento['estado_intranet']}{norm} | "
        f"ETA {formatear_tiempo(evento['eta'])}"
    )


def _imprimir_progreso_sitegis(evento: dict[str, Any]) -> None:
    """Muestra avance de la etapa SiteGIS."""
    aviso_dif = (
        f" [DIF FICHA: {evento['ficha_id_distrito']} {evento['ficha_distrito']}]"
        if evento.get("coincide_distrito") == "NO"
        else ""
    )
    area = evento.get("area_completa") or ""
    detalle = (
        f" ({evento['id_sucursal']}/{evento['id_area']}/{evento['id_distrito']}) {area}{aviso_dif}"
        if area
        else ""
    )
    print(
        f"[SiteGIS {evento['indice']}/{evento['total']} | {evento['porcentaje']:.0%} | "
        f"ETA {formatear_tiempo(evento['eta'])}] {evento['id']} -> {evento['estado']}{detalle}"
    )


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada principal del CLI de comparativa y SiteGIS."""
    parser = construir_parser()
    args = parser.parse_args(argv)

    if args.lote < 1:
        print("El argumento --lote debe ser mayor o igual a 1.")
        return 1
    if args.pausa < 0:
        print("El argumento --pausa no puede ser negativo.")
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

    try:
        config_actual: dict[str, Any] = {}
        if not args.solo_sitegis and not args.normalizer_csv:
            config_actual, _ = asegurar_config_servicio(
                "normalizer",
                args.config,
                reconfigurar=args.reconfigurar,
                login_manual=args.login_manual,
            )
        config_actual, _ = asegurar_config_servicio(
            "sitegis",
            args.config,
            reconfigurar=args.reconfigurar,
            login_manual=args.login_manual,
        )
    except ConfigError as exc:
        print(f"Error de configuración: {exc}")
        return 1

    inicio_total = time.time()
    por_id_norm: dict[str, dict[str, str]] = {}

    try:
        # 1. Etapa Normalizer (si corresponde)
        if not args.solo_sitegis:
            if args.normalizer_csv:
                ruta_norm = Path(args.normalizer_csv)
                if not ruta_norm.exists():
                    print(f"No se encontró el archivo --normalizer-csv: {ruta_norm}")
                    return 1
                por_id_norm = cargar_csv_por_id(ruta_norm, delimitador=None)
                if not por_id_norm:
                    print(
                        f"El archivo --normalizer-csv '{ruta_norm}' no contiene registros válidos "
                        "(está vacío o falta la columna 'id')."
                    )
                    return 1
                print(f"Normalizer cargado desde '{ruta_norm}' ({len(por_id_norm)} registros).")
            else:
                columnas_norm = construir_columnas_salida(args.caso)
                destino_norm = DestinoCsvLocal(
                    args.salida_normalizer,
                    columnas_norm,
                    delimitador=args.delimitador,
                    sobrescribir=modo_ids,
                )
                try:
                    ya_norm = destino_norm.cargar_procesados()
                    if destino_norm.backup_creado is not None:
                        print(f"Esquema previo en '{args.salida_normalizer}' resguardado en '{destino_norm.backup_creado}'.")
                    if destino_norm.reintentables_limpiados > 0:
                        print(f"Normalizer: limpiadas {destino_norm.reintentables_limpiados} filas previas con error.")

                    pendientes_norm = [cid for cid in ids_unicos if cid not in ya_norm]
                    if args.limite > 0:
                        pendientes_norm = pendientes_norm[: args.limite]

                    if pendientes_norm:
                        print(
                            f"\n--- Etapa 1/2: Normalizer ({args.modo_normalizer.upper()}) | "
                            f"Pendientes: {len(pendientes_norm)} ---"
                        )
                        resumen_norm = procesar_clientes(
                            pendientes_norm,
                            config_actual,
                            OpcionesEstadoCliente(
                                modo=args.modo_normalizer,
                                tamano_lote=args.lote,
                                ignorar_ssl=args.ignorar_ssl,
                                caso=args.caso,
                                pausa=args.pausa,
                                max_errores=args.max_errores,
                                login_manual=args.login_manual,
                            ),
                            on_progress=_imprimir_progreso_normalizer,
                            on_result=destino_norm.escribir_fila,
                        )
                        if resumen_norm.detenido_por_errores:
                            print(f"Normalizer frenó tras {args.max_errores} errores seguidos.")
                    else:
                        print(f"Normalizer: los {len(ids_unicos)} clientes ya están en '{args.salida_normalizer}'.")
                finally:
                    destino_norm.cerrar()

                por_id_norm = cargar_csv_por_id(args.salida_normalizer, delimitador=args.delimitador)

        # 2. Etapa SiteGIS/CROMO
        destino_sg = DestinoCsvLocal(
            args.salida_mapa,
            COLUMNAS_MAPA,
            delimitador=args.delimitador,
            sobrescribir=modo_ids,
            es_reintentable=es_fila_sitegis_reintentable,
        )
        try:
            ya_sg = destino_sg.cargar_procesados()
            if destino_sg.backup_creado is not None:
                print(f"Esquema previo en '{args.salida_mapa}' resguardado en '{destino_sg.backup_creado}'.")
            if destino_sg.reintentables_limpiados > 0:
                print(f"SiteGIS: limpiadas {destino_sg.reintentables_limpiados} filas reintentables previas.")

            pendientes_sg = [cid for cid in ids_unicos if cid not in ya_sg]
            if args.limite > 0:
                pendientes_sg = pendientes_sg[: args.limite]

            if pendientes_sg:
                etapa = "SiteGIS" if args.solo_sitegis else "Etapa 2/2: SiteGIS/CROMO"
                print(f"\n--- {etapa} | Pendientes: {len(pendientes_sg)} ---")
                resumen_sg = procesar_sitegis(
                    pendientes_sg,
                    config_actual,
                    OpcionesSiteGis(
                        pausa=args.pausa,
                        max_errores=args.max_errores,
                        login_manual=args.login_manual,
                        ignorar_ssl=args.ignorar_ssl,
                        metodo=args.metodo_sitegis,
                        simultaneas=args.simultaneas,
                    ),
                    on_progress=_imprimir_progreso_sitegis,
                    on_result=destino_sg.escribir_fila,
                )
                if resumen_sg.detenido_por_errores:
                    print(f"SiteGIS frenó tras {args.max_errores} errores seguidos.")
            else:
                print(f"SiteGIS: los {len(ids_unicos)} clientes ya están en '{args.salida_mapa}'.")
        finally:
            destino_sg.cerrar()

        # 3. Comparativa final
        if not args.solo_sitegis:
            por_id_sg = cargar_csv_por_id(args.salida_mapa, delimitador=args.delimitador)
            if args.limite > 0:
                ids_comparar = [cid for cid in ids_unicos if cid in por_id_norm or cid in por_id_sg]
            else:
                ids_comparar = ids_unicos

            filas_comp = construir_comparativa(
                ids_comparar,
                por_id_norm,
                por_id_sg,
                caso=args.caso,
            )
            escribir_comparativa_csv(
                args.salida_comparativa,
                filas_comp,
                delimitador=args.delimitador,
            )

            conteos_dec = resumir_decisiones(filas_comp)
            conflictos = conteos_dec.get("REVISAR_CONFLICTO_VINCULACION", 0) + conteos_dec.get(
                "REVISAR_CONFLICTO_FICHA", 0
            )
            print(
                f"\nComparativa guardada en '{args.salida_comparativa}' "
                f"({len(filas_comp)} clientes en {formatear_tiempo(time.time() - inicio_total)}):"
            )
            for decision, cant in sorted(conteos_dec.items(), key=lambda par: (-par[1], par[0])):
                print(f"  - {decision}: {cant}")
            print(f"Conflictos entre fuentes detectados: {conflictos}")
        else:
            print(
                f"\nSiteGIS finalizado en {formatear_tiempo(time.time() - inicio_total)}. "
                f"Salida: '{args.salida_mapa}'."
            )

    except NavegadorCerrado as exc:
        print(f"\n{exc}")
        return 1
    except KeyboardInterrupt:
        print("\nEjecución interrumpida por el usuario. El avance hasta acá quedó guardado.")
        return 130

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
