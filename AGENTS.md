# AGENTS.md

Guía del proyecto para cualquier asistente de IA.

Script en Python + Playwright que verifica en la intranet (Normalizer) el estado de vinculación, `estado` y `normalizado` de clientes.

## Contexto para retomar

- **Objetivo:** leer una lista de IDs (`.txt` o `.csv` descargado de Google Sheets), consultarlos por lotes vía API interna (`--modo api` por defecto) o DOM fallback (`--modo dom`) y clasificar vinculación, `estado_intranet`, `normalizado` y datos de ficha no personales. Reemplaza Macro Recorder.
- **Flujo:** `clientes.txt` o `.csv` → `verificar.py` (perfil persistente + login automático o manual + captura en memoria de endpoint/token `authorization` al ver `fsClientIds=`) → `resultados.csv` → planilla. Ambos archivos son descartables/locales y no se versionan.
- **Hallazgo real (`ADR 0006`):** el DOM (`i.normalizadoFont`) puede mostrar `"Cliente Normalizado"` cuando el campo real `estado` de la API es `"Sin datos"` (por `normalizado: "SI"`). Por eso `--modo api` es el modo principal y `--modo dom` queda solo como fallback.
- **Nota de dominio:** `sucursal`, `area`, `distrito` y `distrito_id` en `resultados.csv` provienen de la ficha administrativa del cliente en Normalizer y **no reemplazan** el chequeo geográfico en mapa de la futura rama `feature/chequeo_distrito`.
- **Selectores UI (disparo de captura y fallback DOM):** campo `input[formcontrolname="fsClientId"]`, botón `#btnBuscar`, candado `i.vinculadoFont` (`mattooltip` o fallback `aria-describedby`), ícono `i.normalizadoFont` (`aria-describedby` -> `text_content()` o fallback `mattooltip`).
- **Entorno:** Python 3.15.3 y Playwright 1.66.0 (sin dependencias externas adicionales).

## Estado actual

- Rama `feature/estado_cliente` (sobre base `0.2.0`).
- **Pendiente de validar en vivo:** prueba de `--modo api` con un lote real chico (`--ids` o `--limite 5`) para confirmar la captura automática de `(endpoint_url, authorization)` y los campos devueltos.
- **Ramas planificadas a futuro:** `feature/chequeo_distrito`, `feature/calculo_altura`, `feature/normalizar`, `feature/sync_sheets` y `feature/app_escritorio`.

## Comandos

```
py -m pip install --user -r requirements.txt          # instalar dependencias
py verificar.py                                        # ejecutar verificación por API en lotes de 50
py verificar.py --entrada hoja.csv --columna-id id     # ejecutar desde CSV descargado de Google Sheets
py verificar.py --modo dom                             # fallback legacy por DOM
py -m py_compile verificar.py epe_tools/*.py           # revisar sintaxis
py -m unittest discover -s tests -v                    # ejecutar pruebas unitarias offline
```

## Estructura

- `verificar.py`: CLI principal (Caso 1: estado del cliente)
- `epe_tools/`: módulos reutilizables (`config.py`, `navegador.py`, `fuentes.py`, `normalizer_api.py`, `estado_cliente.py`)
- `config.example.json`: plantilla vacía para `config.local.json` (el real vive en `%LOCALAPPDATA%\EPE-Tools\`)
- `tests/`: pruebas unitarias offline (`unittest`) con datos ficticios
- `docs/entorno.md`: preparación de la PC
- `docs/adr/`: registros de decisiones (`0001` a `0006`)

## Reglas

- Windows sin permisos de administrador.
- El repositorio es público: nunca incluir IDs reales, datos de clientes (`fullName`, `planRutaFolio`, `fullAddress`), URLs internas, IPs, credenciales, tokens JWT ni rutas con nombres de usuario de Windows (usar `%LOCALAPPDATA%` o rutas genéricas).
- No guardar credenciales ni tokens en el repositorio; la configuración real vive en `%LOCALAPPDATA%\EPE-Tools\config.local.json`, el token `authorization` vive solo en memoria y el login automático siempre tiene fallback a login manual.
- Ante la duda, marcar `REVISAR` (o `NO_DISPONIBLE` para estado ausente); nunca suponer un estado.
- Cada cambio de comportamiento se anota en `CHANGELOG.md`.
- Cada decisión de diseño relevante lleva un ADR nuevo en `docs/adr/`. Los anteriores no se reescriben: se marcan como reemplazados.
- Los usuarios escriben en español. Explicar paso a paso y en detalle el porqué de los conceptos nuevos.
