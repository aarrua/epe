# ADR 0008: Clasificación de errores de Comercial en la comparativa

- Estado: Aceptado
- Fecha: 2026-12-18

## Contexto
En la prueba real de `verificar_mapa.py` aparecieron clientes `VINCULADO` en ambas fuentes y con distrito coincidente cuyo campo `estado_intranet` en Normalizer devolvía mensajes de error de Comercial (por ejemplo, baja en Comercial o código de calle perteneciente a otro distrito).

Como `epe_tools/comparativa.py` no evaluaba `estado_intranet`, esos casos salían clasificados como `LISTO_CALCULAR_ALTURA`, con riesgo de enviarlos al cálculo de altura sin corresponder.

## Decisión
1. Incorporar la constante `DECISION_ERROR_COMERCIAL = "ERROR_COMERCIAL"` en `epe_tools/comparativa.py` (nombre provisional en `SCREAMING_SNAKE_CASE`, centralizado para facilitar renombrarlo si el equipo adopta otra etiqueta).
2. Catalogar como `ERROR_COMERCIAL` (comparando sin tildes, minúsculas y colapsando espacios) los tres mensajes conocidos en `estado_intranet`:
   - `el usuario ya había sido dado de baja en Comercial`
   - `el código de calle pertenece a un distrito distinto que el cliente`
   - `no se encontró la calle en Comercial`
3. Evaluar `estado_intranet` luego de confirmar que ambas fuentes existen y tienen estados de vinculación concluyentes (`VINCULADO`/`DESVINCULADO`), conservando en `motivo_decision` el texto exacto y agregando entre corchetes si además difieren vinculación, ficha o mapa.
4. De forma conservadora (`ADR 0002`), cualquier otro mensaje que comience con `ERROR:` o `ERROR ` no catalogado se clasifica como `REVISAR_INCOMPLETO` para evitar enviarlo a `LISTO_CALCULAR_ALTURA`.

## Alternativas
- **Dejar que `LISTO_CALCULAR_ALTURA` los incluya y filtrarlos manualmente en Excel:** propenso a errores y obliga a inspeccionar `estado_intranet` cada vez.
- **Agrupar cualquier `ERROR:` bajo `ERROR_COMERCIAL`:** descartado porque podría mezclar errores técnicos o casos nuevos de Normalizer que no son de Comercial.

## Consecuencias
- Los tres errores conocidos quedan aislados bajo `ERROR_COMERCIAL` en `resultados_comparativa.csv` sin modificar las 28 columnas ni `resultados_mapa.csv`.
- Como `Silvio/EPE/calcular_alturas.py` consume `resultados_mapa.csv`, la selección final de clientes aptos debe hacerse filtrando `decision == "LISTO_CALCULAR_ALTURA"` en `resultados_comparativa.csv`.
