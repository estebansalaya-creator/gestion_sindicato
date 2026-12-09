"""
Pruebas de Valores de Terceros y Cheques Emitidos (sin base): el aviso de
vencimiento de un valor, el estado calculado de un cheque y las tarjetas de
arriba de las dos pantallas.  python tests/test_valores_cheques.py

Además se probó de punta a punta contra una MariaDB (09/12/2026) con cuentas,
valores en cartera, depositados y anulados, un depósito, pagos con cheques (uno
anterior al corte, conciliados —uno contra un débito con otro número—, uno
anulado) y una extracción con dos cheques: las dos grillas, la ficha del valor,
el rechazo con el débito del extracto (conciliado en un grupo, con $ 0,50 de
diferencia), sin débito, con un débito de un período sin conciliación y a la
caja; los errores (en cartera, sin motivo, fecha futura o anterior al depósito,
destino banco, débito de otro importe); que el depósito de un valor rechazado y
un rechazo conciliado no se anulen; anular el rechazo (vuelve a depositado con
la cartera del depósito) y después el depósito (vuelve a cartera); el control
contra el libro; los permisos de cada pantalla y de las fichas que abren; y el
script del menú, dos veces.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SIND_SECRET_KEY", "x" * 40)
os.environ.setdefault("SIND_DB_USER", "prueba")
import cheques_emitidos as CH  # noqa: E402
import valores_terceros as VT  # noqa: E402

fallos = []


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


D = datetime.date
HOY = D(2026, 12, 9)
CORTE = D(2026, 11, 1)

print("Valores: el aviso")
ok(VT.aviso({"estado": "en_cartera", "dias": -1}) == "vencido", "en cartera y vencido")
ok(VT.aviso({"estado": "en_cartera", "dias": 0}) == "por_vencer", "vence hoy")
ok(VT.aviso({"estado": "en_cartera", "dias": VT.DIAS_AVISO}) == "por_vencer", "vence en la semana")
ok(VT.aviso({"estado": "en_cartera", "dias": VT.DIAS_AVISO + 1}) == "", "vence más adelante")
ok(VT.aviso({"estado": "depositado", "dias": -30}) == "", "un depositado no está vencido: está cobrado")
ok(VT.aviso({"estado": "en_cartera", "dias": None}) == "", "sin vencimiento, sin aviso")

vals = [{"estado": "en_cartera", "importe": 100, "dias": -2}, {"estado": "en_cartera", "importe": 50, "dias": 3},
        {"estado": "en_cartera", "importe": 25, "dias": 40}, {"estado": "depositado", "importe": 1000, "dias": -9}]
for v in vals:
    v["aviso"] = VT.aviso(v)
s = VT.situacion(vals)
ok((s["n"], s["importe"]) == (3, 175), f"en cartera: {s['n']} por {s['importe']}")
ok((s["vencidos"], s["imp_vencidos"], s["por_vencer"], s["imp_por_vencer"]) == (1, 100, 1, 50), "vencidos y por vencer")


def cheque(**kw):
    base = {"importe": "100.00", "anulado": 0, "id_conciliacion": None, "inicio_conc": None, "fecha_cheque": HOY,
            "ref_debito": None, "n_ext": 0, "cheque_numero": 9001, "id_pago": 1, "beneficiario": "PROV SA",
            "a_la_orden": None}
    base.update(kw)
    return CH.completar(base, CORTE, HOY)


print("Cheques: el estado")
ok(cheque(anulado=1, id_conciliacion=5)["estado"] == "anulado", "anulado gana")
r = cheque(id_conciliacion=5, ref_debito="00009001", n_ext=1, fecha_cheque=D(2026, 11, 20))
ok((r["estado"], r["debitado_por"], r["debito_otro_numero"]) == ("debitado", "conciliacion", False),
   "conciliado con el mismo número (ceros a la izquierda)")
ok(cheque(id_conciliacion=5, ref_debito="9999", n_ext=1)["debito_otro_numero"], "conciliado con otro número")
ok(not cheque(id_conciliacion=5, ref_debito="9999", n_ext=2)["debito_otro_numero"],
   "contra dos débitos no se compara el número")
r = cheque(fecha_cheque=D(2026, 10, 31))
ok((r["estado"], r["debitado_por"]) == ("debitado", "anterior"), "anterior al corte: debitado")
ok(cheque(fecha_cheque=D(2026, 11, 1))["estado"] == "pendiente", "el día del corte ya se concilia")
r = cheque(fecha_cheque=D(2026, 11, 20), inicio_conc=D(2026, 12, 1))
ok(r["estado"] == "debitado" and r["corte"] == D(2026, 12, 1),
   "una cuenta que se empezó a conciliar después: su primera conciliación es el corte")
r = CH.completar({"importe": 1, "anulado": 0, "id_conciliacion": None, "inicio_conc": None,
                  "fecha_cheque": D(2020, 1, 1), "id_pago": None, "a_la_orden": "Tesorero"}, None, HOY)
ok(r["estado"] == "pendiente" and r["origen"] == "extraccion" and r["quien"] == "Tesorero",
   "sin corte ni conciliaciones, todo pendiente; una extracción, a la orden de")

print("Cheques: el aviso y las tarjetas")
ok(cheque(fecha_cheque=D(2026, 12, 8))["aviso"] == "al_cobro", "fecha cumplida")
ok(cheque(fecha_cheque=HOY)["aviso"] == "semana", "hoy")
ok(cheque(fecha_cheque=D(2026, 12, 16))["aviso"] == "semana", "en 7 días")
ok(cheque(fecha_cheque=D(2026, 12, 17))["aviso"] == "", "en 8 días")
filas = [cheque(fecha_cheque=D(2026, 12, 1), importe=300), cheque(fecha_cheque=D(2026, 12, 12), importe=200),
         cheque(fecha_cheque=D(2027, 2, 18), importe=3000), cheque(anulado=1, importe=999),
         cheque(fecha_cheque=D(2026, 10, 1), importe=50)]
s = CH.situacion(filas)
ok((s["n"], s["importe"], s["ultimo"]) == (3, 3500, D(2027, 2, 18)), "pendientes, importe y el último")
ok((s["semana"], s["imp_semana"], s["al_cobro"], s["imp_al_cobro"]) == (1, 200, 1, 300), "semana y fecha cumplida")

print()
print(f"{len(fallos)} falla(s)" if fallos else "Todo bien.")
sys.exit(1 if fallos else 0)
