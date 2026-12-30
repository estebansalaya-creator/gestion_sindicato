"""
tesoreria_ingresos.py — Panel de Ingresos (`/tesoreria/ingresos`, menú 79).

Pedido del 23/12/2026: «necesito un panel de control de ingresos», «que sea por
ingresos percibidos, si un recibo tiene valores a depositar calcule los valores
con vto dentro del periodo». El Panel de Control de Tesorería (tesoreria_panel.py)
es otra cosa: lo pendiente y los saldos de hoy. Este dice cuánto entró, por mes,
concepto, cuenta y empleador.

    /tesoreria/ingresos            el panel: ?mes_desde, ?mes_hasta, ?motivo, ?cuenta
    /tesoreria/ingresos/detalle    los cobros de un mes: ?mes, ?motivo, ?cuenta

DE DÓNDE SALE
De las órdenes de ingreso confirmadas (`ingreso_ordenes`). El recibo de cuota
sindical, el de fiscalización y el del afiliado SON una orden de ingreso con
talonario: leer una sola tabla es lo que evita sumar dos veces el mismo cobro.
El concepto es el motivo del renglón, no la clase: la cuota social YMCA que
registró AEDA es «varios» y la del sistema «afiliado», y las dos son YMCA.
La cuenta sale de `ingreso_ordenes_cuentas` (los recibos de AEDA no tienen
`ingreso_ordenes.id_cuenta`).

PERCIBIDO (SQL_COBROS): cada orden se parte en cobros, con su fecha
  · lo que entró a un banco o a la caja: la fecha del recibo;
  · cada cheque de un recibo que entró a una cartera (cuenta tipo R): depositado,
    la fecha del DEPÓSITO (decidido por Esteban, 28/12/2026: así se compara con
    el banco); sin depositar, su VENCIMIENTO. Sin vencimiento ni depósito
    cargados, la fecha del recibo. Un cheque rechazado o anulado
    no se percibió: no cuenta. La cuenta es la del banco donde se depositó
    (pedido del 28/12/2026: el depósito es cobranza percibida de ese banco), y la
    cartera mientras no se deposite: cuenta una sola vez, en una o en la otra;
  · lo que entró a la cartera sin un cheque cargado que lo explique: la fecha
    del recibo (la orden AEDA-RC-18056, por ejemplo).

CRÉDITOS DE GASTOS
Un motivo cuya cuenta contable es de egresos (clase 5) es la devolución de un
gasto —el ajuste del impuesto Ley 25413, por ejemplo—, no un ingreso: no entra en
el panel (pedido de Esteban, 28/12/2026). Se mira la cuenta del motivo, así uno
nuevo queda afuera solo.

CRÉDITOS SIN COMPROBANTE (solo diciembre de 2026)
El mes en que arrancó la conciliación, lo que el banco acreditó y todavía no
tiene comprobante se suma como un concepto aparte, para que cada cuenta bancaria
coincida con los créditos de su extracto (pedido de Esteban, 29/12/2026). Sale
solo al registrar el comprobante: el recibo cuenta y el crédito deja de contar.
No entran los créditos conciliados o con excepción (un rechazo de cheque), ni los
que una regla de Clasificación da por gasto o pase entre cuentas propias.
Con ese mes solo elegido, el panel compara cada cuenta bancaria con su extracto
(`contra_extracto`). Los depósitos de valores de terceros van detallados, cheque
por cheque, en cualquier período (`depositos_de_valores`).

El mes en curso incluye los cheques que vencen de acá a fin de mes; el
indicador «Este mes, hasta hoy» no.

CHEQUES REPETIDOS
El mismo cheque (número sin ceros a la izquierda e importe) en dos recibos
vigentes suma dos veces. Pasa con recibos de AEDA vueltos a emitir en el sistema.
No se descuenta solo —habría que elegir cuál de los dos recibos vale—: el panel
avisa y, al anular el que sobra, el número se corrige.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from flask import Blueprint, flash, redirect, render_template, request, url_for

from db import get_connection, puede, validasesion

tes_ing_bp = Blueprint("tes_ing", __name__, url_prefix="/tesoreria")

URL = "/tesoreria/ingresos"
MAX_MESES = 36
MESES_DEFECTO = 12

_VALORES_DE_ORDEN = """(SELECT DISTINCT id_ingreso, id_valor FROM c_valores_de_terceros_movimientos
                         WHERE id_ingreso IS NOT NULL)"""

#: Un dato del último depósito no anulado de un cheque depositado (como valores_terceros.deposito_del_valor):
#: el banco que lo recibió (el debe) o la fecha. NULL si no está depositado o AEDA no dejó el movimiento.
_DEL_DEPOSITO = """(SELECT {campo}
                      FROM c_valores_de_terceros_movimientos vb
                      JOIN c_movimiento_entre_cuentas mb ON mb.id = vb.id_movimiento_cuentas AND mb.fecha_anulacion IS NULL
                      JOIN c_movimiento_entre_cuentas_det d ON d.id_movimiento = mb.id AND d.debe > 0
                     WHERE vb.id_valor = v.id AND vb.estado_nuevo = 'depositado' AND v.estado = 'depositado'
                     ORDER BY vb.id DESC, d.id LIMIT 1)"""
_BANCO_DEL_DEPOSITO = _DEL_DEPOSITO.format(campo="d.id_cuenta_fondos")
_FECHA_DEL_DEPOSITO = _DEL_DEPOSITO.format(campo="mb.fecha_emision")

#: Un renglón por cobro: id_orden, fecha en que se percibe, cuenta, importe y el
#: cheque (NULL si no es uno). Lleva tres veces (desde, hasta): ver _rango3.
SQL_COBROS = f"""(
    SELECT o.id AS id_orden, o.fecha AS fecha, c.id_cuenta_fondos AS id_cuenta, c.importe AS importe, NULL AS id_valor
      FROM ingreso_ordenes o
      JOIN ingreso_ordenes_cuentas c ON c.id_orden = o.id
      JOIN c_cuentas_de_fondos cf ON cf.id = c.id_cuenta_fondos
     WHERE o.estado = 'confirmado' AND cf.tipo_de_cuenta <> 'R' AND o.fecha BETWEEN %s AND %s
    UNION ALL
    SELECT x.id_orden, x.fecha, x.id_cuenta, x.importe, x.id_valor
      FROM (SELECT o.id AS id_orden, COALESCE({_FECHA_DEL_DEPOSITO}, v.fecha_vencimiento, o.fecha) AS fecha,
                   COALESCE({_BANCO_DEL_DEPOSITO}, car.id_cuenta) AS id_cuenta, v.importe, v.id AS id_valor
              FROM {_VALORES_DE_ORDEN} m
              JOIN c_valores_de_terceros v ON v.id = m.id_valor AND v.estado NOT IN ('rechazado', 'anulado')
              JOIN ingreso_ordenes o ON o.id = m.id_ingreso AND o.estado = 'confirmado'
              JOIN (SELECT c.id_orden, MIN(c.id_cuenta_fondos) AS id_cuenta
                      FROM ingreso_ordenes_cuentas c JOIN c_cuentas_de_fondos cf ON cf.id = c.id_cuenta_fondos
                     WHERE cf.tipo_de_cuenta = 'R' GROUP BY c.id_orden) car ON car.id_orden = o.id) x
     WHERE x.fecha BETWEEN %s AND %s
    UNION ALL
    SELECT o.id, o.fecha, car.id_cuenta, car.importe - COALESCE(vs.importe, 0), NULL
      FROM ingreso_ordenes o
      JOIN (SELECT c.id_orden, MIN(c.id_cuenta_fondos) AS id_cuenta, SUM(c.importe) AS importe
              FROM ingreso_ordenes_cuentas c JOIN c_cuentas_de_fondos cf ON cf.id = c.id_cuenta_fondos
             WHERE cf.tipo_de_cuenta = 'R' GROUP BY c.id_orden) car ON car.id_orden = o.id
      LEFT JOIN (SELECT m.id_ingreso, SUM(v.importe) AS importe
                   FROM {_VALORES_DE_ORDEN} m JOIN c_valores_de_terceros v ON v.id = m.id_valor
                  GROUP BY m.id_ingreso) vs ON vs.id_ingreso = o.id
     WHERE o.estado = 'confirmado' AND o.fecha BETWEEN %s AND %s
       AND ABS(car.importe - COALESCE(vs.importe, 0)) > 0.005
)"""

#: Los motivos de cada orden con su parte del total. Un cobro parcial (un cheque
#: de varios) se reparte entre los motivos en esa proporción.
SQL_MOTIVOS = """(SELECT id_orden, id_motivo_ingreso AS id_motivo, SUM(importe) AS importe, MIN(cuit) AS cuit
                    FROM ingreso_ordenes_detalle GROUP BY id_orden, id_motivo_ingreso)"""
SQL_IMPORTE = "(k.importe * d.importe / o.importe_total)"
SQL_DESDE = f"""{SQL_COBROS} k
      JOIN ingreso_ordenes o ON o.id = k.id_orden AND o.importe_total <> 0
      JOIN {SQL_MOTIVOS} d ON d.id_orden = k.id_orden"""

#: Los motivos que son crédito de un gasto: su cuenta contable es de egresos (ver el docstring).
SQL_CREDITO_DE_GASTO = """(SELECT mg.id FROM c_motivos_de_ingreso mg
                             JOIN c_plan_de_cuentas pg ON pg.id_cuenta = mg.c_plan_de_cuentasId
                            WHERE LEFT(pg.codigo, 1) = '5')"""

#: El mes en que se suman los créditos del extracto sin comprobante, y el concepto con el que salen
#: (un id que no es de c_motivos_de_ingreso, para que el filtro y los enlaces anden igual).
MES_SIN_COMPROBANTE = "2026-12"
ID_SIN_COMPROBANTE = 999999
SIN_COMPROBANTE = "Créditos sin comprobante"

#: Lleva (desde, hasta) del extracto y (desde, hasta) del libro. Un renglón del libro sin vincular, de la
#: misma cuenta e importe, es el comprobante de un crédito que falta conciliar: ese ya está contado (o es un
#: pase). El libro, desde el mismo mes: lo anterior quedó sin conciliar. Se descuentan de a uno: dos créditos iguales con un solo comprobante dejan uno.
SQL_SIN_COMPROBANTE = f"""
    SELECT x.id, x.fecha, x.id_cuenta, x.cuenta, x.importe, x.ref_nro, x.concepto, x.cuit
      FROM (SELECT e.id, e.fecham AS fecha, cf.id AS id_cuenta, cf.nombre AS cuenta, e.credito AS importe,
                   e.ref_nro, e.concepto, e.cuit,
                   ROW_NUMBER() OVER (PARTITION BY cf.id, e.credito ORDER BY e.fecham, e.id) AS nro
              FROM c_extractos_bancarios e
              JOIN c_cuentas_de_fondos cf ON cf.id = e.c_cuentas_de_fondos_id AND cf.tipo_de_cuenta = 'B'
             WHERE e.fecham BETWEEN %s AND %s AND e.credito > 0 AND COALESCE(e.conciliado, 0) = 0
               AND NOT EXISTS (SELECT 1 FROM conciliacion_items ci
                                WHERE ci.id_extracto = e.id AND ci.estado IN ('conciliado', 'excepcion'))
               AND NOT EXISTS (SELECT 1 FROM conc_reglas r
                                WHERE r.activa = 1 AND r.tipo_patron = 'contiene' AND r.tipo_movimiento <> 'debito'
                                  AND LOCATE(UPPER(TRIM(r.patron_texto)), UPPER(e.concepto)) > 0
                                  AND (r.tipo_resultado IN ('concepto_gasto', 'movimiento_cuentas')
                                       OR r.id_motivo_ingreso IN {SQL_CREDITO_DE_GASTO}))) x
     WHERE x.nro > (SELECT COUNT(*)
                      FROM c_debitos_creditos_bancarios b
                      JOIN c_movimientos_de_fondos m ON m.id = b.c_movimientos_de_fondosId
                     WHERE m.c_cuentas_de_fondosId = x.id_cuenta AND m.importe_debe > 0 AND m.fecha_anulacion IS NULL
                       AND b.importe_credito = x.importe AND b.estado <> 'anulado' AND m.fecha BETWEEN %s AND %s
                       AND NOT EXISTS (SELECT 1 FROM conciliacion_comprobantes cc WHERE cc.id_debito_credito = b.id))
     ORDER BY x.fecha, x.id"""

#: Los créditos del extracto por lo que son: ingreso (lo que tiene que coincidir con el panel), pase
#: entre cuentas propias (o capital de un plazo fijo), excepción de la conciliación o crédito de un gasto.
_DEL_GRUPO = """EXISTS (SELECT 1 FROM conciliacion_items ci
                      JOIN conciliacion_comprobantes cc ON cc.id_grupo = ci.id_grupo
                      JOIN c_debitos_creditos_bancarios b ON b.id = cc.id_debito_credito
                      JOIN c_movimientos_de_fondos m ON m.id = b.c_movimientos_de_fondosId
                     WHERE ci.id_extracto = e.id AND {cond})"""
_CON_INGRESO = _DEL_GRUPO.format(cond="m.ingreso_ordenesId IS NOT NULL")
_CON_PASE = _DEL_GRUPO.format(cond="m.c_movimiento_entre_cuentasId IS NOT NULL")
_CON_VALORES = _DEL_GRUPO.format(cond="""EXISTS (SELECT 1 FROM c_valores_de_terceros_movimientos vm
                                                  WHERE vm.id_movimiento_cuentas = m.c_movimiento_entre_cuentasId)""")
_CON_GASTO = _DEL_GRUPO.format(cond=f"""EXISTS (SELECT 1 FROM ingreso_ordenes_detalle dg
                                                 WHERE dg.id_orden = m.ingreso_ordenesId
                                                   AND dg.id_motivo_ingreso IN {SQL_CREDITO_DE_GASTO})""")
SQL_EXTRACTO = f"""
    SELECT t.id_cuenta, t.cuenta, t.tipo, SUM(t.credito) AS importe
      FROM (SELECT cf.id AS id_cuenta, cf.nombre AS cuenta, e.credito,
                   CASE WHEN EXISTS (SELECT 1 FROM conciliacion_items ci
                                      WHERE ci.id_extracto = e.id AND ci.estado = 'excepcion') THEN 'excepcion'
                        WHEN {_CON_GASTO} THEN 'gasto'
                        WHEN {_CON_PASE} AND NOT {_CON_VALORES} AND NOT {_CON_INGRESO} THEN 'pase'
                        ELSE 'ingreso' END AS tipo
              FROM c_extractos_bancarios e
              JOIN c_cuentas_de_fondos cf ON cf.id = e.c_cuentas_de_fondos_id AND cf.tipo_de_cuenta = 'B'
             WHERE e.fecham BETWEEN %s AND %s AND e.credito > 0) t
     GROUP BY t.id_cuenta, t.cuenta, t.tipo"""

#: Los cheques de terceros que el banco acreditó y después rechazó: el crédito está en el extracto, pero no
#: es un ingreso. Va por cheque y no por renglón: un depósito puede traer varios y rebotar uno.
SQL_RECHAZADOS = """
    SELECT x.id_cuenta, SUM(x.importe) AS importe
      FROM (SELECT DISTINCT v.id, v.importe, e.c_cuentas_de_fondos_id AS id_cuenta
              FROM c_valores_de_terceros v
              JOIN c_valores_de_terceros_movimientos vm ON vm.id_valor = v.id AND vm.estado_nuevo = 'depositado'
              JOIN c_movimientos_de_fondos m ON m.c_movimiento_entre_cuentasId = vm.id_movimiento_cuentas
                                            AND m.importe_debe > 0 AND m.fecha_anulacion IS NULL
              JOIN c_debitos_creditos_bancarios b ON b.c_movimientos_de_fondosId = m.id
              JOIN conciliacion_comprobantes cc ON cc.id_debito_credito = b.id
              JOIN conciliacion_items ci ON ci.id_grupo = cc.id_grupo
              JOIN c_extractos_bancarios e ON e.id = ci.id_extracto AND e.credito > 0
             WHERE v.estado = 'rechazado' AND e.fecham BETWEEN %s AND %s) x
     GROUP BY x.id_cuenta"""

#: Las series del gráfico: con más de tres colores apilados no se distinguen y
#: lo que no es cuota ni fiscalización es una franja fina. La tabla los abre.
SERIES = [("cuota", "Cuota sindical"), ("fisca", "Fiscalización"), ("otros", "Otros ingresos")]


# ─────────────────────────────────────────────────────────────────────────────
# Cuentas (sin Flask)
# ─────────────────────────────────────────────────────────────────────────────

def serie_de(motivo: str | None) -> str:
    m = (motivo or "").upper()
    if "FISCALIZACI" in m:
        return "fisca"
    return "cuota" if "CUOTA SINDICAL" in m else "otros"


def nombre_motivo(motivo: str | None) -> str:
    """El motivo del catálogo (en mayúsculas) como se lee en una pantalla."""
    if not motivo:
        return "Sin motivo"
    if motivo.upper() != motivo or motivo == "YMCA":
        return motivo
    return motivo.capitalize().replace("fiscalizacion", "fiscalización")


def mover_mes(mes: str, n: int) -> str:
    """'2026-12' corrido n meses."""
    total = int(mes[:4]) * 12 + int(mes[5:]) - 1 + n
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def primer_dia(mes: str) -> date:
    return date(int(mes[:4]), int(mes[5:]), 1)


def ultimo_dia(mes: str) -> date:
    return primer_dia(mover_mes(mes, 1)) - timedelta(days=1)


def mismo_dia(hoy: date, n: int) -> date:
    """El mismo día n meses antes o después; el 31 de un mes de 30 es el 30."""
    mes = mover_mes(f"{hoy:%Y-%m}", n)
    return primer_dia(mes).replace(day=min(hoy.day, ultimo_dia(mes).day))


def leer_filtros(args, hoy: date) -> dict:
    def mes(clave, defecto):
        v = (args.get(clave) or "").strip()
        return v if re.fullmatch(r"[12]\d{3}-(0[1-9]|1[0-2])", v) else defecto

    def numero(clave):
        v = args.get(clave) or ""
        return int(v) if v.isascii() and v.isdigit() else None
    hasta = mes("mes_hasta", f"{hoy:%Y-%m}")
    desde = mes("mes_desde", mover_mes(hasta, 1 - MESES_DEFECTO))
    if hasta < desde:
        desde, hasta = hasta, desde
    recortado = mover_mes(desde, MAX_MESES - 1) < hasta
    if recortado:
        desde = mover_mes(hasta, 1 - MAX_MESES)
    meses = [desde]
    while meses[-1] < hasta:
        meses.append(mover_mes(meses[-1], 1))
    return {"mes_desde": desde, "mes_hasta": hasta, "meses": meses, "recortado": recortado,
            "motivo": numero("motivo"), "cuenta": numero("cuenta")}


def _rango3(desde: date, hasta: date) -> list:
    return [desde, hasta] * 3


def _where(f: dict) -> tuple[str, list]:
    cond, params = [f"(d.id_motivo IS NULL OR d.id_motivo NOT IN {SQL_CREDITO_DE_GASTO})"], []
    if f["motivo"]:
        cond.append("d.id_motivo = %s"); params.append(f["motivo"])
    if f["cuenta"]:
        cond.append("k.id_cuenta = %s"); params.append(f["cuenta"])
    return "WHERE " + " AND ".join(cond), params


def sin_comprobante(cur, f: dict, desde: date, hasta: date) -> list[dict]:
    """Los créditos del extracto sin comprobante que entran en el rango (solo los de MES_SIN_COMPROBANTE)."""
    ini, fin = primer_dia(MES_SIN_COMPROBANTE), ultimo_dia(MES_SIN_COMPROBANTE)
    if desde > fin or hasta < ini or f["motivo"] not in (None, ID_SIN_COMPROBANTE):
        return []
    # Se numeran siempre los del mes entero; el rango y la cuenta se aplican después.
    cur.execute(SQL_SIN_COMPROBANTE, (ini, fin, ini, fin + timedelta(days=31)))
    return [r for r in cur.fetchall()
            if desde <= r["fecha"] <= hasta and f["cuenta"] in (None, r["id_cuenta"])]


def cobros_por_dia(cur, f: dict, desde: date, hasta: date) -> list[dict]:
    """Lo percibido agrupado por día, motivo y cuenta: con esto se arma todo el panel."""
    w, params = _where(f)
    cur.execute(f"""
        SELECT k.fecha, d.id_motivo, mi.descripcion AS motivo, k.id_cuenta, cf.nombre AS cuenta,
               SUM({SQL_IMPORTE}) AS importe
          FROM {SQL_DESDE}
          LEFT JOIN c_motivos_de_ingreso mi ON mi.id = d.id_motivo
          LEFT JOIN c_cuentas_de_fondos cf ON cf.id = k.id_cuenta
          {w}
         GROUP BY k.fecha, d.id_motivo, mi.descripcion, k.id_cuenta, cf.nombre""", _rango3(desde, hasta) + params)
    filas = list(cur.fetchall())
    return filas + [{"fecha": r["fecha"], "id_motivo": ID_SIN_COMPROBANTE, "motivo": SIN_COMPROBANTE,
                     "id_cuenta": r["id_cuenta"], "cuenta": r["cuenta"], "importe": r["importe"]}
                    for r in sin_comprobante(cur, f, desde, hasta)]


def por_empleador(cur, f: dict, desde: date, hasta: date) -> list[dict]:
    """Lo percibido de cada empleador en el rango. Los renglones sin CUIT (alquileres,
    intereses, YMCA y algún recibo de AEDA) no son de un empleador: no entran."""
    w, params = _where(f)
    cur.execute(f"""
        SELECT d.cuit, MAX(e.razon_social) AS razon_social, SUM({SQL_IMPORTE}) AS importe,
               COUNT(DISTINCT k.id_orden) AS recibos, MAX(k.fecha) AS ultima,
               COUNT(DISTINCT YEAR(k.fecha) * 100 + MONTH(k.fecha)) AS meses
          FROM {SQL_DESDE}
          LEFT JOIN p_empresas e ON e.CUIT = CAST(d.cuit AS UNSIGNED)
          {w} AND d.cuit REGEXP '^[0-9]+$'
         GROUP BY d.cuit
         ORDER BY importe DESC""", _rango3(desde, hasta) + params)
    return cur.fetchall()


def detalle(cur, f: dict, desde: date, hasta: date, solo_depositos: bool = False) -> list[dict]:
    """Un renglón por cobro y motivo. `solo_depositos`: solo los cheques ya depositados."""
    w, params = _where(f)
    if solo_depositos:
        w += " AND v.estado = 'depositado'"
    cur.execute(f"""
        SELECT k.fecha, k.id_orden, k.id_valor, o.fecha AS fecha_recibo, o.nro_orden, o.id_talonario,
               CASE WHEN o.id_talonario IS NOT NULL
                    THEN CONCAT(t.letra, ' ', LPAD(t.punto_de_venta, 4, '0'), '-', LPAD(o.nro_recibo, 8, '0')) END AS recibo,
               d.cuit, COALESCE(e.razon_social, af.apellido_nombres) AS razon_social, mi.descripcion AS motivo,
               k.id_cuenta, cf.nombre AS cuenta, cf.tipo_de_cuenta, v.nro_cheque, v.estado AS estado_valor, {SQL_IMPORTE} AS importe
          FROM {SQL_DESDE}
          LEFT JOIN c_talonario t ON t.id = o.id_talonario
          LEFT JOIN c_motivos_de_ingreso mi ON mi.id = d.id_motivo
          LEFT JOIN c_cuentas_de_fondos cf ON cf.id = k.id_cuenta
          LEFT JOIN c_valores_de_terceros v ON v.id = k.id_valor
          LEFT JOIN p_empresas e ON e.CUIT = CAST(d.cuit AS UNSIGNED) AND d.cuit REGEXP '^[0-9]+$'
          LEFT JOIN p_afiliados af ON af.cuil = o.cuil_afiliado
          {w}
         ORDER BY k.fecha, k.id_orden, k.id_valor""", _rango3(desde, hasta) + params)
    filas = list(cur.fetchall())
    if solo_depositos:
        return filas
    # Un crédito sin comprobante no tiene orden: el enlace es al extracto y «de quién», lo que dice el banco.
    for r in sin_comprobante(cur, f, desde, hasta):
        filas.append({"fecha": r["fecha"], "id_orden": None, "id_valor": None, "fecha_recibo": None, "nro_orden": None,
                      "id_talonario": None, "recibo": None, "cuit": r["cuit"], "razon_social": r["concepto"],
                      "motivo": SIN_COMPROBANTE, "id_cuenta": r["id_cuenta"], "cuenta": r["cuenta"],
                      "nro_cheque": None, "estado_valor": None, "importe": r["importe"]})
    return sorted(filas, key=lambda r: r["fecha"])


def depositos_de_valores(cur, f: dict, desde: date, hasta: date) -> list[dict]:
    """Los cheques de terceros depositados en un banco: el depósito (MOV) y el día en que el banco
    lo acreditó, según la conciliación (None si todavía no se vinculó)."""
    filas = [r for r in detalle(cur, f, desde, hasta, solo_depositos=True) if r["tipo_de_cuenta"] == "B"]
    if not filas:
        return []
    ids = sorted({r["id_valor"] for r in filas})
    cur.execute(f"""
        SELECT x.id_valor, x.id_movimiento,
               (SELECT MIN(e.fecham)
                  FROM c_movimientos_de_fondos m
                  JOIN c_debitos_creditos_bancarios b ON b.c_movimientos_de_fondosId = m.id
                  JOIN conciliacion_comprobantes cc ON cc.id_debito_credito = b.id
                  JOIN conciliacion_items ci ON ci.id_grupo = cc.id_grupo
                  JOIN c_extractos_bancarios e ON e.id = ci.id_extracto
                 WHERE m.c_movimiento_entre_cuentasId = x.id_movimiento AND m.importe_debe > 0) AS acreditado
          FROM (SELECT v.id AS id_valor, {_DEL_DEPOSITO.format(campo="mb.id")} AS id_movimiento
                  FROM c_valores_de_terceros v WHERE v.id IN ({", ".join(["%s"] * len(ids))})) x""", ids)
    dep = {r["id_valor"]: r for r in cur.fetchall()}
    for r in filas:
        d = dep.get(r["id_valor"]) or {}
        r["id_movimiento"], r["acreditado"] = d.get("id_movimiento"), d.get("acreditado")
        r["concepto"] = nombre_motivo(r["motivo"])
    return filas


def contra_extracto(cur, f: dict, filas: list[dict], depositos: list[dict]) -> list[dict]:
    """Cada cuenta bancaria del mes de arranque contra los créditos de su extracto. Solo con ese mes
    elegido y sin filtro de concepto: con otra cosa no hay con qué comparar."""
    if not (f["mes_desde"] == f["mes_hasta"] == MES_SIN_COMPROBANTE) or f["motivo"]:
        return []
    ini, fin = primer_dia(MES_SIN_COMPROBANTE), ultimo_dia(MES_SIN_COMPROBANTE)
    cur.execute(SQL_EXTRACTO, (ini, fin))
    extracto = [r for r in cur.fetchall() if f["cuenta"] in (None, r["id_cuenta"])]
    cur.execute(SQL_RECHAZADOS, (ini, fin))
    return comparar_extracto([r for r in filas if ini <= r["fecha"] <= fin], depositos, extracto, cur.fetchall())


def comparar_extracto(filas: list[dict], depositos: list[dict], extracto: list[dict],
                      rechazados: list[dict] = ()) -> list[dict]:
    """Las cuentas de `contra_extracto`. La diferencia es lo que el banco tiene de más (+) o de menos (−)."""
    cero = Decimal(0)
    cuentas = {}
    for r in extracto:
        c = cuentas.setdefault(r["id_cuenta"], {"id": r["id_cuenta"], "cuenta": r["cuenta"], "ingresos": cero,
                                                "depositos": cero, "sin_comprobante": cero, "extracto": cero,
                                                "pase": cero, "excepcion": cero, "gasto": cero})
        c["extracto"] += Decimal(r["importe"])
        if r["tipo"] != "ingreso":
            c[r["tipo"]] += Decimal(r["importe"])
    for r in rechazados:
        if r["id_cuenta"] in cuentas:
            cuentas[r["id_cuenta"]]["excepcion"] += Decimal(r["importe"])
    for r in filas:
        if r["id_cuenta"] in cuentas:
            c = cuentas[r["id_cuenta"]]
            c["ingresos"] += Decimal(r["importe"] or 0)
            if r["id_motivo"] == ID_SIN_COMPROBANTE:
                c["sin_comprobante"] += Decimal(r["importe"])
    for r in depositos:
        if r["id_cuenta"] in cuentas:
            cuentas[r["id_cuenta"]]["depositos"] += Decimal(r["importe"] or 0)
    for c in cuentas.values():
        c["recibos"] = c["ingresos"] - c["depositos"] - c["sin_comprobante"]
        # Los importes repartidos entre motivos traen más de dos decimales.
        c["diferencia"] = (c["extracto"] - c["pase"] - c["excepcion"] - c["gasto"] - c["ingresos"]).quantize(Decimal("0.01"))
    return sorted(cuentas.values(), key=lambda c: -c["ingresos"])


def cheques_repetidos(cur) -> list[dict]:
    """El mismo cheque en más de un recibo vigente (ver el docstring del módulo)."""
    cur.execute(f"""
        SELECT TRIM(LEADING '0' FROM v.nro_cheque) AS nro, v.importe, COUNT(DISTINCT o.id) AS n,
               GROUP_CONCAT(DISTINCT CASE WHEN o.id_talonario IS NOT NULL
                    THEN CONCAT(t.letra, ' ', LPAD(t.punto_de_venta, 4, '0'), '-', LPAD(o.nro_recibo, 8, '0'))
                    ELSE o.nro_orden END ORDER BY o.fecha, o.id SEPARATOR ' y ') AS recibos
          FROM {_VALORES_DE_ORDEN} m
          JOIN c_valores_de_terceros v ON v.id = m.id_valor AND v.estado NOT IN ('rechazado', 'anulado')
          JOIN ingreso_ordenes o ON o.id = m.id_ingreso AND o.estado = 'confirmado'
          LEFT JOIN c_talonario t ON t.id = o.id_talonario
         WHERE TRIM(LEADING '0' FROM v.nro_cheque) <> ''
         GROUP BY TRIM(LEADING '0' FROM v.nro_cheque), v.importe
        HAVING COUNT(DISTINCT o.id) > 1
         ORDER BY v.importe DESC""")
    return cur.fetchall()


def armar(filas: list[dict], f: dict, hoy: date) -> dict:
    """Las cuentas del panel desde los cobros por día (`cobros_por_dia`)."""
    cero = Decimal(0)
    ini, fin = primer_dia(f["mes_desde"]), ultimo_dia(f["mes_hasta"])
    en = [r for r in filas if ini <= r["fecha"] <= fin]

    motivos, cuentas = {}, {}
    meses = {m: {"mes": m, "total": cero, "motivos": {}, **{s: cero for s, _ in SERIES}} for m in f["meses"]}
    for r in en:
        imp, serie = Decimal(r["importe"] or 0), serie_de(r["motivo"])
        mo = motivos.setdefault(r["id_motivo"], {"id": r["id_motivo"], "etiqueta": nombre_motivo(r["motivo"]),
                                                 "serie": serie, "importe": cero})
        cu = cuentas.setdefault(r["id_cuenta"], {"id": r["id_cuenta"], "etiqueta": r["cuenta"] or "Sin cuenta",
                                                 "importe": cero})
        m = meses[f"{r['fecha']:%Y-%m}"]
        for d, k in ((mo, "importe"), (cu, "importe"), (m, "total"), (m, serie)):
            d[k] += imp
        m["motivos"][r["id_motivo"]] = m["motivos"].get(r["id_motivo"], cero) + imp
    orden = [s for s, _ in SERIES]

    def suma(desde, hasta):
        return sum((Decimal(r["importe"] or 0) for r in filas if desde <= r["fecha"] <= hasta), cero)

    def comparar(n):
        dia = mismo_dia(hoy, n)
        antes = suma(dia.replace(day=1), dia)
        return {"importe": antes, "hasta": dia, "variacion": (este - antes) * 100 / antes if antes else None}
    este = suma(hoy.replace(day=1), hoy)
    # El promedio es de meses terminados: el que está en curso lo tiraría abajo.
    cerrados = [m["total"] for m in meses.values() if ultimo_dia(m["mes"]) < hoy]
    return {
        "meses": list(meses.values()),
        "motivos": sorted(motivos.values(), key=lambda x: (orden.index(x["serie"]), -x["importe"])),
        "cuentas": sorted(cuentas.values(), key=lambda x: -x["importe"]),
        "series": [(s, t) for s, t in SERIES if any(m["serie"] == s for m in motivos.values())],
        "total": sum((m["total"] for m in meses.values()), cero),
        "por_vencer": sum((Decimal(r["importe"] or 0) for r in en if r["fecha"] > hoy), cero),
        "maximo": max([m["total"] for m in meses.values()] + [cero]),
        "promedio": sum(cerrados, cero) / len(cerrados) if cerrados else None, "cerrados": len(cerrados),
        "este_mes": este, "mes_anterior": comparar(-1), "anio_anterior": comparar(-12),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Pantallas
# ─────────────────────────────────────────────────────────────────────────────

def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(URL):
        flash("!No tenés permiso para el Panel de Ingresos.")
        return redirect(url_for("menu"))
    return None


def _hoy(cur) -> date:
    """La fecha de la base (hora argentina, db.TIME_ZONE): en Railway el proceso corre
    en UTC y desde las 21 `date.today()` ya es mañana."""
    cur.execute("SELECT CURDATE() AS hoy")
    return cur.fetchone()["hoy"]


def _catalogos(cur, f: dict) -> dict:
    cur.execute(f"""SELECT id, descripcion FROM c_motivos_de_ingreso m
                    WHERE EXISTS (SELECT 1 FROM ingreso_ordenes_detalle d WHERE d.id_motivo_ingreso = m.id)
                      AND m.id NOT IN {SQL_CREDITO_DE_GASTO}
                    ORDER BY descripcion""")
    motivos = [{"id": m["id"], "nombre": nombre_motivo(m["descripcion"])} for m in cur.fetchall()]
    if f["mes_desde"] <= MES_SIN_COMPROBANTE <= f["mes_hasta"]:
        motivos.append({"id": ID_SIN_COMPROBANTE, "nombre": SIN_COMPROBANTE})
    cur.execute("""SELECT id, nombre FROM c_cuentas_de_fondos cf
                    WHERE EXISTS (SELECT 1 FROM ingreso_ordenes_cuentas c WHERE c.id_cuenta_fondos = cf.id)
                    ORDER BY nombre""")
    return {"cat_motivos": motivos, "cat_cuentas": cur.fetchall()}


@tes_ing_bp.route("/ingresos")
def panel():
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            hoy = _hoy(cur)
            f = leer_filtros(request.args, hoy)
            ini, fin = primer_dia(f["mes_desde"]), ultimo_dia(f["mes_hasta"])
            # Una sola lectura alcanza también para comparar el mes en curso.
            filas = cobros_por_dia(cur, f, min(ini, mismo_dia(hoy, -12).replace(day=1)), max(fin, hoy))
            empleadores = por_empleador(cur, f, ini, fin)
            repetidos = cheques_repetidos(cur)
            depositos = depositos_de_valores(cur, f, ini, fin)
            bancos = contra_extracto(cur, f, filas, depositos)
            # Los ingresos que no son recibos se registran desde una fecha: antes, el total es solo recibos.
            cur.execute("SELECT MIN(fecha) AS d FROM ingreso_ordenes WHERE clase = 'varios' AND estado = 'confirmado'")
            otros_desde = cur.fetchone()["d"]
            cat = _catalogos(cur, f)
    p = armar(filas, f, hoy)
    return render_template(
        "tesoreria/ingresos.html", p=p, f=f, hoy=hoy, empleadores=empleadores, repetidos=repetidos,
        depositos=depositos, bancos=bancos, total_depositos=sum((r["importe"] or 0 for r in depositos), Decimal(0)),
        puede_mov=puede("/tesoreria/movimientos"),
        total_empleadores=sum((e["importe"] for e in empleadores), Decimal(0)), max_meses=MAX_MESES,
        otros_desde=otros_desde if otros_desde and otros_desde > ini and not f["motivo"] else None,
        con_filtros=bool(request.args), puede_recibos=puede("/tesoreria/recibos"),
        puede_valores=puede("/tesoreria/valores"), **cat)


@tes_ing_bp.route("/ingresos/detalle")
def ver_detalle():
    """Los cobros de un mes: con qué se arma cada número del panel."""
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            hoy = _hoy(cur)
            mes = request.args.get("mes") or ""
            f = leer_filtros({"mes_desde": mes, "mes_hasta": mes, "motivo": request.args.get("motivo"),
                              "cuenta": request.args.get("cuenta")}, hoy)
            # Un mes que no es válido no puede abrir los doce de siempre.
            mes = f["mes_hasta"]
            filas = detalle(cur, f, primer_dia(mes), ultimo_dia(mes))
            cat = _catalogos(cur, f)
    for r in filas:
        r["concepto"] = nombre_motivo(r["motivo"])
    return render_template("tesoreria/ingresos_detalle.html", filas=filas, f=f, mes=mes, hoy=hoy,
                           total=sum((r["importe"] or 0 for r in filas), Decimal(0)),
                           puede_ficha=puede("/tesoreria/recibos") or puede("/fiscalizacion/recibos"),
                           puede_extracto=puede("/tesoreria/extractos"),
                           puede_ingreso=puede("/tesoreria/movimientos") or puede("/tesoreria/nueva_orden_concepto"),
                           puede_valores=puede("/tesoreria/valores"), **cat)
