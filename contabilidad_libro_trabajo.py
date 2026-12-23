"""
contabilidad_libro_trabajo.py — Contabilidad › Libro de trabajo (menú 113).

    /contabilidad/libro_trabajo            ?desde, ?hasta (sin ellos no calcula), ?solo=descuadrados
    /contabilidad/libro_trabajo/exportar   ?desde&hasta: el Excel del sistema contable externo

Los asientos que generarían los pagos y el débito de los cheques propios. No
graba nada; las reglas están en libro_trabajo.py. Pedido del 23/12/2026.
"""

from __future__ import annotations

import datetime

from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for

import exportar_contable_externo as EXT
import libro_trabajo as LT
from db import get_connection, puede, validasesion

cont_lt_bp = Blueprint("cont_lt", __name__, url_prefix="/contabilidad")

URL = "/contabilidad/libro_trabajo"


def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(URL):
        flash("!No tenés permiso para esa pantalla.")
        return redirect(url_for("menu"))
    return None


def _rango() -> tuple[datetime.date | None, datetime.date | None]:
    def leer(k):
        try:
            return datetime.date.fromisoformat((request.args.get(k) or "").strip())
        except ValueError:
            return None
    return leer("desde"), leer("hasta")


def _derivar(desde, hasta) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            return LT.derivar(cur, desde, hasta)


@cont_lt_bp.route("/libro_trabajo")
def ver():
    salida = _guardia()
    if salida:
        return salida
    desde, hasta = _rango()
    if desde and hasta and desde > hasta:
        flash("!La fecha «desde» es posterior a «hasta».")
        hasta = None
    lt = _derivar(desde, hasta) if desde and hasta else None
    malos = [a for a in lt["asientos"] if not a.cuadra] if lt else []
    solo = request.args.get("solo") == "descuadrados"
    return render_template("contabilidad/libro_trabajo.html", desde=desde, hasta=hasta, lt=lt, solo=solo,
                           descuadrados=len(malos), listados=malos if solo else (lt["asientos"] if lt else []),
                           puede_orden=puede("/pagos/ordenes"))


@cont_lt_bp.route("/libro_trabajo/exportar")
def exportar_externo():
    """El archivo del sistema externo. Con un asiento que no cuadra, o una
    cuenta sin código, no sale: del otro lado no hay cómo arreglarlo."""
    salida = _guardia()
    if salida:
        return salida
    desde, hasta = _rango()
    if not desde or not hasta:
        flash("!Elegí el rango de fechas (desde y hasta) antes de exportar.")
        return redirect(url_for("cont_lt.ver"))
    lt = _derivar(desde, hasta)
    volver = redirect(url_for("cont_lt.ver", desde=desde.isoformat(), hasta=hasta.isoformat()))
    if not lt["asientos"]:
        flash("!No hay asientos para exportar en ese rango.")
        return volver
    malos = sum(1 for a in lt["asientos"] if not a.cuadra)
    if malos:
        flash(f"!Hay {malos} asiento(s) que no cuadran: corregilos antes de exportar.")
        return volver
    filas = LT.filas_externo(lt["asientos"])
    sin_codigo = sorted({f["cuenta_codigo"] for f in filas if EXT.cuenta_a_entero(f["cuenta_codigo"]) is None})
    if sin_codigo:
        flash(f"!Hay cuentas sin código numérico: {', '.join(sin_codigo)}. Corregilas en el plan de cuentas.")
        return volver
    return send_file(EXT.construir_libro(filas), as_attachment=True,
                     download_name=f"libro_trabajo_{desde.isoformat()}_{hasta.isoformat()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
