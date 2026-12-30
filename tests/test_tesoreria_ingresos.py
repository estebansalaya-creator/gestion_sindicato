"""
Panel de Ingresos (sin base): las cuentas del panel, los filtros y que las dos
pantallas se dibujen.  python tests/test_tesoreria_ingresos.py

El SQL (qué fecha le toca a cada cobro) se probó el 23/12/2026 contra la base:
de diciembre de 2025 en adelante, lo percibido con los cheques futuros suma lo
mismo que las órdenes de ingreso confirmadas.
"""
import datetime
import logging
import os
import sys
from decimal import Decimal as D

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SIND_SECRET_KEY", "x" * 40)
os.environ.setdefault("SIND_DB_USER", "prueba")
import tesoreria_ingresos as TI  # noqa: E402

fallos = []


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


F = datetime.date
HOY = F(2026, 12, 23)


def fila(fecha, motivo, importe, cuenta="BANCO"):
    ids = {"CUOTA SINDICAL": 27, "INGRESOS POR FISCALIZACION": 2, "YMCA": 29, "INTERESES GANADOS": 18}
    return {"fecha": fecha, "id_motivo": ids[motivo], "motivo": motivo, "id_cuenta": 3 if cuenta == "BANCO" else 8,
            "cuenta": cuenta, "importe": D(importe)}


print("Fechas y filtros")
ok(TI.mover_mes("2026-01", -1) == "2025-12" and TI.mover_mes("2026-12", 1) == "2027-01", "mover_mes cruza el año")
ok(TI.ultimo_dia("2028-02") == F(2028, 2, 29), "último día de febrero bisiesto")
ok(TI.mismo_dia(F(2026, 12, 31), -1) == F(2026, 11, 30), "el 31 se compara con el 30")
f = TI.leer_filtros({}, HOY)
ok((f["mes_desde"], f["mes_hasta"], len(f["meses"])) == ("2026-01", "2026-12", 12), "por defecto, doce meses")
f = TI.leer_filtros({"mes_desde": "2027-02", "mes_hasta": "2026-11"}, HOY)
ok(f["meses"] == ["2026-11", "2026-12", "2027-01", "2027-02"], "dados vuelta y a futuro")
f = TI.leer_filtros({"mes_desde": "2010-01", "motivo": "x", "cuenta": "8"}, HOY)
ok(len(f["meses"]) == TI.MAX_MESES and f["recortado"] and f["motivo"] is None and f["cuenta"] == 8,
   "tope de meses y filtros inválidos")
ok(TI.serie_de("INTERESES POR FISCALIZACION") == "fisca" and TI.serie_de("INTERESES GANADOS") == "otros"
   and TI.serie_de(None) == "otros", "series")

print("Panel")
f = TI.leer_filtros({"mes_desde": "2026-11"}, HOY)
FILAS = [
    fila(F(2025, 12, 10), "CUOTA SINDICAL", "80"), fila(F(2025, 12, 30), "CUOTA SINDICAL", "999"),
    fila(F(2026, 11, 5), "CUOTA SINDICAL", "100"), fila(F(2026, 11, 28), "INTERESES GANADOS", "50"),
    fila(F(2026, 12, 5), "CUOTA SINDICAL", "120"), fila(F(2026, 12, 9), "YMCA", "30"),
    fila(F(2026, 12, 31), "INGRESOS POR FISCALIZACION", "70", "CARTERA"),
]
p = TI.armar(FILAS, f, HOY)
ok(p["total"] == D(370) and [m["total"] for m in p["meses"]] == [D(150), D(220)], "total y por mes, sin lo de afuera")
ok(p["este_mes"] == D(150) and p["por_vencer"] == D(70), "hasta hoy no cuenta el cheque que vence el 31")
ok(p["mes_anterior"]["importe"] == D(100) and p["mes_anterior"]["variacion"] == D(50), "mismos días del mes anterior")
ok(p["anio_anterior"]["importe"] == D(80), "mismos días del año anterior")
ok(p["promedio"] == D(150) and p["cerrados"] == 1, "el promedio no usa el mes en curso")
ok([m["id"] for m in p["motivos"]] == [27, 2, 18, 29], "conceptos: cuota, fiscalización y el resto por importe")
ok(all(sum(m[s] for s, _ in TI.SERIES) == m["total"] == sum(m["motivos"].values()) for m in p["meses"]),
   "las series y los conceptos suman el mes")
ok(sum(c["importe"] for c in p["cuentas"]) == p["total"], "las cuentas suman el total")
vacio = TI.armar([], f, HOY)
ok(vacio["total"] == 0 and vacio["mes_anterior"]["variacion"] is None, "sin datos no divide por cero")

print("Contra el extracto")
SC = {"fecha": F(2026, 12, 15), "id_motivo": TI.ID_SIN_COMPROBANTE, "motivo": TI.SIN_COMPROBANTE, "id_cuenta": 3,
      "cuenta": "BANCO", "importe": D(20)}
DEP = {"fecha": F(2026, 12, 10), "id_cuenta": 3, "cuenta": "BANCO", "id_valor": 4, "nro_cheque": "159", "importe": D(40),
       "id_movimiento": 7, "acreditado": None, "razon_social": "ACME", "recibo": "X 1", "nro_orden": "1", "concepto": "Cuota"}
ing = [fila(F(2026, 12, 5), "CUOTA SINDICAL", "100"), fila(F(2026, 12, 10), "CUOTA SINDICAL", "40"), SC]
b = TI.comparar_extracto(ing, [DEP], [{"id_cuenta": 3, "cuenta": "BANCO", "tipo": t, "importe": D(i)}
                                      for t, i in (("ingreso", 160), ("pase", 500), ("excepcion", 9), ("gasto", 1))])
ok(len(b) == 1 and (b[0]["recibos"], b[0]["depositos"], b[0]["sin_comprobante"]) == (100, 40, 20), "cada ingreso en su renglón")
ok(b[0]["extracto"] == 670 and b[0]["diferencia"] == 0, "extracto = ingresos + lo que no es ingreso")
ok(TI.comparar_extracto(ing[:2], [DEP], [{"id_cuenta": 3, "cuenta": "B", "tipo": "ingreso", "importe": D(160)}])[0]["diferencia"]
   == 20, "un crédito sin explicar queda como diferencia")
b2 = TI.comparar_extracto(ing[:1], [], [{"id_cuenta": 3, "cuenta": "B", "tipo": "ingreso", "importe": D(130)}],
                          [{"id_cuenta": 3, "importe": D(30)}, {"id_cuenta": 9, "importe": D(5)}])
ok(b2[0]["excepcion"] == 30 and b2[0]["diferencia"] == 0, "un cheque acreditado y rechazado va en rechazos")
ok(TI.sin_comprobante(None, {"motivo": None, "cuenta": None}, F(2026, 11, 1), F(2026, 11, 30)) == [], "solo en su mes")

print("Pantallas")
from flask import render_template  # noqa: E402
from app import app  # noqa: E402
app.logger.setLevel(logging.CRITICAL)
CAT = {"cat_motivos": [{"id": 27, "nombre": "Cuota sindical"}], "cat_cuentas": [{"id": 3, "nombre": "BANCO"}]}
with app.test_request_context("/tesoreria/ingresos"):
    base = {"f": f, "hoy": HOY, "max_meses": 36, "con_filtros": True, "puede_recibos": True, "puede_valores": True, "puede_mov": True, "depositos": [DEP], "bancos": b,
            "total_depositos": D(40), **CAT}
    emp = [{"cuit": "30707001786", "razon_social": "ACME", "importe": D("100"), "recibos": 2, "meses": 1,
            "ultima": F(2026, 12, 5)}]
    h = render_template("tesoreria/ingresos.html", p=p, empleadores=emp, total_empleadores=D(100),
                        repetidos=[{"nro": "123", "importe": D(10), "recibos": "X 1 y X 2"}],
                        otros_desde=F(2026, 12, 1), **base)
    ok("+50,0%" in h and "Cheque 123" in h and "mes=2026-12&amp;motivo=27" in h and "1 de 2" in h, "con datos")
    ok("Cada cuenta bancaria contra su extracto" in h and "/tesoreria/movimiento/7" in h and "Sin conciliar" in h,
       "extracto y depósitos")
    tabla = h[h.index('id="tbl-meses"'):]
    ok(tabla.index(">2026-11</th>") < tabla.index(">2026-12</th>") and '<td class="td-fuerte">Cuota sindical</td>' in tabla,
       "un concepto por fila y los meses en columnas")
    h = render_template("tesoreria/ingresos.html", p=vacio, empleadores=[], total_empleadores=D(0), repetidos=[],
                        otros_desde=None, **base)
    ok("No hay ingresos en el período" in h, "sin datos")
    fd = {"fecha": F(2026, 12, 31), "id_orden": 9, "id_valor": 4, "fecha_recibo": F(2026, 12, 16), "nro_orden": "2612-1",
          "id_talonario": 1, "recibo": "X 0001-00000002", "cuit": "20045150772", "razon_social": "ACME",
          "concepto": "Cuota sindical", "cuenta": "CARTERA", "nro_cheque": "159", "importe": D("217000")}
    h = render_template("tesoreria/ingresos_detalle.html", filas=[fd, {**fd, "id_valor": None, "id_talonario": None},
                                  {**fd, "id_orden": None, "id_valor": None, "id_talonario": None, "recibo": None,
                                   "nro_orden": None, "fecha_recibo": None, "id_cuenta": 3, "importe": D(0)}], puede_extracto=True,
                        f=f, mes="2026-12", hoy=HOY, total=D("434000"), puede_ficha=True, puede_ingreso=True,
                        puede_valores=True, **CAT)
    ok("Por vencer" in h and "/tesoreria/valores/4" in h and "/tesoreria/ingreso/9" in h and "434.000,00" in h
       and "Sin comprobante" in h and "/tesoreria/extractos?cuenta=3" in h, "detalle")

print(f"\n{len(fallos)} FALLA(S)" if fallos else "\nTodo OK")
sys.exit(1 if fallos else 0)
