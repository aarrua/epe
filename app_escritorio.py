"""App de escritorio (tkinter): descarga de reportes, revisión y estado compartido entre PCs.

Solo interfaz: la lógica vive en epe_tools. Las tareas corren en un hilo trabajador y se
comunican por una cola que esta ventana lee con after().
"""

from __future__ import annotations

import queue
import re
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
from typing import Any, Callable

from epe_tools.config import (
    ConfigError,
    asegurar_url_servicio,
    cargar_config,
    guardar_accesos,
    guardar_config,
)
from epe_tools.coordinacion import (
    EN_CURSO,
    LIBRE,
    REVISADO,
    Coordinador,
    EstadoCaso,
    InstanciaUnica,
    validar_alias,
)
from epe_tools.estado_cliente import formatear_tiempo
from epe_tools.reportes import (
    CASO_TODOS,
    CASOS_CANONICOS,
    DESCARGANDO,
    EN_ESPERA,
    FALLIDA,
    DescargaCancelada,
    NavegadorCerrado,
    ResultadoSucursal,
    descargar_reportes,
    importar_reporte,
    leer_reporte,
    sanear_mensaje,
    semana_iso,
    sucursal_del_reporte,
)
from epe_tools.revision import FALLO, MENSAJE_CANCELADO, ResumenRevision, revisar
from epe_tools.tablero import LectorTablero, Tablero
from epe_tools.tareas import Aviso, ContextoTarea, Fin, Pregunta, Progreso, TareaCancelada, Trabajador

TITULO = "EPE - Revisión de casos"
REFRESCO_MS = 15_000
SONDEO_MS = 100
COLORES = {LIBRE: "#ffffff", EN_CURSO: "#ffe2a6", REVISADO: "#d3ecd5", "vacia": "#f0f0f0"}
MARCAS_DESCARGA = {EN_ESPERA: ("en espera", "#555555"), DESCARGANDO: ("⬇ descargando", "#1f5fa8"), FALLIDA: ("✗ falló", "#a32020")}
ACCESOS = (("Abrir Normalizer", "normalizer"), ("Abrir CROMO", "cromo"), ("Abrir Reportes", "reportes"))


def _corto(alias: str) -> str:
    """Recorta alias largos para que entren en la celda; el detalle muestra el completo."""
    return alias if len(alias) <= 11 else f"{alias[:10]}…"


def texto_celda(estado: EstadoCaso | None, clientes: int | None) -> tuple[str, str]:
    """Texto y color de una celda. 'clientes' es None si no está el reporte de esta semana."""
    if estado is not None and estado.estado == EN_CURSO:
        return f"● {_corto(estado.pc)}", COLORES[EN_CURSO]
    if estado is not None and estado.estado == REVISADO:
        return f"✓ {_corto(estado.pc)}", COLORES[REVISADO]
    if not clientes:
        return ("" if clientes is None else "–"), COLORES["vacia"]
    return str(clientes), COLORES[LIBRE]


def describir_estado(estado: EstadoCaso) -> str:
    """Detalle de una celda para mostrar al seleccionarla."""
    if estado.estado == EN_CURSO:
        return f"en curso en '{estado.pc}' desde {estado.fecha_legible()}"
    if estado.estado == REVISADO:
        return f"revisado por '{estado.pc}' el {estado.fecha_legible()}"
    return "libre"


class DialogoAccesos(simpledialog.Dialog):
    """Direcciones, usuarios y claves. Todo queda solo en config.local.json de esta PC."""

    CON_CLAVE = (("normalizer", "Normalizer"), ("sitegis", "SiteGIS"))
    SOLO_URL = (("cromo", "CROMO"), ("reportes", "Portal de reportes"))

    def __init__(self, raiz: tk.Tk, config: dict[str, Any], guardar_fn: Callable[..., Any]) -> None:
        self._config = config
        self._guardar_fn = guardar_fn
        self.campos: dict[tuple[str, str], ttk.Entry] = {}
        super().__init__(raiz, "Accesos a los sistemas")

    def body(self, marco: tk.Frame) -> tk.Widget:
        for servicio, nombre in self.CON_CLAVE:
            grupo = ttk.LabelFrame(marco, text=nombre, padding=8)
            grupo.pack(fill="x", padx=6, pady=4)
            guardada = bool(self._config[servicio]["clave"])
            etiqueta_clave = "Clave (guardada; vacío la mantiene)" if guardada else "Clave"
            for fila, (campo, texto) in enumerate((("url", "URL"), ("usuario", "Usuario"), ("clave", etiqueta_clave))):
                self._campo(grupo, fila, servicio, campo, texto)
        grupo = ttk.LabelFrame(marco, text="Solo dirección", padding=8)
        grupo.pack(fill="x", padx=6, pady=4)
        for fila, (servicio, nombre) in enumerate(self.SOLO_URL):
            self._campo(grupo, fila, servicio, "url", nombre)
        ttk.Label(
            marco, foreground="#555555", wraplength=520,
            text="Se guardan solo en esta PC, en tu carpeta de usuario. Si no cargás usuario y clave, "
            "vas a iniciar sesión a mano en Chrome cuando haga falta.",
        ).pack(anchor="w", padx=6, pady=(4, 0))
        return self.campos["normalizer", "url"]

    def _campo(self, grupo: ttk.LabelFrame, fila: int, servicio: str, campo: str, texto: str) -> None:
        ttk.Label(grupo, text=texto, width=34).grid(row=fila, column=0, sticky="w")
        entrada = ttk.Entry(grupo, width=48, show="•" if campo == "clave" else "")
        entrada.grid(row=fila, column=1, pady=1)
        # La clave guardada nunca se vuelve a mostrar, ni siquiera oculta
        if campo != "clave":
            entrada.insert(0, self._config[servicio][campo])
        self.campos[servicio, campo] = entrada

    def buttonbox(self) -> None:
        botones = ttk.Frame(self, padding=(0, 4, 0, 8))
        botones.pack()
        ttk.Button(botones, text="Guardar", command=self.ok, default="active").pack(side="left", padx=4)
        ttk.Button(botones, text="Cancelar", command=self.cancel).pack(side="left", padx=4)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def validate(self) -> bool:
        """Guarda al aceptar; si algo no es válido deja la ventana abierta para corregir."""

        def valor(servicio: str, campo: str) -> str:
            return self.campos[servicio, campo].get()

        try:
            self.result = self._guardar_fn(
                {s: (valor(s, "url"), valor(s, "usuario"), valor(s, "clave")) for s, _ in self.CON_CLAVE},
                {s: valor(s, "url") for s, _ in self.SOLO_URL},
            )
            return True
        except (ConfigError, OSError) as exc:
            messagebox.showerror("No se pudo guardar", sanear_mensaje(exc), parent=self)
            return False


class App:
    """Ventana principal."""

    def __init__(
        self,
        raiz: tk.Tk,
        *,
        ruta_config: str | None = None,
        descargar_fn: Callable[..., Any] = descargar_reportes,
        revisar_fn: Callable[..., ResumenRevision] = revisar,
    ) -> None:
        self.raiz = raiz
        self.ruta_config = ruta_config
        self.descargar_fn = descargar_fn
        self.revisar_fn = revisar_fn
        self.config = cargar_config(ruta_config)
        self.trabajador = Trabajador()
        self.lector = LectorTablero()
        self.tablero = Tablero(semana_iso())
        self._tableros: queue.Queue[Tablero] = queue.Queue()
        self._refrescando = False
        self._al_terminar: Callable[[Any], None] | None = None
        self._cerrando = False
        self._temporizadores: dict[str, str] = {}
        self._celdas: dict[tuple[str, str], tk.Label] = {}
        self._filas: list[str] = []
        self._marcas: dict[str, tk.Label] = {}
        self._descargas: dict[str, str] = {}  # avance de cada sucursal en la última descarga

        raiz.title(TITULO)
        raiz.minsize(980, 640)
        raiz.protocol("WM_DELETE_WINDOW", self.cerrar)
        raiz.report_callback_exception = self._error_inesperado
        self._armar()
        self._actualizar_controles()
        self._sondear()
        self._refrescar_periodicamente()

    # --- Armado de la ventana ---

    def _armar(self) -> None:
        cuerpo = ttk.Frame(self.raiz, padding=10)
        cuerpo.pack(fill="both", expand=True)
        cuerpo.columnconfigure(0, weight=1)
        cuerpo.rowconfigure(5, weight=1)

        encabezado = ttk.Frame(cuerpo)
        encabezado.grid(row=0, sticky="ew")
        self.var_encabezado = tk.StringVar()
        ttk.Label(encabezado, textvariable=self.var_encabezado, font=("Segoe UI", 11, "bold")).pack(side="left")
        self.botones_acceso: dict[str, ttk.Button] = {}
        for texto, servicio in reversed(ACCESOS):
            boton = ttk.Button(encabezado, text=texto, command=lambda s=servicio: self._abrir(s))
            boton.pack(side="right", padx=(6, 0))
            self.botones_acceso[servicio] = boton
        self.boton_configurar = ttk.Menubutton(encabezado, text="Configurar")
        menu = tk.Menu(self.boton_configurar, tearoff=False)
        menu.add_command(label="Alias de esta PC...", command=self.pedir_alias)
        menu.add_command(label="Carpeta compartida...", command=self.elegir_carpeta)
        menu.add_command(label="Accesos y claves...", command=self.configurar_accesos)
        self.boton_configurar.configure(menu=menu)
        self.boton_configurar.pack(side="right", padx=(6, 12))

        self.var_coordinacion = tk.StringVar(value="Leyendo el estado compartido...")
        ttk.Label(cuerpo, textvariable=self.var_coordinacion).grid(row=1, sticky="w", pady=(2, 6))

        bloques = ttk.Frame(cuerpo)
        bloques.grid(row=2, sticky="ew")
        bloques.columnconfigure((0, 1), weight=1)

        reportes = ttk.LabelFrame(bloques, text="Reportes de la semana", padding=8)
        reportes.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.boton_faltantes = ttk.Button(reportes, command=self.descargar_faltantes)
        self.boton_faltantes.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        self.var_descarga = tk.StringVar()
        self.combo_descarga = ttk.Combobox(reportes, textvariable=self.var_descarga, width=30)
        self.combo_descarga.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.boton_descargar_una = ttk.Button(reportes, text="Descargar sucursal", command=self.descargar_una)
        self.boton_descargar_una.grid(row=1, column=2, sticky="ew", padx=(6, 0))
        self.boton_descargar_todas = ttk.Button(reportes, text="Descargar todas", command=self.descargar_todas)
        self.boton_descargar_todas.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        self.boton_importar = ttk.Button(
            reportes, text="Importar CSV descargado a mano...", command=self.importar
        )
        self.boton_importar.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(6, 0), pady=(6, 0))
        reportes.columnconfigure((0, 1), weight=1)

        revision = ttk.LabelFrame(bloques, text="Revisión", padding=8)
        revision.grid(row=0, column=1, sticky="nsew")
        self.var_sucursal = tk.StringVar()
        self.var_caso = tk.StringVar(value=CASO_TODOS)
        ttk.Label(revision, text="Sucursal").grid(row=0, column=0, sticky="w")
        self.combo_sucursal = ttk.Combobox(revision, textvariable=self.var_sucursal, state="readonly", width=28)
        self.combo_sucursal.grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Label(revision, text="Caso").grid(row=0, column=2)
        self.combo_caso = ttk.Combobox(
            revision, textvariable=self.var_caso, state="readonly", width=7, values=(CASO_TODOS, *CASOS_CANONICOS)
        )
        self.combo_caso.grid(row=0, column=3, padx=6)
        self.boton_revisar = ttk.Button(revision, text="Revisar", command=self.revisar)
        self.boton_revisar.grid(row=0, column=4)
        revision.columnconfigure(1, weight=1)
        proximos = ttk.Frame(revision)
        proximos.grid(row=1, column=0, columnspan=5, sticky="w", pady=(6, 0))
        for texto in ("Calcular alturas (próximamente)", "Normalizar (próximamente)"):
            ttk.Button(proximos, text=texto, state="disabled").pack(side="left", padx=(0, 6))

        self.marco_grilla = tk.Frame(cuerpo, background="#c8c8c8")
        self.marco_grilla.grid(row=3, sticky="ew", pady=(10, 2))
        ttk.Label(
            cuerpo,
            text="Número: clientes sin revisar   ·   ● en curso   ·   ✓ revisado   ·   – sin clientes   ·   "
            "vacío: falta el reporte.  Hacé clic en una celda para elegirla.",
            foreground="#555555",
        ).grid(row=4, sticky="w")

        inferior = ttk.Frame(cuerpo)
        inferior.grid(row=5, sticky="nsew", pady=(8, 0))
        inferior.columnconfigure(1, weight=1)
        inferior.rowconfigure(1, weight=1)
        self.barra = ttk.Progressbar(inferior)
        self.barra.grid(row=0, column=0, columnspan=2, sticky="ew")
        estado = ttk.Frame(inferior)
        estado.grid(row=0, column=2, sticky="e", padx=(8, 0))
        self.boton_cancelar = ttk.Button(estado, text="Cancelar", command=self.cancelar)
        self.boton_cancelar.pack()
        self.var_progreso = tk.StringVar(value="Listo.")

        resumen = ttk.Frame(inferior)
        resumen.grid(row=1, column=0, sticky="nsew", pady=(6, 0), padx=(0, 8))
        resumen.rowconfigure(1, weight=1)
        self.var_resumen = tk.StringVar(value="Resumen por decisión")
        ttk.Label(resumen, textvariable=self.var_resumen, wraplength=360).grid(row=0, sticky="w")
        self.tabla = ttk.Treeview(resumen, columns=("cantidad",), show="tree headings", height=8)
        self.tabla.heading("#0", text="Decisión", anchor="w")
        self.tabla.heading("cantidad", text="Clientes", anchor="e")
        self.tabla.column("#0", width=280)
        self.tabla.column("cantidad", width=80, anchor="e", stretch=False)
        self.tabla.grid(row=1, sticky="nsew")

        registro = ttk.Frame(inferior)
        registro.grid(row=1, column=1, columnspan=2, sticky="nsew", pady=(6, 0))
        registro.rowconfigure(1, weight=1)
        registro.columnconfigure(0, weight=1)
        ttk.Label(registro, textvariable=self.var_progreso).grid(row=0, sticky="w")
        self.consola = scrolledtext.ScrolledText(
            registro, height=8, state="disabled", wrap="word", font=("Consolas", 9)
        )
        self.consola.grid(row=1, sticky="nsew")

    def _armar_grilla(self, sucursales: list[str]) -> None:
        """Rehace las filas solo si cambió la lista de sucursales."""
        if sucursales == self._filas and self._filas:
            return
        for hijo in self.marco_grilla.winfo_children():
            hijo.destroy()
        self._celdas.clear()
        self._marcas.clear()
        self._filas = list(sucursales)
        comun = {"font": ("Segoe UI", 9), "padx": 6, "pady": 2}
        for columna, texto in enumerate(("Sucursal", *(f"Caso {c}" for c in CASOS_CANONICOS))):
            tk.Label(
                self.marco_grilla, text=texto, background="#e4e8ee", anchor="w" if not columna else "center", **comun
            ).grid(row=0, column=columna, sticky="nsew", padx=(0, 1), pady=(0, 1))
            self.marco_grilla.columnconfigure(columna, weight=1, uniform="caso" if columna else "")
        if not sucursales:
            tk.Label(
                self.marco_grilla, background="#ffffff", pady=20,
                text="Todavía no hay reportes en esta PC. Descargá los que faltan o importá un CSV.",
            ).grid(row=1, column=0, columnspan=9, sticky="nsew")
        for fila, sucursal in enumerate(sucursales, start=1):
            nombre = tk.Frame(self.marco_grilla, background="#ffffff")
            nombre.grid(row=fila, column=0, sticky="nsew", padx=(0, 1), pady=(0, 1))
            tk.Label(nombre, text=sucursal, background="#ffffff", **comun).pack(side="left")
            marca = tk.Label(nombre, background="#ffffff", width=14, anchor="e", **comun)
            marca.pack(side="right")
            self._marcas[sucursal] = marca
            for columna, caso in enumerate(CASOS_CANONICOS, start=1):
                celda = tk.Label(self.marco_grilla, width=11, cursor="hand2", **comun)
                celda.grid(row=fila, column=columna, sticky="nsew", padx=(0, 1), pady=(0, 1))
                celda.bind("<Button-1>", lambda _e, s=sucursal, c=caso: self.elegir_celda(s, c))
                self._celdas[sucursal, caso] = celda

    # --- Estado de la ventana ---

    def registrar(self, texto: str) -> None:
        """Agrega una línea a la consola. Última defensa: ningún número largo llega a pantalla."""
        limpio = re.sub(r"\d{6,}(?:-\d+)?", "<id>", texto)
        self.consola.configure(state="normal")
        self.consola.insert("end", f"{time.strftime('%H:%M:%S')}  {limpio}\n")
        self.consola.see("end")
        self.consola.configure(state="disabled")

    def _actualizar_controles(self) -> None:
        ocupado = self.trabajador.ocupado
        alias = self.config["coordinacion"]["alias"] or "sin alias"
        self.var_encabezado.set(f"{alias}  ·  Semana {self.tablero.semana}")
        for servicio, boton in self.botones_acceso.items():
            boton.configure(state="normal" if self._url(servicio) else "disabled")
        libre = "disabled" if ocupado else "normal"
        faltan = self.tablero.faltantes
        if faltan is None:
            texto = "Buscando los reportes de esta semana..."
        elif faltan:
            texto = (
                "Falta 1 reporte de esta semana: descargarlo" if faltan == 1
                else f"Faltan {faltan} reportes de esta semana: descargarlos"
            )
        else:
            texto = "Los reportes de esta semana están completos"
        self.boton_faltantes.configure(text=texto, state=libre if faltan else "disabled")
        for boton in (
            self.boton_descargar_todas, self.boton_descargar_una, self.boton_importar,
            self.boton_configurar,
        ):
            boton.configure(state=libre)
        puede_revisar = not ocupado and not self.tablero.error_coordinacion and bool(self.tablero.clientes)
        self.boton_revisar.configure(state="normal" if puede_revisar else "disabled")
        self.boton_cancelar.configure(state="normal" if ocupado else "disabled")

    def _mostrar_tablero(self, tablero: Tablero) -> None:
        self.tablero = tablero
        self._pintar_grilla()
        self.combo_descarga.configure(values=tablero.sucursales)
        descargadas = [s for s in tablero.sucursales if s in tablero.clientes]
        self.combo_sucursal.configure(values=descargadas)
        if self.var_sucursal.get() not in descargadas:
            self.var_sucursal.set(descargadas[0] if descargadas else "")
        self.var_coordinacion.set(
            tablero.error_coordinacion
            or f"Estado compartido actualizado {time.strftime('%H:%M:%S')}  ·  "
            f"{len(descargadas)} de {len(descargadas) + (tablero.faltantes or 0)} sucursales con reporte de esta semana"
        )
        self._actualizar_controles()

    def _pintar_grilla(self) -> None:
        """Muestra conteos, estado compartido y avance de la descarga."""
        # En una PC nueva las sucursales aparecen apenas el portal las informa
        self._armar_grilla(sorted({*self.tablero.sucursales, *self._descargas}))
        for (sucursal, caso), celda in self._celdas.items():
            conteos = self.tablero.clientes.get(sucursal)
            clientes = None if conteos is None else conteos.get(caso, 0)
            texto, color = texto_celda(self.tablero.estados.get((sucursal, caso)), clientes)
            celda.configure(text=texto, background=color)
        for sucursal, marca in self._marcas.items():
            texto, color = MARCAS_DESCARGA.get(self._descargas.get(sucursal, ""), ("", "#555555"))
            marca.configure(text=texto, foreground=color)

    def _mostrar_conteos(self, titulo: str, conteos: dict[str, int]) -> None:
        self.var_resumen.set(titulo)
        self.tabla.delete(*self.tabla.get_children())
        for decision, cantidad in sorted(conteos.items(), key=lambda par: -par[1]):
            self.tabla.insert("", "end", text=decision, values=(cantidad,))
        if conteos:
            self.tabla.insert("", "end", text="TOTAL", values=(sum(conteos.values()),))

    def elegir_celda(self, sucursal: str, caso: str) -> None:
        """Pasa la celda a los filtros y muestra su detalle."""
        if sucursal in self.tablero.clientes:
            self.var_sucursal.set(sucursal)
            self.var_caso.set(caso)
        estado = self.tablero.estados.get((sucursal, caso), EstadoCaso(sucursal, caso))
        self._mostrar_conteos(f"{sucursal}, caso {caso}: {describir_estado(estado)}", estado.conteos)

    # --- Refresco de la grilla en un hilo de fondo ---

    def refrescar(self) -> None:
        """Lee reportes y carpeta compartida sin congelar la ventana."""
        if self._refrescando:
            return
        self._refrescando = True
        config, semana = self.config, semana_iso()

        def leer() -> None:
            try:
                tablero = self.lector.leer(config, semana)
            except Exception as exc:
                tablero = Tablero(semana, error_coordinacion=sanear_mensaje(exc))
            self._tableros.put(tablero)

        threading.Thread(target=leer, name="tablero", daemon=True).start()

    def _refrescar_periodicamente(self) -> None:
        self.refrescar()
        self._temporizadores["refresco"] = self.raiz.after(REFRESCO_MS, self._refrescar_periodicamente)

    def _sondear(self) -> None:
        """Único punto donde llegan datos de otros hilos a la ventana."""
        try:
            while not self._tableros.empty():
                self._refrescando = False
                self._mostrar_tablero(self._tableros.get_nowait())
            for mensaje in self.trabajador.mensajes():
                self._atender(mensaje)
        finally:
            try:
                if self._cerrando and not self.trabajador.ocupado:
                    self._destruir()
                else:
                    self._temporizadores["sondeo"] = self.raiz.after(SONDEO_MS, self._sondear)
            except tk.TclError:
                pass  # la ventana se cerró mientras se mostraba un diálogo

    def _atender(self, mensaje: Any) -> None:
        if isinstance(mensaje, Aviso):
            self.registrar(mensaje.texto)
        elif isinstance(mensaje, Progreso):
            self._mostrar_progreso(mensaje.evento)
        elif isinstance(mensaje, Pregunta):
            self._preguntar(mensaje)
        elif isinstance(mensaje, Fin):
            self._terminar(mensaje)

    def _preguntar(self, pregunta: Pregunta) -> None:
        if self._cerrando:
            pregunta.responder(False)
            return
        dialogo = messagebox.askokcancel if pregunta.es_login else messagebox.askyesno
        respuesta = False
        try:
            respuesta = bool(dialogo(pregunta.titulo, pregunta.texto, parent=self.raiz))
        finally:
            pregunta.responder(respuesta)

    def _mostrar_progreso(self, evento: dict[str, Any]) -> None:
        if evento.get("refrescar"):
            self.refrescar()
            return
        if "descarga" in evento:
            sucursal, estado = evento["descarga"]
            self._descargas[sucursal] = estado
            if estado == DESCARGANDO:
                self.var_progreso.set(f"Descargando {sucursal}...")
            self._pintar_grilla()
            return
        if "resultado" in evento:
            hechos, total = evento["indice"], evento["total"]
            texto = f"{'Último intento' if evento.get('reintento') else 'Reportes'}: {hechos}/{total}"
            self.refrescar()
        else:
            hechos, total = evento["hechos"], evento["total"]
            restante = evento["restante_s"]
            eta = "calculando" if restante is None else formatear_tiempo(restante)
            texto = (
                f"Caso {evento['caso']} - {evento['fase']} {evento['hechos_fase']}/{evento['total_fase']}"
                f"   ·   Total {hechos}/{total}   ·   Restante {eta}"
            )
        self.barra.stop()
        self.barra.configure(mode="determinate", maximum=max(total, 1), value=hechos)
        self.var_progreso.set(texto)

    # --- Tareas ---

    def _iniciar(
        self, texto: str, funcion: Callable[[ContextoTarea], Any], al_terminar: Callable[[Any], None]
    ) -> None:
        if not self.trabajador.iniciar(funcion):
            return
        self._al_terminar = al_terminar
        self.registrar(texto)
        self.var_progreso.set(texto)
        self.barra.configure(mode="indeterminate")
        self.barra.start(15)
        self._actualizar_controles()

    def _terminar(self, fin: Fin) -> None:
        self.barra.stop()
        self.barra.configure(mode="determinate", value=0)
        al_terminar, self._al_terminar = self._al_terminar, None
        # Solo queda a la vista lo que falló; lo pendiente de una descarga cancelada se borra
        self._descargas = {s: e for s, e in self._descargas.items() if e == FALLIDA}
        self._pintar_grilla()
        self._actualizar_controles()
        self.refrescar()
        if isinstance(fin.error, (TareaCancelada, DescargaCancelada, NavegadorCerrado)):
            self.var_progreso.set("Cancelado.")
            self.registrar("Cancelado. Lo ya hecho quedó guardado.")
        elif fin.error is not None:
            texto = sanear_mensaje(fin.error)
            self.var_progreso.set("Terminó con error.")
            self.registrar(f"Error: {texto}")
            self._mostrar_mensaje(messagebox.showerror, "No se pudo completar", texto)
        elif al_terminar is not None:
            al_terminar(fin.resultado)

    def _mostrar_mensaje(self, dialogo: Callable[..., Any], titulo: str, texto: str) -> None:
        if not self._cerrando:
            dialogo(titulo, texto, parent=self.raiz)

    def cancelar(self) -> None:
        self.trabajador.cancelar()
        self.boton_cancelar.configure(state="disabled")
        self.var_progreso.set("Cancelando: termina la consulta en curso...")

    def _con_url_de_reportes(self) -> bool:
        """Pide la URL del portal la primera vez."""
        if self._url("reportes"):
            return True
        url = simpledialog.askstring("Portal de reportes", "URL del portal de reportes:", parent=self.raiz)
        if not url:
            return False
        try:
            self.config, _ = asegurar_url_servicio("reportes", self.ruta_config, input_fn=lambda _: url)
        except ConfigError as exc:
            messagebox.showerror("URL no válida", str(exc), parent=self.raiz)
            return False
        self._actualizar_controles()
        return True

    def descargar_faltantes(self) -> None:
        """Descarga solo las sucursales sin reporte válido de esta semana."""
        self._descargar(None, solo_faltantes=True)

    def descargar_todas(self) -> None:
        self._descargar(None)

    def descargar_una(self) -> None:
        sucursal = self.var_descarga.get().strip()
        if not sucursal:
            messagebox.showinfo("Descargar", "Elegí o escribí una sucursal.", parent=self.raiz)
            return
        self._descargar([sucursal])

    def _descargar(self, sucursales: list[str] | None, *, solo_faltantes: bool = False) -> None:
        if self.trabajador.ocupado or not self._con_url_de_reportes():
            return
        config = self.config
        self._descargas = {}

        def tarea(ctx: ContextoTarea) -> list[ResultadoSucursal]:
            def progreso(evento: dict[str, Any]) -> None:
                res: ResultadoSucursal = evento["resultado"]
                if res.reporte is None:
                    ctx.avisar(f"{res.sucursal}: falló. {res.error}")
                else:
                    ctx.avisar(f"{res.sucursal}: {len(res.reporte.ids())} clientes")
                    for aviso in res.reporte.advertencias(res.sucursal):
                        ctx.avisar(f"{res.sucursal}: aviso, {aviso}")
                ctx.progreso(evento)

            resultados = self.descargar_fn(
                config, sucursales,
                solo_faltantes=solo_faltantes, reintentar_al_final=True,
                on_progress=progreso, on_estado=lambda s, e: ctx.progreso({"descarga": (s, e)}),
                cancel_event=ctx.cancelar, input_fn=ctx.pedir_login, notificar_fn=ctx.avisar,
            )
            if ctx.cancelar.is_set():
                raise DescargaCancelada("Descarga cancelada por el usuario.")
            return resultados

        self._iniciar("Abriendo el portal de reportes...", tarea, self._fin_descarga)

    def _fin_descarga(self, resultados: list[ResultadoSucursal]) -> None:
        fallidas = [r for r in resultados if not r.ok]
        texto = (
            f"Descargadas {len(resultados) - len(fallidas)} de {len(resultados)} sucursales."
            if resultados
            else "No faltaba ningún reporte de esta semana."
        )
        self.var_progreso.set(texto)
        self.registrar(texto)
        if fallidas:
            detalle = "\n".join(f"- {r.sucursal}: {r.error}" for r in fallidas)
            self._mostrar_mensaje(messagebox.showwarning, "Descarga incompleta", f"{texto}\n\n{detalle}")

    def importar(self) -> None:
        ruta = filedialog.askopenfilename(
            parent=self.raiz, title="CSV exportado del portal", filetypes=[("CSV", "*.csv")]
        )
        if not ruta:
            return
        semana, conocidas = semana_iso(), list(self.tablero.sucursales)

        def tarea(ctx: ContextoTarea) -> str:
            reporte = leer_reporte(ruta)
            sucursal = sucursal_del_reporte(reporte, conocidas)
            avisos = "".join(f"\nAviso: {a}" for a in reporte.advertencias(sucursal))
            if not ctx.preguntar(
                "Importar reporte",
                f"{sucursal}: {len(reporte.ids())} clientes en {len(reporte.conteos())} casos.{avisos}\n\n"
                f"¿Usarlo como reporte de la semana {semana}? Reemplaza al que hubiera.",
            ):
                raise TareaCancelada("Cancelado.")
            importar_reporte(ruta, sucursal, semana)
            return sucursal

        def terminar(sucursal: str) -> None:
            self.var_progreso.set(f"Reporte importado: {sucursal}.")
            self.registrar(f"Reporte importado: {sucursal}.")

        self._iniciar("Leyendo el CSV...", tarea, terminar)

    def revisar(self) -> None:
        sucursal, caso = self.var_sucursal.get(), self.var_caso.get()
        if not sucursal:
            return
        config, semana = self.config, semana_iso()

        def tarea(ctx: ContextoTarea) -> ResumenRevision:
            def confirmar(previos: list[EstadoCaso]) -> bool:
                lista = "\n".join(f"- Caso {p.caso}: {describir_estado(p)}" for p in previos)
                return ctx.preguntar(
                    "Ya revisado esta semana",
                    f"{sucursal}\n\n{lista}\n\n¿Repetir {'todos esos casos' if len(previos) > 1 else 'este caso'}?",
                )

            return self.revisar_fn(
                config, Coordinador.desde_config(config), semana, sucursal, caso,
                confirmar_repetir_fn=confirmar, on_progress=ctx.progreso, cancel_event=ctx.cancelar,
                on_caso=lambda _resultado: ctx.progreso({"refrescar": True}),
                input_fn=ctx.pedir_login, notificar_fn=ctx.avisar,
            )

        nombre = "todos los casos" if caso == CASO_TODOS else f"caso {caso}"
        self._iniciar(f"Revisando {sucursal}, {nombre}...", tarea, self._fin_revision)

    def _fin_revision(self, resumen: ResumenRevision) -> None:
        self._mostrar_conteos(f"{resumen.sucursal}, semana {resumen.semana}", resumen.conteos)
        final = MENSAJE_CANCELADO if resumen.cancelado else "Revisión terminada."
        self.var_progreso.set(final)
        self.registrar(final)
        fallidos = [c for c in resumen.casos if c.resultado == FALLO]
        if resumen.salteados or fallidos:
            lineas = "\n".join(c.describir() for c in (*resumen.salteados, *fallidos))
            self._mostrar_mensaje(messagebox.showwarning, "Casos sin revisar", f"{resumen.sucursal}\n\n{lineas}")

    # --- Configuración y accesos ---

    def _url(self, servicio: str) -> str:
        url = str(self.config.get(servicio, {}).get("url", "")).strip()
        return url if url.lower().startswith(("http://", "https://")) else ""

    def _abrir(self, servicio: str) -> None:
        webbrowser.open(self._url(servicio))

    def _guardar_coordinacion(self, clave: str, valor: str) -> None:
        # Se relee para no pisar cambios hechos por otra herramienta con la app abierta
        config = cargar_config(self.ruta_config)
        config["coordinacion"][clave] = valor
        guardar_config(config, self.ruta_config)
        self.config = config
        self._actualizar_controles()
        self.refrescar()

    def pedir_alias(self) -> None:
        actual = self.config["coordinacion"]["alias"]
        while True:
            alias = simpledialog.askstring(
                "Alias de esta PC",
                "¿Con qué nombre la ven las demás PCs? Por ejemplo: PC 3.\n"
                "Tiene que ser distinto en cada PC. No uses el usuario de Windows.",
                initialvalue=actual, parent=self.raiz,
            )
            if alias is None:
                return
            try:
                self._guardar_coordinacion("alias", validar_alias(alias))
                return
            except ValueError as exc:
                messagebox.showerror("Alias no válido", str(exc), parent=self.raiz)

    def elegir_carpeta(self) -> None:
        carpeta = filedialog.askdirectory(
            parent=self.raiz, title="Carpeta de red compartida entre las PCs", mustexist=True
        )
        if carpeta:
            self._guardar_coordinacion("carpeta", carpeta)

    def configurar_accesos(self) -> None:
        """Carga URLs y credenciales sin usar la consola. Al registro solo va que se guardaron."""

        def guardar(credenciales: dict[str, Any], urls: dict[str, str]) -> dict[str, Any]:
            return guardar_accesos(credenciales, urls, self.ruta_config)

        dialogo = DialogoAccesos(self.raiz, cargar_config(self.ruta_config), guardar)
        if dialogo.result is not None:
            self.config = dialogo.result
            self.registrar("Accesos guardados en esta PC.")
            self._actualizar_controles()

    def primer_arranque(self) -> None:
        """Pide lo que falte para poder trabajar en una PC nueva."""
        if not self.config["coordinacion"]["alias"]:
            self.pedir_alias()
        if not self.config["coordinacion"]["carpeta"]:
            self.elegir_carpeta()
        if not (self._url("normalizer") and self._url("sitegis")):
            self.configurar_accesos()

    # --- Cierre y errores ---

    def cerrar(self) -> None:
        if not self.trabajador.ocupado:
            self._destruir()
        elif self._cerrando:
            if messagebox.askyesno("Cerrar", "Todavía está cancelando. ¿Cerrar igual?", parent=self.raiz):
                self._destruir()
        elif messagebox.askyesno(
            "Cerrar", "Hay una tarea en curso. ¿Cancelarla y cerrar? Lo ya hecho queda guardado.", parent=self.raiz
        ):
            self._cerrando = True
            self.cancelar()

    def _destruir(self) -> None:
        for temporizador in self._temporizadores.values():
            self.raiz.after_cancel(temporizador)
        self.raiz.destroy()

    def _error_inesperado(self, _tipo: type, error: BaseException, _traza: Any) -> None:
        self.registrar(f"Error inesperado: {sanear_mensaje(error)}")


def main() -> int:
    """Abre la app, una sola vez por PC."""
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # texto nítido con escala de Windows
    except (AttributeError, OSError):
        pass
    raiz = tk.Tk()
    instancia = InstanciaUnica()
    try:
        if not instancia.adquirir():
            raiz.withdraw()
            messagebox.showwarning(TITULO, "La app, una revisión o una descarga ya está abierta en esta PC.")
            return 1
        try:
            app = App(raiz)
        except ConfigError:
            raiz.withdraw()
            messagebox.showerror(TITULO, "config.local.json está dañado. Revisalo o borralo para empezar de nuevo.")
            return 1
        raiz.after(300, app.primer_arranque)
        raiz.mainloop()
        return 0
    except Exception as exc:
        # Sin consola (pythonw) un error de arranque no se vería
        messagebox.showerror(TITULO, f"La app no pudo abrir: {sanear_mensaje(exc)}")
        return 1
    finally:
        instancia.liberar()


if __name__ == "__main__":
    raise SystemExit(main())
