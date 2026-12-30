"""
fisca_actas.py — Actas de fiscalización y acuerdos de pago de cuota sindical.

    /fiscalizacion/actas                     lista (menú 14): ?q, ?estado
    /fiscalizacion/actas/nueva?cuit=         el acta nueva del CUIT (o la abierta que ya tiene)
    /fiscalizacion/actas/guardar             POST: alta, o guardar una abierta (accion=recalcular: rehacer la deuda)
    /fiscalizacion/actas/<id>                ficha (editable mientras está abierta)
    /fiscalizacion/actas/periodo             el detalle de un período (el modal de «Deuda por período»), HTML:
                                             ?id_acta=&periodo= (lo grabado) o ?cuit=&periodo=&fecha_calculo=
                                             &con_pagos_tarde= (el acta nueva, sin guardar)
    /fiscalizacion/actas/<id>/cerrar         POST: la deuda queda firme
    /fiscalizacion/actas/<id>/anular         POST, con motivo
    /fiscalizacion/actas/<id>/pdf
    /fiscalizacion/actas/<id>/descargar      ZIP: el acta y sus planillas (?solo=planillas, sin el acta)
    /fiscalizacion/actas/planillas           ZIP: las planillas sin acta, sin guardar nada: ?cuit=&fecha_calculo=
                                             &periodo_desde=&periodo_hasta=&con_pagos_tarde= (fisca_planillas.py)
    /fiscalizacion/acuerdos                  lista (menú 15)
    /fiscalizacion/actas/<id>/acuerdo        el acuerdo de un acta cerrada (nuevo o el vigente)
    /fiscalizacion/actas/<id>/acuerdo/guardar   POST
    /fiscalizacion/acuerdos/<id>/estado      POST: anular, cancelar o judicializar, con motivo
    /fiscalizacion/acuerdos/<id>/pdf
    /fiscalizacion/acuerdos/<id>/cobrar      GET el formulario, POST emite el recibo de fiscalización (fisca_recibo_acta.py)
    /fiscalizacion/fiscalizadores            ABM (menú 16): ?edit=ID, ?nuevo=1; POST guardar, borrar, baja, reactivar

Portado de gestion_adm (fiscalizacion_routes.acta_* y acuerdo_*), sobre la
cuenta corriente de empleadores de acá (fisca_aplicaciones.py).

QUÉ RECLAMA EL ACTA (`calcular`)
  Las liquidaciones vigentes del CUIT del rango de períodos, ya vencidas a la
  fecha de cálculo y que no estén en otra acta cerrada. Por cada una:
    saldo            liquidado − lo aplicado con cobros de hasta la fecha de cálculo
    interés saldo    resarcitorio ARCA del saldo, del vencimiento a la fecha de cálculo
    interés pagos    (si se pide) resarcitorio de cada cobro aplicado después del
                     vencimiento, del vencimiento a la fecha del cobro
  Entra el período con saldo o con interés de pagos tarde. El vencimiento es el
  de la liquidación: el del F.931 del CUIT (fisca_intereses.py). El interés es
  simple, con la tasa de arca_intereses vigente cada día.

IMPORTES A MANO (pedido del 30/12/2026, como en OSEDA; sql/fisca_acta_importes_20261230.sql)
  El capital y los intereses del acta se pueden escribir; el total es la suma.
  `deuda`, `interes_saldo`, `interes_pagos` y `total` son lo que el acta reclama
  (lo que toman el PDF y el acuerdo) y `*_calculado` lo que dio el cálculo, que
  no se edita. El interés escrito se parte entre saldo y pagos tarde en la
  proporción del calculado (`con_importes`). Los períodos no se tocan: son el
  cálculo. Guardar conserva lo escrito; cambiar el rango, la fecha o los pagos
  tarde, o «Recalcular deuda», rehace el cálculo y reemplaza lo escrito.

FISCALIZADORES (`fisca_fiscalizador`, sql/fisca_fiscalizadores_20261114.sql)
  El acta se labra con uno del catálogo (activo). Guarda el id y, además, el
  nombre y el DNI como quedaron impresos (`inspector`, `inspector_dni`): corregir
  la ficha después no cambia un acta ya labrada. Uno que figura en un acta no se
  elimina: se desactiva.

ESTADOS
  abierta   se edita y se puede recalcular (un acta abierta por CUIT, como gestion_adm)
  cerrada   la deuda queda firme: no se recalcula; admite el acuerdo de pago
  anulada   con motivo; no si tiene un acuerdo vigente. Sus períodos vuelven a
            poder reclamarse.

EL ACUERDO (`guardar_acuerdo`)
  Sobre un acta cerrada, uno vigente por acta. La deuda es el total del acta;
  el interés de financiación se carga a mano (decidido el 14/11/2026) y el
  cronograma lo propone en cuotas iguales, editables. El total financiado es la
  suma de las cuotas y el interés, lo que esa suma tiene por encima de la deuda
  (la regla de gestion_adm): un cronograma que no cubre la deuda no se graba.

LOS COBROS (fisca_recibo_acta.py, pedido del 14/11/2026)
  El recibo de fiscalización es al acta y se imputa a las cuotas del acuerdo,
  como en OSEDA: desde una acreditación del extracto (Emisión de Recibos) o con
  «Cobrar» en el acuerdo (cuenta de fondos y fecha). El acuerdo muestra lo
  pagado y el saldo de cada cuota; sin saldo pasa solo a «cancelado». Con
  recibos, el acuerdo ya no se modifica.
"""

from __future__ import annotations

import datetime
import logging
import re
from decimal import Decimal
from xml.sax.saxutils import escape

from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for

import fisca_aplicaciones as fa
import fisca_intereses as FI
import fisca_liquidacion as fl
import fisca_planillas as FP
import fisca_recibo_acta as FRA
import recibos_talonario as RT
from db import get_connection, puede, usuario_actual, validasesion
from numeracion import _proximo
from pagos_datos import leer_importe

log = logging.getLogger(__name__)

fisca_acta_bp = Blueprint("fisca_acta", __name__, url_prefix="/fiscalizacion")

URL_ACTAS = "/fiscalizacion/actas"
URL_ACUERDOS = "/fiscalizacion/acuerdos"
URL_FISCALIZADORES = "/fiscalizacion/fiscalizadores"
URL_RECIBOS = "/fiscalizacion/recibos"
SQL_ESQUEMA = "sql/fisca_actas_20261114.sql"
SQL_FISCALIZADORES = "sql/fisca_fiscalizadores_20261114.sql"
SQL_IMPORTES = "sql/fisca_acta_importes_20261230.sql"
CENT = Decimal("0.01")
ESTADOS_ACTA = {"abierta": ("Abierta", "warn"), "cerrada": ("Cerrada", "ok"), "anulada": ("Anulada", "danger")}
ESTADOS_ACUERDO = {"vigente": ("Vigente", "ok"), "anulado": ("Anulado", "danger"), "cancelado": ("Cancelado", "info"),
                   "judicializado": ("Judicializado", "warn")}
ACCIONES_ACUERDO = {"anular": "anulado", "cancelar": "cancelado", "judicializar": "judicializado"}
ESTADOS_CUOTA = {"pagada": ("Pagada", "ok"), "parcial": ("Pago parcial", "info"), "vencida": ("Vencida", "danger"),
                 "pendiente": ("Pendiente", "neutro")}

#: Los textos del documento. Revisarlos con el asesor legal del sindicato.
TEXTO_DETERMINACION = (
    "En ejercicio de las facultades de fiscalización de la cuota sindical que el empleador debe retener y depositar "
    "como agente de retención (art. 38 de la Ley 23.551), se determina la deuda que surge de la cuenta corriente del "
    "empleador, por los períodos y con los importes que se detallan, con más los intereses resarcitorios calculados a "
    "la tasa que fija ARCA (art. 37 de la Ley 11.683), desde el vencimiento de cada período —el de la declaración "
    "jurada de la seguridad social (F.931) según la terminación del CUIT— hasta la fecha de cálculo.")
TEXTO_INTIMACION = (
    "Se intima al empleador a abonar la suma total determinada{hasta}{lugar}, bajo apercibimiento de iniciar el cobro "
    "por la vía de apremio prevista por la Ley 24.642, con más los intereses que se devenguen hasta el efectivo pago.")
TEXTO_ANEXOS = (
    "El detalle de la deuda por período y por afiliado consta en los anexos adjuntos (Anexo A, Anexo B y Anexo "
    "nominativo), que forman parte integrante de la presente.")
TEXTO_ACUERDO = (
    "Las partes acuerdan la cancelación de la deuda determinada en el acta {acta} en las cuotas y fechas que se "
    "detallan. La falta de pago en término de cualquiera de las cuotas habilita al sindicato a dar por caído el "
    "acuerdo y a reclamar el saldo impago con más los intereses resarcitorios que correspondan, sin necesidad de "
    "intimación previa. El presente no implica novación de la deuda.")


class ErrorActa(Exception):
    """Lo que impide guardar, cerrar o anular: se muestra tal cual."""


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def _uid():
    return (usuario_actual() or {}).get("id")


def _cuit(v) -> str | None:
    t = re.sub(r"\D", "", v or "")
    return t if len(t) == 11 else None


def periodo_de(texto) -> str | None:
    t = re.sub(r"\D", "", texto or "")
    return t if len(t) == 6 and 1 <= int(t[4:]) <= 12 else None


def _fecha(texto) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat((texto or "").strip()[:10])
    except ValueError:
        return None


def _pesos(v) -> str:
    entero, _, dec = f"{float(v or 0):,.2f}".partition(".")
    return f"$ {entero.replace(',', '.')},{dec}"


def _guardia(url):
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(url):
        flash("!No tenés permiso para esa pantalla.")
        return redirect(url_for("menu"))
    return None


def falta_esquema(cur) -> bool:
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE()
                    AND table_name IN ('fisca_acta', 'fisca_acta_periodo', 'fisca_acta_pago', 'fisca_acuerdo',
                                       'fisca_acuerdo_cuota', 'arca_intereses')""")
    if cur.fetchone()["n"] < 6 or fa.falta_esquema(cur):
        return True
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_schema = DATABASE()
                    AND table_name = 'fisca_acta' AND column_name = 'id_fiscalizador'""")
    return not cur.fetchone()["n"]


def hay_importes(cur) -> bool:
    """¿Están las columnas de lo calculado? Sin ellas el acta sigue como antes: sin importes a mano."""
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_schema = DATABASE()
                    AND table_name = 'fisca_acta' AND column_name = 'total_calculado'""")
    return bool((cur.fetchone() or {}).get("n"))


def _aviso_esquema():
    flash(f"!Faltan correr en la base, desde DBeaver como root: sql/fisca_aplicaciones_20261114.sql, {SQL_ESQUEMA} "
          f"y {SQL_FISCALIZADORES} (los que no se hayan corrido).")


def numero(cur, prefijo: str, ambito: str, fecha: datetime.date) -> str:
    return f"{prefijo}-{fecha.year}-{_proximo(cur, ambito, str(fecha.year)):06d}"


def empresa(cur, cuit: str) -> dict:
    cur.execute("SELECT * FROM p_empresas WHERE CUIT = %s", (int(cuit),))
    return cur.fetchone() or {}


def domicilio(e: dict) -> str:
    """El domicilio legal de la ficha (y si falta, el fiscal), en una línea."""
    def armar(p):
        calle = " ".join(x for x in ((e.get(f"{p}_calle") or "").strip(), (e.get(f"{p}_numero") or "").strip()) if x)
        if (e.get(f"{p}_piso") or "").strip():
            calle += f", piso {e[p + '_piso'].strip()}"
        if (e.get(f"{p}_depto") or "").strip():
            calle += f" dto. {e[p + '_depto'].strip()}"
        loc = (e.get(f"{p}_localidad_nombre") or "").strip()
        cp = str(e.get(f"{p}_cp") or "").strip()
        return ", ".join(x for x in (calle, f"({cp}) {loc}" if cp and loc else loc,
                                     (e.get(f"{p}_provincia_nombre") or "").strip()) if x)
    return armar("dom") or armar("fdom")


def parametros(cur) -> dict:
    try:
        cur.execute("SELECT acta_plazo_dias, acta_lugar_pago FROM s_institucion WHERE id = 1")
        f = cur.fetchone() or {}
    except Exception:                                    # noqa: BLE001 — sin la columna, sin valores por defecto
        f = {}
    return {"plazo": f.get("acta_plazo_dias"), "lugar": f.get("acta_lugar_pago") or ""}


# ─────────────────────────────────────────────────────────────────────────────
# El cálculo
# ─────────────────────────────────────────────────────────────────────────────

def periodos_en_actas(cur, cuit: str, excluir: int | None = None) -> dict:
    """período → {nro_acta, id, estado} de las actas no anuladas del CUIT."""
    cur.execute("""SELECT p.periodo, a.id, a.nro_acta, a.estado
                     FROM fisca_acta_periodo p JOIN fisca_acta a ON a.id = p.id_acta
                    WHERE a.cuit = %s AND a.estado <> 'anulada'""", (cuit,))
    return {f["periodo"]: f for f in cur.fetchall() if f["id"] != excluir}


def actas_por_periodo(cur, cuit: str) -> dict:
    """Para la cuenta corriente: período → acta no anulada que lo reclama ({} sin el esquema)."""
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.tables
                    WHERE table_schema = DATABASE() AND table_name IN ('fisca_acta', 'fisca_acta_periodo')""")
    return periodos_en_actas(cur, cuit) if cur.fetchone()["n"] == 2 else {}


def calcular(cur, cuit: str, fecha_calculo: datetime.date, desde: str | None = None, hasta: str | None = None,
             con_pagos_tarde: bool = True, excluir_acta: int | None = None) -> dict:
    """Ver el encabezado del módulo. Devuelve períodos (con sus pagos tarde),
    totales y los períodos que quedaron afuera por estar en otra acta."""
    tasas = FI.tasas(cur)
    liqs = [l for l in fa.liquidaciones_de(cur, cuit)
            if (not desde or l["periodo"] >= desde) and (not hasta or l["periodo"] <= hasta)]
    por_liq = {}
    for a in fa.aplicaciones_de(cur, cuit):
        if not a["muerta"]:
            por_liq.setdefault(a["id_liquidacion"], []).append(a)
    en_actas = periodos_en_actas(cur, cuit, excluir_acta)
    out, afuera = [], []
    for l in liqs:
        venc = l["vencimiento"]
        if not venc or venc >= fecha_calculo:
            continue
        otra = en_actas.get(l["periodo"])
        if otra and otra["estado"] == "cerrada":
            afuera.append({"periodo": l["periodo"], "nro_acta": otra["nro_acta"], "id_acta": otra["id"]})
            continue
        termino, tarde, pagos = Decimal("0"), Decimal("0"), []
        for a in sorted(por_liq.get(l["id"], []), key=lambda x: (x["fecha_cobro"] or datetime.date.min, x["id"])):
            f = a["fecha_cobro"]
            if not f or f > fecha_calculo:
                continue                              # cobrado después de la fecha de cálculo: a esa fecha era deuda
            if f <= venc:
                termino += a["importe"]
                continue
            tarde += a["importe"]
            if con_pagos_tarde:
                pagos.append({"id_detalle": a["id_detalle"], "id_orden": a["id_orden"], "nro_orden": a["nro_orden"],
                              "fecha_cobro": f, "importe": a["importe"], "dias": (f - venc).days,
                              "interes": FI.interes(tasas, a["importe"], venc, f)})
        saldo = max(l["importe"] - termino - tarde, Decimal("0"))
        int_saldo = FI.interes(tasas, saldo, venc, fecha_calculo)
        int_pagos = sum((p["interes"] for p in pagos), Decimal("0"))
        if saldo <= Decimal("0.005") and int_pagos <= Decimal("0.005"):
            continue
        out.append({"id_liquidacion": l["id"], "periodo": l["periodo"], "vencimiento": venc,
                    "liquidado": l["importe"], "pagado_termino": termino, "pagado_tarde": tarde, "saldo": saldo,
                    "dias_mora": (fecha_calculo - venc).days, "interes_saldo": int_saldo, "interes_pagos": int_pagos,
                    "total": saldo + int_saldo + int_pagos, "pagos": pagos,
                    "abierta": otra["nro_acta"] if otra else None})
    tot = {k: sum((p[k] for p in out), Decimal("0")) for k in ("saldo", "interes_saldo", "interes_pagos", "total")}
    tasa = FI.tasa_vigente(tasas, fecha_calculo)
    return {"periodos": out, "totales": tot, "afuera": afuera, "tasa_hoy": tasa}


def con_importes(calculado: dict, deuda: Decimal | None = None, interes: Decimal | None = None) -> dict:
    """Los totales del acta con el capital y el interés escritos a mano (None: el
    calculado). El interés se parte en saldo y pagos tarde como el calculado."""
    s, p = _d(calculado["interes_saldo"]), _d(calculado["interes_pagos"])
    saldo = _d(calculado["saldo"]) if deuda is None else deuda
    if interes is not None and interes != s + p:
        p = (interes * p / (s + p)).quantize(CENT) if s + p > 0 else Decimal("0")
        s = interes - p
    return {"saldo": saldo, "interes_saldo": s, "interes_pagos": p, "total": saldo + s + p}


def calculado_de(a: dict) -> dict | None:
    """Los totales que dio el cálculo de un acta grabada. None sin las columnas."""
    if a.get("total_calculado") is None:
        return None
    return {"saldo": _d(a["deuda_calculada"]), "interes_saldo": _d(a["interes_saldo_calculado"]),
            "interes_pagos": _d(a["interes_pagos_calculado"]), "total": _d(a["total_calculado"])}


def es_ajustada(a: dict) -> bool:
    """¿El acta reclama un capital o un interés distinto del calculado?"""
    c = calculado_de(a)
    return bool(c) and (_d(a["deuda"]) != c["saldo"]
                        or _d(a["interes_saldo"]) + _d(a["interes_pagos"]) != c["interes_saldo"] + c["interes_pagos"])


def leer_importe_acta(form, campo: str, rotulo: str) -> Decimal | None:
    """El importe escrito. Vacío o sin el campo: None (el calculado)."""
    texto = (form.get(campo) or "").strip()
    if not texto:
        return None
    v = leer_importe(texto)
    v = Decimal(str(v)) if v is not None else None
    if v is None or not v.is_finite() or v < 0 or v >= Decimal("1e13"):
        raise ErrorActa(f"{rotulo}: «{texto[:30]}» no es un importe válido.")
    return v.quantize(CENT)


def _grabar_totales(cur, id_acta: int, t: dict) -> None:
    cur.execute("""UPDATE fisca_acta SET deuda = %s, interes_saldo = %s, interes_pagos = %s, total = %s
                    WHERE id = %s""", (t["saldo"], t["interes_saldo"], t["interes_pagos"], t["total"], id_acta))


def _grabar_detalle(cur, id_acta: int, calc: dict) -> None:
    """Los períodos y, si están las columnas, los totales calculados."""
    cur.execute("DELETE FROM fisca_acta_periodo WHERE id_acta = %s", (id_acta,))
    for p in calc["periodos"]:
        cur.execute("""INSERT INTO fisca_acta_periodo (id_acta, id_liquidacion, periodo, vencimiento, liquidado,
                                                       pagado_termino, pagado_tarde, saldo, dias_mora, interes_saldo,
                                                       interes_pagos, total)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (id_acta, p["id_liquidacion"], p["periodo"], p["vencimiento"], p["liquidado"], p["pagado_termino"],
                     p["pagado_tarde"], p["saldo"], p["dias_mora"], p["interes_saldo"], p["interes_pagos"], p["total"]))
        id_per = cur.lastrowid
        if p["pagos"]:
            cur.executemany("""INSERT INTO fisca_acta_pago (id_acta_periodo, id_detalle, id_orden, nro_orden, fecha_cobro,
                                                            importe, dias, interes)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                            [(id_per, x["id_detalle"], x["id_orden"], x["nro_orden"], x["fecha_cobro"], x["importe"],
                              x["dias"], x["interes"]) for x in p["pagos"]])
    if hay_importes(cur):
        t = calc["totales"]
        cur.execute("""UPDATE fisca_acta SET deuda_calculada = %s, interes_saldo_calculado = %s,
                              interes_pagos_calculado = %s, total_calculado = %s WHERE id = %s""",
                    (t["saldo"], t["interes_saldo"], t["interes_pagos"], t["total"], id_acta))


# ─────────────────────────────────────────────────────────────────────────────
# Lectura
# ─────────────────────────────────────────────────────────────────────────────

SQL_ACTA = """SELECT a.*, uc.nombre AS usuario_creacion, ui.nombre AS usuario_cierre, ua.nombre AS usuario_anulacion
                FROM fisca_acta a
                LEFT JOIN s_usuarios uc ON uc.id = a.id_usuario_creacion
                LEFT JOIN s_usuarios ui ON ui.id = a.id_usuario_cierre
                LEFT JOIN s_usuarios ua ON ua.id = a.id_usuario_anulacion"""


def leer_acta(cur, id_acta: int, bloquear: bool = False) -> dict | None:
    cur.execute(SQL_ACTA + " WHERE a.id = %s" + (" FOR UPDATE" if bloquear else ""), (id_acta,))
    a = cur.fetchone()
    if not a:
        return None
    cur.execute("SELECT * FROM fisca_acta_periodo WHERE id_acta = %s ORDER BY periodo", (id_acta,))
    a["periodos"] = list(cur.fetchall())
    cur.execute("""SELECT g.*, p.periodo FROM fisca_acta_pago g JOIN fisca_acta_periodo p ON p.id = g.id_acta_periodo
                    WHERE p.id_acta = %s ORDER BY p.periodo, g.fecha_cobro, g.id""", (id_acta,))
    pagos = list(cur.fetchall())
    for p in a["periodos"]:
        p["pagos"] = [g for g in pagos if g["id_acta_periodo"] == p["id"]]
    a["pagos"] = pagos
    cur.execute("""SELECT id, nro_acuerdo, estado, monto_total, cantidad_cuotas FROM fisca_acuerdo
                    WHERE id_acta = %s ORDER BY id DESC""", (id_acta,))
    a["acuerdos"] = list(cur.fetchall())
    a["acuerdo_vigente"] = next((x for x in a["acuerdos"] if x["estado"] == "vigente"), None)
    return a


def acta_abierta(cur, cuit: str) -> dict | None:
    cur.execute("SELECT id FROM fisca_acta WHERE cuit = %s AND estado = 'abierta' ORDER BY id DESC LIMIT 1", (cuit,))
    return cur.fetchone()


# ─────────────────────────────────────────────────────────────────────────────
# Actas: pantallas
# ─────────────────────────────────────────────────────────────────────────────

@fisca_acta_bp.route("/actas")
def actas():
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    estado = request.args.get("estado", "")
    q = (request.args.get("q") or "").strip()
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_esquema(cur):
                _aviso_esquema()
                return render_template("fisca/actas.html", filas=[], estado=estado, q=q, estados=ESTADOS_ACTA)
            where, params = ["1 = 1"], []
            if estado in ESTADOS_ACTA:
                where.append("a.estado = %s")
                params.append(estado)
            if q:
                dig = re.sub(r"\D", "", q)
                where.append("(a.razon_social LIKE %s OR a.nro_acta LIKE %s" + (" OR a.cuit LIKE %s)" if dig else ")"))
                params += [f"%{q}%", f"%{q}%"] + ([f"%{dig}%"] if dig else [])
            cur.execute(f"""SELECT a.id, a.nro_acta, a.cuit, a.razon_social, a.fecha_acta, a.fecha_calculo,
                                   a.periodo_desde, a.periodo_hasta, a.deuda, a.interes_saldo + a.interes_pagos AS interes,
                                   a.total, a.estado, a.inspector,
                                   (SELECT COUNT(*) FROM fisca_acta_periodo p WHERE p.id_acta = a.id) AS periodos,
                                   (SELECT MIN(p.periodo) FROM fisca_acta_periodo p WHERE p.id_acta = a.id) AS per_min,
                                   (SELECT MAX(p.periodo) FROM fisca_acta_periodo p WHERE p.id_acta = a.id) AS per_max,
                                   (SELECT x.nro_acuerdo FROM fisca_acuerdo x WHERE x.id_acta = a.id AND x.estado <> 'anulado'
                                     ORDER BY x.id DESC LIMIT 1) AS acuerdo,
                                   (SELECT x.estado FROM fisca_acuerdo x WHERE x.id_acta = a.id AND x.estado <> 'anulado'
                                     ORDER BY x.id DESC LIMIT 1) AS estado_acuerdo
                              FROM fisca_acta a WHERE {' AND '.join(where)}
                             ORDER BY a.id DESC LIMIT 2000""", params)
            filas = list(cur.fetchall())
    return render_template("fisca/actas.html", filas=filas, estado=estado, q=q, estados=ESTADOS_ACTA,
                           estados_acuerdo=ESTADOS_ACUERDO)


def _vista_nueva(cur, cuit: str, args) -> dict:
    """El acta todavía sin guardar, con los datos por defecto y el cálculo."""
    e = empresa(cur, cuit)
    par = parametros(cur)
    hoy = datetime.date.today()
    fecha_calc = _fecha(args.get("fecha_calculo")) or hoy
    con_pagos = args.get("con_pagos_tarde", "1") == "1"
    a = {"id": None, "estado": "abierta", "nro_acta": "(se numera al guardar)", "cuit": cuit,
         "razon_social": e.get("razon_social") or "", "domicilio": domicilio(e), "actividad": "",
         "telefono": (e.get("telefonos") or "")[:100], "email": (e.get("email") or "")[:150],
         "fecha_acta": hoy, "hora_acta": datetime.datetime.now().strftime("%H:%M"), "fecha_calculo": fecha_calc,
         "periodo_desde": periodo_de(args.get("periodo_desde") or args.get("desde")),
         "periodo_hasta": periodo_de(args.get("periodo_hasta") or args.get("hasta")),
         "con_pagos_tarde": 1 if con_pagos else 0, "id_fiscalizador": None, "inspector": "", "inspector_dni": "",
         "representante": "",
         "representante_dni": "", "representante_cargo": "",
         "fecha_pago": hoy + datetime.timedelta(days=int(par["plazo"])) if par["plazo"] else None,
         "lugar_pago": par["lugar"], "observaciones": "", "acuerdos": [], "acuerdo_vigente": None}
    return a


def fiscalizadores_para(cur, actual: int | None = None) -> list[dict]:
    """Los activos, más el del acta aunque ya no lo esté (si no, el select lo perdería)."""
    cur.execute("""SELECT id, apellido_nombres, dni, cargo, activo FROM fisca_fiscalizador
                    WHERE activo = 1 OR id = %s ORDER BY apellido_nombres""", (actual or 0,))
    return list(cur.fetchall())


def _render_acta(cur, a: dict, calc: dict | None, error: str | None = None):
    importes = hay_importes(cur)
    if not importes and a["estado"] == "abierta":
        flash(f"!Para cargar a mano el capital y los intereses falta correr en la base {SQL_IMPORTES} (DBeaver, como root).")
    return render_template("fisca/acta.html", a=a, calc=calc, error=error, estados=ESTADOS_ACTA,
                           estados_acuerdo=ESTADOS_ACUERDO, fiscalizadores=fiscalizadores_para(cur, a.get("id_fiscalizador")),
                           puede_fiscalizadores=puede(URL_FISCALIZADORES),
                           editable=a["estado"] == "abierta", puede_acuerdo=puede(URL_ACUERDOS),
                           importes=importes, ajustada=es_ajustada(a),
                           calculado=calculado_de(a) or (calc["totales"] if calc and not a["id"] else None),
                           puede_cc=puede("/empleadores/cc"))


@fisca_acta_bp.route("/actas/nueva")
def acta_nueva():
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    cuit = _cuit(request.args.get("cuit"))
    if not cuit:
        flash("!Indicá el CUIT del empleador (11 dígitos).")
        return redirect(url_for("fisca_acta.actas"))
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_esquema(cur):
                _aviso_esquema()
                return redirect(url_for("fisca_acta.actas"))
            abierta = acta_abierta(cur, cuit)
            if abierta:
                flash("!El empleador ya tiene un acta abierta: se abre esa.")
                return redirect(url_for("fisca_acta.acta", id_acta=abierta["id"]))
            a = _vista_nueva(cur, cuit, request.args)
            calc, error = None, None
            try:
                calc = calcular(cur, cuit, a["fecha_calculo"], a["periodo_desde"], a["periodo_hasta"],
                                bool(a["con_pagos_tarde"]))
            except ValueError as e:
                error = str(e)
            return _render_acta(cur, a, calc, error)


@fisca_acta_bp.route("/actas/<int:id_acta>")
def acta(id_acta):
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_esquema(cur):
                _aviso_esquema()
                return redirect(url_for("fisca_acta.actas"))
            a = leer_acta(cur, id_acta)
            if not a:
                flash("!No existe esa acta.")
                return redirect(url_for("fisca_acta.actas"))
            # Lo grabado es lo que dice el acta: los totales pueden estar escritos a mano; los períodos son el cálculo.
            calc = {"periodos": a["periodos"], "afuera": [],
                    "totales": {"saldo": a["deuda"], "interes_saldo": a["interes_saldo"],
                                "interes_pagos": a["interes_pagos"], "total": a["total"]},
                    "tasa_hoy": FI.tasa_vigente(FI.tasas(cur), a["fecha_calculo"])}
            return _render_acta(cur, a, calc)


def prorratear(filas: list[dict], total: Decimal, base: str, campo: str) -> None:
    """Reparte `total` entre las filas en proporción a `base` (la cuota de cada
    afiliado), al centavo, y deja la diferencia de redondeo en la de mayor base:
    la columna suma exactamente el total, como el Anexo del acta de OSEDA."""
    suma = sum((_d(f[base]) for f in filas), Decimal("0"))
    for f in filas:
        f[campo] = (total * _d(f[base]) / suma).quantize(CENT) if suma > 0 else Decimal("0")
    if filas and suma > 0:
        mayor = max(filas, key=lambda f: _d(f[base]))
        mayor[campo] += total - sum((f[campo] for f in filas), Decimal("0"))


def detalle_periodo(cur, p: dict, cuit: str, fecha_calculo: datetime.date, con_pagos_tarde: bool,
                    aplicaciones: list[dict] | None = None, tasas: list[dict] | None = None) -> dict:
    """
    Lo que hay detrás de un renglón de «Deuda por período» (`p`, de `calcular`
    o de `fisca_acta_periodo`):

        liq          la liquidación (origen, afiliados, remuneración)
        afiliados    su detalle, con el saldo y el interés del período repartidos
                     en proporción a la cuota de cada uno (el anexo por afiliado)
        cobros       lo aplicado a la cuota: en término, fuera de término (con su
                     interés si el acta lo reclama) o cobrado después del cálculo
        tramos       el interés del saldo por tramo de tasa de ARCA, o
        error_tramos si falta una tasa

    `aplicaciones` y `tasas`: ya leídas, para no pedirlas por cada período.
    """
    cur.execute("SELECT * FROM fisca_liquidacion WHERE id = %s", (p["id_liquidacion"],))
    liq = cur.fetchone() or {}
    cur.execute("""SELECT d.cuil, d.id_afiliado, COALESCE(d.apellido_nombres, a.apellido_nombres) AS nombre,
                          d.remuneracion, d.cuota, d.fuente, d.activo
                     FROM fisca_liquidacion_detalle d
                     LEFT JOIN p_afiliados a ON a.id_afiliado = d.id_afiliado
                    WHERE d.id_liquidacion = %s
                    ORDER BY d.cuota = 0, nombre, d.cuil""", (p["id_liquidacion"],))
    afiliados = list(cur.fetchall())
    prorratear(afiliados, _d(p["saldo"]), "cuota", "saldo")
    prorratear(afiliados, _d(p["interes_saldo"]) + _d(p["interes_pagos"]), "cuota", "interes")

    venc = p["vencimiento"]
    tarde_por_cobro = {g["id_detalle"]: g for g in (p.get("pagos") or [])}
    cobros = []
    for a in fa.aplicaciones_de(cur, cuit) if aplicaciones is None else aplicaciones:
        if a["id_liquidacion"] != p["id_liquidacion"] or a["muerta"]:
            continue
        f = a["fecha_cobro"]
        g = tarde_por_cobro.get(a["id_detalle"])
        if not f or f > fecha_calculo:
            situacion, tipo, dias, interes = "Después del cálculo", "neutro", None, None
        elif f <= venc:
            situacion, tipo, dias, interes = "En término", "ok", None, None
        else:
            dias = (f - venc).days
            situacion, tipo = f"{dias} día(s) tarde", "warn"
            interes = g["interes"] if g else None
        cobros.append(dict(a, situacion=situacion, situacion_tipo=tipo, dias=dias, interes=interes))

    tramos, error_tramos = [], None
    if _d(p["saldo"]) > 0:
        try:
            tramos = FI.tramos(FI.tasas(cur) if tasas is None else tasas, venc, fecha_calculo)
        except ValueError as e:
            error_tramos = str(e)
        for t in tramos:
            t["interes"] = (_d(p["saldo"]) * t["coef"]).quantize(CENT)
    return {"p": p, "liq": liq, "afiliados": afiliados, "cobros": cobros, "tramos": tramos,
            "error_tramos": error_tramos, "fecha_calculo": fecha_calculo, "con_pagos_tarde": con_pagos_tarde,
            "cuit": cuit}


@fisca_acta_bp.route("/actas/periodo")
def acta_periodo():
    """
    El detalle de un período del acta, en HTML para el modal de la grilla
    «Deuda por período» (`fisca/_acta_periodo.html`). De un acta guardada
    (`id_acta`) muestra lo grabado; del acta nueva, lo mismo que calcula la
    pantalla con sus datos (`cuit`, `fecha_calculo`, `con_pagos_tarde`).
    Lo pide la pantalla por fetch: sin sesión o sin permiso contesta el código,
    no la pantalla de ingreso.
    """
    if not validasesion():
        return "La sesión venció: volvé a ingresar.", 401
    if not puede(URL_ACTAS):
        return "No tenés permiso para las actas.", 403
    per = periodo_de(request.args.get("periodo"))
    if not per:
        return "Falta el período.", 400
    id_acta = request.args.get("id_acta", type=int)
    with get_connection() as conn:
        with conn.cursor() as cur:
            if id_acta:
                a = leer_acta(cur, id_acta)
                if not a:
                    return "No existe esa acta.", 404
                cuit, fecha, con_pagos = a["cuit"], a["fecha_calculo"], bool(a["con_pagos_tarde"])
                p = next((x for x in a["periodos"] if x["periodo"] == per), None)
            else:
                cuit = _cuit(request.args.get("cuit"))
                fecha = _fecha(request.args.get("fecha_calculo")) or datetime.date.today()
                con_pagos = request.args.get("con_pagos_tarde", "1") == "1"
                if not cuit:
                    return "Falta el CUIT.", 400
                try:
                    calc = calcular(cur, cuit, fecha, per, per, con_pagos)
                except ValueError as e:
                    return render_template("fisca/_acta_periodo.html", error=str(e))
                p = next((x for x in calc["periodos"] if x["periodo"] == per), None)
            if not p:
                return render_template("fisca/_acta_periodo.html",
                                       error=f"El período {per[:4]}-{per[4:]} ya no está en el cálculo.")
            d = detalle_periodo(cur, p, cuit, fecha, con_pagos)
    return render_template("fisca/_acta_periodo.html", error=None, origenes=fl.ORIGENES, fuentes=fl.FUENTES,
                           fuente_tipo=fl.FUENTE_TIPO, puede_cc=puede("/empleadores/cc"),
                           puede_padron=puede("/afiliados/padron") or puede("/afiliados"),
                           puede_rec=puede(URL_RECIBOS), **d)


def _datos_form(form) -> dict:
    t = lambda k, n: (form.get(k) or "").strip()[:n] or None          # noqa: E731
    return {"domicilio": t("domicilio", 300), "actividad": t("actividad", 200), "telefono": t("telefono", 100),
            "email": t("email", 150), "fecha_acta": _fecha(form.get("fecha_acta")), "hora_acta": t("hora_acta", 5),
            "id_fiscalizador": form.get("id_fiscalizador", type=int),
            "representante": t("representante", 200), "representante_dni": t("representante_dni", 20),
            "representante_cargo": t("representante_cargo", 100), "fecha_pago": _fecha(form.get("fecha_pago")),
            "lugar_pago": t("lugar_pago", 300), "observaciones": t("observaciones", 1000)}


@fisca_acta_bp.route("/actas/guardar", methods=["POST"])
def acta_guardar():
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    f = request.form
    id_acta = f.get("id", type=int)
    cuit = _cuit(f.get("cuit"))
    a = None
    datos = _datos_form(f)
    fecha_calc = _fecha(f.get("fecha_calculo"))
    desde, hasta = periodo_de(f.get("periodo_desde")), periodo_de(f.get("periodo_hasta"))
    con_pagos = f.get("con_pagos_tarde") == "1"
    errores = []
    if not cuit:
        errores.append("Falta el CUIT del empleador.")
    if not datos["fecha_acta"]:
        errores.append("Falta la fecha del acta.")
    if not fecha_calc:
        errores.append("Falta la fecha de cálculo de los intereses.")
    elif fecha_calc > datetime.date.today() + datetime.timedelta(days=366):
        errores.append("La fecha de cálculo está a más de un año.")
    if desde and hasta and desde > hasta:
        errores.append("El período desde es posterior al período hasta.")
    if not datos["id_fiscalizador"]:
        errores.append("Elegí el fiscalizador.")
    deuda = interes = None
    try:
        deuda = leer_importe_acta(f, "deuda", "Deuda de capital")
        interes = leer_importe_acta(f, "interes", "Intereses")
    except ErrorActa as e:
        errores.append(str(e))
    volver = (url_for("fisca_acta.acta", id_acta=id_acta) if id_acta
              else url_for("fisca_acta.acta_nueva", cuit=cuit, fecha_calculo=f.get("fecha_calculo"),
                           desde=desde, hasta=hasta, con_pagos_tarde="1" if con_pagos else "0"))
    if errores:
        for e in errores:
            flash("!" + e)
        return redirect(volver)
    with get_connection() as conn:
        try:
            conn.begin()                                     # la conexión es autocommit: el acta se graba entera o nada
            with conn.cursor() as cur:
                if id_acta:
                    a = leer_acta(cur, id_acta, bloquear=True)
                    if not a:
                        raise ErrorActa("No existe esa acta.")
                    if a["estado"] != "abierta":
                        raise ErrorActa("El acta ya no está abierta: no se modifica.")
                    cuit = a["cuit"]
                cur.execute("SELECT id, apellido_nombres, dni, activo FROM fisca_fiscalizador WHERE id = %s",
                            (datos["id_fiscalizador"],))
                fz = cur.fetchone()
                if not fz or (not fz["activo"] and not (id_acta and a["id_fiscalizador"] == fz["id"])):
                    raise ErrorActa("Ese fiscalizador no existe o está inactivo.")
                datos.update(inspector=fz["apellido_nombres"][:150], inspector_dni=fz["dni"])
                if not id_acta:
                    cur.execute("SELECT id FROM fisca_acta WHERE cuit = %s AND estado = 'abierta' FOR UPDATE", (cuit,))
                    ya = cur.fetchone()
                    if ya:                                   # el mismo formulario mandado dos veces
                        id_acta = ya["id"]
                importes = hay_importes(cur)
                criterio = (fecha_calc, desde, hasta, con_pagos)
                if a:                                        # lo que ya dice el acta, y con qué se calculó
                    antes = (a["fecha_calculo"], a["periodo_desde"], a["periodo_hasta"], bool(a["con_pagos_tarde"]))
                    vista = (_d(a["deuda"]), _d(a["interes_saldo"]) + _d(a["interes_pagos"]))
                else:                                        # lo que mostraba la pantalla del acta nueva
                    antes = (_fecha(f.get("calc_fecha")), periodo_de(f.get("calc_desde")), periodo_de(f.get("calc_hasta")),
                             f.get("calc_pagos") == "1")
                    vista = (leer_importe_acta(f, "calc_deuda", "Deuda"), leer_importe_acta(f, "calc_interes", "Intereses"))
                escrito = importes and ((deuda is not None and deuda != vista[0])
                                        or (interes is not None and interes != vista[1]))
                # Lo escrito es sobre el cálculo que se estaba viendo: si cambia el cálculo, no vale (como en OSEDA).
                rehacer = f.get("accion") == "recalcular" or criterio != antes
                reemplaza = rehacer and (escrito or bool(a and es_ajustada(a)))
                if rehacer or not importes:
                    deuda = interes = None
                elif not a:                                  # lo que no se tocó es lo calculado, aunque haya cambiado recién
                    deuda = deuda if deuda != vista[0] else None
                    interes = interes if interes != vista[1] else None
                conservar = bool(a and calculado_de(a)) and not rehacer
                calc = ({"periodos": a["periodos"], "totales": calculado_de(a)} if conservar
                        else calcular(cur, cuit, fecha_calc, desde, hasta, con_pagos, excluir_acta=id_acta))
                if not calc["periodos"]:
                    raise ErrorActa("Con esos datos no hay nada que reclamar: ningún período vencido con saldo"
                                    + (" ni pagado fuera de término" if con_pagos else "") + ".")
                final = con_importes(calc["totales"], deuda, interes)
                if final["total"] <= 0:
                    raise ErrorActa("El total del acta tiene que ser mayor que cero.")
                campos = {**datos, "fecha_calculo": fecha_calc, "periodo_desde": desde, "periodo_hasta": hasta,
                          "con_pagos_tarde": 1 if con_pagos else 0}
                if id_acta:
                    cur.execute(f"UPDATE fisca_acta SET {', '.join(k + ' = %s' for k in campos)} WHERE id = %s",
                                list(campos.values()) + [id_acta])
                else:
                    e = empresa(cur, cuit)
                    campos.update(cuit=cuit, razon_social=(e.get("razon_social") or "")[:200] or None,
                                  nro_acta=numero(cur, "ACTA", "fisca_acta", datos["fecha_acta"]),
                                  id_usuario_creacion=_uid(), estado="abierta")
                    cur.execute(f"INSERT INTO fisca_acta ({', '.join(campos)}) VALUES ({', '.join(['%s'] * len(campos))})",
                                list(campos.values()))
                    id_acta = cur.lastrowid
                if not conservar:
                    _grabar_detalle(cur, id_acta, calc)
                _grabar_totales(cur, id_acta, final)
            conn.commit()
            flash(f"Acta guardada: {len(calc['periodos'])} período(s), total {_pesos(final['total'])}"
                  + (f" (calculado: {_pesos(calc['totales']['total'])})." if final != calc["totales"] else "."))
            if reemplaza:
                flash("!La deuda se recalculó y reemplazó los importes cargados a mano. Si corresponde, volvé a cargarlos.")
            return redirect(url_for("fisca_acta.acta", id_acta=id_acta))
        except (ErrorActa, ValueError) as e:
            conn.rollback()
            flash("!" + str(e))
            return redirect(volver)
        except Exception:
            conn.rollback()
            raise


@fisca_acta_bp.route("/actas/<int:id_acta>/cerrar", methods=["POST"])
def acta_cerrar(id_acta):
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    with get_connection() as conn:
        try:
            with conn.cursor() as cur:
                a = leer_acta(cur, id_acta, bloquear=True)
                if not a or a["estado"] != "abierta":
                    raise ErrorActa("Solo se cierra un acta abierta.")
                if not a["periodos"]:
                    raise ErrorActa("El acta no tiene períodos.")
                if not a["inspector"]:
                    raise ErrorActa("Falta el fiscalizador.")
                cur.execute("""UPDATE fisca_acta SET estado = 'cerrada', cerrado = NOW(), id_usuario_cierre = %s
                                WHERE id = %s AND estado = 'abierta'""", (_uid(), id_acta))
            conn.commit()
            flash(f"Acta {a['nro_acta']} cerrada: la deuda queda firme. Ya se puede cargar el acuerdo de pago.")
        except ErrorActa as e:
            conn.rollback()
            flash("!" + str(e))
    return redirect(url_for("fisca_acta.acta", id_acta=id_acta))


@fisca_acta_bp.route("/actas/<int:id_acta>/anular", methods=["POST"])
def acta_anular(id_acta):
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    motivo = (request.form.get("motivo") or "").strip()
    with get_connection() as conn:
        try:
            with conn.cursor() as cur:
                if not motivo:
                    raise ErrorActa("Escribí el motivo de la anulación.")
                a = leer_acta(cur, id_acta, bloquear=True)
                if not a or a["estado"] == "anulada":
                    raise ErrorActa("Esa acta no existe o ya está anulada.")
                if a["acuerdo_vigente"]:
                    raise ErrorActa(f"El acta tiene el acuerdo de pago {a['acuerdo_vigente']['nro_acuerdo']} vigente: "
                                    "primero hay que anularlo.")
                cur.execute("""UPDATE fisca_acta SET estado = 'anulada', anulado = NOW(), id_usuario_anulacion = %s,
                                      motivo_anulacion = %s WHERE id = %s""", (_uid(), motivo[:255], id_acta))
            conn.commit()
            flash(f"Acta {a['nro_acta']} anulada: sus períodos se pueden volver a reclamar.")
        except ErrorActa as e:
            conn.rollback()
            flash("!" + str(e))
    return redirect(url_for("fisca_acta.acta", id_acta=id_acta))


@fisca_acta_bp.route("/actas/<int:id_acta>/pdf")
def acta_pdf(id_acta):
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            a = leer_acta(cur, id_acta)
            tasas = FI.tasas(cur) if a else []
    if not a:
        flash("!No existe esa acta.")
        return redirect(url_for("fisca_acta.actas"))
    if a["estado"] == "anulada":
        flash("!El acta está anulada: no se imprime.")
        return redirect(url_for("fisca_acta.acta", id_acta=id_acta))
    from pagos_pdf import respuesta
    return respuesta(_pdf_acta(a, tasas), f"Acta {a['nro_acta']} CUIT {a['cuit']}.pdf")


def _planillas(cur, a: dict, periodos: list[dict], tasas: list[dict], afuera: list[dict] = ()) -> list[tuple[str, bytes]]:
    """Las planillas del acta `a` (guardada, o la vista sin guardar) sobre esos períodos."""
    aplicaciones = fa.aplicaciones_de(cur, a["cuit"])
    detalles = [detalle_periodo(cur, p, a["cuit"], a["fecha_calculo"], bool(a["con_pagos_tarde"]), aplicaciones, tasas)
                for p in periodos]
    return FP.archivos(dict(a, ajustada=es_ajustada(a)), FP.reunir(detalles, tasas, a["fecha_calculo"]), afuera)


def _zip(lista: list[tuple[str, bytes]], nombre: str):
    return send_file(FP.comprimir(lista), mimetype="application/zip", as_attachment=True, download_name=nombre)


@fisca_acta_bp.route("/actas/<int:id_acta>/descargar")
def acta_descargar(id_acta):
    """El acta con sus planillas o, con ?solo=planillas, las planillas solas."""
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    solo = request.args.get("solo") == "planillas"
    with get_connection() as conn:
        with conn.cursor() as cur:
            a = leer_acta(cur, id_acta)
            if not a:
                flash("!No existe esa acta.")
                return redirect(url_for("fisca_acta.actas"))
            if a["estado"] == "anulada" or not a["periodos"]:
                flash("!El acta está anulada: no se imprime." if a["estado"] == "anulada" else "!El acta no tiene períodos.")
                return redirect(url_for("fisca_acta.acta", id_acta=id_acta))
            tasas = FI.tasas(cur)
            lista = _planillas(cur, a, a["periodos"], tasas)
    if not solo:
        lista.insert(0, (f"acta_{a['nro_acta']}.pdf",
                         _pdf_acta(a, tasas, con_anexos=True).getvalue()))
    return _zip(lista, f"{'Planillas' if solo else 'Acta'} {a['nro_acta']} CUIT {a['cuit']}.zip")


@fisca_acta_bp.route("/actas/planillas")
def planillas_descargar():
    """
    Las planillas sin acta, con los datos de la pantalla del acta nueva. No
    graba nada: no numera, no crea el acta ni marca los períodos. Reclaman lo
    mismo que reclamaría el acta: si después se labra con los mismos datos,
    salen iguales salvo el número.
    """
    salida = _guardia(URL_ACTAS)
    if salida:
        return salida
    cuit = _cuit(request.args.get("cuit"))
    if not cuit:
        flash("!Indicá el CUIT del empleador (11 dígitos).")
        return redirect(url_for("fisca_acta.actas"))
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_esquema(cur):
                _aviso_esquema()
                return redirect(url_for("fisca_acta.actas"))
            a = dict(_vista_nueva(cur, cuit, request.args), nro_acta=None)
            volver = url_for("fisca_acta.acta_nueva", cuit=cuit, fecha_calculo=a["fecha_calculo"].isoformat(),
                             desde=a["periodo_desde"], hasta=a["periodo_hasta"], con_pagos_tarde=a["con_pagos_tarde"])
            try:
                calc = calcular(cur, cuit, a["fecha_calculo"], a["periodo_desde"], a["periodo_hasta"],
                                bool(a["con_pagos_tarde"]))
            except ValueError as e:
                flash("!" + str(e))
                return redirect(volver)
            if not calc["periodos"]:
                flash("!No hay nada que reclamar con esos datos: no se emiten planillas."
                      + (" Los períodos con deuda están en un acta cerrada: sus planillas se bajan desde esa acta."
                         if calc["afuera"] else ""))
                return redirect(volver)
            lista = _planillas(cur, a, calc["periodos"], FI.tasas(cur), calc["afuera"])
    return _zip(lista, f"Planillas CUIT {cuit} al {a['fecha_calculo']:%Y-%m-%d}.zip")


def _pdf_acta(a: dict, tasas: list, con_anexos: bool = False):
    """El PDF del acta. `con_anexos`: va con sus planillas y lo dice."""
    import pagos_pdf as P
    from reportlab.lib.units import cm
    from reportlab.platypus import Spacer, Table, TableStyle
    doc = P._Doc("Acta de fiscalización", a["nro_acta"], "BORRADOR — acta abierta" if a["estado"] == "abierta" else None)
    doc.datos("1. IDENTIFICACIÓN", [
        ("Acta N°", escape(a["nro_acta"])), ("Fecha y hora", P._fecha(a["fecha_acta"]) + (f" · {a['hora_acta']} h" if a["hora_acta"] else "")),
        ("Fiscalizador", escape(a["inspector"] or "") + (f" · DNI {escape(a['inspector_dni'])}" if a["inspector_dni"] else ""))])
    doc.datos("2. EMPLEADOR", [
        ("Razón social", escape(a["razon_social"] or "")), ("CUIT", P._cuit(a["cuit"])), ("Domicilio", escape(a["domicilio"] or "")),
        ("Actividad", escape(a["actividad"] or "")), ("Teléfono", escape(a["telefono"] or "")), ("Correo", escape(a["email"] or "")),
        ("Atiende", escape(a["representante"] or "") + (f" · DNI {escape(a['representante_dni'])}" if a["representante_dni"] else "")
         + (f" · {escape(a['representante_cargo'])}" if a["representante_cargo"] else ""))])
    doc.story.append(doc.P("3. DETERMINACIÓN DE LA DEUDA", fontSize=8, textColor=doc.MUTED, fontName="Helvetica-Bold", spaceAfter=3))
    doc.story.append(doc.P(escape(TEXTO_DETERMINACION), fontSize=8.5, leading=11.5, spaceAfter=6))
    per = lambda p: f"{p[4:]}/{p[:4]}"                                     # noqa: E731
    ajustada = es_ajustada(a)                  # con importes a mano, los períodos no suman el total determinado
    doc.tabla("DEUDA POR PERÍODO (intereses al " + P._fecha(a["fecha_calculo"]) + ")",
              ["Período", "Vence", "Liquidado", "Pagado", "Saldo", "Días", "Int. saldo", "Int. pagos tarde", "Total"],
              [[per(p["periodo"]), P._fecha(p["vencimiento"]), P._pesos(p["liquidado"]),
                P._pesos(_d(p["pagado_termino"]) + _d(p["pagado_tarde"])), P._pesos(p["saldo"]), str(p["dias_mora"]),
                P._pesos(p["interes_saldo"]), P._pesos(p["interes_pagos"]), P._pesos(p["total"])] for p in a["periodos"]],
              [1.5, 1.9, 2.0, 2.0, 2.0, 1.0, 1.9, 1.9, 2.3], derecha=(2, 3, 4, 5, 6, 7, 8),
              total=("Suma" if ajustada else "Total",
                     P._pesos(sum((_d(p["total"]) for p in a["periodos"]), Decimal("0")))))
    intereses = ([("Intereses resarcitorios", P._pesos(_d(a["interes_saldo"]) + _d(a["interes_pagos"])))] if ajustada else
                 [("Intereses resarcitorios del saldo", P._pesos(a["interes_saldo"])),
                  ("Intereses de pagos fuera de término", P._pesos(a["interes_pagos"]) if a["interes_pagos"] else "")])
    doc.datos("TOTALES", [("Deuda de capital" if ajustada else "Deuda (saldo de las cuotas)", P._pesos(a["deuda"])),
                          *intereses, ("TOTAL DETERMINADO", f"{P._pesos(a['total'])}")])
    if a["pagos"]:
        doc.tabla("4. PAGOS FUERA DE TÉRMINO",
                  ["Período", "Cobro", "Fecha", "Importe", "Días", "Interés"],
                  [[per(g["periodo"]), escape(g["nro_orden"] or str(g["id_orden"])), P._fecha(g["fecha_cobro"]),
                    P._pesos(g["importe"]), str(g["dias"]), P._pesos(g["interes"])] for g in a["pagos"]],
                  [2.0, 4.0, 2.2, 3.0, 1.3, 2.5], derecha=(3, 4, 5), total=("Total", P._pesos(sum((_d(g["interes"]) for g in a["pagos"]), Decimal("0")))))
    usadas = [t for t in tasas if a["periodos"] and t["vigencia_desde"] <= a["fecha_calculo"]
              and (t["vigencia_hasta"] is None or t["vigencia_hasta"] >= min(p["vencimiento"] for p in a["periodos"]))]
    if usadas:
        doc.story.append(doc.P(
            "Interés resarcitorio simple, del día siguiente al vencimiento hasta el pago o la fecha de cálculo, a la tasa "
            "mensual de ARCA vigente cada día (÷ 30): " + "; ".join(
                f"{P._fecha(t['vigencia_desde'])} a {P._fecha(t['vigencia_hasta']) if t['vigencia_hasta'] else 'la fecha'}: "
                f"{str(t['resarcitorio']).rstrip('0').rstrip('.').replace('.', ',')} % ({escape(t['resolucion'] or '')})"
                for t in usadas) + ".", fontSize=7, leading=9, textColor=doc.MUTED, spaceAfter=8))
    hasta = f" hasta el {P._fecha(a['fecha_pago'])}" if a["fecha_pago"] else ""
    lugar = f", en {escape(a['lugar_pago'])}" if a["lugar_pago"] else ""
    doc.story.append(doc.P("5. INTIMACIÓN", fontSize=8, textColor=doc.MUTED, fontName="Helvetica-Bold", spaceAfter=3))
    doc.story.append(doc.P(escape(TEXTO_INTIMACION).format(hasta=hasta, lugar=lugar), fontSize=8.5, leading=11.5, spaceAfter=6))
    if con_anexos:
        doc.story.append(doc.P(escape(TEXTO_ANEXOS), fontSize=8.5, leading=11.5, spaceAfter=6))
    if a["observaciones"]:
        doc.datos("OBSERVACIONES", [("", escape(a["observaciones"]))])
    doc.story.append(Spacer(1, 2.2 * cm))
    f = Table([["", "", ""], [doc.P("Firma del fiscalizador", alignment=1), "", doc.P("Firma y aclaración por el empleador", alignment=1)]],
              colWidths=[6.5 * cm, 3 * cm, 6.5 * cm], rowHeights=[1.2 * cm, None])
    f.setStyle(TableStyle([("LINEABOVE", (0, 1), (0, 1), 0.6, doc.MUTED), ("LINEABOVE", (2, 1), (2, 1), 0.6, doc.MUTED)]))
    doc.story.append(f)
    return doc.pdf(f"Acta {a['nro_acta']}")


# ─────────────────────────────────────────────────────────────────────────────
# Acuerdos de pago
# ─────────────────────────────────────────────────────────────────────────────

SQL_ACUERDO = """SELECT x.*, a.nro_acta, a.total AS total_acta, a.estado AS estado_acta, uc.nombre AS usuario_creacion,
                        ue.nombre AS usuario_estado
                   FROM fisca_acuerdo x JOIN fisca_acta a ON a.id = x.id_acta
                   LEFT JOIN s_usuarios uc ON uc.id = x.id_usuario_creacion
                   LEFT JOIN s_usuarios ue ON ue.id = x.id_usuario_estado"""


SQL_COBRADO_ACUERDO = """COALESCE((SELECT SUM(i.importe) FROM fisca_acuerdo_imputacion i
                                     JOIN ingreso_ordenes o ON o.id = i.id_orden AND o.estado <> 'anulado'
                                    WHERE i.id_acuerdo = x.id), 0)"""


def leer_acuerdo(cur, id_acuerdo: int) -> dict | None:
    cur.execute(SQL_ACUERDO + " WHERE x.id = %s", (id_acuerdo,))
    x = cur.fetchone()
    if x:
        cur.execute("SELECT * FROM fisca_acuerdo_cuota WHERE id_acuerdo = %s ORDER BY nro_cuota", (id_acuerdo,))
        x["cuotas"] = list(cur.fetchall())
    return x


@fisca_acta_bp.route("/acuerdos")
def acuerdos():
    salida = _guardia(URL_ACUERDOS)
    if salida:
        return salida
    estado = request.args.get("estado", "")
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_esquema(cur):
                _aviso_esquema()
                return render_template("fisca/acuerdos.html", filas=[], estado=estado, estados=ESTADOS_ACUERDO)
            cur.execute(f"""SELECT x.id, x.nro_acuerdo, x.cuit, x.razon_social, x.fecha_acuerdo, x.monto_deuda,
                                   x.interes_financiacion, x.monto_total, x.cantidad_cuotas, x.estado, x.id_acta, a.nro_acta,
                                   (SELECT MIN(c.vencimiento) FROM fisca_acuerdo_cuota c WHERE c.id_acuerdo = x.id) AS primera,
                                   (SELECT MAX(c.vencimiento) FROM fisca_acuerdo_cuota c WHERE c.id_acuerdo = x.id) AS ultima,
                                   {SQL_COBRADO_ACUERDO if RT.hay_esquema(cur) else 'NULL'} AS cobrado
                              FROM fisca_acuerdo x JOIN fisca_acta a ON a.id = x.id_acta
                             {'WHERE x.estado = %s' if estado in ESTADOS_ACUERDO else ''}
                             ORDER BY x.id DESC LIMIT 2000""", (estado,) if estado in ESTADOS_ACUERDO else ())
            filas = list(cur.fetchall())
    return render_template("fisca/acuerdos.html", filas=filas, estado=estado, estados=ESTADOS_ACUERDO)


@fisca_acta_bp.route("/actas/<int:id_acta>/acuerdo")
def acuerdo(id_acta):
    salida = _guardia(URL_ACUERDOS)
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_esquema(cur):
                _aviso_esquema()
                return redirect(url_for("fisca_acta.acuerdos"))
            a = leer_acta(cur, id_acta)
            if not a:
                flash("!No existe esa acta.")
                return redirect(url_for("fisca_acta.acuerdos"))
            id_x = request.args.get("id", type=int)
            x = None
            if id_x:
                x = leer_acuerdo(cur, id_x)
                if x and x["id_acta"] != id_acta:
                    x = None
            if not x:
                vivo = a["acuerdo_vigente"] or next((y for y in a["acuerdos"] if y["estado"] != "anulado"), None)
                x = leer_acuerdo(cur, vivo["id"]) if vivo else None
            if not x and a["estado"] != "cerrada":
                flash("!El acuerdo de pago se carga sobre un acta cerrada: primero cerrá el acta.")
                return redirect(url_for("fisca_acta.acta", id_acta=id_acta))
            par = parametros(cur)
            cobros = None
            if x and RT.hay_esquema(cur):
                cobros = FRA.estado_cobro(cur, x)
                cobros["recibos"] = FRA.recibos_de(cur, x["id"])
                cobros["vivos"] = sum(1 for r in cobros["recibos"] if r["estado"] != "anulado")
    if not x:
        hoy = datetime.date.today()
        x = {"id": None, "nro_acuerdo": "(se numera al guardar)", "estado": "vigente", "fecha_acuerdo": hoy,
             "monto_deuda": a["total"], "interes_financiacion": Decimal("0"), "monto_total": a["total"],
             "cantidad_cuotas": 1, "forma_pago": "", "lugar_pago": a["lugar_pago"] or par["lugar"],
             "representante": a["representante"] or "", "representante_dni": a["representante_dni"] or "",
             "representante_cargo": a["representante_cargo"] or "", "observaciones": "", "cuotas": []}
    con_recibos = bool(cobros and cobros["vivos"])
    return render_template("fisca/acuerdo.html", a=a, x=x, estados=ESTADOS_ACUERDO, cobros=cobros,
                           editable=x["estado"] == "vigente" and not con_recibos, con_recibos=con_recibos,
                           estados_cuota=ESTADOS_CUOTA, sin_esquema_cobros=bool(x.get("id")) and cobros is None,
                           puede_cobrar=bool(cobros and puede(URL_RECIBOS) and x["estado"] in FRA.ESTADOS_COBRABLES
                                             and cobros["falta_acuerdo"] >= CENT),
                           puede_recibos=puede(URL_RECIBOS), texto=TEXTO_ACUERDO.format(acta=a["nro_acta"]))


def leer_cronograma(form) -> tuple[list[tuple[int, datetime.date, Decimal]], list[str]]:
    errores, out = [], []
    for nro, fecha, importe in zip(form.getlist("cuota_nro"), form.getlist("cuota_fecha"), form.getlist("cuota_importe")):
        if not (fecha or "").strip() and not (importe or "").strip():
            continue
        f, imp = _fecha(fecha), leer_importe(importe)
        if not f or imp is None or imp <= 0:
            errores.append(f"La cuota {nro or '?'} no tiene fecha o importe válidos.")
            continue
        out.append((0, f, Decimal(str(imp)).quantize(CENT)))
    out.sort(key=lambda c: c[1])
    out = [(i + 1, f, imp) for i, (_, f, imp) in enumerate(out)]
    if not out and not errores:
        errores.append("Cargá al menos una cuota con fecha e importe.")
    return out, errores


@fisca_acta_bp.route("/actas/<int:id_acta>/acuerdo/guardar", methods=["POST"])
def acuerdo_guardar(id_acta):
    salida = _guardia(URL_ACUERDOS)
    if salida:
        return salida
    f = request.form
    id_x = f.get("id", type=int)
    cuotas, errores = leer_cronograma(f)
    fecha_acuerdo = _fecha(f.get("fecha_acuerdo"))
    if not fecha_acuerdo:
        errores.append("Falta la fecha del acuerdo.")
    if cuotas and fecha_acuerdo and cuotas[0][1] < fecha_acuerdo:
        errores.append("La primera cuota vence antes de la fecha del acuerdo.")
    volver = url_for("fisca_acta.acuerdo", id_acta=id_acta, id=id_x)
    if errores:
        for e in errores:
            flash("!" + e)
        return redirect(volver)
    t = lambda k, n: (f.get(k) or "").strip()[:n] or None             # noqa: E731
    with get_connection() as conn:
        try:
            with conn.cursor() as cur:
                a = leer_acta(cur, id_acta, bloquear=True)
                if not a or a["estado"] != "cerrada":
                    raise ErrorActa("El acuerdo de pago se carga sobre un acta cerrada.")
                deuda = _d(a["total"])
                total = sum((c[2] for c in cuotas), Decimal("0"))
                if total + Decimal("0.005") < deuda:
                    raise ErrorActa(f"El cronograma suma {_pesos(total)} y no cubre la deuda del acta ({_pesos(deuda)}): "
                                    "falta una cuota o un importe.")
                interes = total - deuda
                datos = {"fecha_acuerdo": fecha_acuerdo, "monto_deuda": deuda, "interes_financiacion": interes,
                         "monto_total": total, "cantidad_cuotas": len(cuotas), "forma_pago": t("forma_pago", 150),
                         "lugar_pago": t("lugar_pago", 300), "representante": t("representante", 200),
                         "representante_dni": t("representante_dni", 20), "representante_cargo": t("representante_cargo", 100),
                         "observaciones": t("observaciones", 1000)}
                if id_x:
                    cur.execute("SELECT * FROM fisca_acuerdo WHERE id = %s FOR UPDATE", (id_x,))
                    x = cur.fetchone()
                    if not x or x["id_acta"] != id_acta:
                        raise ErrorActa("Ese acuerdo no es de esta acta.")
                    if x["estado"] != "vigente":
                        raise ErrorActa("El acuerdo ya no está vigente: no se modifica.")
                    if RT.hay_esquema(cur) and FRA.tiene_recibos(cur, id_x):
                        raise ErrorActa("El acuerdo ya tiene recibos: no se modifica. Para rehacerlo, anulá los recibos "
                                        "(Tesorería → Anulaciones) o anulá el acuerdo y cargá otro.")
                    cur.execute(f"UPDATE fisca_acuerdo SET {', '.join(k + ' = %s' for k in datos)} WHERE id = %s",
                                list(datos.values()) + [id_x])
                    cur.execute("DELETE FROM fisca_acuerdo_cuota WHERE id_acuerdo = %s", (id_x,))
                else:
                    if a["acuerdo_vigente"]:
                        raise ErrorActa(f"El acta ya tiene el acuerdo {a['acuerdo_vigente']['nro_acuerdo']} vigente.")
                    if any(y["estado"] == "cancelado" for y in a["acuerdos"]):
                        raise ErrorActa("El acta tiene un acuerdo cancelado: la deuda quedó saldada.")
                    datos.update(nro_acuerdo=numero(cur, "AP", "fisca_acuerdo", fecha_acuerdo), id_acta=id_acta,
                                 cuit=a["cuit"], razon_social=a["razon_social"], id_usuario_creacion=_uid(), estado="vigente")
                    cur.execute(f"INSERT INTO fisca_acuerdo ({', '.join(datos)}) VALUES ({', '.join(['%s'] * len(datos))})",
                                list(datos.values()))
                    id_x = cur.lastrowid
                cur.executemany("INSERT INTO fisca_acuerdo_cuota (id_acuerdo, nro_cuota, vencimiento, importe) "
                                "VALUES (%s, %s, %s, %s)", [(id_x, n, fe, imp) for n, fe, imp in cuotas])
            conn.commit()
            flash(f"Acuerdo guardado: {len(cuotas)} cuota(s) por {_pesos(total)}"
                  + (f" (interés de financiación {_pesos(interes)})." if interes > 0 else ", sin interés de financiación."))
            return redirect(url_for("fisca_acta.acuerdo", id_acta=id_acta, id=id_x))
        except ErrorActa as e:
            conn.rollback()
            flash("!" + str(e))
            return redirect(volver)
        except Exception:
            conn.rollback()
            raise


@fisca_acta_bp.route("/acuerdos/<int:id_acuerdo>/estado", methods=["POST"])
def acuerdo_estado(id_acuerdo):
    salida = _guardia(URL_ACUERDOS)
    if salida:
        return salida
    accion = request.form.get("accion")
    motivo = (request.form.get("motivo") or "").strip()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM fisca_acuerdo WHERE id = %s FOR UPDATE", (id_acuerdo,))
            x = cur.fetchone()
            if not x:
                flash("!No existe ese acuerdo.")
                return redirect(url_for("fisca_acta.acuerdos"))
            nuevo = ACCIONES_ACUERDO.get(accion)
            if not nuevo:
                flash("!Acción desconocida.")
            elif x["estado"] != "vigente":
                flash("!El acuerdo ya no está vigente.")
            elif not motivo:
                flash("!Escribí el motivo.")
            else:
                cur.execute("""UPDATE fisca_acuerdo SET estado = %s, fecha_estado = NOW(), id_usuario_estado = %s,
                                      motivo_estado = %s WHERE id = %s AND estado = 'vigente'""",
                            (nuevo, _uid(), motivo[:255], id_acuerdo))
                conn.commit()
                flash(f"Acuerdo {x['nro_acuerdo']}: {ESTADOS_ACUERDO[nuevo][0].lower()}.")
    return redirect(url_for("fisca_acta.acuerdo", id_acta=x["id_acta"], id=id_acuerdo))


def _cuentas_cobro(cur) -> list[dict]:
    cur.execute(f"""SELECT id, nombre, tipo_de_cuenta, numero_de_cuenta, predeterminada FROM c_cuentas_de_fondos
                     WHERE habilitada = 1 AND tipo_de_cuenta IN ({','.join(['%s'] * len(FRA.TIPOS_CUENTA_COBRO))})
                     ORDER BY predeterminada DESC, tipo_de_cuenta, nombre""", FRA.TIPOS_CUENTA_COBRO)
    out = list(cur.fetchall())
    for c in out:
        c["texto"] = (f"{c['nombre']} · {'Banco' if c['tipo_de_cuenta'] == 'B' else 'Caja'}"
                      + (f" {c['numero_de_cuenta']}" if c["numero_de_cuenta"] else ""))
    return out


@fisca_acta_bp.route("/acuerdos/<int:id_acuerdo>/cobrar", methods=["GET", "POST"])
def acuerdo_cobrar(id_acuerdo):
    """El recibo de fiscalización desde el acuerdo: las cuotas, la cuenta y la
    fecha (como la cobranza de acuerdos de gestion_adm). Lo que llega por el
    banco conviene emitirlo desde la acreditación (Emisión de Recibos): queda
    conciliado."""
    salida = _guardia(URL_RECIBOS)
    if salida:
        return salida
    from fisca_recibos import leer_imputaciones
    from tesoreria_movimientos import _fecha_valida
    errores: list[str] = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_esquema(cur) or not RT.hay_esquema(cur):
                flash(f"!Falta correr {RT.SQL_ESQUEMA} en la base (DBeaver, como root).")
                return redirect(url_for("fisca_acta.acuerdos"))
            x = leer_acuerdo(cur, id_acuerdo)
            if not x:
                flash("!No existe ese acuerdo.")
                return redirect(url_for("fisca_acta.acuerdos"))
            volver = url_for("fisca_acta.acuerdo", id_acta=x["id_acta"], id=id_acuerdo)
            if x["estado"] not in FRA.ESTADOS_COBRABLES:
                flash(f"!El acuerdo está {ESTADOS_ACUERDO[x['estado']][0].lower()}: no se cobra.")
                return redirect(volver)
            est = FRA.estado_cobro(cur, x)
            if est["falta_acuerdo"] < CENT:
                flash("!El acuerdo no debe nada.")
                return redirect(volver)
            cuentas = _cuentas_cobro(cur)
    hoy = datetime.date.today()
    f = request.form
    fecha = _fecha(f.get("fecha")) if request.method == "POST" else hoy
    id_cuenta = f.get("id_cuenta", type=int) if request.method == "POST" else next(
        (c["id"] for c in cuentas if c["predeterminada"]), cuentas[0]["id"] if cuentas else None)
    obs = " ".join((f.get("observaciones") or "").split())[:250] if request.method == "POST" else ""
    primera = next((c for c in est["cuotas"] if c["saldo"] >= CENT), None)
    imput = dict(leer_imputaciones(f)) if request.method == "POST" else (
        {primera["id"]: primera["saldo"]} if primera else {})

    if request.method == "POST":
        if not fecha:
            errores.append("Falta la fecha del cobro.")
        if not id_cuenta:
            errores.append("Elegí la cuenta de fondos.")
        if not errores:
            conn = get_connection()
            try:
                conn.begin()
                with conn.cursor() as cur:
                    r = FRA.emitir(cur, id_acuerdo=id_acuerdo, imputaciones=list(imput.items()), uid=_uid(),
                                   fecha=fecha, id_cuenta=id_cuenta, observaciones=obs or None, fecha_valida=_fecha_valida)
                conn.commit()
            except (FRA.ErrorCobro, RT.ErrorTalonario) as ex:
                conn.rollback()
                errores.append(str(ex))
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            if not errores:
                flash(f"Recibo de fiscalización {r['nro']} por {_pesos(r['total'])}: {_pesos(r['capital'])} de cuota "
                      f"sindical del acta y {_pesos(r['interes'])} de intereses."
                      + (f" El acuerdo {r['nro_acuerdo']} quedó pagado." if r["acuerdo_cancelado"] else ""))
                return redirect(url_for("fisca_rec.recibo", id_orden=r["id_orden"]))
    return render_template("fisca/acuerdo_cobrar.html", x=x, est=est, cuentas=cuentas, fecha=fecha or hoy,
                           id_cuenta=id_cuenta, obs=obs, imput=imput, errores=errores, estados_cuota=ESTADOS_CUOTA,
                           volver=volver, hoy=hoy)


@fisca_acta_bp.route("/acuerdos/<int:id_acuerdo>/pdf")
def acuerdo_pdf(id_acuerdo):
    salida = _guardia(URL_ACUERDOS)
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            x = leer_acuerdo(cur, id_acuerdo)
            a = leer_acta(cur, x["id_acta"]) if x else None
    if not x:
        flash("!No existe ese acuerdo.")
        return redirect(url_for("fisca_acta.acuerdos"))
    if x["estado"] == "anulado":
        flash("!El acuerdo está anulado: no se imprime.")
        return redirect(url_for("fisca_acta.acuerdo", id_acta=x["id_acta"], id=id_acuerdo))
    import pagos_pdf as P
    import institucion
    from reportlab.lib.units import cm
    from reportlab.platypus import Spacer, Table, TableStyle
    doc = P._Doc("Acuerdo de pago", x["nro_acuerdo"],
                 None if x["estado"] == "vigente" else ESTADOS_ACUERDO[x["estado"]][0].upper())
    inst = institucion.obtener()
    doc.datos("PARTES", [
        ("Sindicato", escape(P._txt(inst.get("nombre")))),
        ("Empleador", escape(x["razon_social"] or "") + f" · CUIT {P._cuit(x['cuit'])}"),
        ("En representación", escape(x["representante"] or "") + (f" · DNI {escape(x['representante_dni'])}" if x["representante_dni"] else "")
         + (f" · {escape(x['representante_cargo'])}" if x["representante_cargo"] else "")),
        ("Fecha", P._fecha(x["fecha_acuerdo"])), ("Acta de fiscalización", escape(x["nro_acta"]))])
    doc.datos("DEUDA", [("Deuda determinada en el acta", P._pesos(x["monto_deuda"])),
                        ("Interés de financiación", P._pesos(x["interes_financiacion"])),
                        ("Total a pagar", P._pesos(x["monto_total"])), ("Cuotas", str(x["cantidad_cuotas"]))])
    if a and a["periodos"]:
        doc.story.append(doc.P("Períodos: " + ", ".join(f"{p['periodo'][4:]}/{p['periodo'][:4]}" for p in a["periodos"]) + ".",
                               fontSize=8, textColor=doc.MUTED, spaceAfter=6))
    doc.tabla("CRONOGRAMA", ["Cuota", "Vencimiento", "Importe"],
              [[str(c["nro_cuota"]), P._fecha(c["vencimiento"]), P._pesos(c["importe"])] for c in x["cuotas"]],
              [3.0, 5.0, 5.0], derecha=(2,), total=("Total", P._pesos(x["monto_total"])))
    doc.datos("PAGO", [("Forma de pago", escape(x["forma_pago"] or "")), ("Lugar de pago", escape(x["lugar_pago"] or ""))])
    doc.story.append(doc.P(escape(TEXTO_ACUERDO.format(acta=x["nro_acta"])), fontSize=8.5, leading=11.5, spaceAfter=6))
    if x["observaciones"]:
        doc.datos("OBSERVACIONES", [("", escape(x["observaciones"]))])
    doc.story.append(Spacer(1, 2.2 * cm))
    f = Table([["", "", ""], [doc.P("Por el sindicato", alignment=1), "", doc.P("Por el empleador", alignment=1)]],
              colWidths=[6.5 * cm, 3 * cm, 6.5 * cm], rowHeights=[1.2 * cm, None])
    f.setStyle(TableStyle([("LINEABOVE", (0, 1), (0, 1), 0.6, doc.MUTED), ("LINEABOVE", (2, 1), (2, 1), 0.6, doc.MUTED)]))
    doc.story.append(f)
    return P.respuesta(doc.pdf(f"Acuerdo {x['nro_acuerdo']}"), f"Acuerdo {x['nro_acuerdo']} CUIT {x['cuit']}.pdf")


# ─────────────────────────────────────────────────────────────────────────────
# Fiscalizadores
# ─────────────────────────────────────────────────────────────────────────────

CAMPOS_FISCALIZADOR = {"apellido_nombres": 150, "dni": 20, "cargo": 100, "telefono": 50, "email": 150,
                       "observaciones": 500}


def _fiscalizador_form(cur, form, id_fz) -> tuple[dict, list[str]]:
    v = {k: (form.get(k) or "").strip()[:n] or None for k, n in CAMPOS_FISCALIZADOR.items()}
    errores = []
    if v["apellido_nombres"]:
        v["apellido_nombres"] = v["apellido_nombres"].upper()
    else:
        errores.append("Falta el apellido y nombre.")
    if v["dni"]:
        v["dni"] = re.sub(r"\D", "", v["dni"]) or None
        if v["dni"] and not 6 <= len(v["dni"]) <= 9:
            errores.append("El DNI tiene que tener entre 6 y 9 dígitos.")
        elif v["dni"]:
            cur.execute("SELECT apellido_nombres FROM fisca_fiscalizador WHERE dni = %s AND id <> %s", (v["dni"], id_fz or 0))
            otro = cur.fetchone()
            if otro:
                errores.append(f"El DNI {v['dni']} ya es de {otro['apellido_nombres']}.")
    if v["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v["email"]):
        errores.append("El correo no es válido.")
    v["id_usuario"] = form.get("id_usuario", type=int) or None
    v["activo"] = 1 if form.get("activo") == "1" else 0
    return v, errores


@fisca_acta_bp.route("/fiscalizadores", methods=["GET", "POST"])
def fiscalizadores():
    salida = _guardia(URL_FISCALIZADORES)
    if salida:
        return salida
    errores, registro = [], None
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT COUNT(*) AS n FROM information_schema.tables
                            WHERE table_schema = DATABASE() AND table_name = 'fisca_fiscalizador'""")
            if not cur.fetchone()["n"] or falta_esquema(cur):
                _aviso_esquema()
                return render_template("fisca/fiscalizadores.html", filas=[], registro=None, usuarios=[],
                                       errores=[], abrir_ficha=False)
            if request.method == "POST":
                accion = request.form.get("accion")
                id_fz = request.form.get("id", type=int)
                try:
                    if accion == "guardar":
                        v, errores = _fiscalizador_form(cur, request.form, id_fz)
                        if not errores:
                            if id_fz:
                                cur.execute(f"UPDATE fisca_fiscalizador SET {', '.join(k + ' = %s' for k in v)} WHERE id = %s",
                                            list(v.values()) + [id_fz])
                                flash(f"Fiscalizador {v['apellido_nombres']} actualizado. Las actas ya labradas conservan "
                                      "el nombre y el DNI con que se imprimieron.")
                            else:
                                cur.execute(f"INSERT INTO fisca_fiscalizador ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))})",
                                            list(v.values()))
                                flash(f"Fiscalizador {v['apellido_nombres']} agregado.")
                            conn.commit()
                            return redirect(url_for("fisca_acta.fiscalizadores"))
                        registro = {**v, "id": id_fz}
                    elif accion in ("baja", "reactivar"):
                        cur.execute("UPDATE fisca_fiscalizador SET activo = %s WHERE id = %s",
                                    (1 if accion == "reactivar" else 0, id_fz))
                        conn.commit()
                        flash("Fiscalizador " + ("reactivado." if accion == "reactivar" else "desactivado: deja de ofrecerse en las actas."))
                        return redirect(url_for("fisca_acta.fiscalizadores"))
                    elif accion == "borrar":
                        cur.execute("SELECT COUNT(*) AS n FROM fisca_acta WHERE id_fiscalizador = %s", (id_fz,))
                        if cur.fetchone()["n"]:
                            flash("!Figura en actas: no se elimina, se desactiva.")
                        else:
                            cur.execute("DELETE FROM fisca_fiscalizador WHERE id = %s", (id_fz,))
                            conn.commit()
                            flash("Fiscalizador eliminado.")
                        return redirect(url_for("fisca_acta.fiscalizadores"))
                except Exception:
                    conn.rollback()
                    raise
            cur.execute("""SELECT f.*, u.nombre AS usuario,
                                  (SELECT COUNT(*) FROM fisca_acta a WHERE a.id_fiscalizador = f.id) AS actas,
                                  (SELECT COUNT(*) FROM fisca_acta a WHERE a.id_fiscalizador = f.id AND a.estado = 'abierta') AS abiertas,
                                  (SELECT MAX(a.fecha_acta) FROM fisca_acta a WHERE a.id_fiscalizador = f.id) AS ultima
                             FROM fisca_fiscalizador f LEFT JOIN s_usuarios u ON u.id = f.id_usuario
                            ORDER BY f.apellido_nombres""")
            filas = list(cur.fetchall())
            if registro is None:
                if request.args.get("edit", type=int):
                    registro = next((f for f in filas if f["id"] == request.args.get("edit", type=int)), None)
                    if not registro:
                        flash("!No existe ese fiscalizador.")
                elif request.args.get("nuevo"):
                    registro = {"activo": 1}
            cur.execute("SELECT id, nombre, email FROM s_usuarios WHERE activo = 1 OR id = %s ORDER BY nombre",
                        ((registro or {}).get("id_usuario") or 0,))
            usuarios = list(cur.fetchall())
    return render_template("fisca/fiscalizadores.html", filas=filas, registro=registro, usuarios=usuarios,
                           errores=errores, abrir_ficha=registro is not None)
