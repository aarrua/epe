# Verificación de clientes en la intranet (EPE)

Herramienta en Python + Playwright que consulta una lista de IDs de cliente en Normalizer, clasifica si cada uno está vinculado o desvinculado y obtiene su estado real, estado de normalización y datos de ficha no personales. Reemplaza el uso de Macro Recorder.

## Instalación (Windows, sin permisos de administrador)

1. Instalar **Python Install Manager**: desde la
   [página de descarga](https://www.python.org/downloads/release/pymanager-265/), en la tabla *Files*,
   bajar **Installer (MSIX)** (no el paquete MSI) y abrirlo. También está en Microsoft Store.
2. En una consola nueva:

```
py install default
py --version
```

3. Desde la carpeta del proyecto:

```
py -m pip install --user -r requirements.txt
```

## Herramientas opcionales (sin permisos de administrador)

- [Visual Studio Code](https://code.visualstudio.com/download): elegir **User Installer**.
- [GitHub Desktop](https://desktop.github.com/download/): se instala para el usuario actual e incluye Git.

---

## Caso 1: Estado del cliente (`verificar.py`)

### 1. Primera configuración local

La configuración real **no se guarda dentro del proyecto**. Se almacena en `%LOCALAPPDATA%\EPE-Tools\config.local.json` (usando [config.example.json](config.example.json) como referencia) y la sesión de Chrome se guarda en `%LOCALAPPDATA%\EPE-Tools\chrome_profile`.

- La primera vez que ejecutás `py verificar.py`, si falta la configuración de `normalizer`, la consola te pide:
  1. URL de acceso al sistema.
  2. Usuario.
  3. Clave (oculta al escribir mediante `getpass`).
- La URL de la API (`api_url`) y el token `authorization` **no hace falta cargarlos a mano**: se descubren automáticamente en memoria interceptando la primera búsqueda saliente del navegador (y el token nunca se guarda en disco). Opcionalmente podés definir `api_url` en `config.local.json`.
- Si necesitás actualizar URL, usuario o clave más adelante:

```
py verificar.py --reconfigurar
```

- Si preferís iniciar sesión siempre a mano (por ejemplo, si hay 2FA o captcha):

```
py verificar.py --login-manual
```

### 2. Preparar el archivo de entrada

`clientes.txt` y `resultados.csv` son archivos locales descartables de trabajo y **nunca se versionan**.

Podés usar dos formatos:

- **Opción A — Archivo `.txt` (por defecto `clientes.txt`):** un ID de cliente por línea, sin título. Se ignoran líneas vacías y duplicados.
- **Opción B — Archivo `.csv` descargado desde Google Sheets:**
  1. En Google Sheets: *Archivo → Descargar → Valores separados por comas (`.csv`)*.
  2. Si el CSV tiene varias columnas (por ejemplo `caso`, `id_cliente`, `observacion`), indicá cuál columna tiene el ID con `--columna-id` (por nombre de encabezado o por índice empezando en `0`).
  3. Si querés registrar la etiqueta del caso (por ejemplo `2.5`, `4`, `5`, `6`), pasala con `--caso`.

### 3. Comandos de ejecución

Corrida estándar por lotes de 50 clientes (`--modo api`, por defecto) usando `clientes.txt` → `resultados.csv`:

```
py verificar.py
```

Corrida desde un `.csv` descargado de Google Sheets indicando columna y caso:

```
py verificar.py --entrada hoja_sheets.csv --columna-id id_cliente --caso 2.5
```

Prueba rápida con pocos IDs (sin leer `clientes.txt`) o limitando la cantidad:

```
py verificar.py --ids 100001,100002,100003
py verificar.py --limite 5
```

Modo fallback por DOM (solo si hiciera falta comparar contra la interfaz visual; **advertencia:** el tooltip de `i.normalizadoFont` puede mostrar `"Cliente Normalizado"` aunque el campo real `estado` en la API sea `"Sin datos"`):

```
py verificar.py --modo dom
```

Opciones principales disponibles:

| Flag | Descripción | Valor por defecto |
|---|---|---|
| `--entrada` | Archivo `.txt` o `.csv` de entrada | `clientes.txt` |
| `--salida` | Archivo `.csv` de salida | `resultados.csv` |
| `--columna-id` | Nombre de columna o índice (base 0) en `.csv` | Autodetección (`id`, `id_cliente`, etc.) |
| `--delimitador-entrada` | Delimitador del CSV de entrada (`,` o `;`) | Autodetección |
| `--delimitador` | Delimitador del CSV de salida | `;` (compatible con Excel regional) |
| `--caso` | Etiqueta de caso opcional (ej. `2.5`, `4`, `5`, `6`) | `""` (columna `caso` siempre presente) |
| `--modo` | `api` (lotes JSON con datos reales) o `dom` (fallback visual) | `api` |
| `--lote` | Cantidad de IDs por consulta en `--modo api` | `50` |
| `--ignorar-ssl` | Fallback para ignorar errores HTTPS si no alcanza con `NODE_USE_SYSTEM_CA=1` | Desactivado |
| `--limite` | Máximo de clientes pendientes a procesar | `0` (todos) |
| `--ids` | Lista de IDs separados por coma para prueba rápida | Omitida |
| `--pausa` | Pausa en segundos entre lotes (`api`) o clientes (`dom`) | `0.0` |
| `--max-errores` | Freno automático tras N errores seguidos | `5` |
| `--login-manual` | Salta el login automático y espera confirmación manual | Desactivado |
| `--config` | Ruta alternativa a un JSON de configuración | `%LOCALAPPDATA%\EPE-Tools\config.local.json` |
| `--reconfigurar` | Vuelve a pedir URL, usuario y clave | Desactivado |

### 4. Archivo de salida y estados posibles

El archivo de salida se guarda en UTF-8 con BOM (`utf-8-sig`) y delimitador `;` por defecto para abrir directo en Excel sin romper tildes. El esquema mantiene siempre 12 columnas fijas (si no se pasa `--caso`, la columna `caso` queda vacía) y **excluye datos personales** como nombre completo, folio o dirección completa:

`id;caso;estado;estado_intranet;normalizado;sucursal;area;distrito;distrito_id;calle;altura;detalle`

> **Importante:** los valores `sucursal`, `area`, `distrito` y `distrito_id` provienen de la ficha administrativa del cliente en Normalizer y **no reemplazan** el chequeo geográfico en mapa de la futura rama `feature/chequeo_distrito`.

| Valor de `estado` | Significado |
|---|---|
| `VINCULADO` | En API: `vinculado == "SI"`. En DOM: candados en `"Cliente Vinculado"` |
| `DESVINCULADO` | En API: `vinculado == "NO"`. En DOM: candados en `"Cliente Desvinculado"` |
| `REVISAR (no devuelto por API)` | El ID pedido no vino en la respuesta del lote |
| `REVISAR (duplicado en API)` | El lote devolvió registros repetidos con datos distintos para ese ID |
| `REVISAR (vinculacion inesperada: ...)` | El campo `vinculado` trajo un valor distinto de `SI`/`NO` |
| `REVISAR (estados mezclados)` / `(estado desconocido)` / `(múltiples filas)` | Ambigüedad en modo DOM |
| `REVISAR (no se pudo leer)` | Falló la consulta tras los reintentos o venció el tiempo de espera |

| Campo | Significado |
|---|---|
| `estado_intranet` | Campo `estado` real devuelto por la API (o tooltip de `i.normalizadoFont` en `--modo dom`); `NO_DISPONIBLE` si está ausente |
| `normalizado` | Campo `normalizado` devuelto por la API (vacío en `--modo dom`) |
| `detalle` | Motivo técnico en filas con `REVISAR` / error o marca `modo_dom` |

### 5. Reanudación y errores comunes

- **Reanudación automática:** si cortás la ejecución o se frena por errores, al volver a ejecutar `py verificar.py` con los mismos archivos de entrada/salida, omite los IDs ya resueltos y limpia atómicamente las filas previas con `REVISAR (no se pudo leer)` o `ERROR` para reintentarlas.
- **Cambio de columnas respecto a una corrida vieja:** si `resultados.csv` existía con un esquema anterior (por ejemplo `id,estado`), se resguarda automáticamente como `resultados_anterior_<timestamp>.csv` antes de iniciar el archivo nuevo.
- **Token vencido (`401`/`403` o respuesta HTML):** el modo API invalida el token en memoria, recarga/re-autentica en Chrome (con fallback manual si hace falta) y reintenta automáticamente el mismo lote sin marcarlo como error.
- **Error de certificado HTTPS interno:** el programa establece automáticamente `NODE_USE_SYSTEM_CA=1` antes de iniciar Playwright para que confíe en los certificados instalados en Windows manteniendo la validación HTTPS activa. Si aun así tu red requiere omitir la validación, agregá `--ignorar-ssl` como fallback.
- **El CSV de entrada falla por columna no detectada:** indicá `--columna-id "NombreExacto"` o su posición (`--columna-id 0`).

---

## Pruebas locales (sin tocar la intranet)

```
py -m py_compile verificar.py epe_tools/*.py tests/*.py
py -m unittest discover -s tests -v
```

## Documentación

- [CHANGELOG.md](CHANGELOG.md): cambios por versión
- [docs/adr](docs/adr): decisiones y sus motivos (`0001` a `0006`)
- [docs/entorno.md](docs/entorno.md): preparación de la PC con GitHub Desktop y VS Code
- [AGENTS.md](AGENTS.md): guía para asistentes de IA (`CLAUDE.md` y `GEMINI.md` la importan)

## Datos y privacidad

`clientes.txt`, `resultados.csv`, `config.local.json` y el perfil de Chrome son archivos locales descartables o privados: nunca subir IDs reales, resultados, capturas, URLs internas, tokens JWT, credenciales ni rutas personales de Windows.
