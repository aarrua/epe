"""Datos de la grilla sucursal x caso: reportes locales + estado compartido. No importa tkinter."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from epe_tools.config import obtener_directorio_datos_local
from epe_tools.coordinacion import Coordinador, ErrorCoordinacion, EstadoCaso
from epe_tools.reportes import (
    REPORTES_DIRNAME,
    SUCURSALES_ESPERADAS,
    leer_reporte,
    reporte_corresponde,
    ruta_reporte,
)
from epe_tools.revision import sucursales_descargadas


@dataclass
class Tablero:
    """Foto de la semana para mostrar en pantalla."""

    semana: str
    sucursales: list[str] = field(default_factory=list)
    # Clientes por caso del reporte local; sin entrada si falta un reporte válido de esta semana
    clientes: dict[str, dict[str, int]] = field(default_factory=dict)
    estados: dict[tuple[str, str], EstadoCaso] = field(default_factory=dict)
    error_coordinacion: str = ""
    # Reportes que faltan esta semana; None si todavía no se pudo mirar
    faltantes: int | None = None


class LectorTablero:
    """Arma el tablero. Se usa desde un hilo de fondo: la carpeta de red puede demorar."""

    def __init__(self, dir_reportes: str | Path | None = None) -> None:
        self._dir = dir_reportes
        self._cache: dict[Path, tuple[int, dict[str, int] | None]] = {}

    def _conocidas(self) -> list[str]:
        """Sucursales vistas en cualquier semana, para mostrar la grilla antes de descargar."""
        raiz = Path(self._dir) if self._dir is not None else obtener_directorio_datos_local() / REPORTES_DIRNAME
        semanas = [c.name for c in raiz.iterdir() if c.is_dir()] if raiz.is_dir() else []
        return sorted({s for semana in semanas for s in sucursales_descargadas(semana, raiz)})

    def _conteos(self, ruta: Path, sucursal: str) -> dict[str, int] | None:
        """Clientes por caso, releyendo el archivo solo si cambió. None si no es válido."""
        try:
            marca = ruta.stat().st_mtime_ns
            if self._cache.get(ruta, (None,))[0] != marca:
                reporte = leer_reporte(ruta)
                valido = reporte_corresponde(reporte, sucursal)
                self._cache[ruta] = (marca, reporte.conteos() if valido else None)
            return self._cache[ruta][1]
        except (OSError, RuntimeError):
            return None

    def leer(self, config: dict[str, Any], semana: str) -> Tablero:
        """Nunca falla por la red: en ese caso devuelve el motivo y los datos locales."""
        tablero = Tablero(semana, self._conocidas())
        for sucursal in tablero.sucursales:
            conteos = self._conteos(ruta_reporte(sucursal, semana, self._dir), sucursal)
            if conteos is not None:
                tablero.clientes[sucursal] = conteos
        # En una PC nueva la grilla está vacía: ahí manda la cantidad esperada
        total = max(len(tablero.sucursales), SUCURSALES_ESPERADAS)
        tablero.faltantes = total - len(tablero.clientes)
        try:
            tablero.estados = Coordinador.desde_config(config).estados(semana, tablero.sucursales)
        except (ErrorCoordinacion, ValueError) as exc:
            tablero.error_coordinacion = str(exc)
        return tablero
