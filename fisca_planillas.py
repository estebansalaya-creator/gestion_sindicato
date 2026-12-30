"""
fisca_planillas.py — Las planillas que acompañan al acta de fiscalización.

Las mismas que emite la fiscalización de gestion_adm (pedido del 28/12/2026):

    anexo_A            .xlsx  un renglón por período, con el formato del gremio
                              (fiscalizacion_aeda.anexo_bytes)
    anexo_nominativo   .pdf   la deuda abierta por afiliado y período
                              (acta_fiscalizacion.generar_anexo_bytes, allá en Word)
    anexo_B            .xlsx  una solapa por período: nómina, cobros y tramos de
                              interés (acta_anexos_excel.generar_anexo_b_bytes)
    nomina             .xlsx  un renglón por afiliado y período, para filtrar y sumar
                              (acta_anexos_excel.generar_nomina_bytes)
    detalle            .xlsx  la grilla «Deuda por período» de la pantalla

Salen con el acta (`fisca_acta.acta_descargar`) o solas, sin guardar ni numerar
nada (`fisca_acta.planillas_descargar`).

DE DÓNDE SALEN LOS NÚMEROS
  De los períodos del acta (los grabados o los que calcula `fisca_actas.calcular`)
  y de `fisca_actas.detalle_periodo`, lo mismo que muestra la pantalla: todas las
  planillas se arman sobre una sola lista (`reunir`) y suman el total del acta.
  Si el acta tiene el capital o los intereses cargados a mano (`ajustada`), las
  planillas siguen con lo calculado, como en gestion_adm, y el detalle y el anexo
  nominativo dicen además lo que determina el acta.

QUÉ CAMBIA CON RESPECTO A GESTION_ADM
  Allá se reclaman aportes y contribuciones de la obra social; acá un solo
  concepto, la cuota sindical: donde había dos columnas hay una. Y acá los cobros
  se conocen: en el ANEXO A, Ayp_pago y Ult_pago traen lo cobrado (allá van
  siempre en cero).
"""

from __future__ import annotations

import datetime
import io
import zipfile
from decimal import Decimal
from xml.sax.saxutils import escape

import fisca_intereses as FI
import institucion
from exportar import RE_CONTROL

CENT = Decimal("0.01")
#: Cómo dice «sin pago» el formato del ANEXO A.
SIN_PAGO = 19000101
SIN_DETALLE = "Sin detalle por afiliado en la liquidación"
MONEDA = "#,##0.00"
FECHA = "dd/mm/yyyy"


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def _per(p: str) -> str:
    return f"{p[:4]}-{p[4:]}"


def _aaaammdd(f) -> int:
    return int(f.strftime("%Y%m%d")) if f else SIN_PAGO


# ─────────────────────────────────────────────────────────────────────────────
# Los datos: una sola lista para todas las planillas
# ─────────────────────────────────────────────────────────────────────────────

def _afiliados(d: dict) -> list[dict]:
    """Los de la liquidación con cuota o remuneración, con lo pagado de cada uno.
    Si el período se reclama y no se puede abrir por afiliado, un renglón sin
    CUIL: las planillas tienen que sumar lo mismo que el acta."""
    p = d["p"]
    pagado = _d(p["pagado_termino"]) + _d(p["pagado_tarde"])
    interes = _d(p["interes_saldo"]) + _d(p["interes_pagos"])
    filas = [f for f in d["afiliados"] if _d(f["cuota"]) or _d(f["remuneracion"])]
    cuotas = sum((_d(f["cuota"]) for f in filas), Decimal("0"))
    if cuotas <= 0:
        return [{"cuil": "", "nombre": SIN_DETALLE, "remuneracion": Decimal("0"), "cuota": _d(p["liquidado"]),
                 "pago": pagado, "saldo": _d(p["saldo"]), "interes": interes, "total": _d(p["total"])}]
    out = [{"cuil": str(f["cuil"] or ""), "nombre": f["nombre"] or "", "remuneracion": _d(f["remuneracion"]),
            "cuota": _d(f["cuota"]), "saldo": _d(f["saldo"]), "interes": _d(f["interes"]),
            "total": _d(f["saldo"]) + _d(f["interes"])} for f in filas]
    if cuotas - _d(p["saldo"]) == pagado:
        for f in out:
            f["pago"] = f["cuota"] - f["saldo"]
    else:                          # la liquidación no es la suma de su detalle: lo pagado se reparte igual que el saldo
        for f in out:
            f["pago"] = (pagado * f["cuota"] / cuotas).quantize(CENT)
        max(out, key=lambda f: f["cuota"])["pago"] += pagado - sum((f["pago"] for f in out), Decimal("0"))
    return out


def _tramos(tasas: list, concepto: str, capital, desde, hasta, interes) -> list[dict]:
    """El interés ya calculado, abierto por tramo de tasa. El último tramo se
    lleva la diferencia de redondeo: la columna suma el interés del acta."""
    capital, interes = _d(capital), _d(interes)
    if interes <= 0:
        return []
    try:
        tramos = FI.tramos(tasas, desde, hasta)
    except ValueError:             # el acta es vieja y la tabla de tasas ya no la cubre: el interés grabado, sin abrir
        tramos = []
    if not tramos:
        return [{"concepto": concepto, "capital": capital, "desde": desde, "hasta": hasta, "dias": (hasta - desde).days,
                 "tasa": None, "resolucion": "", "coef": None, "interes": interes}]
    out, resto = [], interes
    for i, t in enumerate(tramos):
        monto = resto if i == len(tramos) - 1 else (capital * t["coef"]).quantize(CENT)
        resto -= monto
        out.append({"concepto": concepto, "capital": capital, "desde": t["desde"], "hasta": t["hasta"],
                    "dias": t["dias"], "tasa": t["tasa"], "resolucion": t["resolucion"] or "", "coef": t["coef"],
                    "interes": monto})
    return out


def reunir(detalles: list[dict], tasas: list, fecha_calculo: datetime.date) -> list[dict]:
    """`detalles`: lo que devuelve `fisca_actas.detalle_periodo` para cada período del acta."""
    out = []
    for d in detalles:
        p, venc = d["p"], d["p"]["vencimiento"]
        cobros = [{"fecha": c["fecha_cobro"], "numero": c.get("nro_recibo") or c.get("nro_orden") or str(c["id_orden"]),
                   "importe": _d(c["importe"]), "dias": max((c["fecha_cobro"] - venc).days, 0),
                   "interes": _d(c.get("interes"))}
                  for c in d["cobros"] if c["fecha_cobro"] and c["fecha_cobro"] <= fecha_calculo]
        cobros.sort(key=lambda c: c["fecha"])
        tramos = _tramos(tasas, "Saldo", p["saldo"], venc, fecha_calculo, p["interes_saldo"])
        for g in p.get("pagos") or []:
            tramos += _tramos(tasas, f"Cobro del {g['fecha_cobro']:%d/%m/%Y}", g["importe"], venc, g["fecha_cobro"],
                              g["interes"])
        out.append({
            "periodo": p["periodo"], "vencimiento": venc, "dias_mora": p["dias_mora"],
            "remuneracion": _d((d["liq"] or {}).get("remuneracion")), "liquidado": _d(p["liquidado"]),
            "pagado_termino": _d(p["pagado_termino"]), "pagado_tarde": _d(p["pagado_tarde"]),
            "pagado": _d(p["pagado_termino"]) + _d(p["pagado_tarde"]),
            "ult_pago": cobros[-1]["fecha"] if cobros else None,
            "saldo": _d(p["saldo"]), "interes_saldo": _d(p["interes_saldo"]), "interes_pagos": _d(p["interes_pagos"]),
            "interes": _d(p["interes_saldo"]) + _d(p["interes_pagos"]), "total": _d(p["total"]),
            "afiliados": _afiliados(d), "cobros": cobros, "tramos": tramos})
    return out


def _suma(filas: list[dict], campo: str) -> Decimal:
    return sum((_d(f[campo]) for f in filas), Decimal("0"))


def _personas(periodos: list[dict]) -> int:
    return len({f["cuil"] for p in periodos for f in p["afiliados"] if f["cuil"]})


def _encabezado(a: dict) -> str:
    """El renglón que identifica cada planilla."""
    partes = [f"Empleador: {a.get('razon_social') or ''}", f"CUIT {a['cuit']}"]
    if a.get("nro_acta"):
        partes.append(f"Acta N° {a['nro_acta']}" + (" (borrador: acta abierta)" if a.get("estado") == "abierta" else ""))
    else:
        partes.append("Sin acta")
    partes.append(f"Intereses al {a['fecha_calculo']:%d/%m/%Y}")
    return " — ".join(partes)


# ─────────────────────────────────────────────────────────────────────────────
# Excel
# ─────────────────────────────────────────────────────────────────────────────

def _poner(ws, fila: int, col: int, valor, formato: str | None = None, fuente=None):
    """Una celda. El texto va siempre como texto, aunque empiece con «=»."""
    if isinstance(valor, Decimal):
        valor = float(valor)
    c = ws.cell(row=fila, column=col)
    if isinstance(valor, str):
        c.value = RE_CONTROL.sub("", valor)
        c.data_type = "s"
    else:
        c.value = valor
    if formato:
        c.number_format = formato
    if fuente:
        c.font = fuente
    return c


def _grilla(ws, fila: int, titulo: str, columnas: list[tuple], filas: list[dict], totales: tuple = (),
            rotulo_total: str = "Totales") -> int:
    """Título, cabecera, renglones y totales. `columnas`: (rótulo, campo, ancho,
    formato). Devuelve la primera fila libre."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    negrita, azul = Font(bold=True), PatternFill("solid", fgColor="1C5A8F")
    _poner(ws, fila, 1, titulo, fuente=negrita)
    fila += 1
    for i, (rotulo, _campo, ancho, _fmt) in enumerate(columnas, 1):
        c = _poner(ws, fila, i, rotulo, fuente=Font(bold=True, color="FFFFFF"))
        c.fill = azul
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        dim = ws.column_dimensions[get_column_letter(i)]
        dim.width = max(ancho, dim.width if dim.customWidth else 0)
    for f in filas:
        fila += 1
        for i, (_rotulo, campo, _ancho, fmt) in enumerate(columnas, 1):
            _poner(ws, fila, i, f.get(campo), fmt)
    if totales and filas:
        fila += 1
        _poner(ws, fila, 1, rotulo_total, fuente=negrita)
        for i, (_rotulo, campo, _ancho, fmt) in enumerate(columnas, 1):
            if campo in totales:
                _poner(ws, fila, i, _suma(filas, campo), fmt, negrita)
    return fila + 1


def _resumen(ws, fila: int, renglones: list[tuple]) -> int:
    from openpyxl.styles import Font
    for rotulo, valor in renglones:
        _poner(ws, fila, 1, rotulo, fuente=Font(bold=True))
        formato = MONEDA if isinstance(valor, Decimal) else FECHA if isinstance(valor, datetime.date) else None
        c = _poner(ws, fila, 2, valor, formato)
        c.alignment = c.alignment.copy(horizontal="left")
        fila += 1
    return fila


def _bytes(wb) -> bytes:
    for ws in wb.worksheets:
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _libro():
    from openpyxl import Workbook
    from openpyxl.worksheet.properties import PageSetupProperties
    wb = Workbook()
    crear = wb.create_sheet

    def hoja(titulo):
        ws = crear(titulo)
        ws.sheet_properties.pageSetUpPr = PageSetupProperties()
        return ws
    wb.remove(wb.active)
    return wb, hoja


COLS_ANEXO_A = [("Cuit", 13, None), ("Periodo", 9, None), ("Fec_ven", 11, "0"), ("Ult_pago", 11, "0"),
                ("Rem_rapo", 17, MONEDA), ("Ayp_pago", 16, MONEDA), ("Tot_calc", 16, MONEDA), ("Deuda", 16, MONEDA),
                ("Int_gen", 16, MONEDA), ("Deudaact", 17, MONEDA)]


def anexo_a(a: dict, periodos: list[dict]) -> bytes:
    """La forma es la del gremio, columna por columna, para poder ponerla al lado
    de las que ya se emitieron. Deudaact y los totales van como fórmula, igual
    que en el original."""
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    wb, hoja = _libro()
    ws = hoja("ANEXO A")
    negrita = Font(bold=True)
    _poner(ws, 1, 1, f"{(institucion.obtener().get('nombre') or '').upper()} - ", fuente=negrita)
    _poner(ws, 2, 1, f"ACTA DE INSPECCION NRO:{a.get('nro_acta') or ''}"
                     + (" (BORRADOR)" if a.get("nro_acta") and a.get("estado") == "abierta" else ""))
    _poner(ws, 2, 10, "ANEXO A").alignment = Alignment(horizontal="right")
    _poner(ws, 3, 1, f"FECHA:{a['fecha_calculo']:%d/%m/%Y}")
    _poner(ws, 4, 1, f"RAZON SOCIAL :{a.get('razon_social') or ''}")
    _poner(ws, 5, 1, f"C.U.I.T. :{a['cuit']}")
    for i, (rotulo, ancho, _fmt) in enumerate(COLS_ANEXO_A, 1):
        _poner(ws, 7, i, rotulo, fuente=negrita)
        ws.column_dimensions[get_column_letter(i)].width = ancho
    fila = 8
    for p in periodos:
        valores = [int(a["cuit"]), int(p["periodo"]), _aaaammdd(p["vencimiento"]), _aaaammdd(p["ult_pago"]),
                   p["remuneracion"], p["pagado"], p["liquidado"], p["saldo"], p["interes"]]
        for i, v in enumerate(valores, 1):
            _poner(ws, fila, i, v, COLS_ANEXO_A[i - 1][2])
        ws.cell(row=fila, column=10, value=f"=I{fila}+H{fila}").number_format = MONEDA
        fila += 1
    _poner(ws, fila, 1, f"Totales Periodos Calculados {periodos[0]['periodo']} al {periodos[-1]['periodo']}", fuente=negrita)
    for i in range(5, 11):
        letra = get_column_letter(i)
        c = ws.cell(row=fila, column=i, value=f"=I{fila}+H{fila}" if i == 10 else f"=SUM({letra}8:{letra}{fila - 1})")
        c.number_format, c.font = MONEDA, negrita
    _poner(ws, fila + 4, 2, "FIRMA EMPRESA")
    _poner(ws, fila + 4, 7, "FIRMA INSPECCION")
    return _bytes(wb)


COLS_B_NOMINA = [("CUIL", "cuil", 24, None), ("Afiliado", "nombre", 36, None), ("Remuneración", "remuneracion", 17, MONEDA),
                 ("Cuota sindical", "cuota", 15, MONEDA), ("Pago", "pago", 15, MONEDA), ("Deuda", "saldo", 15, MONEDA),
                 ("Intereses", "interes", 15, MONEDA), ("Deuda actual", "total", 16, MONEDA)]
COLS_B_COBROS = [("Fecha", "fecha", 24, FECHA), ("Recibo / orden", "numero", 36, None), ("Importe", "importe", 17, MONEDA),
                 ("Días de mora", "dias", 15, "0"), ("Interés", "interes", 15, MONEDA)]
COLS_B_TRAMOS = [("Sobre", "concepto", 24, None), ("Resolución", "resolucion", 36, None), ("Capital", "capital", 17, MONEDA),
                 ("Desde", "desde", 15, FECHA), ("Hasta", "hasta", 15, FECHA), ("Días", "dias", 15, "0"),
                 ("Tasa mensual %", "tasa", 15, "0.00"), ("Coeficiente", "coef", 16, "0.0000000"),
                 ("Interés", "interes", 16, MONEDA)]


def anexo_b(a: dict, periodos: list[dict]) -> bytes:
    """Una solapa por período: quiénes, qué se cobró y cómo se compuso el interés."""
    from openpyxl.styles import Font
    wb, hoja = _libro()
    for p in periodos:
        ws = hoja(f"Periodo {p['periodo']}")
        _poner(ws, 1, 1, _encabezado(a), fuente=Font(bold=True))
        fila = _grilla(ws, 3, f"Nómina del período {_per(p['periodo'])}", COLS_B_NOMINA, p["afiliados"],
                       ("remuneracion", "cuota", "pago", "saldo", "interes", "total")) + 1
        resumen = [("Vencimiento", p["vencimiento"]), ("Días de mora", p["dias_mora"]),
                   ("Afiliados", sum(1 for f in p["afiliados"] if f["cuil"])), ("Liquidado", p["liquidado"])]
        falta = p["liquidado"] - _suma(p["afiliados"], "cuota")
        if abs(falta) >= CENT:
            resumen.append(("Liquidado sin detalle por afiliado", falta))
        resumen += [("Pagado", p["pagado"]), ("Deuda del período", p["saldo"]), ("Interés resarcitorio", p["interes"]),
                    ("Total con interés", p["total"])]
        fila = _resumen(ws, fila, resumen) + 1
        fila = _grilla(ws, fila, f"Detalle de pagos del período {_per(p['periodo'])}"
                       + ("" if p["cobros"] else ": sin pagos"), COLS_B_COBROS, p["cobros"], ("importe", "interes")) + 1
        _grilla(ws, fila, f"Detalle de intereses del período {_per(p['periodo'])}", COLS_B_TRAMOS, p["tramos"], ("interes",))
    return _bytes(wb)


COLS_NOMINA = [("Período", "periodo", 11, None), ("Vencimiento", "vencimiento", 13, FECHA), ("CUIL", "cuil", 14, None),
               ("Afiliado", "nombre", 36, None), ("Remuneración", "remuneracion", 17, MONEDA),
               ("Cuota sindical", "cuota", 15, MONEDA), ("Pago", "pago", 15, MONEDA), ("Deuda", "saldo", 15, MONEDA),
               ("Coef. interés", "coef", 13, "0.0000000"), ("Intereses", "interes", 15, MONEDA),
               ("Deuda actual", "total", 16, MONEDA), ("Alícuota", "alicuota", 10, "0.00%")]


def nomina(a: dict, periodos: list[dict]) -> bytes:
    """Un renglón por afiliado y período. El coeficiente y la alícuota son los
    efectivos (interés ÷ deuda, cuota ÷ remuneración): se ve lo que se aplicó."""
    filas = [dict(f, periodo=_per(p["periodo"]), vencimiento=p["vencimiento"],
                  coef=f["interes"] / f["saldo"] if f["saldo"] else None,
                  alicuota=f["cuota"] / f["remuneracion"] if f["remuneracion"] else None)
             for p in periodos for f in p["afiliados"]]
    wb, hoja = _libro()
    ws = hoja("Nómina")
    _grilla(ws, 1, _encabezado(a), COLS_NOMINA, filas, ("remuneracion", "cuota", "pago", "saldo", "interes", "total"))
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:L{len(filas) + 2}"
    ws.print_title_rows = "2:2"
    return _bytes(wb)


COLS_DETALLE = [("Período", "periodo", 24, None), ("Vencimiento", "vencimiento", 14, FECHA), ("Afiliados", "n", 11, "0"),
                ("Remuneración", "remuneracion", 17, MONEDA), ("Liquidado", "liquidado", 15, MONEDA),
                ("Pagado en término", "pagado_termino", 15, MONEDA), ("Pagado tarde", "pagado_tarde", 15, MONEDA),
                ("Último pago", "ult_pago", 13, FECHA), ("Saldo", "saldo", 15, MONEDA), ("Días de mora", "dias_mora", 10, "0"),
                ("Interés del saldo", "interes_saldo", 15, MONEDA), ("Interés de pagos tarde", "interes_pagos", 15, MONEDA),
                ("Total", "total", 16, MONEDA)]


def detalle(a: dict, periodos: list[dict], afuera: list[dict] = ()) -> bytes:
    """La grilla de la pantalla. `afuera`: los períodos que no entran por estar en un acta cerrada."""
    filas = [dict(p, periodo=_per(p["periodo"]), n=sum(1 for f in p["afiliados"] if f["cuil"])) for p in periodos]
    wb, hoja = _libro()
    ws = hoja("Deuda por período")
    fila = _grilla(ws, 1, _encabezado(a), COLS_DETALLE, filas,
                   ("remuneracion", "liquidado", "pagado_termino", "pagado_tarde", "saldo", "interes_saldo",
                    "interes_pagos", "total")) + 1
    resumen = [("Períodos", len(periodos)), ("Afiliados", _personas(periodos)), ("Deuda", _suma(periodos, "saldo")),
               ("Intereses", _suma(periodos, "interes")), ("Total", _suma(periodos, "total"))]
    if a.get("ajustada"):
        resumen += [("Deuda de capital determinada en el acta", _d(a["deuda"])),
                    ("Intereses determinados en el acta", _d(a["interes_saldo"]) + _d(a["interes_pagos"])),
                    ("Total determinado en el acta", _d(a["total"]))]
    if afuera:
        resumen.append(("No incluye", ", ".join(f"{_per(x['periodo'])} (acta {x['nro_acta']})" for x in afuera)))
    _resumen(ws, fila, resumen)
    ws.freeze_panes = "B3"
    return _bytes(wb)


# ─────────────────────────────────────────────────────────────────────────────
# El anexo nominativo (PDF, como el acta)
# ─────────────────────────────────────────────────────────────────────────────

def anexo_nominativo(a: dict, periodos: list[dict]) -> bytes:
    import pagos_pdf as P
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
    nro = a.get("nro_acta")
    doc = P._Doc("Anexo nominativo", nro or "Sin acta",
                 "BORRADOR — acta abierta" if nro and a.get("estado") == "abierta" else None)
    doc.datos("EMPLEADOR", [("Razón social", escape(a.get("razon_social") or "")), ("CUIT", P._cuit(a["cuit"])),
                            ("Fecha del acta", P._fecha(a.get("fecha_acta")) if nro else ""),
                            ("Intereses al", P._fecha(a["fecha_calculo"]))])
    doc.story.append(doc.P("DETERMINACIÓN DE LA DEUDA POR AFILIADO", fontSize=8, textColor=doc.MUTED,
                           fontName="Helvetica-Bold", spaceAfter=3))
    # Texto suelto y no un Paragraph por celda: con miles de renglones, el armado pasa de segundos a minutos.
    chico = doc.sty("n", fontSize=7.5, leading=9)
    data = [["Período", "Vence", "Días", "CUIL", "Apellido y nombres", "Remuneración", "Cuota", "Pagado", "Deuda",
             "Interés", "Total"]]
    for p in periodos:
        for f in p["afiliados"]:
            nombre = RE_CONTROL.sub("", f["nombre"])
            data.append([f"{p['periodo'][4:]}/{p['periodo'][:4]}", P._fecha(p["vencimiento"]), str(p["dias_mora"]),
                         f["cuil"] or "—", nombre if len(nombre) <= 30 else Paragraph(escape(nombre), chico)]
                        + [P._pesos(f[k]) for k in ("remuneracion", "cuota", "pago", "saldo", "interes", "total")])
    todos = [f for p in periodos for f in p["afiliados"]]
    data.append(["Totales", "", "", "", f"{_personas(periodos)} afiliado(s) · {len(periodos)} período(s)"]
                + [P._pesos(_suma(todos, k)) for k in ("remuneracion", "cuota", "pago", "saldo", "interes", "total")])
    t = Table(data, colWidths=[x * cm for x in (1.5, 1.8, 1.0, 2.2, 5.4, 2.6, 2.2, 2.2, 2.2, 2.2, 2.4)], repeatRows=1)
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Helvetica", 7.5), ("LEADING", (0, 0), (-1, -1), 9),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.5), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 7.5),
        ("BACKGROUND", (0, 0), (-1, 0), doc.NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), doc.c.white),
        ("BACKGROUND", (0, -1), (-1, -1), doc.GRAY), ("LINEABOVE", (0, -1), (-1, -1), 1, doc.NAVY),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, doc.BORDER), ("ALIGN", (5, 0), (-1, -1), "RIGHT"),
        ("ALIGN", (2, 0), (2, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    doc.story += [t, Spacer(1, 8)]
    nota = ("La cuota surge de la liquidación de cada período. La deuda y el interés de cada período se reparten entre los "
            "afiliados en proporción a su cuota; el interés es el resarcitorio de ARCA (art. 37 de la Ley 11.683). ")
    nota += (f"El presente anexo forma parte integrante del acta {escape(nro)}." if nro
             else "Planilla informativa: se emite sin acta de fiscalización.")
    if a.get("ajustada"):
        nota += (f" El acta determina una deuda de capital de {P._pesos(a['deuda'])} e intereses por "
                 f"{P._pesos(_d(a['interes_saldo']) + _d(a['interes_pagos']))}: total {P._pesos(a['total'])}.")
    doc.story.append(doc.P(nota, fontSize=7, leading=9, textColor=doc.MUTED))
    if nro:
        doc.story.append(Spacer(1, 1.2 * cm))
        f = Table([["", "", ""], [doc.P("Firma del fiscalizador", alignment=1), "",
                                  doc.P("Firma y aclaración por el empleador", alignment=1)]],
                  colWidths=[8 * cm, 6 * cm, 8 * cm], rowHeights=[1.0 * cm, None])
        f.setStyle(TableStyle([("LINEABOVE", (0, 1), (0, 1), 0.6, doc.MUTED), ("LINEABOVE", (2, 1), (2, 1), 0.6, doc.MUTED)]))
        doc.story.append(f)
    return doc.pdf(f"Anexo nominativo {nro or 'CUIT ' + a['cuit']}", apaisado=True).getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# El ZIP
# ─────────────────────────────────────────────────────────────────────────────

def archivos(a: dict, periodos: list[dict], afuera: list[dict] = ()) -> list[tuple[str, bytes]]:
    """(nombre, contenido) de cada planilla. Si una no se puede armar, falla
    todo: un ZIP al que le falta un anexo no se nota hasta que lo recibe el empleador."""
    suf = a.get("nro_acta") or f"CUIT_{a['cuit']}"
    return [(f"anexo_A_{suf}.xlsx", anexo_a(a, periodos)),
            (f"anexo_nominativo_{suf}.pdf", anexo_nominativo(a, periodos)),
            (f"anexo_B_{suf}.xlsx", anexo_b(a, periodos)),
            (f"nomina_{suf}.xlsx", nomina(a, periodos)),
            (f"detalle_{suf}.xlsx", detalle(a, periodos, afuera))]


def comprimir(lista: list[tuple[str, bytes]]) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, contenido in lista:
            z.writestr(nombre, contenido)
    buf.seek(0)
    return buf
