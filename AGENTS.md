# AGENTS.md

Guía del proyecto para cualquier asistente de IA.

Herramienta en Python + Playwright que audita clientes de EPE en **Normalizer** (API interna por lotes o fallback DOM) y **SiteGIS/CROMO** (ubicación real en mapa vs. ficha), y cruza ambas fuentes de verdad para decidir qué hacer con cada cliente.

## Contexto para retomar

- **Objetivo:** leer una lista de IDs (`.txt` o `.csv` descargado de Google Sheets), consultar Normalizer y SiteGIS/CROMO y generar salidas locales compatibles con Excel y con `Silvio/EPE/calcular_alturas.py`. Reemplaza Macro Recorder.
- **Flujo Caso 1 (`verificar.py`):** entrada → perfil persistente + captura en memoria de endpoint/token `authorization` al ver `fsClientIds=` → `resultados.csv` (12 columnas, sin PII).
- **Flujo Dos Fuentes (`verificar_mapa.py`):** entrada → Normalizer (`resultados.csv` o `--normalizer-csv` existente) → SiteGIS/CROMO (`resultados_mapa.csv`, 14 columnas compatibles con `calcular_alturas.py`) → `resultados_comparativa.csv` (28 columnas con `decision` y `motivo_decision`). También admite `--solo-sitegis`.
- **Flujo App de escritorio (`app_escritorio.py`, `ADR 0011` y `0012`):** portal BIRT → un CSV por sucursal en `reportes\<semana ISO>\` → turno por (semana, sucursal, caso) en la carpeta compartida → Normalizer + SiteGIS + comparativa en `revisiones\...` → a la carpeta compartida van solo los conteos por decisión.
- **Portal de reportes (`ADR 0013`):** ignora el clic en el último reporte abierto; por eso siempre se pasa antes por "Comparación de GIS vs BDT". Esa opción tiene su propio "Run report": no confundirlo con el de "Casos Calles".
- **Catálogo de áreas y distritos (`epe_tools/catalogo.py`):** el completo, con identificadores internos, vive en `%LOCALAPPDATA%\EPE-Tools\catalogo\`; al repo va solo `epe_tools/datos/catalogo.json`, con nombres. Los nombres de área vienen cortados a unos 30 caracteres.
- **SiteGIS por lote (`ADR 0014`):** el predeterminado es `lote` (`/client` de a 50, 1 a 4 consultas simultáneas, 1 por defecto); el anterior queda como `individual`. Validado contra datos reales, sin casos "no encontrado" ni ambiguos disponibles. `/client` devuelve datos personales: del navegador solo salen los campos de `CAMPOS_CLIENT`.
- **ID de cliente:** es texto. Los grandes clientes usan `dígitos-dígitos`; nunca convertir a número ni quitar el guion.
- **Hallazgo real (`ADR 0006`):** el DOM (`i.normalizadoFont`) puede mostrar `"Cliente Normalizado"` cuando el campo real `estado` de la API es `"Sin datos"` (por `normalizado: "SI"`). Por eso `--modo api` es el modo principal y `--modo dom` queda solo como fallback.
- **Nota de dominio (`ADR 0007`):** `sucursal`, `area`, `distrito` y `distrito_id` en `resultados.csv` provienen de la ficha administrativa de Normalizer y **no reemplazan** el chequeo geográfico en mapa de SiteGIS. En caso de conflicto de vinculación, ficha o estado incompleto, siempre se marca `REVISAR_*`.
- **Selectores UI (disparo de captura y fallback DOM en Normalizer):** campo `input[formcontrolname="fsClientId"]`, botón `#btnBuscar`, candado `i.vinculadoFont` (`mattooltip` o fallback `aria-describedby`), ícono `i.normalizadoFont` (`aria-describedby` -> `text_content()` o fallback `mattooltip`).
- **Entorno:** Python 3.15.3 y Playwright 1.66.0 (sin dependencias externas adicionales). `NODE_USE_SYSTEM_CA=1` se configura automáticamente antes de iniciar Playwright (`epe_tools/navegador.py`).

## Estado actual

- `main`: incluye todo hasta el PR #6.
  - `feature/estado_cliente`, `feature/chequeo_distrito` y `fix/reauth-normalizer-401`.
  - `feature/app_escritorio` (PR #4 y #5): app tkinter, descarga BIRT, coordinación entre PCs, motor de revisión, instalador, lanzador y guía.
  - `feature/reportes_catalogo` (PR #6): arreglo del menú del portal, descarga de los reportes que faltan y catálogo de áreas y distritos.
- Rama `feature/sync_sheets` (sin mergear, decisión pendiente): sincronización con Google Sheets y `ADR 0010`.
- **Validado en vivo:**
  - La descarga de las 14 sucursales, la de los reportes que faltan y la lectura del catálogo.
  - El motor por consola (un caso completo, repetir y retomar) y el corte con Ctrl+C.
  - La coordinación con dos PCs por consola (bloqueo, corte brusco y vencimiento del turno).
  - La app con datos reales entre dos PCs (bloqueo con el alias de la otra, vista del resultado compartido y revisión en paralelo de otro caso).
- No queda nada de la app pendiente de validar.
- Rama `feature/velocidad_revision` (sin mergear): SiteGIS por lote, ya predeterminado. Falta probar una revisión completa desde la app y consultar la carga que admite el servidor antes de subir las consultas simultáneas.
- **Próximas ramas:** historial semanal en SQLite con borrado lógico y comparación entre semanas, dashboard, tipificación, `feature/calculo_altura`, `feature/normalizar` y versión web.

## Comandos
py -m pip install --user -r requirements.txt                                   # instalar dependencias
py verificar.py                                                                # Caso 1: Normalizer API en lotes de 50
py verificar.py --entrada hoja.csv --columna-id id                             # desde CSV de Google Sheets
py verificar_mapa.py                                                           # Comparativa completa (Normalizer + SiteGIS)
py verificar_mapa.py --normalizer-csv resultados.csv                           # Reusar CSV previo de Normalizer
py verificar_mapa.py --metodo-sitegis individual                               # método anterior de SiteGIS (ADR 0014)
py verificar_mapa.py --solo-sitegis                                            # Solo SiteGIS (resultados_mapa.csv)
py app_escritorio.py                                                           # App de escritorio (o iniciar_app.bat)
py descargar_reportes.py --todas                                               # Descargar los reportes de la semana
py -m epe_tools.catalogo --actualizar                                          # Leer áreas y distritos del portal
py -m epe_tools.catalogo --exportar-nombres                                    # Regenerar epe_tools/datos/catalogo.json
py -m epe_tools.revision --sucursal Centro --caso 2.5                          # Motor de revisión por consola
py -m epe_tools.coordinacion --segundos 60                                     # Probar la carpeta compartida
py -m compileall -q app_escritorio.py descargar_reportes.py verificar.py verificar_mapa.py epe_tools tests   # revisar sintaxis
py -m unittest discover -s tests -v                                            # pruebas unitarias offline
## Estructura

- `verificar.py`: CLI Caso 1 (estado del cliente en Normalizer)
- `verificar_mapa.py`: CLI comparativa de dos fuentes (Normalizer + SiteGIS/CROMO)
- `app_escritorio.py`: ventana tkinter; solo interfaz
- `descargar_reportes.py`: CLI de descarga del portal BIRT
- `iniciar_app.bat` / `instalar.bat`: lanzador sin consola e instalación de dependencias (ASCII y CRLF)
- `epe_tools/`: módulos reutilizables, sin `tkinter` (`config.py`, `navegador.py`, `fuentes.py`, `normalizer_api.py`, `estado_cliente.py`, `sitegis.py`, `comparativa.py`, `reportes.py`, `coordinacion.py`, `revision.py`, `tablero.py`, `tareas.py`, `consola.py`, `instancia.py`, `catalogo.py`)
- `epe_tools/datos/catalogo.json`: sucursales, áreas y distritos, solo nombres (generado, no editar a mano)
- `config.example.json`: plantilla vacía para `config.local.json` (el real vive en `%LOCALAPPDATA%\EPE-Tools\`)
- `tests/`: pruebas unitarias offline (`unittest`) con datos ficticios; `portal_falso.py` imita el portal de reportes y usa Chrome sin ventana
- `Silvio/EPE/`: scripts originales de referencia (no modificar mientras Silvio desarrolla `calcular_alturas.py`)
- `docs/entorno.md`: preparación de la PC para desarrollar
- `docs/guia_companeros.md`: puesta en marcha de la app en una PC nueva
- `docs/adr/`: registros de decisiones (`0001` a `0009`, `0011` a `0014`; el `0010` está en `feature/sync_sheets`)

## Reglas

- Windows sin permisos de administrador.
- No modificar nada dentro de `Silvio/EPE/` sin coordinación explícita.
- El repositorio es público: nunca incluir IDs reales, datos de clientes (`fullName`, `planRutaFolio`, `fullAddress`), URLs internas, IPs, credenciales, tokens JWT ni rutas con nombres de usuario de Windows (usar `%LOCALAPPDATA%` o rutas genéricas).
- No guardar credenciales ni tokens en el repositorio; la configuración real vive en `%LOCALAPPDATA%\EPE-Tools\config.local.json`, el token `authorization` vive solo en memoria y el login automático siempre tiene fallback a login manual.
- No leer ni mostrar los valores de `config.local.json` (claves, usuarios, URLs). Para diagnosticar, informar solo si cada campo está completo o vacío.
- En la carpeta compartida solo metadatos y cantidades: nunca IDs ni datos de clientes. Cada PC escribe solo sus archivos y nunca reabre uno existente para escribir (crear + `os.replace`, `ADR 0011`).
- Los registros y mensajes de la app no muestran IDs, URLs, rutas ni credenciales.
- Ante la duda, marcar `REVISAR` / `REVISAR_*` (o `NO_DISPONIBLE` para estado ausente); nunca suponer un estado.
- Cada cambio de comportamiento se anota en `CHANGELOG.md`.
- Cada decisión de diseño relevante lleva un ADR nuevo en `docs/adr/`. Los anteriores no se reescriben: se marcan como reemplazados.
- Los usuarios escriben en español. Explicar paso a paso y en detalle el porqué de los conceptos nuevos.
