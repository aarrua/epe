# AGENTS.md

Guía del proyecto para cualquier asistente de IA.

Script en Python + Playwright que verifica en la intranet el estado de vinculación de clientes.

## Contexto para retomar

- **Objetivo:** leer una lista de IDs, buscar cada uno y clasificarlo como vinculado o
  desvinculado. Reemplaza Macro Recorder.
- **Flujo:** `clientes.txt` → `verificar.py` (login manual) → `resultados.csv` → planilla.
- **Selectores:** campo `input[formcontrolname="fsClientId"]`, botón `#btnBuscar`, candado
  `i.vinculadoFont` con el estado en `mattooltip`. La intranet está hecha en Angular.
- **Supuesto:** la tabla de resultados muestra el ID en una celda.
- **Entorno:** Python 3.15.3 y Playwright 1.66.0.

## Estado actual

- Versión 0.2.0.
- **Pendiente de confirmar:** comparar los resultados contra una revisión manual.
- **Ideas a evaluar (no comprometidas):** detectar otros errores de la ficha del cliente, no
  sobrescribir `resultados.csv` y conectar con Google Sheets.

## Comandos

```
py -m pip install --user -r requirements.txt   # instalar dependencias
py verificar.py                                 # ejecutar la verificación
py -m py_compile verificar.py                   # revisar la sintaxis
```

## Estructura

- `verificar.py`: programa principal
- `docs/entorno.md`: preparación de la PC
- `docs/adr/`: registros de decisiones

## Reglas

- Windows sin permisos de administrador.
- El repositorio es público: nunca incluir IDs reales, datos de clientes, URLs internas ni credenciales.
- El login es manual; no automatizarlo ni guardar contraseñas.
- Ante la duda, marcar `REVISAR`; nunca suponer un estado.
- Cada cambio de comportamiento se anota en `CHANGELOG.md`.
- Cada decisión de diseño relevante lleva un ADR nuevo en `docs/adr/`. Los anteriores no se
  reescriben: se marcan como reemplazados.
- Los usuarios escriben en español. Explicar paso a paso y en detalle el porqué de los conceptos nuevos.
