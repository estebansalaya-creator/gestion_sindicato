"""
Pruebas del Mayor, los balances, las anulaciones, los asientos automáticos y
el RECPAM (sin base): las cuentas de balances.py, asientos_automaticos.py y
ajuste_inflacion.py, y que las pantallas se dibujen.
python tests/test_contabilidad_informes.py

Además se probó de punta a punta contra una MariaDB con las tablas de
contabilidad (08/12/2026): tres ejercicios sin aperturas (como lo de AEDA),
anulación, cierre con c_cierres y c_balance_general, plantillas, índices
desde un CSV, RECPAM y todas las pantallas y exportaciones.
"""
import datetime
import logging
import os
import sys
from decimal import Decimal as D

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SIND_SECRET_KEY", "x" * 40)
os.environ.setdefault("SIND_DB_USER", "prueba")
import ajuste_inflacion as AI  # noqa: E402
import asientos as A  # noqa: E402
import asientos_automaticos as AA  # noqa: E402
import balances as B  # noqa: E402

fallos = []


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


def cta(i, cod, nombre, padre, nivel, clase, corriente=1, mov=1):
    return i, {"id_cuenta": i, "codigo": cod, "nombre": nombre, "id_cuenta_padre": padre, "nivel": nivel,
               "clase": clase, "corriente": corriente, "es_monetario": 0, "permite_movimiento": mov,
               "clasificacion": {1: "ACTIVO", 2: "PASIVO", 3: "PATRIMONIO NETO", 4: "INGRESOS", 5: "EGRESOS"}[clase],
               "tipo": None}


PLAN = dict([cta(1, "1-0-0-00-000", "ACTIVO", None, 1, 1, mov=0), cta(2, "1-1-0-00-000", "ACTIVO CORRIENTE", 1, 2, 1, mov=0),
             cta(3, "1-1-1-00-000", "DISPONIBILIDADES", 2, 3, 1, mov=0), cta(6, "1-1-1-02-000", "BANCOS", 3, 4, 1, mov=0),
             cta(7, "1-1-1-02-020", "BANCO", 6, 5, 1), cta(33, "1-2-0-00-000", "ACTIVO NO CORRIENTE", 1, 2, 1, 0, 0),
             cta(34, "1-2-1-00-000", "BIENES DE USO", 33, 3, 1, 0, 0), cta(39, "1-2-1-00-030", "MUEBLES", 34, 5, 1, 0),
             cta(75, "3-0-0-00-000", "PATRIMONIO NETO", None, 1, 3, mov=0),
             cta(76, "3-1-0-00-000", "CAPITAL SOCIAL", 75, 2, 3, mov=0), cta(77, "3-1-1-00-010", "CAPITAL", 76, 5, 3),
             cta(87, "4-0-0-00-000", "INGRESOS", None, 1, 4, mov=0), cta(88, "4-1-0-00-000", "VENTAS", 87, 2, 4, mov=0),
             cta(89, "4-1-0-01-000", "SERVICIOS", 88, 4, 4, mov=0), cta(90, "4-1-0-01-010", "CUOTA", 89, 5, 4),
             cta(99, "5-0-0-00-000", "EGRESOS", None, 1, 5, mov=0), cta(100, "5-2-0-00-020", "SUELDOS", 99, 5, 5)])

print("Rubros y secciones")
ok(B.rubro(PLAN, 7, 3)["codigo"] == "1-1-1-00-000", "banco → DISPONIBILIDADES (nivel 3)")
ok(B.rubro(PLAN, 77, 3)["codigo"] == "3-1-0-00-000", "capital → CAPITAL SOCIAL (no hay título de nivel 3)")
ok(B.rubro(PLAN, 90, 2)["codigo"] == "4-1-0-00-000", "cuota → VENTAS")
ok(B.rubro(PLAN, 100, 2)["codigo"] == "5-0-0-00-000", "sueldos cuelga de la clase")
ok(B.seccion(1, 1) == "activo_corriente" and B.seccion(1, 0) == "activo_no_corriente"
   and B.seccion(2, 0) == "pasivo_no_corriente" and B.seccion(3, 1) == "patrimonio" and B.seccion(4, 1) is None,
   "secciones del balance")
ok(B.saldo_natural(1, D("10")) == D("10") and B.saldo_natural(4, D("-10")) == D("10"), "saldo con el signo de la clase")

print("Rango de períodos")
pers = [{"id_periodo": i, "nombre": f"M{i}", "fecha_inicio": datetime.date(2026, i, 1),
         "fecha_fin": datetime.date(2026, i, 28)} for i in range(1, 13)]
r = B.rango(pers, "", "", datetime.date(2026, 3, 10))
ok(r["desde"] == datetime.date(2026, 1, 1) and r["hasta"] == datetime.date(2026, 3, 28), "por defecto: del 1.° al de hoy")
r = B.rango(pers, "", "", datetime.date(2026, 3, 10), "periodo")
ok(r["desde"] == datetime.date(2026, 3, 1), "el Mayor: el período de hoy")
r = B.rango(pers, "5", "2", datetime.date(2026, 3, 10))
ok(r["desde"] == datetime.date(2026, 2, 1) and r["hasta"] == datetime.date(2026, 5, 28), "al revés se dan vuelta")
r = B.rango(pers, "", "", datetime.date(2027, 3, 10))
ok(r["hasta"] == datetime.date(2026, 12, 28), "hoy fuera del ejercicio: hasta el último")

print("Mayor")
movs = [{"id_cuenta": 7, "id_asiento": 1, "numero": 1, "fecha": datetime.date(2026, 3, 2), "tipo": "operacion",
          "descripcion": "x", "referencia": None, "detalle": None, "debe": D("100"), "haber": D("0")},
         {"id_cuenta": 7, "id_asiento": 2, "numero": 2, "fecha": datetime.date(2026, 3, 5), "tipo": "operacion",
          "descripcion": "y", "referencia": None, "detalle": None, "debe": D("0"), "haber": D("30")}]
m = B.armar_mayor(PLAN, {7: D("500"), 77: D("-500"), 90: D("0")}, movs)
ok([c["codigo"] for c in m["cuentas"]] == ["1-1-1-02-020", "3-1-1-00-010"], "con movimientos o saldo, por código")
b = m["cuentas"][0]
ok(b["anterior"] == D("500") and [x["saldo"] for x in b["movimientos"]] == [D("600"), D("570")] and b["saldo"] == D("570"),
   "saldo corrido desde el anterior")
m = B.armar_mayor(PLAN, {7: D("500"), 77: D("-500")}, [], cuenta=77)
ok([c["id_cuenta"] for c in m["cuentas"]] == [77], "una sola cuenta")

print("Sumas y saldos")
s = B.armar_sumas_y_saldos(PLAN, {7: D("500"), 77: D("-400")}, D("-100"),
                           {7: (D("70"), D("20")), 90: (D("0"), D("70")), 100: (D("20"), D("0"))})
ok(s["tot"]["cuadra"] and s["tot"]["anterior"] == 0, "cuadra con el renglón de resultados anteriores")
ok(any(f["nombre"] == B.RENGLON_ANTERIORES for f in s["filas"]), "renglón de resultados anteriores")
banco = next(f for f in s["filas"] if f["id_cuenta"] == 7)
ok(banco["deudor"] == D("550") and banco["acreedor"] == 0, "saldo final del banco")
ok([g["clase"] for g in s["grupos"]] == [1, 3, 4, 5], "grupos por clase")

print("Estado de resultados")
er = B.armar_estado(PLAN, {90: (D("5"), D("1005")), 100: (D("300"), D("0"))})
ok(er["ingresos"] == D("1000") and er["egresos"] == D("300") and er["resultado"] == D("700"), "1000 − 300")
ok(er["lados"][0]["rubros"][0]["nombre"].startswith("4-1-0-00-000"), "por rubro")

print("Balance general")
bg = B.armar_balance(PLAN, {7: (D("1500"), D("300")), 39: (D("100"), D("0")), 77: (D("0"), D("1000"))}, D("200"),
                     D("100"))
ok(bg["activo"] == D("1300") and bg["pasivo_pn"] == D("1300") and bg["diferencia"] == 0, "cuadra")
res = next(x for x in bg["secciones"] if x["clave"] == "resultado_ejercicio")
ok([f["nombre"] for f in res["rubros"][0]["filas"]] == [B.RENGLON_ANTERIORES, "Resultado del ejercicio"],
   "resultados: anteriores y del ejercicio")

print("Anulación")
ok(A.impedimentos({"estado": "confirmado", "estado_periodo": "abierto"}) == [], "confirmado en período abierto: se puede")
ok(A.impedimentos({"estado": "borrador", "estado_periodo": "abierto"}), "borrador: no")
ok("cerrado" in A.impedimentos({"estado": "confirmado", "estado_periodo": "cerrado", "periodo": "Mayo"})[0],
   "período cerrado: no")

print("Asientos automáticos")
cuentas = {7: {"id_cuenta": 7, "codigo": "1", "nombre": "B", "permite_movimiento": 1},
           3: {"id_cuenta": 3, "codigo": "1-1-1", "nombre": "T", "permite_movimiento": 0},
           100: {"id_cuenta": 100, "codigo": "5", "nombre": "S", "permite_movimiento": 1}}
cab, lin, err = AA.validar({"nombre": " Amortización ", "tipo_asiento": "x", "activo": "1"},
                           [{"id_cuenta": "100", "tipo_importe": "fijo", "lado": "debe", "importe_fijo": "1.000,50"},
                            {"id_cuenta": "7", "tipo_importe": "porcentaje", "lado": "haber", "porcentaje": "2,5",
                             "id_cuenta_base": "100"},
                            {"id_cuenta": "", "tipo_importe": "manual"}], cuentas)
ok(not err and len(lin) == 2 and cab["nombre"] == "Amortización" and cab["tipo_asiento"] == "ajuste", "valida")
ok(lin[0]["importe_fijo"] == D("1000.50") and lin[1]["porcentaje"] == D("2.5"), "importes leídos")
_, _, err = AA.validar({"nombre": "x"}, [{"id_cuenta": "3"}, {"id_cuenta": "7", "tipo_importe": "porcentaje"}], cuentas)
ok(len(err) == 2, "un título y un % sin cuenta base")
rs, av = AA.renglones([{"id_linea_auto": 1, "id_cuenta": 100, "tipo_importe": "porcentaje", "porcentaje": D("10"),
                        "id_cuenta_base": 7, "lado": "debe"},
                       {"id_linea_auto": 2, "id_cuenta": 7, "tipo_importe": "manual", "lado": "auto"},
                       {"id_linea_auto": 3, "id_cuenta": 7, "tipo_importe": "fijo", "importe_fijo": 0, "lado": "haber"}],
                      {7: D("-5000")}, {"2": "-500"})
ok(rs[0]["debe"] == D("500") and rs[1]["haber"] == D("500") and len(rs) == 2 and av, "porcentaje, signo y el cero")

print("Índices")
for t, esp in (("7864,1257", "7864.1257"), ("7.864,12", "7864.12"), ("1061.820", "1061.82"), (1020.5, "1020.5")):
    ok(AI.leer_valor(t) == D(esp), f"{t!r} → {esp}")
ok(AI.leer_valor("0") is None and AI.leer_valor("x") is None, "cero o texto: no")
pers2 = [{"id_periodo": 1, "nombre": "Enero 2026", "fecha_inicio": datetime.date(2026, 1, 1),
          "fecha_fin": datetime.date(2026, 1, 31)}]
ok(all(AI.periodo_de(x, pers2) for x in ("2026-01-15", "15/01/2026", "2026-01", "enero 2026",
                                         datetime.datetime(2026, 1, 1))), "el período por fecha, mes o nombre")
filas = AI.leer_archivo("x.csv", "# comentario\nperiodo,valor\n2026-01,100\n".encode())
ok(filas == [{"fecha": "2026-01", "valor": "100", "_fila": 2}], "lee el archivo (salta comentarios)")

print("RECPAM")
p3 = [{"id_periodo": i, "nombre": f"M{i}", "fecha_inicio": datetime.date(2026, i, 1),
       "fecha_fin": datetime.date(2026, i, 28)} for i in (1, 2, 3)]
c = AI.calcular(p3, {1: 0, 2: 1, 3: 2}, {0: D("100"), 1: D("102"), 3: D("110")},
                {1: D("1000"), 2: D("-1000"), 3: D("500")})
ok(c["filas"][0]["recpam"] == D("-20.00"), "activo monetario con inflación: pérdida")
ok(c["filas"][1]["recpam"] is None and c["filas"][2]["recpam"] is None and c["sin_indice"] == 2, "falta un índice")
r = AI.renglones_recpam(D("-20"), 140, 78, "x")
ok(r[0]["id_cuenta"] == 140 and r[0]["debe"] == D("20") and r[1]["haber"] == D("20"), "pérdida al debe del RECPAM")
r = AI.renglones_recpam(D("20"), 140, 78, "x")
ok(r[1]["id_cuenta"] == 140 and r[1]["haber"] == D("20"), "ganancia al haber")

print("Pantallas")
import app as aplicacion  # noqa: E402
app = aplicacion.app
app.logger.setLevel(logging.CRITICAL)
hoy = datetime.date(2026, 3, 10)
ej = {"id_ejercicio": 1, "nombre": "Ejercicio 2026", "fecha_inicio": datetime.date(2026, 1, 1),
      "fecha_fin": datetime.date(2026, 12, 31), "estado": "abierto", "activo": 1, "resultado_ejercicio": None,
      "fecha_cierre_real": None}
ctx = {"ej": ej, "periodos": pers, **B.rango(pers, "", "", hoy), "ejercicios": [ej]}
with app.test_request_context("/contabilidad/mayor"):
    from flask import render_template
    from contabilidad_informes import saldo_txt
    h = render_template("contabilidad/mayor.html", c=ctx, m={**B.armar_mayor(PLAN, {7: D("500")}, movs[:1]),
                                                         "excedido": False}, titulo="t", cuentas=[], cuenta=None, cod_desde="",
        cod_hasta="", saldo_txt=saldo_txt, tipos=A.TIPOS_TXT, args={"ejercicio": 1}, puede_diario=True)
    ok("600,00 D" in h and "Saldo anterior" in h, "Libro Mayor")
    h = render_template("contabilidad/sumas_saldos.html", c=ctx, b=s, titulo="t", clases=[], clase=None,
                        args={"ejercicio": 1}, puede_mayor=True)
    ok("Cuadra" in h and B.RENGLON_ANTERIORES in h, "Sumas y Saldos")
    h = render_template("contabilidad/estado_resultados.html", c=ctx, er=er, titulo="t", args={}, puede_mayor=True)
    ok("Ganancia" in h and "700,00" in h, "Estado de Resultados")
    h = render_template("contabilidad/balance_general.html", c=ctx, bg=bg, titulo="t", args={}, secciones=B.SECCIONES,
                        puede_mayor=True, puede_ej=True)
    ok("1.300,00" in h and "Resultado del ejercicio" in h, "Balance General")
    h = render_template("contabilidad/anulaciones.html", filas=[{"id_asiento": 1, "numero": 1, "fecha": hoy,
                        "periodo": "Marzo", "descripcion": "x", "tipo": "operacion", "referencia": None, "total": 1,
                        "impedimentos": []}], excedido=False, tope=500, f={"ejercicio": "1", "periodo": "", "q": "",
                        "desde": "", "hasta": ""}, ejercicios=[ej], periodos=[], anulados=[], tipos=A.TIPOS_TXT,
                        anulables=1)
    ok("modal-anular" in h and "abrirAnular" in h, "Anulaciones")
    h = render_template("contabilidad/automaticos.html", plantillas=[], cuentas=[], editar=None, nuevo=True,
                        lineas=[{}, {}], generar=None, periodos=[], per_sug=None, tipos=A.TIPOS_TXT,
                        frecuencias=AA.FRECUENCIAS, tipos_importe=AA.TIPOS_IMPORTE, lados=AA.LADOS, puede_carga=True)
    ok(h.count('name="l_id_cuenta"') == 3, "Asientos Automáticos: dos renglones y el modelo")
    h = render_template("contabilidad/indices.html", indices=[{"id_indice": 1, "nombre": "IPC", "activo": 1,
                        "valores": 1, "descripcion": ""}], sel={"id_indice": 1, "nombre": "IPC"}, ej=ej,
                        ejercicios=[ej], valores=[{"id_periodo": 1, "nombre": "Enero 2026", "id_indice_periodo": 3,
                        "valor_indice": D("7864.1257"), "variacion_pct": D("2.5")}], editar=None, nuevo=False,
                        serie=AI.SERIE_INDEC)
    ok("7864,1257" in h and "2,50 %" in h, "Índices")
    h = render_template("contabilidad/recpam.html", ej=ej, ejercicios=[ej], indices=[{"id_indice": 1, "nombre": "IPC"}],
                        ind={"id_indice": 1, "nombre": "IPC"}, calc={**c, "filas": [{**f, "estado": "abierto"}
                                                                                   for f in c["filas"]]},
                        cuentas=[], cta_recpam=140, cta_contra=78, monetarias=5, puede_carga=True, puede_ind=True)
    ok("-20,00" in h and "falta" in h, "RECPAM")

print()
if fallos:
    print(f"{len(fallos)} FALLA(S)")
    sys.exit(1)
print("Todo OK")
