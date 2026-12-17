# ADR 0001: Python con Playwright

- Estado: Aceptado
- Fecha: 2026-12-16

## Contexto
La verificación se hacía con Macro Recorder, que depende de la disposición de la pantalla y de
una licencia gratuita. Las PC no tienen permisos de administrador.

## Decisión
Usar Python (instalado por usuario) y Playwright con el Chrome de la PC.

## Alternativas
- **Seguir con Macro Recorder:** frágil ante cambios de pantalla.
- **Java:** viable en versión portable, pero requiere más código para este tipo de tarea.
- **PyAutoGUI:** también depende de coordenadas o imágenes.

## Consecuencias
- Se localizan elementos de la página, no posiciones en pantalla.
- Si cambia el HTML de la intranet, hay que actualizar los selectores.
