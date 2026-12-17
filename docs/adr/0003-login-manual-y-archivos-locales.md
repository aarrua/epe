# ADR 0003: Login manual y archivos locales

- Estado: Aceptado
- Fecha: 2026-12-16

## Contexto
La intranet requiere sesión y la lista de clientes está en una planilla de Google Sheets.

## Decisión
- El usuario inicia sesión a mano; no se guardan credenciales.
- La entrada es `clientes.txt` y la salida `resultados.csv`, ambos fuera del repositorio.

## Alternativas
- **Conectar con la API de Google Sheets:** evita copiar y pegar, pero requiere credenciales y
  autorización. Se puede evaluar más adelante.

## Consecuencias
- Hay un paso manual al empezar y al terminar.
- `resultados.csv` se sobrescribe en cada ejecución.
