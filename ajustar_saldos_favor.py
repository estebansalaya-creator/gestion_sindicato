"""
ajustar_saldos_favor.py — Deja en cero el saldo a favor de los empleadores que
ya no tienen afiliados activos (pedido del 30/12/2026: «aplicar los cobros y
generar una liquidación que deje la cuenta en cero»).

Por cada CUIT de la lista, en este orden:
  1. aplica los cobros a las cuotas con saldo: cada uno a su período, lo que
     sobra a la deuda más vieja (fisca_aplicaciones.aplicar_automatico) y, si
     todavía queda una cuota con saldo, con cualquier cobro sin aplicar;
  2. por lo que sobra crea una liquidación de origen «ajuste», sin afiliados;
  3. le aplica lo que quedaba sin aplicar y controla que todo dé cero.

Saltea, y lo dice, al que tiene titulares activos o no tiene saldo a favor: se
puede volver a correr. Es una sola transacción: si algo no cierra no graba nada.

Uso
---
    python ajustar_saldos_favor.py --produccion             simula: graba, informa y deshace
    python ajustar_saldos_favor.py --produccion --aplicar   graba
    ... --cuit 30712345678                                  solo ese (de la lista o no)
Sin --produccion trabaja en la base local del .env.

Antes: sql/fisca_liquidacion_ajuste_20261230.sql y la versión de la app que no
reliquida los ajustes (fisca_liquidacion.NO_RELIQUIDA).
"""

import argparse
import datetime
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

# El .env apunta a la base local (la de la demo); producción está en .env.railway.
PRODUCCION = "--produccion" in sys.argv[1:]
_env = Path(__file__).with_name(".env.railway" if PRODUCCION else ".env")
if PRODUCCION and not _env.exists():
    sys.exit(f"\n  Falta {_env.name}: ahí están los datos de la base de producción.\n")
load_dotenv(_env, override=PRODUCCION)

import fisca_aplicaciones as fa        # noqa: E402
import fisca_liquidacion as fl         # noqa: E402
from db import get_connection          # noqa: E402

#: Los del listado del 30/12/2026 con saldo a favor. Quedaron afuera, «para
#: analizar»: ARGENTINA CARGO SRL (30709721670), OBRA SOCIAL DE EMPLEADOS DE
#: DESPACHANTES DE ADUANA (30519651145) y CIS GLOBAL SERVICES S.R.L. (30709325201).
CUITS = (
    "20113718774",  # MONTENEGRO EDUARDO MIGUEL
    "30700567385",  # ARGENBROKER S R L
    "20108933934",  # BERNAL JORGE ANTONIO
    "33714457689",  # MELIVO COMERCIO EXTERIOR S.R.L.
    "30707787666",  # SUMCHESKI Y ASOC. S.A
    "30709674508",  # SAMRA ESTUDIO DE COMERCIO EXTERIOR
    "30693758595",  # SPEED CUSTOMS S R L
    "30645839214",  # ORFE S A
    "30708646055",  # MARTINI TRADING GROUP S.R.L.
    "20047033927",  # DOMIZI JORGE OSVALDO
    "30708288140",  # SERVICOM GROUP S.A
    "30610297923",  # SPEDITEUR S R L
    "30716008653",  # B & G COMEX S.A.S.
    "30688367243",  # SOUTH AMERICAN GROUP SA
    "30711037256",  # OPERATIONAL CDC TRADE SRL
    "23208679899",  # MARTINEZ LEONARDO JAVIER
    "30711382611",  # BYV COMEX ARGENTINA S.A.
    "30710857950",  # GOTTER SRL
)
CERO = Decimal("0")
NOTA = "Ajuste: deja en cero lo cobrado de más a un empleador sin afiliados activos (pedido del 30/12/2026)."


class NoCierra(Exception):
    """La cuenta no quedó en cero: no se graba nada."""


def periodo_siguiente(p: str) -> str:
    a, m = int(p[:4]), int(p[4:])
    return f"{a + 1}01" if m == 12 else f"{a}{m + 1:02d}"


def falta_origen(cur) -> bool:
    cur.execute("""SELECT COLUMN_TYPE AS t FROM information_schema.columns
                    WHERE table_schema = DATABASE() AND table_name = 'fisca_liquidacion' AND column_name = 'origen'""")
    f = cur.fetchone()
    return not f or "'ajuste'" not in str(f["t"])


def _saldos(cur, cuit: str) -> tuple[list[dict], list[dict]]:
    return fa.liquidaciones_de(cur, cuit), fa.cobros_de(cur, cuit)


def _aplicar_resto(cur, liqs: list[dict], cobros: list[dict], id_usuario) -> None:
    """Los cobros sin aplicar, del más viejo al más nuevo, a las cuotas con saldo."""
    for l in liqs:
        for c in cobros:
            imp = min(l["saldo"], c["sin_aplicar"])
            if imp > CERO:
                fa.aplicar(cur, c["id_detalle"], l["id"], imp, "manual", id_usuario, NOTA)
                l["saldo"] -= imp
                c["sin_aplicar"] -= imp


def ajustar(cur, cuit: str, id_usuario=None, hoy: datetime.date | None = None) -> dict:
    """Deja en cero el CUIT. Con el cursor de una transacción."""
    hoy = hoy or datetime.date.today()
    cur.execute("SELECT id, periodo FROM fisca_liquidacion WHERE cuit = %s FOR UPDATE", (cuit,))
    usados = {str(f["periodo"]) for f in cur.fetchall()}
    cur.execute("SELECT razon_social FROM p_empresas WHERE CUIT = %s", (int(cuit),))
    r = {"cuit": cuit, "empresa": (cur.fetchone() or {}).get("razon_social") or "", "motivo": None}
    cur.execute("""SELECT COUNT(*) AS n FROM p_afiliados
                    WHERE activo = 1 AND cod_parentesco = 0 AND cuit_empleador = %s""", (cuit,))
    activos = cur.fetchone()["n"]
    if activos:
        return {**r, "motivo": f"tiene {activos} afiliado(s) activo(s)"}
    liqs, cobros = _saldos(cur, cuit)
    favor = sum((c["importe"] for c in cobros), CERO) - sum((l["importe"] for l in liqs), CERO)
    if favor <= CERO:
        return {**r, "motivo": "no tiene saldo a favor"}
    r["sin_aplicar"] = sum((c["sin_aplicar"] for c in cobros), CERO)

    fa.aplicar_automatico(cur, cuits=[cuit], deuda_vieja=True, id_usuario=id_usuario)
    liqs, cobros = _saldos(cur, cuit)
    _aplicar_resto(cur, liqs, cobros, id_usuario)

    if usados:
        periodo = periodo_siguiente(max(usados))
    else:
        periodo = f"{max(c['fecha'] for c in cobros):%Y%m}"
    alicuota = fl.parametros(cur)["alicuota"]
    cur.execute("""INSERT INTO fisca_liquidacion (cuit, periodo, fecha, vencimiento, alicuota, importe, origen,
                                                  estado, observaciones, id_usuario)
                   VALUES (%s, %s, %s, %s, %s, %s, 'ajuste', 'vigente', %s, %s)""",
                (cuit, periodo, hoy, hoy, alicuota, favor, NOTA, id_usuario))
    liqs, cobros = _saldos(cur, cuit)
    _aplicar_resto(cur, liqs, cobros, id_usuario)

    liqs, cobros = _saldos(cur, cuit)
    if any(l["saldo"] != CERO for l in liqs) or any(c["sin_aplicar"] != CERO for c in cobros):
        raise NoCierra(f"{cuit} {r['empresa']}: quedan cuotas con saldo o cobros sin aplicar.")
    return {**r, "periodo": periodo, "ajuste": favor, "a_cuotas": r["sin_aplicar"] - favor}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Deja en cero el saldo a favor de empleadores sin afiliados activos.")
    p.add_argument("--aplicar", action="store_true", help="grabar (sin esto, simula)")
    p.add_argument("--produccion", action="store_true", help="la base de .env.railway (sin esto, la local del .env)")
    p.add_argument("--cuit", action="append", help="solo ese empleador (se puede repetir)")
    a = p.parse_args(argv)
    cuits = [re.sub(r"\D", "", c) for c in a.cuit] if a.cuit else list(CUITS)
    if any(len(c) != 11 for c in cuits):
        print("\n  El CUIT tiene que tener 11 dígitos.\n")
        return 1
    print(f"\n  Base: {os.getenv('SIND_DB_HOST', 'localhost')}\n")
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_origen(cur):
                print("  Falta correr sql/fisca_liquidacion_ajuste_20261230.sql.\n")
                return 1
        conn.begin()
        try:
            with conn.cursor() as cur:
                res = [ajustar(cur, c) for c in cuits]
            conn.commit() if a.aplicar else conn.rollback()
        except NoCierra as e:
            conn.rollback()
            print(f"  NO SE GRABÓ NADA. {e}\n")
            return 1
        except Exception:
            conn.rollback()
            raise
    hechos = [r for r in res if not r["motivo"]]
    print(f"  {'CUIT':11}  {'Empresa':38}  {'Período':7}  {'A cuotas':>16}  {'Ajuste':>16}")
    for r in hechos:
        print(f"  {r['cuit']:11}  {r['empresa'][:38]:38}  {r['periodo'][4:]}/{r['periodo'][:4]}  "
              f"{fa._pesos(r['a_cuotas']):>16}  {fa._pesos(r['ajuste']):>16}")
    print(f"\n  {len(hechos)} empresa(s) en cero. A cuotas: {fa._pesos(sum((r['a_cuotas'] for r in hechos), CERO))}. "
          f"Ajustes: {fa._pesos(sum((r['ajuste'] for r in hechos), CERO))}.")
    for r in res:
        if r["motivo"]:
            print(f"  Salteada: {r['cuit']} {r['empresa']}: {r['motivo']}.")
    print("  GRABADO.\n" if a.aplicar else "  SIMULACIÓN: no se grabó nada (--aplicar graba).\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
