"""
contabilidad_informes.py — Contabilidad › Libro Mayor (95), Balance de Sumas y
Saldos (96), Estado de Resultados (97) y Balance General (98).

    /contabilidad/mayor              ?ejercicio, ?per_desde, ?per_hasta (por defecto el período de hoy),
                                     ?cuenta (una) o ?cod_desde / ?cod_hasta (un rango de códigos)
    /contabilidad/sumas_saldos       ?ejercicio, ?per_desde, ?per_hasta (por defecto del primer período al
                                     de hoy), ?clase
    /contabilidad/estado_resultados  ?ejercicio, ?per_desde, ?per_hasta
    /contabilidad/balance_general    ?ejercicio, ?per_hasta (la fecha de corte: el fin de ese período)

Cada una con ?formato=xlsx|pdf exporta lo que muestra. Portado de
gestion_adm/contable.py (mayor, balance_sumas_saldos, estado_resultados,
balance_general y sus exportaciones); las cuentas están en balances.py, que
explica de dónde salen los saldos anteriores (en gestion_adm el Mayor y el
Balance General no daban con lo importado de AEDA, que no tiene asientos de
apertura). Solo cuentan los asientos confirmados.

Diferencias con gestion_adm:
- El Balance General no cierra el ejercicio: eso está en Ejercicios («Cerrar
  el ejercicio» guarda el resultado y la foto del balance en c_balance_general,
  lo que acá hacía «Emitir cierre»). Acá se consulta, a cualquier fecha de corte.
- Sumas y Saldos trae el saldo anterior al rango, así el saldo final es el de
  la cuenta y no solo el de los movimientos del rango.
- El permiso es la opción de menú de cada informe.
"""

from __future__ import annotations

import datetime
import io
from decimal import Decimal

from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for

import asientos as A
import balances as B
import exportar
import institucion
from db import get_connection, puede, validasesion

cont_inf_bp = Blueprint("cont_inf", __name__, url_prefix="/contabilidad")

URL_MAYOR = "/contabilidad/mayor"
URL_SYS = "/contabilidad/sumas_saldos"
URL_ER = "/contabilidad/estado_resultados"
URL_BG = "/contabilidad/balance_general"
URL_DIARIO = "/contabilidad/diario"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _guardia(url):
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(url):
        flash("!No tenés permiso para esa pantalla.")
        return redirect(url_for("menu"))
    return None


def _num(v) -> str:
    """1234.5 → «1.234,50» (lo que exportar.xlsx lee como número)."""
    entero, _, dec = f"{float(v or 0):,.2f}".partition(".")
    return f"{entero.replace(',', '.')},{dec}"


def saldo_txt(v) -> str:
    """El saldo de debe − haber como lo lee un contador: «1.234,50 D» o «A»."""
    v = Decimal(str(v or 0))
    if not v:
        return "0,00"
    return f"{_num(abs(v))} {'D' if v > 0 else 'A'}"


def _arg_id(nombre):
    v = (request.args.get(nombre) or "").strip()
    return int(v) if v.isdigit() else None


def _contexto(cur, por_defecto="ejercicio") -> dict:
    """Ejercicio, sus períodos y el rango elegido (con lo de por defecto)."""
    ej = B.ejercicio(cur, _arg_id("ejercicio"))
    pers = B.periodos(cur, ej["id_ejercicio"]) if ej else []
    r = B.rango(pers, request.args.get("per_desde"), request.args.get("per_hasta"), datetime.date.today(),
                por_defecto)
    return {"ej": ej, "periodos": pers, **r, "ejercicios": A.ejercicios(cur)}


def _titulo(c: dict, solo_hasta=False) -> str:
    if not c["ej"]:
        return ""
    if solo_hasta:
        return f"{c['ej']['nombre']} · al {c['hasta']:%d/%m/%Y}" if c["hasta"] else c["ej"]["nombre"]
    if c["desde"] and c["hasta"]:
        return f"{c['ej']['nombre']} · del {c['desde']:%d/%m/%Y} al {c['hasta']:%d/%m/%Y}"
    return c["ej"]["nombre"]


def _args(c: dict, **extra) -> dict:
    """Los filtros para los enlaces de exportar."""
    d = {"ejercicio": c["ej"]["id_ejercicio"] if c["ej"] else None,
         "per_desde": c["per_desde"]["id_periodo"] if c.get("per_desde") else None,
         "per_hasta": c["per_hasta"]["id_periodo"] if c.get("per_hasta") else None, **extra}
    return {k: v for k, v in d.items() if v not in (None, "")}


def _enc(titulo: str, sub: str) -> list[str]:
    inst = institucion.obtener()
    return [f"{titulo.upper()} — {inst.get('nombre') or ''}", f"CUIT {inst.get('cuit') or '—'} · {sub}", ""]


def _xlsx(nombre_hoja, cols, datos, enc, archivo):
    contenido = exportar.xlsx(nombre_hoja, [{"titulo": t, "tipo": ty} for t, ty in cols], datos, encabezado=enc)
    return send_file(io.BytesIO(contenido), as_attachment=True, download_name=archivo, mimetype=XLSX)


def _pdf(doc, titulo, archivo):
    buf = doc.pdf(titulo)
    buf.seek(0)
    return send_file(buf, mimetype="application/pdf", as_attachment=False, download_name=archivo)


def _sufijo(c: dict) -> str:
    return "_".join(x.isoformat() for x in (c.get("desde"), c.get("hasta")) if x)


# =============================================================================
# Libro Mayor (95)
# =============================================================================

@cont_inf_bp.route("/mayor")
def mayor():
    salida = _guardia(URL_MAYOR)
    if salida:
        return salida
    cuenta = _arg_id("cuenta")
    cod_desde = (request.args.get("cod_desde") or "").strip()
    cod_hasta = (request.args.get("cod_hasta") or "").strip()
    with get_connection() as conn:
        with conn.cursor() as cur:
            c = _contexto(cur, "periodo")
            m = (B.mayor(cur, c["ej"], c["desde"], c["hasta"], cuenta, cod_desde or None, cod_hasta or None)
                 if c["ej"] and c["desde"] else {"cuentas": [], "debe": 0, "haber": 0, "renglones": 0,
                                                  "excedido": False})
            cur.execute("""SELECT id_cuenta AS id, codigo, nombre, CONCAT(codigo, '  ', nombre) AS texto
                             FROM c_plan_de_cuentas WHERE permite_movimiento = 1 ORDER BY codigo""")
            cuentas = cur.fetchall()
    fmt = (request.args.get("formato") or "").lower()
    titulo = _titulo(c)
    if cuenta:
        sel = next((x for x in cuentas if x["id"] == cuenta), None)
        titulo += f" · {sel['codigo']} {sel['nombre']}" if sel else ""
    elif cod_desde or cod_hasta:
        titulo += f" · cuentas {cod_desde or '…'} a {cod_hasta or '…'}"
    if fmt in ("xlsx", "pdf"):
        return _exportar_mayor(m, c, titulo, fmt)
    return render_template("contabilidad/mayor.html", c=c, m=m, titulo=titulo, cuentas=cuentas, cuenta=cuenta,
                           cod_desde=cod_desde, cod_hasta=cod_hasta, saldo_txt=saldo_txt, tipos=A.TIPOS_TXT,
                           args=_args(c, cuenta=cuenta, cod_desde=cod_desde, cod_hasta=cod_hasta),
                           puede_diario=puede(URL_DIARIO))


def _exportar_mayor(m, c, titulo, fmt):
    archivo = f"libro_mayor_{_sufijo(c)}.{fmt}"
    if fmt == "xlsx":
        datos = []
        for cta in m["cuentas"]:
            datos.append([cta["codigo"], cta["nombre"], "", "", "Saldo anterior", "", "", "", _num(cta["anterior"])])
            for x in cta["movimientos"]:
                datos.append([cta["codigo"], cta["nombre"], x["fecha"].strftime("%d/%m/%Y"), x["numero"],
                              x["descripcion"], x["detalle"] or "", _num(x["debe"]) if x["debe"] else "",
                              _num(x["haber"]) if x["haber"] else "", _num(x["saldo"])])
        cols = (("Cuenta", "t"), ("Nombre de la cuenta", "t"), ("Fecha", ""), ("N° asiento", "n"),
                ("Descripción", "t"), ("Detalle", "t"), ("Debe", "n"), ("Haber", "n"),
                ("Saldo (debe − haber)", "n"))
        return _xlsx("Libro Mayor", cols, datos, _enc("Libro Mayor", titulo), archivo)
    import pagos_pdf as P
    doc = P._Doc("Libro Mayor", titulo)
    if not m["cuentas"]:
        doc.story.append(doc.P("No hay movimientos ni saldos para ese filtro."))
    for cta in m["cuentas"]:
        filas = [["", "", "<i>Saldo anterior</i>", "", "", saldo_txt(cta["anterior"])]]
        for x in cta["movimientos"]:
            desc = P._txt(x["descripcion"]) + (f" <font color='#6b7a99'>· {P._txt(x['detalle'])}</font>"
                                                if x["detalle"] else "")
            filas.append([x["fecha"].strftime("%d/%m/%Y"), str(x["numero"]), desc,
                          _num(x["debe"]) if x["debe"] else "", _num(x["haber"]) if x["haber"] else "",
                          saldo_txt(x["saldo"])])
        filas.append(["", "", "<b>Totales y saldo</b>", f"<b>{_num(cta['debe'])}</b>", f"<b>{_num(cta['haber'])}</b>",
                      f"<b>{saldo_txt(cta['saldo'])}</b>"])
        doc.tabla(f"{P._txt(cta['codigo'])}  {P._txt(cta['nombre'])}", ["Fecha", "N°", "Descripción", "Debe",
                                                                        "Haber", "Saldo"],
                  filas, [1.9, 1.1, 7.2, 2.2, 2.2, 2.4], derecha=(1, 3, 4, 5))
    return _pdf(doc, "Libro Mayor", archivo)


# =============================================================================
# Balance de Sumas y Saldos (96)
# =============================================================================

@cont_inf_bp.route("/sumas_saldos")
def sumas_saldos():
    salida = _guardia(URL_SYS)
    if salida:
        return salida
    clase = _arg_id("clase")
    with get_connection() as conn:
        with conn.cursor() as cur:
            c = _contexto(cur)
            b = (B.sumas_y_saldos(cur, c["ej"], c["desde"], c["hasta"], clase) if c["ej"] and c["desde"]
                 else None)
            cur.execute("SELECT codigo, clasificacion FROM c_clasificacion_plan_cuentas ORDER BY codigo")
            clases = cur.fetchall()
    titulo = _titulo(c)
    fmt = (request.args.get("formato") or "").lower()
    if fmt in ("xlsx", "pdf") and b:
        return _exportar_sys(b, c, titulo, fmt)
    return render_template("contabilidad/sumas_saldos.html", c=c, b=b, titulo=titulo, clases=clases, clase=clase,
                           args=_args(c, clase=clase), puede_mayor=puede(URL_MAYOR))


def _exportar_sys(b, c, titulo, fmt):
    archivo = f"sumas_y_saldos_{_sufijo(c)}.{fmt}"
    claves = ("anterior", "debe", "haber", "deudor", "acreedor")
    if fmt == "xlsx":
        datos = []
        for g in b["grupos"]:
            for f in g["filas"]:
                datos.append([f["codigo"], f["nombre"], g["nombre"], *[_num(f[k]) for k in claves]])
            datos.append(["", f"Total {g['nombre']}", g["nombre"], *[_num(g[k]) for k in claves]])
        datos.append(["", "TOTAL", "", *[_num(b["tot"][k]) for k in claves]])
        cols = (("Cuenta", "t"), ("Nombre", "t"), ("Clase", "t"), ("Saldo anterior (D − H)", "n"), ("Debe", "n"),
                ("Haber", "n"), ("Saldo deudor", "n"), ("Saldo acreedor", "n"))
        return _xlsx("Sumas y Saldos", cols, datos, _enc("Balance de Sumas y Saldos", titulo), archivo)
    import pagos_pdf as P
    doc = P._Doc("Balance de Sumas y Saldos", titulo)
    for g in b["grupos"]:
        filas = [[P._txt(f["codigo"]), P._txt(f["nombre"]), saldo_txt(f["anterior"]),
                  _num(f["debe"]) if f["debe"] else "", _num(f["haber"]) if f["haber"] else "",
                  _num(f["deudor"]) if f["deudor"] else "", _num(f["acreedor"]) if f["acreedor"] else ""]
                 for f in g["filas"]]
        filas.append(["", f"<b>Total {P._txt(g['nombre'])}</b>", f"<b>{saldo_txt(g['anterior'])}</b>",
                      *[f"<b>{_num(g[k])}</b>" for k in claves[1:]]])
        doc.tabla(P._txt(g["nombre"]), ["Cuenta", "Nombre", "Anterior", "Debe", "Haber", "Deudor", "Acreedor"],
                  filas, [2.1, 4.9, 2.2, 2.0, 2.0, 1.9, 1.9], derecha=(2, 3, 4, 5, 6))
    t = b["tot"]
    doc.datos("Totales", [("Debe / Haber", f"{P._pesos(t['debe'])} / {P._pesos(t['haber'])}"),
                          ("Saldos deudores / acreedores", f"{P._pesos(t['deudor'])} / {P._pesos(t['acreedor'])}"),
                          ("Control", "cuadra" if t["cuadra"] else "NO CUADRA")])
    return _pdf(doc, "Sumas y Saldos", archivo)


# =============================================================================
# Estado de Resultados (97)
# =============================================================================

@cont_inf_bp.route("/estado_resultados")
def estado_resultados():
    salida = _guardia(URL_ER)
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            c = _contexto(cur)
            er = B.estado_resultados(cur, c["desde"], c["hasta"]) if c["ej"] and c["desde"] else None
    titulo = _titulo(c)
    fmt = (request.args.get("formato") or "").lower()
    if fmt in ("xlsx", "pdf") and er:
        return _exportar_er(er, c, titulo, fmt)
    return render_template("contabilidad/estado_resultados.html", c=c, er=er, titulo=titulo, args=_args(c),
                           puede_mayor=puede(URL_MAYOR))


def _exportar_er(er, c, titulo, fmt):
    archivo = f"estado_de_resultados_{_sufijo(c)}.{fmt}"
    if fmt == "xlsx":
        datos = []
        for lado in er["lados"]:
            for g in lado["rubros"]:
                for f in g["filas"]:
                    datos.append([lado["nombre"], g["nombre"], f["codigo"], f["nombre"], _num(f["importe"])])
                datos.append([lado["nombre"], g["nombre"], "", f"Total {g['nombre']}", _num(g["total"])])
            datos.append([lado["nombre"], "", "", f"TOTAL {lado['nombre'].upper()}", _num(lado["total"])])
        datos.append(["", "", "", "RESULTADO (ingresos − egresos)", _num(er["resultado"])])
        cols = (("Clase", "t"), ("Rubro", "t"), ("Cuenta", "t"), ("Nombre", "t"), ("Importe", "n"))
        return _xlsx("Estado de Resultados", cols, datos, _enc("Estado de Resultados", titulo), archivo)
    import pagos_pdf as P
    doc = P._Doc("Estado de Resultados", titulo)
    for lado in er["lados"]:
        filas = []
        for g in lado["rubros"]:
            filas.append(["", f"<b>{P._txt(g['nombre'])}</b>", ""])
            filas += [[P._txt(f["codigo"]), "&nbsp;&nbsp;&nbsp;" + P._txt(f["nombre"]), _num(f["importe"])]
                      for f in g["filas"]]
            filas.append(["", f"<i>Total {P._txt(g['nombre'])}</i>", f"<i>{_num(g['total'])}</i>"])
        if not filas:
            filas = [["", "Sin movimientos", ""]]
        doc.tabla(lado["nombre"], ["Cuenta", "Nombre", "Importe"], filas, [2.4, 11.6, 3.0], derecha=(2,),
                  total=(f"Total {lado['nombre'].lower()}", _num(lado["total"])))
    r = er["resultado"]
    doc.datos("Resultado", [("Ingresos", P._pesos(er["ingresos"])), ("Egresos", P._pesos(er["egresos"])),
                            ("Ganancia" if r >= 0 else "Pérdida", P._pesos(abs(r)))])
    return _pdf(doc, "Estado de Resultados", archivo)


# =============================================================================
# Balance General (98)
# =============================================================================

@cont_inf_bp.route("/balance_general")
def balance_general():
    salida = _guardia(URL_BG)
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            c = _contexto(cur)
            bg = B.balance_general(cur, c["ej"], c["hasta"]) if c["ej"] and c["hasta"] else None
    titulo = _titulo(c, solo_hasta=True)
    fmt = (request.args.get("formato") or "").lower()
    if fmt in ("xlsx", "pdf") and bg:
        return _exportar_bg(bg, c, titulo, fmt)
    return render_template("contabilidad/balance_general.html", c=c, bg=bg, titulo=titulo,
                           args=_args(c, per_desde=None), secciones=B.SECCIONES, puede_mayor=puede(URL_MAYOR),
                           puede_ej=puede("/contabilidad/ejercicios"))


def _exportar_bg(bg, c, titulo, fmt):
    archivo = f"balance_general_{c['hasta'].isoformat()}.{fmt}"
    if fmt == "xlsx":
        datos = []
        for s in bg["secciones"]:
            for g in s["rubros"]:
                for f in g["filas"]:
                    datos.append([s["nombre"], g["nombre"], f["codigo"], f["nombre"], _num(f["saldo"])])
            if s["rubros"]:
                datos.append([s["nombre"], "", "", f"TOTAL {s['nombre'].upper()}", _num(s["total"])])
        datos += [["", "", "", "TOTAL DEL ACTIVO", _num(bg["activo"])],
                  ["", "", "", "TOTAL DEL PASIVO", _num(bg["pasivo"])],
                  ["", "", "", "PATRIMONIO NETO (con resultados)", _num(bg["pn"])],
                  ["", "", "", "TOTAL PASIVO + PATRIMONIO NETO", _num(bg["pasivo_pn"])]]
        if bg["diferencia"]:
            datos.append(["", "", "", "DIFERENCIA (no cuadra)", _num(bg["diferencia"])])
        cols = (("Sección", "t"), ("Rubro", "t"), ("Cuenta", "t"), ("Nombre", "t"), ("Saldo", "n"))
        return _xlsx("Balance General", cols, datos, _enc("Balance General", titulo), archivo)
    import pagos_pdf as P
    doc = P._Doc("Balance General", titulo)
    for s in bg["secciones"]:
        if not s["rubros"]:
            continue
        filas = []
        for g in s["rubros"]:
            if g["nombre"] != s["nombre"]:
                filas.append(["", f"<b>{P._txt(g['nombre'])}</b>", ""])
            filas += [[P._txt(f["codigo"]), "&nbsp;&nbsp;&nbsp;" + P._txt(f["nombre"]), _num(f["saldo"])]
                      for f in g["filas"]]
        doc.tabla(s["nombre"], ["Cuenta", "Nombre", "Saldo"], filas, [2.4, 11.6, 3.0], derecha=(2,),
                  total=(f"Total {s['nombre'].lower()}", _num(s["total"])))
    datos = [("Total del activo", P._pesos(bg["activo"])), ("Total del pasivo", P._pesos(bg["pasivo"])),
             ("Patrimonio neto (con resultados)", P._pesos(bg["pn"])),
             ("Pasivo + patrimonio neto", P._pesos(bg["pasivo_pn"]))]
    if bg["diferencia"]:
        datos.append(("Diferencia (no cuadra)", P._pesos(bg["diferencia"])))
    doc.datos("Totales", datos)
    return _pdf(doc, "Balance General", archivo)
