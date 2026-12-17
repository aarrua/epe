# ADR 0004: Una sola guía para los asistentes de IA

- Estado: Aceptado
- Fecha: 2026-12-17

## Contexto
Se trabaja con distintos asistentes (Claude, Gemini y otros).

## Decisión
Escribir las instrucciones solo en `AGENTS.md`. `CLAUDE.md` y `GEMINI.md` lo importan con `@AGENTS.md`.

## Consecuencias
- Las reglas se cambian en un único lugar y no quedan versiones distintas.
- Una herramienta que no lea estos archivos necesita que se le pegue o adjunte `AGENTS.md`.
