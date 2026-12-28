# ADR 0011: App de escritorio híbrida y coordinación por carpeta compartida

- Estado: Aceptado
- Fecha: 2026-12-23

> El número 0010 corresponde a la sincronización con Google Sheets, en la rama `feature/sync_sheets`.

## Contexto
Hasta 7 PCs revisan los casos de 14 sucursales cada semana. Con la consola, cada persona tenía que descargar los reportes a mano, armar la entrada y avisar a las demás qué estaba haciendo, con riesgo de repetir trabajo. No hay un servidor propio ni permisos de administrador, pero sí una carpeta de red compartida.

## Decisión
1. **Lógica separada de la interfaz:** todo vive en `epe_tools/` sin importar `tkinter`. `app_escritorio.py` solo llama funciones, pasando un callback de progreso y un `threading.Event` para cancelar. Así se puede reutilizar en una futura web.
2. **Una tarea a la vez:**
   - Playwright sync se crea y se usa dentro de un hilo trabajador, que se comunica con la ventana por `queue.Queue` y `after()`.
   - Un lock local (`InstanciaUnica`) impide abrir dos veces la herramienta en una PC, porque el perfil persistente de Chrome no lo admite. Windows lo suelta solo si el proceso muere.
3. **Coordinación por turnos numerados (`epe_tools/coordinacion.py`):**
   - Cada intento de revisar (semana ISO, sucursal, caso) crea un archivo `<sucursal>__<caso>.NNNN.lock` con creación exclusiva (`O_CREAT|O_EXCL`), un `.latido` que se renueva cada ~30 s y un `.fin` con el resultado.
   - Si el turno terminó o pasó 3 minutos sin latido (configurable), el siguiente se toma creando el número que sigue. Nadie borra ni pisa archivos ajenos, dos PCs no pueden tomar el mismo turno y la dueña anterior detecta que lo perdió.
   - Nunca se reabre para escribir un archivo existente: se crea uno nuevo y se usa `os.replace`. Hay carpetas de red que niegan "escribir atributos", y ahí Windows rechaza la reapertura aunque permita crear, renombrar y borrar.
   - El vencimiento se mide con la fecha que pone el servidor de archivos, no con el reloj de cada PC.
   - Estados: `libre`, `en_curso` (qué PC y desde cuándo) y `revisado` (qué PC, cuándo y conteos). En curso en otra PC, bloquea; ya revisado esta semana, pide confirmación.
4. **"Todos" no es un caso más:** se recorren los casos de a uno, soltando cada turno al terminar. Los que tiene otra PC se saltean y se informan. La confirmación para repetir se pide una sola vez, con la lista completa.
5. **Solo metadatos en la carpeta compartida:** semana, sucursal, caso, alias de la PC, estado, fechas y cantidades por decisión. Los conteos se validan para que no pueda entrar un ID. El alias lo elige la persona y no puede ser el usuario de Windows. Los CSV con IDs quedan en `%LOCALAPPDATA%\EPE-Tools\`.
6. **Resumen para los jefes:** cada PC escribe su `<semana>\resumen\<alias>\resumen_semanal.csv` con el agregado de todas las PCs. No hay un archivo único porque cada PC escribe solo lo propio; vale el más reciente.
7. **Configuración desde la app:** alias, carpeta, URLs y credenciales se cargan en la ventana y se guardan solo en `config.local.json`, con las mismas reglas que `--reconfigurar`. La clave guardada no se vuelve a mostrar y el registro no informa valores.
8. **Fallos conservadores:** si no se pudo leer a ningún cliente, el caso no se da por revisado. Lo que falla después de una segunda pasada queda como `REVISAR_INCOMPLETO`.

### Nombres
- Casos canónicos: `1`, `2`, `2.5`, `3`, `4`, `5`, `6`, `7`.
- `LISTO_CALCULAR_ALTURA` sigue siendo una **decisión** de la comparativa (`ADR 0007`).
- Los **estados de flujo** del cliente quedan reservados para las próximas ramas y no están implementados: `listo_para_calcular_altura`, `listo_para_normalizar` y `corregido`.

## Alternativas
- **Servidor o base de datos central:** requiere infraestructura y permisos que hoy no hay.
- **SQLite en la carpeta de red:** su bloqueo no es confiable sobre recursos compartidos.
- **Un único archivo de estado compartido:** varias PCs lo pisarían entre sí.
- **Borrar el bloqueo vencido y crear otro:** entre las dos operaciones, dos PCs pueden creer que lo tienen.
- **Dejar la contraseña fuera del disco:** más seguro, pero obliga a iniciar sesión a mano cada vez. Sigue disponible dejando usuario y clave vacíos.

## Consecuencias
- Si la carpeta de red no responde, no se puede revisar desde la app, pero sí descargar reportes. Durante una revisión, un corte más largo que el vencimiento da el turno por perdido y lo consultado queda guardado para retomarlo.
- Los archivos de turnos se acumulan por semana. Son muy chicos y se pueden borrar a mano las semanas viejas.
- Un alias repetido en dos PCs no rompe los turnos, pero confunde quién tiene cada caso.
- `config.local.json` guarda la clave en texto plano dentro del perfil de Windows (como desde `ADR 0005`): no se debe copiar entre PCs ni compartir.
- `verificar.py` y `verificar_mapa.py` no usan el lock local: no hay que correrlos con la app trabajando.
