# Guía para empezar en una PC nueva

Esta guía deja la app funcionando en una PC con Windows. No hace falta ser administrador ni usar la consola.

Antes de empezar, pedile a quien coordina:

- las direcciones de Normalizer, SiteGIS, CROMO y el portal de reportes;
- la ubicación de la carpeta de red compartida;
- qué alias usar en esta PC (por ejemplo, `PC 3`). **Tiene que ser distinto en cada PC.**

También necesitás Google Chrome instalado y tus propios usuarios de Normalizer y SiteGIS.

## 1. Instalar Python

1. Abrí la [página de descarga de Python Install Manager](https://www.python.org/downloads/release/pymanager-265/).
2. En la tabla *Files*, bajá **Installer (MSIX)** y abrilo. También está en Microsoft Store.

Si Windows pide una clave de administrador o bloquea la instalación, cancelá y consultá a sistemas.

## 2. Traer el programa

Elegí **una** de estas opciones. En los dos casos, dejalo en el disco de la PC, no en una carpeta de red.

**Con GitHub Desktop (recomendado, porque permite actualizar):**

1. Instalá [GitHub Desktop](https://desktop.github.com/download/).
2. *File → Clone repository* y elegí el repositorio `aarrua/epe`.
3. Arriba, en *Current branch*, elegí `feature/app_escritorio`. Cuando la app ya esté en `main`, usá `main`.

**Copiando la carpeta:** pedí una copia limpia del programa y pegala, por ejemplo, en Documentos.

> No copies la carpeta `EPE-Tools` de otra PC: ahí están las claves y los datos de clientes de esa persona.

## 3. Instalar lo que usa la app

Abrí la carpeta del programa y hacé doble clic en **`instalar.bat`**. Esperá a que diga *Listo* y cerrá esa ventana. Se hace una sola vez.

Si Windows muestra un aviso de seguridad, confirmá que el archivo es el de esta carpeta antes de seguir. Ante la duda, consultá.

## 4. Abrir y configurar

Hacé doble clic en **`iniciar_app.bat`**. La primera vez, la app pide lo que falta:

1. **Alias de esta PC:** el que te asignaron. No uses tu usuario de Windows.
2. **Carpeta compartida:** buscá la carpeta de red que te indicaron.
3. **Accesos a los sistemas:** pegá las direcciones y cargá tu usuario y tu clave de Normalizer y de SiteGIS.

Todo queda guardado solo en tu PC. Si preferís no guardar tu clave, dejá usuario y clave vacíos y vas a iniciar sesión a mano en Chrome.

Para cambiar algo más adelante, usá el botón **Configurar**, arriba a la derecha.

Debajo del alias tiene que decir *Estado compartido actualizado*. Si dice otra cosa, mirá la tabla de problemas del final.

## 5. Primer uso

1. **Traé los reportes.** Apretá *Faltan N reportes de esta semana: descargarlos*. Baja solo los que no tenés, y la grilla muestra el avance de cada sucursal. Se abre Chrome solo: no lo cierres. Si aparece un aviso para iniciar sesión, hacelo en Chrome y después apretá *Aceptar* en la app.
2. **Mirá la grilla.** Cada celda es una sucursal y un caso:

   | Se ve | Significa |
   |---|---|
   | Un número | Clientes sin revisar |
   | `●` y un alias | Lo está revisando esa PC |
   | `✓` y un alias | Ya se revisó esta semana |
   | `–` | No hay clientes en ese caso |
   | Vacío | Falta descargar el reporte de esta semana |

3. **Elegí qué revisar.** Hacé clic en una celda y apretá **Revisar**. Empezá por una con pocos clientes. Con el caso *Todos* se revisan los casos de esa sucursal de a uno.
4. **Esperá a que termine.** Abajo se ven el avance y el tiempo restante. No cierres la ventana de Chrome que abrió la app; podés trabajar en otra cosa mientras tanto.

Los resultados quedan en tu PC. Para verlos, pegá esto en la barra de direcciones del Explorador de archivos:

```
%LOCALAPPDATA%\EPE-Tools\revisiones
```

El archivo `resultados_comparativa.csv` de cada caso se abre con Excel.

## Buenas costumbres

- Si necesitás parar, usá **Cancelar**. Lo consultado queda guardado, el caso se libera y después se retoma desde ahí.
- Los CSV tienen datos de clientes. No los subas a internet ni los copies a la carpeta compartida.
- No compartas `config.local.json`: contiene tu clave.

## Si algo no anda

| Qué pasa | Qué hacer |
|---|---|
| Dice que falta Python | Repetí el paso 1 y después el 3 |
| Dice que falta instalar lo que usa la app | Ejecutá `instalar.bat` |
| Dice que ya está abierta en esta PC | Buscala en la barra de tareas. Hay una sola app por PC |
| La carpeta compartida no está accesible | Abrila con el Explorador para ver si hay red. Si cambió, usá *Configurar → Carpeta compartida* |
| El botón *Revisar* está gris | Falta el reporte de esta semana o la carpeta compartida no responde |
| Un caso está ocupado por una PC que se apagó | Se libera solo a los 3 minutos |
| Una sucursal dice *✗ falló* | La app ya la reintentó. Apretá de nuevo el botón de los reportes que faltan. Si sigue, bajá el CSV a mano con **todas** las columnas y usá *Importar CSV* |
| Dice que hay una revisión o una descarga usando Chrome | Esperá a que termine la otra tarea de esta PC y probá de nuevo |
| Un botón *Abrir...* está gris | Falta esa dirección en *Configurar → Accesos y claves* |

Si no se resuelve, pasá el texto del registro que está abajo a la derecha. No muestra datos de clientes ni claves.
