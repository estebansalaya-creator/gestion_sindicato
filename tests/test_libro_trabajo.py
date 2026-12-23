"""
Libro de trabajo (sin base): el asiento de un pago, los cheques propios y su
débito, y que la pantalla se dibuje.  python tests/test_libro_trabajo.py
"""
import datetime
import logging
import os
import sys
from decimal import Decimal as D

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SIND_SECRET_KEY", "x" * 40)
os.environ.setdefault("SIND_DB_USER", "prueba")
import libro_trabajo as LT  # noqa: E402

fallos = []


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


BANCO = {"codigo": "1-1-1-02-021", "nombre": "BANCO", "cuenta": "BANCO"}
CH = {"codigo": "2-1-1-01-060", "nombre": "CHEQUES DIFERIDOS"}
PAGO = {"id": 9, "fecha": datetime.date(2026, 12, 9), "id_orden": 5, "clase": "proveedor", "nro_orden": "2612-00000034",
        "nro_pago": "2612-00000040", "pagos_orden": 1, "en_diario": 0}
CONTRA = [{"id_pago": 9, "codigo": "2-1-1-01-010", "nombre": "PROVEEDORES", "importe": D(x), "quien": "ACME",
           "item": "ACME", "origen": "rubro"} for x in ("1000.00", "550.00")]
INSTR = [{"id_pago": 9, "tipo": "transferencia", "importe": D("500.00"), "nro_cheque": None, "fecha_cheque": None, **BANCO},
         {"id_pago": 9, "tipo": "cheque", "importe": D("400.00"), "nro_cheque": "101",
          "fecha_cheque": datetime.date(2026, 12, 31), **BANCO},
         {"id_pago": 9, "tipo": "cheque", "importe": D("600.00"), "nro_cheque": "102",
          "fecha_cheque": datetime.date(2027, 1, 30), **BANCO}]
RETS = [{"id_pago": 9, "tipo": "GANANCIAS", "importe": D("50.00"), "codigo": "2-1-4-01-090", "nombre": "RET"}]

print("Pago")
a, m = LT.armar_pago(PAGO, CONTRA, INSTR, RETS, [CH])
ok(a and a.cuadra and len(a.renglones) == 5, "cuadra: pasivo, banco, dos cheques y la retención")
ch = [r for r in a.renglones if r["codigo"] == CH["codigo"]]
ok([r["item"] for r in ch] == ["Ch101 Vto 31/12/2026- ACME", "Ch102 Vto 30/01/2027- ACME"], "un renglón por cheque")
ok([r["haber"] for r in a.renglones if r["codigo"] == BANCO["codigo"]] == [D("500.00")], "la transferencia, al banco")
a, m = LT.armar_pago(PAGO, CONTRA, INSTR, RETS, [])
ok(a.cuadra and not any(r["codigo"] == CH["codigo"] for r in a.renglones), "sin imputación: los cheques al banco")
a, m = LT.armar_pago({**PAGO, "fecha": datetime.date(2026, 11, 30)}, CONTRA, INSTR, RETS, [CH])
ok(a.cuadra and not any(r["codigo"] == CH["codigo"] for r in a.renglones), "pago anterior al 01/12/2026: al banco")
a, m = LT.armar_pago(PAGO, CONTRA, INSTR, RETS, [CH, BANCO])
ok(a is None and "Cheques propios" in m, "dos cuentas activas: se informa")
a, m = LT.armar_pago(PAGO, CONTRA, INSTR, [{**RETS[0], "codigo": None}], [CH])
ok(a is None and "retención GANANCIAS" in m, "retención sin cuenta: se informa")
a, m = LT.armar_pago({**PAGO, "pagos_orden": 2}, CONTRA, INSTR[:1], [], [CH])
ok(a.cuadra and a.total_debe == D("500.00"), "orden pagada en dos veces: cada pago cancela lo suyo")

print("Débito")
d = LT.armar_debito({"id": 3, "nro_cheque": "101", "importe": D("400"), "fecha_cheque": datetime.date(2026, 12, 31),
                     "fecha_debito": datetime.date(2027, 1, 4), "nro_orden": "34", "quien": "ACME", **BANCO}, CH)
ok(d.cuadra and d.renglones[0]["codigo"] == CH["codigo"] and d.renglones[0]["debe"] == D("400")
   and d.renglones[1]["codigo"] == BANCO["codigo"], "debe cheques, haber banco")
ok(d.id != LT.Asiento("OP", 3, d.fecha, "").id, "el Id no choca con el de un pago")

print("Pantalla y archivo")
import openpyxl  # noqa: E402
import exportar_contable_externo as EXT  # noqa: E402
from app import app  # noqa: E402
app.logger.setLevel(logging.CRITICAL)
a, _ = LT.armar_pago(PAGO, CONTRA, INSTR, RETS, [CH])
ws = openpyxl.load_workbook(EXT.construir_libro(LT.filas_externo([a, d]))).active
ok(ws.max_row == 8 and ws.cell(4, 5).value.strip() == "Ch101 Vto 31/12/2026- ACME", "el Excel externo")
with app.test_request_context("/contabilidad/libro_trabajo"):
    from flask import render_template
    hoy = datetime.date(2026, 12, 9)
    lt = {"asientos": [a, d], "en_diario": 2, "resumen": [{"nombre": "Pagos", "asientos": 1, "importe": D("1550")}],
          "avisos": [{"fecha": hoy, "detalle": "OP 1", "id_orden": 5, "motivo": "sin cuenta"}]}
    h = render_template("contabilidad/libro_trabajo.html", desde=hoy, hasta=hoy, lt=lt, solo=False, descuadrados=0,
                        listados=lt["asientos"], puede_orden=True)
    ok("Ch102 Vto 30/01/2027- ACME" in h and "Sin imputar" in h and "Débito cheque 101" in h, "con asientos")
    h = render_template("contabilidad/libro_trabajo.html", desde=None, hasta=None, lt=None, solo=False, descuadrados=0,
                        listados=[], puede_orden=True)
    ok("Elegí el rango" in h, "sin rango")

print(f"\n{len(fallos)} FALLA(S)" if fallos else "\nTodo OK")
sys.exit(1 if fallos else 0)
