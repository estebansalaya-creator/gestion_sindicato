"""
contabilidad_ajustes.py — Contabilidad › Asientos Automáticos (110), Índices
de Inflación (111) y RECPAM (112).

    /contabilidad/automaticos         las plantillas; ?edit=ID / ?nuevo=1 el editor; ?generar=ID el formulario
                                      para generar; POST accion=guardar|borrar|generar
    /contabilidad/indices             ?indice=ID, ?ejercicio=ID (por defecto el de trabajo); POST
                                      accion=guardar_indice|borrar_indice|guardar_valor|borrar_valor|importar|indec
    /contabilidad/indices/modelo      el .csv de ejemplo para importar valores
    /contabilidad/recpam              ?ejercicio, ?indice, ?cuenta_recpam, ?contrapartida: el cálculo por período;
                                      POST generar (los períodos marcados)

Portado de gestion_adm/contable.py (asientos_automaticos, indices_inflacion,
importar_indices, importar_ipc_indec, ejemplo_indices, recpam). Las reglas:
asientos_automaticos.py y ajuste_inflacion.py. Lo que se genera (una
plantilla, el RECPAM) queda en BORRADOR: se revisa y se confirma en el Diario.
Generar pide además la opción «Asientos» (93), la de cargar.
"""

from __future__ import annotations

import datetime

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for

import ajuste_inflacion as AI
import asientos as A
import asientos_automaticos as AA
import balances as B
import tesoreria
from db import get_connection, puede, usuario_actual, validasesion

cont_aju_bp = Blueprint("cont_aju", __name__, url_prefix="/contabilidad")

URL_AUTO = "/contabilidad/automaticos"
URL_IND = "/contabilidad/indices"
URL_RECPAM = "/contabilidad/recpam"
URL_CARGA = "/contabilidad/asientos"
CODIGO_RECPAM = "5-9-0-00-010"
CODIGO_CONTRA = "3-1-2-00-010"


def _guardia(url):
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(url):
        flash("!No tenés permiso para esa pantalla.")
        return redirect(url_for("menu"))
    return None


def _usuario() -> str:
    u = usuario_actual() or {}
    return (u.get("email") or u.get("nombre") or "")[:80]


def _id(v):
    v = str(v or "").strip()
    return int(v) if v.isdigit() else None


def _transaccion(fn):
    """Corre fn(cur) en una transacción; un ErrorContable vuelve como mensaje."""
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            r = fn(cur)
        conn.commit()
        return r, None
    except A.ErrorContable as e:
        conn.rollback()
        return None, str(e)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# =============================================================================
# Asientos automáticos (110)
# =============================================================================

def _lineas_form(form) -> list[dict]:
    claves = ("id_cuenta", "tipo_importe", "lado", "importe_fijo", "porcentaje", "id_cuenta_base", "descripcion")
    listas = [form.getlist(f"l_{k}") for k in claves]
    return [dict(zip(claves, fila)) for fila in zip(*listas)]


@cont_aju_bp.route("/automaticos", methods=["GET", "POST"])
def automaticos():
    salida = _guardia(URL_AUTO)
    if salida:
        return salida
    if request.method == "POST":
        return _post_automaticos()
    id_edit, id_gen = _id(request.args.get("edit")), _id(request.args.get("generar"))
    with get_connection() as conn:
        with conn.cursor() as cur:
            plantillas = AA.listar(cur)
            cuentas = tesoreria.cuentas_imputables(cur)
            editar = AA.leer(cur, id_edit) if id_edit else None
            generar = AA.leer(cur, id_gen) if id_gen else None
            ej = A.ejercicio_activo(cur)
            periodos = [p for p in A.periodos(cur, ej["id_ejercicio"] if ej else None) if p["estado"] == "abierto"]
    nuevo = request.args.get("nuevo") == "1"
    if (id_edit and not editar) or (id_gen and not generar):
        flash("!No existe esa plantilla.")
        return redirect(url_for("cont_aju.automaticos"))
    lineas = (editar or {}).get("lineas") or []
    if editar or nuevo:
        lineas = list(lineas) + [{}] * max(0, 2 - len(lineas))
    hoy = datetime.date.today()
    per_sug = next((p for p in periodos if p["fecha_inicio"] <= hoy <= p["fecha_fin"]),
                   periodos[-1] if periodos else None)
    return render_template("contabilidad/automaticos.html", plantillas=plantillas, cuentas=cuentas, editar=editar,
                           nuevo=nuevo, lineas=lineas, generar=generar, periodos=periodos, per_sug=per_sug,
                           tipos=A.TIPOS_TXT, frecuencias=AA.FRECUENCIAS, tipos_importe=AA.TIPOS_IMPORTE,
                           lados=AA.LADOS, puede_carga=puede(URL_CARGA))


def _post_automaticos():
    accion = request.form.get("accion", "")
    id_auto = _id(request.form.get("id"))
    if accion == "guardar":
        cab = {k: request.form.get(k) for k in ("nombre", "descripcion", "tipo_asiento", "frecuencia", "activo",
                                                 "orden")}
        r, err = _transaccion(lambda cur: AA.guardar(cur, cab, _lineas_form(request.form), id_auto))
        if err:
            flash(f"!{err}")
            return redirect(url_for("cont_aju.automaticos", edit=id_auto) if id_auto
                            else url_for("cont_aju.automaticos", nuevo=1))
        flash("Plantilla guardada.")
        return redirect(url_for("cont_aju.automaticos"))
    if accion == "borrar" and id_auto:
        _, err = _transaccion(lambda cur: AA.borrar(cur, id_auto))
        flash(f"!{err}" if err else "Plantilla eliminada.")
        return redirect(url_for("cont_aju.automaticos"))
    if accion == "generar" and id_auto:
        if not puede(URL_CARGA):
            flash("!Generar el asiento pide la opción «Asientos» (la de cargar).")
            return redirect(url_for("cont_aju.automaticos"))
        manuales = {k[7:]: v for k, v in request.form.items() if k.startswith("manual_")}
        r, err = _transaccion(lambda cur: AA.generar(cur, id_auto, _id(request.form.get("id_periodo")), manuales,
                                                     _usuario()))
        if err:
            flash(f"!{err}")
            return redirect(url_for("cont_aju.automaticos", generar=id_auto))
        flash(f"Asiento N° {r['numero']} generado en borrador ({r['periodo']}): revisalo y confirmalo."
              + (" " + " ".join(r["avisos"]) if r["avisos"] else ""))
        return redirect(url_for("cont_diario.asiento", id_asiento=r["id_asiento"]))
    flash("!Acción desconocida.")
    return redirect(url_for("cont_aju.automaticos"))


# =============================================================================
# Índices de inflación (111)
# =============================================================================

@cont_aju_bp.route("/indices", methods=["GET", "POST"])
def indices():
    salida = _guardia(URL_IND)
    if salida:
        return salida
    if request.method == "POST":
        return _post_indices()
    with get_connection() as conn:
        with conn.cursor() as cur:
            lista = AI.indices(cur)
            sel = next((i for i in lista if i["id_indice"] == _id(request.args.get("indice"))),
                       lista[0] if lista else None)
            ej = B.ejercicio(cur, _id(request.args.get("ejercicio")))
            vals = AI.valores(cur, sel["id_indice"], ej["id_ejercicio"] if ej else None) if sel else []
            ejs = A.ejercicios(cur)
    return render_template("contabilidad/indices.html", indices=lista, sel=sel, ej=ej, ejercicios=ejs, valores=vals,
                           editar=next((i for i in lista if i["id_indice"] == _id(request.args.get("edit"))), None),
                           nuevo=request.args.get("nuevo") == "1" or not lista, serie=AI.SERIE_INDEC)


def _post_indices():
    accion = request.form.get("accion", "")
    id_ind = _id(request.form.get("id_indice"))
    id_ej = _id(request.form.get("ejercicio"))
    volver = url_for("cont_aju.indices", indice=id_ind, ejercicio=id_ej)
    msg = None
    if accion == "guardar_indice":
        r, err = _transaccion(lambda cur: AI.guardar_indice(cur, id_ind, request.form.get("nombre"),
                                                            request.form.get("descripcion"),
                                                            request.form.get("activo")))
        msg = "Índice guardado."
        volver = url_for("cont_aju.indices", indice=r or id_ind, ejercicio=id_ej)
    elif accion == "borrar_indice" and id_ind:
        _, err = _transaccion(lambda cur: AI.borrar_indice(cur, id_ind))
        msg, volver = "Índice eliminado con sus valores.", url_for("cont_aju.indices", ejercicio=id_ej)
    elif accion == "guardar_valor" and id_ind:
        def _g(cur):
            AI.guardar_valor(cur, id_ind, _id(request.form.get("id_periodo")), request.form.get("valor"))
            AI.recalcular_variaciones(cur, id_ind)
        _, err = _transaccion(_g)
        msg = "Valor guardado."
    elif accion == "borrar_valor" and id_ind:
        def _b(cur):
            AI.borrar_valor(cur, _id(request.form.get("id_indice_periodo")))
            AI.recalcular_variaciones(cur, id_ind)
        _, err = _transaccion(_b)
        msg = "Valor eliminado."
    elif accion == "importar" and id_ind:
        arch = request.files.get("archivo")
        if not arch or not arch.filename:
            flash("!Elegí el archivo.")
            return redirect(volver)
        contenido = arch.read()
        r, err = _transaccion(lambda cur: AI.importar_filas(cur, id_ind, AI.leer_archivo(arch.filename, contenido)))
        if r:
            msg = (("!" if r["errores"] else "") + f"{r['importados']} valor(es) importado(s)."
                   + (f" {len(r['errores'])} con problemas: " + " · ".join(r["errores"][:5]) if r["errores"] else ""))
    elif accion == "indec" and id_ind:
        def _i(cur):
            ej = B.ejercicio(cur, id_ej)
            if not ej:
                raise A.ErrorContable("Elegí el ejercicio.")
            pers = B.periodos(cur, ej["id_ejercicio"])
            if not pers:
                raise A.ErrorContable("El ejercicio no tiene períodos.")
            datos = AI.consultar_indec(pers[0]["fecha_inicio"], pers[-1]["fecha_inicio"])
            return AI.importar_indec(cur, id_ind, pers, datos)
        r, err = _transaccion(_i)
        if r:
            msg = (f"{r['importados']} valor(es) del IPC (INDEC)."
                   + (f" Sin dato todavía: {', '.join(r['sin_dato'][:6])}" + (" …" if len(r["sin_dato"]) > 6 else "")
                      + "." if r["sin_dato"] else ""))
    else:
        err = "Acción desconocida."
    flash(f"!{err}" if err else msg)
    return redirect(volver)


@cont_aju_bp.route("/indices/modelo")
def modelo_indices():
    salida = _guardia(URL_IND)
    if salida:
        return salida
    lineas = ["fecha_inicio;valor_indice"] + [f"{f};{v}" for f, v in AI.MODELO]
    return Response(("\r\n".join(lineas) + "\r\n").encode("utf-8-sig"), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=indices_modelo.csv"})


# =============================================================================
# RECPAM (112)
# =============================================================================

def _cuenta_por_codigo(cuentas, codigo):
    return next((c["id"] for c in cuentas if c["codigo"] == codigo), None)


@cont_aju_bp.route("/recpam", methods=["GET", "POST"])
def recpam():
    salida = _guardia(URL_RECPAM)
    if salida:
        return salida
    if request.method == "POST":
        return _post_recpam()
    with get_connection() as conn:
        with conn.cursor() as cur:
            ej = B.ejercicio(cur, _id(request.args.get("ejercicio")))
            inds = AI.indices(cur, solo_activos=True)
            ind = next((i for i in inds if i["id_indice"] == _id(request.args.get("indice"))),
                       inds[0] if inds else None)
            cuentas = tesoreria.cuentas_imputables(cur)
            calc = AI.recpam(cur, ej, ind["id_indice"]) if ej and ind else None
            ejs = A.ejercicios(cur)
            cur.execute("SELECT COUNT(*) AS n FROM c_plan_de_cuentas WHERE es_monetario = 1 AND permite_movimiento = 1")
            monetarias = cur.fetchone()["n"]
    cta_recpam = _id(request.args.get("cuenta_recpam")) or _cuenta_por_codigo(cuentas, CODIGO_RECPAM)
    cta_contra = _id(request.args.get("contrapartida")) or _cuenta_por_codigo(cuentas, CODIGO_CONTRA)
    return render_template("contabilidad/recpam.html", ej=ej, ejercicios=ejs, indices=inds, ind=ind, calc=calc,
                           cuentas=cuentas, cta_recpam=cta_recpam, cta_contra=cta_contra, monetarias=monetarias,
                           puede_carga=puede(URL_CARGA), puede_ind=puede(URL_IND))


def _post_recpam():
    id_ej, id_ind = _id(request.form.get("ejercicio")), _id(request.form.get("indice"))
    cta_r, cta_c = _id(request.form.get("cuenta_recpam")), _id(request.form.get("contrapartida"))
    volver = url_for("cont_aju.recpam", ejercicio=id_ej, indice=id_ind, cuenta_recpam=cta_r, contrapartida=cta_c)
    if not puede(URL_CARGA):
        flash("!Generar los asientos pide la opción «Asientos» (la de cargar).")
        return redirect(volver)
    pers = [x for x in (_id(v) for v in request.form.getlist("periodos")) if x]
    if not pers:
        flash("!Marcá al menos un período.")
        return redirect(volver)

    def _g(cur):
        ej = B.ejercicio(cur, id_ej)
        if not ej:
            raise A.ErrorContable("Elegí el ejercicio.")
        return AI.generar(cur, ej, id_ind, pers, cta_r, cta_c, _usuario())
    r, err = _transaccion(_g)
    if err:
        flash(f"!{err}")
        return redirect(volver)
    n = len(r["grabados"])
    msg = f"{n} asiento(s) de RECPAM en borrador: revisalos y confirmalos en el Diario."
    if r["errores"]:
        msg = "!" + msg + " " + " · ".join(r["errores"][:6])
    flash(msg)
    if n:
        return redirect(url_for("cont_diario.diario", ejercicio=id_ej, estado="borrador", tipo="ajuste"))
    return redirect(volver)
