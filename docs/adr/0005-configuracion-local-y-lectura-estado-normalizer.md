# ADR 0005: Configuración local, lectura de estado en Normalizer y desacoplamiento

- Estado: Aceptado
- Fecha: 2026-12-17

## Contexto
La versión base de `verificar.py` mezclaba argumentos, navegador, lectura de archivos y reglas de negocio en un único archivo, sobrescribía `resultados.csv` en cada corrida y dependía únicamente de `clientes.txt` y login manual desde cero en cada ejecución. Además, se necesita registrar el estado adicional mostrado en la intranet sobre `i.normalizadoFont` (donde Angular Material guarda el texto del tooltip en elementos dinámicos referenciados por `aria-describedby`), soportar planillas descargadas de Google Sheets en formato `.csv` con columna `--caso`, y preparar el código para futuras ramas (sincronización directa con Google Sheets y app de escritorio con `tkinter`).

## Decisión
1. **Configuración local y perfil persistente fuera del repositorio (`epe_tools/config.py`):**
   - Guardar la configuración real en `%LOCALAPPDATA%\EPE-Tools\config.local.json` (con `config.example.json` como plantilla vacía versionada) y el perfil persistente de Chrome en `%LOCALAPPDATA%\EPE-Tools\chrome_profile`.
   - Solicitar URL, usuario y clave por consola con `getpass` solo cuando falte configuración o se indique `--reconfigurar`, permitiendo pasar `--config` para pruebas.
   - En `epe_tools/navegador.py`, usar `launch_persistent_context` con Chrome local, intentar login automático si hay credenciales configuradas y formulario visible, y hacer fallback automático a login manual ante `--login-manual`, captcha, 2FA o error de autenticación.

2. **Lectura conservadora de vinculación y `i.normalizadoFont` (`epe_tools/estado_cliente.py`):**
   - Mantener el criterio conservador de `ADR 0002` (coincidencia exacta del ID en la fila `tr` y `REVISAR` ante duda o mezcla).
   - Para `i.normalizadoFont`, resolver en tiempo de ejecución el atributo `aria-describedby` (uno o varios IDs separados por espacio) leyendo `text_content()` de los elementos referenciados, sin hacer hover, sin hardcodear IDs numéricos de Angular Material CDK y sin inferir estados por clases de color. Usar `mattooltip` como fallback (y en sentido inverso para `i.vinculadoFont`).
   - Guardar el texto crudo en `estado_intranet`. Si `i.normalizadoFont` no está dentro de la fila `tr`, buscar únicamente en un contenedor de detalle ligado de forma inequívoca al ID buscado; ante ausencia o ambigüedad, marcar `NO_DISPONIBLE` o `REVISAR`.

3. **Abstracción de fuentes y salidas (`epe_tools/fuentes.py`):**
   - Definir contratos `FuenteClientes` y `DestinoResultados` e implementaciones locales para `.txt` y `.csv` exportados desde Google Sheets (detección de delimitador `,`/`;`, fallback `utf-8-sig` / `utf-8` / `windows-1252`, selección por `--columna-id`, deduplicación preservando orden y columna opcional `--caso`).
   - Reanudar automáticamente salidas CSV previas limpiando filas con error mediante escritura atómica (`.tmp` + `os.replace`).

4. **Desacoplamiento lógica / CLI:**
   - Exponer `procesar_clientes(clientes, config, opciones, on_progress=..., on_result=..., cancel_event=...)` separada de `argparse` en `verificar.py`.

## Alternativas
- **Mantener todo en `verificar.py` y usar solo `.txt`:** más simple en lo inmediato, pero obliga a reescribir la lógica al sumar Google Sheets o la interfaz de escritorio.
- **Usar hover del mouse para leer el tooltip:** lento, frágil ante foco de ventana y dependiente de animaciones de Angular Material.

## Consecuencias
- Los archivos locales de trabajo (`clientes.txt`, `resultados.csv`, `config.local.json`, `chrome_profile/`) quedan fuera del repositorio.
- En pruebas con la intranet real debe confirmarse si `i.normalizadoFont` vive dentro de la fila `tr` o en un panel de detalle separado y ajustar `SELECTORES_ESTADO_CLIENTE` si hace falta.
- Futuras ramas podrán sumar fuentes de Google Sheets o una interfaz gráfica reutilizando `epe_tools` sin tocar la lógica de verificación.
