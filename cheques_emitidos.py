"""
cheques_emitidos.py — Tesorería › Cheques Emitidos (/tesoreria/cheques_emitidos).

Pedido del 09/12/2026: «en tesorería agregar valores de terceros y cheques
emitidos como en gestion_adm». Portado de `gestion_adm/cheques_emitidos.py` con
el sistema de estilos de acá. Es solo consulta.

POR QUÉ
Los cheques propios salen en Emisión de Pagos y en las extracciones, pero no
había dónde preguntar «qué cheques tengo en la calle»: cuáles falta que el banco
debite, cuándo, de qué cuenta y a quién se le dieron. Pagos Emitidos muestra el
pago entero: uno con seis cheques diferidos es un renglón, y lo que el banco va
a debitar mes a mes no aparecía en ningún lado. Al 09/12/2026, 26 cheques con
fecha desde el 01/11/2026 (los de AEDA, diferidos hasta febrero de 2027).

DE DÓNDE SALE CADA CHEQUE
De `c_debitos_creditos_bancarios` (tipo «cheque»): el lado libro de la
conciliación, un renglón por cheque, que escribe movimientos_fondos.py para los
pagos (uno por instrumento) y para las extracciones (`registrar_cheques`). Es
exactamente lo que el banco debita de a uno y lo que la conciliación vincula
(`conciliacion_comprobantes.id_debito_credito`). En gestion_adm se partía del
instrumento del pago porque ahí la migración dejó cheques repetidos; acá cada
cheque tiene un solo renglón (el instrumento de $ 0 sin número que trajo AEDA
no lo tiene, y está bien: no es un cheque).

LAS FECHAS
- Fecha de pago: la del cheque, cuando el beneficiario lo puede cobrar
  (`COALESCE(dc.fecha_emision, mf.fecha)`, la misma que usa la conciliación).
- Emisión: la del pago o la extracción (`mf.fecha`).

EL ESTADO SE CALCULA, NO SE LEE
`c_debitos_creditos_bancarios.estado` queda en «emitido» para siempre (solo
cambia a «anulado»). Lo que dice que el banco debitó un cheque es la conciliación:
- Debitado: el cheque está en un grupo de una conciliación; se muestra la fecha
  del débito del extracto.
- Debitado, anterior a la conciliación: su fecha de pago es anterior al corte de
  la cuenta (conciliacion.corte_cuenta: el 01/11/2026 o la primera conciliación
  de la cuenta, si es posterior). La conciliación da por conciliado lo anterior
  del libro —el historial de AEDA—: no hay extracto contra qué verlo.
- Anulado: el pago o la extracción se anularon.
- Pendiente: todo lo demás. Con fecha futura, todavía no se puede cobrar; con la
  fecha cumplida, el beneficiario ya lo puede presentar (o el banco lo debitó y
  falta conciliarlo).

No anula ni cambia estados: el cheque se anula anulando el pago o la extracción
(Anulaciones) y se da por debitado conciliando el extracto.

QUÉ CAMBIA RESPECTO DE GESTION_ADM
- Trae todos los cheques y filtra en el navegador (unos 360, la mayoría de las
  extracciones de AEDA); el Excel sale de la grilla.
- Sin «rechazado»: lo marcaba la migración de gestion_adm; acá no hay.
- Filtro por origen (pagos o extracciones).
"""

from __future__ import annotations

import datetime
import re
from collections import OrderedDict

from flask import Blueprint, flash, redirect, render_template, request, url_for

import conciliacion as conc_mod
from db import get_connection, puede, validasesion
from numeracion import sql_nro_orden_visible, sql_nro_visible
from tesoreria_movimientos import BENEFICIARIO

cheques_bp = Blueprint("cheques", __name__, url_prefix="/tesoreria")

URL = "/tesoreria/cheques_emitidos"

#: estado → (texto, tipo de ui.estado).
ESTADOS = OrderedDict([
    ("pendiente", ("Pendiente", "info")),
    ("debitado",  ("Debitado", "ok")),
    ("anulado",   ("Anulado", "neutro")),
])
ORIGENES = OrderedDict([("pago", "Pagos"), ("extraccion", "Extracciones")])
TIPOS_CHEQUE = {"al_dia": "Al día", "diferido": "Diferido"}

#: Cuántos días antes de su fecha un cheque pendiente empieza a avisar: los que
#: el banco puede debitar esta semana.
DIAS_AVISO = 7

#: Pasado esto desde la fecha de pago sin que el banco lo debite, vale la pena
#: preguntar: el plazo de presentación de un cheque es de 30 días.
DIAS_SIN_COBRAR = 30

#: Un renglón por cheque. Lo que dice la conciliación se agrupa una vez por
#: consulta (solo sobre los renglones de cheques), no una subconsulta por fila.
SQL_CHEQUES = f"""
    SELECT dc.id, dc.cheque_numero, dc.importe_debito AS importe, NULLIF(dc.a_la_orden, '') AS a_la_orden,
           dc.c_chequerasId AS id_chequera, q.descripcion AS chequera, q.tipo_cheque,
           COALESCE(dc.fecha_emision, mf.fecha) AS fecha_cheque, mf.fecha AS fecha_emision,
           mf.c_cuentas_de_fondosId AS id_cuenta, cf.nombre AS cuenta,
           mf.pago_pagosId AS id_pago, {sql_nro_visible('p')} AS nro_pago,
           p.id_orden, o.clase, {sql_nro_orden_visible('o')} AS nro_orden, ({BENEFICIARIO}) AS beneficiario,
           mf.c_movimiento_entre_cuentasId AS id_mov, mc.tipo_movimiento,
           COALESCE(i.cruzado, 0) AS cruzado, COALESCE(i.al_portador, 0) AS al_portador,
           (mf.fecha_anulacion IS NOT NULL OR dc.estado = 'anulado' OR COALESCE(p.estado, '') = 'anulado') AS anulado,
           conc.id_conciliacion, conc.fecha_debito, conc.ref_debito, conc.concepto_debito, conc.n_ext,
           h.primera AS inicio_conc
      FROM c_debitos_creditos_bancarios dc
      JOIN c_movimientos_de_fondos mf ON mf.id = dc.c_movimientos_de_fondosId
      LEFT JOIN c_cuentas_de_fondos cf ON cf.id = mf.c_cuentas_de_fondosId
      LEFT JOIN c_chequeras q ON q.id = dc.c_chequerasId
      LEFT JOIN pago_pagos p ON p.id = mf.pago_pagosId
      LEFT JOIN pago_ordenes o ON o.id = p.id_orden
      -- El instrumento del pago (cruzado, al portador): el renglón del banco lleva su referencia
      -- o «INST-<id>» (movimientos_fondos._sincronizar_banco).
      LEFT JOIN pago_pagos_instrumentos i
             ON i.id_pago = p.id AND COALESCE(NULLIF(i.nro_referencia, ''), CONCAT('INST-', i.id)) = dc.nro_referencia
      LEFT JOIN c_movimiento_entre_cuentas mc ON mc.id = mf.c_movimiento_entre_cuentasId
      LEFT JOIN (SELECT cc.id_debito_credito, MIN(g.id_conciliacion) AS id_conciliacion,
                        MIN(e.fecham) AS fecha_debito, MIN(e.ref_nro) AS ref_debito,
                        MIN(e.concepto) AS concepto_debito, COUNT(DISTINCT ci.id) AS n_ext
                   FROM conciliacion_comprobantes cc
                   JOIN conciliacion_grupos g ON g.id = cc.id_grupo
                   LEFT JOIN conciliacion_items ci ON ci.id_grupo = g.id AND ci.estado = 'conciliado'
                   LEFT JOIN c_extractos_bancarios e ON e.id = ci.id_extracto
                  WHERE cc.id_debito_credito IN (SELECT x.id FROM c_debitos_creditos_bancarios x
                                                  WHERE x.tipo_instrumento = 'cheque')
                  GROUP BY cc.id_debito_credito) conc ON conc.id_debito_credito = dc.id
      LEFT JOIN (SELECT id_cuenta, MIN(fecha_desde) AS primera FROM conciliacion_header GROUP BY id_cuenta) h
             ON h.id_cuenta = mf.c_cuentas_de_fondosId
     WHERE dc.tipo_instrumento = 'cheque'
     ORDER BY fecha_cheque, dc.cheque_numero, dc.id"""


def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(URL):
        flash("!No tenés permiso para los cheques emitidos.")
        return redirect(url_for("menu"))
    return None


def _solo_digitos(v) -> str:
    return re.sub(r"\D", "", str(v or "")).lstrip("0")


def completar(r: dict, corte_global: datetime.date | None, hoy: datetime.date) -> dict:
    """El estado, el aviso y lo que se decide en Python. `corte_global`: la
    fecha de corte de la conciliación (conciliacion.fecha_corte)."""
    r["importe"] = float(r["importe"] or 0)
    cortes = [x for x in (corte_global, r.get("inicio_conc")) if x]
    r["corte"] = max(cortes) if cortes else None
    r["debitado_por"] = None
    if r["anulado"]:
        r["estado"] = "anulado"
    elif r.get("id_conciliacion"):
        r["estado"], r["debitado_por"] = "debitado", "conciliacion"
    elif r["corte"] and r["fecha_cheque"] and r["fecha_cheque"] < r["corte"]:
        r["estado"], r["debitado_por"] = "debitado", "anterior"
    else:
        r["estado"] = "pendiente"
    r["dias"] = (r["fecha_cheque"] - hoy).days if r["fecha_cheque"] else None
    r["aviso"] = ""
    if r["estado"] == "pendiente" and r["dias"] is not None:
        r["aviso"] = "al_cobro" if r["dias"] < 0 else ("semana" if r["dias"] <= DIAS_AVISO else "")
    # La conciliación empareja por número, CUIT, fecha o importe: si el débito
    # vinculado trae otro número de cheque (dos del mismo importe cruzados), se
    # avisa. Es justo lo que hay que revisar.
    ref, nro = _solo_digitos(r.get("ref_debito")), _solo_digitos(r.get("cheque_numero"))
    r["debito_otro_numero"] = bool(r["debitado_por"] == "conciliacion" and (r.get("n_ext") or 0) == 1
                                   and r.get("ref_debito") and ref != nro)
    r["origen"] = "pago" if r["id_pago"] else "extraccion"
    r["quien"] = r.get("beneficiario") or r.get("a_la_orden") or ""
    return r


def listar(cur, hoy: datetime.date | None = None) -> list[dict]:
    hoy = hoy or datetime.date.today()
    corte = conc_mod.fecha_corte(cur)
    cur.execute(SQL_CHEQUES)
    return [completar(r, corte, hoy) for r in cur.fetchall()]


def situacion(filas: list[dict]) -> dict:
    """Los avisos de arriba, de TODO lo pendiente: el estado de situación,
    que dice lo mismo se mire lo que se mire en la grilla."""
    pend = [r for r in filas if r["estado"] == "pendiente"]
    semana = [r for r in pend if r["aviso"] == "semana"]
    al_cobro = [r for r in pend if r["aviso"] == "al_cobro"]

    def suma(lista):
        return round(sum(r["importe"] for r in lista), 2)
    return {"n": len(pend), "importe": suma(pend),
            "ultimo": max((r["fecha_cheque"] for r in pend if r["fecha_cheque"]), default=None),
            "semana": len(semana), "imp_semana": suma(semana),
            "al_cobro": len(al_cobro), "imp_al_cobro": suma(al_cobro)}


@cheques_bp.route("/cheques_emitidos")
def lista():
    """Los cheques propios emitidos, con lo que falta debitar."""
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            filas = listar(cur)
            corte = conc_mod.fecha_corte(cur)
    cuentas = sorted({(r["id_cuenta"], r["cuenta"] or "") for r in filas}, key=lambda c: c[1])
    puede_conc = puede(conc_mod.URL_CONC)
    for r in filas:
        r["url"] = (url_for("pagos.orden", id_orden=r["id_orden"]) if r["id_orden"] else
                    url_for("tes_mov.movimiento", id_movimiento=r["id_mov"]) if r["id_mov"] else None)
        r["url_conc"] = (url_for("conc.detalle", id_conc=r["id_conciliacion"])
                         if r["id_conciliacion"] and puede_conc else None)
    estado = request.args.get("estado", "pendiente")
    aviso = request.args.get("aviso", "")
    return render_template("tesoreria/cheques_emitidos.html", filas=filas, situacion=situacion(filas),
                           cuentas=cuentas, estados=ESTADOS, origenes=ORIGENES, tipos_cheque=TIPOS_CHEQUE,
                           dias_aviso=DIAS_AVISO, dias_sin_cobrar=DIAS_SIN_COBRAR, corte=corte,
                           estado_inicial=estado if estado in ESTADOS or estado == "" else "pendiente",
                           aviso_inicial=aviso if aviso in ("semana", "al_cobro") else "",
                           url_emitidos=url_for("pagos.emitidos") if puede(url_for("pagos.emitidos")) else None)
