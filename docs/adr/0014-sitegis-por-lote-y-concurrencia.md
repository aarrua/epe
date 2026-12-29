# ADR 0014: SiteGIS por lote y concurrencia acotada

- Estado: Aceptado. Validado contra datos reales; "lote" es el método predeterminado.
- Fecha: 2026-12-29

## Contexto
Una revisión rendía unos 360 clientes por minuto y la semana completa son unos 85.858. Medido sobre 552 clientes, SiteGIS se llevaba el 96 % del tiempo y la pausa fija de 0,1 s entre clientes, el 55 % del total. Normalizer, que ya consulta por lotes, ocupaba el 3 %. La descarga de reportes tarda unos 10 s por sucursal (unos 2,5 min las 14).

SiteGIS ya se consultaba por peticiones internas desde la página: `POST /client`, `GET /server/db/search` y `GET /server/coordinates/xy/`. El mapa no se redibuja por cliente.

## Decisión
1. **`/client` por lotes de 50** con `searchLogic: "OR"`. Las otras dos peticiones siguen siendo por cliente.
2. **Ante la duda, consulta individual.** Si la respuesta viene cortada, sin total, con estado distinto de éxito o con registros de clientes no pedidos, el grupo entero se consulta de a uno. Un ID que no vuelve se consulta individualmente antes de marcarlo como no encontrado.
3. **Sin pausa fija** en el método por lote.
4. **1 consulta simultánea por defecto, configurable de 1 a 4** (`sitegis.simultaneas` o `--simultaneas`). Es un servidor interno que usan otras personas y 7 PCs.
5. **Ante 429, 5xx o timeout se baja a 1** por el resto de la corrida. Lo que no se pudo leer en ese grupo se consulta de a uno, con la espera creciente de siempre.
6. **Los datos personales no salen del navegador.** `/client` devuelve, entre otros, teléfonos y correo: cada registro se recorta a los campos que alimentan las 14 columnas, en los dos métodos. Los mensajes de error usan textos propios, sin fragmentos de respuestas ni direcciones.
7. **`lote` es el método predeterminado y el anterior sigue disponible** (`sitegis.metodo` o `--metodo-sitegis`: `lote` o `individual`).
8. **Se espera a que el mapa esté listo** antes de la primera consulta, y **si se cierra Chrome se corta enseguida**, sin reintentos ni filas de error.

## Validación (2026-12-29, semana 2026-W53)
Comparación de solo lectura de los dos métodos con Normalizer y SiteGIS reales:

- **Muestra de 300 clientes de una sucursal** (258 vinculados y 42 desvinculados), con 1 y 2 consultas simultáneas: 0 filas distintas en las 14 columnas y 0 decisiones distintas.
- **Búsqueda de casos raros en 13 sucursales** (85.306 clientes, 1.713 grupos, todas menos Rosario Norte): 0 grupos salteados por respuestas dudosas, 0 no encontrados, 0 ambiguos y 0 sin leer.
- **El único "no encontrado" de las revisiones guardadas** (semana anterior) hoy figura desvinculado con los dos métodos, con las 14 columnas iguales.

**Lo que no se pudo comprobar con datos reales:** no hay hoy registros ambiguos ni clientes no encontrados. Están cubiertos solo por las pruebas con un SiteGIS falso. El riesgo es acotado: un ID que no vuelve en el lote se consulta individualmente antes de marcarlo, y los registros del lote pasan por la misma regla que los individuales. Tampoco se probó con el servidor real la baja a 1 consulta ante un error.

Si aparece una diferencia, se vuelve al método anterior con `sitegis.metodo: "individual"`.

## Alternativas descartadas
- **Traer las geometrías por lote con `/db/objects/`:** tardó 23 s para 163 objetos, bastante más que buscar de a uno.
- **Usar la latitud y longitud de `/client` para saltear la búsqueda del objeto:** vinieron vacías en los vinculados revisados.
- **Optimizar la descarga de reportes:** el total semanal ya es de pocos minutos.
- **4 simultáneas por defecto:** más rápido, pero multiplica la carga sin saber cuánto aguanta el servidor.

## Consecuencias
- En la comparación real (300 clientes, 86 % vinculados, incluida la carga de la página) rindió unos 890 clientes por minuto con 1 consulta y 1.400 con 2, contra unos 270 del anterior. Las mediciones preliminares, con menos vinculados, habían dado más: la velocidad depende de esa proporción y de la carga del servidor.
- Con 1 simultánea, cada PC pasa de unas 13 a unas 36 peticiones por segundo. Falta confirmar la capacidad con quien administra SiteGIS.
- Al cancelar, lo ya traído del grupo en curso (hasta 50 clientes) no se guarda y se vuelve a consultar al retomar.
