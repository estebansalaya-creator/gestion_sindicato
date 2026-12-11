"""
tesoreria_inversiones.py — Tesorería › Inversiones (/tesoreria/inversiones).

Pedido del 11/12/2026 (la opción del menú estaba «pendiente»). Portado de
`gestion_adm/tesoreria_routes.inversiones` con el sistema de estilos de acá.

Plazos fijos: constituir, renovar y rescatar. El movimiento entre cuentas dice
que la plata pasó del banco a la cuenta de inversión (tipo I); `c_inversiones`
dice en qué condiciones quedó colocada: certificado, vencimiento, TNA y si se
renueva sola. Sin eso no hay forma de saber qué vence esta semana.

    Constituir  movimiento «inversiones» banco → inversión + la fila vigente.
    Renovar     sin movimiento (la plata no se mueve): la vigente pasa a
                «renovada» y se crea otra desde su vencimiento, con el capital
                más los intereses si se capitalizan.
    Rescatar    movimiento inversión → banco por el capital; «rescatada».

Los intereses no son un movimiento entre cuentas, son plata nueva: van como
orden de ingreso con el motivo INTERESES GANADOS (a la cuenta de inversión al
renovar, al banco al rescatar), que los lleva a su cuenta contable.

ANULAR (Tesorería › Anulaciones, ver `al_anular_movimiento`)
  - El movimiento de la constitución de una inversión vigente: la inversión
    pasa a «cancelada». Si ya se renovó o se rescató, no se anula.
  - El del rescate: la inversión vuelve a «vigente». La orden de ingreso de
    los intereses es otro comprobante y se anula aparte.
"""
from __future__ import annotations

import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from flask import Blueprint, flash, redirect, render_template, request, url_for

import movimientos_fondos as mf
from db import get_connection, puede
from numeracion import proximo_numero
from pagos_datos import leer_importe
from tesoreria_movimientos import _crear_movimiento, _fecha, _fecha_valida, _guardia, _pesos, _uid

tes_inv_bp = Blueprint("tes_inv", __name__, url_prefix="/tesoreria")

URL = "/tesoreria/inversiones"
MOTIVO_INTERESES = "INTERESES GANADOS"
CENT = Decimal("0.01")


def _d(v) -> Decimal:
    try:
        return Decimal(str(v or 0)).quantize(CENT, ROUND_HALF_UP)
    except InvalidOperation:
        return Decimal("0")


def _tasa(texto) -> Decimal | None:
    """La TNA llega de un <input type=number> (punto decimal); se acepta la coma."""
    try:
        v = Decimal((texto or "").strip().replace(",", "."))
    except InvalidOperation:
        return None
    return v if Decimal("0") <= v <= Decimal("999") else None


def intereses_proyectados(capital, tna, dias) -> Decimal:
    """Interés lineal sobre TNA, base 365: como se pacta un plazo fijo local."""
    return _d(_d(capital) * Decimal(str(tna or 0)) / 100 * int(dias or 0) / 365)


def _motivo_intereses(cur) -> int:
    cur.execute("SELECT id FROM c_motivos_de_ingreso WHERE descripcion LIKE %s AND activo = 1 ORDER BY id LIMIT 1",
                (MOTIVO_INTERESES + "%",))
    m = cur.fetchone()
    if not m:
        raise ValueError(f"Falta el motivo de ingreso «{MOTIVO_INTERESES}» (Tesorería › Tablas › Motivos de "
                         "Ingreso, con su cuenta contable): sin él no se registran los intereses.")
    return m["id"]


def _ingreso_por_intereses(cur, fecha, id_cuenta, importe: Decimal, detalle: str, uid) -> str:
    nro = proximo_numero(cur, "ingreso_ordenes", fecha)
    cur.execute("""INSERT INTO ingreso_ordenes (nro_orden, clase, anio, fecha, estado, id_cuenta, importe_total,
                                                 moneda, origen, observaciones, id_usuario_creacion)
                   VALUES (%s, 'varios', %s, %s, 'confirmado', %s, %s, 'ARS', 'manual', %s, %s)""",
                (nro, fecha.year, fecha, id_cuenta, importe, detalle[:2000], uid))
    id_ing = cur.lastrowid
    cur.execute("INSERT INTO ingreso_ordenes_cuentas (id_orden, id_cuenta_fondos, importe) VALUES (%s, %s, %s)",
                (id_ing, id_cuenta, importe))
    cur.execute("""INSERT INTO ingreso_ordenes_detalle (id_orden, tipo, id_motivo_ingreso, descripcion, importe)
                   VALUES (%s, 'ingreso', %s, %s, %s)""", (id_ing, _motivo_intereses(cur), detalle[:200], importe))
    mf.registrar_ingreso(cur, id_ing)
    return nro


def _cuenta(cur, id_cuenta, tipo: str, que: str) -> dict:
    cur.execute("SELECT id, nombre, tipo_de_cuenta, habilitada FROM c_cuentas_de_fondos WHERE id = %s", (id_cuenta or 0,))
    c = cur.fetchone()
    if not c or not c["habilitada"] or c["tipo_de_cuenta"] != tipo:
        raise ValueError(f"Elegí {que}.")
    return c


def _vigente(cur, id_inv) -> dict:
    cur.execute("SELECT * FROM c_inversiones WHERE id = %s AND estado = 'vigente' FOR UPDATE", (id_inv or 0,))
    inv = cur.fetchone()
    if not inv:
        raise ValueError("Esa inversión ya no está vigente.")
    return inv


def constituir(cur, f, uid) -> str:
    f_const, f_vto = _fecha(f.get("fecha_constitucion")), _fecha(f.get("fecha_vencimiento"))
    capital, tna = _d(leer_importe(f.get("capital"))), _tasa(f.get("tna"))
    cert = " ".join((f.get("nro_certificado") or "").split())[:30] or None
    coment = " ".join((f.get("comentario") or "").split())[:250] or None
    if not f_const or not f_vto:
        raise ValueError("Faltan las fechas.")
    if f_vto <= f_const:
        raise ValueError("El vencimiento tiene que ser posterior a la constitución.")
    if capital <= 0:
        raise ValueError("El capital tiene que ser mayor que cero.")
    if tna is None:
        raise ValueError("La TNA no es válida.")
    error = _fecha_valida(cur, f_const)
    if error:
        raise ValueError(error)
    banco = _cuenta(cur, f.get("id_cuenta_banco", type=int), "B", "la cuenta del banco de la que sale")
    inv = _cuenta(cur, f.get("id_cuenta_inversion", type=int), "I", "la cuenta de inversión")
    texto = (f"Constitución de plazo fijo{(' ' + cert) if cert else ''} al {f_vto:%d/%m/%Y}, "
             f"TNA {str(tna).rstrip('0').rstrip('.').replace('.', ',')} %")
    id_mov = _crear_movimiento(cur, "inversiones", f_const, banco["id"], inv["id"], capital, texto[:250], uid)
    cur.execute("""INSERT INTO c_inversiones (c_cuentas_de_fondosId, c_movimiento_entre_cuentasId, nro_certificado,
                                              fecha_constitucion, fecha_vencimiento, capital, tna,
                                              renovacion_automatica, comentario, id_usuario)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (inv["id"], id_mov, cert, f_const, f_vto, capital, tna, 1 if f.get("renovacion_automatica") else 0,
                 coment, uid))
    return f"Plazo fijo constituido en {inv['nombre']} por {_pesos(capital)}, vence el {f_vto:%d/%m/%Y} (MOV-{id_mov})."


def renovar(cur, f, uid) -> str:
    inv = _vigente(cur, f.get("id_inversion", type=int))
    f_vto, tna = _fecha(f.get("fecha_vencimiento")), _tasa(f.get("tna"))
    intereses = _d(leer_importe(f.get("intereses")) or 0)
    capitalizar = bool(f.get("capitalizar"))
    f_renov = inv["fecha_vencimiento"]
    if not f_vto or f_vto <= f_renov:
        raise ValueError(f"El nuevo vencimiento tiene que ser posterior al actual ({f_renov:%d/%m/%Y}).")
    if tna is None:
        raise ValueError("La TNA no es válida.")
    if intereses < 0:
        raise ValueError("Los intereses no pueden ser negativos.")
    if intereses > 0:
        error = _fecha_valida(cur, f_renov)
        if error:
            raise ValueError(f"Los intereses van con la fecha del vencimiento ({f_renov:%d/%m/%Y}): {error}")
    capital = _d(inv["capital"]) + (intereses if capitalizar else 0)
    cur.execute("""INSERT INTO c_inversiones (c_cuentas_de_fondosId, c_inversiones_origenId, nro_certificado,
                                              fecha_constitucion, fecha_vencimiento, capital, tna,
                                              renovacion_automatica, comentario, id_usuario)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (inv["c_cuentas_de_fondosId"], inv["id"], inv["nro_certificado"], f_renov, f_vto, capital, tna,
                 1 if f.get("renovacion_automatica") else 0,
                 f"Renovación de la inversión {inv['id']}" + (" con los intereses capitalizados" if capitalizar and intereses else ""),
                 uid))
    cur.execute("""UPDATE c_inversiones SET estado = 'renovada', intereses_cobrados = %s, fecha_rescate = %s
                    WHERE id = %s""", (intereses, f_renov, inv["id"]))
    msg = f"Inversión renovada al {f_vto:%d/%m/%Y} por {_pesos(capital)}."
    if intereses > 0:
        nro = _ingreso_por_intereses(cur, f_renov, inv["c_cuentas_de_fondosId"], intereses,
                                     f"Intereses de la inversión {inv['id']}"
                                     + (f" ({inv['nro_certificado']})" if inv["nro_certificado"] else "")
                                     + (" capitalizados" if capitalizar else " cobrados"), uid)
        msg += f" Intereses por {_pesos(intereses)} en la orden de ingreso {nro}."
    return msg


def rescatar(cur, f, uid) -> str:
    inv = _vigente(cur, f.get("id_inversion", type=int))
    f_resc = _fecha(f.get("fecha_rescate"))
    intereses = _d(leer_importe(f.get("intereses")) or 0)
    if not f_resc:
        raise ValueError("Falta la fecha del rescate.")
    if f_resc < inv["fecha_constitucion"]:
        raise ValueError("El rescate no puede ser anterior a la constitución.")
    if intereses < 0:
        raise ValueError("Los intereses no pueden ser negativos.")
    error = _fecha_valida(cur, f_resc)
    if error:
        raise ValueError(error)
    banco = _cuenta(cur, f.get("id_cuenta_banco", type=int), "B", "la cuenta del banco a la que entra")
    capital = _d(inv["capital"])
    id_mov = _crear_movimiento(cur, "inversiones", f_resc, inv["c_cuentas_de_fondosId"], banco["id"], capital,
                               ("Rescate de plazo fijo" + (f" {inv['nro_certificado']}" if inv["nro_certificado"] else ""))[:250],
                               uid)
    cur.execute("""UPDATE c_inversiones SET estado = 'rescatada', c_movimiento_entre_cuentasId_rescate = %s,
                          intereses_cobrados = %s, fecha_rescate = %s WHERE id = %s""",
                (id_mov, intereses, f_resc, inv["id"]))
    msg = f"Plazo fijo rescatado: {_pesos(capital)} a {banco['nombre']} (MOV-{id_mov})."
    if intereses > 0:
        nro = _ingreso_por_intereses(cur, f_resc, banco["id"], intereses,
                                     f"Intereses del rescate de la inversión {inv['id']}"
                                     + (f" ({inv['nro_certificado']})" if inv["nro_certificado"] else ""), uid)
        msg += f" Intereses por {_pesos(intereses)} en la orden de ingreso {nro}."
    return msg


# =============================================================================
# Anulaciones (las llama tesoreria_movimientos.anular)
# =============================================================================

def impedimento_movimiento(cur, id_mov) -> str | None:
    """Por qué no se anula el movimiento de una inversión, o None."""
    cur.execute("""SELECT id, estado FROM c_inversiones WHERE c_movimiento_entre_cuentasId = %s""", (id_mov,))
    i = cur.fetchone()
    if i and i["estado"] != "vigente":
        return (f"constituyó la inversión {i['id']}, que ya está {i['estado']}"
                + (" (primero se anula el movimiento del rescate)" if i["estado"] == "rescatada" else ""))
    return None


def al_anular_movimiento(cur, id_mov) -> str:
    """Lo que cambia en la inversión al anular su movimiento. Devuelve el texto para el aviso."""
    cur.execute("SELECT id FROM c_inversiones WHERE c_movimiento_entre_cuentasId = %s AND estado = 'vigente' FOR UPDATE",
                (id_mov,))
    i = cur.fetchone()
    if i:
        cur.execute("UPDATE c_inversiones SET estado = 'cancelada' WHERE id = %s", (i["id"],))
        return f" La inversión {i['id']} quedó cancelada."
    cur.execute("""SELECT id, intereses_cobrados FROM c_inversiones
                    WHERE c_movimiento_entre_cuentasId_rescate = %s AND estado = 'rescatada' FOR UPDATE""", (id_mov,))
    i = cur.fetchone()
    if i:
        cur.execute("""UPDATE c_inversiones SET estado = 'vigente', c_movimiento_entre_cuentasId_rescate = NULL,
                              intereses_cobrados = NULL, fecha_rescate = NULL WHERE id = %s""", (i["id"],))
        return (f" La inversión {i['id']} vuelve a estar vigente."
                + (" La orden de ingreso de los intereses se anula aparte." if _d(i["intereses_cobrados"]) > 0 else ""))
    return ""


# =============================================================================
# Pantalla
# =============================================================================

@tes_inv_bp.route("/inversiones", methods=["GET", "POST"])
def inversiones():
    salida = _guardia([URL])
    if salida:
        return salida
    errores: list[str] = []
    if request.method == "POST":
        modo = request.form.get("modo") or ""
        accion = {"constituir": constituir, "renovar": renovar, "rescatar": rescatar}.get(modo)
        if not accion:
            errores.append("No sé qué operación hacer.")
        else:
            conn = get_connection()
            try:
                conn.begin()
                with conn.cursor() as cur:
                    msg = accion(cur, request.form, _uid())
                conn.commit()
                flash(msg)
                return redirect(url_for("tes_inv.inversiones"))
            except ValueError as e:
                conn.rollback()
                errores.append(str(e))
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT id, nombre, tipo_de_cuenta FROM c_cuentas_de_fondos
                            WHERE habilitada = 1 AND tipo_de_cuenta IN ('B', 'I') ORDER BY nombre""")
            todas = cur.fetchall()
            cur.execute("""SELECT i.*, c.nombre AS cuenta,
                                  DATEDIFF(i.fecha_vencimiento, i.fecha_constitucion) AS dias,
                                  DATEDIFF(i.fecha_vencimiento, CURDATE()) AS faltan
                             FROM c_inversiones i JOIN c_cuentas_de_fondos c ON c.id = i.c_cuentas_de_fondosId
                            WHERE i.estado = 'vigente' ORDER BY i.fecha_vencimiento""")
            vigentes = cur.fetchall()
            cur.execute("""SELECT i.*, c.nombre AS cuenta FROM c_inversiones i
                             JOIN c_cuentas_de_fondos c ON c.id = i.c_cuentas_de_fondosId
                            WHERE i.estado <> 'vigente'
                            ORDER BY i.fecha_rescate IS NULL, i.fecha_rescate DESC, i.id DESC LIMIT 60""")
            historial = cur.fetchall()
            cur.execute("SELECT 1 FROM c_motivos_de_ingreso WHERE descripcion LIKE %s AND activo = 1 LIMIT 1",
                        (MOTIVO_INTERESES + "%",))
            hay_motivo = bool(cur.fetchone())
    for v in vigentes:
        v["intereses_proyectados"] = intereses_proyectados(v["capital"], v["tna"], v["dias"])
    return render_template("tesoreria/inversiones.html", errores=errores, vigentes=vigentes, historial=historial,
                           cuentas_banco=[c for c in todas if c["tipo_de_cuenta"] == "B"],
                           cuentas_inv=[c for c in todas if c["tipo_de_cuenta"] == "I"],
                           hoy=datetime.date.today(), hay_motivo=hay_motivo,
                           total_vigente=sum((_d(v["capital"]) for v in vigentes), Decimal("0")),
                           puede_mov=puede("/tesoreria/movimientos"))
