"""
test_fisca_acta_importes.py — el capital y los intereses del acta cargados a mano
(fisca_actas.acta_guardar), con datos inventados: sin base ni red.

    python tests/test_fisca_acta_importes.py
"""
from __future__ import annotations

import contextlib
import datetime
import os
import re
import sys
from decimal import Decimal

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
for k in ("SIND_DB_USER", "SIND_DB_PASS", "SIND_SECRET_KEY"):
    os.environ.setdefault(k, "prueba")

import app as APP                                        # noqa: E402
import fisca_actas as A                                  # noqa: E402
import institucion                                       # noqa: E402

fallos = []
D, F = Decimal, datetime.date
HOY = datetime.date.today()
CUIT = "30711111118"


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


def periodo(saldo="1000.00", s="90.00", p="10.00"):
    return {"id_liquidacion": 1, "periodo": "202604", "vencimiento": F(2026, 5, 11), "liquidado": D("1500"),
            "pagado_termino": D("0"), "pagado_tarde": D("500"), "saldo": D(saldo), "dias_mora": 100,
            "interes_saldo": D(s), "interes_pagos": D(p), "total": D(saldo) + D(s) + D(p), "pagos": [], "abierta": None}


def calculo(p):
    return {"periodos": [p], "afuera": [], "tasa_hoy": None,
            "totales": {k: p[k] for k in ("saldo", "interes_saldo", "interes_pagos", "total")}}


class Base:
    """La fila de fisca_acta; se deshace con rollback, como la transacción."""
    def __init__(self, columnas=True):
        self.columnas, self.fila, self.previa, self.calculos = columnas, None, None, 0
        self.calc = calculo(periodo())

    def cursor(self):
        return contextlib.nullcontext(self)

    def begin(self):
        self.commit()

    def commit(self):
        self.previa = dict(self.fila) if self.fila else None

    def rollback(self):
        self.fila = dict(self.previa) if self.previa else None

    lastrowid = 7

    def execute(self, sql, params=()):
        self.uno = None
        if "total_calculado'" in sql:
            self.uno = {"n": 1 if self.columnas else 0}
        elif "FROM fisca_fiscalizador" in sql:
            self.uno = {"id": 1, "apellido_nombres": "PRUEBA", "dni": "1", "activo": 1, "cargo": ""}
        elif sql.startswith("INSERT INTO fisca_acta ("):
            self.fila = dict(zip(re.findall(r"\w+", sql.split("(")[1]), params), id=7)
        elif sql.lstrip().startswith("UPDATE fisca_acta SET"):
            self.fila.update(zip(re.findall(r"(\w+) = %s", sql.split("WHERE")[0]), params))

    def fetchone(self):
        return self.uno

    def fetchall(self):
        return [self.uno] if self.uno else []


base = Base()


def _calcular(cur, *a, **k):
    base.calculos += 1
    return base.calc


def _leer(cur, id_acta, bloquear=False):
    f = base.fila
    return dict(f, periodos=[periodo()], pagos=[], acuerdos=[], acuerdo_vigente=None) if f else None


A.get_connection = lambda: contextlib.nullcontext(base)
A.calcular, A.leer_acta = _calcular, _leer
A.falta_esquema = lambda cur: False
A.acta_abierta = lambda cur, cuit: None
A.empresa = lambda cur, cuit: {"razon_social": "EMPRESA DE PRUEBA SA"}
A.parametros = lambda cur: {"plazo": 10, "lugar": "la sede"}
A.numero = lambda *a: "ACTA-2026-000007"
A.FI.tasas = lambda cur: []
A.FI.tasa_vigente = lambda t, f: None
A._guardia = lambda url: None
institucion.obtener = lambda: {"nombre": "Asociación de Prueba", "sigla": "AP", "cuit": "30500000007"}
institucion.ruta_logo = lambda d: None
A.puede = lambda url: True
APP.app.config["TESTING"] = True
c = APP.app.test_client()

FORM = {"cuit": CUIT, "fecha_acta": HOY.isoformat(), "fecha_calculo": HOY.isoformat(), "id_fiscalizador": "1",
        "con_pagos_tarde": "1", "periodo_desde": "", "periodo_hasta": ""}
VISTA = {"calc_fecha": HOY.isoformat(), "calc_desde": "", "calc_hasta": "", "calc_pagos": "1",
         "calc_deuda": "1.000,00", "calc_interes": "100,00"}


def guardar(**extra):
    with c.session_transaction() as s:
        s.pop("_flashes", None)
    r = c.post("/fiscalizacion/actas/guardar", data={**FORM, **extra})
    with c.session_transaction() as s:
        avisos = " | ".join(m for _, m in s.get("_flashes", []))
    assert r.status_code == 302, r.status
    return avisos


def dice(deuda, saldo, pagos, total, calc=("1000.00", "90.00", "10.00", "1100.00")):
    f = base.fila
    return ([f[k] for k in ("deuda", "interes_saldo", "interes_pagos", "total")] == [D(x) for x in (deuda, saldo, pagos, total)]
            and [f[k] for k in ("deuda_calculada", "interes_saldo_calculado", "interes_pagos_calculado", "total_calculado")]
            == [D(x) for x in calc])


print("Acta nueva")
guardar(**VISTA, deuda="1.000,00", interes="100,00")
ok(dice("1000", "90", "10", "1100"), "sin tocar nada: lo calculado, y queda guardado también como calculado")
base = Base()
guardar(**VISTA, deuda="800", interes="50,00")
ok(dice("800", "45", "5", "850"), "capital e interés a mano; el calculado queda aparte y el interés se parte igual")
base = Base()
base.calc = calculo(periodo("700.00", "63.00", "7.00"))
guardar(**VISTA, deuda="1.000,00", interes="20")
ok(dice("700", "18", "2", "720", ("700", "63", "7", "770")),
   "entró un pago mientras se cargaba: lo que no se tocó es lo calculado al guardar")
base = Base()
av = guardar(**{**VISTA, "calc_fecha": "2026-01-01"}, deuda="800", interes="50")
ok(dice("1000", "90", "10", "1100") and "reemplazó" in av, "cambió la fecha de cálculo: vale el cálculo nuevo, y avisa")

print("Acta abierta")
base = Base()
guardar(**VISTA, deuda="800", interes="50")
n = base.calculos
guardar(id="7", deuda="800,00", interes="50,00", observaciones="x")
ok(dice("800", "45", "5", "850") and base.calculos == n, "Guardar conserva lo escrito y no recalcula")
guardar(id="7", deuda="1.234.567", interes="0")
ok(dice("1234567", "0", "0", "1234567"), "puntos de miles; el interés puede ser cero")
guardar(id="7", deuda="", interes="")
ok(dice("1000", "90", "10", "1100"), "vacío: vuelve a lo calculado")
for malo in ("abc", "-5", "nan", "1e20"):
    av = guardar(id="7", deuda=malo, interes="50")
    ok(dice("1000", "90", "10", "1100") and "no es un importe" in av, f"«{malo}»: no se guarda")
av = guardar(id="7", deuda="0", interes="0")
ok(dice("1000", "90", "10", "1100") and "mayor que cero" in av, "total en cero: no se guarda")
guardar(id="7", deuda="800", interes="50")
av = guardar(id="7", deuda="800", interes="50", accion="recalcular")
ok(dice("1000", "90", "10", "1100") and "reemplazó" in av, "Recalcular deuda pisa lo escrito, y avisa")
guardar(id="7", deuda="800", interes="50")
av = guardar(id="7", deuda="800", interes="50", periodo_desde="2026-04")
ok(dice("1000", "90", "10", "1100") and "reemplazó" in av, "cambiar el rango también")
guardar(id="7", deuda="800", interes="50", periodo_desde="2026-04")

print("Pantalla y documentos")
with c.session_transaction() as s:
    s["sind_validausuario"] = True
h = c.get("/fiscalizacion/actas/7").get_data(as_text=True)
ok('name="deuda"' in h and 'value="800,00"' in h and "Calculado: 1.000,00" in h and "Calculado: 100,00" in h
   and 'value="recalcular"' in h, "la ficha muestra lo escrito y, debajo, lo calculado")
h = c.get(f"/fiscalizacion/actas/nueva?cuit={CUIT}").get_data(as_text=True)
ok('name="calc_deuda" value="1.000,00"' in h and 'name="interes"' in h, "el acta nueva también se puede modificar")
ok(c.get("/fiscalizacion/actas/7/pdf").data.startswith(b"%PDF"), "el PDF sale con los importes a mano")

print("Sin correr el SQL")
base = Base(columnas=False)
guardar(**VISTA, deuda="800", interes="50")
ok(base.fila["total"] == D("1100") and "total_calculado" not in base.fila, "la app sigue como antes")
h = c.get("/fiscalizacion/actas/7").get_data(as_text=True)
ok('name="deuda"' not in h and "Guardar y recalcular" in h, "y no ofrece los campos")

print(f"\n{'FALLARON ' + str(len(fallos)) if fallos else 'Todo OK'}")
sys.exit(1 if fallos else 0)
