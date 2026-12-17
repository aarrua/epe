# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

## [Sin publicar]

### Agregado
- Enlace de descarga de Python y herramientas opcionales en el README.
- Link de descarga en el README.
- README, CLAUDE.md, CHANGELOG, ADR 0001 a 0003, `requirements.txt` y `.gitignore`.
- `AGENTS.md` como guía única para asistentes de IA, `GEMINI.md` y ADR 0004.

### Cambiado
- `CLAUDE.md` pasa a importar `AGENTS.md`.

## [0.2.0] - 2026-12-16

### Agregado
- Contador, porcentaje, tiempo transcurrido y tiempo restante estimado.

## [0.1.0] - 2026-12-16

### Agregado
- `prueba.py`: comprobación de que Playwright abre Chrome.
- `verificar.py`: lee `clientes.txt`, busca cada ID y genera `resultados.csv`.
- Freno automático tras 5 errores de lectura seguidos.
