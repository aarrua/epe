"""Abstracción de fuentes de entrada y persistencia de resultados."""

from __future__ import annotations

import csv
import os
import time
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

CODIFICACIONES_ENTRADA = ("utf-8-sig", "utf-8", "windows-1252")
NOMBRES_COLUMNA_ID_POR_DEFECTO = ("id", "id_cliente", "cliente_id", "cliente", "nis", "suministro")
COLUMNAS_SALIDA = (
    "id",
    "caso",
    "estado",
    "estado_intranet",
    "normalizado",
    "sucursal",
    "area",
    "distrito",
    "distrito_id",
    "calle",
    "altura",
    "detalle",
)


class FuenteClientes(Protocol):
    """Contrato de lectura de IDs de clientes para desacoplar CLI y orígenes externos."""

    def cargar_ids(self) -> list[str]:
        """Devuelve la lista de IDs deduplicados manteniendo su orden."""


class DestinoResultados(Protocol):
    """Contrato de persistencia incremental y reanudable de resultados."""

    def cargar_procesados(self) -> set[str]:
        """Devuelve los IDs ya procesados y prepara el destino para agregar filas."""

    def escribir_fila(self, fila: dict[str, Any]) -> None:
        """Persiste una fila de resultado."""

    def cerrar(self) -> None:
        """Libera recursos asociados al destino."""


def leer_texto_con_fallback(ruta: str | Path) -> str:
    """Lee un archivo de texto intentando UTF-8 (con o sin BOM) y luego Windows-1252."""
    datos = Path(ruta).read_bytes()
    ultimo_error: UnicodeDecodeError | None = None
    for encoding in CODIFICACIONES_ENTRADA:
        try:
            return datos.decode(encoding)
        except UnicodeDecodeError as exc:
            ultimo_error = exc
    raise UnicodeDecodeError(
        ultimo_error.encoding if ultimo_error else "utf-8",
        datos,
        ultimo_error.start if ultimo_error else 0,
        ultimo_error.end if ultimo_error else 1,
        "No se pudo decodificar el archivo con UTF-8 ni Windows-1252.",
    )


def autodetectar_delimitador_csv(texto: str) -> str:
    """Detecta si un CSV usa ',' o ';' mirando las primeras líneas no vacías."""
    muestra = [linea for linea in texto.splitlines() if linea.strip()][:5]
    if not muestra:
        return ","
    encabezado = muestra[0]
    try:
        dialecto = csv.Sniffer().sniff("\n".join(muestra), delimiters=",;")
        if dialecto.delimiter in (",", ";"):
            return dialecto.delimiter
    except csv.Error:
        pass
    return ";" if encabezado.count(";") > encabezado.count(",") else ","


def _deduplicar_ids(ids: Sequence[str]) -> list[str]:
    """Limpia espacios, descarta vacíos y elimina duplicados conservando el orden."""
    vistos: set[str] = set()
    resultado: list[str] = []
    for raw in ids:
        cid = raw.strip()
        if cid and cid not in vistos:
            vistos.add(cid)
            resultado.append(cid)
    return resultado


def _resolver_indice_columna(
    encabezados: Sequence[str],
    columna_id: str | int | None,
) -> tuple[int, bool]:
    """Resuelve qué columna contiene el ID y si la primera fila es encabezado."""
    if not encabezados:
        raise ValueError("El archivo CSV está vacío.")

    if len(encabezados) == 1 and columna_id is None:
        primero = encabezados[0].strip().lower()
        tiene_encabezado = primero in NOMBRES_COLUMNA_ID_POR_DEFECTO
        return 0, tiene_encabezado

    if columna_id is not None:
        col_str = str(columna_id).strip()
        # Coincidencia exacta por nombre de encabezado
        for idx, nombre in enumerate(encabezados):
            if nombre.strip() == col_str:
                return idx, True
        # Coincidencia insensible a mayúsculas por nombre
        col_lower = col_str.lower()
        for idx, nombre in enumerate(encabezados):
            if nombre.strip().lower() == col_lower:
                return idx, True
        # Índice numérico base 0
        if col_str.isdigit():
            indice = int(col_str)
            if 0 <= indice < len(encabezados):
                return indice, True
            raise ValueError(
                f"Índice de columna {indice} fuera de rango (el CSV tiene {len(encabezados)} columnas)."
            )
        disponibles = ", ".join(repr(h.strip()) for h in encabezados)
        raise ValueError(f"No se encontró la columna '{col_str}'. Columnas disponibles: {disponibles}")

    # Varias columnas sin --columna-id explícita: buscar nombres estándar de ID
    for candidato in NOMBRES_COLUMNA_ID_POR_DEFECTO:
        for idx, nombre in enumerate(encabezados):
            if nombre.strip().lower() == candidato:
                return idx, True

    disponibles = ", ".join(f"{i}: {h.strip()!r}" for i, h in enumerate(encabezados))
    raise ValueError(
        "El CSV tiene varias columnas y no se detectó automáticamente la columna de ID. "
        f"Indicá --columna-id. Columnas encontradas: {disponibles}"
    )


def cargar_clientes_archivo(
    ruta: str | Path,
    *,
    columna_id: str | int | None = None,
    delimitador: str | None = None,
) -> list[str]:
    """Carga IDs deduplicados desde un archivo .txt o .csv (Google Sheets)."""
    path = Path(ruta)
    texto = leer_texto_con_fallback(path)

    if path.suffix.lower() == ".csv":
        delim = delimitador if delimitador is not None else autodetectar_delimitador_csv(texto)
        filas = list(csv.reader(texto.splitlines(), delimiter=delim))
        filas_no_vacias = [fila for fila in filas if any(celda.strip() for celda in fila)]
        if not filas_no_vacias:
            return []

        indice_col, tiene_encabezado = _resolver_indice_columna(filas_no_vacias[0], columna_id)
        filas_datos = filas_no_vacias[1:] if tiene_encabezado else filas_no_vacias
        crudos = [
            fila[indice_col] if indice_col < len(fila) else ""
            for fila in filas_datos
        ]
        return _deduplicar_ids(crudos)

    return _deduplicar_ids(texto.splitlines())


def construir_columnas_salida(caso: str | None = None) -> list[str]:
    """Devuelve el esquema estándar de columnas del CSV de salida."""
    _ = caso  # La columna 'caso' permanece fija para mantener estable el esquema CSV.
    return list(COLUMNAS_SALIDA)


def es_fila_reintentable(fila: dict[str, str]) -> bool:
    """Indica si una fila previa falló por error transitorio y debe reintentarse."""
    estado = (fila.get("estado") or "").strip()
    return estado.startswith("ERROR") or estado == "REVISAR (no se pudo leer)"


def escribir_csv_atomico(
    ruta: str | Path,
    columnas: Sequence[str],
    filas: Sequence[dict[str, Any]],
    *,
    delimitador: str = ";",
) -> Path:
    """Escribe un CSV en un archivo temporal y lo reemplaza de forma atómica."""
    destino = Path(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(f"{destino.name}.{os.getpid()}.tmp")

    with tmp.open("w", newline="", encoding="utf-8-sig") as f:
        escritor = csv.DictWriter(
            f,
            fieldnames=list(columnas),
            delimiter=delimitador,
            extrasaction="ignore",
        )
        escritor.writeheader()
        for fila in filas:
            escritor.writerow({col: fila.get(col, "") for col in columnas})

    os.replace(tmp, destino)
    return destino


def cargar_progreso_csv(
    ruta: str | Path,
    columnas: Sequence[str],
    *,
    delimitador: str = ";",
    es_reintentable: Callable[[dict[str, str]], bool] | None = None,
) -> tuple[set[str], bool, int, Path | None]:
    """Lee resultados previos, respalda si cambió el esquema y limpia errores atómicamente."""
    destino = Path(ruta)
    if not destino.exists() or destino.stat().st_size == 0:
        return set(), True, 0, None

    texto = leer_texto_con_fallback(destino)
    lector = csv.DictReader(texto.splitlines(), delimiter=delimitador)
    columnas_esperadas = list(columnas)

    if lector.fieldnames != columnas_esperadas:
        backup = destino.with_name(f"{destino.stem}_anterior_{int(time.time())}{destino.suffix}")
        os.replace(destino, backup)
        return set(), True, 0, backup

    criterio_reintento = es_reintentable or es_fila_reintentable
    ya_procesados: set[str] = set()
    filas_validas: list[dict[str, Any]] = []
    reintentables = 0

    for fila in lector:
        cid = (fila.get("id") or "").strip()
        if not cid:
            continue
        if criterio_reintento(fila):
            reintentables += 1
        else:
            filas_validas.append(fila)
            ya_procesados.add(cid)

    if reintentables > 0:
        escribir_csv_atomico(destino, columnas_esperadas, filas_validas, delimitador=delimitador)

    return ya_procesados, False, reintentables, None


class FuenteArchivoLocal:
    """Implementación local de FuenteClientes para archivos .txt o .csv."""

    def __init__(
        self,
        ruta: str | Path,
        *,
        columna_id: str | int | None = None,
        delimitador: str | None = None,
    ) -> None:
        self.ruta = Path(ruta)
        self.columna_id = columna_id
        self.delimitador = delimitador

    def cargar_ids(self) -> list[str]:
        return cargar_clientes_archivo(
            self.ruta,
            columna_id=self.columna_id,
            delimitador=self.delimitador,
        )


class DestinoCsvLocal:
    """Implementación local de DestinoResultados con escritura incremental y reanudación."""

    def __init__(
        self,
        ruta: str | Path,
        columnas: Sequence[str],
        *,
        delimitador: str = ";",
        sobrescribir: bool = False,
        es_reintentable: Callable[[dict[str, str]], bool] | None = None,
    ) -> None:
        self.ruta = Path(ruta)
        self.columnas = list(columnas)
        self.delimitador = delimitador
        self.sobrescribir = sobrescribir
        self.es_reintentable = es_reintentable
        self._archivo = None
        self._escritor: csv.DictWriter | None = None
        self.reintentables_limpiados = 0
        self.backup_creado: Path | None = None

    def cargar_procesados(self) -> set[str]:
        if self.sobrescribir:
            escribir_csv_atomico(self.ruta, self.columnas, [], delimitador=self.delimitador)
            self._abrir_append(escribir_encabezado=False)
            return set()

        ya_procesados, escribir_encabezado, limpiados, backup = cargar_progreso_csv(
            self.ruta,
            self.columnas,
            delimitador=self.delimitador,
            es_reintentable=self.es_reintentable,
        )
        self.reintentables_limpiados = limpiados
        self.backup_creado = backup
        self._abrir_append(escribir_encabezado=escribir_encabezado)
        return ya_procesados

    def _abrir_append(self, *, escribir_encabezado: bool) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self._archivo = self.ruta.open("a", newline="", encoding="utf-8-sig")
        self._escritor = csv.DictWriter(
            self._archivo,
            fieldnames=self.columnas,
            delimiter=self.delimitador,
            extrasaction="ignore",
        )
        if escribir_encabezado:
            self._escritor.writeheader()
            self._archivo.flush()

    def escribir_fila(self, fila: dict[str, Any]) -> None:
        if self._escritor is None or self._archivo is None:
            raise RuntimeError("El destino CSV no fue inicializado con cargar_procesados().")
        self._escritor.writerow({col: fila.get(col, "") for col in self.columnas})
        self._archivo.flush()

    def cerrar(self) -> None:
        if self._archivo is not None:
            self._archivo.close()
            self._archivo = None
            self._escritor = None
