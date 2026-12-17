import csv
from playwright.sync_api import sync_playwright

# --- FUNCIONES JS (adaptadas de tus 3 favoritos) ---

JS_PASO_1_BUSCAR = """
async (idCliente) => {
    const sleep = ms => new Promise(r => setTimeout(r, ms));

    function buscarElemento(selector) {
        let el = document.querySelector(selector);
        if (el) return el;
        for (const frame of document.querySelectorAll('iframe')) {
            try {
                el = frame.contentDocument.querySelector(selector);
                if (el) return el;
            } catch (e) {}
        }
        return null;
    }

    function hacerClic(el) {
        ['mousedown', 'mouseup', 'click'].forEach(tipo => {
            el.dispatchEvent(new MouseEvent(tipo, { bubbles: true, cancelable: true, view: window }));
        });
    }

    // 1. Abrir menú Clientes
    const menuClientes = buscarElemento('#clientes_window_toggle_header a') || buscarElemento('#clientes_window_toggle_header');
    if (!menuClientes) throw new Error("No se encontró el menú Clientes");
    hacerClic(menuClientes);
    await sleep(500);

    // 2. Abrir búsqueda avanzada (lupa)
    const btnBuscarSup = buscarElemento('#tb_grid_clientes_toolbar_item_w2ui-search-advanced table') || buscarElemento('#tb_grid_clientes_toolbar_item_w2ui-search-advanced');
    if (!btnBuscarSup) throw new Error("No se encontró la lupa de búsqueda");
    hacerClic(btnBuscarSup);
    await sleep(500);

    // 3. Escribir ID y apretar botón azul
    const campoID = buscarElemento('#grid_grid_clientes_field_0');
    if (!campoID) throw new Error("No se encontró el campo de ID");
    campoID.value = idCliente;
    campoID.dispatchEvent(new Event('input', { bubbles: true }));
    campoID.dispatchEvent(new Event('change', { bubbles: true }));
    await sleep(200);

    const botonAzul = buscarElemento('button.w2ui-btn-blue');
    if (!botonAzul) throw new Error("No se encontró el botón azul Buscar");
    hacerClic(botonAzul);
    await sleep(1200);

    // 4. Leer columna 4 (Sí / No)
    const celda = buscarElemento('#grid_grid_clientes_data_0_4') || buscarElemento('td[id^="grid_grid_clientes_data_0_"][col="4"]');
    if (!celda) throw new Error("No se encontró la celda de resultado");
    return (celda.textContent || celda.innerText || "").trim();
}
"""

JS_PASO_2_ABRIR_Y_RESET = """
async () => {
    const sleep = ms => new Promise(r => setTimeout(r, ms));

    function buscarElemento(selector) {
        let el = document.querySelector(selector);
        if (el) return el;
        for (const frame of document.querySelectorAll('iframe')) {
            try {
                el = frame.contentDocument.querySelector(selector);
                if (el) return el;
            } catch (e) {}
        }
        return null;
    }

    function hacerClic(el) {
        ['mousedown', 'mouseup', 'click'].forEach(tipo => {
            el.dispatchEvent(new MouseEvent(tipo, { bubbles: true, cancelable: true, view: window }));
        });
    }

    function hacerDobleClic(el) {
        ['mousedown', 'mouseup', 'click', 'mousedown', 'mouseup', 'click', 'dblclick'].forEach(tipo => {
            el.dispatchEvent(new MouseEvent(tipo, { bubbles: true, cancelable: true, view: window }));
        });
    }

    // 1. Doble clic en la primera fila
    const fila = buscarElemento('#grid_grid_clientes_rec_1') || buscarElemento('tr[id^="grid_grid_clientes_rec_"][line="1"]');
    if (!fila) throw new Error("No se encontró la fila del cliente");
    hacerDobleClic(fila);
    await sleep(300);

    // 2. Esperar que desaparezca el cartel "Ocupado..." (#estado-cliente)
    let esperado = 0;
    const maxEspera = 15000;
    while (esperado < maxEspera) {
        let ocupado = false;
        const divEstado = document.getElementById('estado-cliente');
        if (divEstado && divEstado.style.display !== 'none') {
            ocupado = true;
        } else {
            for (const frame of document.querySelectorAll('iframe')) {
                try {
                    const fEstado = frame.contentDocument.getElementById('estado-cliente');
                    if (fEstado && fEstado.style.display !== 'none') {
                        ocupado = true;
                        break;
                    }
                } catch (e) {}
            }
        }
        if (!ocupado) break;
        await sleep(200);
        esperado += 200;
    }
    await sleep(500);

    // 3. Clic en Reset
    const btnReset = buscarElemento('#btn-reset');
    if (!btnReset) throw new Error("No se encontró el botón Reset");
    hacerClic(btnReset);
    await sleep(500);
}
"""

JS_PASO_3_MAPA_Y_AREA = """
async () => {
    const sleep = ms => new Promise(r => setTimeout(r, ms));

    const iframe = document.querySelector('iframe[name="mapa_iframe"]') || document.querySelector('iframe');
    if (!iframe) throw new Error("No se encontró el iframe del mapa");

    const fWin = iframe.contentWindow;
    const fDoc = iframe.contentDocument || fWin.document;
    const btnAlejar = fDoc.querySelector('a[onclick*="on_zoom(-1)"]');

    function obtenerEscala() {
        let texto = document.body.innerText;
        try { texto += " " + fDoc.body.innerText; } catch (e) {}
        const match = texto.match(/Escala:\\s*(\\d+)/i);
        return match ? parseInt(match[1], 10) : 0;
    }

    // 1. Alejar zoom hasta escala 34000
    const escalaObjetivo = 34000;
    let intentos = 0;
    let escalaActual = obtenerEscala();
    while (escalaActual > 0 && escalaActual < escalaObjetivo && intentos < 35) {
        if (btnAlejar) {
            btnAlejar.click();
        } else {
            fWin.on_zoom(-1);
        }
        await sleep(300);
        escalaActual = obtenerEscala();
        intentos++;
    }
    await sleep(500);

    // 2. Clic en el centro del mapa
    const centroX = fWin.innerWidth / 2;
    const centroY = fWin.innerHeight / 2;
    const destino = fDoc.elementFromPoint(centroX, centroY);
    if (!destino) throw new Error("No hay polígono interactivo en el centro del mapa");

    ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(tipo => {
        try {
            const ev = (tipo.startsWith('pointer') && fWin.PointerEvent)
                ? new fWin.PointerEvent(tipo, { bubbles: true, cancelable: true, view: fWin, clientX: centroX, clientY: centroY })
                : new fWin.MouseEvent(tipo, { bubbles: true, cancelable: true, view: fWin, clientX: centroX, clientY: centroY });
            destino.dispatchEvent(ev);
        } catch (e) {}
    });

    // 3. Esperar que termine de procesar ("Ocupado")
    await sleep(400);
    let esperado = 0;
    const estadoDiv = fDoc.getElementById('estado');
    if (estadoDiv) {
        while (estadoDiv.style.display !== 'none' && estadoDiv.innerText.includes('Ocupado') && esperado < 15000) {
            await sleep(300);
            esperado += 300;
        }
    }

    // 4. Abrir barra inferior (Área activa)
    await sleep(500);
    const btnAreaActiva = document.getElementById('cambiar_area_action');
    if (!btnAreaActiva) throw new Error("No se encontró el botón cambiar_area_action");
    btnAreaActiva.click();
    await sleep(1000);

    // 5. Leer texto del área y cerrar ventana
    const spanSeleccion = document.querySelector('#areas_show_selected span');
    const textoArea = spanSeleccion ? (spanSeleccion.innerText || spanSeleccion.textContent || "").trim() : "NO ENCONTRADO";

    const btnCerrar = document.getElementById('aviso_cerrar') || document.querySelector('.w3-closebtn');
    if (btnCerrar) {
        try { btnCerrar.click(); } catch (e) {}
        ['mousedown', 'mouseup', 'click'].forEach(tipo => {
            try { btnCerrar.dispatchEvent(new MouseEvent(tipo, { bubbles: true, cancelable: true, view: window })); } catch (e) {}
        });
    }
    await sleep(300);
    const modal = document.getElementById('areas_window');
    if (modal && modal.style.display !== 'none') {
        modal.style.display = 'none';
    }

    return textoArea;
}
"""

# --- EJECUCIÓN PRINCIPAL ---

with open("clientes.txt", encoding="utf-8-sig") as f:
    ids = [linea.strip() for linea in f if linea.strip()]

with sync_playwright() as p, open("resultados_mapa.csv", "w", newline="", encoding="utf-8-sig") as salida:
    navegador = p.chromium.launch(channel="chrome", headless=False)
    pagina = navegador.new_page()
    input("Iniciá sesión, dejá la página del mapa lista y apretá Enter acá...")

    escritor = csv.writer(salida)
    escritor.writerow(["id", "estado", "area"])
    errores_seguidos = 0

    for id_cliente in ids:
        try:
            resultado_tabla = pagina.evaluate(JS_PASO_1_BUSCAR, id_cliente)
            normalizado = resultado_tabla.lower().replace("í", "i")

            if "no" in normalizado:
                estado = "DESVINCULADO"
                area = ""
            elif "si" in normalizado:
                estado = "VINCULADO"
                pagina.evaluate(JS_PASO_2_ABRIR_Y_RESET)
                area = pagina.evaluate(JS_PASO_3_MAPA_Y_AREA)
            else:
                estado = f"REVISAR ({resultado_tabla})"
                area = ""

            errores_seguidos = 0

        except Exception as e:
            estado = f"ERROR ({e})"
            area = ""
            errores_seguidos += 1

        escritor.writerow([id_cliente, estado, area])
        salida.flush()
        print(f"{id_cliente} -> {estado} | {area}")

        if errores_seguidos == 5:
            print("5 errores seguidos: freno para que revises la página.")
            break

    navegador.close()