# ADR 0010: Sincronización con Google Sheets mediante API v4 opcional

- Estado: Aceptado
- Fecha: 2026-12-22

## Contexto
Hoy los lotes de clientes se descargan manualmente como CSV desde Google Sheets para alimentar `verificar_mapa.py`, y luego se suben/filtran a mano los resultados (`resultados_comparativa.csv` y las filas `LISTO_CALCULAR_ALTURA` de `resultados_mapa.csv`).

## Decisión
1. Incorporar `epe_tools/sheets_sync.py` y la CLI `sincronizar_sheets.py` con cuatro subcomandos: `configurar`, `filtrar-listos` (100% offline), `bajar` y `subir`.
2. Usar **Google Sheets API v4** con dependencias opcionales en `requirements-sheets.txt` (importadas de forma diferida para no afectar `verificar.py`, `verificar_mapa.py` ni los tests offline).
3. Guardar configuración (`sheets.local.json`) y credenciales fuera del repositorio en `%LOCALAPPDATA%\EPE-Tools\`, validando en tiempo de ejecución que ninguna credencial apunte dentro del repo.
   - Modo recomendado: **Service Account** (sin expiración interactiva de tokens; basta compartir la planilla con el `client_email`).
   - Alternativa soportada: **OAuth 2.0 de escritorio**.
4. Escribir siempre en Sheets con `valueInputOption="RAW"` para preservar IDs numéricos/texto (p. ej. casos como `2.5` o ceros a la izquierda) y evitar interpretación de fórmulas.
5. Mantener el filtrado `LISTO_CALCULAR_ALTURA` con las 14 columnas exactas de `COLUMNAS_MAPA` al exportar `resultados_mapa_listos.csv` o la pestaña `Listos_Altura`, evitando que entren `ERROR_COMERCIAL` al cálculo de altura.
6. Soportar `--dry-run` en `bajar` y `subir` sin imprimir IDs reales de clientes en consola.

## Alternativas
- **Guardar credenciales en el repo ignoradas por `.gitignore`:** descartado porque eleva el riesgo de exposición accidental y se pierden al re-clonar.
- **Usar `USER_ENTERED` al subir a Sheets:** descartado por riesgo de conversión automática de fechas/números e inyección de fórmulas.

## Consecuencias
- El proyecto principal y los tests siguen funcionando sin instalar librerías extra.
- `filtrar-listos` y `subir --dry-run` pueden usarse inmediatamente sin configurar Google Cloud.
