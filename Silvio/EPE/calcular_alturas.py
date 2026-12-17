import argparse
import csv
import math
import os
import time
from playwright.sync_api import sync_playwright

ARCHIVO_ENTRADA = "resultados_mapa.csv"
ARCHIVO_SALIDA = "resultados_alturas.csv"
ARCHIVO_PRUEBA_IDS = "prueba_alturas.csv"
PAUSA_ENTRE_CLIENTES = 0.05
REINTENTOS = 2

COLUMNAS = [
    "id",
    "estado_calculo",
    "distrito",
    "calle_actual",
    "altura_actual",
    "calle_nueva",
    "altura_nueva",
    "id_calle_nueva",
    "rango_vereda",
    "dist_vereda_m",
    "dist_manzana_m",
    "clase_pilar",
    "id_suministro",
    "id_pilar",
    "id_manzana",
    "id_vereda",
    "pilar_x",
    "pilar_y",
    "nota",
]

JS_OBTENER_DATOS_CLIENTE = """
async (idCliente) => {
    const iframe = document.querySelector('iframe[name="mapa_iframe"]') || document.querySelector('iframe');
    if (!iframe || !iframe.contentWindow) {
        throw new Error("No se encontró el iframe del mapa.");
    }
    const fw = iframe.contentWindow;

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

    const getObject = async (objId) => {
        try {
            const r = await fetch(`/server/db/objects/${objId}`, { credentials: "include" });
            if (r.ok) {
                const txt = await r.text();
                try {
                    const j = JSON.parse(txt);
                    return (j && j.response) ? j.response : j;
                } catch (e) {}
            }
        } catch (e) {}
        window.__TMP_OBJ = null;
        await ajaxJsonp(window.$, `/server/db/objects/${objId}`, { var: "__TMP_OBJ" });
        const raw = window.__TMP_OBJ;
        return (raw && raw.response) ? raw.response : raw;
    };

    const buscarObjetos = async (params) => {
        window.RET = null;
        await ajaxJsonp(window.$, "/server/db/search", { var: "RET", ...params });
        return (window.RET && Array.isArray(window.RET.arr)) ? window.RET.arr : [];
    };

    const getClases = () => (
        window.CLASSES ||
        (fw && fw.CLASSES) ||
        (window.Config && window.Config.classes) ||
        (fw && fw.Config && fw.Config.classes) ||
        {}
    );

    const descClase = (cid) => {
        if (cid == null) return "";
        const c = getClases()[cid];
        if (!c) return "";
        return String(c.description || c.name || c.title || "").trim();
    };

    const detectarOmisionClase = (cid, desc) => {
        const ncid = Number(cid);
        if (ncid === 622 || /consumos?\\s*especiales|\\bce\\b/i.test(desc || "")) {
            return "OMITIDO_PILAR_CE";
        }
        if (ncid === 1022 || /infra\\s*caja\\s*alumbrado|caja\\s*alumbrado/i.test(desc || "")) {
            return "OMITIDO_CAJA_ALUMBRADO";
        }
        return null;
    };

    const resolverNombreCalle = (streetId) => {
        if (!streetId || Number(streetId) === 0) return "";
        try {
            if (typeof window.nombre_calle === "function") {
                const n = window.nombre_calle(streetId);
                if (n) return String(n).trim();
            }
        } catch (e) {}
        try {
            if (fw && typeof fw.nombre_calle === "function") {
                const n = fw.nombre_calle(streetId);
                if (n) return String(n).trim();
            }
        } catch (e) {}
        const st = window.STREETS || (fw && fw.STREETS) || {};
        const item = st[streetId];
        if (typeof item === "string") return item.trim();
        if (item && typeof item === "object") {
            return String(item.name || item.descr || item.description || "").trim();
        }
        return "";
    };

    // --- PASO 1: Ubicar suministro geográfico del cliente ---
    const elegirSuministro = (lista) => {
        const validos = lista.filter(o => o && o.pts && o.pts.length >= 2);
        if (!validos.length) return null;
        validos.sort((a, b) => {
            const score = (o) => {
                let s = 0;
                if (Number(o.is_geo) === 1) s += 100;
                if (Number(o.class) === 971) s += 50;
                if (String(o.name || "").trim() === String(idCliente).trim()) s += 40;
                if (Math.abs(o.pts[0]) > 100000 && Math.abs(o.pts[1]) > 100000) s += 30;
                return s;
            };
            return score(b) - score(a);
        });
        return validos[0];
    };

    let encontrados = await buscarObjetos({ name: idCliente, attr_id: 61 });
    let sumResumen = elegirSuministro(encontrados);

    if (!sumResumen || Number(sumResumen.is_geo) !== 1) {
        const porNombre = await buscarObjetos({ name: idCliente });
        const exactos = porNombre.filter(o => String(o.name || "").trim() === String(idCliente).trim());
        const cand = elegirSuministro(exactos.length ? exactos : porNombre);
        if (cand && (!sumResumen || Number(cand.is_geo) === 1)) {
            sumResumen = cand;
        }
    }

    if (!sumResumen) {
        return { estado: "SIN_SUMINISTRO" };
    }

    const suministro = await getObject(sumResumen.id);
    if (!suministro || !suministro.id) {
        return { estado: "SIN_SUMINISTRO" };
    }

    const addr = suministro.address || {};
    const calleActual = String(addr.descr || "").trim();
    const alturaActual = (addr.number != null) ? String(addr.number).trim() : "";
    const sumPts = (Array.isArray(suministro.pts) && suministro.pts.length >= 2)
        ? [Number(suministro.pts[0]), Number(suministro.pts[1])]
        : null;

    // --- PASO 2: Obtener pilar (destino) y filtrar clases omitidas (CE / Caja Alumbrado) ---
    const tps = Array.isArray(suministro.tp) ? suministro.tp : [];
    const tpsDirectos = tps.filter(t => t && t.id_to && Number(t.type) === 0);
    const listaTp = tpsDirectos.length ? tpsDirectos : tps.filter(t => t && t.id_to);

    if (!listaTp.length) {
        return {
            estado: "SIN_PILAR",
            id_suministro: suministro.id,
            calle_actual: calleActual,
            altura_actual: alturaActual,
        };
    }

    for (const t of listaTp) {
        const d = descClase(t.class);
        const estadoOmision = detectarOmisionClase(t.class, d);
        if (estadoOmision) {
            return {
                estado: estadoOmision,
                id_suministro: suministro.id,
                id_pilar: t.id_to,
                clase_pilar: `${t.class} - ${d || estadoOmision}`,
                calle_actual: calleActual,
                altura_actual: alturaActual,
            };
        }
    }

    let tpElegido = listaTp.find(t => /pilar/i.test(descClase(t.class))) || listaTp[0];
    const pilar = await getObject(tpElegido.id_to);

    if (!pilar || !pilar.id) {
        return {
            estado: "SIN_PILAR",
            id_suministro: suministro.id,
            id_pilar: tpElegido.id_to,
            calle_actual: calleActual,
            altura_actual: alturaActual,
        };
    }

    const dPilar = descClase(pilar.class);
    const clasePilarTxt = dPilar ? `${pilar.class} - ${dPilar}` : String(pilar.class ?? "");
    const estadoOmisionPilar = detectarOmisionClase(pilar.class, dPilar);

    if (estadoOmisionPilar) {
        return {
            estado: estadoOmisionPilar,
            id_suministro: suministro.id,
            id_pilar: pilar.id,
            clase_pilar: clasePilarTxt,
            calle_actual: calleActual,
            altura_actual: alturaActual,
            pilar_pts: (Array.isArray(pilar.pts) && pilar.pts.length >= 2)
                ? [Number(pilar.pts[0]), Number(pilar.pts[1])]
                : null,
        };
    }

    if (!Array.isArray(pilar.pts) || pilar.pts.length < 2) {
        return {
            estado: "SIN_PILAR",
            id_suministro: suministro.id,
            id_pilar: pilar.id,
            clase_pilar: clasePilarTxt,
            calle_actual: calleActual,
            altura_actual: alturaActual,
        };
    }

    const px = Number(pilar.pts[0]);
    const py = Number(pilar.pts[1]);

    // --- PASO 3: Buscar manzanas (class 1) en el entorno del pilar vía cmd=svg2 ---
    const buscarManzanasEnRadio = async (radio) => {
        const params = new URLSearchParams({
            cmd: "svg2",
            version: fw.version ?? 0,
            profile: fw.current_profile ?? "",
            "show-class.id": "1",
            x1: String(px - radio),
            y1: String(py - radio),
            x2: String(px + radio),
            y2: String(py + radio),
            width: "200",
            height: "200",
        });
        const resp = await fetch(fw.URLBASE + "?" + params.toString(), { credentials: "include" });
        if (!resp.ok) {
            throw new Error(`HTTP ${resp.status} en svg2`);
        }
        const txt = await resp.text();
        if (/<!DOCTYPE|<html/i.test(txt.slice(0, 200))) {
            throw new Error("Sesión vencida al consultar svg2");
        }

        const env = {};
        const sandbox = new Proxy(env, {
            has: () => true,
            get: (t, k) => {
                if (k === Symbol.unscopables) return undefined;
                if (k in t) return t[k];
                return (k in globalThis) ? globalThis[k] : undefined;
            },
            set: (t, k, v) => {
                t[k] = v;
                return true;
            }
        });
        try {
            (new Function("sandbox", "with(sandbox){\\n" + txt + "\\n}"))(sandbox);
        } catch (e) {
            const ids = new Set();
            const re1 = /\\bid\\s*:\\s*(\\d+)[^}]{0,120}\\bclass\\s*:\\s*1\\b/g;
            const re2 = /\\bclass\\s*:\\s*1\\b[^}]{0,120}\\bid\\s*:\\s*(\\d+)/g;
            let m;
            while ((m = re1.exec(txt)) !== null) ids.add(Number(m[1]));
            while ((m = re2.exec(txt)) !== null) ids.add(Number(m[1]));
            return Array.from(ids);
        }

        const dataArr = Array.isArray(env.DATA) ? env.DATA : [];
        const ids = new Set();
        for (const item of dataArr) {
            if (item && Number(item.class) === 1 && item.id != null) {
                ids.add(Number(item.id));
            }
        }
        return Array.from(ids);
    };

    let manzanaIds = await buscarManzanasEnRadio(15);
    if (!manzanaIds.length) {
        manzanaIds = await buscarManzanasEnRadio(40);
    }

    if (!manzanaIds.length) {
        return {
            estado: "SIN_MANZANA",
            id_suministro: suministro.id,
            id_pilar: pilar.id,
            clase_pilar: clasePilarTxt,
            calle_actual: calleActual,
            altura_actual: alturaActual,
            pilar_pts: [px, py],
            sum_pts: sumPts,
        };
    }

    // --- PASO 4: Traer geometría + veredas de cada manzana candidata (con caché) ---
    if (!window.__cacheManzanas) window.__cacheManzanas = {};
    const cacheKeys = Object.keys(window.__cacheManzanas);
    if (cacheKeys.length > 600) {
        window.__cacheManzanas = {};
    }

    const cargarManzana = async (mid) => {
        const key = String(mid);
        if (window.__cacheManzanas[key]) return window.__cacheManzanas[key];

        const raw = await getObject(mid);
        if (!raw || !Array.isArray(raw.pts) || raw.pts.length < 6) return null;

        const verById = {};
        for (const v of (Array.isArray(raw.ver) ? raw.ver : [])) {
            if (v && v.id != null) verById[String(v.id)] = v;
        }

        const veredas = [];
        const tpsManzana = Array.isArray(raw.tp) ? raw.tp : [];
        for (const t of tpsManzana) {
            if (!t || Number(t.class) !== -2 || t.id_to == null) continue;
            const vid = Number(t.id_to);
            let info = verById[String(vid)] || null;
            let verPts = null;

            if (!info || Number(t.nfrom) > Number(t.nto)) {
                try {
                    const vObj = await getObject(vid);
                    if (vObj) {
                        if (!info) {
                            info = {
                                id: vid,
                                nfrom: vObj.nfrom,
                                nto: vObj.nto,
                                street: vObj.street,
                            };
                        }
                        if (Array.isArray(vObj.pts) && vObj.pts.length >= 4) {
                            verPts = vObj.pts;
                        }
                    }
                } catch (e) {}
            }

            const streetId = info && info.street != null ? Number(info.street) : 0;
            veredas.push({
                id: vid,
                vA: Number(t.nfrom),
                vB: Number(t.nto),
                hi: info && info.nfrom != null ? Number(info.nfrom) : null,
                hf: info && info.nto != null ? Number(info.nto) : null,
                street_id: streetId,
                calle: resolverNombreCalle(streetId),
                ver_pts: verPts,
            });
        }

        const procesada = {
            id: Number(raw.id),
            pts: raw.pts,
            veredas: veredas,
        };
        window.__cacheManzanas[key] = procesada;
        return procesada;
    };

    const manzanas = [];
    for (const mid of manzanaIds) {
        const m = await cargarManzana(mid);
        if (m) manzanas.push(m);
    }

    return {
        estado: "DATOS_OK",
        id_suministro: suministro.id,
        id_pilar: pilar.id,
        clase_pilar: clasePilarTxt,
        calle_actual: calleActual,
        altura_actual: alturaActual,
        pilar_pts: [px, py],
        sum_pts: sumPts,
        manzanas: manzanas,
    };
}
"""


def dist_point_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom < 1e-12:
        return math.hypot(px - ax, py - ay), 0.0
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy)), t


def punto_en_poligono(px, py, verts):
    adentro = False
    n = len(verts)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = verts[i]
        xj, yj = verts[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi):
            adentro = not adentro
        j = i
    return adentro


def distancia_a_poligono(px, py, verts):
    n = len(verts)
    edges = []
    min_d = float("inf")
    for k in range(n - 1):
        x1, y1 = verts[k]
        x2, y2 = verts[k + 1]
        d, _ = dist_point_segment(px, py, x1, y1, x2, y2)
        edges.append((d, k))
        if d < min_d:
            min_d = d
    if n >= 3 and math.hypot(verts[0][0] - verts[-1][0], verts[0][1] - verts[-1][1]) > 1e-3:
        d, _ = dist_point_segment(px, py, verts[-1][0], verts[-1][1], verts[0][0], verts[0][1])
        edges.append((d, n - 1))
        if d < min_d:
            min_d = d
    return min_d, edges


def excel_round(val):
    return int(math.floor(val + 0.5)) if val >= 0 else int(math.ceil(val - 0.5))


def ajustar_paridad(res_raw, hi):
    if hi % 2 == 0:
        return excel_round(res_raw / 2.0) * 2
    return excel_round((res_raw - 1.0) / 2.0) * 2 + 1


def puntos_de_vereda(vereda, verts_manzana):
    if vereda.get("ver_pts") and len(vereda["ver_pts"]) >= 4:
        vp = vereda["ver_pts"]
        return [(float(vp[i]), float(vp[i + 1])) for i in range(0, len(vp) - 1, 2)]

    n = len(verts_manzana)
    va, vb = vereda["vA"], vereda["vB"]
    if not (0 <= va < n and 0 <= vb < n):
        return []
    if va == vb:
        return [verts_manzana[va]]
    step = 1 if vb > va else -1
    return [verts_manzana[k] for k in range(va, vb + step, step)]


def calcular_altura(px, py, pts_vereda, hi, hf):
    xa, ya = pts_vereda[0]
    xb, yb = pts_vereda[-1]
    dt = math.hypot(xb - xa, yb - ya)
    dp = math.hypot(px - xa, py - ya)

    min_h, max_h = min(hi, hf), max(hi, hf)
    nota = ""

    res_final = None
    if dt > 1e-6:
        res_raw = hi + (dp / dt) * (hf - hi)
        cand = ajustar_paridad(res_raw, hi)
        if min_h <= cand <= max_h:
            res_final = cand

    if res_final is None:
        total_len = 0.0
        best_d = float("inf")
        best_arc = 0.0
        for i in range(len(pts_vereda) - 1):
            x1, y1 = pts_vereda[i]
            x2, y2 = pts_vereda[i + 1]
            seg_len = math.hypot(x2 - x1, y2 - y1)
            d, t = dist_point_segment(px, py, x1, y1, x2, y2)
            if d < best_d:
                best_d = d
                best_arc = total_len + t * seg_len
            total_len += seg_len
        ratio = (best_arc / total_len) if total_len > 1e-6 else 0.0
        res_raw = hi + ratio * (hf - hi)
        cand = ajustar_paridad(res_raw, hi)
        res_final = max(min_h, min(max_h, cand))
        nota = "INTERPOLACION_ARCO"

    return res_final, nota


def resolver_cliente(datos):
    base = {
        "estado_calculo": datos.get("estado", "ERROR"),
        "calle_actual": datos.get("calle_actual", ""),
        "altura_actual": datos.get("altura_actual", ""),
        "calle_nueva": "",
        "altura_nueva": "",
        "id_calle_nueva": "",
        "rango_vereda": "",
        "dist_vereda_m": "",
        "dist_manzana_m": "",
        "clase_pilar": datos.get("clase_pilar", ""),
        "id_suministro": datos.get("id_suministro", ""),
        "id_pilar": datos.get("id_pilar", ""),
        "id_manzana": "",
        "id_vereda": "",
        "pilar_x": "",
        "pilar_y": "",
        "nota": "",
    }

    pilar_pts = datos.get("pilar_pts")
    if pilar_pts and len(pilar_pts) >= 2:
        px, py = float(pilar_pts[0]), float(pilar_pts[1])
        base["pilar_x"] = f"{px:.6f}"
        base["pilar_y"] = f"{py:.6f}"
    else:
        return base

    if datos.get("estado") != "DATOS_OK":
        return base

    manzanas_raw = datos.get("manzanas") or []
    if not manzanas_raw:
        base["estado_calculo"] = "SIN_MANZANA"
        return base

    sum_pts = datos.get("sum_pts")
    sx, sy = (float(sum_pts[0]), float(sum_pts[1])) if (sum_pts and len(sum_pts) >= 2) else (None, None)

    evaluadas = []
    for m in manzanas_raw:
        raw_pts = m.get("pts") or []
        verts = [(float(raw_pts[i]), float(raw_pts[i + 1])) for i in range(0, len(raw_pts) - 1, 2)]
        if len(verts) < 3:
            continue
        d_pilar, edges = distancia_a_poligono(px, py, verts)
        in_pilar = punto_en_poligono(px, py, verts)
        in_sum = punto_en_poligono(sx, sy, verts) if sx is not None else False
        d_sum = distancia_a_poligono(sx, sy, verts)[0] if sx is not None else d_pilar

        if d_pilar <= 2.5 and in_sum:
            grupo = 0
        elif d_pilar <= 2.5:
            grupo = 1
        elif in_pilar or in_sum:
            grupo = 2
        else:
            grupo = 3

        evaluadas.append({
            "grupo": grupo,
            "d_pilar": d_pilar,
            "d_sum": d_sum,
            "in_pilar": in_pilar,
            "in_sum": in_sum,
            "verts": verts,
            "edges": edges,
            "m": m,
        })

    if not evaluadas:
        base["estado_calculo"] = "SIN_MANZANA"
        return base

    evaluadas.sort(key=lambda e: (e["grupo"], round(e["d_pilar"], 2), e["d_sum"]))
    elegida = evaluadas[0]

    if elegida["d_pilar"] > 15.0 and not elegida["in_pilar"] and not elegida["in_sum"]:
        base["estado_calculo"] = "SIN_MANZANA"
        base["dist_manzana_m"] = f"{elegida['d_pilar']:.2f}"
        return base

    manzana = elegida["m"]
    verts = elegida["verts"]
    edges = elegida["edges"]
    dist_manzana = elegida["d_pilar"]
    base["id_manzana"] = manzana["id"]
    base["dist_manzana_m"] = f"{dist_manzana:.2f}"

    veredas = manzana.get("veredas") or []
    if not veredas:
        base["estado_calculo"] = "SIN_VEREDAS"
        return base

    n_verts = len(verts)
    aristas_cubiertas = set()
    candidatos = []

    for v in veredas:
        pts_v = puntos_de_vereda(v, verts)
        if not pts_v:
            continue

        va, vb = v["vA"], v["vB"]
        if 0 <= va < n_verts and 0 <= vb < n_verts and not v.get("ver_pts"):
            lo, hi_idx = min(va, vb), max(va, vb)
            for k in range(lo, hi_idx):
                aristas_cubiertas.add(k)
        elif len(pts_v) >= 2:
            for k in range(n_verts - 1):
                mx = 0.5 * (verts[k][0] + verts[k + 1][0])
                my = 0.5 * (verts[k][1] + verts[k + 1][1])
                for j in range(len(pts_v) - 1):
                    d_mid, _ = dist_point_segment(mx, my, pts_v[j][0], pts_v[j][1], pts_v[j + 1][0], pts_v[j + 1][1])
                    if d_mid < 0.05:
                        aristas_cubiertas.add(k)
                        break

        if len(pts_v) == 1:
            best_d = math.hypot(px - pts_v[0][0], py - pts_v[0][1])
        else:
            best_d = float("inf")
            for j in range(len(pts_v) - 1):
                d, _ = dist_point_segment(px, py, pts_v[j][0], pts_v[j][1], pts_v[j + 1][0], pts_v[j + 1][1])
                if d < best_d:
                    best_d = d
        candidatos.append((best_d, v, pts_v))

    if not candidatos:
        base["estado_calculo"] = "SIN_VEREDAS"
        return base

    candidatos.sort(key=lambda c: c[0])
    dist_vereda, ganadora, pts_ganadora = candidatos[0]
    base["dist_vereda_m"] = f"{dist_vereda:.2f}"

    aristas_cercanas = [k for d, k in edges if d <= dist_manzana + 0.15]
    alguna_cercana_cubierta = any(k in aristas_cubiertas for k in aristas_cercanas)

    if (not alguna_cercana_cubierta and dist_vereda > 0.5) or (dist_vereda > dist_manzana + 2.0) or (dist_vereda > 10.0):
        base["estado_calculo"] = "VEREDA_FALTANTE"
        return base

    base["id_vereda"] = ganadora["id"]
    base["id_calle_nueva"] = ganadora.get("street_id") or ""
    calle_nueva = (ganadora.get("calle") or "").strip()
    base["calle_nueva"] = calle_nueva

    hi = ganadora.get("hi")
    hf = ganadora.get("hf")
    if hi is not None and hf is not None:
        base["rango_vereda"] = f"del {hi} al {hf}"

    if not calle_nueva:
        base["estado_calculo"] = "VEREDA_SIN_CALLE"
        return base

    if hi is None or hf is None or (hi == 0 and hf == 0):
        base["estado_calculo"] = "VEREDA_SIN_NUMERACION"
        return base

    altura, nota_alt = calcular_altura(px, py, pts_ganadora, int(hi), int(hf))
    base["altura_nueva"] = str(altura)
    base["estado_calculo"] = "OK"

    notas = []
    if len(candidatos) > 1 and (candidatos[1][0] - dist_vereda) < 0.15:
        notas.append("ESQUINA_EMPATE")
    if nota_alt:
        notas.append(nota_alt)
    if (
        base["altura_actual"] == str(altura)
        and calle_nueva.upper() in base["calle_actual"].upper()
    ):
        notas.append("YA_COINCIDE")
    base["nota"] = "|".join(notas)

    return base


def formatear_tiempo(segundos):
    segundos = int(max(0, segundos))
    h, resto = divmod(segundos, 3600)
    m, s = divmod(resto, 60)
    return f"{h}h {m:02d}m {s:02d}s" if h > 0 else f"{m}m {s:02d}s"


def cargar_objetivos_csv(ruta_entrada):
    objetivos = []
    vistos = set()
    with open(ruta_entrada, "r", newline="", encoding="utf-8-sig") as f:
        lector = csv.DictReader(f, delimiter=";")
        for fila in lector:
            cid = (fila.get("id") or "").strip()
            if not cid or cid in vistos:
                continue
            if (fila.get("estado") or "").strip() == "VINCULADO" and (fila.get("coincide_distrito") or "").strip() == "SI":
                vistos.add(cid)
                objetivos.append((cid, (fila.get("distrito") or "").strip()))
    return objetivos


def cargar_progreso(ruta_salida):
    ya_procesados = set()
    if not os.path.exists(ruta_salida):
        return ya_procesados, True

    filas_validas = []
    errores_limpiados = 0
    formato_distinto = False

    with open(ruta_salida, "r", newline="", encoding="utf-8-sig") as f:
        lector = csv.DictReader(f, delimiter=";")
        if lector.fieldnames != COLUMNAS:
            formato_distinto = True
        else:
            for fila in lector:
                if (fila.get("estado_calculo") or "").startswith("ERROR"):
                    errores_limpiados += 1
                else:
                    filas_validas.append(fila)
                    ya_procesados.add(fila["id"])

    if formato_distinto:
        backup = f"resultados_alturas_anterior_{int(time.time())}.csv"
        os.rename(ruta_salida, backup)
        print(f"Formato anterior detectado: se movió a '{backup}' para arrancar limpio.")
        return ya_procesados, True

    if errores_limpiados > 0:
        with open(ruta_salida, "w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.DictWriter(f, fieldnames=COLUMNAS, delimiter=";")
            escritor.writeheader()
            escritor.writerows(filas_validas)
        print(f"Se limpiaron {errores_limpiados} filas con error para reintentarlas.")

    return ya_procesados, False


def main():
    parser = argparse.ArgumentParser(description="Calcula calle y altura correcta desde el pilar en CROMO.")
    parser.add_argument("--ids", help="Lista de IDs separados por coma para probar (ej: 1802421,1178484).")
    parser.add_argument("--limite", type=int, default=0, help="Procesar como máximo N clientes pendientes.")
    args = parser.parse_args()

    if args.ids:
        ruta_salida = ARCHIVO_PRUEBA_IDS
        if os.path.exists(ruta_salida):
            os.remove(ruta_salida)
        pendientes = [(x.strip(), "") for x in args.ids.split(",") if x.strip()]
        escribir_encabezado = True
        print(f"Modo prueba por IDs ({len(pendientes)} clientes) -> guarda en {ruta_salida}")
    else:
        ruta_salida = ARCHIVO_SALIDA
        objetivos = cargar_objetivos_csv(ARCHIVO_ENTRADA)
        ya_procesados, escribir_encabezado = cargar_progreso(ruta_salida)
        pendientes = [(cid, dist) for cid, dist in objetivos if cid not in ya_procesados]
        if args.limite > 0:
            pendientes = pendientes[: args.limite]
        if not pendientes:
            print(f"Todos los {len(objetivos)} clientes elegibles ya están procesados en {ruta_salida}.")
            return
        print(
            f"Elegibles (VINCULADO + distrito SI): {len(objetivos)} | "
            f"Ya procesados: {len(ya_procesados)} | A procesar ahora: {len(pendientes)}"
        )

    with sync_playwright() as p, open(ruta_salida, "a", newline="", encoding="utf-8-sig") as salida:
        navegador = p.chromium.launch(channel="chrome", headless=False)
        pagina = navegador.new_page()
        input("Iniciá sesión en CROMO, dejá el mapa cargado y apretá Enter acá...")

        escritor = csv.DictWriter(salida, fieldnames=COLUMNAS, delimiter=";")
        if escribir_encabezado:
            escritor.writeheader()
            salida.flush()

        conteos = {}
        errores_seguidos = 0
        procesados = 0
        inicio = time.time()

        try:
            for i, (id_cliente, distrito) in enumerate(pendientes, 1):
                datos = None
                ultimo_error = None

                for intento in range(1, REINTENTOS + 1):
                    try:
                        datos = pagina.evaluate(JS_OBTENER_DATOS_CLIENTE, id_cliente)
                        ultimo_error = None
                        break
                    except Exception as e:
                        ultimo_error = str(e).splitlines()[0][:120]
                        if intento < REINTENTOS:
                            time.sleep(1.5)

                if ultimo_error is None:
                    res = resolver_cliente(datos)
                    res["id"] = id_cliente
                    res["distrito"] = distrito
                    errores_seguidos = 0
                else:
                    res = {col: "" for col in COLUMNAS}
                    res["id"] = id_cliente
                    res["distrito"] = distrito
                    res["estado_calculo"] = f"ERROR ({ultimo_error})"
                    errores_seguidos += 1

                escritor.writerow(res)
                salida.flush()
                procesados += 1

                est = res["estado_calculo"]
                clave_est = "ERROR" if est.startswith("ERROR") else est
                conteos[clave_est] = conteos.get(clave_est, 0) + 1

                transcurrido = time.time() - inicio
                vel = procesados / transcurrido if transcurrido > 0 else 0
                eta = (len(pendientes) - i) / vel if vel > 0 else 0
                pct = (i / len(pendientes)) * 100

                if est == "OK":
                    extra = (
                        f" | {res['calle_nueva']} {res['altura_nueva']} "
                        f"({res['rango_vereda']}, dist {res['dist_vereda_m']}m)"
                        + (f" [{res['nota']}]" if res["nota"] else "")
                    )
                elif res["clase_pilar"] and est.startswith("OMITIDO_"):
                    extra = f" | {res['clase_pilar']}"
                elif res["dist_vereda_m"]:
                    extra = f" | dist_vereda={res['dist_vereda_m']}m, dist_manzana={res['dist_manzana_m']}m"
                else:
                    extra = ""

                print(f"[{i}/{len(pendientes)} | {pct:5.1f}% | ETA {formatear_tiempo(eta)}] {id_cliente} -> {est}{extra}")

                if errores_seguidos >= 5:
                    print("\n--- 5 errores seguidos: revisá si se venció la sesión o se cortó la red ---")
                    input("Volvé a loguearte si hace falta y apretá Enter para seguir (o Ctrl+C para pausar)...")
                    errores_seguidos = 0

                if PAUSA_ENTRE_CLIENTES > 0:
                    time.sleep(PAUSA_ENTRE_CLIENTES)

        except KeyboardInterrupt:
            print("\nPausado por el usuario. Todo lo procesado quedó guardado.")
        finally:
            total = time.time() - inicio
            print(f"\nResumen ({procesados} clientes en {formatear_tiempo(total)}):")
            for k, v in sorted(conteos.items(), key=lambda x: -x[1]):
                print(f"  - {k}: {v}")
            navegador.close()


if __name__ == "__main__":
    main()