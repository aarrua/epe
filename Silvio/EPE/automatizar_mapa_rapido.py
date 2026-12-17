import csv
import os
import time
from playwright.sync_api import sync_playwright

ARCHIVO_ENTRADA = "clientes.txt"
ARCHIVO_SALIDA = "resultados_mapa.csv"
PAUSA_ENTRE_CLIENTES = 0.05  # segundos (subilo a 0.1 si notás lento el servidor)
REINTENTOS = 2
COLUMNAS = [
    "id",
    "estado",
    "id_sucursal",
    "sucursal",
    "id_area",
    "area_tecnica",
    "id_distrito",
    "distrito",
    "ficha_id_sucursal",
    "ficha_id_area",
    "ficha_id_distrito",
    "ficha_distrito",
    "coincide_distrito",
    "area_completa",
]

JS_CONSULTAR_CLIENTE = """
async (idCliente) => {
    const iframe = document.querySelector('iframe[name="mapa_iframe"]') || document.querySelector('iframe');
    if (!iframe || !iframe.contentWindow) {
        throw new Error("No se encontró el iframe del mapa.");
    }
    const fw = iframe.contentWindow;

    const limpiarId = (v) => {
        if (v == null) return "";
        const s = String(v).trim();
        return (s === "" || s === "0") ? "" : s;
    };

    const respuestaVacia = (estado, ficha = {}, areaCompleta = "") => ({
        estado,
        id_sucursal: "",
        sucursal: "",
        id_area: "",
        area_tecnica: "",
        id_distrito: "",
        distrito: "",
        ficha_id_sucursal: ficha.ficha_id_sucursal || "",
        ficha_id_area: ficha.ficha_id_area || "",
        ficha_id_distrito: ficha.ficha_id_distrito || "",
        ficha_distrito: ficha.ficha_distrito || "",
        coincide_distrito: "",
        area_completa: areaCompleta,
    });

    const ajaxJsonp = (jq, url, data) => new Promise((resolve, reject) => {
        jq.ajax({
            url: url,
            dataType: 'jsonp',
            data: data,
            timeout: 15000,
            success: () => resolve(),
            error: (xhr, status, err) => reject(new Error(`Error en ${url}: ${status} ${err || ''}`))
        });
    });

    // --- PASO 1: Consultar /client (con fallback de codificación para tildes) ---
    const payload = {
        cmd: "get",
        selected: [],
        limit: 100,
        offset: 0,
        search: [{ field: "id", type: "text", operator: "is", value: idCliente }],
        searchLogic: "AND"
    };

    const respClient = await fetch("/client", {
        method: "POST",
        credentials: "include",
        headers: {
            "accept": "text/plain, */*; q=0.01",
            "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
            "x-requested-with": "XMLHttpRequest"
        },
        body: "request=" + encodeURIComponent(JSON.stringify(payload))
    });

    if (!respClient.ok) {
        throw new Error(`HTTP ${respClient.status} en /client`);
    }

    const bufferClient = await respClient.arrayBuffer();
    let textoClient = new TextDecoder("utf-8").decode(bufferClient);
    if (textoClient.includes("\\uFFFD")) {
        textoClient = new TextDecoder("windows-1252").decode(bufferClient);
    }
    const dataClient = JSON.parse(textoClient);

    if (!dataClient.records || dataClient.records.length === 0) {
        return respuestaVacia("NO ENCONTRADO");
    }

    const registro = dataClient.records[0];
    const ficha = {
        ficha_id_sucursal: limpiarId(registro.area1_id),
        ficha_id_area: limpiarId(registro.area2_id),
        ficha_id_distrito: limpiarId(registro.area3_id),
        ficha_distrito: registro.area3 ? String(registro.area3).trim() : "",
    };

    if (String(registro.vinculacion) !== "1") {
        return respuestaVacia("DESVINCULADO", ficha);
    }

    // --- PASO 2 y 3: Buscar objeto geográfico (attr_id 61 y fallback por name) y consultar polígono ---
    const buscarObjetos = async (params) => {
        window.RET = null;
        await ajaxJsonp(window.$, "/server/db/search", { var: "RET", ...params });
        return (window.RET && Array.isArray(window.RET.arr)) ? window.RET.arr : [];
    };

    const suministroId = registro.suministroId;
    const ordenarCandidatos = (lista) => {
        return lista
            .filter(o => o.pts && o.pts.length >= 2)
            .sort((a, b) => {
                const puntaje = (o) => {
                    let p = 0;
                    if (Number(o.is_geo) === 1) p += 100;
                    if (String(o.name || "").trim() === String(idCliente).trim()) p += 80;
                    if (Math.abs(o.pts[0]) > 100000 && Math.abs(o.pts[1]) > 100000) p += 50;
                    if (o.id === suministroId) p += 10;
                    return p;
                };
                return puntaje(b) - puntaje(a);
            });
    };

    const probarPoligono = async (candidatos) => {
        for (const objeto of candidatos) {
            fw.response_server_api = {};
            await ajaxJsonp(fw.$, fw.URLBASE + "coordinates/xy/", {
                x: objeto.pts[0],
                y: objeto.pts[1],
                var: "response_server_api"
            });
            if (fw.response_server_api && fw.response_server_api.area) {
                return fw.response_server_api.area;
            }
        }
        return null;
    };

    const objetosAttr = await buscarObjetos({ name: idCliente, attr_id: 61 });
    const vistos = new Set(objetosAttr.map(o => o.id));
    let areaId = await probarPoligono(ordenarCandidatos(objetosAttr));

    if (!areaId) {
        const porNombre = await buscarObjetos({ name: idCliente });
        const exactos = porNombre.filter(o => String(o.name || "").trim() === String(idCliente).trim());
        const pool = exactos.length > 0 ? exactos : porNombre;
        const nuevos = pool.filter(o => !vistos.has(o.id));
        if (nuevos.length > 0) {
            areaId = await probarPoligono(ordenarCandidatos(nuevos));
        }
        if (!areaId && objetosAttr.length === 0 && nuevos.length === 0) {
            return respuestaVacia("VINCULADO", ficha, "SIN GEOMETRIA EN MAPA");
        }
    }

    if (!areaId) {
        return respuestaVacia("VINCULADO", ficha, "SIN AREA EN COORDENADAS");
    }

    // Índice cacheado cromoId -> clave interna de AREANAMES
    const areanames = window.AREANAMES || fw.AREANAMES || {};
    const totalAreas = Object.keys(areanames).length;
    if (!window.__cromoIndex || window.__cromoIndexSize !== totalAreas) {
        window.__cromoIndex = {};
        for (const [k, v] of Object.entries(areanames)) {
            if (v && v.cromoId != null) {
                window.__cromoIndex[String(v.cromoId)] = k;
            }
        }
        window.__cromoIndexSize = totalAreas;
    }

    const internalId = areanames[areaId] ? String(areaId) : window.__cromoIndex[String(areaId)];

    const classesArea = (fw.Config && fw.Config.classes_area) || (window.Config && window.Config.classes_area) || null;
    const nombresFiltrados = [];
    const nombresTodos = [];

    let id_sucursal = "", sucursal = "";
    let id_area = "", area_tecnica = "";
    let id_distrito = "", distrito = "";

    let curId = internalId;
    let pasos = 0;

    while (curId && String(curId) !== "0" && areanames[curId] && pasos < 15) {
        const a = areanames[curId];
        const nombreLimpio = a.name ? String(a.name).trim() : "";
        const clase = String(a.class);

        if (clase === "8010" && !id_sucursal) {
            id_sucursal = String(curId);
            sucursal = nombreLimpio;
        } else if (clase === "8011" && !id_area) {
            id_area = String(curId);
            area_tecnica = nombreLimpio;
        } else if (clase === "8012" && !id_distrito) {
            id_distrito = String(curId);
            distrito = nombreLimpio;
        }

        if (nombreLimpio) {
            nombresTodos.push(nombreLimpio);
            if (!classesArea || classesArea[a.class]) {
                nombresFiltrados.push(nombreLimpio);
            }
        }
        curId = a.parent;
        pasos++;
    }

    const listaFinal = (nombresFiltrados.length > 0 ? nombresFiltrados : nombresTodos).reverse();
    const textoArea = listaFinal.join(" / ");

    let coincideDistrito = "";
    if (id_distrito) {
        coincideDistrito = (id_distrito === ficha.ficha_id_distrito) ? "SI" : "NO";
    }

    return {
        estado: "VINCULADO",
        id_sucursal,
        sucursal,
        id_area,
        area_tecnica,
        id_distrito,
        distrito,
        ...ficha,
        coincide_distrito: coincideDistrito,
        area_completa: textoArea || `AREA_ID:${areaId}`,
    };
}
"""


def formatear_tiempo(segundos):
    segundos = int(max(0, segundos))
    h, resto = divmod(segundos, 3600)
    m, s = divmod(resto, 60)
    if h > 0:
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s"


def cargar_progreso():
    ya_procesados = set()
    if not os.path.exists(ARCHIVO_SALIDA):
        return ya_procesados, True

    formato_distinto = False
    filas_validas = []
    reintentables = 0

    with open(ARCHIVO_SALIDA, "r", newline="", encoding="utf-8-sig") as f:
        lector = csv.DictReader(f, delimiter=";")
        if lector.fieldnames != COLUMNAS:
            formato_distinto = True
        else:
            for fila in lector:
                if (
                    fila["estado"].startswith("ERROR")
                    or fila["area_completa"] == "SIN AREA EN COORDENADAS"
                ):
                    reintentables += 1
                else:
                    filas_validas.append(fila)
                    ya_procesados.add(fila["id"])

    if formato_distinto:
        backup = f"resultados_mapa_anterior_{int(time.time())}.csv"
        os.rename(ARCHIVO_SALIDA, backup)
        print(f"Formato anterior detectado: se movió a '{backup}' para arrancar limpio.")
        return ya_procesados, True

    if reintentables > 0:
        with open(ARCHIVO_SALIDA, "w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.DictWriter(f, fieldnames=COLUMNAS, delimiter=";")
            escritor.writeheader()
            escritor.writerows(filas_validas)
        print(f"Se limpiaron {reintentables} filas con error o sin área para reintentarlas ahora.")

    return ya_procesados, False


# --- EJECUCIÓN PRINCIPAL ---

with open(ARCHIVO_ENTRADA, encoding="utf-8-sig") as f:
    ids_brutos = [linea.strip() for linea in f if linea.strip()]

ids_unicos = list(dict.fromkeys(ids_brutos))
if len(ids_unicos) < len(ids_brutos):
    print(f"Se quitaron {len(ids_brutos) - len(ids_unicos)} IDs duplicados de {ARCHIVO_ENTRADA}.")

ya_procesados, escribir_encabezado = cargar_progreso()
pendientes = [cid for cid in ids_unicos if cid not in ya_procesados]

if not pendientes:
    print(f"Todos los {len(ids_unicos)} clientes ya están procesados en {ARCHIVO_SALIDA}.")
    raise SystemExit(0)

print(f"Total únicos: {len(ids_unicos)} | Ya procesados: {len(ya_procesados)} | Pendientes: {len(pendientes)}")

with sync_playwright() as p, open(ARCHIVO_SALIDA, "a", newline="", encoding="utf-8-sig") as salida:
    navegador = p.chromium.launch(channel="chrome", headless=False)
    pagina = navegador.new_page()
    input("Iniciá sesión, dejá el mapa cargado y apretá Enter acá...")

    escritor = csv.writer(salida, delimiter=";")
    if escribir_encabezado:
        escritor.writerow(COLUMNAS)
        salida.flush()

    errores_seguidos = 0
    procesados_sesion = 0
    errores_sesion = 0
    inicio = time.time()

    try:
        for i, id_cliente in enumerate(pendientes, 1):
            res = None
            ultimo_error = None

            for intento in range(1, REINTENTOS + 1):
                try:
                    res = pagina.evaluate(JS_CONSULTAR_CLIENTE, id_cliente)
                    ultimo_error = None
                    break
                except Exception as e:
                    ultimo_error = str(e).splitlines()[0][:120]
                    if intento < REINTENTOS:
                        time.sleep(1.5)

            if ultimo_error is None:
                fila = [
                    id_cliente,
                    res["estado"],
                    res["id_sucursal"],
                    res["sucursal"],
                    res["id_area"],
                    res["area_tecnica"],
                    res["id_distrito"],
                    res["distrito"],
                    res["ficha_id_sucursal"],
                    res["ficha_id_area"],
                    res["ficha_id_distrito"],
                    res["ficha_distrito"],
                    res["coincide_distrito"],
                    res["area_completa"],
                ]
                errores_seguidos = 0
                estado_txt = res["estado"]
                aviso_dif = (
                    f" [DIF FICHA: {res['ficha_id_distrito']} {res['ficha_distrito']}]"
                    if res["coincide_distrito"] == "NO"
                    else ""
                )
                detalle = (
                    f"({res['id_sucursal']}/{res['id_area']}/{res['id_distrito']}) {res['area_completa']}{aviso_dif}"
                    if res["area_completa"]
                    else ""
                )
            else:
                fila = [id_cliente, f"ERROR ({ultimo_error})"] + [""] * (len(COLUMNAS) - 2)
                errores_seguidos += 1
                errores_sesion += 1
                estado_txt = fila[1]
                detalle = ""

            escritor.writerow(fila)
            salida.flush()
            procesados_sesion += 1

            transcurrido = time.time() - inicio
            velocidad = procesados_sesion / transcurrido if transcurrido > 0 else 0
            eta = (len(pendientes) - i) / velocidad if velocidad > 0 else 0
            pct = (i / len(pendientes)) * 100

            print(
                f"[{i}/{len(pendientes)} | {pct:5.1f}% | ETA {formatear_tiempo(eta)}] "
                f"{id_cliente} -> {estado_txt}" + (f" | {detalle}" if detalle else "")
            )

            if errores_seguidos >= 5:
                print("\n--- 5 errores seguidos: puede haberse vencido la sesión o caído la red ---")
                input("Revisá Chrome (logueate de nuevo si hace falta) y apretá Enter para seguir (o Ctrl+C para cortar)...")
                errores_seguidos = 0

            if PAUSA_ENTRE_CLIENTES > 0:
                time.sleep(PAUSA_ENTRE_CLIENTES)

    except KeyboardInterrupt:
        print("\nPausado por el usuario. Todo lo procesado hasta acá quedó guardado.")
    finally:
        total = time.time() - inicio
        print(
            f"\nResumen: {procesados_sesion} procesados en {formatear_tiempo(total)} "
            f"(errores en esta corrida: {errores_sesion})."
        )
        if errores_sesion > 0:
            print("Volvé a correr el script cuando quieras para reintentar automáticamente solo los que dieron error.")
        navegador.close()