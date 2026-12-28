"""
test_fisca_planillas.py — las planillas del acta (fisca_planillas.py) y sus dos
descargas, con y sin acta, con datos inventados: sin base ni red.

    python tests/test_fisca_planillas.py
"""
from __future__ import annotations

import contextlib
import datetime
import io
import os
import sys
import zipfile
from decimal import Decimal

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
for k in ("SIND_DB_USER", "SIND_DB_PASS", "SIND_SECRET_KEY"):
    os.environ.setdefault(k, "prueba")

import openpyxl                                          # noqa: E402

import fisca_actas as A                                  # noqa: E402
import fisca_planillas as FP                             # noqa: E402
import institucion                                       # noqa: E402

fallos = []
D, F = Decimal, datetime.date
CUIT = "30711111118"


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


# ── Los datos: 4 períodos. 1: impago; 2: cobrado tarde entero; 3: a medias; 4: impago y sin detalle por afiliado ──
TASAS = [{"id": 1, "vigencia_desde": F(2026, 1, 1), "vigencia_hasta": F(2026, 6, 30), "resarcitorio": D("4"),
          "resolucion": "Res. 1", "tipo": ""},
         {"id": 2, "vigencia_desde": F(2026, 7, 1), "vigencia_hasta": None, "resarcitorio": D("2.75"),
          "resolucion": "Res. 2", "tipo": ""}]
LIQS = [{"id": i, "periodo": p, "vencimiento": v, "importe": D(imp), "remuneracion": rem} for i, p, v, imp, rem in (
    (1, "202604", F(2026, 5, 11), "30000.01", D("1200000.40")), (2, "202605", F(2026, 6, 10), "30000", D("1200000")),
    (3, "202606", F(2026, 7, 13), "30000", D("1200000")), (4, "202607", F(2026, 8, 10), "9000", None))]
DETALLE = {i: [{"cuil": f"2011111{n}", "id_afiliado": n, "nombre": nom, "remuneracion": r, "cuota": c, "fuente": "ddjj",
                "activo": 1} for n, nom, r, c in (
    (1111, "=PEREZ, JUAN & HIJO", D("400000"), D("10000")), (2222, "GOMEZ DE LA FUENTE Y RODRIGUEZ, MARIA DE LOS ANGELES",
                                                             D("400000"), D("10000")),
    (3333, "DIAZ, ANA", D("400000.40") if i == 1 else D("400000"), D("10000.01") if i == 1 else D("10000")),
    (4444, "SIN DDJJ, LUIS", D("0"), D("0")))] for i in (1, 2, 3)}
DETALLE[4] = []


def _ap(n, liq, imp, fecha):
    return {"id": n, "id_detalle": n, "id_liquidacion": liq, "importe": D(imp), "id_orden": n, "nro_orden": f"OI-{n}",
            "nro_recibo": None, "fecha_cobro": fecha, "clase": "cuota_sindical", "muerta": None}


APLIC = [_ap(1, 2, "30000", F(2026, 7, 20)), _ap(2, 3, "7000", F(2026, 7, 10)), _ap(3, 3, "3000.55", F(2026, 9, 1)),
         _ap(4, 1, "30000.01", F(2026, 12, 27))]         # el último, después de la fecha de cálculo: no cuenta


class Cur:
    """Solo las consultas de detalle_periodo y de la ficha; cualquier escritura es un error."""
    def execute(self, sql, params=()):
        assert sql.lstrip().upper().startswith("SELECT"), "las planillas no escriben: " + sql[:60]
        self.sql, self.params = sql, params

    def fetchone(self):
        return next((l for l in LIQS if l["id"] == self.params[0]), None) if "fisca_liquidacion WHERE" in self.sql else None

    def fetchall(self):
        return [dict(f) for f in DETALLE[self.params[0]]] if "fisca_liquidacion_detalle" in self.sql else []


class Conn:
    def cursor(self):
        return contextlib.nullcontext(Cur())

    def commit(self):
        raise AssertionError("las planillas no graban")


EN_ACTAS: dict = {}
A.fa.liquidaciones_de = lambda cur, cuit: [dict(l) for l in LIQS]
A.fa.aplicaciones_de = lambda cur, cuit: [dict(a) for a in APLIC]
A.FI.tasas = lambda cur: [dict(t) for t in TASAS]
A.periodos_en_actas = lambda cur, cuit, excluir=None: EN_ACTAS
A.falta_esquema = lambda cur: False
A.empresa = lambda cur, cuit: {"razon_social": "LOGÍSTICA <DEL SUR> & CIA S.A."}
A.parametros = lambda cur: {"plazo": 10, "lugar": "la sede"}
A.get_connection = lambda: contextlib.nullcontext(Conn())
A._guardia = lambda url: None
institucion.obtener = lambda: {"nombre": "Asociación de Prueba", "sigla": "AP", "cuit": "30500000007"}
institucion.ruta_logo = lambda d: None

HASTA = F(2026, 11, 30)
calc = A.calcular(Cur(), CUIT, HASTA)
T = calc["totales"]


def libro(b):
    return openpyxl.load_workbook(io.BytesIO(b))


print("Los datos")
base = {"cuit": CUIT, "razon_social": "LOGÍSTICA <DEL SUR> & CIA S.A.", "fecha_calculo": HASTA, "con_pagos_tarde": 1,
        "nro_acta": None, "estado": "abierta", "fecha_acta": HASTA}
per = FP.reunir([A.detalle_periodo(Cur(), p, CUIT, HASTA, True) for p in calc["periodos"]], TASAS, HASTA)
ok(len(per) == 4, "los cuatro períodos")
for campo, total in (("saldo", T["saldo"]), ("interes", T["interes_saldo"] + T["interes_pagos"]), ("total", T["total"])):
    ok(sum(f[campo] for p in per for f in p["afiliados"]) == total, f"{campo} por afiliado suma el del acta ({total})")
ok(all(sum(t["interes"] for t in p["tramos"]) == p["interes"] for p in per), "los tramos suman el interés de cada período")
ok(all(sum(f["pago"] for f in p["afiliados"]) == p["pagado"] for p in per), "lo pagado por afiliado suma lo pagado")
ok(all(f["cuota"] - f["pago"] == f["saldo"] for p in per for f in p["afiliados"]), "cuota − pago = deuda en cada renglón")
ok(per[0]["ult_pago"] is None and per[2]["ult_pago"] == F(2026, 9, 1), "último pago: el cobrado después del cálculo no cuenta")
ok(len(per[0]["afiliados"]) == 3, "sin cuota ni remuneración, no figura")
ok(per[3]["afiliados"][0]["nombre"] == FP.SIN_DETALLE and per[3]["afiliados"][0]["saldo"] == D("9000"),
   "sin detalle por afiliado: un renglón con todo el importe")

print("Las planillas")
arch = dict(FP.archivos(base, per))
ok(len(arch) == 5, "son cinco: " + ", ".join(arch))
ws = libro(arch[f"anexo_A_CUIT_{CUIT}.xlsx"]).active
ok([c.value for c in ws[7]] == ["Cuit", "Periodo", "Fec_ven", "Ult_pago", "Rem_rapo", "Ayp_pago", "Tot_calc", "Deuda",
                                "Int_gen", "Deudaact"], "ANEXO A: las diez columnas del gremio")
ok([c.value for c in ws[8]][:4] == [int(CUIT), 202604, 20260511, 19000101], "ANEXO A: sin pago, 19000101")
ok([c.value for c in ws[10]][3:9] == [20260901, 1200000, 10000.55, 30000, 19999.45, float(per[2]["interes"])],
   "ANEXO A: lo cobrado va en Ayp_pago y Ult_pago")
ok(ws["H12"].value == "=SUM(H8:H11)" and ws["J12"].value == "=I12+H12", "ANEXO A: totales como fórmula")
wb = libro(arch[f"anexo_B_CUIT_{CUIT}.xlsx"])
ok(wb.sheetnames == ["Periodo 202604", "Periodo 202605", "Periodo 202606", "Periodo 202607"], "Anexo B: una solapa por período")
celda = next(c for f in wb.active.iter_rows() for c in f if str(c.value).startswith("=PEREZ"))
ok(celda.data_type == "s", "un nombre que empieza con «=» queda como texto")
ws = libro(arch[f"nomina_CUIT_{CUIT}.xlsx"]).active
ok(ws.max_row == 2 + 10 + 1 and abs(ws.cell(ws.max_row, 11).value - float(T["total"])) < 0.005, "nómina: 10 renglones y el total del acta")
ok(arch[f"anexo_nominativo_CUIT_{CUIT}.pdf"].startswith(b"%PDF"), "anexo nominativo en PDF")

print("Las descargas")
from app import app                                      # noqa: E402
c = app.test_client()


def nombres(r):
    return zipfile.ZipFile(io.BytesIO(r.data)).namelist() if r.mimetype == "application/zip" else r.status


r = c.get(f"/fiscalizacion/actas/planillas?cuit={CUIT}&fecha_calculo=2026-11-30&con_pagos_tarde=1&con_pagos_tarde=0")
ok(sorted(nombres(r)) == sorted(arch), "sin acta: las cinco planillas, sin grabar nada")
acta = dict(base, id=7, nro_acta="ACTA-2026-000007", hora_acta="10:00", inspector="Prueba", inspector_dni="1", domicilio="",
            actividad="", telefono="", email="", representante="", representante_dni="", representante_cargo="",
            deuda=T["saldo"], interes_saldo=T["interes_saldo"], interes_pagos=T["interes_pagos"], total=T["total"],
            fecha_pago=None, lugar_pago="", observaciones="", periodos=calc["periodos"], estado="cerrada",
            pagos=[dict(g, periodo=p["periodo"]) for p in calc["periodos"] for g in p["pagos"]])
A.leer_acta = lambda cur, id_acta: acta
con = c.get("/fiscalizacion/actas/7/descargar")
ok(len(nombres(con)) == 6 and nombres(con)[0] == "acta_ACTA-2026-000007.pdf", "con el acta: el PDF y las cinco planillas")
solo = c.get("/fiscalizacion/actas/7/descargar?solo=planillas")
ok(len(nombres(solo)) == 5 and not any(n.startswith("acta_") for n in nombres(solo)), "del acta, solo las planillas")
ok(c.get("/fiscalizacion/actas/7/pdf").data.startswith(b"%PDF"), "el PDF del acta sigue saliendo solo")
acta["estado"] = "anulada"
ok(c.get("/fiscalizacion/actas/7/descargar").status_code == 302, "anulada: no se imprime")
EN_ACTAS.update({l["periodo"]: {"id": 7, "nro_acta": "ACTA-2026-000007", "estado": "cerrada"} for l in LIQS})
r = c.get(f"/fiscalizacion/actas/planillas?cuit={CUIT}&fecha_calculo=2026-11-30")
ok(r.status_code == 302 and "/actas/nueva" in r.location, "todo en un acta cerrada: avisa, no baja un ZIP vacío")

if len(sys.argv) > 1:                                    # python tests/test_fisca_planillas.py CARPETA: los deja para mirarlos
    for nombre, r in (("con_acta.zip", con), ("sin_acta.zip", None)):
        with open(os.path.join(sys.argv[1], nombre), "wb") as f:
            f.write(r.data if r else FP.comprimir(list(arch.items())).getvalue())

print(f"\n{'FALLARON ' + str(len(fallos)) if fallos else 'Todo OK'}")
sys.exit(1 if fallos else 0)
