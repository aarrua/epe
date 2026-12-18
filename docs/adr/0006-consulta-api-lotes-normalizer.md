# ADR 0006: Consulta por lotes a la API interna de Normalizer

- Estado: Aceptado
- Fecha: 2026-12-17

## Contexto
En la prueba real de `verificar.py` con `--modo dom` se detectaron dos problemas:
1. El tooltip de `i.normalizadoFont` mostraba `"Cliente Normalizado"` en clientes cuyo campo `estado` real en la API era `"Sin datos"` (por tener `normalizado: "SI"`), mezclando dos atributos distintos.
2. Consultar clientes de a uno por interfaz Angular es lento y depende de tiempos de renderizado. El frontend consume una API interna JSON vía `GET` que admite lotes de IDs en `fsClientIds` (con `meterIds=`, `prf=` y `distritos=` vacíos) y devuelve todos los campos relevantes en una sola respuesta estructurada.

## Decisión
1. **Descubrimiento dinámico en memoria (`epe_tools/normalizer_api.py`):**
   - No guardar URLs internas reales ni tokens JWT en el código o el repositorio (público).
   - Interceptar en memoria con `page.on("request", ...)` la primera petición saliente cuya query string contenga `fsClientIds=` y leer `request.header_value("authorization")`. Si aún no se disparó ninguna consulta tras el login, ejecutar una única búsqueda por UI con el primer ID pendiente para capturar `(endpoint_url, authorization)`. Permitir `api_url` opcional en `config.local.json` (vacío en `config.example.json`).

2. **Consultas por lotes y parser conservador (`--modo api` por defecto, `--lote 50`):**
   - Consultar en lotes mediante `context.request.get(...)` enviando `fsClientIds`, `meterIds=""`, `prf=""`, `distritos=""` y `authorization`, sin enviar `if-none-match`. Antes de iniciar Playwright se establece `NODE_USE_SYSTEM_CA=1` (si no está definida) para que Node.js confíe en el almacén de certificados de Windows con verificación HTTPS activa, dejando `--ignorar-ssl` (`ignore_https_errors`) solo como fallback.
   - Indexar la respuesta por `fsClientId` sin asumir orden; marcar `REVISAR` ante ID ausente, duplicado conflictivo o valor de `vinculado` distinto de `SI`/`NO`.
   - Aplicar `.strip()` en textos como `area`, `estado`, `sucursal`, `distrito`, `normalizado` y `streetName`, y **excluir** datos personales (`fullName`, `planRutaFolio`, `fullAddress`) de `resultados.csv`.

3. **Resiliencia ante sesión vencida y errores de red:**
   - Ante `401`, `403` o respuesta HTML con código `200`, invalidar el token en memoria, re-autenticar en Chrome y reintentar el mismo lote.
   - Ante timeouts, errores de red o HTTP `5xx`/`429`, aplicar backoff exponencial breve antes de marcar el lote como `REVISAR (no se pudo leer)` para reintento en la próxima corrida.

4. **Fallback legacy:**
   - Conservar `--modo dom` únicamente como alternativa de compatibilidad, advirtiendo que su tooltip puede diferir del `estado` real de la API.

## Alternativas
- **Seguir leyendo solo el DOM:** descarta datos ricos (`normalizado`, `sucursal`, `area`, `distrito`, calle/altura) y confunde `estado` con `normalizado`.
- **Hardcodear endpoint y autenticación fuera de Chrome:** viola las reglas de repositorio público y duplica la gestión de sesión/login.

## Consecuencias
- Se obtiene información exacta (`estado` y `normalizado` por separado) a velocidad de lotes.
- `sucursal`, `area`, `distrito` y `distrito_id` provienen de la ficha administrativa del cliente en Normalizer y **no reemplazan** el chequeo geográfico en mapa de `feature/chequeo_distrito`.
- El token nunca se persiste en disco ni en Git.
