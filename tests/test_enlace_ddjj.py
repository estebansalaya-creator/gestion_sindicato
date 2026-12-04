"""
test_enlace_ddjj.py — la cuota según la DDJJ de OSEDA en el enlace de la empresa
(fisca_liquidacion.liquidar_cuit, fisca_lsd.cuotas_empresa; pedido del
04/12/2026), con datos inventados: sin base ni red.

    python tests/test_enlace_ddjj.py
"""
from __future__ import annotations

import datetime
import os
import sys
from decimal import Decimal

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
for k in ("SIND_DB_USER", "SIND_DB_PASS", "SIND_SECRET_KEY"):
    os.environ.setdefault(k, "prueba")

import fisca_liquidacion as FL   # noqa: E402
import fisca_lsd as L            # noqa: E402

fallos = []
D = Decimal


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


CUIT, OTRO = "30000000007", "30111111118"


def titular(i, cuil, alta="2020-01-01", baja=None):
    return {"id_afiliado": i, "cuil": cuil, "apellido_nombres": f"AFILIADO {i}",
            "fecha_alta": datetime.date.fromisoformat(alta),
            "fecha_baja": datetime.date.fromisoformat(baja) if baja else None}


def relacion(cuil, cuit, desde="2020-01-01"):
    return {"cuil": cuil, "cuit_empleador": cuit, "estado": "activa",
            "fecha_inicio": datetime.date.fromisoformat(desde), "fecha_fin": None, "fecha_antiguedad": None}


PADRON = {
    "titulares": [titular(1, "20111111112"), titular(2, "27222222223"), titular(3, "20333333334"),
                  titular(4, "20444444445")],
    "relaciones": [relacion("20111111112", CUIT), relacion("27222222223", CUIT), relacion("20333333334", CUIT),
                   relacion("20444444445", OTRO)],
}


def ddjj(cuit, cuil, periodo, rem):
    return {"cuit": cuit, "cuil": cuil, "periodo": periodo, "rem5": D(rem)}


print("\nPeríodos del enlace")
p = FL.periodos_enlace(datetime.date(2026, 12, 4))
ok(len(p) == 12 and p[0] == "202512" and p[-1] == "202611", f"diciembre: {p[0]} a {p[-1]}")
p = FL.periodos_enlace(datetime.date(2027, 1, 31))
ok(p[0] == "202601" and p[-1] == "202612", f"enero: {p[0]} a {p[-1]}")
ok(FL.periodos_enlace(datetime.date(2026, 3, 1), meses=3) == ["202512", "202601", "202602"], "cruza el año")

print("\nLa DDJJ de un CUIT da lo mismo que la del período entero")
filas = [ddjj(CUIT, "20111111112", "202611", "1000000"), ddjj(CUIT, "27222222223", "202611", "800000.50"),
         ddjj(CUIT, "29999999990", "202611", "500000"),                 # no es afiliado
         ddjj(OTRO, "20444444445", "202611", "900000"), ddjj(OTRO, "20111111112", "202611", "100000")]
todo = FL.armar("202611", PADRON, filas, D("2.50"))
solo = FL.armar("202611", PADRON, [f for f in filas if f["cuit"] == CUIT], D("2.50"))
ok(solo[CUIT]["importe"] == todo[CUIT]["importe"] == D("45000.01"), f"importe {solo[CUIT]['importe']}")
ok([(l["cuil"], l["fuente"], l["cuota"]) for l in solo[CUIT]["lineas"]]
   == [(l["cuil"], l["fuente"], l["cuota"]) for l in todo[CUIT]["lineas"]], "los mismos renglones")
ok(solo[CUIT]["activos"] == 3 and solo[CUIT]["con_ddjj"] == 2 and solo[CUIT]["afiliados"] == 2,
   "3 activos, 2 con DDJJ, el tercero sin DDJJ en cero (sin escala)")

print("\n¿Hay que liquidar?")
e = solo[CUIT]
ya = {"estado": "vigente", "origen": "ddjj", "importe": D("45000.01"), "afiliados": 2, "afiliados_activos": 3,
      "activos_con_ddjj": 2}
ok(FL.hay_que_liquidar(None, e), "sin liquidación: sí")
ok(not FL.hay_que_liquidar(None, None), "sin liquidación y nada que liquidar: no")
ok(not FL.hay_que_liquidar(ya, e), "igual: no")
ok(FL.hay_que_liquidar(dict(ya, importe=D("45000.00")), e), "otro importe (DDJJ rectificada): sí")
ok(FL.hay_que_liquidar(dict(ya, activos_con_ddjj=1), e), "otros activos con DDJJ: sí")
ok(FL.hay_que_liquidar(dict(ya, origen="aeda"), e), "la de AEDA se reliquida: sí")
ok(FL.hay_que_liquidar(dict(ya, estado="anulada"), e), "anulada y ahora con base: sí")
ok(not FL.hay_que_liquidar(dict(ya, estado="anulada"), None), "anulada y sin base: no")
ok(FL.hay_que_liquidar(ya, None), "vigente y sin base: sí (se anula)")
ok(not FL.hay_que_liquidar(dict(ya, origen="lsd", importe=D("1")), e), "presentada por la empresa: nunca")


print("\nliquidar_cuit: qué meses liquida")


class CursorFalso:
    def __init__(self, existentes):
        self.existentes = existentes
        self.consultas = []

    def execute(self, sql, params=None):
        self.consultas.append((sql, params))

    def fetchall(self):
        return self.existentes


llamadas = []
orig = (FL.leer_padron, FL.leer_escalas, FL.parametros, FL.generar)
FL.leer_padron = lambda cur, desde, hasta: PADRON
FL.leer_escalas = lambda cur: []
FL.parametros = lambda cur: {"alicuota": D("2.50"), "dia_vto": 20}
FL.generar = lambda cur, periodo, id_usuario, calculo, solo_cuit=None, nota_extra=None: llamadas.append(
    (periodo, solo_cuit, calculo["empleadores"].get(solo_cuit, {}).get("importe"), nota_extra))
try:
    ddjj_cuit = [ddjj(CUIT, "20111111112", per, "1000000") for per in ("202609", "202610", "202611")]
    ddjj_cuit.append(ddjj(CUIT, "27222222223", "202611", "800000.50"))
    ddjj_cuit.append(ddjj(OTRO, "20444444445", "202611", "900000"))          # de otro CUIT: no cuenta
    ddjj_cuit.append(ddjj(CUIT, "20111111112", "202501", "1000000"))         # fuera de los períodos
    existentes = [
        {"id": 1, "periodo": "202609", "origen": "ddjj", "estado": "vigente", "importe": D("25000.00"),
         "afiliados": 1, "afiliados_activos": 3, "activos_con_ddjj": 1},     # igual
        {"id": 2, "periodo": "202610", "origen": "lsd", "estado": "vigente", "importe": D("1.00"),
         "afiliados": 1, "afiliados_activos": 3, "activos_con_ddjj": 1},     # presentada: no se toca
    ]
    cur = CursorFalso(existentes)
    r = FL.liquidar_cuit(cur, CUIT, periodos=FL.periodos_enlace(datetime.date(2026, 12, 4)),
                         ddjj=ddjj_cuit, nota="al entrar")
    ok(r["con_ddjj"] == ["202609", "202610", "202611"], f"meses con DDJJ: {r['con_ddjj']}")
    ok(r["iguales"] == ["202609"] and r["por_lsd"] == ["202610"] and r["liquidados"] == ["202611"],
       f"iguales {r['iguales']}, presentados {r['por_lsd']}, liquidados {r['liquidados']}")
    ok(llamadas == [("202611", CUIT, D("45000.01"), "al entrar")], f"generar solo ese CUIT: {llamadas}")
    ok("cuit = %s" in cur.consultas[0][0] and cur.consultas[0][1][0] == CUIT, "lee solo sus liquidaciones")

    llamadas.clear()
    r = FL.liquidar_cuit(CursorFalso([]), CUIT, periodos=["202611"], ddjj=[ddjj(OTRO, "20444444445", "202611", "1")])
    ok(r["con_ddjj"] == [] and not llamadas, "sin DDJJ propia no toca nada")
finally:
    FL.leer_padron, FL.leer_escalas, FL.parametros, FL.generar = orig


print("\nEl estado de la cuota para la empresa")
HOY = datetime.date(2026, 12, 4)


def c(importe, aplicado, vto):
    return {"importe": D(importe), "aplicado": D(aplicado), "saldo": D(importe) - D(aplicado),
            "vencimiento": datetime.date.fromisoformat(vto) if vto else None}


ok(L.estado_cuota(c("100", "100", "2026-11-12"), HOY) == ("Pagada", "ok"), "pagada")
ok(L.estado_cuota(c("100", "99.995", "2026-11-12"), HOY) == ("Pagada", "ok"), "pagada al centavo")
ok(L.estado_cuota(c("0", "0", "2026-11-12"), HOY) == ("Sin cuota", "neutro"), "en cero")
ok(L.estado_cuota(c("100", "0", "2026-12-11"), HOY) == ("A pagar", "info"), "no venció")
ok(L.estado_cuota(c("100", "0", "2026-12-03"), HOY) == ("Vencida", "danger"), "vencida")
ok(L.estado_cuota(c("100", "40", "2026-12-11"), HOY) == ("Pago parcial", "warn"), "pago parcial")
ok(L.estado_cuota(c("100", "40", "2026-11-11"), HOY) == ("Pago parcial, vencida", "danger"), "pago parcial vencida")
ok(L.estado_cuota(c("100", "120", "2026-11-11"), HOY) == ("Pagada", "ok"), "pagó de más")

print("\n" + ("Todo bien." if not fallos else f"{len(fallos)} falla(s): " + "; ".join(fallos)))
sys.exit(1 if fallos else 0)
