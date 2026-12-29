# Verificación y auditoría de clientes en la intranet (EPE)

Herramienta en Python + Playwright que consulta listas de IDs de cliente en **Normalizer** (estado, normalización, vinculación y ficha) y **SiteGIS/CROMO** (ubicación real en el mapa frente al distrito de ficha), y cruza ambas fuentes para decidir qué hacer con cada cliente. Reemplaza el uso de Macro Recorder.

## Instalación (Windows, sin permisos de administrador)

1. Instalar **Python Install Manager**: desde la
   [página de descarga](https://www.python.org/downloads/release/pymanager-265/), en la tabla *Files*,
   bajar **Installer (MSIX)** (no el paquete MSI) y abrirlo. También está en Microsoft Store.
2. En una consola nueva:
py install default
py --version
3. Desde la carpeta del proyecto:
py -m pip install --user -r requirements.txt
## Herramientas opcionales (sin permisos de administrador)

- [Visual Studio Code](https://code.visualstudio.com/download): elegir **User Installer**.
- [GitHub Desktop](https://desktop.github.com/download/): se instala para el usuario actual e incluye Git.

---

## App de escritorio (`app_escritorio.py`)

Reúne en una ventana la descarga de reportes, la revisión de una sucursal y caso (Normalizer + SiteGIS + comparativa) y el estado compartido entre las PCs. Para instalarla en una PC nueva, seguí la [guía para compañeros](docs/guia_companeros.md).

- **`instalar.bat`**: instala las dependencias para el usuario actual (una sola vez).
- **`iniciar_app.bat`**: abre la app sin consola. Si no puede, muestra el motivo.
- **Configurar**: alias de la PC, carpeta compartida y accesos a los sistemas. Se guarda solo en `%LOCALAPPDATA%\EPE-Tools\config.local.json`.

### Cómo funciona

| Parte | Qué hace |
|---|---|
| Reportes de la semana | Descarga con un clic los reportes "Casos Calles" que faltan, o los de una o todas las sucursales, o importa un CSV exportado a mano |
| Revisión | Revisa un caso, o *Todos* de a uno, y muestra el resumen por decisión |
| Grilla | Clientes por sucursal y caso, qué PC los tiene en curso y cuáles ya se revisaron. Se actualiza cada 15 s |

- Un caso en curso en otra PC se saltea y se informa cuál lo tiene. Si ya se revisó esta semana, pide confirmación para repetirlo.
- Al cancelar, lo consultado queda guardado y se retoma la próxima vez.
- En la carpeta compartida solo hay alias, estados, fechas y cantidades: nunca IDs ni datos de clientes.
- Hay una sola instancia por PC. `verificar.py` y `verificar_mapa.py` usan el mismo perfil de Chrome: si la app está trabajando, no arrancan y lo avisan (y al revés).

### Dónde queda cada cosa

| Ubicación | Contenido |
|---|---|
| `%LOCALAPPDATA%\EPE-Tools\reportes\<semana>\` | Un CSV por sucursal |
| `%LOCALAPPDATA%\EPE-Tools\revisiones\<semana>\<sucursal>\caso_<n>\` | `resultados.csv`, `resultados_mapa.csv` y `resultados_comparativa.csv` |
| `%LOCALAPPDATA%\EPE-Tools\catalogo\catalogo.json` | Áreas y distritos por sucursal, con identificadores internos |
| `<carpeta compartida>\<semana>\resumen\<alias>\resumen_semanal.csv` | Agregado semanal sin IDs, para los jefes. Vale el más reciente |

### Lo mismo por consola

```
py descargar_reportes.py --sucursal Centro
py descargar_reportes.py --todas
py -m epe_tools.revision --sucursal Centro --conteos
py -m epe_tools.revision --sucursal Centro --caso 2.5
py -m epe_tools.catalogo --actualizar
py -m epe_tools.coordinacion --segundos 60
```

`epe_tools.catalogo` lee del portal las áreas técnicas y los distritos de cada sucursal. La versión solo con nombres está en [epe_tools/datos/catalogo.json](epe_tools/datos/catalogo.json).

El último comando prueba la carpeta compartida entre dos PCs con un turno ficticio y borra lo que creó.

---

## Caso 1: Estado del cliente en Normalizer (`verificar.py`)

### 1. Primera configuración local

La configuración real **no se guarda dentro del proyecto**. Se almacena en `%LOCALAPPDATA%\EPE-Tools\config.local.json` (usando [config.example.json](config.example.json) como referencia) y la sesión de Chrome se guarda en `%LOCALAPPDATA%\EPE-Tools\chrome_profile`.

- La primera vez que ejecutás `py verificar.py`, si falta la configuración de `normalizer`, la consola te pide:
  1. URL de acceso al sistema.
  2. Usuario.
  3. Clave (oculta al escribir mediante `getpass`).
- La URL de la API (`api_url`) y el token `authorization` **no hace falta cargarlos a mano**: se descubren automáticamente en memoria interceptando la primera búsqueda saliente del navegador (y el token nunca se guarda en disco). Opcionalmente podés definir `api_url` en `config.local.json`.
- Si necesitás actualizar URL, usuario o clave más adelante:

py verificar.py --reconfigurar


- Si preferís iniciar sesión siempre a mano (por ejemplo, si hay 2FA o captcha):

py verificar.py --login-manual


### 2. Preparar el archivo de entrada

`clientes.txt` y los CSV generados son archivos locales descartables de trabajo y **nunca se versionan**.

Podés usar dos formatos:

- **Opción A — Archivo `.txt` (por defecto `clientes.txt`):** un ID de cliente por línea, sin título. Se ignoran líneas vacías y duplicados.
- **Opción B — Archivo `.csv` descargado desde Google Sheets:**
  1. En Google Sheets: *Archivo → Descargar → Valores separados por comas (`.csv`)*.
  2. Si el CSV tiene varias columnas (por ejemplo `caso`, `id_cliente`, `observacion`), indicá cuál columna tiene el ID con `--columna-id` (por nombre de encabezado o por índice empezando en `0`).
  3. Si querés registrar la etiqueta del caso (por ejemplo `2.5`, `4`, `5`, `6`), pasala con `--caso`.

### 3. Comandos de ejecución

Corrida estándar por lotes de 50 clientes (`--modo api`, por defecto) usando `clientes.txt` → `resultados.csv`:

py verificar.py


Corrida desde un `.csv` descargado de Google Sheets indicando columna y caso:

py verificar.py --entrada hoja_sheets.csv --columna-id id_cliente --caso 2.5


Prueba rápida con pocos IDs (sin leer `clientes.txt`) o limitando la cantidad:

py verificar.py --ids 100001,100002,100003
py verificar.py --limite 5


Modo fallback por DOM (solo si hiciera falta comparar contra la interfaz visual; **advertencia:** el tooltip de `i.normalizadoFont` puede mostrar `"Cliente Normalizado"` aunque el campo real `estado` en la API sea `"Sin datos"`):

py verificar.py --modo dom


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

### 4. Archivo de salida (`resultados.csv`) y estados posibles

El archivo de salida se guarda en UTF-8 con BOM (`utf-8-sig`) y delimitador `;` por defecto para abrir directo en Excel sin romper tildes. El esquema mantiene siempre 12 columnas fijas (si no se pasa `--caso`, la columna `caso` queda vacía) y **excluye datos personales** como nombre completo, folio o dirección completa:

`id;caso;estado;estado_intranet;normalizado;sucursal;area;distrito;distrito_id;calle;altura;detalle`

> **Importante:** los valores `sucursal`, `area`, `distrito` y `distrito_id` provienen de la ficha administrativa del cliente en Normalizer y **no reemplazan** el chequeo geográfico en mapa que realiza `verificar_mapa.py`.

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

---

## Caso 2: Comparativa Normalizer vs. SiteGIS/CROMO (`verificar_mapa.py`)

`verificar_mapa.py` audita cada cliente en SiteGIS/CROMO (con el código endurecido desde `Silvio/EPE/automatizar_mapa_rapido.py`, sin modificar `Silvio/EPE/`) y lo cruza con Normalizer para generar una decisión lista para filtrar en Excel.

La primera vez que se ejecuta pide por consola (con `getpass` para la clave) la URL, usuario y clave de `sitegis` y los guarda en `%LOCALAPPDATA%\EPE-Tools\config.local.json`.

### 1. Modos de ejecución

Comparativa completa (ejecuta Normalizer en lotes + SiteGIS por lote + cruce final):

py verificar_mapa.py
py verificar_mapa.py --entrada hoja_sheets.csv --columna-id id_cliente --caso 2.5


Reutilizando un CSV ya generado por `verificar.py` (no vuelve a consultar Normalizer):

py verificar_mapa.py --entrada hoja_sheets.csv --columna-id id_cliente --normalizer-csv resultados.csv


Solo SiteGIS (genera únicamente `resultados_mapa.csv`, compatible con `Silvio/EPE/calcular_alturas.py`):

py verificar_mapa.py --solo-sitegis


Prueba rápida con `--ids` (usar `--salida-*` separados porque `--ids` sobrescribe los archivos de salida indicados):

py verificar_mapa.py --ids 100001,100002 --caso 2.5 --salida-normalizer prueba_norm.csv --salida-mapa prueba_mapa.csv --salida-comparativa prueba_comp.csv


Flags principales de `verificar_mapa.py`:

| Flag | Descripción | Valor por defecto |
|---|---|---|
| `--entrada` | Archivo `.txt` o `.csv` de entrada | `clientes.txt` |
| `--columna-id` | Nombre de columna o índice (base 0) en `.csv` | Autodetección |
| `--delimitador-entrada` | Delimitador del CSV de entrada (`,` o `;`) | Autodetección |
| `--delimitador` | Delimitador de los CSV de salida | `;` |
| `--salida-mapa` | Salida SiteGIS compatible con `calcular_alturas.py` | `resultados_mapa.csv` |
| `--salida-comparativa` | Salida cruzada Normalizer vs. SiteGIS | `resultados_comparativa.csv` |
| `--salida-normalizer` | Salida intermedia si no se usa `--normalizer-csv` | `resultados.csv` |
| `--normalizer-csv` | Reutiliza un CSV previo de `verificar.py` | Omitido |
| `--solo-sitegis` | Ejecuta únicamente SiteGIS sin cruzar con Normalizer | Desactivado |
| `--modo-normalizer` | `api` o `dom` para la etapa Normalizer | `api` |
| `--lote` | Tamaño de lote para Normalizer (`api`) | `50` |
| `--pausa` | Pausa en segundos entre lotes de Normalizer y entre consultas SiteGIS (solo método `individual`) | `0.1` |
| `--metodo-sitegis` | `lote` (`/client` de a 50, sin pausa; ver ADR 0014) o `individual` (método anterior). Si se omite: `sitegis.metodo` | `lote` |
| `--simultaneas` | Consultas simultáneas del método `lote`, de 1 a 4. Si se omite: `sitegis.simultaneas` | `1` |
| `--max-errores` | Freno automático tras N errores seguidos | `5` |
| `--limite` | Máximo de clientes pendientes por etapa | `0` (todos) |
| `--ids` | Lista de IDs separados por coma (sobrescribe salidas) | Omitida |
| `--caso` | Etiqueta de caso opcional | `""` |
| `--login-manual` | Salta el login automático y espera confirmación manual | Desactivado |
| `--ignorar-ssl` | Fallback para ignorar errores HTTPS | Desactivado |
| `--config` | Ruta alternativa al JSON de configuración | `%LOCALAPPDATA%\EPE-Tools\config.local.json` |
| `--reconfigurar` | Vuelve a pedir URL, usuario y clave | Desactivado |

### 2. Archivos de salida

- **`resultados_mapa.csv` (14 columnas, `utf-8-sig`, `;`):** conserva el mismo esquema esperado por `Silvio/EPE/calcular_alturas.py`:
  `id;estado;id_sucursal;sucursal;id_area;area_tecnica;id_distrito;distrito;ficha_id_sucursal;ficha_id_area;ficha_id_distrito;ficha_distrito;coincide_distrito;area_completa`
- **`resultados_comparativa.csv` (28 columnas, `utf-8-sig`, `;`, escritura atómica):**
  `id;caso;decision;motivo_decision;estado_normalizer;estado_sitegis;coincide_vinculacion;estado_intranet;normalizado;calle;altura;norm_sucursal;norm_area;norm_distrito;norm_distrito_id;ficha_id_sucursal;ficha_id_area;ficha_id_distrito;ficha_distrito;coincide_ficha_distrito;mapa_id_sucursal;mapa_sucursal;mapa_id_area;mapa_area_tecnica;mapa_id_distrito;mapa_distrito;coincide_distrito_mapa;area_completa`

### 3. Tabla de `decision`

| `decision` | Cuándo aplica | Acción sugerida |
|---|---|---|
| `LISTO_CALCULAR_ALTURA` | Ambos `VINCULADO`, `distrito_id` de Normalizer == `ficha_id_distrito` de SiteGIS y `coincide_distrito == "SI"` | Pasar al módulo de cálculo de altura (`calcular_alturas.py`) |
| `CAMBIO_DISTRITO` | Ambos `VINCULADO`, ficha coincide y en SiteGIS `coincide_distrito == "NO"` | Gestionar cambio de distrito antes de calcular altura |
| `OMITIR_DESVINCULADO` | Ambos `DESVINCULADO`, o `DESVINCULADO` en Normalizer y `REVISAR (no encontrado)` confirmado por SiteGIS | Separar (no entra al cálculo de altura) |
| `REVISAR_CONFLICTO_VINCULACION` | Una fuente dice `VINCULADO` y la otra `DESVINCULADO` | Revisión manual |
| `REVISAR_CONFLICTO_FICHA` | Ambos `VINCULADO`, pero falta `distrito_id` de ficha o Normalizer y SiteGIS difieren en distrito de ficha | Revisar inconsistencia administrativa |
| `ERROR_COMERCIAL` | `estado_intranet` informa alguno de los tres errores conocidos de Comercial (baja en Comercial, código de calle de otro distrito o calle no encontrada en Comercial) | Reportar/derivar como Error de Comercial (no pasa a cálculo de altura) |
| `REVISAR_INCOMPLETO` | Falta registro en alguna fuente, estado no concluyente (`REVISAR`/`ERROR`/vacío), otro `ERROR:` no catalogado en `estado_intranet` o sin confirmación en mapa | Reintentar o verificar manualmente |

---

## Reanudación y errores comunes

- **Reanudación automática:** si cortás la ejecución o se frena por errores, al volver a correr `verificar.py` o `verificar_mapa.py` con los mismos archivos, omite los IDs ya resueltos y limpia atómicamente las filas reintentables previas.
- **Cambio de columnas respecto a una corrida vieja:** si el archivo de salida existía con un esquema anterior, se resguarda automáticamente como `*_anterior_<timestamp>.csv` antes de iniciar el nuevo.
- **Sesión o token vencido (`401`/`403` o respuesta HTML):** tanto Normalizer API como SiteGIS re-autentican en Chrome (con fallback manual) y reintentan automáticamente el lote o ID pendiente sin marcarlo como error.
- **Error de certificado HTTPS interno:** se establece automáticamente `NODE_USE_SYSTEM_CA=1` antes de iniciar Playwright para confiar en los certificados instalados en Windows manteniendo la validación HTTPS activa. Si tu red requiere omitir la validación, agregá `--ignorar-ssl` como fallback.
- **El CSV de entrada falla por columna no detectada:** indicá `--columna-id "NombreExacto"` o su posición (`--columna-id 0`).

---

## Pruebas locales (sin tocar la intranet)

py -m compileall -q app_escritorio.py descargar_reportes.py verificar.py verificar_mapa.py epe_tools tests
py -m unittest discover -s tests -v


## Documentación

- [CHANGELOG.md](CHANGELOG.md): cambios por versión
- [docs/adr](docs/adr): decisiones y sus motivos (`0001` a `0009`, `0011` a `0013`; el `0010` está en `feature/sync_sheets`)
- [docs/guia_companeros.md](docs/guia_companeros.md): cómo dejar la app lista en una PC nueva
- [docs/entorno.md](docs/entorno.md): preparación de la PC con GitHub Desktop y VS Code
- [AGENTS.md](AGENTS.md): guía para asistentes de IA (`CLAUDE.md` y `GEMINI.md` la importan)

## Datos y privacidad

`clientes.txt`, los CSV generados, `config.local.json` y el perfil de Chrome son archivos locales descartables o privados: nunca subir IDs reales, resultados, capturas, URLs internas, tokens JWT, credenciales ni rutas personales de Windows.
