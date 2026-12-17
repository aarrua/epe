# Verificación de clientes en la intranet

Toma una lista de IDs de cliente, los busca en la intranet y registra si cada uno
está vinculado o desvinculado. Reemplaza el uso de Macro Recorder.

## Instalación (Windows, sin permisos de administrador)

1. Instalar **Python Install Manager**: desde la
   [página de descarga](https://www.python.org/downloads/release/pymanager-265/), en la tabla *Files*,
   bajar **Installer (MSIX)** (no el paquete MSI) y abrirlo. También está en Microsoft Store.
2. En una consola nueva:

```
py install default
py --version
```

3. Desde la carpeta del proyecto:

```
py -m pip install --user -r requirements.txt
```

## Herramientas opcionales (sin permisos de administrador)

- [Visual Studio Code](https://code.visualstudio.com/download): elegir **User Installer**.
- [GitHub Desktop](https://desktop.github.com/download/): se instala para el usuario actual e incluye Git.

## Uso

1. Crear `clientes.txt` en la carpeta del proyecto, con un ID por línea y sin título.
2. Ejecutar:

```
py verificar.py
```

3. Iniciar sesión a mano, ir al buscador y apretar Enter en la consola.
4. Importar `resultados.csv` en la planilla.

**Atención:** cada ejecución sobrescribe `resultados.csv`.

## Resultados posibles

| Estado | Significado |
|---|---|
| `VINCULADO` | Todos los candados de la fila dicen "Cliente Vinculado" |
| `DESVINCULADO` | Todos dicen "Cliente Desvinculado" |
| `REVISAR (estados mezclados)` | Los candados no coinciden |
| `REVISAR (no se pudo leer)` | No apareció la fila en 10 segundos u ocurrió un error |

Tras 5 errores de lectura seguidos, el programa se detiene.

## Documentación

- [CHANGELOG.md](CHANGELOG.md): cambios por versión
- [docs/adr](docs/adr): decisiones y sus motivos
- [AGENTS.md](AGENTS.md): guía para asistentes de IA (`CLAUDE.md` y `GEMINI.md` la importan)

## Datos

No subir IDs, resultados, capturas, direcciones internas ni credenciales.
