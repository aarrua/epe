# ADR 0013: Menú del portal, descarga de faltantes y catálogo de distritos

- Estado: Aceptado
- Fecha: 2026-12-28
- Complementa: ADR 0011 y ADR 0012

## Contexto
Tres necesidades sobre el portal de reportes:

- **"Casos Calles" a veces no cargaba.** El portal guarda en el navegador cuál fue el último reporte abierto, incluso entre sesiones, e ignora el clic si es el mismo. Además oculta el menú lateral al terminar de cargar.
- **Cada semana había que decidir a mano qué sucursales descargar.** Descargar todas repetía las que ya estaban.
- **Faltaba la lista oficial de áreas técnicas y distritos por sucursal**, que hoy solo está en los filtros del reporte.

## Decisión
1. **Pasar siempre por "Comparación de GIS vs BDT" antes de "Casos Calles".** Si no carga, se repite la secuencia una vez y después se falla con un mensaje claro. El visor se reconoce por su filtro de sucursal, porque la opción previa también tiene un botón "Run report".
2. **Un reporte cuenta como válido** si es de la semana ISO actual, tiene todas las columnas requeridas y es de la sucursal correcta. Uno sin filas es válido, con aviso. La grilla y la descarga usan el mismo criterio.
3. **Botón "Faltan N reportes" en lugar de un aviso al abrir la app.** Es un solo clic y no interrumpe. Las sucursales salen del portal; las 14 esperadas solo sirven para calcular N.
4. **Un intento más al final** para las sucursales que fallaron, cuando ya terminaron las demás. Lo usa la app; la consola conserva solo los reintentos inmediatos.
5. **Reservar el perfil de Chrome donde se abre** (`epe_tools/navegador.py`), con un bloqueo local que Windows suelta si el proceso muere. Cubre la app y todos los comandos, incluidos `verificar.py` y `verificar_mapa.py`.
6. **Catálogo en dos versiones.** La completa, con identificadores internos, queda en `%LOCALAPPDATA%\EPE-Tools\catalogo\`. La del repositorio (`epe_tools/datos/catalogo.json`) se arma campo por campo, solo con nombres.
7. **El catálogo se guarda completo o no se guarda.** Una lista se da por cargada cuando desaparecieron las opciones anteriores y está "TODAS" o "TODOS". Si una sucursal falla dos veces, se conserva el catálogo anterior.
8. **Los nombres se guardan como los muestra el portal**, que corta los de área a unos 30 caracteres. No se completan ni se adivinan.
9. **Probar la navegación con un portal falso local** (`tests/portal_falso.py`) y Chrome sin ventana, con perfil temporal. Esos tests se saltean si hay una revisión, una descarga o la app abiertas.

## Alternativas
- **Borrar del navegador el último reporte recordado:** más rápido, pero depende de cómo guarda el portal sus datos internos, junto a la sesión.
- **Armar el catálogo con los reportes descargados:** solo traen distritos con casos esa semana; faltaban 47 de 363.
- **Simular Playwright en Python en los tests:** más rápido, pero no habría detectado los problemas del menú oculto ni de los marcos del visor.

## Consecuencias
- Si el portal cambia el nombre de la opción previa, hay que actualizar `TEXTO_REPORTE_PREVIO`.
- Los tests de navegación suman cerca de dos minutos si se corre la suite sin dividirla.
- El catálogo no se actualiza solo: hay que volver a correr el comando si cambian áreas o distritos.
- Al comparar con nombres completos hay que tolerar el corte de los nombres de área.
