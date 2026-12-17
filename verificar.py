import csv, re, time
from playwright.sync_api import sync_playwright

with open("clientes.txt", encoding="utf-8-sig") as f:
    ids = [linea.strip() for linea in f if linea.strip()]

with sync_playwright() as p, open("resultados.csv", "w", newline="", encoding="utf-8-sig") as salida:
    navegador = p.chromium.launch(channel="chrome", headless=False)
    pagina = navegador.new_page()
    input("Iniciá sesión, andá al buscador de clientes y apretá Enter acá...")

    escritor = csv.writer(salida)
    escritor.writerow(["id", "estado"])
    errores_seguidos = 0

    inicio = time.time()
    for numero, id_cliente in enumerate(ids, start=1):
        try:
            pagina.fill('input[formcontrolname="fsClientId"]', id_cliente)
            pagina.click("#btnBuscar")

            # Espera la fila que tenga ESTE id, para no leer el cliente anterior
            celda = pagina.locator("td", has_text=re.compile(rf"^\s*{re.escape(id_cliente)}\s*$"))
            filas = pagina.locator("tr").filter(has=celda)
            filas.locator("i.vinculadoFont").first.wait_for(timeout=10000)
            pagina.wait_for_timeout(500)

            iconos = filas.locator("i.vinculadoFont")
            estados = {iconos.nth(i).get_attribute("mattooltip") for i in range(iconos.count())}

            if estados == {"Cliente Desvinculado"}:
                estado = "DESVINCULADO"
            elif estados == {"Cliente Vinculado"}:
                estado = "VINCULADO"
            else:
                estado = "REVISAR (estados mezclados)"
            errores_seguidos = 0
        except Exception:
            estado = "REVISAR (no se pudo leer)"
            errores_seguidos += 1

        escritor.writerow([id_cliente, estado])
        salida.flush()
        transcurrido = time.time() - inicio
        promedio = transcurrido / numero
        falta = promedio * (len(ids) - numero)
        print(f"[{numero}/{len(ids)}] {numero / len(ids):.0%}  {id_cliente}: {estado}  |  "
              f"van {time.strftime('%H:%M:%S', time.gmtime(transcurrido))}, "
              f"faltan aprox. {time.strftime('%H:%M:%S', time.gmtime(falta))}")

        if errores_seguidos == 5:
            print("5 errores seguidos: freno para que revisen la página.")
            break

    navegador.close()
