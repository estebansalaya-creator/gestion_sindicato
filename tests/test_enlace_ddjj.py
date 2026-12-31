"""
test_enlace_ddjj.py — la cuota del mes en el enlace de la empresa (pedido del
04/12/2026): la liquidación con la DDJJ de OSEDA y las cuotas que carga la
empresa (fisca_liquidacion.armar / liquidar_cuit / hay_que_liquidar) y la
grilla del portal (fisca_lsd.renglones_grilla, cuotas_del_archivo,
estado_cuota). Con datos inventados: sin base ni red.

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
F = datetime.date.fromisoformat


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


CUIT, OTRO = "30000000007", "30111111118"
A, B, C, X = "20111111112", "27222222223", "20333333334", "20444444445"
NUEVA = "20555555556"          # un alta que informó la empresa y no está en el padrón


def titular(i, cuil, alta="2020-01-01", baja=None):
    return {"id_afiliado": i, "cuil": cuil, "apellido_nombres": f"AFILIADO {i}",
            "fecha_alta": F(alta), "fecha_baja": F(baja) if baja else None}


def relacion(cuil, cuit, desde="2020-01-01"):
    return {"cuil": cuil, "cuit_empleador": cuit, "estado": "activa",
            "fecha_inicio": F(desde), "fecha_fin": None, "fecha_antiguedad": None}


PADRON = {"titulares": [titular(1, A), titular(2, B), titular(3, C), titular(4, X)],
          "relaciones": [relacion(A, CUIT), relacion(B, CUIT), relacion(C, CUIT, "2015-03-01"), relacion(X, OTRO)]}
ESCALAS = [{"periodo_desde": "202501", "periodo_hasta": None, "antiguedad": n, "basico": D("1000000") + n * 10000,
            "almuerzo": D("0")} for n in range(0, 36)]


def ddjj(cuit, cuil, periodo, rem):
    return {"cuit": cuit, "cuil": cuil, "periodo": periodo, "rem5": D(rem)}


print("\nLa DDJJ de un CUIT da lo mismo que la del período entero")
filas = [ddjj(CUIT, A, "202611", "1000000"), ddjj(CUIT, B, "202611", "800000.50"),
         ddjj(CUIT, "29999999990", "202611", "500000"),                     # no es afiliado
         ddjj(OTRO, X, "202611", "900000"), ddjj(OTRO, A, "202611", "100000")]
todo = FL.armar("202611", PADRON, filas, D("2.50"))
solo = FL.armar("202611", PADRON, [f for f in filas if f["cuit"] == CUIT], D("2.50"))
ok(solo[CUIT]["importe"] == todo[CUIT]["importe"] == D("45000.01"), f"importe {solo[CUIT]['importe']}")
ok([(l["cuil"], l["fuente"], l["cuota"]) for l in solo[CUIT]["lineas"]]
   == [(l["cuil"], l["fuente"], l["cuota"]) for l in todo[CUIT]["lineas"]], "los mismos renglones")

print("\nLas cuotas que carga la empresa")
cargadas = {CUIT: {C: {"cuota": D("30000"), "nombre": None, "alta": None},        # no está en la DDJJ
                   A: {"cuota": D("1"), "nombre": None, "alta": None},            # está en la DDJJ: manda la DDJJ
                   NUEVA: {"cuota": D("12345.67"), "nombre": "NUEVO JUAN", "alta": F("2026-11-10")},
                   "20666666667": {"cuota": D("999"), "nombre": "TARDE", "alta": F("2026-12-02")},  # alta de diciembre
                   "20777777778": {"cuota": D("888"), "nombre": None, "alta": None}}}  # ni nómina ni alta
e = FL.armar("202611", PADRON, [f for f in filas if f["cuit"] == CUIT], D("2.50"), ESCALAS, cargadas)[CUIT]
por = {l["cuil"]: l for l in e["lineas"]}
ok(por[A]["fuente"] == "ddjj" and por[A]["cuota"] == D("25000.00"), "en la DDJJ: la DDJJ, aunque tenga una cuota cargada")
ok(por[C]["fuente"] == "manual" and por[C]["cuota"] == D("30000.00") and por[C]["remuneracion"] == D("1200000.00"),
   "fuera de la DDJJ: la cuota cargada, y la remuneración por la cuota")
ok(por[NUEVA]["fuente"] == "alta" and por[NUEVA]["cuota"] == D("12345.67") and por[NUEVA]["nombre"] == "NUEVO JUAN"
   and por[NUEVA]["id_afiliado"] is None, "el alta pendiente del mes, con su cuota")
ok("20666666667" not in por and "20777777778" not in por, "un alta de otro mes o un CUIL cualquiera no entran")
ok(e["importe"] == D("25000.00") + D("20000.01") + D("30000.00") + D("12345.67") and e["cargadas"] == 2
   and e["fuera_nomina"] == 0, f"total {e['importe']}, 2 cargadas, el alta no cuenta como fuera de nómina")
e2 = FL.armar("202611", PADRON, [f for f in filas if f["cuit"] == CUIT], D("2.50"), ESCALAS)[CUIT]
c2 = {l["cuil"]: l for l in e2["lineas"]}[C]
ok(c2["fuente"] == "escala" and c2["antiguedad"] == 11 and c2["cuota"] == D("27750.00"),
   "sin cuota cargada va la escala (11 años: 1.110.000 × 2,5 %)")
ok("Cuota(s) cargada(s)" in FL._nota(e, None).capitalize() or "cargada(s) por la empresa" in FL._nota(e, None),
   "la observación lo dice")
ok(FL.remuneracion_de_cuota(D("31250.51"), D("2.50")) == D("1250020.40") == L._remuneracion_de_cuota(D("31250.51"), D("2.50")),
   "remuneración de una cuota, al centavo (la misma en los dos módulos)")

print("\n¿Hay que liquidar?")
e = solo[CUIT]
ya = {"estado": "vigente", "origen": "ddjj", "importe": e["importe"], "afiliados": e["afiliados"],
      "afiliados_activos": e["activos"], "activos_con_ddjj": e["con_ddjj"]}
ok(FL.hay_que_liquidar(None, e), "sin liquidación: sí")
ok(not FL.hay_que_liquidar(None, None), "sin liquidación y nada que liquidar: no")
ok(not FL.hay_que_liquidar(ya, e), "igual: no")
ok(FL.hay_que_liquidar(dict(ya, importe=D("1")), e), "otro importe (DDJJ rectificada, cuota cargada): sí")
ok(FL.hay_que_liquidar(dict(ya, origen="aeda"), e), "la de AEDA se reliquida: sí")
ok(FL.hay_que_liquidar(dict(ya, estado="anulada"), e) and not FL.hay_que_liquidar(dict(ya, estado="anulada"), None),
   "anulada: sí si ahora hay base")
ok(FL.hay_que_liquidar(ya, None), "vigente y sin base: sí (se anula)")
ok(not FL.hay_que_liquidar(dict(ya, origen="lsd", importe=D("1")), e), "presentada con el archivo entero: nunca")
ok(not FL.hay_que_liquidar(dict(ya, origen="ajuste", importe=D("1")), None), "ajuste de saldo: nunca, aunque no haya base")


print("\nliquidar_cuit: qué meses liquida")


class CursorFalso:
    """Devuelve las liquidaciones o las cuotas cargadas según la consulta."""

    def __init__(self, existentes, cargadas_filas=()):
        self.existentes, self.cargadas_filas, self.ultima = existentes, list(cargadas_filas), ""
        self.consultas = []

    def execute(self, sql, params=None):
        self.ultima = sql
        self.consultas.append((sql, params))

    def fetchall(self):
        if "fisca_lsd_manual" in self.ultima:
            per = self.consultas[-1][1][0]
            return [f for f in self.cargadas_filas if f["periodo"] == per]
        if "fisca_cuotarecepcion" in self.ultima:
            return []                                       # sin planillas importadas
        return self.existentes


llamadas = []
orig = (FL.leer_padron, FL.leer_escalas, FL.parametros, FL.generar)
FL.leer_padron = lambda cur, desde, hasta: PADRON
FL.leer_escalas = lambda cur: []
FL.parametros = lambda cur: {"alicuota": D("2.50"), "dia_vto": 20}
FL.generar = lambda cur, periodo, id_usuario, calculo, solo_cuit=None, nota_extra=None: llamadas.append(
    (periodo, solo_cuit, calculo["empleadores"].get(solo_cuit, {}).get("importe"), nota_extra))
try:
    ddjj_cuit = [ddjj(CUIT, A, per, "1000000") for per in ("202609", "202610", "202611")]
    ddjj_cuit.append(ddjj(CUIT, B, "202611", "800000.50"))
    ddjj_cuit.append(ddjj(OTRO, X, "202611", "900000"))          # de otro CUIT: no cuenta
    existentes = [
        {"id": 1, "periodo": "202609", "origen": "ddjj", "estado": "vigente", "importe": D("25000.00"),
         "afiliados": 1, "afiliados_activos": 3, "activos_con_ddjj": 1},     # igual
        {"id": 2, "periodo": "202610", "origen": "lsd", "estado": "vigente", "importe": D("1.00"),
         "afiliados": 1, "afiliados_activos": 3, "activos_con_ddjj": 1},     # el archivo entero: no se toca
    ]
    cur = CursorFalso(existentes)
    r = FL.liquidar_cuit(cur, CUIT, ["202609", "202610", "202611"], ddjj=ddjj_cuit, nota="al entrar")
    ok(r["con_ddjj"] == ["202609", "202610", "202611"], f"meses con DDJJ: {r['con_ddjj']}")
    ok(r["iguales"] == ["202609"] and r["por_lsd"] == ["202610"] and r["liquidados"] == ["202611"],
       f"iguales {r['iguales']}, presentados {r['por_lsd']}, liquidados {r['liquidados']}")
    ok(llamadas == [("202611", CUIT, D("45000.01"), "al entrar")], f"generar solo ese CUIT: {llamadas}")

    llamadas.clear()
    r = FL.liquidar_cuit(CursorFalso([]), CUIT, ["202611"], ddjj=[ddjj(OTRO, X, "202611", "1")])
    ok(r["con_ddjj"] == [] and not llamadas, "sin DDJJ propia ni cuotas cargadas no toca nada")

    llamadas.clear()
    fila_c = {"periodo": "202611", "cuit": CUIT, "cuil": C, "cuota": D("30000"), "nombre": None, "alta": None}
    r = FL.liquidar_cuit(CursorFalso([], [fila_c]), CUIT, ["202611"], ddjj=[])
    ok(r["con_cargadas"] == ["202611"] and [x[:3] for x in llamadas] == [("202611", CUIT, D("30000.00"))],
       "sin DDJJ pero con cuotas cargadas: liquida con ellas (y la escala, si hay)")

    llamadas.clear()
    igual = [dict(existentes[0], periodo="202611", importe=D("45000.01"), afiliados=2, activos_con_ddjj=2)]
    r = FL.liquidar_cuit(CursorFalso(igual), CUIT, ["202611"], ddjj=ddjj_cuit, forzar=True)
    ok(r["liquidados"] == ["202611"], "con forzar, aunque dé lo mismo (al guardar lo cargado)")

    llamadas.clear()
    r = FL.liquidar_cuit(CursorFalso(igual), CUIT, ["202611"], ddjj=[], forzar=True)
    ok(r["liquidados"] == ["202611"], "con forzar, un mes liquidado sin DDJJ ni cargadas (borraron lo cargado)")
finally:
    FL.leer_padron, FL.leer_escalas, FL.parametros, FL.generar = orig


print("\nLa grilla del portal")
lineas = [{"cuil": A, "nombre": "ALFA", "fuente": "ddjj", "activo": True, "antiguedad": None, "cuota": D("25000")},
          {"cuil": B, "nombre": "BETA", "fuente": "escala", "activo": True, "antiguedad": 4, "cuota": D("26000")},
          {"cuil": C, "nombre": "GAMA", "fuente": "manual", "activo": True, "antiguedad": None, "cuota": D("30000")},
          {"cuil": X, "nombre": "DELTA", "fuente": "ddjj", "activo": False, "antiguedad": None, "cuota": D("5000")}]
cargadas_c = {C: {"cuota": D("30000"), "nombre": None, "alta": None}}
altas = {NUEVA: {"apellido_nombres": "NUEVO JUAN", "fecha": F("2026-11-10")},
         "20666666667": {"apellido_nombres": "TARDE", "fecha": F("2026-12-02")}}
nomina = [{"cuil": A, "apellido_nombres": "ALFA", "fecha_inicio": F("2020-01-01"), "baja_pendiente": None},
          {"cuil": B, "apellido_nombres": "BETA", "fecha_inicio": F("2020-01-01"),
           "baja_pendiente": {"fecha": F("2026-11-30")}},
          {"cuil": "20888888889", "apellido_nombres": "OMEGA", "fecha_inicio": F("2026-12-01"), "baja_pendiente": None}]
g = L.renglones_grilla(lineas, cargadas_c, altas, nomina, "202611")
por = {r["cuil"]: r for r in g}
ok([r["cuil"] for r in g][:3] == [B, C, NUEVA], "primero las que se cargan (por nombre), después el resto")
ok(not por[A]["editable"] and not por[X]["editable"], "las de la DDJJ no se cargan")
ok(por[B]["editable"] and por[B]["valor"] is None and por[B]["cuota"] is None and D("26000") not in por[B].values(),
   "la de la escala: vacía, sin ningún importe")
ok(L.cuota_informada(D("86000"), lineas) == D("60000"), "la cuota que ve la empresa no suma la escala")
ok(L.cuota_informada(D("26000"), [lineas[1]]) == 0 and L.cuota_informada(D("10000"), lineas) == 0,
   "todo por la escala: cero; nunca negativa")
ok(not L.cambio_la_cuota(D("60000"), D("86000"), D("60000")) and not L.cambio_la_cuota(D("86000"), D("86000"), D("60000"))
   and L.cambio_la_cuota(D("50000"), D("86000"), D("60000")), "cambió: contra lo informado o, en las viejas, el total")
ok(por[C]["editable"] and por[C]["valor"] == D("30000"), "la cargada: con su valor")
ok(por[NUEVA]["editable"] and por[NUEVA]["fuente"] == "alta" and por[NUEVA]["cuota"] == 0, "el alta del mes, para cargar")
ok("20666666667" not in por, "el alta de diciembre no es del mes")
ok(por["20888888889"]["fuente"] == "nuevo" and por["20888888889"]["cuota"] is None and not por["20888888889"]["editable"]
   and por["20888888889"]["en_nomina"], "el que empezó después: sin cuota, para poder informar la baja")
ok(por[A]["en_nomina"] and por[B]["baja_pendiente"] and not por[X]["en_nomina"], "la nómina de hoy y las bajas pendientes")
borrador = {B: {"cuota": D("31000")}, A: {"cuota": D("1")}, NUEVA: {"cuota": D("15000")}}
pb = {r["cuil"]: r for r in L.renglones_grilla(lineas, borrador, altas, nomina, "202611")}
ok(pb[B]["valor"] == D("31000") and pb[NUEVA]["valor"] == D("15000") and pb[A]["valor"] is None and pb[C]["valor"] is None,
   "con un borrador (completado con el archivo): sus valores en las casillas; en las de la DDJJ, nada")
g = L.renglones_grilla(lineas, cargadas_c, altas, nomina, "202611", solo_lectura=True)
ok(not any(r["editable"] for r in g), "presentada con el archivo entero: nada se carga")

print("\nEn cero, solo con la baja informada")
g = L.renglones_grilla(lineas, cargadas_c, altas, nomina, "202611")
cu = lambda cuotas: [r["cuil"] for r in L.sin_cuota(g, cuotas)]
ok(cu({}) == [B, C, NUEVA], "vacías sin baja: no se confirma (ni el alta sin cuota)")
ok(cu({B: D("0"), C: D("1"), NUEVA: D("1")}) == [B], "un 0 escrito sin baja tampoco vale")
ok(cu({B: D("5"), C: D("1"), NUEVA: D("1")}) == [], "todas cargadas: se confirma; el que empezó después no cuenta")
e = L.error_sin_cuota(L.sin_cuota(g, {C: D("1"), NUEVA: D("1")}), "202611").lista()
ok(len(e) == 2 and "BETA" in e[1] and "30/11/2026" in e[1], f"nombra al que falta: {e[1]}")
next(r for r in g if r["cuil"] == B)["baja_vale"] = F("2026-11-30")
ok(cu({C: D("1"), NUEVA: D("1")}) == [] and cu({B: D("0"), C: D("1"), NUEVA: D("1")}) == [], "con la baja: vacía o en 0")
g = L.renglones_grilla([dict(lineas[0], cuota=D("0"))], {}, {}, [], "202611")
ok([r["cuil"] for r in L.sin_cuota(g, {A: D("9")})] == [A], "en su DDJJ con cuota cero: también traba, y no se arregla a mano")

print("\nCompletar con el archivo")
lectura = {"trabajadores": [{"cuil": B, "f931": {"base_imponible_5": D("1234567.89")}},
                            {"cuil": A, "f931": {"base_imponible_5": D("999999")}},
                            {"cuil": "29999999990", "f931": {"base_imponible_5": D("5")}},
                            {"cuil": NUEVA, "f931": None}]}
ok(L.cuotas_del_archivo(lectura, {B, C, NUEVA}, D("2.50")) == {B: D("30864.20")},
   "solo los que se cargan y están en el archivo con registro 04: su Rem. 5 por la alícuota")

print("\nEl estado de la cuota para la empresa")
HOY = F("2026-12-04")


def c(importe, aplicado, vto):
    return {"importe": D(importe), "aplicado": D(aplicado), "saldo": D(importe) - D(aplicado),
            "vencimiento": F(vto) if vto else None}


ok(L.estado_cuota(c("100", "100", "2026-11-12"), HOY) == ("Pagada", "ok"), "pagada")
ok(L.estado_cuota(c("100", "99.995", "2026-11-12"), HOY) == ("Pagada", "ok"), "pagada al centavo")
ok(L.estado_cuota(c("0", "0", "2026-11-12"), HOY) == ("Sin cuota", "neutro"), "en cero")
ok(L.estado_cuota(c("100", "0", "2026-12-11"), HOY) == ("A pagar", "info"), "no venció")
ok(L.estado_cuota(c("100", "0", "2026-12-03"), HOY) == ("Vencida", "danger"), "vencida")
ok(L.estado_cuota(c("100", "40", "2026-12-11"), HOY) == ("Pago parcial", "warn"), "pago parcial")
ok(L.estado_cuota(c("100", "40", "2026-11-11"), HOY) == ("Pago parcial, vencida", "danger"), "pago parcial vencida")

print("\n" + ("Todo bien." if not fallos else f"{len(fallos)} falla(s): " + "; ".join(fallos)))
sys.exit(1 if fallos else 0)
