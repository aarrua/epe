# AGENTS.md

Guía del proyecto para cualquier asistente de IA.

Herramienta en Python + Playwright que audita clientes de EPE en **Normalizer** (API interna por lotes o fallback DOM) y **SiteGIS/CROMO** (ubicación real en mapa vs. ficha), y cruza ambas fuentes de verdad para decidir qué hacer con cada cliente.

## Contexto para retomar

- **Objetivo:** leer una lista de IDs (`.txt` o `.csv` descargado de Google Sheets), consultar Normalizer y SiteGIS/CROMO y generar salidas locales compatibles con Excel y con `Silvio/EPE/calcular_alturas.py`. Reemplaza Macro Recorder.
- **Flujo Caso 1 (`verificar.py`):** entrada → perfil persistente + captura en memoria de endpoint/token `authorization` al ver `fsClientIds=` → `resultados.csv` (12 columnas, sin PII).
- **Flujo Dos Fuentes (`verificar_mapa.py`):** entrada → Normalizer (`resultados.csv` o `--normalizer-csv` existente) → SiteGIS/CROMO (`resultados_mapa.csv`, 14 columnas compatibles con `calcular_alturas.py`) → `resultados_comparativa.csv` (28 columnas con `decision` y `motivo_decision`). También admite `--solo-sitegis`.
- **Hallazgo real (`ADR 0006`):** el DOM (`i.normalizadoFont`) puede mostrar `"Cliente Normalizado"` cuando el campo real `estado` de la API es `"Sin datos"` (por `normalizado: "SI"`). Por eso `--modo api` es el modo principal y `--modo dom` queda solo como fallback.
- **Nota de dominio (`ADR 0007`):** `sucursal`, `area`, `distrito` y `distrito_id` en `resultados.csv` provienen de la ficha administrativa de Normalizer y **no reemplazan** el chequeo geográfico en mapa de SiteGIS. En caso de conflicto de vinculación, ficha o estado incompleto, siempre se marca `REVISAR_*`.
- **Selectores UI (disparo de captura y fallback DOM en Normalizer):** campo `input[formcontrolname="fsClientId"]`, botón `#btnBuscar`, candado `i.vinculadoFont` (`mattooltip` o fallback `aria-describedby`), ícono `i.normalizadoFont` (`aria-describedby` -> `text_content()` o fallback `mattooltip`).
- **Entorno:** Python 3.15.3 y Playwright 1.66.0 (sin dependencias externas adicionales). `NODE_USE_SYSTEM_CA=1` se configura automáticamente antes de iniciar Playwright (`epe_tools/navegador.py`).

## Estado actual

- Rama `feature/estado_cliente`: consulta API por lotes de Normalizer validada en vivo (715 clientes sin `REVISAR`), commiteada y pusheada (`33b1486`).
- Rama `feature/chequeo_distrito` (creada desde `feature/estado_cliente`): `epe_tools/sitegis.py`, `epe_tools/comparativa.py`, `verificar_mapa.py`, ADRs `0007`–`0009` y tests offline (45/45 OK) listos; validada en vivo sobre 715 clientes (`660 LISTO_CALCULAR_ALTURA`, `32 OMITIR_DESVINCULADO`, `22 ERROR_COMERCIAL`, `1 CAMBIO_DISTRITO`, `0 REVISAR_*`). Pendiente mergear primero `feature/estado_cliente` → `main` y luego `feature/chequeo_distrito` → `main`.
- **Ramas planificadas a futuro:** `feature/calculo_altura`, `feature/normalizar`, `feature/sync_sheets` y `feature/app_escritorio`.

## Comandos
py -m pip install --user -r requirements.txt                                   # instalar dependencias
py verificar.py                                                                # Caso 1: Normalizer API en lotes de 50
py verificar.py --entrada hoja.csv --columna-id id                             # desde CSV de Google Sheets
py verificar_mapa.py                                                           # Comparativa completa (Normalizer + SiteGIS)
py verificar_mapa.py --normalizer-csv resultados.csv                           # Reusar CSV previo de Normalizer
py verificar_mapa.py --solo-sitegis                                            # Solo SiteGIS (resultados_mapa.csv)
py -m py_compile verificar.py verificar_mapa.py epe_tools/.py tests/.py      # revisar sintaxis
py -m unittest discover -s tests -v                                            # pruebas unitarias offline
## Estructura

- `verificar.py`: CLI Caso 1 (estado del cliente en Normalizer)
- `verificar_mapa.py`: CLI comparativa de dos fuentes (Normalizer + SiteGIS/CROMO)
- `epe_tools/`: módulos reutilizables (`config.py`, `navegador.py`, `fuentes.py`, `normalizer_api.py`, `estado_cliente.py`, `sitegis.py`, `comparativa.py`)
- `config.example.json`: plantilla vacía para `config.local.json` (el real vive en `%LOCALAPPDATA%\EPE-Tools\`)
- `tests/`: pruebas unitarias offline (`unittest`) con datos ficticios
- `Silvio/EPE/`: scripts originales de referencia (no modificar mientras Silvio desarrolla `calcular_alturas.py`)
- `docs/entorno.md`: preparación de la PC
- `docs/adr/`: registros de decisiones (`0001` a `0009`)

## Reglas

- Windows sin permisos de administrador.
- No modificar nada dentro de `Silvio/EPE/` sin coordinación explícita.
- El repositorio es público: nunca incluir IDs reales, datos de clientes (`fullName`, `planRutaFolio`, `fullAddress`), URLs internas, IPs, credenciales, tokens JWT ni rutas con nombres de usuario de Windows (usar `%LOCALAPPDATA%` o rutas genéricas).
- No guardar credenciales ni tokens en el repositorio; la configuración real vive en `%LOCALAPPDATA%\EPE-Tools\config.local.json`, el token `authorization` vive solo en memoria y el login automático siempre tiene fallback a login manual.
- Ante la duda, marcar `REVISAR` / `REVISAR_*` (o `NO_DISPONIBLE` para estado ausente); nunca suponer un estado.
- Cada cambio de comportamiento se anota en `CHANGELOG.md`.
- Cada decisión de diseño relevante lleva un ADR nuevo en `docs/adr/`. Los anteriores no se reescriben: se marcan como reemplazados.
- Los usuarios escriben en español. Explicar paso a paso y en detalle el porqué de los conceptos nuevos.
