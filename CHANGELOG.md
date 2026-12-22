# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

## [Sin publicar]

### Corregido
- `epe_tools/estado_cliente.py`: al reautenticar tras `HTTP 401`/`403`/HTML, limpia `localStorage`, `sessionStorage` y cookies del dominio de Normalizer antes de recargar, evitando recapturar el mismo token vencido desde el perfil persistente de Chrome.

### Agregado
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
