"""
balances.py — Libro Mayor, Balance de Sumas y Saldos, Estado de Resultados y
Balance General: las cuentas, sin Flask.

Lo usan las pantallas de contabilidad_informes.py y el cierre del ejercicio
(asientos.cerrar_ejercicio guarda el Balance General en c_balance_general).
Portado de gestion_adm/contable.py (mayor, balance_sumas_saldos,
balance_general, estado_resultados y sus exportaciones), con estas reglas:

SOLO LOS CONFIRMADOS
- Borradores y anulados no suman en ningún informe (como en gestion_adm). El
  anulado conserva sus renglones: se ve en el Diario, no en los saldos.

LOS SALDOS QUE VIENEN DE ANTES
- En gestion_adm el saldo anterior del Mayor sumaba todo lo previo sin mirar
  el ejercicio, y el Balance General solo lo del ejercicio. Con lo de AEDA eso
  no cierra: AEDA tiene un único ejercicio desde 10/2023 y el importador lo
  repartió en ejercicios por año calendario, SIN asientos de apertura ni de
  cierre. Un banco al 1/1/2026 tiene que traer lo de 2023 a 2025.
- Por eso, para las cuentas PATRIMONIALES (clases 1, 2 y 3) el saldo se
  acumula desde el inicio del último ejercicio que tiene un asiento de
  APERTURA confirmado (que trae los saldos de antes); si ninguno lo tiene,
  desde el primer asiento. Para las de RESULTADO (4 y 5), desde el inicio del
  ejercicio: se reinician cada año.
- Lo que ganaron o perdieron los ejercicios anteriores sin asiento de cierre
  (refundición) sigue en las cuentas de resultado de esos años. El Balance
  General y el de Sumas y Saldos lo muestran en un renglón propio,
  «Resultados de ejercicios anteriores sin asiento de cierre», para que el
  balance cierre. Con apertura y cierre cargados, ese renglón da cero y no sale.

ESTADO DE RESULTADOS
- Ingresos = haber − debe; egresos = debe − haber, agrupados por rubro (el
  título de nivel 2 de cada cuenta: 4-1 VENTAS, 5-4 GASTOS FINANCIEROS…; las
  de EGRESOS que cuelgan directo de la clase van como «Egresos»). No cuenta
  los asientos de tipo CIERRE: la refundición deja las cuentas de resultado
  en cero y el estado mostraría un resultado nulo.

BALANCE GENERAL
- Activo y pasivo corriente / no corriente según la marca de la cuenta
  (c_plan_de_cuentas.corriente); patrimonio neto; el resultado del ejercicio
  hasta la fecha de corte (acá sí con los asientos de cierre: después de la
  refundición el resultado ya está en patrimonio). Activo = pasivo + PN +
  resultados; si no da, se muestra la diferencia.
"""

from __future__ import annotations

import datetime
from collections import OrderedDict
from decimal import Decimal

CERO = Decimal("0.00")
PATRIMONIALES = (1, 2, 3)
RESULTADO = (4, 5)
SECCIONES = OrderedDict([
    ("activo_corriente", "Activo corriente"),
    ("activo_no_corriente", "Activo no corriente"),
    ("pasivo_corriente", "Pasivo corriente"),
    ("pasivo_no_corriente", "Pasivo no corriente"),
    ("patrimonio", "Patrimonio neto"),
    ("resultado_ejercicio", "Resultados"),
])
RENGLON_ANTERIORES = "Resultados de ejercicios anteriores sin asiento de cierre"


def _d(v) -> Decimal:
    return Decimal(str(v if v is not None else 0)).quantize(Decimal("0.01"))


# =============================================================================
# Ejercicio y rango
# =============================================================================

def ejercicio(cur, id_ejercicio=None) -> dict | None:
    """El ejercicio pedido, o el de trabajo, o el último."""
    if id_ejercicio:
        cur.execute("SELECT * FROM c_ejercicios WHERE id_ejercicio = %s", (id_ejercicio,))
        e = cur.fetchone()
        if e:
            return e
    cur.execute("SELECT * FROM c_ejercicios ORDER BY activo DESC, fecha_inicio DESC LIMIT 1")
    return cur.fetchone()


def periodos(cur, id_ejercicio) -> list[dict]:
    cur.execute("""SELECT id_periodo, nombre, fecha_inicio, fecha_fin, estado FROM c_periodos
                    WHERE id_ejercicio = %s ORDER BY fecha_inicio""", (id_ejercicio,))
    return cur.fetchall()


def periodo_actual(pers: list[dict], hoy: datetime.date) -> dict | None:
    """El período de hoy; si hoy no es del ejercicio, el último (o el primero, si el ejercicio es futuro)."""
    if not pers:
        return None
    for p in pers:
        if p["fecha_inicio"] <= hoy <= p["fecha_fin"]:
            return p
    return pers[0] if hoy < pers[0]["fecha_inicio"] else pers[-1]


def rango(pers: list[dict], per_desde, per_hasta, hoy: datetime.date, por_defecto="ejercicio") -> dict:
    """Desde y hasta a partir de los períodos elegidos. Sin elegir: todo el
    ejercicio hasta el período de hoy («ejercicio») o solo el período de hoy
    («periodo», el Mayor). Si están al revés, se dan vuelta."""
    por_id = {str(p["id_periodo"]): p for p in pers}
    actual = periodo_actual(pers, hoy)
    d = por_id.get(str(per_desde or "")) or (actual if por_defecto == "periodo" else (pers[0] if pers else None))
    h = por_id.get(str(per_hasta or "")) or actual
    if d and h and d["fecha_inicio"] > h["fecha_inicio"]:
        d, h = h, d
    return {"per_desde": d, "per_hasta": h,
            "desde": d["fecha_inicio"] if d else None, "hasta": h["fecha_fin"] if h else None}


def inicio_patrimonial(cur, fecha: datetime.date) -> datetime.date | None:
    """Desde cuándo se acumulan las cuentas patrimoniales para un saldo a
    `fecha`: el inicio del último ejercicio (que empiece a más tardar ese día)
    con un asiento de apertura confirmado. None: desde el primer asiento."""
    cur.execute("""SELECT MAX(e.fecha_inicio) AS f FROM c_ejercicios e
                    WHERE e.fecha_inicio <= %s
                      AND EXISTS (SELECT 1 FROM c_asientos a JOIN c_periodos p ON p.id_periodo = a.id_periodo
                                   WHERE p.id_ejercicio = e.id_ejercicio AND a.tipo = 'apertura'
                                     AND a.estado = 'confirmado')""", (fecha,))
    f = cur.fetchone()
    return f["f"] if f else None


# =============================================================================
# El plan y los rubros
# =============================================================================

def plan(cur) -> dict:
    """id_cuenta → cuenta (con su clase), para armar rubros y encabezados."""
    cur.execute("""SELECT c.id_cuenta, c.codigo, c.nombre, c.id_cuenta_padre, c.nivel, c.id_clasificacion AS clase,
                          c.corriente, c.es_monetario, c.permite_movimiento, cl.clasificacion, cl.tipo
                     FROM c_plan_de_cuentas c
                     LEFT JOIN c_clasificacion_plan_cuentas cl ON cl.codigo = c.id_clasificacion""")
    return {c["id_cuenta"]: c for c in cur.fetchall()}


def rubro(cuentas: dict, id_cuenta, nivel: int) -> dict | None:
    """El título que agrupa a la cuenta en un informe: subiendo por las madres,
    el de mayor nivel que no pase de `nivel` (1-1-1-02-020 con nivel 3 →
    1-1-1 DISPONIBILIDADES; una de EGRESOS que cuelga directo de la clase →
    la clase)."""
    c = cuentas.get(id_cuenta)
    vistos = set()
    madre = cuentas.get(c["id_cuenta_padre"]) if c else None
    while madre and madre["id_cuenta"] not in vistos:
        vistos.add(madre["id_cuenta"])
        if (madre["nivel"] or 0) <= nivel:
            return madre
        madre = cuentas.get(madre["id_cuenta_padre"])
    return None


def seccion(clase, corriente) -> str | None:
    """La sección del Balance General de una cuenta patrimonial."""
    clase = int(clase or 0)
    if clase == 1:
        return "activo_corriente" if corriente else "activo_no_corriente"
    if clase == 2:
        return "pasivo_corriente" if corriente else "pasivo_no_corriente"
    if clase == 3:
        return "patrimonio"
    return None


def saldo_natural(clase, debe_menos_haber: Decimal) -> Decimal:
    """El saldo con el signo de la clase: activo y egresos deudores (debe −
    haber); pasivo, patrimonio e ingresos acreedores (haber − debe)."""
    return debe_menos_haber if int(clase or 0) in (1, 5) else -debe_menos_haber


# =============================================================================
# Consultas de base
# =============================================================================

def sumas(cur, desde=None, hasta=None, clases=None, sin_cierre=False, cuenta=None, monetarias=False,
          tipo=None) -> dict:
    """id_cuenta → (debe, haber) de los asientos confirmados entre dos fechas
    (inclusive; None = sin límite)."""
    w, p = ["a.estado = 'confirmado'"], []
    if tipo:
        w.append("a.tipo = %s"); p.append(tipo)
    if monetarias:
        w.append("c.es_monetario = 1")
    if desde:
        w.append("a.fecha >= %s"); p.append(desde)
    if hasta:
        w.append("a.fecha <= %s"); p.append(hasta)
    if clases:
        w.append(f"c.id_clasificacion IN ({', '.join(['%s'] * len(clases))})"); p += list(clases)
    if sin_cierre:
        w.append("a.tipo <> 'cierre'")
    if cuenta:
        w.append("d.id_cuenta = %s"); p.append(cuenta)
    cur.execute(f"""SELECT d.id_cuenta, COALESCE(SUM(d.debe), 0) AS debe, COALESCE(SUM(d.haber), 0) AS haber
                      FROM c_asiento_detalle d
                      JOIN c_asientos a ON a.id_asiento = d.id_asiento
                      JOIN c_plan_de_cuentas c ON c.id_cuenta = d.id_cuenta
                     WHERE {' AND '.join(w)}
                     GROUP BY d.id_cuenta""", p)
    return {f["id_cuenta"]: (_d(f["debe"]), _d(f["haber"])) for f in cur.fetchall()}


def saldos_anteriores(cur, ej: dict, desde: datetime.date) -> tuple[dict, Decimal]:
    """El saldo (debe − haber) de cada cuenta al día anterior a `desde`, con
    las reglas del encabezado, y los resultados de ejercicios anteriores sin
    asiento de cierre (debe − haber de las cuentas de resultado: negativo es
    ganancia)."""
    base = inicio_patrimonial(cur, desde)
    antes = desde - datetime.timedelta(days=1)
    out = {}
    for idc, (d, h) in sumas(cur, base, antes, PATRIMONIALES).items():
        out[idc] = d - h
    for idc, (d, h) in sumas(cur, ej["fecha_inicio"], antes, RESULTADO).items():
        out[idc] = d - h
    anteriores = CERO
    if not base or base < ej["fecha_inicio"]:
        previo = ej["fecha_inicio"] - datetime.timedelta(days=1)
        anteriores = sum((d - h for d, h in sumas(cur, base, previo, RESULTADO).values()), CERO)
    return out, anteriores


def posicion_monetaria(cur, fecha: datetime.date) -> Decimal:
    """La posición monetaria neta al empezar el día `fecha`: el saldo (debe −
    haber) de las cuentas marcadas monetarias, acumulado con la regla de las
    patrimoniales, más el asiento de apertura de ese mismo día (si el
    ejercicio arranca con uno, la posición del primer mes es la que abre).
    Positiva: más activos que pasivos monetarios."""
    base = inicio_patrimonial(cur, fecha)
    movs = list(sumas(cur, base, fecha - datetime.timedelta(days=1), PATRIMONIALES, monetarias=True).values())
    movs += list(sumas(cur, fecha, fecha, PATRIMONIALES, monetarias=True, tipo="apertura").values())
    return sum((d - h for d, h in movs), CERO)


# =============================================================================
# Libro Mayor
# =============================================================================

def mayor(cur, ej: dict, desde, hasta, cuenta=None, cod_desde=None, cod_hasta=None, tope=8000) -> dict:
    """Las cuentas con movimientos o saldo en el rango: saldo anterior, cada
    renglón con su saldo corrido y los totales. Saldo = debe − haber
    (positivo deudor, negativo acreedor)."""
    cuentas = plan(cur)
    anteriores, _ = saldos_anteriores(cur, ej, desde)
    w, p = ["a.estado = 'confirmado'", "a.fecha >= %s", "a.fecha <= %s"], [desde, hasta]
    if cuenta:
        w.append("d.id_cuenta = %s"); p.append(cuenta)
    if cod_desde:
        w.append("c.codigo >= %s"); p.append(cod_desde)
    if cod_hasta:
        w.append("c.codigo <= %s"); p.append(cod_hasta)
    cur.execute(f"""SELECT d.id_cuenta, a.id_asiento, a.numero, a.fecha, a.tipo, a.descripcion, a.referencia,
                           d.descripcion AS detalle, d.debe, d.haber
                      FROM c_asiento_detalle d
                      JOIN c_asientos a ON a.id_asiento = d.id_asiento
                      JOIN c_plan_de_cuentas c ON c.id_cuenta = d.id_cuenta
                     WHERE {' AND '.join(w)}
                     ORDER BY c.codigo, a.fecha, a.numero, d.id_detalle
                     LIMIT %s""", p + [tope + 1])
    filas = cur.fetchall()
    excedido = len(filas) > tope
    return {**armar_mayor(cuentas, anteriores, filas[:tope], cuenta, cod_desde, cod_hasta), "excedido": excedido}


def _en_filtro(c: dict, cuenta, cod_desde, cod_hasta) -> bool:
    if cuenta:
        return str(c["id_cuenta"]) == str(cuenta)
    return (not cod_desde or c["codigo"] >= cod_desde) and (not cod_hasta or c["codigo"] <= cod_hasta)


def armar_mayor(cuentas: dict, anteriores: dict, filas: list[dict], cuenta=None, cod_desde=None,
                cod_hasta=None) -> dict:
    """Agrupa los renglones por cuenta (sin base: lo prueba el test)."""
    grupos = OrderedDict()
    for f in filas:
        grupos.setdefault(f["id_cuenta"], []).append(f)
    # Las que tienen saldo anterior y no se movieron también salen.
    for idc, s in anteriores.items():
        c = cuentas.get(idc)
        if s and c and idc not in grupos and _en_filtro(c, cuenta, cod_desde, cod_hasta):
            grupos[idc] = []
    out = []
    td = th = CERO
    for idc in sorted(grupos, key=lambda i: cuentas.get(i, {}).get("codigo") or ""):
        c = cuentas.get(idc) or {"codigo": "?", "nombre": "?", "clase": None}
        saldo = anteriores.get(idc, CERO)
        movs, d_c, h_c = [], CERO, CERO
        inicial = saldo
        for f in grupos[idc]:
            d, h = _d(f["debe"]), _d(f["haber"])
            saldo += d - h
            d_c += d
            h_c += h
            movs.append({**f, "debe": d, "haber": h, "saldo": saldo})
        td += d_c
        th += h_c
        out.append({"id_cuenta": idc, "codigo": c["codigo"], "nombre": c["nombre"], "clase": c.get("clase"),
                    "anterior": inicial, "movimientos": movs, "debe": d_c, "haber": h_c, "saldo": saldo})
    return {"cuentas": out, "debe": td, "haber": th, "renglones": sum(len(c["movimientos"]) for c in out)}


# =============================================================================
# Balance de Sumas y Saldos
# =============================================================================

def sumas_y_saldos(cur, ej: dict, desde, hasta, clase=None) -> dict:
    cuentas = plan(cur)
    anteriores, prev = saldos_anteriores(cur, ej, desde)
    movs = sumas(cur, desde, hasta)
    return armar_sumas_y_saldos(cuentas, anteriores, prev, movs, clase)


def armar_sumas_y_saldos(cuentas: dict, anteriores: dict, prev: Decimal, movs: dict, clase=None) -> dict:
    ids = set(movs) | {i for i, s in anteriores.items() if s}
    filas = []
    for idc in ids:
        c = cuentas.get(idc)
        if not c or (clase and str(c["clase"]) != str(clase)):
            continue
        ant = anteriores.get(idc, CERO)
        d, h = movs.get(idc, (CERO, CERO))
        fin = ant + d - h
        filas.append({"id_cuenta": idc, "codigo": c["codigo"], "nombre": c["nombre"], "clase": c["clase"],
                      "clasificacion": c["clasificacion"] or "Sin clasificar", "anterior": ant, "debe": d,
                      "haber": h, "deudor": fin if fin > 0 else CERO, "acreedor": -fin if fin < 0 else CERO})
    filas.sort(key=lambda f: f["codigo"])
    if prev and not clase:
        filas.append({"id_cuenta": None, "codigo": "—", "nombre": RENGLON_ANTERIORES, "clase": 3,
                      "clasificacion": "PATRIMONIO NETO", "anterior": prev, "debe": CERO, "haber": CERO,
                      "deudor": prev if prev > 0 else CERO, "acreedor": -prev if prev < 0 else CERO})
    grupos = OrderedDict()
    for f in sorted(filas, key=lambda f: (int(f["clase"] or 9), f["codigo"] == "—", f["codigo"])):
        g = grupos.setdefault(f["clase"], {"clase": f["clase"], "nombre": f["clasificacion"], "filas": [],
                                            **{k: CERO for k in ("anterior", "debe", "haber", "deudor", "acreedor")}})
        g["filas"].append(f)
        for k in ("anterior", "debe", "haber", "deudor", "acreedor"):
            g[k] += f[k]
    tot = {k: sum((g[k] for g in grupos.values()), CERO) for k in ("anterior", "debe", "haber", "deudor", "acreedor")}
    tot["cuadra"] = tot["debe"] == tot["haber"] and tot["deudor"] == tot["acreedor"]
    return {"grupos": list(grupos.values()), "filas": filas, "tot": tot}


# =============================================================================
# Estado de Resultados
# =============================================================================

def estado_resultados(cur, desde, hasta) -> dict:
    cuentas = plan(cur)
    movs = sumas(cur, desde, hasta, RESULTADO, sin_cierre=True)
    return armar_estado(cuentas, movs)


def armar_estado(cuentas: dict, movs: dict) -> dict:
    lados = OrderedDict([(4, {"clase": 4, "nombre": "Ingresos", "rubros": OrderedDict(), "total": CERO}),
                         (5, {"clase": 5, "nombre": "Egresos", "rubros": OrderedDict(), "total": CERO})])
    for idc, (d, h) in sorted(movs.items(), key=lambda x: cuentas.get(x[0], {}).get("codigo") or ""):
        c = cuentas.get(idc)
        if not c or int(c["clase"] or 0) not in lados:
            continue
        imp = saldo_natural(c["clase"], d - h)
        if not imp:
            continue
        lado = lados[int(c["clase"])]
        r = rubro(cuentas, idc, 2)
        clave = r["id_cuenta"] if r and (r["nivel"] or 0) > 1 else 0
        nombre = (f"{r['codigo']} {r['nombre']}" if clave else lado["nombre"])
        g = lado["rubros"].setdefault(clave, {"nombre": nombre, "filas": [], "total": CERO})
        g["filas"].append({"id_cuenta": idc, "codigo": c["codigo"], "nombre": c["nombre"], "importe": imp})
        g["total"] += imp
        lado["total"] += imp
    for lado in lados.values():
        # Los rubros con título primero (por código); lo que cuelga directo de la clase, al final.
        lado["rubros"] = sorted(lado["rubros"].values(), key=lambda g: (g["nombre"] == lado["nombre"], g["nombre"]))
    ing, egr = lados[4]["total"], lados[5]["total"]
    return {"lados": list(lados.values()), "ingresos": ing, "egresos": egr, "resultado": ing - egr}


# =============================================================================
# Balance General
# =============================================================================

def balance_general(cur, ej: dict, hasta: datetime.date) -> dict:
    cuentas = plan(cur)
    base = inicio_patrimonial(cur, hasta)
    patr = sumas(cur, base, hasta, PATRIMONIALES)
    res = sumas(cur, ej["fecha_inicio"], hasta, RESULTADO)
    resultado = -sum((d - h for d, h in res.values()), CERO)            # haber − debe: positivo = ganancia
    anteriores = CERO
    if not base or base < ej["fecha_inicio"]:
        previo = ej["fecha_inicio"] - datetime.timedelta(days=1)
        anteriores = -sum((d - h for d, h in sumas(cur, base, previo, RESULTADO).values()), CERO)
    return armar_balance(cuentas, patr, resultado, anteriores)


def armar_balance(cuentas: dict, patr: dict, resultado: Decimal, anteriores: Decimal) -> dict:
    secs = OrderedDict((k, {"clave": k, "nombre": v, "rubros": OrderedDict(), "total": CERO})
                       for k, v in SECCIONES.items())
    for idc, (d, h) in sorted(patr.items(), key=lambda x: cuentas.get(x[0], {}).get("codigo") or ""):
        c = cuentas.get(idc)
        if not c:
            continue
        s = saldo_natural(c["clase"], d - h)
        if not s:
            continue
        sec = secs[seccion(c["clase"], c["corriente"]) or "patrimonio"]
        r = rubro(cuentas, idc, 3)
        clave = r["id_cuenta"] if r and (r["nivel"] or 0) > 1 else 0
        g = sec["rubros"].setdefault(clave, {"nombre": f"{r['codigo']} {r['nombre']}" if clave else sec["nombre"],
                                             "filas": [], "total": CERO})
        g["filas"].append({"id_cuenta": idc, "codigo": c["codigo"], "nombre": c["nombre"], "saldo": s})
        g["total"] += s
        sec["total"] += s
    res = secs["resultado_ejercicio"]
    filas_res = []
    if anteriores:
        filas_res.append({"id_cuenta": None, "codigo": "—", "nombre": RENGLON_ANTERIORES, "saldo": anteriores})
    if resultado:
        filas_res.append({"id_cuenta": None, "codigo": "—", "nombre": "Resultado del ejercicio", "saldo": resultado})
    if filas_res:
        res["rubros"][0] = {"nombre": "Resultados", "filas": filas_res, "total": anteriores + resultado}
        res["total"] = anteriores + resultado
    for s in secs.values():
        s["rubros"] = list(s["rubros"].values())
    activo = secs["activo_corriente"]["total"] + secs["activo_no_corriente"]["total"]
    pasivo = secs["pasivo_corriente"]["total"] + secs["pasivo_no_corriente"]["total"]
    pn = secs["patrimonio"]["total"] + res["total"]
    return {"secciones": list(secs.values()), "activo": activo, "pasivo": pasivo, "pn": pn,
            "pasivo_pn": pasivo + pn, "diferencia": activo - (pasivo + pn), "resultado": resultado,
            "anteriores": anteriores}


def resultado_del_ejercicio(cur, ej: dict) -> Decimal:
    """Ingresos − egresos del ejercicio entero, sin los asientos de cierre (lo
    que se guarda en c_ejercicios.resultado_ejercicio al cerrarlo)."""
    movs = sumas(cur, ej["fecha_inicio"], ej["fecha_fin"], RESULTADO, sin_cierre=True)
    return -sum((d - h for d, h in movs.values()), CERO)


def guardar_balance_general(cur, ej: dict, id_periodo) -> int:
    """La foto del Balance General al cierre, en c_balance_general (la tabla
    de gestion_adm): reemplaza la anterior del mismo período. Devuelve cuántos
    renglones."""
    b = balance_general(cur, ej, ej["fecha_fin"])
    cur.execute("DELETE FROM c_balance_general WHERE id_periodo = %s", (id_periodo,))
    filas, orden = [], 0
    for s in b["secciones"]:
        for g in s["rubros"]:
            for f in g["filas"]:
                orden += 1
                filas.append((id_periodo, s["clave"], f["id_cuenta"], f["codigo"][:20], f["nombre"][:150],
                              f["saldo"], orden))
    cur.executemany("""INSERT INTO c_balance_general (id_periodo, seccion, id_cuenta, codigo, nombre, saldo, orden)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""", filas)
    return len(filas)
