"""
ajuste_inflacion.py — Índices de inflación y RECPAM: las reglas, sin Flask.

Lo usan Contabilidad › Índices de Inflación y › RECPAM
(contabilidad_ajustes.py). Portado de gestion_adm/contable.py
(indices_inflacion, importar_indices, importar_ipc_indec, ejemplo_indices,
recpam), sobre las mismas tablas:

    c_indices_inflacion           el índice (IPC, CER…)
    c_indices_inflacion_periodos  su valor en cada período contable (único por índice y período), con la
                                  variación contra el período anterior

EL RECPAM (Resultado por Exposición al Cambio en el Poder Adquisitivo de la Moneda)
- Por cada período: coeficiente = índice del período / índice del período
  anterior (el anterior en el calendario, aunque sea del ejercicio previo).
- Posición monetaria neta (PMN) al empezar el período: el saldo de las cuentas
  marcadas MONETARIAS en el plan (balances.posicion_monetaria: activos menos
  pasivos monetarios, con los saldos que vienen de antes).
- RECPAM = − PMN × (coeficiente − 1). Tener más activos que pasivos
  monetarios con inflación es una PÉRDIDA (negativo); al revés, ganancia.
- Diferencias con gestion_adm, a revisar con el contador: allá la PMN sumaba
  activos y pasivos monetarios con el mismo signo, empezaba en cero en el
  primer período (sin los saldos de antes) y el RECPAM tenía el signo
  opuesto; el asiento generado tenía UN solo renglón (no balanceaba). Acá
  lleva la cuenta RECPAM y una contrapartida que se elige (por defecto,
  AJUSTE DE CAPITAL), y queda en BORRADOR.
- Que las cuentas estén bien marcadas como monetarias es la condición para
  que esto sirva (CLAUDE.md: «revisarla con el contador antes del primer
  ajuste por inflación»).
"""

from __future__ import annotations

import csv
import datetime
import io
import json
import urllib.request
from decimal import Decimal, ROUND_HALF_UP

import asientos as A
import balances as B

#: IPC nacional, nivel general, mensual (INDEC) en la API de series de tiempo de datos.gob.ar.
SERIE_INDEC = "148.3_INIVELNAL_DICI_M_26"
URL_INDEC = "https://apis.datos.gob.ar/series/api/series/"
CENT = Decimal("0.01")
MODELO = [("2025-01-01", "7864,1257"), ("2025-02-01", "8052,9960"), ("2025-03-01", "8353,3158")]
_COLS_FECHA = {"fecha_inicio", "fecha", "date", "periodo", "período", "mes"}
_COLS_VALOR = {"valor_indice", "valor", "value", "indice", "índice", "ipc", "cer", "icl"}


class ErrorIndices(A.ErrorContable):
    pass


# =============================================================================
# Índices
# =============================================================================

def indices(cur, solo_activos=False) -> list[dict]:
    cur.execute(f"""SELECT i.*, (SELECT COUNT(*) FROM c_indices_inflacion_periodos v
                                  WHERE v.id_indice = i.id_indice) AS valores
                      FROM c_indices_inflacion i {'WHERE i.activo = 1' if solo_activos else ''}
                     ORDER BY i.activo DESC, i.nombre""")
    return cur.fetchall()


def guardar_indice(cur, id_indice, nombre, descripcion, activo) -> int:
    nombre = " ".join(str(nombre or "").split())[:100]
    if not nombre:
        raise ErrorIndices("El nombre del índice es obligatorio.")
    cur.execute("SELECT id_indice FROM c_indices_inflacion WHERE nombre = %s AND id_indice <> %s",
                (nombre, id_indice or 0))
    if cur.fetchone():
        raise ErrorIndices(f"Ya hay un índice «{nombre}».")
    desc = (str(descripcion or "").strip()[:255] or None)
    if id_indice:
        cur.execute("UPDATE c_indices_inflacion SET nombre = %s, descripcion = %s, activo = %s WHERE id_indice = %s",
                    (nombre, desc, 1 if activo else 0, id_indice))
        return id_indice
    cur.execute("INSERT INTO c_indices_inflacion (nombre, descripcion, activo) VALUES (%s, %s, %s)",
                (nombre, desc, 1 if activo else 0))
    return cur.lastrowid


def borrar_indice(cur, id_indice) -> None:
    cur.execute("DELETE FROM c_indices_inflacion WHERE id_indice = %s", (id_indice,))   # valores en cascada


def valores(cur, id_indice, id_ejercicio=None) -> list[dict]:
    """Los períodos (del ejercicio, o todos los que tienen valor) con el valor del índice."""
    if id_ejercicio:
        cur.execute("""SELECT p.id_periodo, p.nombre, p.fecha_inicio, p.fecha_fin, v.id_indice_periodo,
                              v.valor_indice, v.variacion_pct
                         FROM c_periodos p
                         LEFT JOIN c_indices_inflacion_periodos v ON v.id_periodo = p.id_periodo AND v.id_indice = %s
                        WHERE p.id_ejercicio = %s ORDER BY p.fecha_inicio""", (id_indice, id_ejercicio))
    else:
        cur.execute("""SELECT p.id_periodo, p.nombre, p.fecha_inicio, p.fecha_fin, v.id_indice_periodo,
                              v.valor_indice, v.variacion_pct
                         FROM c_indices_inflacion_periodos v JOIN c_periodos p ON p.id_periodo = v.id_periodo
                        WHERE v.id_indice = %s ORDER BY p.fecha_inicio""", (id_indice,))
    return cur.fetchall()


def leer_valor(texto) -> Decimal | None:
    """Un valor de índice: «7.864,1257» (con coma) o «7864.1257» (con punto
    decimal: acá el punto sin coma NUNCA es de miles, los índices traen
    decimales)."""
    if isinstance(texto, (int, float, Decimal)):
        v = Decimal(str(texto))
    else:
        t = str(texto or "").strip().replace(" ", "")
        if not t:
            return None
        if "," in t:
            t = t.replace(".", "").replace(",", ".")
        try:
            v = Decimal(t)
        except Exception:                               # noqa: BLE001
            return None
    if v <= 0:
        return None
    return v.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def guardar_valor(cur, id_indice, id_periodo, valor) -> None:
    v = leer_valor(valor)
    if v is None:
        raise ErrorIndices("El valor del índice tiene que ser un número mayor que cero.")
    cur.execute("""INSERT INTO c_indices_inflacion_periodos (id_indice, id_periodo, valor_indice)
                   VALUES (%s, %s, %s) ON DUPLICATE KEY UPDATE valor_indice = VALUES(valor_indice)""",
                (id_indice, id_periodo, v))


def borrar_valor(cur, id_indice_periodo) -> None:
    cur.execute("DELETE FROM c_indices_inflacion_periodos WHERE id_indice_periodo = %s", (id_indice_periodo,))


def recalcular_variaciones(cur, id_indice) -> None:
    """La variación % de cada valor contra el del período anterior que tenga
    valor (en gestion_adm, con LAG en un UPDATE; acá en Python)."""
    cur.execute("""SELECT v.id_indice_periodo, v.valor_indice FROM c_indices_inflacion_periodos v
                     JOIN c_periodos p ON p.id_periodo = v.id_periodo
                    WHERE v.id_indice = %s ORDER BY p.fecha_inicio""", (id_indice,))
    previo, cambios = None, []
    for f in cur.fetchall():
        v = Decimal(str(f["valor_indice"]))
        var = ((v - previo) / previo * 100).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) if previo else None
        cambios.append((var, f["id_indice_periodo"]))
        previo = v
    cur.executemany("UPDATE c_indices_inflacion_periodos SET variacion_pct = %s WHERE id_indice_periodo = %s", cambios)


# =============================================================================
# Importar: archivo e INDEC
# =============================================================================

def leer_archivo(nombre: str, contenido: bytes) -> list[dict]:
    """Filas {fecha (texto), valor (texto), _fila} de un .csv o .xlsx con una
    columna de fecha o período y otra de valor (el modelo)."""
    ext = nombre.rsplit(".", 1)[-1].lower() if "." in nombre else ""
    if ext == "csv":
        texto = contenido.decode("utf-8-sig", errors="replace")
        sep = ";" if texto[:2000].count(";") > texto[:2000].count(",") else ","
        filas = [r for r in csv.reader(io.StringIO(texto), delimiter=sep) if r and not str(r[0]).startswith("#")]
    elif ext == "xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(contenido), data_only=True, read_only=True)
        filas = [list(r) for r in wb.active.iter_rows(values_only=True)]
    else:
        raise ErrorIndices("El archivo tiene que ser .xlsx o .csv.")
    cab = next((i for i, r in enumerate(filas[:5])
                if any(str(v or "").strip().lower() in _COLS_FECHA for v in r)
                and any(str(v or "").strip().lower() in _COLS_VALOR for v in r)), None)
    if cab is None:
        raise ErrorIndices("No encuentro las columnas «fecha_inicio» y «valor_indice». Bajá el modelo.")
    nombres = [str(v or "").strip().lower() for v in filas[cab]]
    i_f = next(i for i, n in enumerate(nombres) if n in _COLS_FECHA)
    i_v = next(i for i, n in enumerate(nombres) if n in _COLS_VALOR)
    out = []
    for n, r in enumerate(filas[cab + 1:], start=cab + 2):
        if not any(v not in (None, "") for v in r):
            continue
        out.append({"fecha": r[i_f] if i_f < len(r) else None, "valor": r[i_v] if i_v < len(r) else None, "_fila": n})
    return out


def periodo_de(texto, periodos: list[dict]) -> dict | None:
    """El período de una fecha (AAAA-MM-DD, DD/MM/AAAA, AAAA-MM) o de su nombre («Enero 2026»)."""
    if isinstance(texto, datetime.datetime):
        texto = texto.date()
    f = texto if isinstance(texto, datetime.date) else A.fecha_de(texto)
    t = str(texto or "").strip()
    if not f and len(t) == 7 and t[4] in "-/":
        f = A.fecha_de(t[:4] + "-" + t[5:] + "-01")
    if f:
        return next((p for p in periodos if p["fecha_inicio"] <= f <= p["fecha_fin"]), None)
    return next((p for p in periodos if p["nombre"].lower() == t.lower()), None)


def importar_filas(cur, id_indice, filas: list[dict]) -> dict:
    cur.execute("SELECT id_periodo, nombre, fecha_inicio, fecha_fin FROM c_periodos")
    pers = cur.fetchall()
    res = {"importados": 0, "errores": []}
    for f in filas:
        p = periodo_de(f["fecha"], pers)
        v = leer_valor(f["valor"])
        if not p:
            res["errores"].append(f"Fila {f['_fila']}: no hay período para «{f['fecha']}».")
            continue
        if v is None:
            res["errores"].append(f"Fila {f['_fila']}: el valor «{f['valor']}» no es un número mayor que cero.")
            continue
        guardar_valor(cur, id_indice, p["id_periodo"], v)
        res["importados"] += 1
    if res["importados"]:
        recalcular_variaciones(cur, id_indice)
    return res


def consultar_indec(desde: datetime.date, hasta: datetime.date, timeout=15) -> dict:
    """AAAA-MM → valor del IPC nacional (INDEC) entre dos meses. Va a internet:
    el error de conexión sale como ErrorIndices."""
    url = (f"{URL_INDEC}?ids={SERIE_INDEC}&start_date={desde:%Y-%m}-01&end_date={hasta:%Y-%m}-01"
           f"&limit=500&format=json")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "gestion_sindicato/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
    except Exception as e:                              # noqa: BLE001
        raise ErrorIndices(f"No se pudo consultar la API de series de tiempo de datos.gob.ar ({e}).")
    return {str(f[0])[:7]: f[1] for f in data.get("data", []) if f and len(f) >= 2 and f[1] is not None}


def importar_indec(cur, id_indice, periodos: list[dict], datos: dict) -> dict:
    res = {"importados": 0, "sin_dato": []}
    for p in periodos:
        v = datos.get(p["fecha_inicio"].strftime("%Y-%m"))
        if v is None:
            res["sin_dato"].append(p["nombre"])
            continue
        guardar_valor(cur, id_indice, p["id_periodo"], v)
        res["importados"] += 1
    if res["importados"]:
        recalcular_variaciones(cur, id_indice)
    return res


# =============================================================================
# RECPAM
# =============================================================================

def calcular(periodos: list[dict], previo: dict, indice: dict, pmn: dict) -> dict:
    """Sin base (lo prueba el test). `periodos`: los del ejercicio en orden;
    `previo`: id_periodo → id del período anterior en el calendario;
    `indice`: id_periodo → valor; `pmn`: id_periodo → posición monetaria al
    empezar el período."""
    filas, total = [], Decimal("0")
    for p in periodos:
        fin = indice.get(p["id_periodo"])
        ini = indice.get(previo.get(p["id_periodo"]))
        pm = Decimal(str(pmn.get(p["id_periodo"], 0)))
        coef = rec = var = None
        if fin and ini:
            coef = Decimal(str(fin)) / Decimal(str(ini))
            var = ((coef - 1) * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            rec = (-pm * (coef - 1)).quantize(CENT, rounding=ROUND_HALF_UP)
            total += rec
        filas.append({**p, "ipc_ini": ini, "ipc_fin": fin, "coef": coef, "variacion": var, "pmn": pm,
                      "recpam": rec, "falta": "el índice de este período" if not fin else
                      ("el índice del período anterior" if not ini else None)})
    return {"filas": filas, "total": total, "sin_indice": sum(1 for f in filas if f["falta"])}


def recpam(cur, ej: dict, id_indice) -> dict:
    pers = B.periodos(cur, ej["id_ejercicio"])
    cur.execute("SELECT id_periodo, fecha_inicio, fecha_fin FROM c_periodos ORDER BY fecha_inicio")
    todos = cur.fetchall()
    por_fin = {t["fecha_fin"]: t["id_periodo"] for t in todos}
    previo = {p["id_periodo"]: por_fin.get(p["fecha_inicio"] - datetime.timedelta(days=1)) for p in pers}
    cur.execute("SELECT id_periodo, valor_indice FROM c_indices_inflacion_periodos WHERE id_indice = %s",
                (id_indice,))
    indice = {f["id_periodo"]: f["valor_indice"] for f in cur.fetchall()}
    pmn = {p["id_periodo"]: B.posicion_monetaria(cur, p["fecha_inicio"]) for p in pers}
    return calcular(pers, previo, indice, pmn)


def renglones_recpam(importe: Decimal, cta_recpam, cta_contra, detalle) -> list[dict]:
    """Pérdida (negativo): RECPAM al debe; ganancia: al haber. La contrapartida, al revés."""
    imp = abs(importe)
    if importe < 0:
        return [{"id_cuenta": cta_recpam, "debe": imp, "haber": Decimal("0"), "descripcion": detalle},
                {"id_cuenta": cta_contra, "debe": Decimal("0"), "haber": imp, "descripcion": detalle}]
    return [{"id_cuenta": cta_contra, "debe": imp, "haber": Decimal("0"), "descripcion": detalle},
            {"id_cuenta": cta_recpam, "debe": Decimal("0"), "haber": imp, "descripcion": detalle}]


def generar(cur, ej: dict, id_indice, ids_periodo: list[int], cta_recpam, cta_contra, usuario) -> dict:
    """Un asiento de ajuste en BORRADOR por período elegido con RECPAM
    distinto de cero, con fecha el último día del período (que tiene que
    estar abierto). Recalcula: no toma importes del formulario."""
    if not cta_recpam or not cta_contra:
        raise ErrorIndices("Elegí la cuenta RECPAM y la contrapartida.")
    if str(cta_recpam) == str(cta_contra):
        raise ErrorIndices("La cuenta RECPAM y la contrapartida tienen que ser distintas.")
    cur.execute("SELECT nombre FROM c_indices_inflacion WHERE id_indice = %s", (id_indice,))
    ind = cur.fetchone()
    if not ind:
        raise ErrorIndices("Elegí el índice.")
    calc = recpam(cur, ej, id_indice)
    cuentas = A.cuentas_por_id(cur)
    res = {"grabados": [], "errores": []}
    elegidos = {int(x) for x in ids_periodo}
    for f in calc["filas"]:
        if f["id_periodo"] not in elegidos:
            continue
        if not f["recpam"]:
            res["errores"].append(f"{f['nombre']}: sin RECPAM ({f['falta'] or 'da cero'}).")
            continue
        detalle = f"RECPAM {f['nombre']} ({ind['nombre']}, coef. {f['coef']:.4f})"
        cab = {"fecha": f["fecha_fin"], "descripcion": detalle, "tipo": "ajuste", "referencia": "RECPAM"}
        cur.execute("SAVEPOINT recpam")
        try:
            r = A.grabar(cur, cab, renglones_recpam(f["recpam"], int(cta_recpam), int(cta_contra), detalle),
                         usuario, cuentas=cuentas)
            cur.execute("RELEASE SAVEPOINT recpam")
            res["grabados"].append(r)
        except A.ErrorContable as e:
            cur.execute("ROLLBACK TO SAVEPOINT recpam")
            res["errores"].append(f"{f['nombre']}: {e}")
    return res
