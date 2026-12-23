# ADR 0012: Descarga de reportes desde el visor BIRT

- Estado: Aceptado
- Fecha: 2026-12-23

## Contexto
La lista de clientes de cada caso sale del reporte "Casos Calles" de un portal interno con visor BIRT. Descargarlo a mano son 14 exportaciones por semana, y la exportación por defecto omite columnas necesarias (`ANALISIS`, `STREETID`, `FULLADDRESS`).

## Decisión
1. **Automatizar el visor con Playwright (`epe_tools/reportes.py`, `descargar_reportes.py`)** con el mismo perfil de Chrome y login manual cuando hace falta. La URL vive en `config.local.json` (`reportes.url`).
2. **Elegir siempre por texto visible, nunca por `value`:** los values de los casos no coinciden con su número (por ejemplo, `3` es "Caso 2.5"). Los textos se comparan sin espacios ni guiones de relleno, tildes ni mayúsculas.
3. **Esperar la cascada de verdad:** BIRT borra y recrea las opciones de Área y Distrito al cambiar la sucursal. Se marcan las opciones viejas y se espera a que desaparezcan. Antes de pedir el reporte se verifican los cuatro filtros.
4. **Exportar todas las columnas** en CSV, UTF-8 y coma. El nombre del result set cambia en cada corrida, así que se recorre por posición y se elige el que tiene las columnas requeridas.
5. **Un archivo por sucursal con caso "Todos"**, en `%LOCALAPPDATA%\EPE-Tools\reportes\<semana ISO>\<sucursal>.csv`. Se valida en un temporal y recién entonces reemplaza al anterior (`os.replace`).
6. **Lectura estricta en lo importante:** si falta una columna requerida, falla con un mensaje claro. El caso sale de `ANALISIS` con `^Caso\s+(\d+(?:\.\d+)?)\s*:`; las filas sin caso se cuentan y se avisan, no se adivinan.
7. **La clave es (`FSCLIENTID`, caso):** un cliente puede estar en varios casos. El ID es texto: los grandes clientes usan `dígitos-dígitos` y el guion se conserva en todo el recorrido.
8. **Una sucursal que falla no frena a las demás:** reintentos con backoff exponencial y jitter acotado, y al final se informa cuáles faltaron.
9. **Fallback:** la app permite importar un CSV exportado a mano, con la misma validación.

## Alternativas
- **Llamar directo a la URL de exportación de BIRT:** más rápido, pero depende de parámetros internos y de un documento temporal del servidor.
- **Descargar un archivo por caso:** 8 veces más exportaciones sin información nueva.
- **Leer la tabla en pantalla:** está paginada y no trae todas las columnas.

## Consecuencias
- Cambios en el menú del portal o en el visor pueden requerir ajustar los selectores. Ante una falla se informa qué controles se ven, sin URLs ni datos.
- El CSV descargado contiene datos de clientes: queda solo en la PC y nunca se versiona ni se copia a la carpeta compartida.
