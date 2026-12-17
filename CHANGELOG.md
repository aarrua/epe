# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

## [Sin publicar]

### Agregado
- `epe_tools/normalizer_api.py`: consulta por lotes a la API interna (`--modo api` por defecto, `--lote 50`, `--ignorar-ssl`) descubriendo dinámicamente URL y header `authorization` en memoria sin guardar secretos, con renovación automática ante `401`/`403`/HTML y backoff exponencial ante errores transitorios.
- `config.example.json` y `epe_tools/config.py`: configuración local persistente en `%LOCALAPPDATA%\EPE-Tools\config.local.json` (incluyendo `api_url` opcional vacío por defecto, carga interactiva vía `getpass` y soporte `--config`/`--reconfigurar`) y perfil persistente de Chrome en `%LOCALAPPDATA%\EPE-Tools\chrome_profile`.
- `epe_tools/navegador.py`: arranque de Chrome con `launch_persistent_context`, activación automática de `NODE_USE_SYSTEM_CA=1` (si no está definida) para confiar en los certificados de Windows dejando `--ignorar-ssl` como fallback, login automático opcional y fallback a login manual ante `--login-manual`, captcha, 2FA o credenciales ausentes.
- `epe_tools/fuentes.py`: abstracción de entrada/salida para leer `.txt` o `.csv` exportados desde Google Sheets (`--columna-id`, `--delimitador-entrada`, `--caso`, fallback `windows-1252`, deduplicación) y reanudación CSV con escritura atómica (`.tmp` + `os.replace`).
- `epe_tools/estado_cliente.py`: lógica desacoplada (`procesar_clientes`) con soporte `--modo api` (por defecto) y `--modo dom` (fallback legacy).
- Pruebas unitarias offline en `tests/` (`test_config.py`, `test_fuentes.py`, `test_estado_cliente.py`, `test_normalizer_api.py`).
- ADRs `0005` y `0006` documentando configuración local, lectura `aria-describedby`, descubrimiento dinámico de API y consultas por lotes.
- README, CHANGELOG, ADR 0001 a 0004, `requirements.txt` y `.gitignore` ampliado para archivos temporales, perfiles y credenciales locales.
- `AGENTS.md` como guía única para asistentes de IA; `CLAUDE.md` y `GEMINI.md` la importan.
- `docs/entorno.md`: GitHub Desktop, VS Code y Git.

### Cambiado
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
