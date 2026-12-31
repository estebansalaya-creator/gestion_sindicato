"""
ajustar_liquidacion.py — Corrige el importe de UNA liquidación para que la cuenta
del empleador quede en cero hasta un período, y aplica sus cobros (pedido del
31/12/2026, CAMPAMAR SA).

    importe nuevo = importe − (liquidado hasta el período − todo lo cobrado)

En una sola transacción: bloquea las liquidaciones, los cobros y las aplicaciones
del CUIT; recalcula el importe y lo cambia; marca la liquidación con origen
«ajuste» (no se reliquida: fisca_liquidacion.NO_RELIQUIDA), con el importe y el
origen anteriores en la nota; aplica lo cobrado sin aplicar como
`aplicar_cobros.py --todo`; y controla. Si un control falla no graba nada.
El detalle por afiliado no se toca: sigue sumando el importe original.

A diferencia de ajustar_saldos_favor.py, sirve con afiliados activos y con deuda,
y no crea una liquidación: cambia la que hay (una por CUIT y período).

Uso
---
    python ajustar_liquidacion.py --cuit 30712345678 --periodo 202607 --hasta 202608
                                  --importe 175868.13 --aplicado 551972.09
    ... --produccion   la base de .env.railway (sin esto, la local del .env)
    ... --aplicar      graba (sin esto simula: graba, informa y deshace)
--importe es el importe nuevo y --aplicado lo que se aplica ahora: si lo
calculado no coincide con lo esperado, no se graba.
"""

import argparse
import datetime
import os
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dotenv import load_dotenv

PRODUCCION = "--produccion" in sys.argv[1:]
_env = Path(__file__).with_name(".env.railway" if PRODUCCION else ".env")
if PRODUCCION and not _env.exists():
    sys.exit(f"\n  Falta {_env.name}: ahí están los datos de la base de producción.\n")
load_dotenv(_env, override=PRODUCCION)

import fisca_aplicaciones as fa        # noqa: E402
from ajustar_saldos_favor import falta_origen  # noqa: E402
from db import get_connection          # noqa: E402

CERO = Decimal("0")


class NoCierra(Exception):
    """Un control no dio: no se graba nada."""


def _importe(t: str) -> Decimal:
    try:
        v = Decimal(t)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("va con punto decimal y sin miles: 175868.13")
    if not v.is_finite() or v < 0 or v != v.quantize(fa.CENT):
        raise argparse.ArgumentTypeError("tiene que ser positivo y con dos decimales")
    return v


def _periodo(t: str) -> str:
    if not re.fullmatch(r"(19|20)\d{2}(0[1-9]|1[0-2])", t):
        raise argparse.ArgumentTypeError("va como AAAAMM: 202607")
    return t


def _controlar(que: str, da, esperado) -> None:
    if da != esperado:
        raise NoCierra(f"{que}: da {da} y se esperaba {esperado}.")


def _aplicaciones(cur, cuit: str) -> dict:
    return {a["id"]: (a["id_detalle"], a["id_liquidacion"], a["importe"], a["origen"], a["fecha"])
            for a in fa.aplicaciones_de(cur, cuit)}


def ajustar(cur, cuit: str, periodo: str, hasta: str, importe: Decimal, aplicado: Decimal) -> dict:
    """Con el cursor de una transacción. Levanta NoCierra si algo no coincide."""
    cur.execute("SELECT id FROM fisca_liquidacion WHERE cuit = %s ORDER BY id FOR UPDATE", (cuit,))
    cur.fetchall()
    cur.execute("SELECT id FROM ingreso_ordenes_detalle WHERE cuit = %s ORDER BY id FOR UPDATE", (cuit,))
    cur.fetchall()
    cur.execute("""SELECT a.id FROM fisca_aplicacion a JOIN fisca_liquidacion l ON l.id = a.id_liquidacion
                    WHERE l.cuit = %s ORDER BY a.id FOR UPDATE""", (cuit,))
    cur.fetchall()

    antes, cobros, previas = fa.liquidaciones_de(cur, cuit), fa.cobros_de(cur, cuit), _aplicaciones(cur, cuit)
    liq = next((l for l in antes if l["periodo"] == periodo), None)
    if not liq:
        raise NoCierra(f"No hay liquidación vigente de {fa._per(periodo)}.")
    if liq["origen"] == "ajuste":
        raise NoCierra(f"La liquidación de {fa._per(periodo)} ya es un ajuste.")
    dif = (sum((l["importe"] for l in antes if l["periodo"] <= hasta), CERO)
           - sum((c["importe"] for c in cobros), CERO))
    nuevo = liq["importe"] - dif
    _controlar("Importe nuevo de la liquidación", nuevo, importe)
    libre = sum((c["sin_aplicar"] for c in cobros), CERO)
    _controlar("Cobrado sin aplicar", libre, aplicado)

    nota = (f"Ajuste del {datetime.date.today():%d/%m/%Y}: el importe era {fa._pesos(liq['importe'])} (origen "
            f"{liq['origen']}) y pasó a {fa._pesos(nuevo)} para dejar la cuenta en cero hasta {fa._per(hasta)} con los "
            "cobros aplicados, a pedido de Esteban. El detalle por afiliado es el original.")
    if liq["observaciones"]:
        nota += " Antes: " + liq["observaciones"]
    if len(nota) > 500:
        raise NoCierra("La nota no entra en observaciones (500).")
    cur.execute("UPDATE fisca_liquidacion SET importe = %s, origen = 'ajuste', observaciones = %s WHERE id = %s",
                (nuevo, nota, liq["id"]))

    fa.aplicar_automatico(cur, cuits=[cuit], deuda_vieja=True)
    fa.aplicar_resto(cur, cuit)

    despues, cobros, todas = fa.liquidaciones_de(cur, cuit), fa.cobros_de(cur, cuit), _aplicaciones(cur, cuit)
    _controlar("Liquidaciones vigentes", [l["id"] for l in despues], [l["id"] for l in antes])
    for a, d in zip(antes, despues):
        p = fa._per(d["periodo"])
        _controlar(f"Importe de {p}", d["importe"], nuevo if d["id"] == liq["id"] else a["importe"])
        _controlar(f"Saldo de {p}", d["saldo"], CERO if d["periodo"] <= hasta else a["saldo"])
    for c in cobros:
        _controlar(f"Sin aplicar del recibo {c['nro_recibo']}", c["sin_aplicar"], CERO)
    _controlar("Aplicaciones previas", {i: todas.get(i) for i in previas}, previas)
    nuevas = [v for i, v in todas.items() if i not in previas]
    _controlar("Aplicado ahora", sum((v[2] for v in nuevas), CERO), aplicado)
    total = sum((l["importe"] for l in despues), CERO) - sum((c["importe"] for c in cobros), CERO)
    _controlar("Total de la cuenta", total, sum((a["saldo"] for a in antes if a["periodo"] > hasta), CERO))
    return {"id": liq["id"], "antes": liq["importe"], "nuevo": nuevo, "nota": nota, "total": total,
            "saldos": [(a["periodo"], a["saldo"], d["saldo"]) for a, d in zip(antes, despues) if a["saldo"] or d["saldo"]],
            "nuevas": [({c["id_detalle"]: c["nro_recibo"] for c in cobros}[v[0]],
                        {l["id"]: l["periodo"] for l in despues}[v[1]], v[2]) for v in nuevas]}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Corrige una liquidación para dejar la cuenta en cero hasta un período.")
    p.add_argument("--cuit", required=True)
    p.add_argument("--periodo", required=True, type=_periodo, help="la liquidación que se corrige")
    p.add_argument("--hasta", required=True, type=_periodo, help="último período que queda en cero")
    p.add_argument("--importe", required=True, type=_importe, help="importe nuevo esperado")
    p.add_argument("--aplicado", required=True, type=_importe, help="lo que se espera aplicar ahora")
    p.add_argument("--produccion", action="store_true", help="la base de .env.railway")
    p.add_argument("--aplicar", action="store_true", help="grabar (sin esto, simula)")
    a = p.parse_args(argv)
    cuit = re.sub(r"\D", "", a.cuit)
    if len(cuit) != 11 or a.periodo > a.hasta:
        print("\n  El CUIT va con 11 dígitos y --periodo no puede ser posterior a --hasta.\n")
        return 1
    print(f"\n  Base: {'producción' if PRODUCCION else os.getenv('SIND_DB_HOST', 'localhost')}\n")
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_origen(cur) or fa.falta_esquema(cur):
                print("  Falta correr sql/fisca_liquidacion_ajuste_20261230.sql o sql/fisca_aplicaciones_20261114.sql.\n")
                return 1
        conn.begin()
        try:
            with conn.cursor() as cur:
                r = ajustar(cur, cuit, a.periodo, a.hasta, a.importe, a.aplicado)
            conn.commit() if a.aplicar else conn.rollback()
        except NoCierra as e:
            conn.rollback()
            print(f"  NO SE GRABÓ NADA. {e}\n")
            return 1
        except Exception:
            conn.rollback()
            raise
    print(f"  Liquidación {r['id']} de {fa._per(a.periodo)}: {fa._pesos(r['antes'])} → {fa._pesos(r['nuevo'])}")
    print(f"  Nota: {r['nota']}\n")
    print("  Aplicado ahora:")
    for recibo, per, imp in r["nuevas"]:
        print(f"    {recibo:18}  a {fa._per(per)}  {fa._pesos(imp):>16}")
    print(f"\n  {'Período':8}  {'Saldo antes':>16}  {'Saldo ahora':>16}")
    for per, x, y in r["saldos"]:
        print(f"  {fa._per(per):8}  {fa._pesos(x):>16}  {fa._pesos(y):>16}")
    print(f"\n  Total de la cuenta: {fa._pesos(r['total'])}. Todos los controles dieron bien.")
    print("  GRABADO.\n" if a.aplicar else "  SIMULACIÓN: no se grabó nada (--aplicar graba).\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
