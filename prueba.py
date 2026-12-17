from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    navegador = p.chromium.launch(channel="chrome", headless=False)
    pagina = navegador.new_page()
    input("En la ventana nueva, entrá a la intranet y después apretá Enter acá...")
    print("Página:", pagina.title())
    print("Dirección:", pagina.url)
    navegador.close()
