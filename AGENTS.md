# AGENTS.md

Guía del proyecto para cualquier asistente de IA.

Script en Python + Playwright que verifica en la intranet el estado de vinculación de clientes.

## Comandos

```
py -m pip install --user -r requirements.txt   # instalar dependencias
py prueba.py                                    # probar el navegador
py verificar.py                                 # ejecutar la verificación
py -m py_compile verificar.py                   # revisar la sintaxis
```

## Estructura

- `verificar.py`: programa principal
- `prueba.py`: comprobación de Playwright + Chrome
- `docs/adr/`: registros de decisiones

## Reglas

- Windows sin permisos de administrador.
- El repositorio es público: nunca incluir IDs reales, datos de clientes, URLs internas ni credenciales.
- El login es manual; no automatizarlo ni guardar contraseñas.
- Ante la duda, marcar `REVISAR`; nunca suponer un estado.
- Cada cambio de comportamiento se anota en `CHANGELOG.md`.
- Cada decisión de diseño relevante lleva un ADR nuevo en `docs/adr/`. Los anteriores no se
  reescriben: se marcan como reemplazados.
- Explicar en detalle el porqué de los conceptos nuevos.
