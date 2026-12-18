# ADR 0007: Comparativa de dos fuentes (Normalizer API y SiteGIS/CROMO)

- Estado: Aceptado
- Fecha: 2026-12-18

## Contexto
La consulta por lotes a Normalizer (`ADR 0006`) entrega `estado`, `normalizado`, vinculación y los datos de la ficha administrativa del cliente, pero no informa si la ubicación geográfica real del cliente en el mapa coincide con el distrito de su ficha.

Por otro lado, el script previo `Silvio/EPE/automatizar_mapa_rapido.py` consulta SiteGIS/CROMO desde el navegador y genera `resultados_mapa.csv` (consumido por `Silvio/EPE/calcular_alturas.py`), pero presentaba deuda técnica y riesgos respecto de `ADR 0002`: uso de `records[0]` sin validar coincidencia exacta de ID, manejo laxo de valores inesperados de `vinculacion`, variables globales compartidas en llamadas JSONP (`window.RET`, `response_server_api`), falta de detección de HTML ante sesión vencida y ausencia de escritura atómica.

## Decisión
1. **Migración endurecida sin tocar `Silvio/EPE/` (`epe_tools/sitegis.py`):**
   - Mantener la ejecución rápida vía `pagina.evaluate(...)` reutilizando `epe_tools/navegador.py` (`NODE_USE_SYSTEM_CA=1`, perfil persistente en `%LOCALAPPDATA%\EPE-Tools\chrome_profile`, login automático opcional y fallback manual).
   - Validar coincidencia exacta de ID y ambigüedad por registros múltiples antes de clasificar (`REVISAR (...)` ante ausencia, ID distinto o duplicados conflictivos).
   - Clasificar `vinculacion` de forma conservadora (`"1"` → `VINCULADO`, `"0"` → `DESVINCULADO`, cualquier otro valor/vacío → `REVISAR (vinculacion inesperada: ...)`).
   - Eliminar globales compartidas en JSONP y detectar respuestas HTML, HTTP `401`/`403` o `parsererror` como sesión vencida para re-autenticar y reintentar el mismo ID.
   - Ejecutar de forma secuencial con pausa configurable, backoff exponencial ante errores transitorios, freno por errores consecutivos y escritura atómica (`.tmp` + `os.replace`).

2. **Compatibilidad con el módulo de cálculo de altura (`resultados_mapa.csv`):**
   - Conservar exactamente las 14 columnas en `utf-8-sig` y delimitador `;` (`id;estado;id_sucursal;sucursal;id_area;area_tecnica;id_distrito;distrito;ficha_id_sucursal;ficha_id_area;ficha_id_distrito;ficha_distrito;coincide_distrito;area_completa`) para que `Silvio/EPE/calcular_alturas.py` siga leyendo la salida sin cambios.

3. **Comparativa pura y desacoplada (`epe_tools/comparativa.py` + `verificar_mapa.py`):**
   - Cruzar ambos resultados por `id` en un módulo puro sin Playwright (100% testeable offline) generando `resultados_comparativa.csv` (28 columnas, `utf-8-sig`, `;`, escritura atómica).
   - Aplicar una matriz conservadora de `decision`:
     - `LISTO_CALCULAR_ALTURA`: ambos `VINCULADO`, ficha coincidente (`distrito_id` == `ficha_id_distrito`) y `coincide_distrito == "SI"`.
     - `CAMBIO_DISTRITO`: ambos `VINCULADO`, ficha coincidente y `coincide_distrito == "NO"`.
     - `OMITIR_DESVINCULADO`: ambos `DESVINCULADO`.
     - `REVISAR_CONFLICTO_VINCULACION`: uno `VINCULADO` y el otro `DESVINCULADO`.
     - `REVISAR_CONFLICTO_FICHA`: ambos `VINCULADO`, pero falta `distrito_id` en alguna ficha o `distrito_id` de Normalizer difiere de `ficha_id_distrito` de SiteGIS.
     - `REVISAR_INCOMPLETO`: falta el registro en alguna fuente, algún estado no es concluyente o no hay confirmación de distrito en el mapa.
   - `verificar_mapa.py` admite flujo completo (Normalizer + SiteGIS + comparativa), reutilización de un CSV previo (`--normalizer-csv`) o ejecución aislada (`--solo-sitegis`).

4. **Privacidad y configuración local:**
   - La URL, usuario y clave de `sitegis` viven exclusivamente en `%LOCALAPPDATA%\EPE-Tools\config.local.json` (carga interactiva vía `getpass`). Ninguna URL interna, IP, credencial ni dato real se versiona en el repositorio.

## Alternativas
- **Modificar directamente `Silvio/EPE/automatizar_mapa_rapido.py`:** descartado para no interferir con el trabajo paralelo de Silvio sobre `calcular_alturas.py`.
- **Usar únicamente una fuente de verdad:** descartado porque Normalizer no valida el polígono real del mapa y SiteGIS por sí solo no aporta `estado` ni `normalizado` ni detecta desfasajes administrativos entre ambas plataformas.

## Consecuencias
- Los clientes aptos para cálculo de altura quedan separados con respaldo de ambas fuentes (`LISTO_CALCULAR_ALTURA`) y los casos dudosos o conflictivos se aíslan automáticamente para revisión.
- `resultados_mapa.csv` mantiene compatibilidad directa con `Silvio/EPE/calcular_alturas.py`.
- Cuando ambos sistemas difieran en ficha y además en mapa, el registro se clasifica como `REVISAR_CONFLICTO_FICHA` (conservador) para resolver primero la inconsistencia administrativa.
