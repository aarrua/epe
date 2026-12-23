"""Pruebas unitarias offline para epe_tools.revision con navegador y servicios falsos."""

from __future__ import annotations

import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from epe_tools.coordinacion import EN_CURSO, LIBRE, REVISADO, Coordinador
from epe_tools.estado_cliente import ResumenProcesamiento
from epe_tools.fuentes import COLUMNAS_SALIDA
from epe_tools.reportes import COLUMNAS_REQUERIDAS, ruta_reporte
from epe_tools.revision import (
    CANCELADO,
    FALLO,
    HECHO,
    SALTEADO_EN_CURSO,
    SALTEADO_REVISADO,
    SIN_CLIENTES,
    ErrorRevision,
    OpcionesRevision,
    carpeta_revision,
    revisar,
)
from epe_tools.sitegis import construir_fila_mapa

SEMANA = "2026-W52"
CENTRO = "Sucursal Tecnica Centro"
CONFIG = {
    "normalizer": {"url": "https://normalizer.ejemplo.local"},
    "sitegis": {"url": "https://sitegis.ejemplo.local"},
}


class ContextoFalso:
    def __init__(self) -> None:
        self.pages: list[Any] = [object()]

    def new_page(self) -> Any:
        if not self.pages:
            raise RuntimeError("Target closed")
        pagina = SimpleNamespace(is_closed=lambda: False)
        pagina.close = lambda: self.pages.remove(pagina) if pagina in self.pages else None
        self.pages.append(pagina)
        return pagina


class Servicios:
    """Normalizer y SiteGIS falsos con el mismo contrato que los reales."""

    def __init__(self) -> None:
        self.llamadas: list[tuple[str, tuple[str, ...]]] = []
        self.no_leer: dict[str, int] = {}
        self.al_procesar: Any = lambda servicio, cid: None
        self.contexto = ContextoFalso()
        self.aperturas = 0

    @contextmanager
    def navegador(self, **_kwargs: Any):
        self.aperturas += 1
        yield self.contexto, self.contexto.pages[0]

    def _correr(self, servicio, ids, page_factory, armar, on_progress, on_result, cancel_event):
        self.llamadas.append((servicio, tuple(ids)))
        with page_factory():
            for indice, cid in enumerate(ids, start=1):
                if cancel_event.is_set():
                    return ResumenProcesamiento(total=len(ids), procesados=indice - 1, cancelado=True)
                self.al_procesar(servicio, cid)
                leido = not self.no_leer.get(cid)
                if not leido:
                    self.no_leer[cid] -= 1
                on_result(armar(cid, leido))
                on_progress(
                    {"indice": indice, "total": len(ids), "transcurrido": indice * 0.5, "id": cid}
                )
        return ResumenProcesamiento(total=len(ids), procesados=len(ids))

    def normalizer(self, ids, config, opciones, *, page_factory, on_progress, on_result, cancel_event, **_kw):
        def armar(cid: str, leido: bool) -> dict[str, str]:
            fila = dict.fromkeys(COLUMNAS_SALIDA, "")
            estado = "VINCULADO" if leido else "REVISAR (no se pudo leer)"
            return fila | {"id": cid, "caso": opciones.caso, "estado": estado, "distrito_id": "5"}

        return self._correr("norm", ids, page_factory, armar, on_progress, on_result, cancel_event)

    def sitegis(self, ids, config, opciones, *, page_factory, on_progress, on_result, cancel_event, **_kw):
        def armar(cid: str, _leido: bool) -> dict[str, str]:
            return construir_fila_mapa(
                cid, estado="VINCULADO", id_distrito="5", ficha_id_distrito="5", coincide_distrito="SI"
            )

        return self._correr("mapa", ids, page_factory, armar, on_progress, on_result, cancel_event)


class TestRevision(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "red").mkdir()
        self.opciones = OpcionesRevision(dir_reportes=base / "reportes", dir_revisiones=base / "revisiones")
        self.pc1 = Coordinador(base / "red", "PC 1")
        self.pc2 = Coordinador(base / "red", "PC 2")
        self.servicios = Servicios()
        self.preguntas: list[list[str]] = []
        self.avisos: list[str] = []
        self.eventos: list[dict[str, Any]] = []
        self._reporte({"1": ["100001", "100002"], "2.5": ["100002", "100003"], "7": ["100004"]})

    def _reporte(self, casos: dict[str, list[str]]) -> None:
        ruta = ruta_reporte(CENTRO, SEMANA, self.opciones.dir_reportes)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        filas = [f"{cid},Caso {c}: demo,{CENTRO},A,D,1,C,1,x" for c, ids in casos.items() for cid in ids]
        ruta.write_text("\n".join([",".join(COLUMNAS_REQUERIDAS), *filas]), encoding="utf-8-sig")

    def _revisar(self, caso: str = "Todos", *, responder: bool = False, **kwargs: Any):
        def confirmar(previos) -> bool:
            self.preguntas.append([p.caso for p in previos])
            return responder

        return revisar(
            CONFIG, self.pc1, SEMANA, CENTRO, caso, self.opciones,
            confirmar_repetir_fn=confirmar,
            on_progress=self.eventos.append,
            notificar_fn=self.avisos.append,
            normalizer_fn=self.servicios.normalizer,
            sitegis_fn=self.servicios.sitegis,
            abrir_navegador=self.servicios.navegador,
            **kwargs,
        )

    def _resultados(self, resumen) -> dict[str, str]:
        return {c.caso: c.resultado for c in resumen.casos}

    def _estado(self, caso: str) -> str:
        return self.pc2.estado(SEMANA, CENTRO, caso).estado

    def test_todos_recorre_los_casos_y_registra_solo_conteos(self) -> None:
        resumen = self._revisar()
        esperado = dict.fromkeys(("1", "2", "2.5", "3", "4", "5", "6", "7"), SIN_CLIENTES)
        self.assertEqual(self._resultados(resumen), esperado | {"1": HECHO, "2.5": HECHO, "7": HECHO})
        self.assertEqual(resumen.conteos, {"LISTO_CALCULAR_ALTURA": 5})
        self.assertEqual(self.pc2.estado(SEMANA, CENTRO, "2.5").conteos, {"LISTO_CALCULAR_ALTURA": 2})
        self.assertEqual(self.servicios.aperturas, 1)
        self.assertEqual(self.preguntas, [])
        carpeta = carpeta_revision(SEMANA, CENTRO, "2.5", self.opciones.dir_revisiones)
        self.assertEqual(
            sorted(a.name for a in carpeta.iterdir()),
            ["resultados.csv", "resultados_comparativa.csv", "resultados_mapa.csv"],
        )
        self.assertTrue((self.pc1.raiz / SEMANA / "resumen" / "PC 1" / "resumen_semanal.csv").exists())
        for archivo in self.pc1.raiz.rglob("*"):
            if archivo.is_file():
                self.assertNotIn("10000", archivo.read_text(encoding="utf-8-sig"))

    def test_suelta_cada_turno_al_terminar_ese_caso(self) -> None:
        vistos: list[tuple[str, str, str]] = []

        def mirar(servicio: str, cid: str) -> None:
            if (servicio, cid) in (("mapa", "100003"), ("mapa", "100004")):
                vistos.append((self._estado("1"), self._estado("2.5"), self._estado("7")))

        self.servicios.al_procesar = mirar
        self._revisar()
        self.assertEqual(vistos, [(REVISADO, EN_CURSO, LIBRE), (REVISADO, REVISADO, EN_CURSO)])

    def test_saltea_los_que_tiene_otra_pc_e_informa_cual(self) -> None:
        self.pc2.adquirir(SEMANA, CENTRO, "2.5")
        resumen = self._revisar()
        self.assertEqual(self._resultados(resumen)["2.5"], SALTEADO_EN_CURSO)
        self.assertEqual(self._resultados(resumen)["7"], HECHO)
        self.assertEqual([(s.caso, s.otro.pc) for s in resumen.salteados], [("2.5", "PC 2")])
        self.assertIn("lo tiene 'PC 2'", resumen.salteados[0].describir())
        self.assertEqual(self.eventos[-1]["hechos"], self.eventos[-1]["total"])

    def test_pregunta_una_sola_vez_con_la_lista_completa(self) -> None:
        for caso in ("1", "2.5"):
            self.pc2.adquirir(SEMANA, CENTRO, caso).completar({"CAMBIO_DISTRITO": 1})
        resumen = self._revisar(responder=False)
        self.assertEqual(self.preguntas, [["1", "2.5"]])
        self.assertEqual([s.caso for s in resumen.salteados], ["1", "2.5"])
        self.assertEqual(self._resultados(resumen)["7"], HECHO)

        self.preguntas.clear()
        resumen = self._revisar(responder=True)
        self.assertEqual(self.preguntas, [["1", "2.5", "7"]])
        self.assertEqual(resumen.salteados, [])
        self.assertEqual(self.pc2.estado(SEMANA, CENTRO, "1").pc, "PC 1")

    def test_repetir_consulta_de_nuevo_y_no_reusa_lo_anterior(self) -> None:
        self._revisar("1")
        self.servicios.llamadas.clear()
        self._revisar("1", responder=True)
        self.assertEqual([len(ids) for _, ids in self.servicios.llamadas], [2, 2])

    def test_revisado_por_otra_pc_despues_de_confirmar_no_se_repite(self) -> None:
        self.pc2.adquirir(SEMANA, CENTRO, "7").completar({"CAMBIO_DISTRITO": 1})

        def otra_pc(servicio: str, cid: str) -> None:
            if (servicio, cid) == ("norm", "100001"):
                self.pc2.adquirir(SEMANA, CENTRO, "7", repetir=True).completar({"CAMBIO_DISTRITO": 3})

        self.servicios.al_procesar = otra_pc
        resumen = self._revisar(responder=True)
        self.assertEqual(self._resultados(resumen)["7"], SALTEADO_REVISADO)
        self.assertEqual(resumen.salteados[0].otro.conteos, {"CAMBIO_DISTRITO": 3})

    def test_cancelar_libera_y_despues_retoma(self) -> None:
        cancelar = threading.Event()
        self.servicios.al_procesar = lambda servicio, cid: cancelar.set() if servicio == "mapa" else None
        resumen = self._revisar(cancel_event=cancelar)
        self.assertEqual(self._resultados(resumen)["1"], CANCELADO)
        self.assertNotIn(HECHO, self._resultados(resumen).values())
        self.assertEqual(self._estado("1"), LIBRE)

        self.servicios.al_procesar = lambda servicio, cid: None
        self.servicios.llamadas.clear()
        self.assertEqual(self._resultados(self._revisar("1")), {"1": HECHO})
        self.assertEqual(self.servicios.llamadas, [("mapa", ("100002",))])

    def test_segunda_pasada_y_lectura_fallida(self) -> None:
        self.servicios.no_leer = {"100001": 1}
        self.assertEqual(self._revisar("1").casos[0].detalle, "")
        self.assertEqual(self.servicios.llamadas[1], ("norm", ("100001",)))

        # Lo que sigue sin leerse queda como REVISAR_INCOMPLETO y se avisa
        self.servicios.no_leer = {"100002": 9}
        caso = self._revisar("2.5").casos[0]
        self.assertEqual(caso.conteos, {"REVISAR_INCOMPLETO": 1, "LISTO_CALCULAR_ALTURA": 1})
        self.assertIn("1 no se pudieron leer", caso.detalle)

        # Si no se leyó a nadie, el caso no se da por revisado
        self.servicios.no_leer = {"100004": 9}
        self.assertEqual(self._revisar("7").casos[0].resultado, FALLO)
        self.assertEqual(self._estado("7"), LIBRE)

    def test_un_caso_que_falla_no_frena_a_los_demas(self) -> None:
        def fallar(_servicio: str, cid: str) -> None:
            if cid == "100001":
                raise RuntimeError("Falla con 100001 en https://interno.ejemplo.local/x")

        self.servicios.al_procesar = fallar
        resultados = self._resultados(self._revisar())
        self.assertEqual((resultados["1"], resultados["7"]), (FALLO, HECHO))
        self.assertEqual(self._estado("1"), LIBRE)
        texto = " ".join(self.avisos)
        self.assertIn("Falla con <id> en <url>", texto)
        self.assertNotIn("10000", texto)

    def test_chrome_cerrado_corta_sin_tomar_mas_turnos(self) -> None:
        def cerrar(_servicio: str, _cid: str) -> None:
            self.servicios.contexto.pages.clear()
            raise RuntimeError("Target closed")

        self.servicios.al_procesar = cerrar
        resumen = self._revisar()
        self.assertEqual({r for r in self._resultados(resumen).values()}, {CANCELADO, SIN_CLIENTES})
        self.assertTrue(resumen.cancelado)
        self.assertEqual(self._estado("1"), LIBRE)
        self.assertEqual(len(self.servicios.llamadas), 1)
        self.assertEqual(len(list((self.pc1.raiz / SEMANA / "turnos").glob("*.lock"))), 1)

    def test_ctrl_c_libera_el_turno(self) -> None:
        def interrumpir(_servicio: str, _cid: str) -> None:
            raise KeyboardInterrupt

        self.servicios.al_procesar = interrumpir
        with self.assertRaises(KeyboardInterrupt):
            self._revisar("1")
        self.assertEqual(self._estado("1"), LIBRE)

    def test_id_con_guion_se_conserva_de_punta_a_punta(self) -> None:
        ids = ["900000123-00", "900000123-01", "000900-07"]
        self._reporte({"1": ids})
        self.assertEqual(self._revisar("1").conteos, {"LISTO_CALCULAR_ALTURA": 3})
        self.assertEqual(self.servicios.llamadas, [("norm", tuple(ids)), ("mapa", tuple(ids))])
        carpeta = carpeta_revision(SEMANA, CENTRO, "1", self.opciones.dir_revisiones)
        for nombre in ("resultados", "resultados_mapa", "resultados_comparativa"):
            lineas = (carpeta / f"{nombre}.csv").read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual([linea.split(";")[0] for linea in lineas], ["id", *ids])
        # Tampoco se filtra a los avisos
        self.servicios.al_procesar = lambda _s, cid: (_ for _ in ()).throw(RuntimeError(f"Falla en {cid}."))
        self._revisar("1", responder=True)
        self.assertIn("Falla en <id>.", " ".join(self.avisos))

    def test_turno_perdido_no_se_registra(self) -> None:
        def robar(servicio: str, cid: str) -> None:
            if (servicio, cid) == ("mapa", "100004"):
                (self.pc1.raiz / SEMANA / "turnos" / "centro__7.0002.lock").touch()

        self.servicios.al_procesar = robar
        caso = self._revisar("7").casos[0]
        self.assertEqual(caso.resultado, FALLO)
        self.assertIn("turno", caso.detalle)
        self.assertEqual(self._estado("7"), EN_CURSO)

    def test_progreso_global_con_tiempo_restante(self) -> None:
        self._revisar()
        self.assertEqual((self.eventos[0]["hechos"], self.eventos[0]["total"]), (1, 10))
        self.assertIsNone(self.eventos[0]["restante_s"])  # SiteGIS todavía sin medir
        self.assertAlmostEqual(self.eventos[2]["restante_s"], 3.5)
        self.assertEqual((self.eventos[-1]["hechos"], self.eventos[-1]["restante_s"]), (10, 0.0))
        self.assertTrue(all("id" not in e for e in self.eventos))

    def test_requisitos_previos(self) -> None:
        for semana, caso, texto in ((SEMANA, "9", "Caso no válido"), ("2026-W01", "1", "No está descargado")):
            with self.assertRaisesRegex(ErrorRevision, texto):
                revisar(
                    CONFIG, self.pc1, semana, CENTRO, caso, self.opciones,
                    confirmar_repetir_fn=lambda _: False,
                )


if __name__ == "__main__":
    unittest.main()
