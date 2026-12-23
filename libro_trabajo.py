"""
libro_trabajo.py — Los asientos que generarían los pagos: las reglas, sin Flask.

Pedido del 23/12/2026, junto con la imputación de cheques propios. Es la parte
de pagos de `gestion_adm/libro_trabajo.py`. La pantalla es
contabilidad_libro_trabajo.py.

ES UNA VISTA: no escribe en `c_asientos`. Se calcula cada vez desde los pagos,
así que repetirlo no duplica nada y corregir una imputación cambia el asiento.

    OP  pago                DEBE lo que cancela · HABER fondos, cheques propios y retenciones
    DC  débito de un cheque DEBE cheques propios · HABER banco, con la fecha del extracto

DE DÓNDE SALE CADA CUENTA
    proveedor   liquidación → rubro de pasivo
    concepto    concepto de gasto, o motivo de ingreso si el renglón es de ingreso
    anticipo    la imputación elegida en la orden (pago_imputaciones_config)
    reintegro   concepto de gasto de cada renglón de la solicitud (es gasto: no devengó antes)
    fondos      la cuenta de fondos del instrumento
    retención   pago_imputaciones_config, clase «retencion» y su impuesto
    cheque      pago_imputaciones_config, clase «cheque_propio»; sin ella, la del banco

LO QUE YA ESTÁ EN EL DIARIO NO SE REPITE. importar_aeda_asientos.py trae los
asientos de AEDA con referencia «OP 12156», que es el pago AEDA-PG-12156: esos
pagos se saltean y se informa cuántos son.

LO QUE NO SE PUEDE IMPUTAR SE INFORMA en `avisos`, con el motivo, y no sale.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from numeracion import sql_nro_orden_visible

CERO = Decimal("0.00")
CENT = Decimal("0.01")

#: Desde qué fecha de pago los cheques van a su cuenta y su débito genera
#: asiento (igual que en gestion_adm). Las dos puntas usan la misma: con una
#: sola, el banco se acreditaría dos veces o ninguna.
CHEQUES_DESDE = datetime.date(2026, 12, 1)

CIRCUITOS = {"OP": "Pagos", "DC": "Débito de cheques propios"}


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def _fecha(v):
    return v.date() if isinstance(v, datetime.datetime) else v


class Asiento:
    """Un asiento calculado. `ref` («OP», id del pago) dice de dónde salió."""

    def __init__(self, tipo, id_ref, fecha, detalle):
        self.tipo, self.id_ref, self.fecha, self.detalle = tipo, id_ref, _fecha(fecha), detalle
        self.renglones: list[dict] = []

    def linea(self, codigo, nombre, debe=CERO, haber=CERO, item=None):
        debe, haber = _d(debe), _d(haber)
        if debe or haber:
            self.renglones.append({"codigo": codigo, "nombre": nombre, "item": (item or "").strip() or nombre,
                                   "debe": debe, "haber": haber})

    @property
    def total_debe(self):
        return sum((r["debe"] for r in self.renglones), CERO)

    @property
    def total_haber(self):
        return sum((r["haber"] for r in self.renglones), CERO)

    @property
    def diferencia(self):
        return self.total_debe - self.total_haber

    @property
    def cuadra(self):
        return abs(self.diferencia) < CENT

    @property
    def id(self):
        """El Id del archivo externo: agrupa los renglones y no se repite entre circuitos."""
        return {"OP": 2, "DC": 7}[self.tipo] * 10_000_000 + self.id_ref


# ─────────────────────────────────────────────────────────────────────────────
# Consultas: una por dato para todo el rango, no una por pago
# ─────────────────────────────────────────────────────────────────────────────

_RANGO = "p.fecha_pago BETWEEN %s AND %s AND p.estado <> 'anulado' AND p.fecha_anulacion IS NULL"

SQL_PAGOS = f"""
    SELECT p.id, p.fecha_pago AS fecha, p.id_orden, o.clase, {sql_nro_orden_visible('o')} AS nro_orden,
           p.nro_pago,
           (SELECT COUNT(*) FROM pago_pagos p2 WHERE p2.id_orden = p.id_orden AND p2.estado <> 'anulado'
               AND p2.fecha_anulacion IS NULL) AS pagos_orden,
           (p.nro_pago LIKE 'AEDA-PG-%%' AND EXISTS (
               SELECT 1 FROM c_asientos a WHERE a.origen = 'aeda' AND a.estado <> 'anulado'
                  AND a.referencia = CONCAT('OP ', SUBSTRING(p.nro_pago, 9)))) AS en_diario
      FROM pago_pagos p JOIN pago_ordenes o ON o.id = p.id_orden
     WHERE {_RANGO} ORDER BY p.fecha_pago, p.id"""

#: Un renglón por cosa que cancela la orden. LEFT JOIN a la cuenta: lo que no
#: la tiene se informa, no desaparece.
SQL_CONTRAPARTIDA = f"""
    SELECT p.id AS id_pago, pc.codigo, pc.nombre, d.importe, e.razon_social_emisor AS quien,
           e.razon_social_emisor AS item, CONCAT('rubro de pasivo de ', COALESCE(e.nro_expediente, d.id)) AS origen
      FROM pago_pagos p JOIN pago_ordenes_detalle d ON d.id_orden = p.id_orden
      LEFT JOIN me_expedientes e ON e.id = d.id_expediente
      LEFT JOIN c_pasivo_liquidacion l ON l.id = d.id_liquidacion
      LEFT JOIN c_rubros_de_pasivo r ON r.id = l.id_rubro_pasivo
      LEFT JOIN c_plan_de_cuentas pc ON pc.id_cuenta = r.c_plan_de_cuentasId
     WHERE {_RANGO}
    UNION ALL
    SELECT p.id, pc.codigo, pc.nombre, cd.importe, NULL, COALESCE(g.descripcion, mi.descripcion),
           CONCAT('concepto ', COALESCE(g.descripcion, mi.descripcion, cd.descripcion, ''))
      FROM pago_pagos p JOIN pago_ordenes_concepto_det cd ON cd.id_orden = p.id_orden
      LEFT JOIN c_concepto_de_gastos g ON g.id = cd.id_concepto_gasto
      LEFT JOIN c_motivos_de_ingreso mi ON mi.id = cd.id_motivo_ingreso
      LEFT JOIN c_plan_de_cuentas pc ON pc.id_cuenta = COALESCE(g.c_plan_de_cuentasId, mi.c_plan_de_cuentasId)
     WHERE {_RANGO}
    UNION ALL
    SELECT p.id, pc.codigo, pc.nombre, ad.importe, pv.razon_social, pv.razon_social, 'imputación del anticipo'
      FROM pago_pagos p JOIN pago_ordenes_anticipo_det ad ON ad.id_orden = p.id_orden
      LEFT JOIN c_proveedores pv ON pv.id = ad.id_proveedor
      LEFT JOIN pago_imputaciones_config ic ON ic.id = ad.id_imputacion
      LEFT JOIN c_plan_de_cuentas pc ON pc.id_cuenta = ic.id_cuenta_debe
     WHERE {_RANGO}
    UNION ALL
    SELECT p.id, pc.codigo, pc.nombre, COALESCE(x.importe_aprobado, x.importe_solicitado), rd.nombre, rd.nombre,
           CONCAT('concepto ', COALESCE(g.descripcion, ''))
      FROM pago_pagos p JOIN pago_ordenes_reintegro_det rd ON rd.id_orden = p.id_orden
      JOIN c_reintegro_afiliados_detalle x ON x.id_reintegro = rd.id_reintegro
      LEFT JOIN c_concepto_de_gastos g ON g.id = x.id_concepto_gasto
      LEFT JOIN c_plan_de_cuentas pc ON pc.id_cuenta = g.c_plan_de_cuentasId
     WHERE {_RANGO}"""

SQL_INSTRUMENTOS = f"""
    SELECT i.id, i.id_pago, i.tipo_instrumento AS tipo, i.importe, i.nro_cheque, i.fecha_cheque,
           cf.nombre AS cuenta, pc.codigo, pc.nombre
      FROM pago_pagos p JOIN pago_pagos_instrumentos i ON i.id_pago = p.id
      LEFT JOIN c_cuentas_de_fondos cf ON cf.id = i.id_cuenta_fondos
      LEFT JOIN c_plan_de_cuentas pc ON pc.id_cuenta = cf.c_plan_de_cuentasId
     WHERE {_RANGO} ORDER BY i.id_pago, i.fecha_cheque, i.id"""

SQL_RETENCIONES = f"""
    SELECT r.id_pago, r.tipo, SUM(r.importe) AS importe, pc.codigo, pc.nombre
      FROM pago_pagos p JOIN pago_retenciones r ON r.id_pago = p.id AND COALESCE(r.anulado, 0) = 0
      LEFT JOIN pago_imputaciones_config ic ON ic.clase = 'retencion' AND ic.subtipo = r.tipo AND ic.activo = 1
      LEFT JOIN c_plan_de_cuentas pc ON pc.id_cuenta = ic.id_cuenta_haber
     WHERE {_RANGO} GROUP BY r.id_pago, r.tipo, pc.codigo, pc.nombre"""

SQL_CUENTA_CHEQUES = """
    SELECT DISTINCT pc.codigo, pc.nombre
      FROM pago_imputaciones_config ic JOIN c_plan_de_cuentas pc ON pc.id_cuenta = ic.id_cuenta_haber
     WHERE ic.clase = 'cheque_propio' AND ic.activo = 1"""

#: El cheque debitado: su renglón del lado libro (uno por cheque) está en un
#: grupo de la conciliación; la fecha es la del extracto. Como Cheques Emitidos.
SQL_DEBITOS = f"""
    SELECT dc.id, dc.cheque_numero AS nro_cheque, dc.importe_debito AS importe,
           COALESCE(dc.fecha_emision, mf.fecha) AS fecha_cheque, {sql_nro_orden_visible('o')} AS nro_orden,
           p.id AS id_pago, pc.codigo, pc.nombre, MIN(e.fecham) AS fecha_debito,
           (SELECT GROUP_CONCAT(DISTINCT x.q SEPARATOR ' / ') FROM (
                SELECT d.id_orden, me.razon_social_emisor AS q FROM pago_ordenes_detalle d
                  JOIN me_expedientes me ON me.id = d.id_expediente
                UNION SELECT ad.id_orden, pv.razon_social FROM pago_ordenes_anticipo_det ad
                  JOIN c_proveedores pv ON pv.id = ad.id_proveedor
                UNION SELECT rd.id_orden, rd.nombre FROM pago_ordenes_reintegro_det rd
                UNION SELECT cd.id_orden, g.descripcion FROM pago_ordenes_concepto_det cd
                  JOIN c_concepto_de_gastos g ON g.id = cd.id_concepto_gasto) x
             WHERE x.id_orden = o.id) AS quien
      FROM pago_pagos p
      JOIN pago_ordenes o ON o.id = p.id_orden
      JOIN c_movimientos_de_fondos mf ON mf.pago_pagosId = p.id AND mf.fecha_anulacion IS NULL
      JOIN c_debitos_creditos_bancarios dc ON dc.c_movimientos_de_fondosId = mf.id
           AND dc.tipo_instrumento = 'cheque' AND COALESCE(dc.estado, '') <> 'anulado'
      JOIN conciliacion_comprobantes cc ON cc.id_debito_credito = dc.id
      JOIN conciliacion_items ci ON ci.id_grupo = cc.id_grupo AND ci.estado = 'conciliado'
      JOIN c_extractos_bancarios e ON e.id = ci.id_extracto
      LEFT JOIN c_cuentas_de_fondos cf ON cf.id = mf.c_cuentas_de_fondosId
      LEFT JOIN c_plan_de_cuentas pc ON pc.id_cuenta = cf.c_plan_de_cuentasId
     WHERE p.fecha_pago >= %s AND p.estado <> 'anulado' AND p.fecha_anulacion IS NULL
     GROUP BY dc.id, dc.cheque_numero, dc.importe_debito, dc.fecha_emision, mf.fecha, o.nro_origen, o.nro_orden,
              o.id, p.id, pc.codigo, pc.nombre
    HAVING MIN(e.fecham) BETWEEN %s AND %s
     ORDER BY fecha_debito, dc.id"""


# ─────────────────────────────────────────────────────────────────────────────
# Armado
# ─────────────────────────────────────────────────────────────────────────────

def item_cheque(nro, vencimiento, quien) -> str:
    """«Ch11896043 Vto 31/12/2026- PROVEEDOR». El número y el vencimiento van
    adelante: el archivo externo corta el texto a lo ancho."""
    t = f"Ch{str(nro or '').strip()}"
    if vencimiento:
        t += f" Vto {vencimiento:%d/%m/%Y}"
    return f"{t}- {quien}" if quien else t


def _por_pago(filas) -> dict[int, list[dict]]:
    d: dict[int, list[dict]] = {}
    for f in filas:
        d.setdefault(f["id_pago"], []).append(f)
    return d


def _unico(valores) -> str | None:
    """El valor si es uno solo: nombrar a uno de tres es peor que a ninguno."""
    v = {(x or "").strip() for x in valores} - {""}
    return next(iter(v)) if len(v) == 1 else None


def agrupar(filas) -> list[dict]:
    """Suma por cuenta, con el detalle si todos los renglones dicen lo mismo."""
    g: dict[str, dict] = {}
    for f in filas:
        x = g.setdefault(f["codigo"], {"codigo": f["codigo"], "nombre": f["nombre"], "importe": CERO, "items": []})
        x["importe"] += _d(f["importe"])
        x["items"].append(f.get("item"))
    return [{**x, "item": _unico(x["items"])} for x in g.values()]


def repartir(cuentas: list[dict], bruto: Decimal) -> list[dict]:
    """Una orden pagada en varias veces: cada pago cancela su bruto, en
    proporción a cada cuenta; la última se queda con el redondeo."""
    total = sum((x["importe"] for x in cuentas), CERO)
    if not total or total == bruto:
        return cuentas
    out, van = [], CERO
    for n, x in enumerate(cuentas, 1):
        imp = bruto - van if n == len(cuentas) else (x["importe"] * bruto / total).quantize(CENT)
        van += imp
        out.append({**x, "importe": imp})
    return out


def _motivo_cuentas(ctas) -> str:
    return f"hay {len(ctas)} imputaciones activas de Cheques propios con cuentas distintas"


def armar_pago(p, contra, instrumentos, rets, ctas_cheques) -> tuple[Asiento | None, str | None]:
    """El asiento de un pago, o el motivo por el que no se puede."""
    faltan = sorted({x["origen"] for x in contra if not x["codigo"]})
    faltan += sorted({f"cuenta de fondos {x['cuenta'] or ''}".strip() for x in instrumentos if not x["codigo"]})
    faltan += sorted({f"retención {x['tipo']}" for x in rets if not x["codigo"]})
    if faltan:
        return None, "sin cuenta contable: " + ", ".join(faltan)
    if not contra:
        return None, "la orden no tiene renglones para imputar"
    if not instrumentos:
        return None, "sin instrumentos: no se sabe de qué cuenta salió"
    cheques = [x for x in instrumentos if x["tipo"] == "cheque"]
    rige = _fecha(p["fecha"]) >= CHEQUES_DESDE
    if cheques and rige and len(ctas_cheques) > 1:
        return None, _motivo_cuentas(ctas_cheques)

    debe = agrupar(contra)
    if (p.get("pagos_orden") or 1) > 1:
        debe = repartir(debe, sum((_d(x["importe"]) for x in instrumentos + rets), CERO))
    quien = _unico(x.get("quien") or x.get("item") for x in contra)

    a = Asiento("OP", p["id"], p["fecha"], f"OP {p['nro_orden'] or p['nro_pago']}")
    for x in debe:
        a.linea(x["codigo"], x["nombre"], debe=x["importe"], item=x["item"] or quien)
    for x in agrupar([x for x in instrumentos if x["tipo"] != "cheque"]):
        a.linea(x["codigo"], x["nombre"], haber=x["importe"], item=f"Db- {quien}" if quien else "Db")
    for x in cheques:
        cta = ctas_cheques[0] if ctas_cheques and rige else x
        a.linea(cta["codigo"], cta["nombre"], haber=x["importe"],
                item=item_cheque(x["nro_cheque"], x["fecha_cheque"], quien))
    for x in rets:
        a.linea(x["codigo"], x["nombre"], haber=x["importe"], item=f"Ret. {(x['tipo'] or '').title()}")
    return a, None


def armar_debito(x, cta) -> Asiento:
    item = item_cheque(x["nro_cheque"], x["fecha_cheque"], x["quien"])
    a = Asiento("DC", x["id"], x["fecha_debito"], f"Débito cheque {x['nro_cheque'] or ''} - OP {x['nro_orden']}")
    a.linea(cta["codigo"], cta["nombre"], debe=x["importe"], item=item)
    a.linea(x["codigo"], x["nombre"], haber=x["importe"], item=item)
    return a


def derivar(cur, desde: datetime.date, hasta: datetime.date) -> dict:
    """{asientos, avisos, resumen, en_diario} del rango."""
    r = (desde, hasta)
    cur.execute(SQL_CUENTA_CHEQUES)
    ctas = list(cur.fetchall())
    cur.execute(SQL_PAGOS, r)
    pagos = list(cur.fetchall())
    cur.execute(SQL_CONTRAPARTIDA, r * 4)
    contra = _por_pago(cur.fetchall())
    cur.execute(SQL_INSTRUMENTOS, r)
    instr = _por_pago(cur.fetchall())
    cur.execute(SQL_RETENCIONES, r)
    rets = _por_pago(cur.fetchall())

    asientos, avisos = [], []
    for p in pagos:
        if p["en_diario"]:
            continue
        a, motivo = armar_pago(p, contra.get(p["id"], []), instr.get(p["id"], []), rets.get(p["id"], []), ctas)
        if a:
            asientos.append(a)
        else:
            avisos.append({"tipo": "OP", "fecha": _fecha(p["fecha"]), "detalle": f"OP {p['nro_orden'] or p['nro_pago']}",
                           "id_orden": p["id_orden"], "motivo": motivo})

    # Sin la cuenta de cheques el pago ya acreditó el banco: el débito no agrega nada.
    if ctas:
        cur.execute(SQL_DEBITOS, (CHEQUES_DESDE,) + r)
        for x in cur.fetchall():
            motivo = _motivo_cuentas(ctas) if len(ctas) > 1 else None if x["codigo"] else \
                "la cuenta de fondos no tiene cuenta contable"
            if motivo:
                avisos.append({"tipo": "DC", "fecha": _fecha(x["fecha_debito"]), "id_orden": None, "motivo": motivo,
                               "detalle": f"Débito cheque {x['nro_cheque']}"})
            else:
                asientos.append(armar_debito(x, ctas[0]))

    asientos.sort(key=lambda a: (a.fecha, a.tipo, a.id_ref))
    resumen = []
    for t, nombre in CIRCUITOS.items():
        de = [a for a in asientos if a.tipo == t]
        resumen.append({"tipo": t, "nombre": nombre, "asientos": len(de),
                        "importe": sum((a.total_debe for a in de), CERO),
                        "avisos": sum(1 for v in avisos if v["tipo"] == t)})
    return {"asientos": asientos, "avisos": avisos, "resumen": resumen,
            "en_diario": sum(1 for p in pagos if p["en_diario"])}


def filas_externo(asientos) -> list[dict]:
    """Los renglones como los pide exportar_contable_externo.construir_libro."""
    return [{"id": a.id, "fecha": a.fecha, "detalle": a.detalle, "cuenta_codigo": r["codigo"], "detitem": r["item"],
             "debe": r["debe"], "haber": r["haber"]} for a in asientos for r in a.renglones]
