"""El ID es texto: el guion de los grandes clientes se conserva en cada módulo (IDs ficticios)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from epe_tools.comparativa import cargar_csv_por_id, construir_comparativa, escribir_comparativa_csv
from epe_tools.fuentes import DestinoCsvLocal, cargar_clientes_archivo, construir_columnas_salida
from epe_tools.normalizer_api import consultar_lote_api, dividir_en_lotes, parsear_respuesta_lote
from epe_tools.sitegis import normalizar_resultado_sitegis

IDS = ["900000123-00", "900000123-01", "000900-07", "100001"]


class TestIdsConGuion(unittest.TestCase):
    def test_lectura_de_entrada(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for nombre, encabezado in (("clientes.txt", []), ("hoja.csv", ["id"])):
                ruta = Path(tmp) / nombre
                ruta.write_text("\n".join([*encabezado, *IDS]), encoding="utf-8")
                self.assertEqual(cargar_clientes_archivo(ruta), IDS)

    def test_lote_de_normalizer(self) -> None:
        pedidos: list[dict] = []

        def get(_url: str, *, params: dict, **_kw: object) -> SimpleNamespace:
            pedidos.append(params)
            # Orden inverso y un ID parecido sin sufijo: no se deben confundir
            datos = [{"fsClientId": c, "vinculado": "SI", "distritoId": 5} for c in reversed(IDS)]
            datos.append({"fsClientId": "900000123", "vinculado": "NO"})
            return SimpleNamespace(status=200, text=lambda: json.dumps(datos))

        self.assertEqual(dividir_en_lotes(IDS, 2), [IDS[:2], IDS[2:]])
        registros = consultar_lote_api(SimpleNamespace(get=get), "https://api.ejemplo.local", "t", IDS)
        self.assertEqual(pedidos[0]["fsClientIds"], ",".join(IDS))
        filas = parsear_respuesta_lote(IDS, registros)
        self.assertEqual([(f["id"], f["estado"]) for f in filas], [(c, "VINCULADO") for c in IDS])
        # Si solo vuelve el ID sin sufijo, es otro cliente
        filas = parsear_respuesta_lote(IDS[:1], registros[-1:])
        self.assertEqual(filas[0]["estado"], "REVISAR (no devuelto por API)")

    def test_sitegis_exige_el_id_completo(self) -> None:
        fila = normalizar_resultado_sitegis(IDS[0], {"records": [{"id": IDS[0], "vinculacion": "0"}]})
        self.assertEqual((fila["id"], fila["estado"]), (IDS[0], "DESVINCULADO"))
        fila = normalizar_resultado_sitegis(IDS[0], {"records": [{"id": "900000123", "vinculacion": "0"}]})
        self.assertEqual(fila["estado"], "REVISAR (id distinto en respuesta)")

    def test_csv_reanudacion_y_comparativa(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "resultados.csv"
            for esperado in (set(), set(IDS)):
                destino = DestinoCsvLocal(ruta, construir_columnas_salida())
                self.assertEqual(destino.cargar_procesados(), esperado)
                if not esperado:
                    for cid in IDS:
                        destino.escribir_fila({"id": cid, "estado": "DESVINCULADO"})
                destino.cerrar()
            por_id = cargar_csv_por_id(ruta)
            salida = escribir_comparativa_csv(
                Path(tmp) / "comparativa.csv", construir_comparativa(IDS, por_id, por_id)
            )
            self.assertEqual(list(cargar_csv_por_id(salida)), IDS)


if __name__ == "__main__":
    unittest.main()
