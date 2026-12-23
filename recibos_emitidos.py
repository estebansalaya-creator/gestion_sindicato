"""
recibos_emitidos.py — Tesorería › Recibos Emitidos (/tesoreria/recibos).

Pedido del 15/11/2026: «en tesorería agregar recibos emitidos», como en
gestion_adm (recibos_emitidos.py: la consulta de lo cobrado, al lado de la
emisión). Acá son los recibos del sindicato: las órdenes de ingreso con número
de talonario (recibos_talonario.py), de cuota sindical y de fiscalización, los
emitidos en el sistema y los que vinieron de AEDA (talonarios X 0091 y X 0092), y
los recibos a afiliados por la cuota social YMCA (X 0003, recibos_afiliado.py).

Se emiten en Fiscalización de Cuotas › Emisión de Recibos (fisca_recibos.py) y
se anulan en Tesorería › Anulaciones. Esta pantalla mira para atrás: buscar un
recibo, verlo, imprimirlo y bajar la lista a Excel. A diferencia de gestion_adm
no manda el recibo por mail: el sistema no envía correo.

    /tesoreria/recibos            la grilla, paginada en el servidor (son más de 10.000)
    /tesoreria/recibos/exportar   la planilla, con los mismos filtros y todo el resultado

El recibo se abre en su ficha (fisca_rec.recibo, con su PDF), que también
acepta a quien tiene esta pantalla aunque no tenga la de emisión.

APLICADO: lo que el recibo ya canceló de deuda. Uno de cuota sindical, lo
aplicado a las cuotas liquidadas (`fisca_aplicacion`, por sus renglones); uno
de fiscalización, lo imputado a las cuotas de su acuerdo de pago
(`fisca_acuerdo_imputacion`) o, sin acuerdo (22/12/2026, y los de AEDA), lo
aplicado a las cuotas más sus intereses, que no cancelan nada. Lo que falta queda a favor del empleador. Uno al
afiliado no se aplica a nada: cuenta como aplicado del todo.

CUENTA: los recibos que vinieron de AEDA no tienen `ingreso_ordenes.id_cuenta`;
su cuenta está solo en `ingreso_ordenes_cuentas`. Se usa siempre `SQL_CUENTA`
(23/12/2026: filtrando por cuenta faltaban todos los de AEDA y los totales no daban).

Sin sql/recibos_afiliados_20261115.sql no hay `cuil_afiliado`: la consulta usa
NULL en su lugar (`_sql_from`).
"""

from __future__ import annotations

import io
import re
from datetime import datetime

from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for

import paginar
from db import get_connection, puede, validasesion
from exportar import xlsx

rec_emi_bp = Blueprint("rec_emi", __name__, url_prefix="/tesoreria")

URL = "/tesoreria/recibos"
CLASES = {"cuota_sindical": "Cuota sindical", "fiscalizacion": "Fiscalización", "afiliado": "Afiliado (cuota social)"}
ESTADOS = {"vigente": "Vigentes", "anulado": "Anulados", "todos": "Todos"}
APLICACION = {"sin_aplicar": "Sin aplicar", "con_saldo": "Con saldo sin aplicar", "aplicado": "Aplicados del todo"}

#: Un renglón por recibo. Los renglones del recibo se resumen en `d` (el CUIT
#: del empleador y los períodos) y lo aplicado en `ap` / `ai`: agrupados una
#: vez por consulta y no una subconsulta por renglón.
SQL_FROM = """
      FROM ingreso_ordenes o
      JOIN c_talonario t ON t.id = o.id_talonario
      LEFT JOIN p_afiliados af ON af.cuil = {cuil_afiliado} AND af.cuil IS NOT NULL
      LEFT JOIN (SELECT id_orden, MIN(cuit) AS cuit, MIN(periodo) AS p_desde, MAX(periodo) AS p_hasta,
                        COUNT(DISTINCT periodo) AS n_per
                   FROM ingreso_ordenes_detalle GROUP BY id_orden) d ON d.id_orden = o.id
      LEFT JOIN p_empresas e ON e.CUIT = CAST(d.cuit AS UNSIGNED)
      LEFT JOIN fisca_acta ac ON ac.id = o.id_acta
      LEFT JOIN (SELECT id_orden, MIN(id_cuenta_fondos) AS id_cuenta
                   FROM ingreso_ordenes_cuentas GROUP BY id_orden) oc ON oc.id_orden = o.id
      LEFT JOIN c_cuentas_de_fondos cf ON cf.id = COALESCE(o.id_cuenta, oc.id_cuenta)
      LEFT JOIN (SELECT dd.id_orden, SUM(a.importe) AS aplicado
                   FROM fisca_aplicacion a JOIN ingreso_ordenes_detalle dd ON dd.id = a.id_detalle
                  GROUP BY dd.id_orden) ap ON ap.id_orden = o.id
      LEFT JOIN (SELECT id_orden, SUM(importe) AS aplicado
                   FROM fisca_acuerdo_imputacion GROUP BY id_orden) ai ON ai.id_orden = o.id
      LEFT JOIN (SELECT di.id_orden, SUM(di.importe) AS importe
                   FROM ingreso_ordenes_detalle di JOIN c_motivos_de_ingreso mi ON mi.id = di.id_motivo_ingreso
                  WHERE mi.descripcion = 'INTERESES POR FISCALIZACION' GROUP BY di.id_orden) it ON it.id_orden = o.id
"""
SQL_APLICADO = ("(CASE WHEN o.clase = 'fiscalizacion' AND o.id_acuerdo IS NOT NULL THEN COALESCE(ai.aplicado, 0) "
                "WHEN o.clase = 'fiscalizacion' THEN COALESCE(ap.aplicado, 0) + COALESCE(it.importe, 0) "
                "WHEN o.clase = 'afiliado' THEN o.importe_total ELSE COALESCE(ap.aplicado, 0) END)")
#: La cuenta de fondos del recibo: una sola por recibo, así las cuentas suman el total.
SQL_CUENTA = "COALESCE(o.id_cuenta, oc.id_cuenta)"
SQL_RAZON = "COALESCE(e.razon_social, ac.razon_social, af.apellido_nombres)"
_TIENE_CUIL: dict = {}


def _sql_from(cur) -> str:
    """SQL_FROM con el CUIL del afiliado, o NULL si falta el script."""
    if not _TIENE_CUIL.get("v"):         # una vez que está, no se vuelve a preguntar
        cur.execute("""SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_schema = DATABASE()
                         AND table_name = 'ingreso_ordenes' AND column_name = 'cuil_afiliado'""")
        _TIENE_CUIL["v"] = bool(cur.fetchone()["n"])
    return SQL_FROM.replace("{cuil_afiliado}", "o.cuil_afiliado" if _TIENE_CUIL["v"] else "NULL")

# Columna de la grilla → ORDER BY. ?orden= se busca acá, nunca va al SQL.
ORDEN = {
    "fecha":    "o.fecha",
    "recibo":   "t.punto_de_venta {dir}, o.nro_recibo",
    "empleador": SQL_RAZON,
    "importe":  "o.importe_total",
}
_DIR_DEFAULT = {"fecha": "desc", "recibo": "desc", "importe": "desc"}


def _fecha_iso(valor) -> str:
    v = (valor or "").strip()
    return v if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else ""


def leer_filtros(args) -> dict:
    """Los filtros, leídos en un solo lugar: la grilla y la planilla muestran lo mismo."""
    orden = args.get("orden") if args.get("orden") in ORDEN else "fecha"
    return {
        "q":          (args.get("q") or "").strip()[:100],
        # Número de recibo exacto: «123», «0091-00000123» o «X 0091-00000123».
        "nro":        (args.get("nro") or "").strip()[:30],
        "desde":      _fecha_iso(args.get("desde")),
        "hasta":      _fecha_iso(args.get("hasta")),
        "clase":      args.get("clase") if args.get("clase") in CLASES else "",
        "talonario":  args.get("talonario") if (args.get("talonario") or "").isdigit() else "",
        "cuenta":     args.get("cuenta") if (args.get("cuenta") or "").isdigit() else "",
        "aplicacion": args.get("aplicacion") if args.get("aplicacion") in APLICACION else "",
        "estado":     args.get("estado") if args.get("estado") in ESTADOS else "vigente",
        "orden":      orden,
        "dir":        args.get("dir") if args.get("dir") in ("asc", "desc") else _DIR_DEFAULT.get(orden, "asc"),
        "tam":        paginar.tamano(args.get("tam")),
        "pagina":     paginar.pagina(args.get("pagina")),
    }


def args_url(f: dict) -> dict:
    """Los filtros como van en la URL (los enlaces de página y la exportación)."""
    return {"q": f["q"] or None, "nro": f["nro"] or None, "desde": f["desde"] or None, "hasta": f["hasta"] or None,
            "clase": f["clase"] or None, "talonario": f["talonario"] or None, "cuenta": f["cuenta"] or None,
            "aplicacion": f["aplicacion"] or None, "estado": None if f["estado"] == "vigente" else f["estado"],
            "orden": None if f["orden"] == "fecha" else f["orden"],
            "dir": None if f["dir"] == _DIR_DEFAULT.get(f["orden"], "asc") else f["dir"],
            "tam": None if f["tam"] == paginar.TAMANO_DEFAULT else f["tam"]}


def hay_filtros(f: dict) -> bool:
    return bool(f["q"] or f["nro"] or f["desde"] or f["hasta"] or f["clase"] or f["talonario"] or f["cuenta"]
                or f["aplicacion"] or f["estado"] != "vigente")


def where(f: dict) -> tuple[str, list]:
    """El WHERE, compartido por la grilla, los totales y la planilla."""
    cond, params = ["o.id_talonario IS NOT NULL"], []
    # Con número de recibo se busca ESE recibo: los demás filtros no cuentan
    # (ni vigente/anulado), para que aparezca esté como esté.
    if f["nro"]:
        partes = re.findall(r"\d+", f["nro"])
        if not partes:
            cond.append("1 = 0")
        else:
            cond.append("o.nro_recibo = %s"); params.append(int(partes[-1]))
            if len(partes) >= 2:
                cond.append("t.punto_de_venta = %s"); params.append(int(partes[-2]))
        return "WHERE " + " AND ".join(cond), params
    if f["estado"] == "vigente":
        cond.append("o.estado <> 'anulado'")
    elif f["estado"] == "anulado":
        cond.append("o.estado = 'anulado'")
    if f["desde"]:
        cond.append("o.fecha >= %s"); params.append(f["desde"])
    if f["hasta"]:
        cond.append("o.fecha <= %s"); params.append(f["hasta"])
    if f["clase"]:
        cond.append("o.clase = %s"); params.append(f["clase"])
    if f["talonario"]:
        cond.append("o.id_talonario = %s"); params.append(int(f["talonario"]))
    if f["cuenta"]:
        cond.append(f"{SQL_CUENTA} = %s"); params.append(int(f["cuenta"]))
    # Medio centavo de tolerancia: un recibo aplicado de a centavos no queda «con saldo» por redondeo.
    if f["aplicacion"] == "sin_aplicar":
        cond.append(f"{SQL_APLICADO} < 0.005")
    elif f["aplicacion"] == "con_saldo":
        cond.append(f"o.importe_total - {SQL_APLICADO} > 0.005")
    elif f["aplicacion"] == "aplicado":
        cond.append(f"o.importe_total - {SQL_APLICADO} <= 0.005")
    if f["q"]:
        like = f"%{f['q']}%"
        cuit = re.sub(r"\D", "", f["q"])
        partes = [f"{SQL_RAZON} LIKE %s", "e.nombre_fantasia LIKE %s", "o.nro_orden LIKE %s"]
        params += [like, like, like]
        if len(cuit) >= 4:
            partes.append("(d.cuit LIKE %s OR af.cuil LIKE %s)"); params += [f"%{cuit}%", f"%{cuit}%"]
        cond.append("(" + " OR ".join(partes) + ")")
    return "WHERE " + " AND ".join(cond), params


def consultar(cur, f: dict, paginado: bool = True) -> tuple[list, dict]:
    """(recibos, totales) con los filtros de `f`. Sin `paginado`, todos (la planilla)."""
    w, params = where(f)
    desde_sql = _sql_from(cur)
    cur.execute(f"""
        SELECT COUNT(*) AS n, COALESCE(SUM(o.importe_total), 0) AS importe,
               COALESCE(SUM({SQL_APLICADO}), 0) AS aplicado,
               COALESCE(SUM(o.importe_total - {SQL_APLICADO} > 0.005), 0) AS con_saldo
        {desde_sql} {w}""", params)
    tot = cur.fetchone()
    tot["sin_aplicar"] = (tot["importe"] or 0) - (tot["aplicado"] or 0)

    sentido = "DESC" if f["dir"] == "desc" else "ASC"
    col = ORDEN[f["orden"]].format(dir=sentido)
    limite = ""
    if paginado:
        paginas = max(1, -(-int(tot["n"]) // f["tam"]))
        limite = f"LIMIT {int(f['tam'])} OFFSET {(min(f['pagina'], paginas) - 1) * int(f['tam'])}"
    cur.execute(f"""
        SELECT o.id, o.fecha, o.clase, o.estado, o.importe_total, o.nro_orden, o.origen, o.observaciones,
               o.fecha_anulacion, o.motivo_anulacion,
               CONCAT(t.letra, ' ', LPAD(t.punto_de_venta, 4, '0'), '-', LPAD(o.nro_recibo, 8, '0')) AS numero,
               t.nombre AS talonario, COALESCE(d.cuit, af.cuil) AS cuit, d.p_desde, d.p_hasta, d.n_per,
               {SQL_RAZON} AS razon_social, e.id AS id_empresa, cf.nombre AS cuenta,
               {SQL_APLICADO} AS aplicado, ac.nro_acta
        {desde_sql} {w}
        ORDER BY {col} {sentido}, o.id {sentido}
        {limite}""", params)
    return cur.fetchall(), tot


def _catalogos(cur) -> dict:
    """Los talonarios y las cuentas que tienen recibos, para los filtros."""
    cur.execute("""SELECT t.id, t.nombre, t.letra, t.punto_de_venta FROM c_talonario t
                    WHERE EXISTS (SELECT 1 FROM ingreso_ordenes o WHERE o.id_talonario = t.id)
                    ORDER BY t.punto_de_venta""")
    talonarios = cur.fetchall()
    cur.execute("""SELECT cf.id, cf.nombre FROM c_cuentas_de_fondos cf
                    WHERE cf.id IN (SELECT COALESCE(o.id_cuenta, c.id_cuenta_fondos) FROM ingreso_ordenes o
                                      LEFT JOIN ingreso_ordenes_cuentas c ON c.id_orden = o.id
                                     WHERE o.id_talonario IS NOT NULL)
                    ORDER BY cf.nombre""")
    return {"talonarios": talonarios, "cuentas": cur.fetchall()}


def periodos_txt(r: dict) -> str:
    """«2026-10», o «2026-08 a 2026-10 (3)» si el recibo paga varios meses."""
    def p(v):
        return f"{v[:4]}-{v[4:]}" if v and len(v) == 6 else ""
    if not r.get("p_desde"):
        return ""
    if r["p_desde"] == r["p_hasta"]:
        return p(r["p_desde"])
    return f"{p(r['p_desde'])} a {p(r['p_hasta'])} ({r['n_per']})"


def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(URL):
        flash("!No tenés permiso para los recibos emitidos.")
        return redirect(url_for("menu"))
    return None


@rec_emi_bp.route("/recibos")
def lista():
    salida = _guardia()
    if salida:
        return salida
    f = leer_filtros(request.args)
    with get_connection() as conn:
        with conn.cursor() as cur:
            recibos, tot = consultar(cur, f)
            cat = _catalogos(cur)
    for r in recibos:
        r["periodos"] = periodos_txt(r)
    args = args_url(f)
    return render_template("tesoreria/recibos_emitidos.html", recibos=recibos, tot=tot, f=f, args_export=args,
                           hay_filtros=hay_filtros(f), clases=CLASES, estados=ESTADOS, aplicacion=APLICACION,
                           pag=paginar.paginador(int(tot["n"]), f["pagina"], f["tam"], "rec_emi.lista", args),
                           volver=request.full_path.rstrip("?"),
                           puede_emision=puede("/fiscalizacion/recibos"), puede_anular=puede("/tesoreria/anulaciones"),
                           **cat)


@rec_emi_bp.route("/recibos/exportar")
def exportar():
    """La grilla en planilla, con los mismos filtros y todo el resultado."""
    salida = _guardia()
    if salida:
        return salida
    f = leer_filtros(request.args)
    with get_connection() as conn:
        with conn.cursor() as cur:
            filas, _tot = consultar(cur, f, paginado=False)
    columnas = [{"titulo": t, "tipo": tp} for t, tp in [
        ("Fecha", ""), ("Recibo", "t"), ("Talonario", ""), ("Orden de ingreso", "t"), ("Clase", ""), ("CUIT", "t"),
        ("Empleador", ""), ("Períodos", ""), ("Acta", "t"), ("Cuenta", ""), ("Importe", "n"), ("Aplicado", "n"),
        ("Sin aplicar", "n"), ("Estado", ""), ("Anulado el", ""), ("Motivo de la anulación", "")]]

    def num(v):
        return f"{float(v or 0):.2f}".replace(".", ",")
    datos = [[
        r["fecha"].strftime("%d/%m/%Y") if r["fecha"] else "", r["numero"] or "", r["talonario"] or "",
        r["nro_orden"] or "", CLASES.get(r["clase"], r["clase"] or ""), r["cuit"] or "", r["razon_social"] or "",
        periodos_txt(r), r["nro_acta"] or "", r["cuenta"] or "", num(r["importe_total"]), num(r["aplicado"]),
        num((r["importe_total"] or 0) - (r["aplicado"] or 0)), "Anulado" if r["estado"] == "anulado" else "Vigente",
        r["fecha_anulacion"].strftime("%d/%m/%Y") if r["fecha_anulacion"] else "", r["motivo_anulacion"] or "",
    ] for r in filas]
    nombre = "Recibos emitidos"
    if f["desde"] or f["hasta"]:
        nombre += f" {f['desde'] or 'inicio'} a {f['hasta'] or 'hoy'}"
    return send_file(io.BytesIO(xlsx(nombre, columnas, datos)),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True, download_name=f"Recibos_emitidos_{datetime.now():%Y%m%d_%H%M}.xlsx")


# ─────────────────────────────────────────────────────────────────────────────
# Por empresa (pedido del 18/12/2026): los recibos de un rango de fechas,
# sumados por empleador (o afiliado), con los mismos filtros que la grilla.
# ─────────────────────────────────────────────────────────────────────────────

def por_empresa(cur, f: dict) -> list:
    """Un renglón por CUIT (o CUIL del afiliado): cantidad, importe, aplicado, primera y última fecha."""
    w, params = where(f)
    cur.execute(f"""
        SELECT COALESCE(d.cuit, af.cuil) AS cuit, MAX({SQL_RAZON}) AS razon_social, MAX(e.id) AS id_empresa,
               COUNT(*) AS n, COALESCE(SUM(o.importe_total), 0) AS importe,
               COALESCE(SUM({SQL_APLICADO}), 0) AS aplicado,
               SUM(o.clase = 'cuota_sindical') AS n_cuota, SUM(o.clase = 'fiscalizacion') AS n_fisca,
               SUM(o.clase = 'afiliado') AS n_afiliado,
               MIN(o.fecha) AS primera, MAX(o.fecha) AS ultima
        {_sql_from(cur)} {w}
        GROUP BY COALESCE(d.cuit, af.cuil)
        ORDER BY importe DESC""", params)
    filas = cur.fetchall()
    for r in filas:
        r["sin_aplicar"] = (r["importe"] or 0) - (r["aplicado"] or 0)
    return filas


def _titulo_rango(f: dict) -> str:
    def d(v):
        return f"{v[8:]}/{v[5:7]}/{v[:4]}" if v else ""
    if f["desde"] and f["hasta"]:
        return f"del {d(f['desde'])} al {d(f['hasta'])}"
    if f["desde"]:
        return f"desde el {d(f['desde'])}"
    if f["hasta"]:
        return f"hasta el {d(f['hasta'])}"
    return "todas las fechas"


@rec_emi_bp.route("/recibos/por_empresa")
def lista_por_empresa():
    """Los recibos por empresa en un rango de fechas; ?formato=xlsx|pdf baja el reporte."""
    salida = _guardia()
    if salida:
        return salida
    f = leer_filtros(request.args)
    f["nro"] = ""                        # el número exacto es de un recibo, no de un resumen
    if not request.args and not f["desde"]:
        hoy = datetime.now()
        f["desde"], f["hasta"] = f"{hoy:%Y-%m}-01", f"{hoy:%Y-%m-%d}"
    with get_connection() as conn:
        with conn.cursor() as cur:
            filas = por_empresa(cur, f)
            cat = _catalogos(cur)
    tot = {"empresas": len(filas), "n": sum(int(r["n"]) for r in filas),
           "importe": sum(r["importe"] or 0 for r in filas), "aplicado": sum(r["aplicado"] or 0 for r in filas)}
    tot["sin_aplicar"] = tot["importe"] - tot["aplicado"]
    formato = request.args.get("formato")
    if formato == "xlsx":
        return _xlsx_por_empresa(f, filas)
    if formato == "pdf":
        return _pdf_por_empresa(f, filas, tot)
    args = {k: v for k, v in args_url(f).items() if k not in ("orden", "dir", "tam", "nro")}
    args["desde"], args["hasta"] = f["desde"] or None, f["hasta"] or None
    return render_template("tesoreria/recibos_por_empresa.html", filas=filas, tot=tot, f=f, args=args,
                           rango=_titulo_rango(f), clases=CLASES, estados=ESTADOS, **cat)


def _xlsx_por_empresa(f, filas):
    columnas = [{"titulo": t, "tipo": tp} for t, tp in [
        ("CUIT / CUIL", "t"), ("Empleador o afiliado", ""), ("Recibos", "n"), ("Cuota sindical", "n"),
        ("Fiscalización", "n"), ("Afiliado", "n"), ("Primer recibo", ""), ("Último recibo", ""),
        ("Importe", "n"), ("Aplicado", "n"), ("Sin aplicar", "n")]]

    def num(v):
        return f"{float(v or 0):.2f}".replace(".", ",")
    datos = [[r["cuit"] or "", r["razon_social"] or "", int(r["n"]), int(r["n_cuota"] or 0),
              int(r["n_fisca"] or 0), int(r["n_afiliado"] or 0),
              r["primera"].strftime("%d/%m/%Y") if r["primera"] else "",
              r["ultima"].strftime("%d/%m/%Y") if r["ultima"] else "",
              num(r["importe"]), num(r["aplicado"]), num(r["sin_aplicar"])] for r in filas]
    return send_file(io.BytesIO(xlsx(f"Recibos por empresa {_titulo_rango(f)}", columnas, datos)),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True, download_name=f"Recibos_por_empresa_{datetime.now():%Y%m%d_%H%M}.xlsx")


def _pdf_por_empresa(f, filas, tot):
    import pagos_pdf as PP
    doc = PP._Doc("Recibos emitidos por empresa", _titulo_rango(f))
    filtro = [("Fechas", _titulo_rango(f).capitalize())]
    if f["clase"]:
        filtro.append(("Clase", CLASES[f["clase"]]))
    filtro.append(("Estado", ESTADOS[f["estado"]]))
    filtro += [("Empresas", str(tot["empresas"])), ("Recibos", str(tot["n"]))]
    doc.datos("REPORTE", filtro)
    doc.tabla("POR EMPRESA", ["CUIT / CUIL", "Empleador o afiliado", "Recibos", "Importe"],
              [[r["cuit"] or "—", PP._txt(r["razon_social"]) or "—", str(r["n"]), PP._pesos(r["importe"])]
               for r in filas],
              [2.6, 9.6, 1.8, 3.0], derecha=(2, 3), total=("Total", PP._pesos(tot["importe"])))
    return send_file(doc.pdf("Recibos por empresa"), mimetype="application/pdf",
                     download_name=f"Recibos_por_empresa_{datetime.now():%Y%m%d}.pdf")


# ─────────────────────────────────────────────────────────────────────────────
# Cobros por empleador y mes (pedido del 18/12/2026, el /aeda/cobros de
# gestion_adm): un renglón por empleador y una columna por mes de la FECHA del
# recibo (cuándo se cobró, no el período que paga).
# ─────────────────────────────────────────────────────────────────────────────

MAX_MESES = 36
ORDEN_MES = {"razon": "Razón social", "total": "Total cobrado", "cuit": "CUIT"}


def _mes(valor, defecto: str) -> str:
    v = (valor or "").strip()
    return v if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", v) else defecto


def _meses(desde: str, hasta: str) -> list[str]:
    a, m = int(desde[:4]), int(desde[5:])
    salida = []
    while f"{a:04d}-{m:02d}" <= hasta and len(salida) < MAX_MESES:
        salida.append(f"{a:04d}-{m:02d}")
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return salida


def filtros_mes(args) -> dict:
    hoy = datetime.now()
    desde = _mes(args.get("mes_desde"), f"{hoy:%Y}-01")
    hasta = _mes(args.get("mes_hasta"), f"{hoy:%Y-%m}")
    if hasta < desde:
        desde, hasta = hasta, desde
    meses = _meses(desde, hasta)
    hasta = meses[-1]
    a, m = int(hasta[:4]), int(hasta[5:])
    ultimo = (datetime(a + (m == 12), 1 if m == 12 else m + 1, 1) - datetime(a, m, 1)).days
    f = leer_filtros({"clase": args.get("clase"), "cuenta": args.get("cuenta"),
                      "desde": f"{desde}-01", "hasta": f"{hasta}-{ultimo:02d}"})
    f.update({"mes_desde": desde, "mes_hasta": hasta, "meses": meses,
              "cuit": re.sub(r"\D", "", args.get("cuit") or "")[:11],
              "razon": (args.get("razon") or "").strip()[:100],
              "orden_mes": args.get("orden") if args.get("orden") in ORDEN_MES else "razon"})
    return f


def cobros_por_mes(cur, f: dict) -> tuple[list, dict]:
    """(empleadores, totales por mes). Solo recibos vigentes, con los filtros de `f`."""
    w, params = where(f)
    if f["cuit"]:
        w += " AND COALESCE(d.cuit, af.cuil) LIKE %s"; params.append(f"%{f['cuit']}%")
    if f["razon"]:
        w += f" AND ({SQL_RAZON} LIKE %s OR e.nombre_fantasia LIKE %s)"; params += [f"%{f['razon']}%"] * 2
    cur.execute(f"""
        SELECT COALESCE(d.cuit, af.cuil) AS cuit, MAX({SQL_RAZON}) AS razon_social,
               DATE_FORMAT(o.fecha, '%%Y-%%m') AS mes, COUNT(*) AS n, SUM(o.importe_total) AS importe
        {_sql_from(cur)} {w}
        GROUP BY COALESCE(d.cuit, af.cuil), DATE_FORMAT(o.fecha, '%%Y-%%m')""", params)
    por, tot = {}, {"meses": {m: 0 for m in f["meses"]}, "total": 0, "n": 0}
    for r in cur.fetchall():
        e = por.setdefault(r["cuit"], {"cuit": r["cuit"], "razon_social": r["razon_social"], "meses": {},
                                       "total": 0, "n": 0})
        e["razon_social"] = e["razon_social"] or r["razon_social"]
        e["meses"][r["mes"]] = r["importe"]
        e["total"] += r["importe"]; e["n"] += r["n"]
        if r["mes"] in tot["meses"]:
            tot["meses"][r["mes"]] += r["importe"]
        tot["total"] += r["importe"]; tot["n"] += r["n"]
    _sumar_ymca_aeda(cur, f, por, tot)
    filas = list(por.values())
    if f["orden_mes"] == "total":
        filas.sort(key=lambda e: -e["total"])
    elif f["orden_mes"] == "cuit":
        filas.sort(key=lambda e: e["cuit"] or "")
    else:
        filas.sort(key=lambda e: ((e["razon_social"] or "~").upper(), e["cuit"] or ""))
    return filas, tot


CLAVE_YMCA_AEDA = "AEDA-YMCA"
TEXTO_YMCA_AEDA = "Cuota social YMCA (AEDA, sin detalle por afiliado)"


def _sumar_ymca_aeda(cur, f: dict, por: dict, tot: dict) -> None:
    """La cuota social que cobró AEDA (pedido del 18/12/2026): AEDA la registraba en una
    orden de ingreso por mes y cuenta, sin talonario ni CUIL (AEDA-OI con el motivo de
    la cuota social de Datos del Sindicato). No son recibos: van en un renglón aparte,
    con el concepto «Afiliado» o «Todos», y no con un filtro de CUIT."""
    if f["clase"] not in ("", "afiliado") or f["cuit"]:
        return
    if f["razon"] and f["razon"].upper() not in TEXTO_YMCA_AEDA.upper():
        return
    cond = ["o.nro_orden LIKE 'AEDA-OI-%%'", "o.id_talonario IS NULL", "o.estado <> 'anulado'",
            "o.fecha >= %s", "o.fecha <= %s",
            "d.id_motivo_ingreso = (SELECT recibo_afiliado_motivo FROM s_institucion LIMIT 1)"]
    params = [f["desde"], f["hasta"]]
    if f["cuenta"]:
        cond.append("EXISTS (SELECT 1 FROM ingreso_ordenes_cuentas c WHERE c.id_orden = o.id AND c.id_cuenta_fondos = %s)")
        params.append(int(f["cuenta"]))
    try:
        cur.execute(f"""SELECT DATE_FORMAT(o.fecha, '%%Y-%%m') AS mes, COUNT(DISTINCT o.id) AS n,
                               SUM(d.importe) AS importe
                          FROM ingreso_ordenes o JOIN ingreso_ordenes_detalle d ON d.id_orden = o.id
                         WHERE {" AND ".join(cond)}
                         GROUP BY DATE_FORMAT(o.fecha, '%%Y-%%m')""", params)
    except Exception:                    # sin la columna de Datos del Sindicato (falta el script)
        return
    for r in cur.fetchall():
        if not r["importe"]:
            continue
        e = por.setdefault(CLAVE_YMCA_AEDA, {"cuit": None, "razon_social": TEXTO_YMCA_AEDA, "meses": {},
                                             "total": 0, "n": 0, "ymca_aeda": True})
        e["meses"][r["mes"]] = r["importe"]
        e["total"] += r["importe"]; e["n"] += r["n"]
        if r["mes"] in tot["meses"]:
            tot["meses"][r["mes"]] += r["importe"]
        tot["total"] += r["importe"]; tot["n"] += r["n"]


@rec_emi_bp.route("/recibos/por_mes")
def cobros_mes():
    """Cobros por empleador, un mes por columna; ?formato=xlsx baja la planilla."""
    salida = _guardia()
    if salida:
        return salida
    f = filtros_mes(request.args)
    with get_connection() as conn:
        with conn.cursor() as cur:
            filas, tot = cobros_por_mes(cur, f)
            cat = _catalogos(cur)
    args = {"mes_desde": f["mes_desde"], "mes_hasta": f["mes_hasta"], "clase": f["clase"] or None,
            "cuenta": f["cuenta"] or None, "cuit": f["cuit"] or None, "razon": f["razon"] or None,
            "orden": None if f["orden_mes"] == "razon" else f["orden_mes"]}
    if request.args.get("formato") == "xlsx":
        columnas = ([{"titulo": "CUIT / CUIL", "tipo": "t"}, {"titulo": "Razón social", "tipo": ""}]
                    + [{"titulo": m, "tipo": "n"} for m in f["meses"]]
                    + [{"titulo": "Total", "tipo": "n"}, {"titulo": "Recibos", "tipo": "n"}])

        def num(v):
            return f"{float(v or 0):.2f}".replace(".", ",") if v else ""
        datos = [[e["cuit"] or "", e["razon_social"] or "Sin identificar"]
                 + [num(e["meses"].get(m)) for m in f["meses"]] + [num(e["total"]), e["n"]] for e in filas]
        datos.append(["", "TOTAL"] + [num(tot["meses"][m]) for m in f["meses"]] + [num(tot["total"]), tot["n"]])
        return send_file(io.BytesIO(xlsx(f"Cobros por empleador {f['mes_desde']} a {f['mes_hasta']}",
                                         columnas, datos)),
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                         as_attachment=True,
                         download_name=f"Cobros_por_empleador_{f['mes_desde']}_{f['mes_hasta']}.xlsx")
    return render_template("tesoreria/recibos_por_mes.html", filas=filas, tot=tot, f=f, args=args,
                           clases=CLASES, orden_mes=ORDEN_MES, max_meses=MAX_MESES, **cat)
