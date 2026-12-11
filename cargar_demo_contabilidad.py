"""
cargar_demo_contabilidad.py — datos de EJEMPLO para el módulo Contabilidad, en la base `sindicato`
de ESTA máquina (la demo local). Nunca en Railway.

    python cargar_demo_contabilidad.py             simula: arma todo, muestra el resumen y deshace
    python cargar_demo_contabilidad.py --aplicar   graba

Qué carga (inventado, coherente con el plan de cuentas que ya está en la base):
  - Ejercicio 2026 (01/01 al 31/12), ejercicio de trabajo, con sus 12 períodos.
  - Asiento de apertura al 01/01/2026 (saldos de bancos, plazo fijo, bienes de uso, deudas, patrimonio).
  - Cada mes de enero a noviembre: cobranza de cuota gremial (Recaudadora II e ICBC), cuota social YMCA,
    pase de la recaudadora a la cuenta corriente, pago de sueldos y cargas sociales del mes anterior,
    depósito de retenciones, facturas y pago de proveedores (con retención de Ganancias), subsidios,
    gastos gremiales por caja, gastos bancarios e impuesto ley 25.413, intereses del plazo fijo,
    devengamiento de sueldos y amortizaciones. Trimestralmente, ingresos por fiscalización; en junio,
    la compra de equipos de computación.
  - Diciembre hasta hoy: lo confirmado de los primeros días y dos borradores.
  - Un asiento anulado (marzo, cargado dos veces) y enero a marzo con el período cerrado.
  - Tres plantillas de asientos automáticos y un índice de inflación con valores de ejemplo.

Usa las reglas de asientos.py (partida doble, período de la fecha, numeración), las mismas de la pantalla.
Si ya hay ejercicios o asientos no hace nada: no duplica ni pisa.
"""

import argparse
import datetime as dt
import os
import random
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

import db  # noqa: E402
import asientos as A  # noqa: E402
import asientos_automaticos as AA  # noqa: E402
import ajuste_inflacion as AI  # noqa: E402

USUARIO = "administrador@demo.local"
HOY = dt.date.today()
ANIO = 2026
CENT = Decimal("0.01")
HOSTS_LOCALES = {"127.0.0.1", "localhost", "::1"}

# Cuentas por código (las del plan de la base).
C = {
    "caja": "1-1-1-01-010", "bna_rec": "1-1-1-02-020", "bna_cc": "1-1-1-02-021", "bna_rec2": "1-1-1-02-023",
    "icbc": "1-1-1-02-024", "pf": "1-1-2-00-010", "deud": "1-1-3-01-040",
    "eq": "1-2-1-00-010", "am_eq": "1-2-1-00-020", "mue": "1-2-1-00-030", "am_mue": "1-2-1-00-040",
    "inm": "1-2-1-00-050", "am_inm": "1-2-1-00-060",
    "prov": "2-1-1-01-010", "sue_pag": "2-1-3-01-001", "cs_pag": "2-1-3-01-010", "ret_gan": "2-1-4-01-090",
    "capital": "3-1-1-00-010", "res_ant": "3-3-1-00-010",
    "cuota": "4-1-0-01-010", "ymca": "4-1-0-01-030", "intereses": "4-2-0-00-001", "fisca": "4-2-0-00-040",
    "sueldos": "5-2-0-00-020", "cargas": "5-2-0-00-030", "comp": "5-2-0-00-080", "libreria": "5-2-0-00-090",
    "utiles_esc": "5-3-0-00-030", "honorarios": "5-3-0-00-040", "gremiales": "5-3-0-00-041",
    "sub_nac": "5-3-0-00-042", "sub_edu": "5-3-0-00-043", "sub_fall": "5-3-0-00-045",
    "bancarios": "5-3-0-00-100", "mant": "5-3-0-00-140", "generales": "5-3-0-00-150",
    "amort": "5-3-0-00-200", "movilidad": "5-3-0-00-230", "ley25413": "5-4-0-02-040",
}


def d(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def fin_de_mes(m: int) -> dt.date:
    return (dt.date(ANIO, m, 28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)


class Carga:
    def __init__(self, cur):
        self.cur = cur
        cur.execute("SELECT id_cuenta, codigo FROM c_plan_de_cuentas")
        por_codigo = {f["codigo"]: f["id_cuenta"] for f in cur.fetchall()}
        faltan = [c for c in C.values() if c not in por_codigo]
        if faltan:
            sys.exit(f"Faltan cuentas en el plan: {', '.join(faltan)}")
        self.id = {k: por_codigo[v] for k, v in C.items()}
        self.cuentas = A.cuentas_por_id(cur)
        self.n = 0

    def asiento(self, fecha, descripcion, renglones, tipo="operacion", referencia=None, confirmar=True):
        """renglones: (clave, debe, haber, detalle)."""
        filas = [{"id_cuenta": self.id[k], "debe": d(de), "haber": d(ha), "descripcion": det}
                 for k, de, ha, det in renglones if d(de) or d(ha)]
        r = A.grabar(self.cur, {"fecha": fecha, "descripcion": descripcion, "tipo": tipo, "referencia": referencia},
                     filas, USUARIO, cuentas=self.cuentas)
        if confirmar:
            A.confirmar(self.cur, r["id_asiento"])
        self.n += 1
        return r["id_asiento"]


def cargar(cur):
    rnd = random.Random(2026)
    k = Carga(cur)

    id_ej = A.abrir_ejercicio(cur, f"Ejercicio {ANIO}", dt.date(ANIO, 1, 1), dt.date(ANIO, 12, 31),
                              None, None, USUARIO, observaciones="Datos de ejemplo (demo local).", activar=True)

    # ── Apertura ──────────────────────────────────────────────────────────────
    ap = [("caja", 450_000, 0), ("bna_rec", 12_300_000, 0), ("bna_cc", 8_750_000, 0), ("bna_rec2", 21_400_000, 0),
          ("icbc", 3_150_000, 0), ("pf", 60_000_000, 0), ("deud", 1_200_000, 0),
          ("eq", 9_800_000, 0), ("am_eq", 0, 5_880_000), ("mue", 4_600_000, 0), ("am_mue", 0, 2_300_000),
          ("inm", 180_000_000, 0), ("am_inm", 0, 36_000_000),
          ("prov", 0, 6_840_000), ("sue_pag", 0, 14_500_000), ("cs_pag", 0, 4_350_000), ("ret_gan", 0, 380_000),
          ("capital", 0, 50_000_000)]
    dif = sum(x[1] for x in ap) - sum(x[2] for x in ap)
    ap.append(("res_ant", 0, dif))
    k.asiento(dt.date(ANIO, 1, 1), f"Asiento de apertura del ejercicio {ANIO}",
              [(c, de, ha, None) for c, de, ha in ap], tipo="apertura", referencia="APERTURA")

    # ── Meses ─────────────────────────────────────────────────────────────────
    sue_prev, cs_prev, ret_prev, prov_prev = d(14_500_000), d(4_350_000), d(380_000), d(6_840_000)
    adheridos = 118
    anulado = None
    for m in range(1, 13):
        f = Decimal(str(1.022 ** (m - 1)))
        def dia(n):
            return dt.date(ANIO, m, n)
        def va(n):                       # solo lo que ya pasó
            return dia(n) <= HOY
        ultimo = fin_de_mes(m)
        mes = A.MESES[m - 1].lower()

        if va(2):
            adelanto = d(20_000_000 * f)
            k.asiento(dia(2), "Pase de Recaudadora II a cuenta corriente (sueldos)",
                      [("bna_cc", adelanto, 0, None), ("bna_rec2", 0, adelanto, None)])
        else:
            adelanto = d(0)
        if va(3):
            k.asiento(dia(3), f"Pago de sueldos de {A.MESES[m - 2].lower() if m > 1 else 'diciembre'}",
                      [("sue_pag", sue_prev, 0, None), ("bna_cc", 0, sue_prev, "Transferencias al personal")])
        if va(5):
            reposicion = d(800_000 * f)
            k.asiento(dia(5), "Reposición del fondo de caja",
                      [("caja", reposicion, 0, None), ("bna_cc", 0, reposicion, "Extracción")])
        if va(8):
            k.asiento(dia(8), "Pago F.931 cargas sociales",
                      [("cs_pag", cs_prev, 0, None), ("bna_cc", 0, cs_prev, "VEP ARCA")])
        if va(10):
            k.asiento(dia(10), "Depósito de retenciones de Ganancias (SICORE)",
                      [("ret_gan", ret_prev, 0, None), ("bna_cc", 0, ret_prev, "VEP ARCA")],
                      confirmar=(m < 12))       # diciembre: queda en borrador
        if not va(12):
            # Diciembre: además, un borrador de la provisión de aguinaldo.
            if m == 12:
                sac = d(sue_prev / 2)
                k.asiento(HOY, "Provisión SAC segundo semestre (a revisar)",
                          [("sueldos", sac, 0, "SAC"), ("sue_pag", 0, sac, None)], tipo="ajuste", confirmar=False)
            break

        cuota = d(36_000_000 * f * Decimal(str(rnd.uniform(0.96, 1.05))))
        rec2 = d(cuota * Decimal("0.78"))
        k.asiento(dia(12), f"Cobranza cuota gremial de {mes}",
                  [("bna_rec2", rec2, 0, "Acreditaciones Recaudadora II"), ("icbc", cuota - rec2, 0, "Acreditaciones ICBC"),
                   ("cuota", 0, cuota, None)], referencia=f"CS {ANIO}-{m:02d}")

        adheridos += rnd.randint(-3, 4)
        ymca = d(adheridos * (25_000 if m < 9 else 30_000))
        k.asiento(dia(15), f"Cuota social YMCA de {mes} ({adheridos} adheridos)",
                  [("bna_rec", ymca, 0, None), ("ymca", 0, ymca, None)])

        pase = max(d(0), d((rec2 * Decimal("0.95") - adelanto) / 100_000).quantize(Decimal("1")) * 100_000)
        pase_icbc = d(((cuota - rec2) / 100_000).quantize(Decimal("1"), rounding="ROUND_DOWN") * 100_000)
        k.asiento(dia(16), "Pase de las recaudadoras a cuenta corriente",
                  [("bna_cc", pase + pase_icbc, 0, None), ("bna_rec2", 0, pase, None), ("icbc", 0, pase_icbc, None)])

        facturas = [("mant", d(2_100_000 * f), "Mantenimiento de la sede"),
                    ("generales", d(2_600_000 * f), "Servicios y limpieza"),
                    ("libreria", d(350_000 * f), "Librería"),
                    ("comp", d(900_000 * f), "Soporte y licencias"),
                    ("honorarios", d(1_550_000 * f), "Honorarios contables y legales")]
        tot_fact = sum(x[1] for x in facturas)
        k.asiento(dia(20), f"Facturas de proveedores de {mes}",
                  [(c, i, 0, t) for c, i, t in facturas] + [("prov", 0, tot_fact, None)])
        if m == 6:
            eq = d(4_200_000)
            k.asiento(dia(21), "Compra de equipos de computación (5 PC)",
                      [("eq", eq, 0, None), ("prov", 0, eq, None)], referencia="FC A 0003-00001845")
            tot_fact += eq

        subs = [("sub_nac", d(rnd.randint(2, 6) * 85_000 * f), "Subsidios por nacimiento"),
                ("sub_fall", d(rnd.randint(0, 2) * 250_000 * f), "Subsidios por fallecimiento")]
        if m in (2, 3):
            subs += [("sub_edu", d(rnd.randint(40, 60) * 30_000 * f), "Subsidio educación inicial"),
                     ("utiles_esc", d(rnd.randint(150, 220) * 18_000 * f), "Kits escolares")]
        tot_subs = sum(x[1] for x in subs)
        k.asiento(dia(22), f"Subsidios a afiliados de {mes}",
                  [(c, i, 0, t) for c, i, t in subs] + [("bna_cc", 0, tot_subs, "Transferencias a afiliados")])

        ret = d(prov_prev * Decimal("0.02"))
        pago_prov = [("prov", prov_prev, 0, None), ("bna_cc", 0, prov_prev - ret, "Transferencias"),
                     ("ret_gan", 0, ret, "RG 830")]
        k.asiento(dia(25), "Pago a proveedores", pago_prov, referencia=f"OP {ANIO}-{m:02d}")
        if m == 3:
            anulado = k.asiento(dia(25), "Pago a proveedores", pago_prov, referencia=f"OP {ANIO}-{m:02d}")

        grem = d(450_000 * f * Decimal(str(rnd.uniform(0.8, 1.2))))
        movil = d(280_000 * f * Decimal(str(rnd.uniform(0.8, 1.2))))
        k.asiento(dia(26), "Gastos gremiales y movilidad por caja",
                  [("gremiales", grem, 0, None), ("movilidad", movil, 0, None), ("caja", 0, grem + movil, None)])

        if m in (3, 6, 9):
            pf = d(20_000_000)
            k.asiento(dia(27), "Constitución de plazo fijo a 30 días",
                      [("pf", pf, 0, None), ("bna_cc", 0, pf, None)])
            fis = d(rnd.randint(3, 9) * 650_000 * f)
            k.asiento(dia(27), "Cobro de acuerdos de fiscalización",
                      [("bna_rec2", fis, 0, None), ("fisca", 0, fis, None)])

        salidas = sue_prev + cs_prev + prov_prev + tot_subs
        ley = d(salidas * Decimal("0.006"))
        banc = d(85_000 * f)
        k.asiento(ultimo, f"Gastos bancarios e impuesto ley 25.413 de {mes}",
                  [("bancarios", banc, 0, None), ("ley25413", ley, 0, None), ("bna_cc", 0, banc + ley, None)])

        interes = d(60_000_000 * Decimal("0.024") * f)
        k.asiento(ultimo, f"Intereses del plazo fijo de {mes}",
                  [("pf", interes, 0, "Renovación con intereses"), ("intereses", 0, interes, None)])

        sue = d(14_500_000 * f)
        cs = d(sue * Decimal("0.30"))
        k.asiento(ultimo, f"Sueldos y cargas sociales de {mes}",
                  [("sueldos", sue, 0, None), ("cargas", cs, 0, None), ("sue_pag", 0, sue, None), ("cs_pag", 0, cs, None)])

        am_eq = d((9_800_000 + (4_200_000 if m >= 6 else 0)) / 60)
        am = [("am_eq", am_eq), ("am_mue", d(4_600_000 / 120)), ("am_inm", d(180_000_000 / 600))]
        k.asiento(ultimo, f"Amortización de bienes de uso de {mes}",
                  [("amort", sum(x[1] for x in am), 0, None)] + [(c, 0, i, None) for c, i in am], tipo="ajuste")

        sue_prev, cs_prev, ret_prev, prov_prev = sue, cs, ret, tot_fact

    # Anulado y períodos cerrados.
    A.anular(cur, anulado, "Cargado dos veces: es el mismo pago que el asiento anterior.")
    cur.execute("SELECT id_periodo FROM c_periodos WHERE id_ejercicio = %s AND fecha_fin < %s",
                (id_ej, dt.date(ANIO, 4, 1)))
    for p in cur.fetchall():
        A.cambiar_periodo(cur, p["id_periodo"], "cerrado")
    A.renumerar(cur, id_ej)

    # ── Asientos automáticos ──────────────────────────────────────────────────
    am_eq = d(14_000_000 / 60)
    AA.guardar(cur, {"nombre": "Amortización mensual de bienes de uso", "tipo_asiento": "ajuste",
                     "frecuencia": "mensual", "activo": 1, "orden": 1,
                     "descripcion": "Equipos a 5 años, muebles a 10, inmueble a 50."},
               [{"id_cuenta": k.id["amort"], "tipo_importe": "fijo", "lado": "debe",
                 "importe_fijo": str(am_eq + d(4_600_000 / 120) + d(180_000_000 / 600))},
                {"id_cuenta": k.id["am_eq"], "tipo_importe": "fijo", "lado": "haber", "importe_fijo": str(am_eq)},
                {"id_cuenta": k.id["am_mue"], "tipo_importe": "fijo", "lado": "haber",
                 "importe_fijo": str(d(4_600_000 / 120))},
                {"id_cuenta": k.id["am_inm"], "tipo_importe": "fijo", "lado": "haber",
                 "importe_fijo": str(d(180_000_000 / 600))}])
    AA.guardar(cur, {"nombre": "Cargas sociales sobre sueldos", "tipo_asiento": "operacion",
                     "frecuencia": "mensual", "activo": 1, "orden": 2,
                     "descripcion": "30 % de lo que movió Sueldos en el período."},
               [{"id_cuenta": k.id["cargas"], "tipo_importe": "porcentaje", "lado": "debe", "porcentaje": "30",
                 "id_cuenta_base": k.id["sueldos"]},
                {"id_cuenta": k.id["cs_pag"], "tipo_importe": "porcentaje", "lado": "haber", "porcentaje": "30",
                 "id_cuenta_base": k.id["sueldos"]}])
    AA.guardar(cur, {"nombre": "Provisión de SAC", "tipo_asiento": "ajuste", "frecuencia": "anual", "activo": 1,
                     "orden": 3, "descripcion": "El importe se escribe al generar."},
               [{"id_cuenta": k.id["sueldos"], "tipo_importe": "manual", "lado": "debe"},
                {"id_cuenta": k.id["sue_pag"], "tipo_importe": "manual", "lado": "haber"}])

    # ── Índice de inflación (valores inventados) ──────────────────────────────
    id_ind = AI.guardar_indice(cur, None, "IPC Nivel General (ejemplo)",
                               "Valores de EJEMPLO para la demo: no son los publicados por el INDEC.", True)
    cur.execute("SELECT id_periodo, fecha_inicio FROM c_periodos WHERE id_ejercicio = %s ORDER BY fecha_inicio",
                (id_ej,))
    valor = Decimal("9500")
    for p in cur.fetchall():
        if p["fecha_inicio"] > HOY.replace(day=1) - dt.timedelta(days=1):
            break
        valor = (valor * Decimal(str(1 + rnd.uniform(0.018, 0.027)))).quantize(Decimal("0.0001"))
        AI.guardar_valor(cur, id_ind, p["id_periodo"], valor)
    AI.recalcular_variaciones(cur, id_ind)
    return id_ej, k.n


def resumen(cur, id_ej):
    cur.execute("""SELECT a.estado, COUNT(*) n FROM c_asientos a JOIN c_periodos p ON p.id_periodo = a.id_periodo
                    WHERE p.id_ejercicio = %s GROUP BY a.estado""", (id_ej,))
    print("Asientos:", ", ".join(f"{f['estado']} {f['n']}" for f in cur.fetchall()))
    cur.execute("""SELECT c.codigo, c.nombre, SUM(dd.debe - dd.haber) s FROM c_asiento_detalle dd
                     JOIN c_asientos a ON a.id_asiento = dd.id_asiento AND a.estado = 'confirmado'
                     JOIN c_plan_de_cuentas c ON c.id_cuenta = dd.id_cuenta
                    WHERE c.codigo LIKE '1-1-1%%' OR c.codigo LIKE '1-1-2%%' GROUP BY c.id_cuenta ORDER BY c.codigo""")
    for f in cur.fetchall():
        print(f"  {f['codigo']}  {f['nombre']:<32} {f['s']:>18,.2f}")
    cur.execute("""SELECT SUM(CASE WHEN c.codigo LIKE '4%%' THEN dd.haber - dd.debe ELSE 0 END) ing,
                          SUM(CASE WHEN c.codigo LIKE '5%%' THEN dd.debe - dd.haber ELSE 0 END) egr
                     FROM c_asiento_detalle dd JOIN c_asientos a ON a.id_asiento = dd.id_asiento AND a.estado = 'confirmado'
                     JOIN c_plan_de_cuentas c ON c.id_cuenta = dd.id_cuenta""")
    r = cur.fetchone()
    print(f"Ingresos {r['ing']:,.2f}  Egresos {r['egr']:,.2f}  Resultado {r['ing'] - r['egr']:,.2f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aplicar", action="store_true", help="graba (sin esto, simula y deshace)")
    args = ap.parse_args()

    host = os.getenv("SIND_DB_HOST", "localhost").strip()
    if host not in HOSTS_LOCALES:
        sys.exit(f"SIND_DB_HOST es {host}: esto es solo para la base local de la demo. No se toca nada.")
    con = db.get_connection()
    con.autocommit(False)
    try:
        with con.cursor() as cur:
            cur.execute("SELECT DATABASE() AS b, @@hostname AS h")
            info = cur.fetchone()
            cur.execute("SELECT (SELECT COUNT(*) FROM c_ejercicios) e, (SELECT COUNT(*) FROM c_asientos) a")
            ya = cur.fetchone()
            if ya["e"] or ya["a"]:
                sys.exit(f"La base ya tiene {ya['e']} ejercicio(s) y {ya['a']} asiento(s): no se carga nada.")
            print(f"Base {info['b']} en {info['h']} ({host})")
            id_ej, n = cargar(cur)
            print(f"Ejercicio {id_ej}: {n} asientos grabados.")
            resumen(cur, id_ej)
        if args.aplicar:
            con.commit()
            print("Grabado.")
        else:
            con.rollback()
            print("Simulación: no se grabó nada. Para grabar: --aplicar")
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


if __name__ == "__main__":
    main()
