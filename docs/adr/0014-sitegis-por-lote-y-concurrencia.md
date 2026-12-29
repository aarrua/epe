# ADR 0014: SiteGIS por lote y concurrencia acotada

- Estado: Aceptado. El método "lote" queda como opción hasta validarlo contra datos reales.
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
7. **El método anterior sigue disponible y es el predeterminado** (`sitegis.metodo` o `--metodo-sitegis`: `individual` o `lote`). Se cambia el predeterminado cuando la comparación sobre una sucursal con "no encontrado" y registros ambiguos dé filas y decisiones idénticas.
8. **Se espera a que el mapa esté listo** antes de la primera consulta, y **si se cierra Chrome se corta enseguida**, sin reintentos ni filas de error.

## Alternativas descartadas
- **Traer las geometrías por lote con `/db/objects/`:** tardó 23 s para 163 objetos, bastante más que buscar de a uno.
- **Usar la latitud y longitud de `/client` para saltear la búsqueda del objeto:** vinieron vacías en los vinculados revisados.
- **Optimizar la descarga de reportes:** el total semanal ya es de pocos minutos.
- **4 simultáneas por defecto:** más rápido, pero multiplica la carga sin saber cuánto aguanta el servidor.

## Consecuencias
- En muestras chicas de una sucursal, el método por lote rindió entre 1.700 y 1.860 clientes por minuto con 1 consulta y entre 2.300 y 3.500 con 2, contra unos 344 del anterior. Son proyecciones: dependen de la proporción de vinculados y de la carga del servidor.
- Con 1 simultánea, cada PC pasa de unas 13 a unas 36 peticiones por segundo. Falta confirmar la capacidad con quien administra SiteGIS.
- Al cancelar, lo ya traído del grupo en curso (hasta 50 clientes) no se guarda y se vuelve a consultar al retomar.
