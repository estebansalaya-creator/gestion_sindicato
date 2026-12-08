"""
contabilidad_anulaciones.py — Contabilidad › Anulaciones (menú 99).

    /contabilidad/anulaciones          los asientos confirmados (?ejercicio, ?periodo, ?desde, ?hasta, ?q), con
                                       el motivo por el que alguno no se puede anular
    /contabilidad/anulaciones/anular   POST id, motivo (obligatorio), volver

Portado de gestion_adm/contable.py (anulaciones_contables, anular_asiento) y
de las reglas de gestion_adm/anulaciones.py para 'asiento'; las reglas están
en asientos.py (impedimentos, anular): se anula un asiento CONFIRMADO cuyo
período está abierto, diciendo por qué. Los renglones no se borran: el
anulado deja de sumar en el Mayor y los balances y se sigue viendo en el
Diario (tachado), con el motivo. Un borrador no se anula: se elimina.

«Anular» también está en la ficha del asiento (cont_diario.asiento) para
quien tiene esta opción de menú.
"""

from __future__ import annotations

import datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for

import asientos as A
from db import get_connection, puede, usuario_actual, validasesion

cont_anul_bp = Blueprint("cont_anul", __name__, url_prefix="/contabilidad")

URL = "/contabilidad/anulaciones"
TOPE = 500


def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(URL):
        flash("!No tenés permiso para esa pantalla.")
        return redirect(url_for("menu"))
    return None


def _fecha(v):
    try:
        return datetime.date.fromisoformat((v or "").strip()).isoformat() if v else ""
    except ValueError:
        return ""


def _volver_seguro(v) -> str:
    v = (v or "").strip()
    if v.startswith("/") and not v.startswith("//") and "\\" not in v:
        return v
    return url_for("cont_anul.anulaciones")


@cont_anul_bp.route("/anulaciones")
def anulaciones():
    salida = _guardia()
    if salida:
        return salida
    f = {k: (request.args.get(k) or "").strip() for k in ("ejercicio", "periodo", "q")}
    f["desde"], f["hasta"] = _fecha(request.args.get("desde")), _fecha(request.args.get("hasta"))
    with get_connection() as conn:
        with conn.cursor() as cur:
            if not f["ejercicio"]:
                act = A.ejercicio_activo(cur)
                f["ejercicio"] = str(act["id_ejercicio"]) if act else ""
            elif f["ejercicio"] == "todos":
                f["ejercicio"] = ""
            f["ejercicio"] = f["ejercicio"] if f["ejercicio"].isdigit() else ""
            f["periodo"] = f["periodo"] if f["periodo"].isdigit() else ""
            w, p = ["a.estado = 'confirmado'"], []
            if f["ejercicio"]:
                w.append("pe.id_ejercicio = %s"); p.append(f["ejercicio"])
            if f["periodo"]:
                w.append("a.id_periodo = %s"); p.append(f["periodo"])
            if f["desde"]:
                w.append("a.fecha >= %s"); p.append(f["desde"])
            if f["hasta"]:
                w.append("a.fecha <= %s"); p.append(f["hasta"])
            if f["q"]:
                w.append("(a.descripcion LIKE %s OR CAST(a.numero AS CHAR) = %s OR a.referencia LIKE %s)")
                p += [f"%{f['q']}%", f["q"], f"%{f['q']}%"]
            cur.execute(f"""SELECT a.id_asiento, a.numero, a.fecha, a.descripcion, a.tipo, a.referencia, a.estado,
                                   a.usuario, pe.nombre AS periodo, pe.estado AS estado_periodo,
                                   COALESCE((SELECT SUM(d.debe) FROM c_asiento_detalle d
                                              WHERE d.id_asiento = a.id_asiento), 0) AS total
                              FROM c_asientos a JOIN c_periodos pe ON pe.id_periodo = a.id_periodo
                             WHERE {' AND '.join(w)}
                             ORDER BY a.fecha DESC, a.numero DESC
                             LIMIT %s""", p + [TOPE + 1])
            filas = cur.fetchall()
            ejs = A.ejercicios(cur)
            pers = A.periodos(cur, f["ejercicio"] or None)
            cur.execute("""SELECT a.id_asiento, a.numero, a.fecha, a.descripcion, a.motivo_anulacion,
                                  a.fecha_anulacion, pe.nombre AS periodo
                             FROM c_asientos a JOIN c_periodos pe ON pe.id_periodo = a.id_periodo
                            WHERE a.estado = 'anulado' """ + ("AND pe.id_ejercicio = %s " if f["ejercicio"] else "")
                        + "ORDER BY COALESCE(a.fecha_anulacion, a.updated_at) DESC LIMIT 50",
                        [f["ejercicio"]] if f["ejercicio"] else [])
            anulados = cur.fetchall()
    excedido = len(filas) > TOPE
    filas = filas[:TOPE]
    for a in filas:
        a["impedimentos"] = A.impedimentos(a)
    return render_template("contabilidad/anulaciones.html", filas=filas, excedido=excedido, tope=TOPE, f=f,
                           ejercicios=ejs, periodos=pers, anulados=anulados, tipos=A.TIPOS_TXT,
                           anulables=sum(1 for a in filas if not a["impedimentos"]))


@cont_anul_bp.route("/anulaciones/anular", methods=["POST"])
def anular():
    salida = _guardia()
    if salida:
        return salida
    volver = _volver_seguro(request.form.get("volver"))
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            a = A.anular(cur, request.form.get("id", type=int), request.form.get("motivo"),
                         (usuario_actual() or {}).get("id"))
        conn.commit()
        flash(f"Asiento N° {a['numero']} anulado: deja de sumar en el Mayor y en los balances.")
    except A.ErrorContable as e:
        conn.rollback()
        flash(f"!{e}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return redirect(volver)
