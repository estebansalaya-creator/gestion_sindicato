"""
valores_terceros.py — Tesorería › Valores de Terceros (/tesoreria/valores).

Pedido del 09/12/2026: «en tesorería agregar valores de terceros y cheques
emitidos como en gestion_adm». Portado de `gestion_adm/valores_terceros.py`
con el sistema de estilos de acá.

    /tesoreria/valores                    la cartera: avisos, control contra el libro y la grilla
    /tesoreria/valores/<id>               la ficha del valor y su historia
    /tesoreria/valores/<id>/rechazar      POST: el rechazo del banco de un valor depositado
    /tesoreria/valores/<id>/vencimiento   POST: cambiar el vencimiento de uno en cartera

POR QUÉ
Los cheques y e-cheqs de terceros entran con una orden de ingreso a una cartera
(tesoreria_movimientos.py) y salen con un depósito, pero la única pantalla que
los mostraba era el selector del depósito: había que empezar a depositar para
ver qué había. No se podía buscar uno por su número, ver uno ya depositado ni
saber cuál estaba por vencer.

QUÉ MUESTRA
La cartera con su estado y, de cada valor, de dónde vino (la orden de ingreso
o el recibo) y a dónde fue (el depósito). Arriba, lo que está en cartera, lo
vencido sin depositar y lo que vence en la semana: de TODA la cartera, no del
filtro, porque son el estado de situación. La grilla arranca en «En cartera»
(la pregunta de todos los días: qué hay para depositar).

EL ESTADO NO SE TOCA A MANO
Cada cambio de estado mueve plata y deja su movimiento de fondos: depositar es
de Depósitos Bancarios y anular, de Anulaciones. Acá no hay un botón que cambie
el estado sin el movimiento, que dejaría la cartera diciendo una cosa y el
libro otra. La excepción es el rechazo, que es un movimiento propio.

CONTROL CONTRA EL LIBRO
Una cartera (cuenta tipo R) tiene que tener de saldo en el libro lo que hay en
ella: lo que está en cartera más lo rechazado que volvió. Si no da, se avisa
acá, que es donde se nota (el Panel muestra solo el libro). Desde el 23/12/2026
da; antes, con lo de AEDA no daba (09/12/2026): «VALORES A DEPOSTAR» dice $ 956.141,14 y los valores en
cartera suman $ 535.203,46. La diferencia ($ 420.937,68) son $ 207.059,56 de
órdenes de ingreso a la cartera sin valores cargados y $ 213.878,12 de dos
cheques que AEDA da por depositados sin el movimiento del depósito.

EL VENCIMIENTO SE PUEDE CORREGIR (pedido del 21/12/2026)
Un valor en cartera puede tener mal cargado el vencimiento (y un cheque de pago
diferido no se deposita antes de su fecha). Se corrige desde la ficha, con un
motivo: no mueve plata ni cambia el estado, y queda un renglón en la historia
(en cartera → en cartera) con la fecha de antes y la nueva. Depositado,
rechazado o anulado ya no: lo que pasó con él pasó con esa fecha.

EL RECHAZO
El banco puede rechazar un cheque depositado: el extracto trae el depósito y,
al lado, el débito «RECHAZO ECHEQ». Anular el depósito no sirve (puede llevar
varios cheques y los demás sí se acreditaron, y ya puede estar conciliado), así
que el rechazo es su propio movimiento y el depósito queda como está:

  · sale del banco donde se depositó (haber) y vuelve a la cuenta que se elija
    (debe): por defecto la cartera de donde salió, o la caja. Es un movimiento
    entre cuentas y entra al subdiario del banco;
  · el valor pasa a «rechazado» y queda en esa cuenta, con su renglón en la
    historia que apunta al movimiento;
  · si se elige el débito del extracto, el renglón del banco queda conciliado
    con él en la conciliación del período (un grupo de dos, como «Vincular»).
    Sin conciliación abierta para esa fecha, queda pendiente y se vincula
    después en la conciliación.

Anular el movimiento del rechazo (Anulaciones) devuelve el valor a
«depositado» en el banco, siempre que no esté conciliado.

QUÉ CAMBIA RESPECTO DE GESTION_ADM
- La grilla trae todos los valores (54 al 09/12/2026, de AEDA desde 2020) y
  filtra en el navegador, como todas: el Excel sale de la grilla.
- El origen es la orden de ingreso o, si tiene número de talonario, el recibo
  (en gestion_adm, el comprobante de cobranza). No hay cobranzas.
- La conciliación del rechazo es la de acá: un grupo con el renglón del
  extracto y el del libro bancario (`conciliacion_comprobantes.id_debito_credito`).
- El rechazo no se registra con fecha futura, anterior al depósito ni en un
  período contable cerrado.
"""

from __future__ import annotations

import datetime
import logging
from collections import OrderedDict

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

import anulaciones
import conciliacion as conc_mod
from db import get_connection, puede, validasesion
from tesoreria import TIPOS_CUENTA_TXT
from tesoreria_movimientos import TIPOS_VALOR, _crear_movimiento

log = logging.getLogger(__name__)

valores_bp = Blueprint("valores", __name__, url_prefix="/tesoreria")

URL = "/tesoreria/valores"
#: Quien puede abrir la ficha de un recibo (fisca_recibos._guardia_ver).
URLS_RECIBO = ("/fiscalizacion/recibos", "/tesoreria/recibos", "/beneficios/ymca/recibos")

#: estado → (texto, tipo de ui.estado). En cartera es lo que falta depositar.
ESTADOS = OrderedDict([
    ("en_cartera", ("En cartera", "info")),
    ("depositado", ("Depositado", "ok")),
    ("rechazado",  ("Rechazado", "danger")),
    ("pagado",     ("Pagado", "neutro")),
    ("anulado",    ("Anulado", "neutro")),
])
TIPOS = OrderedDict(TIPOS_VALOR)

#: Cuántos días antes del vencimiento un valor en cartera empieza a avisar: un
#: cheque que vence el viernes hay que depositarlo esta semana.
DIAS_AVISO = 7

#: Cuánto puede diferir el débito del extracto del importe del valor para
#: ofrecerlo como su rechazo: el banco y la carga a veces no coinciden en los
#: centavos (en gestion_adm, un e-cheq de $ 274.850,53 que el ICBC debitó por
#: $ 274.850,63). Un peso alcanza para eso y no deja pasar otro débito parecido.
TOLERANCIA_RECHAZO = 1.00

#: Cuántos días antes del depósito registrado se busca el débito: el banco
#: puede rechazar el mismo día y el depósito cargarse después.
DIAS_ANTES_DEPOSITO = 10


def _uid():
    return session.get("sind_usuario_id")


def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(URL):
        flash("!No tenés permiso para los valores de terceros.")
        return redirect(url_for("menu"))
    return None


def _u(endpoint, **kw) -> str | None:
    """La URL si el usuario puede abrirla; si no, None (el dato va sin enlace)."""
    url = url_for(endpoint, **kw)
    return url if puede(url.split("?")[0]) else None


# =============================================================================
# Consultas
# =============================================================================

#: De dónde vino y a dónde fue, desde la historia del valor: el movimiento que
#: lo puso en cartera trae la orden de ingreso, y el que lo depositó (o lo
#: rechazó) el movimiento entre cuentas. Agrupado una vez por consulta.
SQL_VALORES = """
    SELECT v.*, cf.nombre AS cuenta, cf.tipo_de_cuenta, b.nombre AS banco,
           DATEDIFF(v.fecha_vencimiento, CURDATE()) AS dias,
           ing.id_ingreso, io.nro_orden AS nro_ingreso, io.estado AS estado_ingreso, io.id_talonario,
           CASE WHEN io.id_talonario IS NOT NULL
                THEN CONCAT(t.letra, ' ', LPAD(t.punto_de_venta, 4, '0'), '-', LPAD(io.nro_recibo, 8, '0')) END
               AS nro_recibo,
           dep.id_deposito, mdep.fecha_emision AS fecha_deposito,
           (SELECT c2.nombre FROM c_movimiento_entre_cuentas_det d2 JOIN c_cuentas_de_fondos c2 ON c2.id = d2.id_cuenta_fondos
             WHERE d2.id_movimiento = dep.id_deposito AND d2.debe > 0 ORDER BY d2.id LIMIT 1) AS banco_deposito,
           rch.id_rechazo
      FROM c_valores_de_terceros v
      LEFT JOIN c_cuentas_de_fondos cf ON cf.id = v.id_cuenta_fondos
      LEFT JOIN c_codigo_de_banco b ON b.codigo = v.codigo_banco
      LEFT JOIN (SELECT id_valor, MIN(id_ingreso) AS id_ingreso FROM c_valores_de_terceros_movimientos
                  WHERE id_ingreso IS NOT NULL GROUP BY id_valor) ing ON ing.id_valor = v.id
      LEFT JOIN ingreso_ordenes io ON io.id = ing.id_ingreso
      LEFT JOIN c_talonario t ON t.id = io.id_talonario
      LEFT JOIN (SELECT vm.id_valor, MAX(vm.id_movimiento_cuentas) AS id_deposito
                   FROM c_valores_de_terceros_movimientos vm
                   JOIN c_movimiento_entre_cuentas mc ON mc.id = vm.id_movimiento_cuentas AND mc.fecha_anulacion IS NULL
                  WHERE vm.estado_nuevo = 'depositado'
                  GROUP BY vm.id_valor) dep ON dep.id_valor = v.id
      LEFT JOIN c_movimiento_entre_cuentas mdep ON mdep.id = dep.id_deposito
      LEFT JOIN (SELECT vm.id_valor, MAX(vm.id_movimiento_cuentas) AS id_rechazo
                   FROM c_valores_de_terceros_movimientos vm
                   JOIN c_movimiento_entre_cuentas mc ON mc.id = vm.id_movimiento_cuentas AND mc.fecha_anulacion IS NULL
                  WHERE vm.estado_nuevo = 'rechazado'
                  GROUP BY vm.id_valor) rch ON rch.id_valor = v.id"""


def listar(cur) -> list[dict]:
    """Todos los valores, lo más próximo a vencer primero."""
    cur.execute(f"{SQL_VALORES} ORDER BY v.fecha_vencimiento IS NULL, v.fecha_vencimiento, v.id")
    filas = cur.fetchall()
    for v in filas:
        v["aviso"] = aviso(v)
    return filas


def aviso(v: dict) -> str:
    """'vencido' | 'por_vencer' | '': solo para lo que está en cartera (un
    cheque depositado hace un mes no está «vencido», está cobrado)."""
    if v.get("estado") != "en_cartera" or v.get("dias") is None:
        return ""
    if v["dias"] < 0:
        return "vencido"
    return "por_vencer" if v["dias"] <= DIAS_AVISO else ""


def situacion(filas: list[dict]) -> dict:
    """Los avisos de arriba, de TODA la cartera: dicen lo mismo se mire lo que
    se mire en la grilla."""
    cartera = [v for v in filas if v["estado"] == "en_cartera"]
    vencidos = [v for v in cartera if v["aviso"] == "vencido"]
    por_vencer = [v for v in cartera if v["aviso"] == "por_vencer"]

    def suma(lista):
        return round(sum(float(v["importe"] or 0) for v in lista), 2)
    return {"n": len(cartera), "importe": suma(cartera),
            "vencidos": len(vencidos), "imp_vencidos": suma(vencidos),
            "por_vencer": len(por_vencer), "imp_por_vencer": suma(por_vencer)}


def control_libro(cur) -> list[dict]:
    """El saldo de cada cartera en el libro contra los valores que hay en ella
    (en cartera + rechazados que volvieron). Solo las carteras que alguna vez
    tuvieron valores; la diferencia, redondeada al centavo."""
    cur.execute("""
        SELECT s.id_cuenta, s.nombre, s.saldo AS libro,
               COALESCE(SUM(IF(v.estado = 'en_cartera', v.importe, 0)), 0) AS en_cartera,
               COALESCE(SUM(IF(v.estado = 'rechazado',  v.importe, 0)), 0) AS rechazados
          FROM v_saldos_cuentas_fondos s
          LEFT JOIN c_valores_de_terceros v
                 ON v.id_cuenta_fondos = s.id_cuenta AND v.estado IN ('en_cartera', 'rechazado')
         WHERE s.tipo_de_cuenta = 'R'
           AND s.id_cuenta IN (SELECT id_cuenta_fondos FROM c_valores_de_terceros WHERE id_cuenta_fondos IS NOT NULL)
         GROUP BY s.id_cuenta, s.nombre, s.saldo
         ORDER BY s.nombre""")
    filas = cur.fetchall()
    for c in filas:
        c["diferencia"] = round(float(c["libro"] or 0) - float(c["en_cartera"]) - float(c["rechazados"]), 2)
    return filas


def deposito_del_valor(cur, id_valor) -> dict | None:
    """El depósito vigente que llevó el valor al banco, con sus dos cuentas:
    `id_banco` (la del debe, que recibió la plata) e `id_cartera` (la del haber,
    de donde salió). El último paso a «depositado» con un movimiento no anulado
    (el de AEDA tiene la misma forma; el que deja anular un rechazo apunta al
    rechazo, que quedó anulado)."""
    cur.execute("""
        SELECT vm.id_movimiento_cuentas AS id_movimiento, mec.fecha_emision AS fecha,
               (SELECT d.id_cuenta_fondos FROM c_movimiento_entre_cuentas_det d
                 WHERE d.id_movimiento = mec.id AND d.debe > 0 ORDER BY d.id LIMIT 1) AS id_banco,
               (SELECT d.id_cuenta_fondos FROM c_movimiento_entre_cuentas_det d
                 WHERE d.id_movimiento = mec.id AND d.haber > 0 ORDER BY d.id LIMIT 1) AS id_cartera
          FROM c_valores_de_terceros_movimientos vm
          JOIN c_movimiento_entre_cuentas mec ON mec.id = vm.id_movimiento_cuentas
         WHERE vm.id_valor = %s AND vm.estado_nuevo = 'depositado' AND mec.fecha_anulacion IS NULL
         ORDER BY vm.id DESC LIMIT 1""", (id_valor,))
    return cur.fetchone()


def lineas_rechazo(cur, id_banco, importe, fecha_deposito) -> list[dict]:
    """Los débitos del extracto que pueden ser el rechazo: del banco donde se
    depositó, por el importe (con la tolerancia), desde unos días antes del
    depósito y sin conciliar ni marcar como excepción. Primero los que dicen
    «RECHAZ», después por cercanía de importe y de fecha."""
    importe = float(importe)
    cur.execute("""
        SELECT e.id, e.fecham, e.debito, e.concepto, e.ref_nro
          FROM c_extractos_bancarios e
         WHERE e.c_cuentas_de_fondos_id = %s
           AND e.debito BETWEEN %s AND %s
           AND e.fecham >= DATE_SUB(%s, INTERVAL %s DAY)
           AND NOT EXISTS (SELECT 1 FROM conciliacion_items ci WHERE ci.id_extracto = e.id)
         ORDER BY (UPPER(COALESCE(e.concepto, '')) LIKE '%%RECHAZ%%') DESC,
                  ABS(e.debito - %s), e.fecham, e.id
         LIMIT 20""", (id_banco, importe - TOLERANCIA_RECHAZO, importe + TOLERANCIA_RECHAZO,
                       fecha_deposito, DIAS_ANTES_DEPOSITO, importe))
    return cur.fetchall()


# =============================================================================
# El rechazo
# =============================================================================

def _conciliar_rechazo(cur, id_mov, id_banco, linea, uid) -> tuple[int | None, str | None]:
    """Ata el renglón del banco del rechazo al débito del extracto: un grupo de
    dos en la conciliación del período de la línea, como «Vincular».
    Devuelve (id de la conciliación, None) o (None, por qué no se pudo): sin
    conciliación para esa fecha, o cerrada, el movimiento queda pendiente."""
    cur.execute("""SELECT id FROM conciliacion_header
                    WHERE id_cuenta = %s AND %s BETWEEN fecha_desde AND fecha_hasta
                    ORDER BY id DESC LIMIT 1""", (id_banco, linea["fecham"]))
    fila = cur.fetchone()
    if not fila:
        return None, "no hay una conciliación de ese banco para la fecha del débito: vinculalo al crearla"
    conc = conc_mod._conc(cur, fila["id"], bloquear=True)
    if conc["estado"] == "cerrado":
        return None, "la conciliación de ese período está cerrada: para vincularlo hay que reabrirla"
    ext, error = conc_mod._validar_extracto(cur, conc, [linea["id"]])
    if error:
        return None, error
    dcs = conc_mod._dc_de(cur, "movimiento", id_mov, id_banco)
    if len(dcs) != 1:
        raise ValueError("El rechazo no quedó en el libro bancario del banco.")
    lib, error = conc_mod._validar_libro(cur, conc, [dcs[0]["id"]])
    if error:
        return None, error
    conc_mod._grabar_grupo(cur, conc, ext, lib, uid, f"Rechazo de valor · MOV-{id_mov}")
    return conc["id"], None


def rechazar_valor(cur, id_valor, fecha, id_destino, id_extracto, motivo, uid) -> dict:
    """Registra el rechazo de un valor depositado. No hace commit.

    `fecha`: date o None (la del débito elegido, o hoy). Devuelve
    {id_movimiento, id_conciliacion, aviso_conciliacion, valor, destino,
    diferencia, con_linea}. Cualquier impedimento es un ValueError con el texto
    para el usuario."""
    motivo = " ".join((motivo or "").split())[:150]
    if not motivo:
        raise ValueError("Para registrar el rechazo hay que decir el motivo.")

    cur.execute("SELECT * FROM c_valores_de_terceros WHERE id = %s FOR UPDATE", (id_valor,))
    v = cur.fetchone()
    if not v:
        raise ValueError("El valor no existe.")
    if v["estado"] != "depositado":
        raise ValueError(f"Solo se rechaza un valor depositado, y este está "
                         f"{ESTADOS.get(v['estado'], (v['estado'],))[0].lower()}.")

    dep = deposito_del_valor(cur, id_valor)
    if not dep or not dep["id_banco"]:
        raise ValueError("No encuentro el depósito vigente de este valor.")
    id_banco = dep["id_banco"]

    id_destino = id_destino or dep["id_cartera"]
    cur.execute("SELECT id, nombre, tipo_de_cuenta, habilitada FROM c_cuentas_de_fondos WHERE id = %s",
                (id_destino,))
    destino = cur.fetchone()
    if not destino or not destino["habilitada"]:
        raise ValueError("La cuenta a la que vuelve el valor no existe o no está habilitada.")
    if destino["tipo_de_cuenta"] not in ("R", "C"):
        raise ValueError("El valor rechazado vuelve a una cartera o a la caja, no a un banco.")

    importe = round(float(v["importe"]), 2)
    linea, diferencia = None, 0.0
    if id_extracto:
        cur.execute("""SELECT e.id, e.fecham, e.debito, e.concepto, e.c_cuentas_de_fondos_id,
                              EXISTS (SELECT 1 FROM conciliacion_items ci WHERE ci.id_extracto = e.id) AS tomada
                         FROM c_extractos_bancarios e WHERE e.id = %s""", (id_extracto,))
        linea = cur.fetchone()
        if not linea or linea["c_cuentas_de_fondos_id"] != id_banco:
            raise ValueError("La línea del extracto no es del banco donde se depositó el valor.")
        if not linea["debito"]:
            raise ValueError("La línea del extracto no es un débito.")
        diferencia = round(float(linea["debito"]) - importe, 2)
        if abs(diferencia) > TOLERANCIA_RECHAZO:
            raise ValueError(f"El débito del extracto ({linea['debito']}) no es el importe del valor ({importe}).")
        if linea["tomada"]:
            raise ValueError("Esa línea del extracto ya está conciliada o marcada como excepción.")

    if not fecha:
        fecha = linea["fecham"] if linea else datetime.date.today()
    if isinstance(fecha, datetime.datetime):
        fecha = fecha.date()
    if fecha > datetime.date.today():
        raise ValueError("La fecha del rechazo no puede ser posterior a hoy.")
    if dep["fecha"] and fecha < dep["fecha"]:
        raise ValueError(f"La fecha del rechazo no puede ser anterior al depósito ({dep['fecha']:%d/%m/%Y}).")
    fuera = anulaciones._fuera_de_periodo(cur, fecha)
    if fuera:
        raise ValueError(f"No se puede registrar con esa fecha: {fuera}.")

    nro = v["nro_cheque"] or v["id"]
    tipo_txt = TIPOS.get(v["tipo_valor"], v["tipo_valor"])
    comentario = (f"Rechazo {tipo_txt} N° {nro}"
                  f"{' de ' + v['razon_social_librador'] if v['razon_social_librador'] else ''}"
                  f" (depositado en MOV-{dep['id_movimiento']}): {motivo}")[:250]
    id_mov = _crear_movimiento(cur, "movimiento_entre_cuentas", fecha, id_banco, destino["id"], importe,
                               comentario, uid)

    cur.execute("""UPDATE c_valores_de_terceros SET estado = 'rechazado', id_cuenta_fondos = %s, actualizado = NOW()
                    WHERE id = %s""", (destino["id"], id_valor))
    obs = (f"Extracto #{linea['id']} del {linea['fecham']:%d/%m/%Y}: {linea['concepto'] or ''}"[:300]
           if linea else None)
    cur.execute("""INSERT INTO c_valores_de_terceros_movimientos
                       (id_valor, estado_anterior, estado_nuevo, fecha_movimiento, motivo, observaciones,
                        id_movimiento_cuentas, id_usuario)
                   VALUES (%s, 'depositado', 'rechazado', %s, %s, %s, %s, %s)""",
                (id_valor, fecha, f"Rechazo: {motivo}"[:200], obs, id_mov, uid))

    id_conc, aviso_conc = (_conciliar_rechazo(cur, id_mov, id_banco, linea, uid) if linea else (None, None))
    return {"id_movimiento": id_mov, "id_conciliacion": id_conc, "aviso_conciliacion": aviso_conc,
            "valor": v, "destino": destino, "diferencia": diferencia, "con_linea": bool(linea)}


# =============================================================================
# Pantallas
# =============================================================================

@valores_bp.route("/valores")
def lista():
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            filas = listar(cur)
            control = [c for c in control_libro(cur) if abs(c["diferencia"]) >= 0.01]
            cur.execute("""SELECT DISTINCT cf.id, cf.nombre FROM c_cuentas_de_fondos cf
                             JOIN c_valores_de_terceros v ON v.id_cuenta_fondos = cf.id ORDER BY cf.nombre""")
            cuentas = cur.fetchall()
    for v in filas:
        _enlaces(v)
    # Las tarjetas de arriba llevan a la grilla con el filtro puesto (?estado=, ?aviso=).
    estado = request.args.get("estado", "en_cartera")
    aviso_f = request.args.get("aviso", "")
    return render_template("tesoreria/valores.html", filas=filas, situacion=situacion(filas), control=control,
                           cuentas=cuentas, estados=ESTADOS, tipos=TIPOS, dias_aviso=DIAS_AVISO,
                           estado_inicial=estado if estado in ESTADOS or estado == "" else "en_cartera",
                           aviso_inicial=aviso_f if aviso_f in ("vencido", "por_vencer") else "",
                           url_deposito=_u("tes_mov.movimiento_nuevo", operacion="deposito"))


def _enlaces(v: dict) -> None:
    """Dónde está y los enlaces de origen y destino (solo los que el usuario
    puede abrir). Un depositado está en el banco del depósito: la columna
    `id_cuenta_fondos` sigue diciendo la cartera de donde salió."""
    v["donde"] = v["banco_deposito"] if v["estado"] == "depositado" and v["banco_deposito"] else v["cuenta"]
    v["url_origen"] = None
    if v["id_ingreso"]:
        if v["id_talonario"]:
            v["url_origen"] = url_for("fisca_rec.recibo", id_orden=v["id_ingreso"]) if any(
                puede(u) for u in URLS_RECIBO) else None
        if not v["url_origen"]:
            v["url_origen"] = url_for("tes_mov.ingreso", id_orden=v["id_ingreso"])
    v["url_deposito"] = url_for("tes_mov.movimiento", id_movimiento=v["id_deposito"]) if v["id_deposito"] else None
    v["url_rechazo"] = url_for("tes_mov.movimiento", id_movimiento=v["id_rechazo"]) if v["id_rechazo"] else None


@valores_bp.route("/valores/<int:id_valor>")
def ficha(id_valor):
    """Un valor y su historia: cada cambio de estado, con qué lo movió. Si está
    depositado, el formulario del rechazo."""
    salida = _guardia()
    if salida:
        return salida
    rechazo = None
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"{SQL_VALORES} WHERE v.id = %s", (id_valor,))
            valor = cur.fetchone()
            if not valor:
                flash("!El valor no existe.")
                return redirect(url_for("valores.lista"))
            cur.execute("""SELECT m.*, u.nombre AS usuario, io.nro_orden AS nro_ingreso,
                                  mc.fecha_anulacion AS mov_anulado
                             FROM c_valores_de_terceros_movimientos m
                             LEFT JOIN s_usuarios u ON u.id = m.id_usuario
                             LEFT JOIN ingreso_ordenes io ON io.id = m.id_ingreso
                             LEFT JOIN c_movimiento_entre_cuentas mc ON mc.id = m.id_movimiento_cuentas
                            WHERE m.id_valor = %s ORDER BY m.fecha_movimiento, m.id""", (id_valor,))
            historia = cur.fetchall()
            if valor["estado"] == "depositado":
                dep = deposito_del_valor(cur, id_valor)
                if dep and dep["id_banco"]:
                    cur.execute("""SELECT id, nombre, tipo_de_cuenta FROM c_cuentas_de_fondos
                                    WHERE habilitada = 1 AND tipo_de_cuenta IN ('R', 'C')
                                    ORDER BY tipo_de_cuenta DESC, nombre""")
                    destinos = cur.fetchall()
                    for c in destinos:
                        c["texto"] = f"{c['nombre']} · {TIPOS_CUENTA_TXT.get(c['tipo_de_cuenta'], '')}"
                    cur.execute("SELECT nombre FROM c_cuentas_de_fondos WHERE id = %s", (dep["id_banco"],))
                    rechazo = {"deposito": dep, "banco": (cur.fetchone() or {}).get("nombre"), "destinos": destinos,
                               "lineas": lineas_rechazo(cur, dep["id_banco"], valor["importe"], dep["fecha"])}
    valor["aviso"] = aviso(valor)
    _enlaces(valor)
    for m in historia:
        m["url"] = (url_for("tes_mov.movimiento", id_movimiento=m["id_movimiento_cuentas"])
                    if m["id_movimiento_cuentas"] else
                    url_for("tes_mov.ingreso", id_orden=m["id_ingreso"]) if m["id_ingreso"] else None)
    return render_template("tesoreria/valor.html", valor=valor, historia=historia, rechazo=rechazo,
                           estados=ESTADOS, tipos=TIPOS, dias_aviso=DIAS_AVISO, hoy=datetime.date.today(),
                           url_deposito=_u("tes_mov.movimiento_nuevo", operacion="deposito"),
                           puede_anular=puede(url_for("tes_mov.anulaciones_lista")))


def cambiar_vencimiento(cur, id_valor, nueva: datetime.date | None, motivo, uid) -> tuple:
    """Corrige el vencimiento de un valor en cartera, con su renglón en la
    historia. Devuelve (vencimiento de antes, valor). ValueError si no se puede."""
    motivo = (motivo or "").strip()
    if not nueva:
        raise ValueError("Elegí el vencimiento nuevo.")
    if not motivo:
        raise ValueError("Escribí el motivo del cambio: queda en la historia del valor.")
    cur.execute("""SELECT id, estado, nro_cheque, fecha_emision, fecha_vencimiento
                     FROM c_valores_de_terceros WHERE id = %s FOR UPDATE""", (id_valor,))
    v = cur.fetchone()
    if not v:
        raise ValueError("El valor no existe.")
    if v["estado"] != "en_cartera":
        raise ValueError("Solo se cambia el vencimiento de un valor en cartera.")
    if v["fecha_emision"] and nueva < v["fecha_emision"]:
        raise ValueError(f"No puede vencer antes de su emisión ({v['fecha_emision']:%d/%m/%Y}).")
    antes = v["fecha_vencimiento"]
    if antes == nueva:
        raise ValueError("Es el mismo vencimiento que tiene.")
    cur.execute("UPDATE c_valores_de_terceros SET fecha_vencimiento = %s, actualizado = NOW() WHERE id = %s",
                (nueva, id_valor))
    txt_antes = antes.strftime("%d/%m/%Y") if antes else "sin vencimiento"
    cur.execute("""INSERT INTO c_valores_de_terceros_movimientos
                       (id_valor, estado_anterior, estado_nuevo, motivo, observaciones, id_usuario)
                   VALUES (%s, 'en_cartera', 'en_cartera', %s, %s, %s)""",
                (id_valor, f"Vencimiento: {txt_antes} → {nueva:%d/%m/%Y}", motivo[:300], uid))
    return antes, v


@valores_bp.route("/valores/<int:id_valor>/vencimiento", methods=["POST"])
def vencimiento(id_valor):
    """Cambia el vencimiento de un valor en cartera (pedido del 21/12/2026)."""
    salida = _guardia()
    if salida:
        return salida
    volver = url_for("valores.ficha", id_valor=id_valor)
    try:
        nueva = datetime.date.fromisoformat((request.form.get("fecha_vencimiento") or "").strip())
    except ValueError:
        nueva = None
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            antes, v = cambiar_vencimiento(cur, id_valor, nueva, request.form.get("motivo"), _uid())
        conn.commit()
    except ValueError as e:
        conn.rollback()
        flash(f"!{e}")
        return redirect(volver)
    except Exception:
        conn.rollback()
        log.exception("valores.vencimiento %s", id_valor)
        raise
    finally:
        conn.close()
    flash(f"Vencimiento cambiado: {antes:%d/%m/%Y} → {nueva:%d/%m/%Y}." if antes
          else f"Vencimiento cargado: {nueva:%d/%m/%Y}.")
    return redirect(volver)


@valores_bp.route("/valores/<int:id_valor>/rechazar", methods=["POST"])
def rechazar(id_valor):
    """Registra el rechazo del banco sobre un valor depositado."""
    salida = _guardia()
    if salida:
        return salida
    volver = url_for("valores.ficha", id_valor=id_valor)
    fecha = None
    if (request.form.get("fecha") or "").strip():
        try:
            fecha = datetime.date.fromisoformat(request.form["fecha"].strip())
        except ValueError:
            flash("!La fecha no es una fecha.")
            return redirect(volver)
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            r = rechazar_valor(cur, id_valor, fecha, request.form.get("id_cuenta_destino", type=int),
                               request.form.get("id_extracto", type=int), request.form.get("motivo"), _uid())
        conn.commit()
    except ValueError as e:
        conn.rollback()
        flash(f"!{e}")
        return redirect(volver)
    except Exception:
        conn.rollback()
        log.exception("valores.rechazar %s", id_valor)
        raise
    finally:
        conn.close()

    msg = (f"Rechazo registrado en MOV-{r['id_movimiento']}: el valor vuelve a {r['destino']['nombre']} "
           f"como rechazado.")
    if r["id_conciliacion"]:
        msg += " El débito del extracto quedó conciliado."
        if abs(r["diferencia"]) > 0.005:
            dif = r["diferencia"]
            msg = ("!" + msg + f" El banco debitó $ {abs(dif):.2f}".replace(".", ",")
                   + f" {'más' if dif > 0 else 'menos'} que el importe del valor: conviene revisarlo.")
    elif r["con_linea"]:
        msg = "!" + msg + f" El débito no quedó conciliado: {r['aviso_conciliacion']}."
    else:
        msg += " Falta conciliarlo con el débito del extracto."
    flash(msg)
    return redirect(volver)
