"""Portal de reportes de mentira para probar la navegación real sin red (datos ficticios).

Imita lo observado en el portal verdadero:
- el menú lateral se oculta solo al terminar de cargar y se reabre con el botón "Menu";
- recuerda el último reporte abierto en localStorage e ignora el clic si es el mismo;
- cada reporte se abre en un iframe con su propio botón "Run report";
- Sucursal, Área y Distrito se recargan en cascada, con la lista vieja a la vista hasta que llega
  la nueva.
"""

from __future__ import annotations

import http.server
import json
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from typing import Any

from epe_tools.instancia import InstanciaUnica
from epe_tools.navegador import abrir_sesion_chrome
from epe_tools.reportes import COLUMNAS_REQUERIDAS, OpcionesReportes, VisorReportes

PORTAL = """<html><body style="margin:0">
<button aria-label="Menu" onclick="alternar()">menu</button>
<div id="cajon" style="position:fixed;top:40px;left:0;width:300px;transition:left .15s">
 <div onclick="alternarModelo()"><span>Modelo</span></div>
 <div id="modelo" style="display:none">
  <a onclick="abrir('previo')"><div>Comparación de GIS vs BDT</div></a>
  <a onclick="abrir('casos')"><div>Casos Calles</div></a>
 </div>
</div>
<div id="visor" style="margin-left:300px"></div>
<script>
const CFG = __CFG__, cajon = document.getElementById('cajon'), modelo = document.getElementById('modelo');
window.contar = q => fetch('/clic?' + q);
let ignorar = CFG.ignorar_casos;
function alternar() { cajon.style.left = cajon.style.left === '0px' ? '-300px' : '0px'; }
function alternarModelo() { modelo.style.display = modelo.style.display === 'none' ? 'block' : 'none'; }
function abrir(cual) {
  contar(cual);
  if (cual === 'casos' && ignorar > 0) { ignorar--; return; }
  if (localStorage.getItem('ultimo') === cual) return;
  localStorage.setItem('ultimo', cual);
  document.getElementById('visor').innerHTML = '<iframe width="900" height="600" src="/' + cual + '"></iframe>';
}
if (CFG.ultimo !== null) localStorage.setItem('ultimo', CFG.ultimo);
setTimeout(() => { cajon.style.left = '-300px'; }, 200);
</script></body></html>"""

PREVIO = """<html><body><h1>Casos Calles</h1>
<input type="image" name="parameter" title="Run report" alt="Run report" style="width:20px;height:20px"
 onclick="parent.contar('run_previo')">
<div id="parameterDialog" class="dialogBorder" style="display:__DIALOGO__">Parámetro
<input type="button" value="OK" onclick="parent.contar('ok_previo')">
<input type="button" value="Cancel"
 onclick="parent.contar('cancelar_previo');document.getElementById('parameterDialog').style.display='none'">
</div></body></html>"""

CASOS = """<html><body>
<input type="image" name="parameter" title="Run report" alt="Run report" style="width:20px;height:20px"
 onclick="parent.contar('run_casos');q('parameterDialog').style.display='block'">
<input type="image" name="export" title="Export data" alt="e" style="width:20px;height:20px" onclick="exportar()">
<div id="Document"></div><div id="progressBar" style="display:none">cargando</div>
<div id="parameterDialog" class="dialogBorder" style="display:none">
<select id="Parameter_SucursalAreaDistrito_Sucursal_selection"></select>
<select id="Parameter_SucursalAreaDistrito_Area_selection"></select>
<select id="Parameter_SucursalAreaDistrito_Distrito_selection"></select>
<select id="Casos_selection"><option value="3">-- Caso 2.5 --</option><option value="9"> -- Todos -- </option></select>
<input type="button" value="OK" onclick="aceptar()"><input type="button" value="Cancel"></div>
<div id="simpleExportDataDialog" class="dialogBorder" style="display:none">
<select id="conjuntos"></select><select id="disponibles" multiple></select>
<input type="image" name="Addall" alt="todas" style="width:20px;height:20px" onclick="todas()">
<select id="elegidas" multiple></select>
<select id="formato"><option value="xls">XLS(*.xls)</option><option value="csv">CSV(*.csv)</option></select>
<input type="radio" name="enc" value="ISO" checked><input type="radio" name="enc" id="utf" value="UTF-8">
<select id="separador"><option value="pyc">Punto y coma (;)</option><option value="coma">Coma (,)</option></select>
<input type="button" value="OK" onclick="bajar()"></div>
<script>
const CFG = __CFG__, q = i => document.getElementById(i), P = 'Parameter_SucursalAreaDistrito_';
const S = q(P + 'Sucursal_selection'), A = q(P + 'Area_selection'), D = q(P + 'Distrito_selection');
const llenar = (s, l) => { s.length = 0; l.forEach((t, i) => s.add(new Option(t, i))); };
// Como el portal real: la lista nueva reemplaza a la vieja de una sola vez y con demora
const cascada = (s, l, total) => { s.length = 0; ['', total, ...l].forEach(t => s.add(new Option(t, t && 'id ' + t))); };
const areas = () => CFG.areas[texto(S)] || { 'Area Demo': ['Distrito Demo'] };
const texto = s => s.options[s.selectedIndex].text.trim();
llenar(S, ['', ...CFG.sucursales]); llenar(A, ['TODAS']); llenar(D, ['TODOS']);
S.onchange = () => setTimeout(() => { cascada(A, Object.keys(areas()), 'TODAS'); D.length = 0; }, 300);
A.onchange = () => {
  const area = texto(A);
  if (area === CFG.area_muda) return;
  setTimeout(() => cascada(D, areas()[area] || [], 'TODOS'), 300);
};
if (CFG.dialogo_casos) setTimeout(() => { q('parameterDialog').style.display = 'block'; }, 100);
let filtros = '';
function aceptar() {
  filtros = [S, A, D, q('Casos_selection')].map(texto).join('|');
  q('parameterDialog').style.display = 'none'; q('progressBar').style.display = 'block';
  setTimeout(() => { q('progressBar').style.display = 'none'; q('Document').innerHTML = '<p>reporte</p>'; }, 300);
}
function exportar() {
  q('simpleExportDataDialog').style.display = 'block'; llenar(q('conjuntos'), ['ELEMENTO']);
  llenar(q('elegidas'), []); llenar(q('disponibles'), CFG.columnas);
}
function todas() { while (q('disponibles').length) q('elegidas').add(q('disponibles').options[0]); }
function bajar() {
  const d = { filtros, formato: q('formato').value, separador: q('separador').value, utf: q('utf').checked };
  location.href = '/exportar?' + new URLSearchParams(d);
}
</script></body></html>"""


class PortalFalso:
    """Servidor local que sirve el portal y registra qué se tocó."""

    def __init__(self) -> None:
        self.reiniciar()
        portal = self

        class Manejador(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                pass

            def do_GET(self) -> None:
                ruta, _, consulta = self.path.partition("?")
                self.send_response(200)
                if ruta == "/clic":
                    portal.clics.append(consulta)
                    cuerpo = b""
                elif ruta == "/exportar":
                    pedido = dict(urllib.parse.parse_qsl(consulta))
                    portal.exportaciones.append(pedido)
                    sucursal = pedido["filtros"].split("|")[0]
                    fila = f'100001,"Caso 1: demo",{sucursal},Area Demo,Distrito Demo,1,Calle Demo,1,"x, y"'
                    cuerpo = "\r\n".join([",".join(COLUMNAS_REQUERIDAS), fila]).encode("utf-8-sig")
                    self.send_header("Content-Disposition", 'attachment; filename="demo.csv"')
                else:
                    cuerpo = portal.html(ruta).encode()
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

        self._servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        threading.Thread(target=self._servidor.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._servidor.server_port}/#/inicio"

    def reiniciar(self, **cfg: Any) -> None:
        """Vuelve al estado inicial; `ultimo` es el reporte que el portal cree tener abierto."""
        self.clics: list[str] = []
        self.exportaciones: list[dict[str, str]] = []
        self.cfg = {
            "ultimo": "casos",
            "ignorar_casos": 0,
            "dialogo_previo": False,
            "dialogo_casos": True,
            "sucursales": ["Sucursal Tecnica Centro", "Sucursal Tecnica Norte"],
            "areas": {},  # sucursal -> área -> distritos; sin entrada, uno de ejemplo
            "area_muda": None,  # área cuya lista de distritos nunca llega
            "cargas_mudas": 99,  # en cuántas aperturas del reporte pasa eso
            "columnas": [*COLUMNAS_REQUERIDAS, "EXTRA"],
            **cfg,
        }

    def html(self, ruta: str) -> str:
        if ruta == "/previo":
            return PREVIO.replace("__DIALOGO__", "block" if self.cfg["dialogo_previo"] else "none")
        if ruta == "/casos":
            self.cfg["cargas_mudas"] -= 1
            if self.cfg["cargas_mudas"] < 0:
                self.cfg["area_muda"] = None
        plantilla = {"/": PORTAL, "/casos": CASOS}.get(ruta, "")
        return plantilla.replace("__CFG__", json.dumps(self.cfg))

    def cerrar(self) -> None:
        self._servidor.shutdown()
        self._servidor.server_close()


class CasoConPortal(unittest.TestCase):
    """Base de los tests que navegan el portal falso.

    Usa Chrome sin ventana y con un perfil temporal: no toca el perfil ni la sesión reales. Se
    saltea si no hay Chrome o si hay una revisión, una descarga o la app abiertas en esta PC.
    """

    clase_visor: type[VisorReportes] = VisorReportes

    @classmethod
    def setUpClass(cls) -> None:
        instancia = InstanciaUnica()
        if not instancia.adquirir():
            raise unittest.SkipTest("Hay una revisión, una descarga o la app abiertas en esta PC.")
        instancia.liberar()  # solo se consulta: el perfil de los tests es otro
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(carpeta.cleanup)
        cls.carpeta = Path(carpeta.name)
        sesion = abrir_sesion_chrome(ruta_perfil=cls.carpeta / "perfil", headless=True)
        try:
            cls.contexto, cls.pagina = sesion.__enter__()
        except Exception as exc:
            raise unittest.SkipTest(f"No se pudo abrir Chrome ({type(exc).__name__}).") from None
        cls.addClassCleanup(sesion.__exit__, None, None, None)
        cls.portal = PortalFalso()
        cls.addClassCleanup(cls.portal.cerrar)

    def _visor(self, **cfg) -> VisorReportes:
        self.portal.reiniciar(**cfg)
        self.avisos: list[str] = []
        return self.clase_visor(
            self.contexto,
            self.pagina,
            {"url": self.portal.url},
            OpcionesReportes(
                dir_reportes=self.carpeta / "reportes",
                timeout_paso_s=10,
                timeout_reporte_s=15,
                timeout_menu_s=1.5,
                timeout_previo_s=1.0,
            ),
            input_fn=lambda _: self.fail("No debía pedir login"),
            notificar_fn=self.avisos.append,
        )
