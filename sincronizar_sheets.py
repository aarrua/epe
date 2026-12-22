"""CLI para sincronizar entradas y resultados entre Google Sheets y los CSV locales."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from epe_tools.fuentes import escribir_csv_atomico
from epe_tools.sheets_sync import (
    DECISION_LISTO,
    asegurar_hoja,
    cargar_config_sheets,
    construir_matriz_desde_csv,
    crear_servicio_sheets,
    escribir_entrada_csv,
    extraer_spreadsheet_id,
    filtrar_mapa_listos,
    guardar_config_sheets,
    leer_ids_desde_filas,
    leer_valores_hoja,
    matriz_desde_filas_mapa,
    reemplazar_hoja,
    resolver_ruta_config_sheets,
    resolver_ruta_credenciales,
    validar_ruta_fuera_del_repo,
)
from epe_tools.sitegis import COLUMNAS_MAPA


def _raiz_repo() -> Path:
    return Path(__file__).resolve().parent


def _cmd_configurar(args: argparse.Namespace) -> int:
    actual = cargar_config_sheets(args.config)

    print("Configuración local de Google Sheets (se guarda fuera del repositorio).")
    url_o_id = input(
        f"URL o ID de la planilla [{actual.get('spreadsheet_id', '')}]: "
    ).strip()
    spreadsheet_raw = url_o_id or str(actual.get("spreadsheet_id", ""))
    spreadsheet_id = extraer_spreadsheet_id(spreadsheet_raw)

    hoja_entrada = (
        input(f"Pestaña de entrada [{actual.get('hoja_entrada', 'Entrada')}]: ").strip()
        or str(actual.get("hoja_entrada", "Entrada"))
    )
    columna_id = (
        input(f"Columna de ID en entrada [{actual.get('columna_id', 'FSCLIENTID')}]: ").strip()
        or str(actual.get("columna_id", "FSCLIENTID"))
    )
    hoja_comparativa = (
        input(
            f"Pestaña comparativa [{actual.get('hoja_comparativa', 'Comparativa')}]: "
        ).strip()
        or str(actual.get("hoja_comparativa", "Comparativa"))
    )
    hoja_listos = (
        input(
            f"Pestaña listos para altura [{actual.get('hoja_listos', 'Listos_Altura')}]: "
        ).strip()
        or str(actual.get("hoja_listos", "Listos_Altura"))
    )
    hoja_mapa = (
        input(f"Pestaña mapa completo [{actual.get('hoja_mapa', 'Mapa')}]: ").strip()
        or str(actual.get("hoja_mapa", "Mapa"))
    )
    modo_auth = (
        input(
            f"Modo auth (service_account / oauth) [{actual.get('modo_auth', 'service_account')}]: "
        ).strip()
        or str(actual.get("modo_auth", "service_account"))
    )
    if modo_auth not in ("service_account", "oauth"):
        print(f"Modo inválido: {modo_auth}. Usá 'service_account' u 'oauth'.")
        return 1

    ruta_defecto = str(
        actual.get("ruta_credenciales")
        or resolver_ruta_credenciales(modo=modo_auth)
    )
    ruta_cred = (
        input(f"Ruta JSON de credenciales (fuera del repo) [{ruta_defecto}]: ").strip()
        or ruta_defecto
    )
    validar_ruta_fuera_del_repo(ruta_cred, _raiz_repo())

    nueva = {
        "spreadsheet_id": spreadsheet_id,
        "hoja_entrada": hoja_entrada,
        "columna_id": columna_id,
        "hoja_comparativa": hoja_comparativa,
        "hoja_listos": hoja_listos,
        "hoja_mapa": hoja_mapa,
        "modo_auth": modo_auth,
        "ruta_credenciales": ruta_cred,
    }
    destino = guardar_config_sheets(nueva, args.config)
    print(f"Configuración guardada en '{destino}'.")
    return 0


def _cmd_filtrar_listos(args: argparse.Namespace) -> int:
    ruta_comp = Path(args.comparativa)
    ruta_mapa = Path(args.mapa)
    if not ruta_comp.exists():
        print(f"No se encontró el archivo comparativa: {ruta_comp}")
        return 1
    if not ruta_mapa.exists():
        print(f"No se encontró el archivo mapa: {ruta_mapa}")
        return 1

    listos = filtrar_mapa_listos(ruta_comp, ruta_mapa, delimitador=";")
    escribir_csv_atomico(args.salida, COLUMNAS_MAPA, listos, delimitador=";")
    print(
        f"Generado '{args.salida}' con {len(listos)} clientes en {DECISION_LISTO}."
    )
    return 0


def _resolver_contexto_remoto(args: argparse.Namespace) -> tuple[dict, str, str, Path]:
    cfg = cargar_config_sheets(args.config)
    raw_id = args.spreadsheet or str(cfg.get("spreadsheet_id", ""))
    spreadsheet_id = extraer_spreadsheet_id(raw_id) if raw_id else ""
    modo = args.modo_auth or str(cfg.get("modo_auth", "service_account"))
    cred_raw = args.credenciales or str(cfg.get("ruta_credenciales", ""))
    ruta_cred = resolver_ruta_credenciales(cred_raw or None, modo=modo)
    return cfg, spreadsheet_id, modo, ruta_cred


def _cmd_bajar(args: argparse.Namespace) -> int:
    cfg, spreadsheet_id, modo, ruta_cred = _resolver_contexto_remoto(args)
    if not spreadsheet_id:
        print(
            "Falta spreadsheet_id. Ejecutá 'py sincronizar_sheets.py configurar' "
            "o pasá --spreadsheet."
        )
        return 1

    hoja = args.hoja or str(cfg.get("hoja_entrada", "Entrada"))
    columna_id = args.columna_id if args.columna_id is not None else str(cfg.get("columna_id", ""))

    servicio = crear_servicio_sheets(
        ruta_cred,
        modo=modo,
        raiz_repo=_raiz_repo(),
    )
    filas = leer_valores_hoja(servicio, spreadsheet_id, hoja)
    ids, col_detectada = leer_ids_desde_filas(filas, columna_id or None)

    if args.dry_run:
        print(
            f"[DRY-RUN] Pestaña '{hoja}': {len(ids)} IDs únicos detectados "
            f"en columna '{col_detectada}'. No se escribió ningún archivo."
        )
        return 0

    escribir_entrada_csv(args.salida, ids, columna_id=col_detectada)
    print(
        f"Guardados {len(ids)} IDs únicos (columna '{col_detectada}') en '{args.salida}'."
    )
    print(
        "Siguiente paso: "
        f'py verificar_mapa.py --entrada "{args.salida}" --columna-id "{col_detectada}" --caso <CASO>'
    )
    return 0


def _cmd_subir(args: argparse.Namespace) -> int:
    cfg, spreadsheet_id, modo, ruta_cred = _resolver_contexto_remoto(args)
    if not args.dry_run and not spreadsheet_id:
        print(
            "Falta spreadsheet_id. Ejecutá 'py sincronizar_sheets.py configurar' "
            "o pasá --spreadsheet."
        )
        return 1

    subir_comp = not args.solo_listos
    subir_listos = not args.solo_comparativa
    subir_mapa = bool(args.incluir_mapa)

    hoja_comp = args.hoja_comparativa or str(cfg.get("hoja_comparativa", "Comparativa"))
    hoja_listos = args.hoja_listos or str(cfg.get("hoja_listos", "Listos_Altura"))
    hoja_mapa = args.hoja_mapa or str(cfg.get("hoja_mapa", "Mapa"))

    cargas: list[tuple[str, list[list[str]]]] = []
    listos_locales: list[dict[str, str]] | None = None

    if subir_comp:
        ruta_comp = Path(args.comparativa)
        if not ruta_comp.exists():
            print(f"No se encontró el archivo comparativa: {ruta_comp}")
            return 1
        matriz_comp, _ = construir_matriz_desde_csv(ruta_comp, delimitador=";")
        cargas.append((hoja_comp, matriz_comp))

    if subir_listos or args.guardar_listos:
        ruta_comp = Path(args.comparativa)
        ruta_mapa = Path(args.mapa)
        if not ruta_comp.exists():
            print(f"No se encontró el archivo comparativa: {ruta_comp}")
            return 1
        if not ruta_mapa.exists():
            print(f"No se encontró el archivo mapa: {ruta_mapa}")
            return 1
        listos_locales = filtrar_mapa_listos(ruta_comp, ruta_mapa, delimitador=";")
        if subir_listos:
            cargas.append((hoja_listos, matriz_desde_filas_mapa(listos_locales)))

    if subir_mapa:
        ruta_mapa = Path(args.mapa)
        if not ruta_mapa.exists():
            print(f"No se encontró el archivo mapa: {ruta_mapa}")
            return 1
        matriz_mapa, _ = construir_matriz_desde_csv(
            ruta_mapa,
            delimitador=";",
            columnas_orden=COLUMNAS_MAPA,
        )
        cargas.append((hoja_mapa, matriz_mapa))

    if args.guardar_listos and listos_locales is not None and not args.dry_run:
        escribir_csv_atomico(args.guardar_listos, COLUMNAS_MAPA, listos_locales, delimitador=";")
        print(
            f"Exportado '{args.guardar_listos}' con {len(listos_locales)} clientes en {DECISION_LISTO}."
        )

    servicio = None
    if not args.dry_run:
        servicio = crear_servicio_sheets(
            ruta_cred,
            modo=modo,
            raiz_repo=_raiz_repo(),
        )

    for nombre_hoja, matriz in cargas:
        res = reemplazar_hoja(
            servicio,
            spreadsheet_id,
            nombre_hoja,
            matriz,
            dry_run=args.dry_run,
        )
        prefijo = "[DRY-RUN] " if res["dry_run"] else ""
        nota_creada = " (pestaña creada)" if res["hoja_creada"] else ""
        print(
            f"{prefijo}Pestaña '{res['hoja']}': {res['filas']} filas x {res['columnas']} columnas{nota_creada}."
        )

    return 0


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sincroniza lotes y resultados entre Google Sheets y CSV locales."
    )
    parser.add_argument(
        "--config",
        default=None,
        help=f"Ruta alternativa a {resolver_ruta_config_sheets()}.",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    p_cfg = sub.add_parser("configurar", help="Guarda la configuración local de Sheets.")
    p_cfg.set_defaults(func=_cmd_configurar)

    p_fil = sub.add_parser(
        "filtrar-listos",
        help="Filtra resultados_mapa.csv dejando solo LISTO_CALCULAR_ALTURA (offline).",
    )
    p_fil.add_argument("--comparativa", default="resultados_comparativa.csv")
    p_fil.add_argument("--mapa", default="resultados_mapa.csv")
    p_fil.add_argument("--salida", default="resultados_mapa_listos.csv")
    p_fil.set_defaults(func=_cmd_filtrar_listos)

    p_baj = sub.add_parser("bajar", help="Descarga IDs desde Google Sheets a un CSV local.")
    p_baj.add_argument("--spreadsheet", default=None)
    p_baj.add_argument("--hoja", default=None)
    p_baj.add_argument("--columna-id", default=None)
    p_baj.add_argument("--salida", default="entrada_sheets.csv")
    p_baj.add_argument("--credenciales", default=None)
    p_baj.add_argument("--modo-auth", choices=("service_account", "oauth"), default=None)
    p_baj.add_argument("--dry-run", action="store_true")
    p_baj.set_defaults(func=_cmd_bajar)

    p_sub = sub.add_parser("subir", help="Sube comparativa y listos para altura a Google Sheets.")
    p_sub.add_argument("--spreadsheet", default=None)
    p_sub.add_argument("--comparativa", default="resultados_comparativa.csv")
    p_sub.add_argument("--mapa", default="resultados_mapa.csv")
    p_sub.add_argument("--hoja-comparativa", default=None)
    p_sub.add_argument("--hoja-listos", default=None)
    p_sub.add_argument("--hoja-mapa", default=None)
    p_sub.add_argument("--guardar-listos", default=None)
    grupo = p_sub.add_mutually_exclusive_group()
    grupo.add_argument("--solo-comparativa", action="store_true")
    grupo.add_argument("--solo-listos", action="store_true")
    p_sub.add_argument("--incluir-mapa", action="store_true")
    p_sub.add_argument("--credenciales", default=None)
    p_sub.add_argument("--modo-auth", choices=("service_account", "oauth"), default=None)
    p_sub.add_argument("--dry-run", action="store_true")
    p_sub.set_defaults(func=_cmd_subir)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = construir_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"Error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
