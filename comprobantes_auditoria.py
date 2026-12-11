"""
comprobantes_auditoria.py — Auditoría de comprobantes de proveedores: el paso
entre cargar un comprobante y deberlo.

Portado de gestion_adm (auditoria_comprobantes.py), pedido del 11/12/2026: «me
falta la opción de auditoría de comprobantes para que pase a la cuenta corriente
del proveedor».

    carga del comprobante → expediente + liquidación ABIERTA (sin fecha de cierre)
      → AUDITORÍA: aprobar le pone la fecha de cierre y el expediente pasa a
        «liquidado» → cuenta corriente (v_cc_proveedores_movimientos pide
        fecha_cierre) y órdenes de pago (v_expedientes_liquidados_impagos pide
        estado 'liquidado')

La fecha de cierre es la marca de «esto ya lo miró alguien». Esta pantalla es
el único lugar donde se escribe (además de la carga, cuando quien carga tiene
permiso de auditar y pide aprobarlo en el momento: ver `aprobar`).

CONTROLES PARA APROBAR (los de gestion_adm)
-------------------------------------------
  · ARCA lo valida: constatado 'A' (lo vinculado a Mis Comprobantes con el
    mismo importe y CAE también queda en 'A', comprobantes_datos.
    marcar_verificacion_mis).
  · Alguien lo vio: el PDF leído solo y coincidente, o verificado a ojo.
  · La imputación completa: rubro de pasivo y concepto de gasto.
El Administrador puede aprobar sin las dos primeras (no sin imputación), y el
motivo de lo que se salteó queda escrito en el movimiento del expediente.

Lo que se sacó por ser de la obra social: Integración (DS, documentación de la
SSS), hospitales, FACOEP y visibilidad por áreas.

Permiso: la opción de menú «Auditoría de Comprobantes» (/comprobantes/auditoria).
"""
from __future__ import annotations

import datetime
import json
import logging
from decimal import Decimal, InvalidOperation

import pymysql
from flask import (Blueprint, flash, jsonify, redirect, render_template, request, session,
                   url_for)

import comprobantes_datos as cd
from db import ROL_ADMIN, get_connection, puede, tiene_rol, validasesion

log = logging.getLogger(__name__)

auditoria_comp_bp = Blueprint("auditoria_comp", __name__, url_prefix="/comprobantes/auditoria")

URL = "/comprobantes/auditoria"


def puede_auditar() -> bool:
    return puede(URL)


def _usuario_id():
    return session.get("sind_usuario_id")


# =============================================================================
# Reglas (sin Flask: las usan esta pantalla y la carga del comprobante)
# =============================================================================

def falta_verificacion(cur, id_liquidacion: int) -> str | None:
    """
    El motivo por el que el comprobante todavía no se puede dar por bueno, o
    None. Hacen falta dos cosas distintas: que ARCA lo valide (existe y es de
    quien dice) y que alguien lo haya visto (el PDF es el de este expediente).
    Una sola no alcanza: la constatación no dice que el PDF sea el que va, y
    haber visto el PDF no dice que el comprobante exista.
    """
    cur.execute("""SELECT c.numero_completo, c.constatacion_resultado, c.leido_automatico,
                          c.verificado_visual, (c.ruta_local IS NULL OR c.ruta_local = '') AS sin_pdf
                     FROM c_pasivo_liquidacion l
                     JOIN me_expedientes e ON e.id = l.id_expediente
                     JOIN f_comprobantes_arca c ON c.id = e.id_comprobante
                    WHERE l.id = %s""", (id_liquidacion,))
    c = cur.fetchone()
    if not c:
        return None
    falta = []
    if c["constatacion_resultado"] != "A":
        falta.append("validarlo en ARCA")
    if not (c["leido_automatico"] or c["verificado_visual"]):
        falta.append("cargar el PDF" if c["sin_pdf"] else "verificar el PDF a ojo")
    if not falta:
        return None
    return f"{c['numero_completo'] or 'El comprobante'}: falta {' y '.join(falta)} antes de aprobarlo."


def _liquidacion(cur, id_liquidacion: int) -> dict | None:
    cur.execute("""SELECT l.id, l.fecha_cierre, l.id_rubro_pasivo, l.importe_liquidado, l.id_expediente,
                          e.nro_expediente, e.estado, e.id_proveedor, e.id_comprobante
                     FROM c_pasivo_liquidacion l
                     JOIN me_expedientes e ON e.id = l.id_expediente
                    WHERE l.id = %s FOR UPDATE""", (id_liquidacion,))
    return cur.fetchone()


def _estado_al_aprobar(estado_actual: str) -> str:
    """`liquidado`, salvo que ya esté `pagado` (pagado con la liquidación
    abierta): volverlo a liquidado lo haría parecer impago (gestion_adm)."""
    return "pagado" if estado_actual == "pagado" else "liquidado"


def _validar_imputacion(cur, liq: dict, id_rubro, renglones) -> str | None:
    """La cuenta y los conceptos tienen que ser activos de la ficha del
    proveedor, y los conceptos tienen que sumar justo el comprobante: una
    diferencia «por redondeo» deja mal la cuenta de gastos sin que nadie se entere."""
    nro = liq["nro_expediente"]
    if not id_rubro:
        return f"{nro}: falta el rubro de pasivo."
    if not renglones:
        return f"{nro}: no se indicó ningún concepto de gasto."
    op = cd.opciones_de_imputacion(cur, liq["id_proveedor"])
    if int(id_rubro) not in {r["id"] for r in op["rubros"]}:
        return f"{nro}: ese rubro de pasivo no está activo en la ficha del proveedor."
    validos = {c["id"] for c in op["conceptos"]}
    if any(c not in validos for c, _ in renglones):
        return f"{nro}: hay un concepto de gasto que no está activo en la ficha del proveedor."
    if len({c for c, _ in renglones}) != len(renglones):
        return f"{nro}: el mismo concepto está dos veces; juntalo en un renglón."
    total = sum(i for _, i in renglones)
    esperado = Decimal(str(liq["importe_liquidado"]))
    if total != esperado:
        return (f"{nro}: los conceptos suman {_pesos(total)} y el comprobante es de "
                f"{_pesos(esperado)}. Tienen que coincidir.")
    return None


def _reemplazar_detalle(cur, id_liquidacion, id_rubro, renglones, devengado, comentario, usuario_id):
    cur.execute("DELETE FROM c_pasivo_liquidacion_detalle WHERE id_pasivo_liquidacion = %s", (id_liquidacion,))
    for id_concepto, importe in renglones:
        cur.execute("""INSERT INTO c_pasivo_liquidacion_detalle
                         (id_pasivo_liquidacion, id_rubro_pasivo, id_concepto_liquidacion,
                          importe_liquidado, importe_debitado, fecha_devengado, comentario, id_usuario)
                       VALUES (%s, %s, %s, %s, 0, %s, %s, %s)""",
                    (id_liquidacion, id_rubro, id_concepto, importe, devengado, comentario, usuario_id or 0))
    cur.execute("UPDATE c_pasivo_liquidacion SET id_rubro_pasivo = %s WHERE id = %s", (id_rubro, id_liquidacion))


def aprobar(cur, id_liquidacion: int, usuario_id=None, forzar: bool = False,
            id_rubro=None, renglones=None, origen: str = "auditoría") -> str | None:
    """
    Cierra la liquidación: fecha de cierre hoy, el gasto devengado hoy y el
    expediente en «liquidado». Desde acá es deuda: entra en la cuenta corriente
    y en las órdenes de pago. Devuelve el error, o None.

    `renglones` [(id_concepto, importe)] + `id_rubro`: aprueba con esa
    imputación (reemplaza el detalle). Sin ellos, con la que tiene.

    `forzar` (solo el Administrador; lo controla quien llama): aprueba aunque
    falte la constatación o la verificación del PDF, y lo escribe en el
    movimiento. Imputar no se saltea: no es un control, es un dato que falta.
    """
    liq = _liquidacion(cur, id_liquidacion)
    if not liq:
        return "No se encontró la liquidación."
    nro = liq["nro_expediente"]
    if liq["fecha_cierre"]:
        return f"{nro} ya estaba aprobado."
    if liq["estado"] in ("anulado", "rechazado"):
        return f"{nro} está {cd.ESTADOS_LABEL.get(liq['estado'], liq['estado']).lower()}: no se aprueba."

    falta = falta_verificacion(cur, id_liquidacion)
    if falta and not forzar:
        return falta

    hoy = datetime.date.today()
    if renglones is not None:
        err = _validar_imputacion(cur, liq, id_rubro, renglones)
        if err:
            return err
        _reemplazar_detalle(cur, id_liquidacion, int(id_rubro), renglones, hoy,
                            f"Liquidado en {origen}.", usuario_id)
    else:
        cur.execute("""SELECT COUNT(*) AS n, SUM(id_concepto_liquidacion IS NULL) AS sin_concepto
                         FROM c_pasivo_liquidacion_detalle WHERE id_pasivo_liquidacion = %s""", (id_liquidacion,))
        d = cur.fetchone()
        if not liq["id_rubro_pasivo"] or not d["n"] or d["sin_concepto"]:
            return f"{nro}: falta el rubro de pasivo o el concepto de gasto. Completalos antes de aprobar."

    # `fecha_devengado` es la de cierre: el gasto se devenga cuando la auditoría
    # lo aprueba, no cuando el proveedor emitió (el período va aparte).
    cur.execute("UPDATE c_pasivo_liquidacion SET fecha_cierre = %s WHERE id = %s", (hoy, id_liquidacion))
    cur.execute("""UPDATE c_pasivo_liquidacion_detalle SET fecha_devengado = %s
                    WHERE id_pasivo_liquidacion = %s""", (hoy, id_liquidacion))
    estado = _estado_al_aprobar(liq["estado"])
    cur.execute("UPDATE me_expedientes SET estado = %s, actualizado = NOW() WHERE id = %s",
                (estado, liq["id_expediente"]))
    obs = (f"Auditoría aprobada ({origen}): la liquidación pasa a ser deuda exigible y entra en la "
           "cuenta corriente del proveedor.")
    if falta:
        obs += f" APROBADA POR UN ADMINISTRADOR SIN VERIFICACIÓN COMPLETA. Lo que faltaba: {falta}"
    cd.movimiento(cur, liq["id_expediente"], "aprobacion", estado, usuario_id, obs)
    return None


def imputar(cur, id_liquidacion: int, id_rubro, renglones, usuario_id=None) -> str | None:
    """Cambia la imputación de una liquidación pendiente SIN aprobarla (para
    corregirla ahora y aprobar cuando esté verificada)."""
    liq = _liquidacion(cur, id_liquidacion)
    if not liq:
        return "No se encontró la liquidación."
    if liq["fecha_cierre"]:
        return f"{liq['nro_expediente']} ya está aprobado: su imputación no se cambia desde acá."
    err = _validar_imputacion(cur, liq, id_rubro, renglones)
    if err:
        return err
    # La fecha de devengado de la propuesta se conserva: la de verdad la pone `aprobar`.
    cur.execute("""SELECT MIN(fecha_devengado) AS f FROM c_pasivo_liquidacion_detalle
                    WHERE id_pasivo_liquidacion = %s""", (id_liquidacion,))
    devengado = (cur.fetchone() or {}).get("f") or datetime.datetime.now()
    _reemplazar_detalle(cur, id_liquidacion, int(id_rubro), renglones, devengado,
                        "Imputación cambiada en auditoría.", usuario_id)
    cd.movimiento(cur, liq["id_expediente"], "nota", liq["estado"], usuario_id,
                  f"Imputación cambiada en auditoría (sin aprobar): {len(renglones)} concepto(s).")
    return None


def rechazar(cur, id_liquidacion: int, motivo: str, usuario_id=None) -> str | None:
    """
    Devuelve el expediente a la mesa de entradas como «Rechazado», con el
    motivo en sus movimientos. La liquidación abierta se CONSERVA (en esto se
    aparta de gestion_adm, que la borra y deja el expediente sin nada que
    auditar): un rechazado no figura en la bandeja ni como pendiente en la
    cuenta corriente, y cuando la mesa lo resuelve (adjunta el PDF correcto,
    habla con el proveedor) y registra la «Aprobación», vuelve solo a la
    auditoría. Si no tiene arreglo, la mesa lo anula y ahí se saca la liquidación.
    """
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        return "Hace falta el motivo del rechazo: es lo que va a leer la mesa de entradas."
    liq = _liquidacion(cur, id_liquidacion)
    if not liq:
        return "No se encontró la liquidación."
    if liq["fecha_cierre"]:
        return f"{liq['nro_expediente']} ya está aprobado: lo que corresponde es una nota de crédito."
    cur.execute("UPDATE me_expedientes SET estado = 'rechazado', actualizado = NOW() WHERE id = %s",
                (liq["id_expediente"],))
    cd.movimiento(cur, liq["id_expediente"], "rechazo", "rechazado", usuario_id,
                  "Auditoría rechazó la liquidación: " + motivo[:400])
    return None


def verificar_pdf(cur, id_comprobante: int, usuario_id) -> str | None:
    """Una persona abrió el PDF y confirma que es el del comprobante. Queda con
    nombre y fecha: es una afirmación de alguien, no un resultado automático."""
    cur.execute("""UPDATE f_comprobantes_arca SET verificado_visual = 1, verificado_por = %s,
                          verificado_fch = NOW()
                    WHERE id = %s AND ruta_local IS NOT NULL AND ruta_local <> ''""",
                (usuario_id, id_comprobante))
    return None if cur.rowcount else "No se puede verificar un comprobante sin PDF."


# =============================================================================
# Consulta
# =============================================================================

SQL_PENDIENTES = """
    SELECT l.id, l.importe_liquidado, l.periodo, l.id_rubro_pasivo, l.comentario,
           e.id AS id_expediente, e.nro_expediente, e.estado AS estado_exp, e.creado AS fecha_ingreso,
           e.id_proveedor, e.cuit_emisor, e.razon_social_emisor,
           u.nombre AS usuario_ingreso,
           c.id AS id_comprobante, c.numero_completo, c.fecha_emision, tc.descripcion AS tipo_desc,
           c.constatacion_resultado, c.leido_automatico, c.verificado_visual,
           (c.ruta_local IS NOT NULL AND c.ruta_local <> '') AS tiene_pdf,
           r.nombre AS rubro,
           (SELECT GROUP_CONCAT(CONCAT(d.id_concepto_liquidacion, '\t', d.importe_liquidado, '\t',
                                       COALESCE(g.descripcion, '')) ORDER BY d.id SEPARATOR '\n')
              FROM c_pasivo_liquidacion_detalle d
              LEFT JOIN c_concepto_de_gastos g ON g.id = d.id_concepto_liquidacion
             WHERE d.id_pasivo_liquidacion = l.id) AS reparto,
           (SELECT COUNT(*) FROM c_proveedores_cuentas_pasivo x
             WHERE x.id_proveedor = e.id_proveedor AND x.activa = 1) AS n_rubros,
           (SELECT COUNT(*) FROM c_proveedores_cuentas_gasto x
             WHERE x.id_proveedor = e.id_proveedor AND x.activa = 1) AS n_conceptos
      FROM c_pasivo_liquidacion l
      JOIN me_expedientes e ON e.id = l.id_expediente
      LEFT JOIN f_comprobantes_arca c ON c.id = e.id_comprobante
      LEFT JOIN arca_tipo_comprobante tc ON tc.codigo = LPAD(c.tipo_comprobante, 3, '0')
      LEFT JOIN c_rubros_de_pasivo r ON r.id = l.id_rubro_pasivo
      LEFT JOIN s_usuarios u ON u.id = e.usuario_creacion
     WHERE l.fecha_cierre IS NULL
       AND e.estado NOT IN ('anulado', 'rechazado', 'reintegro')
"""


def pendientes(cur, id_proveedor=None) -> list[dict]:
    extra, par = "", []
    if id_proveedor:
        extra, par = " AND e.id_proveedor = %s", [id_proveedor]
    cur.execute(SQL_PENDIENTES + extra + " ORDER BY e.creado, e.nro_expediente", par)
    filas = list(cur.fetchall())
    for r in filas:
        r["renglones"] = [{"id": int(a), "importe": float(b), "concepto": c}
                          for a, b, c in (x.split("\t") for x in (r["reparto"] or "").split("\n") if x.count("\t") == 2)
                          if a and a != "None"]
        # Texto común (no Markup): ui.accion lo escapa en el data-renglones.
        r["renglones_json"] = json.dumps([{"id": x["id"], "importe": x["importe"]} for x in r["renglones"]])
        r["falta"] = _falta_fila(r)
    return filas


def _falta_fila(r: dict) -> str:
    """Lo mismo que `falta_verificacion` + la imputación, para la grilla sin
    una consulta por fila."""
    falta = []
    if r["constatacion_resultado"] != "A":
        falta.append("validar en ARCA")
    if not (r["leido_automatico"] or r["verificado_visual"]):
        falta.append("verificar el PDF" if r["tiene_pdf"] else "cargar el PDF")
    if not r["id_rubro_pasivo"] or not r["renglones"]:
        falta.append("imputar")
    return ", ".join(falta)


def _pesos(v) -> str:
    return "$ " + f"{float(v or 0):,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")


def _renglones_del_form(f) -> tuple[list[tuple[int, Decimal]], str | None]:
    """Los conceptos del diálogo: concepto[] + importe[] (el importe en el
    formato de la base, lo escribe el JS desde el campo con separador de miles)."""
    out = []
    for c, i in zip(f.getlist("concepto"), f.getlist("importe")):
        if not (c or "").strip():
            continue
        try:
            out.append((int(c), Decimal((i or "0").strip()).quantize(Decimal("0.01"))))
        except (ValueError, InvalidOperation):
            return [], "Hay un importe que no es un número."
    return out, None


# =============================================================================
# Pantalla
# =============================================================================

def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede_auditar():
        flash("!No tenés permiso para la auditoría de comprobantes.")
        return redirect(url_for("menu"))
    return None


def _volver():
    v = request.form.get("volver") or ""
    return redirect(v if v.startswith("/") and not v.startswith("//") else url_for("auditoria_comp.bandeja"))


@auditoria_comp_bp.route("")
def bandeja():
    g = _guardia()
    if g:
        return g
    id_prov = request.args.get("id_proveedor", type=int)
    with get_connection() as conn:
        with conn.cursor() as cur:
            filas = pendientes(cur, id_prov)
            proveedor = None
            if id_prov:
                cur.execute("SELECT id, razon_social, cuit FROM c_proveedores WHERE id = %s", (id_prov,))
                proveedor = cur.fetchone()
    return render_template("comprobantes/auditoria.html", filas=filas, proveedor=proveedor,
                           es_admin=tiene_rol(ROL_ADMIN),
                           total=sum(float(r["importe_liquidado"] or 0) for r in filas),
                           listos=sum(1 for r in filas if not r["falta"]),
                           puede_mesa=puede(url_for("mesa.bandeja")))


@auditoria_comp_bp.route("/imputacion/<int:id_proveedor>")
def imputacion(id_proveedor):
    """Rubros y conceptos activos del proveedor, para el diálogo (JSON)."""
    if not validasesion() or not puede_auditar():
        return jsonify({"error": "Sin permiso"}), 403
    with get_connection() as conn:
        with conn.cursor() as cur:
            return jsonify(cd.opciones_de_imputacion(cur, id_proveedor))


@auditoria_comp_bp.route("/aprobar", methods=["POST"])
def aprobar_post():
    """Aprueba las elegidas (una o varias), cada una en su transacción: una que
    no pasa los controles no frena a las demás."""
    g = _guardia()
    if g:
        return g
    ids = [int(x) for x in request.form.getlist("id") if x.isdigit()]
    forzar = request.form.get("forzar") == "1"
    if forzar and not tiene_rol(ROL_ADMIN):
        flash("!Aprobar sin la verificación completa es solo del Administrador.")
        return _volver()
    if not ids:
        flash("!Elegí al menos un comprobante.")
        return _volver()
    ok, errores = 0, []
    with get_connection() as conn:
        with conn.cursor() as cur:
            for id_liq in ids:
                conn.begin()
                try:
                    err = aprobar(cur, id_liq, _usuario_id(), forzar=forzar)
                except pymysql.MySQLError as e:
                    log.exception("Aprobando la liquidación %s", id_liq)
                    err = f"No se pudo aprobar la liquidación {id_liq}: {e}"
                if err:
                    conn.rollback()
                    errores.append(err)
                else:
                    conn.commit()
                    ok += 1
    if ok:
        flash(f"{ok} comprobante{'s' if ok != 1 else ''} aprobado{'s' if ok != 1 else ''}: "
              "ya es deuda y figura en la cuenta corriente del proveedor.")
    for e in errores[:15]:
        flash("!" + e)
    if len(errores) > 15:
        flash(f"!Y {len(errores) - 15} más sin aprobar.")
    return _volver()


@auditoria_comp_bp.route("/<int:id_liq>/imputacion", methods=["POST"])
def imputacion_post(id_liq):
    """Guarda la imputación del diálogo; con `aprobar=1`, además aprueba."""
    g = _guardia()
    if g:
        return g
    renglones, err = _renglones_del_form(request.form)
    id_rubro = request.form.get("id_rubro", type=int)
    with get_connection() as conn:
        with conn.cursor() as cur:
            conn.begin()
            try:
                if not err and request.form.get("aprobar") == "1":
                    forzar = request.form.get("forzar") == "1" and tiene_rol(ROL_ADMIN)
                    err = aprobar(cur, id_liq, _usuario_id(), forzar=forzar,
                                  id_rubro=id_rubro, renglones=renglones)
                    ok = "Imputación guardada y comprobante aprobado: ya figura en la cuenta corriente."
                elif not err:
                    err = imputar(cur, id_liq, id_rubro, renglones, _usuario_id())
                    ok = "Imputación guardada. El comprobante sigue pendiente de aprobación."
            except pymysql.MySQLError as e:
                log.exception("Imputando la liquidación %s", id_liq)
                err = f"No se pudo guardar: {e}"
            if err:
                conn.rollback()
                flash("!" + err)
            else:
                conn.commit()
                flash(ok)
    return _volver()


@auditoria_comp_bp.route("/<int:id_liq>/rechazar", methods=["POST"])
def rechazar_post(id_liq):
    g = _guardia()
    if g:
        return g
    with get_connection() as conn:
        with conn.cursor() as cur:
            conn.begin()
            err = rechazar(cur, id_liq, request.form.get("motivo"), _usuario_id())
            if err:
                conn.rollback()
                flash("!" + err)
            else:
                conn.commit()
                flash("Liquidación rechazada: el expediente vuelve a la mesa de entradas como «Rechazado».")
    return _volver()


@auditoria_comp_bp.route("/verificar/<int:id_comprobante>", methods=["POST"])
def verificar_post(id_comprobante):
    g = _guardia()
    if g:
        return g
    with get_connection() as conn:
        with conn.cursor() as cur:
            err = verificar_pdf(cur, id_comprobante, _usuario_id())
        if err:
            flash("!" + err)
        else:
            conn.commit()
            flash("PDF verificado: queda registrado a tu nombre.")
    return _volver()
