"""
aplicar_cobros.py — Aplicación automática de los cobros a las cuotas sindicales.

La misma que el botón «Aplicar automáticamente» de Empleadores → Aplicación de
Cobros (fisca_aplicaciones.aplicar_automatico): cada cobro a su propio período
hasta el saldo de la cuota y, con --deuda-vieja, lo que sobra a la deuda más
vieja del mismo empleador. Saca lo aplicado a órdenes o liquidaciones anuladas
y recorta lo automático de una cuota que se reliquidó por menos. Lo aplicado a
mano no lo toca.

Uso
---
    python aplicar_cobros.py                         simula: graba, informa y deshace
    python aplicar_cobros.py --aplicar               graba
    python aplicar_cobros.py --aplicar --deuda-vieja
    python aplicar_cobros.py --cuit 30712345678      solo ese empleador (se puede repetir)
    ... --todo          con --cuit: lo que sobra, a cualquier cuota con saldo, también
                        a las posteriores al cobro (incluye --deuda-vieja)
    ... --produccion    la base de .env.railway (sin esto, la local del .env)

La primera vez, después de sql/fisca_aplicaciones_20261114.sql: hasta que se
corre, ningún cobro cancela ninguna cuota y la cuenta corriente muestra todos
los períodos impagos.
"""

import argparse
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

PRODUCCION = "--produccion" in sys.argv[1:]
_env = Path(__file__).with_name(".env.railway" if PRODUCCION else ".env")
if PRODUCCION and not _env.exists():
    sys.exit(f"\n  Falta {_env.name}: ahí están los datos de la base de producción.\n")
load_dotenv(_env, override=PRODUCCION)

import fisca_aplicaciones as fa        # noqa: E402
from db import get_connection          # noqa: E402


def _estado(cur, cuit: str) -> tuple:
    """(cobrado sin aplicar, saldo de las cuotas, períodos con saldo)."""
    liqs = fa.liquidaciones_de(cur, cuit)
    return (sum(c["sin_aplicar"] for c in fa.cobros_de(cur, cuit)), sum(l["saldo"] for l in liqs),
            [l["periodo"] for l in liqs if l["saldo"] > 0])


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Aplicación automática de los cobros a las cuotas sindicales.")
    p.add_argument("--aplicar", action="store_true", help="grabar (sin esto, simula)")
    p.add_argument("--deuda-vieja", action="store_true", help="lo que sobra de cada cobro, a la deuda más vieja")
    p.add_argument("--cuit", action="append", help="solo ese empleador (se puede repetir)")
    p.add_argument("--todo", action="store_true", help="con --cuit: también a cuotas posteriores al cobro")
    p.add_argument("--produccion", action="store_true", help="la base de .env.railway")
    a = p.parse_args(argv)
    cuits = list(dict.fromkeys(re.sub(r"\D", "", c) for c in a.cuit)) if a.cuit else None
    if cuits and any(len(c) != 11 for c in cuits):
        print("\n  El CUIT tiene que tener 11 dígitos.\n")
        return 1
    if a.todo and not cuits:
        print("\n  --todo va con --cuit: no se aplica así a todos los empleadores.\n")
        return 1
    print(f"\n  Base: {os.getenv('SIND_DB_HOST', 'localhost')}")
    with get_connection() as conn:
        with conn.cursor() as cur:
            if fa.falta_esquema(cur):
                print("\n  Falta correr sql/fisca_aplicaciones_20261114.sql.\n")
                return 1
        conn.begin()
        try:
            with conn.cursor() as cur:
                antes = {c: _estado(cur, c) for c in cuits or ()}
                r = fa.aplicar_automatico(cur, cuits=cuits, deuda_vieja=a.deuda_vieja or a.todo)
                if a.todo:
                    for c in cuits:
                        x = fa.aplicar_resto(cur, c)
                        r["a_deuda"] += x["n"]
                        r["importe_deuda"] += x["importe"]
                        r["sin_aplicar"] -= x["importe"]
                despues = {c: _estado(cur, c) for c in cuits or ()}
            if a.aplicar:
                conn.commit()
            else:
                conn.rollback()
        except Exception:
            conn.rollback()
            raise
    print()
    if despues:
        print(f"  {'CUIT':11}  {'Aplicado ahora':>16}  {'Sin aplicar':>16}  {'Queda debiendo':>16}  Cuotas con saldo")
        for c, (libre, saldo, pers) in despues.items():
            print(f"  {c:11}  {fa._pesos(antes[c][0] - libre):>16}  {fa._pesos(libre):>16}  {fa._pesos(saldo):>16}  "
                  + (f"{len(pers)} ({fa._per(pers[0])} a {fa._per(pers[-1])})" if pers else "ninguna"))
        print()
    print("  " + fa.texto_resultado(r))
    print(f"  Queda cobrado sin aplicar: {fa._pesos(r['sin_aplicar'])}")
    print("  GRABADO." if a.aplicar else "  SIMULACIÓN: no se grabó nada (--aplicar graba).")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
