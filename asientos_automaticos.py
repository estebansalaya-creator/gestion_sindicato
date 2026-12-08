"""
asientos_automaticos.py — Plantillas de asientos: las reglas, sin Flask.

Lo usa Contabilidad › Asientos Automáticos (contabilidad_ajustes.py). Portado
de gestion_adm/contable.py (asientos_automaticos), sobre las mismas tablas:

    c_asientos_automaticos         la plantilla: nombre, tipo de asiento, frecuencia, activa, orden
    c_asientos_automaticos_lineas  sus renglones: cuenta, cómo sale el importe y a qué lado va

Cómo sale el importe de cada renglón:
    fijo        el importe que dice la plantilla
    porcentaje  un % del saldo (en valor absoluto) que la «cuenta base» movió en el período del asiento
    manual      lo escribe quien genera

El lado: debe, haber, o «según el signo» (positivo al debe, negativo al haber).

Generar arma un asiento en BORRADOR con fecha el último día del período
elegido (abierto), para revisarlo y confirmarlo en el Diario. A diferencia de
gestion_adm, que grababa lo que saliera, acá el asiento tiene que balancear
(asientos.grabar): si la plantilla no cierra con esos importes, se avisa y no
se graba. Los renglones que dan cero se omiten. Nada se genera solo: la
frecuencia es una etiqueta, no una programación.
"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

import asientos as A

TIPOS_IMPORTE = {"fijo": "Importe fijo", "porcentaje": "% del saldo de otra cuenta", "manual": "Se escribe al generar"}
LADOS = {"debe": "Debe", "haber": "Haber", "auto": "Según el signo"}
FRECUENCIAS = {"manual": "Manual", "mensual": "Mensual", "anual": "Anual", "evento": "Por evento"}
CENT = Decimal("0.01")


def listar(cur) -> list[dict]:
    cur.execute("""SELECT a.*, (SELECT COUNT(*) FROM c_asientos_automaticos_lineas l
                                 WHERE l.id_asiento_auto = a.id_asiento_auto) AS renglones
                     FROM c_asientos_automaticos a ORDER BY a.activo DESC, a.orden, a.nombre""")
    return cur.fetchall()


def leer(cur, id_auto) -> dict | None:
    cur.execute("SELECT * FROM c_asientos_automaticos WHERE id_asiento_auto = %s", (id_auto,))
    p = cur.fetchone()
    if not p:
        return None
    cur.execute("""SELECT l.*, c.codigo, c.nombre AS cuenta, b.codigo AS codigo_base, b.nombre AS cuenta_base
                     FROM c_asientos_automaticos_lineas l
                     JOIN c_plan_de_cuentas c ON c.id_cuenta = l.id_cuenta
                     LEFT JOIN c_plan_de_cuentas b ON b.id_cuenta = l.id_cuenta_base
                    WHERE l.id_asiento_auto = %s ORDER BY l.orden, l.id_linea_auto""", (id_auto,))
    p["lineas"] = cur.fetchall()
    return p


def _num(texto, decimales=2) -> Decimal | None:
    """«1.234,56» o «12.5» (acá el punto sin coma es decimal: un porcentaje)."""
    t = str(texto if texto is not None else "").strip().replace(" ", "").replace("$", "").replace("%", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return Decimal(t).quantize(Decimal(1).scaleb(-decimales), rounding=ROUND_HALF_UP)
    except Exception:                                   # noqa: BLE001
        return None


def validar(cab: dict, lineas: list[dict], cuentas: dict) -> tuple[dict, list[dict], list[str]]:
    """`cab`: nombre, descripcion, tipo_asiento, frecuencia, activo, orden.
    `lineas`: dicts con id_cuenta, tipo_importe, lado, importe_fijo,
    porcentaje, id_cuenta_base, descripcion (texto del formulario). Devuelve
    (cabecera, renglones válidos, errores). Una fila sin cuenta se ignora."""
    err = []
    nombre = re.sub(r"\s+", " ", str(cab.get("nombre") or "")).strip()[:150]
    if not nombre:
        err.append("El nombre es obligatorio.")
    tipo = cab.get("tipo_asiento") if cab.get("tipo_asiento") in A.TIPOS else "ajuste"
    frec = cab.get("frecuencia") if cab.get("frecuencia") in FRECUENCIAS else "manual"
    try:
        orden = int(cab.get("orden") or 0)
    except ValueError:
        orden = 0
    ok = {"nombre": nombre, "descripcion": (str(cab.get("descripcion") or "").strip()[:255] or None),
          "tipo_asiento": tipo, "frecuencia": frec, "activo": 1 if cab.get("activo") else 0, "orden": orden}
    buenas = []
    for i, l in enumerate(lineas, 1):
        cta = str(l.get("id_cuenta") or "").strip()
        if not cta:
            continue
        c = cuentas.get(int(cta)) if cta.isdigit() else None
        if not c:
            err.append(f"Renglón {i}: la cuenta no existe.")
            continue
        if not c["permite_movimiento"]:
            err.append(f"Renglón {i}: {c['codigo']} {c['nombre']} es un título, no es imputable.")
            continue
        ti = l.get("tipo_importe") if l.get("tipo_importe") in TIPOS_IMPORTE else "manual"
        lado = l.get("lado") if l.get("lado") in LADOS else "auto"
        fijo = pct = base = None
        if ti == "fijo":
            fijo = _num(l.get("importe_fijo"))
            if fijo is None:
                err.append(f"Renglón {i}: falta el importe fijo.")
                continue
        elif ti == "porcentaje":
            pct = _num(l.get("porcentaje"), 4)
            b = str(l.get("id_cuenta_base") or "").strip()
            base = int(b) if b.isdigit() and int(b) in cuentas else None
            if pct is None or not base:
                err.append(f"Renglón {i}: el porcentaje necesita el % y la cuenta base.")
                continue
        buenas.append({"id_cuenta": c["id_cuenta"], "tipo_importe": ti, "lado": lado, "importe_fijo": fijo,
                       "porcentaje": pct, "id_cuenta_base": base,
                       "descripcion": (str(l.get("descripcion") or "").strip()[:200] or None)})
    if len(buenas) < 2 and not err:
        err.append("La plantilla necesita al menos dos renglones.")
    return ok, buenas, err


def guardar(cur, cab: dict, lineas: list[dict], id_auto=None) -> int:
    ok, buenas, err = validar(cab, lineas, A.cuentas_por_id(cur))
    if err:
        raise A.ErrorContable(" ".join(err))
    campos = (ok["nombre"], ok["descripcion"], ok["tipo_asiento"], ok["frecuencia"], ok["activo"], ok["orden"])
    if id_auto:
        cur.execute("""UPDATE c_asientos_automaticos SET nombre = %s, descripcion = %s, tipo_asiento = %s,
                              frecuencia = %s, activo = %s, orden = %s WHERE id_asiento_auto = %s""",
                    campos + (id_auto,))
        cur.execute("DELETE FROM c_asientos_automaticos_lineas WHERE id_asiento_auto = %s", (id_auto,))
    else:
        cur.execute("""INSERT INTO c_asientos_automaticos (nombre, descripcion, tipo_asiento, frecuencia, activo, orden)
                       VALUES (%s, %s, %s, %s, %s, %s)""", campos)
        id_auto = cur.lastrowid
    cur.executemany("""INSERT INTO c_asientos_automaticos_lineas (id_asiento_auto, id_cuenta, tipo_importe, lado,
                                                                  importe_fijo, porcentaje, id_cuenta_base,
                                                                  descripcion, orden)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    [(id_auto, l["id_cuenta"], l["tipo_importe"], l["lado"], l["importe_fijo"], l["porcentaje"],
                      l["id_cuenta_base"], l["descripcion"], i) for i, l in enumerate(buenas)])
    return id_auto


def borrar(cur, id_auto) -> None:
    cur.execute("DELETE FROM c_asientos_automaticos WHERE id_asiento_auto = %s", (id_auto,))   # líneas en cascada


def renglones(lineas: list[dict], saldos_base: dict, manuales: dict) -> tuple[list[dict], list[str]]:
    """Los renglones del asiento (sin base: lo prueba el test). `saldos_base`:
    id_cuenta → saldo del período (debe − haber); `manuales`: id_linea_auto →
    texto escrito. Devuelve (renglones con debe/haber, avisos)."""
    out, avisos = [], []
    for l in lineas:
        ti = l["tipo_importe"]
        if ti == "fijo":
            imp = Decimal(str(l["importe_fijo"] or 0))
        elif ti == "porcentaje":
            base = abs(Decimal(str(saldos_base.get(l["id_cuenta_base"], 0))))
            imp = base * Decimal(str(l["porcentaje"] or 0)) / 100
        else:
            imp = _num(manuales.get(str(l["id_linea_auto"]))) or Decimal("0")
        imp = imp.quantize(CENT, rounding=ROUND_HALF_UP)
        if not imp:
            avisos.append(f"{l.get('codigo') or l['id_cuenta']}: da cero, se omite.")
            continue
        if l["lado"] == "debe":
            debe, haber = abs(imp), Decimal("0")
        elif l["lado"] == "haber":
            debe, haber = Decimal("0"), abs(imp)
        else:
            debe, haber = (imp, Decimal("0")) if imp > 0 else (Decimal("0"), -imp)
        out.append({"id_cuenta": l["id_cuenta"], "debe": debe, "haber": haber, "descripcion": l.get("descripcion")})
    return out, avisos


def generar(cur, id_auto, id_periodo, manuales: dict, usuario) -> dict:
    """Graba el asiento de la plantilla en borrador. Devuelve lo de
    asientos.grabar más los avisos."""
    p = leer(cur, id_auto)
    if not p:
        raise A.ErrorContable("No existe esa plantilla.")
    if not p["activo"]:
        raise A.ErrorContable(f"La plantilla «{p['nombre']}» está inactiva.")
    cur.execute("SELECT * FROM c_periodos WHERE id_periodo = %s", (id_periodo,))
    per = cur.fetchone()
    if not per:
        raise A.ErrorContable("Elegí el período.")
    bases = {l["id_cuenta_base"] for l in p["lineas"] if l["tipo_importe"] == "porcentaje" and l["id_cuenta_base"]}
    saldos = {}
    for b in bases:
        cur.execute("""SELECT COALESCE(SUM(d.debe - d.haber), 0) AS s FROM c_asiento_detalle d
                         JOIN c_asientos a ON a.id_asiento = d.id_asiento
                        WHERE a.estado = 'confirmado' AND a.id_periodo = %s AND d.id_cuenta = %s""",
                    (id_periodo, b))
        saldos[b] = cur.fetchone()["s"]
    filas, avisos = renglones(p["lineas"], saldos, manuales)
    cab = {"fecha": per["fecha_fin"], "descripcion": p["nombre"], "tipo": p["tipo_asiento"],
           "referencia": f"Plantilla {p['id_asiento_auto']}"}
    r = A.grabar(cur, cab, filas, usuario)
    return {**r, "avisos": avisos}
