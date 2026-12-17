# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

## [Sin publicar]

### Agregado
- README, CHANGELOG, ADR 0001 a 0004, `requirements.txt` y `.gitignore`.
- `AGENTS.md` como guía única para asistentes de IA; `CLAUDE.md` y `GEMINI.md` la importan.
- `docs/entorno.md`: GitHub Desktop, VS Code y Git.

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
