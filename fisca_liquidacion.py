"""
fisca_liquidacion.py — Liquidación de cuota sindical por período.

Fiscalización de Cuotas → Liquidación de Cuota Sindical (`/fiscalizacion/liquidacion`,
menú 6, sql/fisca_liquidacion_20261111.sql). Lo que cada empleador tiene que
pagar en un período: una liquidación por CUIT y período (`fisca_liquidacion`)
con un renglón por afiliado (`fisca_liquidacion_detalle`). Es lo que hacía AEDA
en `fis_deuda` / `fis_deuda_detalle` (su historial lo trae
importar_aeda_fisca_deuda.py, origen «aeda»).

DE DÓNDE SALE LA REMUNERACIÓN (decidido el 12/11/2026)
- De la DDJJ de OSEDA del período: la Remuneración imponible 5 de cada afiliado
  (`f_ddjj_procesada` en contable de Railway, en vivo), y la liquidación es del
  CUIT que lo declaró. Origen «ddjj». La nómina que cargan los empleadores
  (`fisca_cuotarecepcion`, Importar Cuotas) ya no se usa para liquidar.
- Afiliado del período = titular del padrón (los familiares son personas a
  cargo) con alta hasta el último día del período y sin baja o con baja desde
  el primero. Un afiliado con dos empleadores aparece en la liquidación de cada
  uno que lo declaró.

ACTIVOS DEL EMPLEADOR Y PORCENTAJE CON DDJJ (pedido del 12/11/2026)
Cada liquidación lleva TODOS los titulares activos del empleador en el período,
con DDJJ o sin ella: un renglón por CUIL. Activo del empleador = afiliado del
período con una relación laboral (`p_relaciones_laborales`) con ese CUIT
vigente en el período: ingreso hasta el último día (o sin ingreso) y egreso
desde el primero; las de AEDA no traen egreso, así que una relación inactiva
sin egreso termina con la baja del afiliado, y si el afiliado no tiene baja (se
cambió de empleador en algún momento que no se sabe) no cuenta.
- `afiliados_activos` = total de CUIL activos; `activos_con_ddjj` = los que
  están en la DDJJ de ESE empleador en el período; `activos_sin_ddjj` y
  `porc_ddjj` son columnas calculadas en la base.
- Renglones: «ddjj» (declarado, con su cuota; `activo` dice si además es
  activo del empleador según el padrón) y «sin_ddjj» (activo que el empleador
  no declaró: remuneración y cuota en cero).
- Un empleador con activos y ninguno en su DDJJ igual tiene su liquidación, con
  la nota: es lo que muestra que no declara.

ACTIVOS SIN DDJJ: POR LA ESCALA SALARIAL (pedido del 16/11/2026)
Un activo del empleador que no está en su DDJJ no tiene remuneración de ninguna
fuente: se liquida con el sueldo CONFORMADO de la escala del convenio vigente en
el período (`fisca_escala_salarial`: básico de su antigüedad + almuerzo × 22,
fisca_escalas.conformado), renglón «escala». La antigüedad, en años cumplidos al
último día del período (tope 35), se cuenta desde la fecha más vieja entre las
relaciones con ESE empleador que empezaron hasta ese día: `fecha_antiguedad` (la
de la DDJJ o la que informó la empresa, antiguedad_ddjj.py) o, sin ella, el
ingreso; sin ninguna fecha, «Inicial» (0), el mínimo. El renglón guarda la
antigüedad usada. Un período sin escala cargada deja el renglón «sin_ddjj» en
cero, como antes. No toca lo declarado en cero en la DDJJ (eso es una fuente),
ni lo presentado por la empresa (fisca_lsd: su archivo o su carga mandan).
`activos_con_ddjj` sigue contando solo la DDJJ.

CUOTAS QUE CARGA LA EMPRESA (pedido del 04/12/2026)
En su enlace (fisca_lsd), la empresa ve la cuota del mes y carga a mano —o con
el archivo de su Libro de Sueldos Digital— la de los afiliados de su nómina que
no están en su DDJJ de OSEDA, y la de las altas que informó y siguen
pendientes. Se guardan como su carga vigente del período (fisca_lsd_presentacion
«manual», presentada, + fisca_lsd_manual; `cuotas_cargadas`) y `armar` las usa
en esos renglones (fuente «manual»; las altas, «alta») en lugar de la escala.
La DDJJ manda: un afiliado que está en ella sale de la DDJJ aunque tenga una
cuota cargada. La remuneración de esos renglones es cuota × 100 / alícuota.

CUOTA = remuneración × alícuota, redondeada al centavo por renglón; vence el mismo
día que el F.931 del CUIT (fisca_intereses.Calendario: arca_vencimientos o la regla
9/10/11 del mes siguiente al día hábil; decidido el 14/11/2026). La alícuota está en
Datos del Sindicato (`s_institucion.cuota_alicuota`); `cuota_dia_vto` ya no se usa.

LIQUIDAR Y RELIQUIDAR
Se liquida un período o un rango (`generar_rango`: las DDJJ de todo el rango se
leen de Railway de una vez, cada período se graba en su transacción). Volver a
liquidar rehace el detalle de cada empleador con lo que hay hoy y anula la
liquidación de un empleador que se quedó sin base, con la nota.
Además, cuando una empresa entra por su enlace se liquida ella sola el mes que
está pagando con su DDJJ (`liquidar_cuit`, pedido del 04/12/2026): así ve la cuota
apenas OSEDA recibe la DDJJ, sin esperar a que se liquide el período entero.

LO DE AEDA (cambiado el 12/11/2026): se reliquida por DDJJ como lo demás
(pedido: «todos los períodos desde 202401»). La liquidación de AEDA no se pierde
de vista: su importe, sus afiliados y su `fis_deuda` quedan en `aeda_importe`,
`aeda_afiliados` e `id_aeda`, y la marca «[AEDA fis_deuda N]» sale de
observaciones para que importar_aeda_fisca_deuda.py no la vuelva a pisar.

Sin Railway configurado o con Railway caído no se liquida nada: sin la DDJJ no
hay base.
"""

from __future__ import annotations

import calendar
import datetime
import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

import pymysql
from flask import Blueprint, flash, redirect, render_template, request, session, url_for

import contable_oseda
import fisca_escalas
import fisca_intereses as FI
from db import get_connection, puede, usuario_actual, validasesion

fisca_liq_bp = Blueprint("fisca_liq", __name__, url_prefix="/fiscalizacion")

CENT = Decimal("0.01")
ALICUOTA_DEFECTO = Decimal("2.50")
DIA_VTO_DEFECTO = 20
#: «nomina» ya no se genera (12/11/2026); queda para leer lo que se haya liquidado así.
#: «lsd»: la presentó la empresa por su enlace, con su Libro de Sueldos Digital o
#: cargada a mano (fisca_lsd.py; la carga a mano, desde el 15/11/2026).
ORIGENES = {"ddjj": "DDJJ de OSEDA", "aeda": "AEDA", "nomina": "Nómina del empleador",
            "lsd": "Presentada por la empresa", "ajuste": "Ajuste de saldo"}
ORIGEN_TIPO = {"ddjj": "info", "aeda": "neutro", "nomina": "ok", "lsd": "ok", "ajuste": "warn"}
#: Lo que no se reliquida por DDJJ: lo presentado por la empresa y los ajustes que
#: dejan en cero un saldo a favor (ajustar_saldos_favor.py, 30/12/2026).
NO_RELIQUIDA = ("lsd", "ajuste")
#: De dónde sale cada renglón del detalle.
FUENTES = {"ddjj": "Con DDJJ", "sin_ddjj": "Sin DDJJ", "aeda": "AEDA", "nomina": "Nómina",
           "lsd": "En el archivo", "sin_lsd": "No está en el archivo",
           # La empresa por su enlace (fisca_lsd.py, fisca_novedades.py, 15/11/2026):
           "manual": "Cargada a mano", "alta": "Alta informada",
           # Activo sin DDJJ liquidado con el conformado de la escala (16/11/2026):
           "escala": "Por escala salarial"}
FUENTE_TIPO = {"ddjj": "ok", "sin_ddjj": "warn", "aeda": "neutro", "nomina": "info",
               "lsd": "ok", "sin_lsd": "warn", "manual": "ok", "alta": "info", "escala": "naranja"}
#: Tramos del porcentaje de activos con DDJJ (filtro de la grilla).
TRAMOS = {"100": "100 %", "50": "50 % a 99 %", "1": "1 % a 49 %", "0": "0 %", "sin": "Sin activos"}
MAX_PERIODOS = 48
SQL_ESQUEMA = "sql/fisca_liquidacion_ddjj_20261112.sql"
SQL_ESCALA = "sql/fisca_liquidacion_escala_20261116.sql"
ANTIGUEDAD_MAX = 35
RE_MARCA_AEDA = re.compile(r"^\[AEDA fis_deuda (\d+)\]\s*")


class ErrorLiquidacion(ValueError):
    """Un error de validación: el texto va directo a la pantalla."""


# ─────────────────────────────────────────────────────────────────────────────
# Período y parámetros
# ─────────────────────────────────────────────────────────────────────────────

def periodo_valido(texto) -> str | None:
    """«2026-04», «202604» o «04/2026» → «202604»; None si no es un período."""
    t = (texto or "").strip()
    m = re.fullmatch(r"(\d{4})-?(\d{2})", t) or re.fullmatch(r"(\d{2})/(\d{4})", t)
    if not m:
        return None
    anio, mes = (m.group(1), m.group(2)) if len(m.group(1)) == 4 else (m.group(2), m.group(1))
    return f"{anio}{mes}" if 1 <= int(mes) <= 12 and 2000 <= int(anio) <= 2100 else None


def limites(periodo: str) -> tuple[datetime.date, datetime.date]:
    anio, mes = int(periodo[:4]), int(periodo[4:])
    return datetime.date(anio, mes, 1), datetime.date(anio, mes, calendar.monthrange(anio, mes)[1])


def vencimiento(periodo: str, dia: int) -> datetime.date:
    """El día `dia` del mes siguiente. Ya no se usa para liquidar: la cuota
    vence con el F.931 del CUIT (fisca_intereses.Calendario)."""
    anio, mes = int(periodo[:4]), int(periodo[4:])
    anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return datetime.date(anio, mes, min(dia, calendar.monthrange(anio, mes)[1]))


def parametros(cur) -> dict:
    """Alícuota y día de vencimiento de Datos del Sindicato (o los de siempre)."""
    try:
        cur.execute("SELECT cuota_alicuota, cuota_dia_vto FROM s_institucion WHERE id = 1")
        f = cur.fetchone() or {}
    except pymysql.err.OperationalError as e:  # falta sql/fisca_liquidacion_20261111.sql
        if "cuota_alicuota" not in str(e):
            raise
        f = {}
    return {"alicuota": Decimal(str(f.get("cuota_alicuota") or ALICUOTA_DEFECTO)),
            "dia_vto": int(f.get("cuota_dia_vto") or DIA_VTO_DEFECTO)}


def _cuota(remuneracion, alicuota: Decimal) -> Decimal:
    return (Decimal(str(remuneracion or 0)) * alicuota / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def remuneracion_de_cuota(cuota, alicuota) -> Decimal:
    """La remuneración que corresponde a una cuota cargada por la empresa:
    cuota × 100 / alícuota, al centavo (sin alícuota, cero)."""
    cuota, alicuota = Decimal(str(cuota or 0)), Decimal(str(alicuota or 0))
    if cuota <= 0 or alicuota <= 0:
        return Decimal("0.00")
    return (cuota * 100 / alicuota).quantize(CENT, rounding=ROUND_HALF_UP)




def tramo(activos: int, con_ddjj: int) -> str:
    """El tramo del porcentaje de activos con DDJJ (clave de TRAMOS)."""
    if not activos:
        return "sin"
    if con_ddjj >= activos:
        return "100"
    if con_ddjj * 2 >= activos:
        return "50"
    return "1" if con_ddjj else "0"


def periodos_entre(desde: str, hasta: str) -> list[str]:
    """«202401», «202403» → ["202401", "202402", "202403"]."""
    a, m = int(desde[:4]), int(desde[4:])
    fin, salida = (int(hasta[:4]), int(hasta[4:])), []
    while (a, m) <= fin:
        salida.append(f"{a}{m:02d}")
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return salida


def _digitos(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


# ─────────────────────────────────────────────────────────────────────────────
# Cálculo
# ─────────────────────────────────────────────────────────────────────────────

def leer_padron(cur, desde: datetime.date, hasta: datetime.date) -> dict:
    """Los titulares que pueden ser afiliados de algún período entre las dos
    fechas, con sus relaciones laborales: {"titulares": [..], "relaciones": [..]}."""
    cur.execute("""SELECT id_afiliado, cuil, apellido_nombres, fecha_alta, fecha_baja FROM p_afiliados
                    WHERE cuil REGEXP '^[0-9]{11}$' AND cod_parentesco = 0
                      AND (fecha_alta IS NULL OR fecha_alta <= %s)
                      AND (fecha_baja IS NULL OR fecha_baja >= %s)""", (hasta, desde))
    titulares = cur.fetchall()
    cur.execute("""SELECT r.cuil, r.cuit_empleador, r.estado, r.fecha_inicio, r.fecha_fin, r.fecha_antiguedad
                     FROM p_relaciones_laborales r
                     JOIN p_afiliados a ON a.cuil = r.cuil
                    WHERE a.cod_parentesco = 0
                      AND (a.fecha_alta IS NULL OR a.fecha_alta <= %s)
                      AND (a.fecha_baja IS NULL OR a.fecha_baja >= %s)""", (hasta, desde))
    return {"titulares": titulares, "relaciones": cur.fetchall()}


def afiliados_del_periodo(periodo: str, padron: dict) -> dict:
    """Los titulares que son afiliados en el período: alta hasta el último día
    y sin baja o con baja desde el primero. {cuil: titular}"""
    desde, hasta = limites(periodo)
    return {t["cuil"]: t for t in padron["titulares"]
            if (t["fecha_alta"] is None or t["fecha_alta"] <= hasta)
            and (t["fecha_baja"] is None or t["fecha_baja"] >= desde)}


def activos_por_empleador(periodo: str, padron: dict, del_periodo: dict | None = None) -> dict:
    """{cuit: {cuil: titular}}: los afiliados del período con una relación
    laboral vigente en el período con cada CUIT (la regla del docstring)."""
    desde, hasta = limites(periodo)
    if del_periodo is None:
        del_periodo = afiliados_del_periodo(periodo, padron)
    activos: dict[str, dict] = defaultdict(dict)
    for r in padron["relaciones"]:
        a = del_periodo.get(r["cuil"])
        cuit = _digitos(r["cuit_empleador"])
        if not a or len(cuit) != 11:
            continue
        if r["fecha_inicio"] and r["fecha_inicio"] > hasta:
            continue
        if r["fecha_fin"]:
            if r["fecha_fin"] < desde:
                continue
        elif r["estado"] != "activa" and not a["fecha_baja"]:
            continue                # inactiva sin egreso y el afiliado sigue: no se sabe hasta cuándo
        activos[cuit][r["cuil"]] = a
    return activos


def leer_escalas(cur) -> list[dict]:
    """Las escalas del convenio: [{periodo_desde, periodo_hasta, antiguedad, basico, almuerzo}]."""
    cur.execute("""SELECT periodo_desde, periodo_hasta, antiguedad, basico, almuerzo
                     FROM fisca_escala_salarial ORDER BY periodo_desde, antiguedad""")
    return cur.fetchall()


def escala_del_periodo(periodo: str, escalas: list[dict]) -> dict[int, Decimal]:
    """{antigüedad: conformado} de la escala que rige el período; {} si no hay."""
    filas = [e for e in escalas if str(e["periodo_desde"]) <= periodo
             and (e["periodo_hasta"] is None or str(e["periodo_hasta"]) >= periodo)]
    if not filas:
        return {}
    desde = max(str(e["periodo_desde"]) for e in filas)      # si se pisaran, la más nueva
    return {int(e["antiguedad"]): fisca_escalas.conformado(e["basico"], e["almuerzo"])
            for e in filas if str(e["periodo_desde"]) == desde}


def anios_cumplidos(desde: datetime.date | None, al: datetime.date) -> int:
    """Años cumplidos de `desde` a `al`, entre 0 y ANTIGUEDAD_MAX; sin fecha, 0."""
    if not desde or desde > al:
        return 0
    n = al.year - desde.year - ((al.month, al.day) < (desde.month, desde.day))
    return max(0, min(ANTIGUEDAD_MAX, n))


def inicio_antiguedad(padron: dict) -> dict:
    """{(cuil, cuit): [fechas]} — de dónde se cuenta la antigüedad con cada
    empleador: `fecha_antiguedad` de la relación o, sin ella, el ingreso."""
    if "_antig" not in padron:
        ant: dict[tuple, list] = defaultdict(list)
        for r in padron["relaciones"]:
            f = r.get("fecha_antiguedad") or r["fecha_inicio"]
            if f:
                ant[(r["cuil"], _digitos(r["cuit_empleador"]))].append((r["fecha_inicio"], f))
        padron["_antig"] = ant
    return padron["_antig"]


def antiguedad(cuil: str, cuit: str, periodo: str, padron: dict) -> int:
    """La antigüedad con ese empleador al último día del período (la regla del docstring)."""
    hasta = limites(periodo)[1]
    fechas = [f for ini, f in inicio_antiguedad(padron).get((cuil, cuit), []) if not ini or ini <= hasta]
    return anios_cumplidos(min(fechas) if fechas else None, hasta)


def cuotas_cargadas(cur, periodo: str, cuit: str | None = None) -> dict:
    """
    Las cuotas que cargó cada empresa en su enlace para el período (la carga
    vigente: fisca_lsd_presentacion «manual» presentada). {cuit: {cuil: {"cuota",
    "nombre", "alta"}}}; `alta` es la fecha del alta pendiente que informó la
    empresa para ese CUIL (None si no hay). Sin las tablas, {}.
    """
    extra = " AND p.cuit = %s" if cuit else ""
    params = (periodo, cuit) if cuit else (periodo,)
    con_novedades = f"""SELECT p.cuit, m.cuil, m.cuota, n.apellido_nombres AS nombre, n.fecha AS alta
                          FROM fisca_lsd_presentacion p
                          JOIN fisca_lsd_manual m ON m.id_presentacion = p.id
                          LEFT JOIN fisca_novedad_empresa n ON n.cuit = p.cuit AND n.cuil = m.cuil
                                                           AND n.tipo = 'alta' AND n.estado = 'pendiente'
                         WHERE p.periodo = %s AND p.carga = 'manual' AND p.estado = 'presentada'{extra}"""
    sin_novedades = f"""SELECT p.cuit, m.cuil, m.cuota, NULL AS nombre, NULL AS alta
                          FROM fisca_lsd_presentacion p
                          JOIN fisca_lsd_manual m ON m.id_presentacion = p.id
                         WHERE p.periodo = %s AND p.carga = 'manual' AND p.estado = 'presentada'{extra}"""
    for sql in (con_novedades, sin_novedades):
        try:
            cur.execute(sql, params)
            break
        except pymysql.MySQLError as e:
            if e.args and e.args[0] in (1054, 1146) and "fisca_novedad_empresa" in str(e) and sql is con_novedades:
                continue                                    # sin la tabla de novedades: sin altas
            if e.args and e.args[0] in (1054, 1146):
                return {}                                   # sin las tablas de la carga a mano
            raise
    salida: dict[str, dict] = {}
    for f in cur.fetchall():
        salida.setdefault(f["cuit"], {})[f["cuil"]] = {"cuota": Decimal(str(f["cuota"] or 0)),
                                                       "nombre": f["nombre"], "alta": f["alta"]}
    # La planilla de cuotas que se importó (Importar Cuotas, fisca_cuotarecepcion;
    # pedido del 21/12/2026): cuenta como lo cargado por la empresa, salvo que en
    # su enlace haya cargado otra cosa para ese CUIL.
    try:
        cur.execute(f"""SELECT cuit, cuil, cuota FROM fisca_cuotarecepcion
                         WHERE periodo = %s{" AND cuit = %s" if cuit else ""}""",
                    (int(periodo), cuit) if cuit else (int(periodo),))
        for f in cur.fetchall():
            mias = salida.setdefault(str(f["cuit"]), {})
            if f["cuil"] and str(f["cuil"]) not in mias:
                mias[str(f["cuil"])] = {"cuota": Decimal(str(f["cuota"] or 0)), "nombre": None, "alta": None,
                                        "archivo": True}
    except pymysql.MySQLError as e:
        if not (e.args and e.args[0] in (1054, 1146)):
            raise
    return salida


def armar(periodo: str, padron: dict, ddjj: list[dict], alicuota: Decimal,
          escalas: list[dict] | None = None, cargadas: dict | None = None) -> dict:
    """
    Lo que corresponde liquidar en el período, sin base de datos: la función que
    prueban las simulaciones. `ddjj` son las filas de contable_oseda (pueden
    venir de varios períodos: se toman las de este).

    {cuit: {"lineas": [{cuil, id_afiliado, nombre, remuneracion, cuota, fuente,
    activo}], "activos", "con_ddjj", "afiliados", "fuera_nomina", "remuneracion",
    "importe"}}

    Con `escalas` (leer_escalas), el activo sin DDJJ va con el conformado de la
    escala del período por su antigüedad (fuente «escala», ver el docstring).
    Con `cargadas` (cuotas_cargadas), el activo sin DDJJ al que la empresa le
    cargó la cuota va con esa cuota (fuente «manual»), y el alta pendiente que
    informó, también (fuente «alta»).
    """
    cargadas = cargadas or {}
    hasta = limites(periodo)[1]
    del_periodo = afiliados_del_periodo(periodo, padron)
    conformados = escala_del_periodo(periodo, escalas or [])
    activos = activos_por_empleador(periodo, padron, del_periodo)

    empleadores: dict[str, dict] = {}

    def _linea(e, a, fuente, activo):
        return e["lineas"].setdefault(a["cuil"], {
            "cuil": a["cuil"], "id_afiliado": a["id_afiliado"], "nombre": a["apellido_nombres"],
            "remuneracion": Decimal("0"), "fuente": fuente, "activo": activo})

    for f in ddjj:
        if str(f["periodo"]) != periodo or f["cuil"] not in del_periodo:
            continue
        cuit = _digitos(f["cuit"])
        if len(cuit) != 11:
            continue
        e = empleadores.setdefault(cuit, {"lineas": {}})
        l = _linea(e, del_periodo[f["cuil"]], "ddjj", f["cuil"] in activos.get(cuit, {}))
        l["remuneracion"] += Decimal(str(f["rem5"] or 0))

    for cuit, act in activos.items():
        e = empleadores.setdefault(cuit, {"lineas": {}})
        mias = cargadas.get(cuit, {})
        for a in act.values():
            l = _linea(e, a, "sin_ddjj", True)
            if l["fuente"] != "sin_ddjj":
                continue                    # está en su DDJJ: manda la DDJJ
            if a["cuil"] in mias:
                l["fuente"] = "manual"
                l["cuota_fija"] = mias[a["cuil"]]["cuota"].quantize(CENT, rounding=ROUND_HALF_UP)
                l["remuneracion"] = remuneracion_de_cuota(l["cuota_fija"], alicuota)
            elif conformados:
                l["antiguedad"] = antiguedad(a["cuil"], cuit, periodo, padron)
                l["remuneracion"] = conformados.get(l["antiguedad"], Decimal("0"))
                l["fuente"] = "escala" if l["remuneracion"] > 0 else "sin_ddjj"

    # Las altas pendientes que informó la empresa, con la cuota que les cargó
    # (las que cuentan en el período: alta hasta el último día).
    for cuit, mias in cargadas.items():
        for cuil, c in mias.items():
            if not c.get("alta") or c["alta"] > hasta:
                continue
            e = empleadores.setdefault(cuit, {"lineas": {}})
            if cuil in e["lineas"]:
                continue                    # ya está (en su DDJJ o en su nómina)
            a = del_periodo.get(cuil) or {}
            cuota = c["cuota"].quantize(CENT, rounding=ROUND_HALF_UP)
            e["lineas"][cuil] = {"cuil": cuil, "id_afiliado": a.get("id_afiliado"),
                                 "nombre": a.get("apellido_nombres") or c.get("nombre"),
                                 "remuneracion": remuneracion_de_cuota(cuota, alicuota), "fuente": "alta",
                                 "activo": False, "cuota_fija": cuota}

    # La planilla importada de un afiliado del período que no está en su DDJJ ni
    # en su nómina: la empresa dice que le retuvo la cuota, va con esa cuota.
    for cuit, mias in cargadas.items():
        for cuil, c in mias.items():
            if not c.get("archivo") or cuil not in del_periodo:
                continue
            e = empleadores.setdefault(cuit, {"lineas": {}})
            if cuil in e["lineas"]:
                continue
            a = del_periodo[cuil]
            cuota = c["cuota"].quantize(CENT, rounding=ROUND_HALF_UP)
            e["lineas"][cuil] = {"cuil": cuil, "id_afiliado": a.get("id_afiliado"), "nombre": a.get("apellido_nombres"),
                                 "remuneracion": remuneracion_de_cuota(cuota, alicuota), "fuente": "manual",
                                 "activo": False, "cuota_fija": cuota}

    for cuit in list(empleadores):
        e = empleadores[cuit]
        lineas = []
        for l in e["lineas"].values():
            if l["fuente"] == "ddjj" and l["remuneracion"] <= 0 and not l["activo"]:
                continue            # declarado en cero y no es de su nómina: no aporta nada
            if "cuota_fija" in l:
                l["cuota"] = l.pop("cuota_fija")
            else:
                l["cuota"] = _cuota(l["remuneracion"], alicuota) if l["remuneracion"] > 0 else Decimal("0.00")
            lineas.append(l)
        if not lineas:
            del empleadores[cuit]
            continue
        e["lineas"] = lineas
        e["activos"] = len(activos.get(cuit, {}))
        e["con_ddjj"] = sum(1 for l in lineas if l["activo"] and l["fuente"] == "ddjj")
        e["fuera_nomina"] = sum(1 for l in lineas if not l["activo"] and l["fuente"] not in ("alta", "manual"))
        e["cargadas"] = sum(1 for l in lineas if l["fuente"] in ("manual", "alta"))
        e["por_escala"] = sum(1 for l in lineas if l["fuente"] == "escala")
        e["afiliados"] = sum(1 for l in lineas if l["cuota"] > 0)
        e["remuneracion"] = sum((l["remuneracion"] for l in lineas), Decimal("0"))
        e["importe"] = sum((l["cuota"] for l in lineas), Decimal("0"))
    return empleadores


def calcular(cur, periodo: str, padron: dict | None = None, ddjj: list | None = None,
             escalas: list | None = None, cargadas: dict | None = None) -> dict:
    """Lo que corresponde liquidar en el período, sin grabar nada.
    Sin DDJJ (Railway caído o sin configurar) levanta ErrorLiquidacion."""
    par = parametros(cur)
    if padron is None:
        padron = leer_padron(cur, *limites(periodo))
    if ddjj is None:
        try:
            ddjj = contable_oseda.ddjj_del_periodo(periodo, {t["cuil"] for t in padron["titulares"]})
        except contable_oseda.ContableNoDisponible as e:
            raise ErrorLiquidacion(f"No se pudieron leer las DDJJ de OSEDA ({e}). No se liquidó nada.") from e
    if escalas is None:
        escalas = leer_escalas(cur)
    if cargadas is None:
        cargadas = cuotas_cargadas(cur, periodo)
    return {"empleadores": armar(periodo, padron, ddjj, par["alicuota"], escalas, cargadas), **par}


# ─────────────────────────────────────────────────────────────────────────────
# Grabar
# ─────────────────────────────────────────────────────────────────────────────

def _pesos(v) -> str:
    return f"{Decimal(str(v or 0)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _nota(e: dict, aeda: dict | None) -> str | None:
    partes = []
    if e["activos"] and not e["con_ddjj"]:
        partes.append("Ningún afiliado activo del empleador figura en su DDJJ de OSEDA.")
    if e.get("por_escala"):
        partes.append(f"{e['por_escala']} activo(s) sin DDJJ liquidado(s) por la escala salarial (conformado).")
    if e["fuera_nomina"]:
        partes.append(f"{e['fuera_nomina']} afiliado(s) en su DDJJ sin relación laboral con el empleador en el padrón.")
    if e.get("cargadas"):
        partes.append(f"{e['cargadas']} cuota(s) cargada(s) por la empresa en su enlace (no están en su DDJJ).")
    if aeda:
        partes.append(aeda["texto"])
    return " ".join(partes)[:500] or None


def _aeda(ya: dict, hoy: datetime.date) -> dict | None:
    """Lo que AEDA había liquidado, la primera vez que se reliquida una suya."""
    if ya["origen"] != "aeda":
        if ya.get("aeda_importe") is None:
            return None
        imp, afi, ida = ya["aeda_importe"], ya["aeda_afiliados"], ya["id_aeda"]
    else:
        m = RE_MARCA_AEDA.match(ya["observaciones"] or "")
        imp, afi, ida = ya["importe"], ya["afiliados"], int(m.group(1)) if m else None
    return {"importe": imp, "afiliados": afi, "id": ida,
            "texto": f"AEDA había liquidado $ {_pesos(imp)} por {afi} afiliado(s)"
                     + (f" (fis_deuda {ida})" if ida else "") + "."}


def generar(cur, periodo: str, id_usuario: int | None, calculo: dict | None = None,
            solo_cuit: str | None = None, nota_extra: str | None = None) -> dict:
    """Liquida (o reliquida) el período. Devuelve los contadores para la pantalla.

    Lo que la empresa presentó con su Libro de Sueldos Digital (origen «lsd»,
    fisca_lsd.py) no se toca: manda el archivo (cuenta en «por_lsd»). Con
    `solo_cuit` liquida únicamente ese empleador: lo usa fisca_lsd al anular
    una presentación, para que vuelva a la DDJJ, y `liquidar_cuit` (el enlace
    de la empresa). `nota_extra` va al final de las observaciones.
    """
    calculo = calculo or calcular(cur, periodo)
    if solo_cuit:
        calculo = {**calculo, "empleadores": {c: e for c, e in calculo["empleadores"].items() if c == solo_cuit}}
    hoy = datetime.date.today()
    # El vencimiento es el del F.931 de cada CUIT (fisca_intereses, decidido el 14/11/2026).
    cal = FI.Calendario(cur)
    r = {"periodo": periodo, "nuevas": 0, "reliquidadas": 0, "iguales": 0, "de_aeda": 0, "anuladas": 0,
         "en_cero": 0, "por_lsd": 0, "importe": Decimal("0")}

    # Con `solo_cuit` se bloquea solo la fila de ese empleador, no el período entero.
    cur.execute("""SELECT id, cuit, origen, estado, importe, afiliados, afiliados_activos, activos_con_ddjj,
                          observaciones, aeda_importe, aeda_afiliados, id_aeda
                     FROM fisca_liquidacion WHERE periodo = %s""" + (" AND cuit = %s" if solo_cuit else "")
                + " FOR UPDATE", (periodo, solo_cuit) if solo_cuit else (periodo,))
    existentes = {f["cuit"]: f for f in cur.fetchall() if not solo_cuit or f["cuit"] == solo_cuit}
    # Las presentadas con el Libro de Sueldos Digital y los ajustes de saldo quedan como están.
    por_lsd = {c for c, f in existentes.items() if f["origen"] in NO_RELIQUIDA and f["estado"] == "vigente"}
    r["por_lsd"] = sum(1 for c in por_lsd if existentes[c]["origen"] == "lsd")

    for cuit, e in sorted(calculo["empleadores"].items()):
        if cuit in por_lsd:
            continue
        vto = cal.vencimiento(cuit, periodo)
        ya = existentes.get(cuit)
        aeda = _aeda(ya, hoy) if ya else None
        nota = " ".join(x for x in (_nota(e, aeda), nota_extra) if x)[:500] or None
        if ya:
            iguales = (ya["estado"] == "vigente" and ya["origen"] == "ddjj"
                       and Decimal(str(ya["importe"])) == e["importe"] and ya["afiliados"] == e["afiliados"]
                       and ya["afiliados_activos"] == e["activos"] and ya["activos_con_ddjj"] == e["con_ddjj"])
            if ya["origen"] == "aeda":
                r["de_aeda"] += 1
            else:
                r["iguales" if iguales else "reliquidadas"] += 1
            cur.execute("""UPDATE fisca_liquidacion
                              SET fecha = %s, vencimiento = %s, alicuota = %s, afiliados = %s, remuneracion = %s,
                                  importe = %s, origen = 'ddjj', estado = 'vigente', observaciones = %s,
                                  afiliados_activos = %s, activos_con_ddjj = %s,
                                  aeda_importe = %s, aeda_afiliados = %s, id_aeda = %s, id_usuario = %s
                            WHERE id = %s""",
                        (hoy, vto, calculo["alicuota"], e["afiliados"], e["remuneracion"], e["importe"], nota,
                         e["activos"], e["con_ddjj"], aeda and aeda["importe"], aeda and aeda["afiliados"],
                         aeda and aeda["id"], id_usuario, ya["id"]))
            id_liq = ya["id"]
            cur.execute("DELETE FROM fisca_liquidacion_detalle WHERE id_liquidacion = %s", (id_liq,))
        else:
            cur.execute("""INSERT INTO fisca_liquidacion
                             (cuit, periodo, fecha, vencimiento, alicuota, afiliados, remuneracion, importe, origen,
                              estado, observaciones, afiliados_activos, activos_con_ddjj, id_usuario)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'ddjj', 'vigente', %s, %s, %s, %s)""",
                        (cuit, periodo, hoy, vto, calculo["alicuota"], e["afiliados"], e["remuneracion"],
                         e["importe"], nota, e["activos"], e["con_ddjj"], id_usuario))
            id_liq = cur.lastrowid
            r["nuevas"] += 1
        cur.executemany("""INSERT INTO fisca_liquidacion_detalle
                             (id_liquidacion, cuil, id_afiliado, apellido_nombres, remuneracion, cuota, fuente, activo,
                              antiguedad)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        [(id_liq, l["cuil"], l["id_afiliado"], (l["nombre"] or None) and l["nombre"][:100],
                          l["remuneracion"], l["cuota"], l["fuente"], 1 if l["activo"] else 0,
                          l.get("antiguedad") if l["fuente"] == "escala" else None)
                         for l in e["lineas"]])
        r["importe"] += e["importe"]
        if not e["importe"]:
            r["en_cero"] += 1

    # Lo liquidado antes que ya no tiene base (la DDJJ se rectificó, el afiliado
    # dejó de serlo), también lo de AEDA: se anula con la nota y lo de AEDA queda.
    for cuit, ya in existentes.items():
        if cuit in calculo["empleadores"] or ya["estado"] == "anulada" or cuit in por_lsd:
            continue
        aeda = _aeda(ya, hoy)
        texto = f"Anulada al liquidar por DDJJ el {hoy:%d/%m/%Y}: sin afiliados activos ni DDJJ en el período."
        cur.execute("""UPDATE fisca_liquidacion SET estado = 'anulada', id_usuario = %s, observaciones = %s,
                              aeda_importe = %s, aeda_afiliados = %s, id_aeda = %s WHERE id = %s""",
                    (id_usuario, (texto + (" " + aeda["texto"] if aeda else ""))[:500],
                     aeda and aeda["importe"], aeda and aeda["afiliados"], aeda and aeda["id"], ya["id"]))
        r["anuladas"] += 1
    return r


# ─────────────────────────────────────────────────────────────────────────────
# Un empleador con su DDJJ: el enlace de la empresa (pedido del 04/12/2026)
# ─────────────────────────────────────────────────────────────────────────────
# «Que AEDA lea las DDJJ de OSEDA y cuando el empleador entra al link vea la
# cuota según su DDJJ presentada», solo la del período (el mes anterior, el que
# está pagando). Al entrar la empresa por su enlace (fisca_lsd.empresa) se lee
# su DDJJ de OSEDA de ese mes y se liquida con ella y con las cuotas que cargó
# (cuotas_cargadas), con la misma regla que «Liquidar» (armar + generar), si
# hay una u otra y la liquidación falta o cambió (una DDJJ nueva o rectificada,
# el padrón). Lo presentado con el Libro de Sueldos Digital entero (origen
# «lsd») no se toca. Sin DDJJ ni cuotas cargadas, nada. Lo de los demás
# empleadores no se toca.


def hay_que_liquidar(ya: dict | None, e: dict | None) -> bool:
    """¿La liquidación guardada (`ya`, None si no hay) no es la que da la DDJJ
    de hoy (`e`, lo que arma `armar` para ese CUIT; None si no hay nada que
    liquidar)? Lo presentado por la empresa (origen «lsd» vigente) y los ajustes
    de saldo, nunca."""
    if ya and ya["estado"] == "vigente" and ya["origen"] in NO_RELIQUIDA:
        return False
    if not ya or ya["estado"] != "vigente":
        return e is not None                              # nueva (o vuelve a estar vigente)
    if e is None:
        return True                                       # se quedó sin base: se anula, como en «Liquidar»
    return (ya["origen"] != "ddjj" or Decimal(str(ya["importe"])) != e["importe"]
            or ya["afiliados"] != e["afiliados"] or ya["afiliados_activos"] != e["activos"]
            or ya["activos_con_ddjj"] != e["con_ddjj"])


def liquidar_cuit(cur, cuit: str, periodos: list[str], id_usuario: int | None = None,
                  ddjj: list[dict] | None = None, nota: str | None = None, forzar: bool = False) -> dict:
    """
    Liquida (o reliquida) con su DDJJ de OSEDA y las cuotas que cargó en su
    enlace (cuotas_cargadas) los `periodos` de un empleador en que tiene una u
    otra (el enlace pasa uno: el mes anterior). `forzar`: aunque dé lo mismo
    (al guardar lo que cargó, para que los renglones digan de dónde salen). No
    hace commit: lo hace quien llama. Sin Railway levanta ErrorLiquidacion.

    {"con_ddjj": [períodos con DDJJ], "con_cargadas": [...], "liquidados": [...],
     "iguales": [...], "por_lsd": [...]}
    """
    periodos = sorted({p for p in periodos if p})
    if ddjj is None:
        try:
            ddjj = contable_oseda.ddjj_de_cuit(cuit, periodos)
        except contable_oseda.ContableNoDisponible as e:
            raise ErrorLiquidacion(f"No se pudo leer la DDJJ de OSEDA ({e}).") from e
    por_periodo: dict[str, list] = defaultdict(list)
    for f in ddjj:
        if _digitos(f["cuit"]) == cuit and str(f["periodo"]) in periodos:
            por_periodo[str(f["periodo"])].append(f)
    mias = {p: cuotas_cargadas(cur, p, cuit) for p in periodos}
    r = {"con_ddjj": sorted(por_periodo), "con_cargadas": sorted(p for p, m in mias.items() if m.get(cuit)),
         "liquidados": [], "iguales": [], "por_lsd": []}
    marcas = ",".join(["%s"] * len(periodos))
    cur.execute(f"""SELECT id, periodo, origen, estado, importe, afiliados, afiliados_activos, activos_con_ddjj
                      FROM fisca_liquidacion WHERE cuit = %s AND periodo IN ({marcas})""", [cuit, *periodos])
    existentes = {str(f["periodo"]): f for f in cur.fetchall()}
    # Con `forzar` también lo ya liquidado sin DDJJ ni cuotas cargadas (la empresa
    # borró lo que había cargado: vuelve a lo que da la regla, la escala).
    a_liquidar = sorted(set(r["con_ddjj"]) | set(r["con_cargadas"])
                        | ({p for p, f in existentes.items() if f["estado"] == "vigente"} if forzar else set()))
    if not a_liquidar:
        return r
    padron = leer_padron(cur, limites(a_liquidar[0])[0], limites(a_liquidar[-1])[1])
    escalas = leer_escalas(cur)
    par = parametros(cur)
    for p in a_liquidar:
        ya = existentes.get(p)
        if ya and ya["estado"] == "vigente" and ya["origen"] in NO_RELIQUIDA:
            r["por_lsd"].append(p)
            continue
        calculo = {"empleadores": armar(p, padron, por_periodo.get(p, []), par["alicuota"], escalas, mias[p]),
                   **par}
        if not forzar and not hay_que_liquidar(ya, calculo["empleadores"].get(cuit)):
            r["iguales"].append(p)
            continue
        generar(cur, p, id_usuario, calculo, solo_cuit=cuit, nota_extra=nota)
        r["liquidados"].append(p)
    return r


def generar_rango(desde: str, hasta: str, id_usuario: int | None, simular: bool = False) -> list[dict]:
    """
    Liquida de `desde` a `hasta`. El padrón se lee una vez y las DDJJ de todo el
    rango en una sola pasada por Railway (de a 12 períodos); cada período se
    graba en su propia transacción, así un error deja grabados los anteriores.
    Con `simular` cada período se calcula, se graba y se deshace (rollback).
    """
    periodos = periodos_entre(desde, hasta)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            padron = leer_padron(cur, limites(periodos[0])[0], limites(periodos[-1])[1])
            escalas = leer_escalas(cur)
        cuiles = {t["cuil"] for t in padron["titulares"]}
        ddjj = defaultdict(list)
        try:
            for i in range(0, len(periodos), 12):
                for f in contable_oseda.ddjj_de_cuiles(periodos[i:i + 12], cuiles):
                    ddjj[str(f["periodo"])].append(f)
        except contable_oseda.ContableNoDisponible as e:
            raise ErrorLiquidacion(f"No se pudieron leer las DDJJ de OSEDA ({e}). No se liquidó nada.") from e
        resultados = []
        for p in periodos:
            conn.begin()
            try:
                with conn.cursor() as cur:
                    calculo = calcular(cur, p, padron, ddjj.get(p, []), escalas)
                    r = generar(cur, p, id_usuario, calculo)
                r["activos"] = sum(e["activos"] for e in calculo["empleadores"].values())
                r["con_ddjj"] = sum(e["con_ddjj"] for e in calculo["empleadores"].values())
                conn.rollback() if simular else conn.commit()
            except Exception:
                conn.rollback()
                raise
            resultados.append(r)
        return resultados
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# Pantallas
# ─────────────────────────────────────────────────────────────────────────────

def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(url_for("fisca_liq.liquidacion")):
        flash("!No tenés permiso para la liquidación de cuota sindical.")
        return redirect(url_for("menu"))
    return None


def _falta_esquema(cur) -> bool:
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.columns
                    WHERE table_schema = DATABASE() AND table_name = 'fisca_liquidacion'
                      AND column_name = 'afiliados_activos'""")
    return not cur.fetchone()["n"]


def _periodo_sugerido() -> str:
    """El mes anterior: es el que se liquida (vence el mes en curso)."""
    hoy = datetime.date.today().replace(day=1) - datetime.timedelta(days=1)
    return hoy.strftime("%Y%m")


def _porc(con, total):
    return (Decimal(con) * 100 / Decimal(total)).quantize(CENT) if total else None


@fisca_liq_bp.route("/liquidacion")
def liquidacion():
    salida = _guardia()
    if salida:
        return salida
    periodo = periodo_valido(request.args.get("periodo"))
    with get_connection() as conn:
        with conn.cursor() as cur:
            par = parametros(cur)
            if _falta_esquema(cur):
                flash(f"!Falta correr {SQL_ESQUEMA}: hasta entonces no se puede liquidar.")
                return render_template("fisca/liquidacion.html", periodo=None, periodos=[], filas=[], par=par,
                                       sugerido=_periodo_sugerido(), origenes=ORIGENES, origen_tipo=ORIGEN_TIPO,
                                       tramos=TRAMOS, falta_esquema=True)
            cur.execute("""SELECT l.periodo, COUNT(*) AS empleadores, SUM(l.afiliados) AS afiliados,
                                  SUM(l.afiliados_activos) AS activos, SUM(l.activos_con_ddjj) AS con_ddjj,
                                  SUM(l.importe = 0) AS en_cero, SUM(l.origen = 'aeda') AS de_aeda,
                                  SUM(l.remuneracion) AS remuneracion, SUM(l.importe) AS importe,
                                  SUM(COALESCE(l.aeda_importe, IF(l.origen = 'aeda', l.importe, NULL))) AS importe_aeda,
                                  MAX(l.fecha) AS liquidado, MIN(l.vencimiento) AS vto
                             FROM fisca_liquidacion l WHERE l.estado = 'vigente'
                            GROUP BY l.periodo ORDER BY l.periodo DESC""")
            periodos = cur.fetchall()
            for p in periodos:
                p["porc"] = _porc(p["con_ddjj"] or 0, p["activos"] or 0)
            filas = []
            if periodo:
                cur.execute("""SELECT l.*, e.razon_social, u.nombre AS usuario
                                 FROM fisca_liquidacion l
                                 LEFT JOIN p_empresas e ON e.CUIT = CAST(l.cuit AS UNSIGNED)
                                 LEFT JOIN s_usuarios u ON u.id = l.id_usuario
                                WHERE l.periodo = %s
                                ORDER BY l.estado DESC, l.importe DESC, l.afiliados_activos DESC""", (periodo,))
                filas = cur.fetchall()
                for f in filas:
                    f["tramo"] = tramo(f["afiliados_activos"], f["activos_con_ddjj"])
    vigentes = [f for f in filas if f["estado"] == "vigente"]
    tot = {k: sum((f[k] or 0) for f in vigentes) for k in
           ("importe", "remuneracion", "afiliados", "afiliados_activos", "activos_con_ddjj", "activos_sin_ddjj")}
    tot["porc"] = _porc(tot["activos_con_ddjj"], tot["afiliados_activos"])
    tot["aeda"] = sum((f["aeda_importe"] if f["aeda_importe"] is not None else
                       (f["importe"] if f["origen"] == "aeda" else 0)) for f in vigentes)
    return render_template("fisca/liquidacion.html", periodo=periodo, periodos=periodos, filas=filas,
                           tot=tot, n_vigentes=len(vigentes), sugerido=_periodo_sugerido(), par=par,
                           origenes=ORIGENES, origen_tipo=ORIGEN_TIPO, tramos=TRAMOS, falta_esquema=False,
                           con_aeda=any(f["aeda_importe"] is not None or f["origen"] == "aeda" for f in filas))


@fisca_liq_bp.route("/liquidacion/generar", methods=["POST"])
def liquidacion_generar():
    salida = _guardia()
    if salida:
        return salida
    desde = periodo_valido(request.form.get("desde") or request.form.get("periodo"))
    hasta = periodo_valido(request.form.get("hasta")) or desde
    if not desde:
        flash("!Elegí el período a liquidar.")
        return redirect(url_for("fisca_liq.liquidacion"))
    if hasta < desde:
        flash("!El período «hasta» es anterior al «desde».")
        return redirect(url_for("fisca_liq.liquidacion"))
    if limites(hasta)[0] > datetime.date.today():
        flash("!Un período que todavía no empezó no se liquida.")
        return redirect(url_for("fisca_liq.liquidacion", periodo=desde))
    if len(periodos_entre(desde, hasta)) > MAX_PERIODOS:
        flash(f"!Se liquidan hasta {MAX_PERIODOS} períodos de una vez.")
        return redirect(url_for("fisca_liq.liquidacion"))
    with get_connection() as conn:
        with conn.cursor() as cur:
            if _falta_esquema(cur):
                flash(f"!Falta correr {SQL_ESQUEMA}: hasta entonces no se puede liquidar.")
                return redirect(url_for("fisca_liq.liquidacion"))
    usuario = usuario_actual() or {}
    try:
        res = generar_rango(desde, hasta, usuario.get("id"))
    except ErrorLiquidacion as e:
        flash("!" + str(e))
        return redirect(url_for("fisca_liq.liquidacion", periodo=desde))
    suma = {k: sum(r[k] for r in res) for k in ("nuevas", "reliquidadas", "iguales", "de_aeda", "anuladas", "en_cero",
                                                "por_lsd")}
    partes = [f"{n} {t}" for n, t in ((suma["nuevas"], "nuevas"), (suma["reliquidadas"], "reliquidadas"),
                                       (suma["iguales"], "sin cambios"), (suma["de_aeda"], "de AEDA reliquidadas"),
                                       (suma["anuladas"], "anuladas")) if n]
    rango = f"{desde[:4]}-{desde[4:]}" + (f" a {hasta[:4]}-{hasta[4:]}" if hasta != desde else "")
    flash(f"{'Período' if hasta == desde else 'Períodos'} {rango} liquidado{'s' if hasta != desde else ''}: "
          + (", ".join(partes) or "no hay nada para liquidar")
          + f". Cuota liquidada: $ {_pesos(sum(r['importe'] for r in res))}."
          + (f" {suma['en_cero']} en cero (activos sin DDJJ)." if suma["en_cero"] else "")
          + (f" {suma['por_lsd']} no se tocaron: las presentó la empresa con su Libro de Sueldos Digital."
             if suma["por_lsd"] else ""))
    return redirect(url_for("fisca_liq.liquidacion", periodo=hasta))


@fisca_liq_bp.route("/liquidacion/<int:id_liq>")
def liquidacion_ficha(id_liq):
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT l.*, e.razon_social, e.id AS id_empresa, u.nombre AS usuario
                             FROM fisca_liquidacion l
                             LEFT JOIN p_empresas e ON e.CUIT = CAST(l.cuit AS UNSIGNED)
                             LEFT JOIN s_usuarios u ON u.id = l.id_usuario
                            WHERE l.id = %s""", (id_liq,))
            liq = cur.fetchone()
            if not liq:
                flash("!No existe esa liquidación.")
                return redirect(url_for("fisca_liq.liquidacion"))
            cur.execute("""SELECT d.*, COALESCE(d.apellido_nombres, a.apellido_nombres) AS nombre
                             FROM fisca_liquidacion_detalle d
                             LEFT JOIN p_afiliados a ON a.id_afiliado = d.id_afiliado
                            WHERE d.id_liquidacion = %s
                            ORDER BY d.fuente IN ('sin_ddjj', 'escala'), nombre, d.cuil""", (id_liq,))
            detalle = cur.fetchall()
            # Fecha de alta con este empleador y antigüedad al último día del
            # período (pedido del 21/12/2026, en lugar de «Activo del empleador»):
            # la misma regla que usa la escala (`antiguedad`).
            cuils = sorted({d["cuil"] for d in detalle if d["cuil"]})
            relaciones = []
            if cuils:
                cur.execute(f"""SELECT cuil, cuit_empleador, fecha_inicio, fecha_antiguedad FROM p_relaciones_laborales
                                 WHERE cuil IN ({','.join(['%s'] * len(cuils))})""", cuils)
                relaciones = [r for r in cur.fetchall() if _digitos(r["cuit_empleador"]) == _digitos(liq["cuit"])]
            # El enlace de la empresa, como en la solapa «Cuota sindical» del
            # empleador (pedido del 21/12/2026): solo con Presentaciones LSD.
            cuota, enlace_nuevo = None, None
            if liq.get("id_empresa") and puede(url_for("fisca_lsd.lista")):
                import fisca_lsd
                if fisca_lsd.falta_esquema(cur):
                    cuota = {"falta_esquema": True, "sql": fisca_lsd.SQL_ESQUEMA}
                else:
                    cur.execute("SELECT id, CUIT, razon_social, email FROM p_empresas WHERE id = %s",
                                (liq["id_empresa"],))
                    emp = cur.fetchone()
                    emails = fisca_lsd.emails_empresa(cur, emp)
                    cuota = {"falta_esquema": False, "emails": emails,
                             "enlace": fisca_lsd.con_direccion(cur, fisca_lsd.enlace_vigente(cur, _digitos(liq["cuit"])),
                                                               emp, emails)}
                    nuevo = session.pop("sind_enlace_nuevo", None)
                    if nuevo and str(nuevo.get("id_empresa")) == str(liq["id_empresa"]):
                        enlace_nuevo = {"url": nuevo["url"],
                                        "mailto": fisca_lsd.mailto(emp, cuota["emails"], nuevo["url"],
                                                                   fisca_lsd._institucion())}
                    elif nuevo:
                        session["sind_enlace_nuevo"] = nuevo
    periodo = str(liq["periodo"])
    hasta = limites(periodo)[1]
    padron = {"relaciones": relaciones}
    for d in detalle:
        rel = [r for r in relaciones if r["cuil"] == d["cuil"] and (not r["fecha_inicio"] or r["fecha_inicio"] <= hasta)]
        altas = [r["fecha_inicio"] for r in rel if r["fecha_inicio"]]
        d["fecha_alta_emp"] = min(altas) if altas else None
        desde = [r["fecha_antiguedad"] or r["fecha_inicio"] for r in rel if r["fecha_antiguedad"] or r["fecha_inicio"]]
        d["desde_antig"] = min(desde) if desde else None
        d["antig_anios"] = antiguedad(d["cuil"], _digitos(liq["cuit"]), periodo, padron) if desde else None
    return render_template("fisca/liquidacion_ficha.html", liq=liq, detalle=detalle, origenes=ORIGENES,
                           origen_tipo=ORIGEN_TIPO, fuentes=FUENTES, fuente_tipo=FUENTE_TIPO,
                           tramo=tramo(liq.get("afiliados_activos") or 0, liq.get("activos_con_ddjj") or 0),
                           puede_empleador=puede(url_for("empleadores.abm_empleadores")),
                           cuota=cuota, enlace_nuevo=enlace_nuevo)


@fisca_liq_bp.route("/liquidacion/<int:id_liq>/pdf")
def liquidacion_pdf(id_liq):
    """El reporte de la liquidación (pedido del 17/12/2026: «Imprimir» tiene que ser un reporte con CUIL,
    nombre y cuota, sin la remuneración): el membrete, el empleador, el período, el vencimiento y un
    renglón por afiliado con su cuota, con el total."""

    from flask import send_file

    import pagos_pdf as PP
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT l.*, e.razon_social FROM fisca_liquidacion l
                             LEFT JOIN p_empresas e ON e.CUIT = CAST(l.cuit AS UNSIGNED)
                            WHERE l.id = %s""", (id_liq,))
            liq = cur.fetchone()
            if not liq:
                flash("!No existe esa liquidación.")
                return redirect(url_for("fisca_liq.liquidacion"))
            cur.execute("""SELECT d.cuil, COALESCE(d.apellido_nombres, a.apellido_nombres) AS nombre, d.cuota
                             FROM fisca_liquidacion_detalle d
                             LEFT JOIN p_afiliados a ON a.id_afiliado = d.id_afiliado
                            WHERE d.id_liquidacion = %s ORDER BY nombre, d.cuil""", (id_liq,))
            lineas = cur.fetchall()
    periodo = str(liq["periodo"])
    per = f"{periodo[:4]}-{periodo[4:]}"
    doc = PP._Doc("Cuota sindical", per, "Anulada" if liq.get("estado") == "anulada" else None)
    doc.datos("EMPLEADOR", [("Razón social", PP._txt(liq.get("razon_social"))), ("CUIT", PP._cuit(liq["cuit"]))])
    alicuota = liq.get("alicuota")
    doc.datos("LIQUIDACIÓN", [
        ("Período", per),
        ("Alícuota", f"{Decimal(str(alicuota)):.2f} %".replace(".", ",") if alicuota else None),
        ("Afiliados", str(len(lineas))),
        ("Vence", PP._fecha(liq.get("vencimiento"))),
        ("Cuota a pagar", PP._pesos(liq.get("importe")))])
    filas = [[PP._txt(l["cuil"]), PP._txt(l["nombre"]) or "—", PP._pesos(l["cuota"]).replace("$ ", "")]
             for l in lineas]
    doc.tabla("AFILIADOS", ["CUIL", "Apellido y nombres", "Cuota"], filas, [3.0, 10.4, 3.6],
              derecha=(2,), total=("Total", PP._pesos(liq.get("importe")).replace("$ ", "")))
    buf = doc.pdf(f"Cuota sindical {per} CUIT {liq['cuit']}")
    buf.seek(0)
    return send_file(buf, mimetype="application/pdf", as_attachment=False,
                     download_name=f"Cuota sindical {per} CUIT {liq['cuit']}.pdf")


# ─────────────────────────────────────────────────────────────────────────────
# Consola: python fisca_liquidacion.py 202401 202609 [--simular] [--usuario mail@…]
# ─────────────────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    """Liquida un rango desde la consola: sin el tope de tiempo de IIS."""
    import argparse
    from pathlib import Path

    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
    ap = argparse.ArgumentParser(description="Liquidación de cuota sindical por DDJJ de OSEDA")
    ap.add_argument("desde"), ap.add_argument("hasta", nargs="?")
    ap.add_argument("--usuario", help="email de quien figura como el que liquidó (por defecto el primer Administrador)")
    ap.add_argument("--simular", action="store_true", help="calcula y muestra, sin grabar nada")
    a = ap.parse_args(argv)
    desde, hasta = periodo_valido(a.desde), periodo_valido(a.hasta or a.desde)
    if not desde or not hasta or hasta < desde:
        ap.error("períodos inválidos (AAAAMM)")
    with get_connection() as conn:
        with conn.cursor() as cur:
            if _falta_esquema(cur):
                print(f"Falta correr {SQL_ESQUEMA}.")
                return 1
            if a.usuario:
                cur.execute("SELECT id FROM s_usuarios WHERE email = %s AND activo = 1", (a.usuario,))
            else:
                cur.execute("""SELECT u.id FROM s_usuarios u JOIN s_usuario_rol ur ON ur.usuario_id = u.id
                                 JOIN s_roles r ON r.id = ur.rol_id WHERE u.activo = 1 AND r.nombre = 'Administrador'
                                ORDER BY u.id LIMIT 1""")
            u = cur.fetchone()
    try:
        res = generar_rango(desde, hasta, u and u["id"], simular=a.simular)
    except ErrorLiquidacion as e:
        print(e)
        return 1
    print("SIMULACIÓN — no se grabó nada" if a.simular else "Liquidado")
    print("período  nuevas  relig.  iguales  de AEDA  anuladas  en cero  activos  c/DDJJ      %            cuota")
    for r in res:
        porc = f"{r['con_ddjj'] * 100 / r['activos']:5.1f}" if r["activos"] else "    —"
        print(f"{r['periodo']}  {r['nuevas']:6}  {r['reliquidadas']:6}  {r['iguales']:7}  {r['de_aeda']:7}  "
              f"{r['anuladas']:8}  {r['en_cero']:7}  {r['activos']:7}  {r['con_ddjj']:6}  {porc}  {_pesos(r['importe']):>15}")
    print(f"Total cuota: $ {_pesos(sum(r['importe'] for r in res))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
