# ADR 0002: Cómo se determina el estado de un cliente

- Estado: Aceptado
- Fecha: 2026-12-16

## Contexto
El estado se muestra con un candado, que aparece en más de un lugar de la tabla. La tabla puede
seguir mostrando el cliente anterior mientras carga la búsqueda nueva.

## Decisión
- Leer el texto del ícono (`mattooltip`) en lugar del color.
- Leer solo la fila cuya celda coincide exactamente con el ID buscado.
- Si los candados no coinciden o no se puede leer, marcar `REVISAR`.

## Consecuencias
- Depende de que la tabla muestre el ID en una columna.
- Algunos casos quedan para revisión manual, a cambio de evitar clasificaciones erróneas.
