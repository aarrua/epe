# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

## [Sin publicar]

### Cambiado
- `epe_tools/sitegis.py`: nuevo método `lote`, ahora predeterminado tras compararlo con el anterior en datos reales (ADR `0014`): `/client` de a 50 clientes, consulta individual ante cualquier duda, sin pausa fija y con 1 a 4 consultas simultáneas (1 por defecto; baja a 1 ante 429, 5xx o timeout). El anterior sigue disponible como `individual`. Se elige con `sitegis.metodo` y `sitegis.simultaneas` en la configuración local, o con `--metodo-sitegis` y `--simultaneas` en `verificar_mapa.py`.

### Corregido
- `epe_tools/sitegis.py`: el primer cliente de cada corrida fallaba porque el mapa todavía no estaba listo.
- `epe_tools/sitegis.py`: al cerrar Chrome reintentaba cerca de un minuto. Ahora corta enseguida con un mensaje claro (`TargetClosedError`) y sin filas de error.
- `epe_tools/sitegis.py`: los datos personales que devuelve `/client` ya no salen del navegador, y los mensajes de error no incluyen direcciones internas ni texto de las respuestas.
- `epe_tools/reportes.py`: "Casos Calles" no cargaba si había sido el último reporte abierto, porque el portal ignora ese clic. Ahora se pasa antes por "Comparación de GIS vs BDT", se repite la secuencia una vez si no carga y se abre el menú lateral cuando el portal lo oculta.
- `verificar.py`, `verificar_mapa.py`, `descargar_reportes.py` y la app: el Chrome de la herramienta se reserva mientras está en uso (`epe_tools/navegador.py`, `epe_tools/instancia.py`). Si ya hay una revisión o una descarga en esa PC, la segunda no arranca y lo informa, en lugar de chocar con el perfil abierto.
- `epe_tools/coordinacion.py`: "Permission denied" en carpetas de red que niegan "escribir atributos". Ahí Windows no deja reabrir para escribir un archivo existente, así que el latido y la hora del servidor fallaban y el turno vencía. Ahora siempre se crea un archivo nuevo y se reemplaza. Los errores informan la operación y el código, sin rutas.
- `epe_tools/navegador.py` y `epe_tools/consola.py`: Ctrl+C o cerrar Chrome ya no muestran un traceback de Playwright. El primer Ctrl+C cancela en orden (cierra Chrome, suelta el turno y avisa que lo consultado quedó guardado) y el segundo corta. El turno se libera aunque se haya dado por perdido por un corte de red.
- `epe_tools/reportes.py`: los `FSCLIENTID` de grandes clientes (`dígitos-dígitos`) son válidos y ya no generan aviso; el ID se trata siempre como texto y conserva el guion en todo el recorrido.
- `epe_tools/estado_cliente.py`: al reautenticar tras `HTTP 401`/`403`/HTML, limpia `localStorage`, `sessionStorage` y cookies del dominio de Normalizer antes de recargar, evitando recapturar el mismo token vencido desde el perfil persistente de Chrome.

### Agregado
- `docs/adr/0013-menu-del-portal-descarga-de-faltantes-y-catalogo.md` y `tests/portal_falso.py`, un portal de reportes local para probar la navegación sin red.
- `epe_tools/catalogo.py` (`py -m epe_tools.catalogo --actualizar`): catálogo de áreas técnicas y distritos por sucursal, leído del portal sin ejecutar reportes. El completo, con identificadores internos, queda en `%LOCALAPPDATA%\EPE-Tools\catalogo\`; `--exportar-nombres` genera `epe_tools/datos/catalogo.json` solo con nombres. Si alguna sucursal no se lee completa, no reemplaza el catálogo anterior.
- App de escritorio: botón "Faltan N reportes de esta semana: descargarlos". Saltea los que ya son válidos (de la semana, con todas las columnas y de la sucursal correcta), muestra el avance en la grilla y prueba una vez más al final las que fallaron.
- `epe_tools/reportes.py` y `descargar_reportes.py` (`--sucursal`, `--todas`): descarga del reporte "Casos Calles" desde el visor BIRT, un CSV por sucursal con caso "Todos" en `%LOCALAPPDATA%\EPE-Tools\reportes\<semana ISO>\`, con selección por texto visible, validación de columnas antes de reemplazar el archivo, reintentos con backoff y jitter, y login manual cuando hace falta.
- `epe_tools/coordinacion.py`: coordinación entre PCs por carpeta compartida (`coordinacion.carpeta`, `alias`, `latido_s`, `vencimiento_s` en la configuración local), con turnos de creación exclusiva por semana, sucursal y caso, latido, vencimiento medido con la hora del servidor de archivos, estados libre / en curso / revisado, `resumen_semanal.csv` sin IDs y lock local de instancia única. `py -m epe_tools.coordinacion` prueba la carpeta con un turno ficticio y borra lo que creó (`--limpiar` quita restos de una prueba cortada).
- `epe_tools/revision.py`: motor de revisión por semana, sucursal y caso (Normalizer, SiteGIS y comparativa) con una sola sesión de Chrome, reanudación, segunda pasada para lo no leído, progreso global con tiempo restante y cancelación. "Todos" recorre los casos de a uno soltando cada turno al terminar, pide una sola confirmación para repetir los ya revisados e informa los salteados y qué PC los tiene. Salidas locales en `%LOCALAPPDATA%\EPE-Tools\revisiones\`. `py -m epe_tools.revision` lo ejecuta por consola.
- `app_escritorio.py`: app tkinter con accesos a los sistemas, descarga e importación de reportes, revisión por sucursal y caso, grilla con el estado compartido (se actualiza cada 15 s), progreso con tiempo restante, cancelación, resumen por decisión y registro sin datos personales. Una sola instancia por PC, compartida con `descargar_reportes.py` y `py -m epe_tools.revision`.
- `app_escritorio.py`, *Configurar → Accesos y claves*: carga de URLs, usuarios y claves sin usar la consola, también en el primer arranque. Se guardan solo en `config.local.json`, la clave guardada no se vuelve a mostrar y el registro no informa valores.
- `iniciar_app.bat` (abre la app sin consola y, si no puede, explica el motivo), `instalar.bat` (dependencias para el usuario actual) y `.gitattributes` (CRLF en los `.bat`).
- `docs/guia_companeros.md`, sección "App de escritorio" en el README, y ADR `0011` (app y coordinación por carpeta compartida) y `0012` (descarga desde el visor BIRT).
- `epe_tools/tareas.py` (hilo trabajador con cola) y `epe_tools/tablero.py` (datos de la grilla), sin dependencia de tkinter.
- `epe_tools/config.py` y `config.example.json`: secciones `cromo` y `reportes` (solo `url`) y `asegurar_url_servicio`, que pide únicamente la URL.
- `epe_tools/sitegis.py`: auditoría secuencial en SiteGIS/CROMO migrada y endurecida desde `Silvio/EPE/automatizar_mapa_rapido.py` (sin tocar `Silvio/EPE/`), con validación exacta de ID, clasificación conservadora de `vinculacion`, eliminación de globales compartidas en JSONP, detección de HTML/`401`/`403`/`parsererror` como sesión vencida con reintento del mismo ID, backoff exponencial y salida compatible de 14 columnas (`resultados_mapa.csv`).
- `epe_tools/comparativa.py`: módulo puro sin Playwright para cruzar Normalizer y SiteGIS por `id`, aplicar la matriz conservadora de `decision` (incluyendo `ERROR_COMERCIAL` para los tres errores conocidos de Comercial y `REVISAR_INCOMPLETO` ante otros `ERROR:` no catalogados en `estado_intranet`) y escribir `resultados_comparativa.csv` (28 columnas, `utf-8-sig`, `;`, escritura atómica).
- `verificar_mapa.py`: CLI para ejecutar la comparativa completa (Normalizer + SiteGIS), reutilizar un CSV previo (`--normalizer-csv`, frenando con error si está vacío o sin columna `id`) o correr únicamente SiteGIS (`--solo-sitegis`).
- `epe_tools/normalizer_api.py`: consulta por lotes a la API interna (`--modo api` por defecto, `--lote 50`, `--ignorar-ssl`) descubriendo dinámicamente URL y header `authorization` en memoria sin guardar secretos, con renovación automática ante `401`/`403`/HTML y backoff exponencial ante errores transitorios.
- `config.example.json` y `epe_tools/config.py`: configuración local persistente en `%LOCALAPPDATA%\EPE-Tools\config.local.json` (secciones `normalizer` con `api_url` opcional y `sitegis`, carga interactiva vía `getpass` y soporte `--config`/`--reconfigurar`) y perfil persistente de Chrome en `%LOCALAPPDATA%\EPE-Tools\chrome_profile`.
- `epe_tools/navegador.py`: arranque de Chrome con `launch_persistent_context`, activación automática de `NODE_USE_SYSTEM_CA=1` (si no está definida) para confiar en los certificados de Windows dejando `--ignorar-ssl` como fallback, login automático opcional y fallback a login manual ante `--login-manual`, captcha, 2FA o credenciales ausentes.
- `epe_tools/fuentes.py`: abstracción de entrada/salida para leer `.txt` o `.csv` exportados desde Google Sheets (`--columna-id`, `--delimitador-entrada`, `--caso`, fallback `windows-1252`, deduplicación) y reanudación CSV con escritura atómica (`.tmp` + `os.replace`).
- `epe_tools/estado_cliente.py`: lógica desacoplada (`procesar_clientes`) con soporte `--modo api` (por defecto) y `--modo dom` (fallback legacy).
- Pruebas unitarias offline en `tests/` (`test_config.py`, `test_fuentes.py`, `test_estado_cliente.py`, `test_normalizer_api.py`, `test_navegador.py`, `test_sitegis.py`, `test_comparativa.py`).
- ADRs `0005` a `0009` documentando configuración local, lectura `aria-describedby`, consulta por lotes a Normalizer, comparativa de dos fuentes con SiteGIS/CROMO, clasificación `ERROR_COMERCIAL` y `DESVINCULADO` sin registro en SiteGIS.
- README, CHANGELOG, ADR 0001 a 0004, `requirements.txt` y `.gitignore` ampliado para archivos temporales, perfiles y credenciales locales.
- `AGENTS.md` como guía única para asistentes de IA; `CLAUDE.md` y `GEMINI.md` la importan.
- `docs/entorno.md`: GitHub Desktop, VS Code y Git.

### Cambiado
- README y `AGENTS.md`: la revisión de sintaxis usa `compileall`, porque el comando anterior no funcionaba.
- `epe_tools/fuentes.py`: `cargar_progreso_csv` y `DestinoCsvLocal` admiten un predicado `es_reintentable` opcional (manteniendo `es_fila_reintentable` por defecto) para soportar la reanudación de `resultados_mapa.csv`.
- `epe_tools/navegador.py`: `_esta_en_buscador` generalizado a `_esta_listo` (`selector_listo` / `verificar_listo_fn`) y `mensaje_manual` configurable en `preparar_sesion_pagina` para reutilizar el flujo de sesión en SiteGIS.
- `verificar.py`: refactorizado como CLI configurable (`--entrada`, `--salida`, `--columna-id`, `--delimitador`, `--caso`, `--modo`, `--lote`, `--ignorar-ssl`, `--limite`, `--ids`, `--pausa`, `--max-errores`, `--login-manual`, `--config`, `--reconfigurar`) que consume `epe_tools`.
- Esquema de `resultados.csv` ampliado a 12 columnas fijas (`id;caso;estado;estado_intranet;normalizado;sucursal;area;distrito;distrito_id;calle;altura;detalle`), excluyendo datos personales (`fullName`, `planRutaFolio`, `fullAddress`).

### Eliminado
- `prueba.py`: era una comprobación inicial de la instalación (queda en el historial).

## [0.2.0] - 2026-12-16

### Agregado
- Contador, porcentaje, tiempo transcurrido y tiempo restante estimado.

## [0.1.0] - 2026-12-16

### Agregado
- `prueba.py`: comprobación de que Playwright abre Chrome.
- `verificar.py`: lee `clientes.txt`, busca cada ID y genera `resultados.csv`.
- Freno automático tras 5 errores de lectura seguidos.
