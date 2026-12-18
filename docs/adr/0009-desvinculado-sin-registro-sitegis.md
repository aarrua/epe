# ADR 0009: DESVINCULADO sin registro en SiteGIS como OMITIR_DESVINCULADO

- Estado: Aceptado
- Fecha: 2026-12-18

## Contexto
En pruebas reales con `verificar_mapa.py` aparecieron clientes `DESVINCULADO` en Normalizer que, al buscarse en SiteGIS/CROMO, no devolvían ningún elemento (`REVISAR (no encontrado)`). Por otra parte, cuando SiteGIS no llegó a consultar un ID (por ejemplo, al cortar con `--limite` o interrumpir la corrida), la comparativa también emitía `REVISAR_INCOMPLETO` con motivo `Falta registro en SiteGIS`.

## Decisión
1. En `epe_tools/comparativa.py`, si `estado_normalizer == "DESVINCULADO"` y `estado_sitegis == "REVISAR (no encontrado)"` (es decir, SiteGIS **sí** consultó el ID y confirmó su ausencia), clasificar como `OMITIR_DESVINCULADO` con motivo `"Desvinculado en Normalizer y sin registro en SiteGIS"` y `coincide_vinculacion = ""`.
2. Mantener la precedencia de `ERROR_COMERCIAL` (`ADR 0008`, agregando `[sin registro en SiteGIS]`) y de errores `ERROR:` no catalogados (`REVISAR_INCOMPLETO`).
3. Mantener `REVISAR_INCOMPLETO` cuando:
   - `fila_sitegis is None` (`Falta registro en SiteGIS`, para no ocultar IDs no consultados).
   - `estado_sitegis` es un error técnico/reintentable (`REVISAR (no se pudo leer)`).
   - `estado_normalizer == "VINCULADO"` y SiteGIS devuelve `REVISAR (no encontrado)`.

## Alternativas
- **Clasificar también `fila_sitegis is None` como `OMITIR_DESVINCULADO`:** descartado porque ocultaría registros que nunca se consultaron en SiteGIS (corridas parciales con `--limite` o archivos desfasados).

## Consecuencias
- Los desvinculados confirmados por Normalizer e inexistentes en SiteGIS quedan correctamente agrupados bajo `OMITIR_DESVINCULADO`.
- Las filas sin consulta real en SiteGIS siguen quedando visibles bajo `REVISAR_INCOMPLETO`.
