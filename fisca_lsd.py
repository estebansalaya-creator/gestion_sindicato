"""
fisca_lsd.py — La empresa presenta su Libro de Sueldos Digital y la cuota
sindical se liquida con él.

Pedido del 12/11/2026: «una interfaz para que las empresas suban este archivo
y complete sola la planilla para la liquidación de la cuota sindical con los
CUIL activos de AEDA». El archivo es el de liquidación del Libro de Sueldos
Digital de ARCA («Liquidación de SyJ - DJ F931», lsd_lector.py), el que el
sistema de sueldos de la empresa arma todos los meses.

CÓMO ENTRA LA EMPRESA (decidido el 12/11/2026)
Con un ENLACE PERSONAL, sin usuario ni clave: /empresas/<token>. Se genera en
Empleadores, solapa «Cuota sindical», y se le manda por mail desde ahí. Del
token se guarda solo el hash (fisca_enlace_empresa): el enlace se ve una vez,
al generarlo; para volver a mandarlo se genera otro, y el anterior deja de
andar. «Revocar» lo corta sin generar otro. Con el enlace la empresa ve solo lo
suyo: sube archivos de su CUIT y descarga sus planillas.

EL INSTRUCTIVO (pedido del 15/11/2026: «en el enlace enviar siempre el pdf del
instructivo»). Todas las páginas del enlace tienen el botón «Instructivo»
(/empresas/<token>/instructivo.pdf, instructivo_empresa.py) y la de la empresa
el bloque «Pago de la cuota y consultas»: la cuenta y el correo de Datos del
Sindicato (institucion.pago_cuota). El mail del enlace trae la dirección del
instructivo: un mailto no adjunta archivos. Adentro, /fiscalizacion/lsd/
instructivo.pdf (?id_empresa=) para mirarlo o adjuntarlo a mano.

QUÉ HACE CON EL ARCHIVO
1. Lo lee y lo valida: el diseño de ARCA, el CUIT del enlace, un período que ya
   empezó. Un archivo con errores no se guarda: se muestran los renglones.
2. Arma la planilla (`armar_planilla`), sin grabar todavía (queda «sin
   presentar»): un renglón por afiliado de AEDA —titular del padrón en el
   período, la regla de fisca_liquidacion— que esté en el archivo, con su
   Remuneración imponible 5 (registro 04, la misma base que la DDJJ de OSEDA)
   y la cuota a la alícuota de Datos del Sindicato, más los activos del
   empleador (relación laboral vigente con ese CUIT) que no están en el
   archivo, en cero. Los trabajadores que no son afiliados no entran: se
   cuentan. Si el recibo trae el concepto ARCA 810004 «Cuota Sindical», se
   muestra lo retenido al lado.
3. Al confirmar, la planilla ES la liquidación de ese CUIT y período
   (fisca_liquidacion, origen «lsd»; detalle «lsd» y «sin_lsd»): reemplaza a la
   de DDJJ de OSEDA, conserva lo que había liquidado AEDA, y «Liquidar» por
   DDJJ ya no la pisa. La presentación anterior del mismo período queda
   «reemplazada»: manda la última. Por eso, si el mes tuvo más de una
   liquidación (el SAC aparte), se sube la última, que trae en su registro 04
   las bases acumuladas del mes.
4. Control contra la DDJJ de OSEDA (ficha interna). Antes la planilla la
   generaba el sistema viejo, se mandaba por mail y el empleador la completaba
   a mano: no era nada seguro. Ahora los importes salen del archivo que la
   empresa declaró a ARCA, pero es un texto y se puede editar antes de
   subirlo: por eso la ficha compara, para cada afiliado que está en la DDJJ de
   OSEDA de ese CUIT, su Remuneración imponible 5 con la del archivo, y marca
   las diferencias de un peso o más (`control_ddjj`, en vivo de Railway). Los
   que tienen otra obra social no se pueden controlar así.
5. La empresa descarga la planilla en Excel, con el formato de la planilla de
   aportes del art. 38 de la Ley 23.551 (CUIT, período y empresa en la fila 3;
   un renglón por afiliado desde la 5), el que lee Importar Cuotas.

EL PORTAL DESDE EL 04/12/2026: UNA GRILLA CON LA CUOTA DEL MES («que AEDA lea
las DDJJ de OSEDA y cuando el empleador entra al link vea las cuotas según su
DDJJ presentada»; «solo la del período»; «que en la misma grilla ya muestre las
cuotas calculadas, se puedan cargar las vacías a mano y la opción de cargar el
archivo para completar, y en la misma grilla el botón informar baja»). El mes
es el anterior (`periodo_anterior`), el que la empresa está pagando. Al entrar
se liquida con su DDJJ de OSEDA (fisca_liquidacion.liquidar_cuit, la regla de
«Liquidar») y `grilla_empresa` arma un renglón por afiliado: la cuota de los
que están en su DDJJ, fija; la de los que no están (otra obra social) y de las
altas que informó, una casilla, que se carga a mano o se completa con su
archivo del Libro de Sueldos Digital (`completar_con_archivo`: la Rem. 5 del
registro 04 de esos afiliados; queda como borrador, con el archivo). «Confirmar
la planilla» (`confirmar_planilla`, pedido del 04/12/2026: «un botón para
confirmar planilla y que se genere la presentación») es la PRESENTACIÓN del
mes: una presentación «manual» presentada (la anterior queda reemplazada) con
lo cargado, que la liquidación toma (fisca_liquidacion.cuotas_cargadas; la DDJJ
manda sobre lo cargado). Se confirma aunque todo salga de la DDJJ. Confirmada,
la empresa la descarga en PDF (`planilla_pdf`, sin la remuneración). Una
casilla vacía no muestra ni suma nada (pedido del 31/12/2026), aunque adentro ese
renglón se liquide por la escala del convenio (`cuota_informada`), y solo se
confirma con un afiliado vacío o en cero si informaron su baja (`sin_cuota`). Sin Railway se muestra lo ya
liquidado, con un aviso, y no se confirma nada. Lo de abajo (el archivo entero
como liquidación) queda para lo que sube el sindicato adentro.

ADENTRO
Fiscalización de Cuotas → Presentaciones LSD (/fiscalizacion/lsd, menú 7): lo
presentado, con su planilla y el archivo original; subir un archivo por una
empresa (la que lo manda por mail); y anular una presentación, que devuelve la
liquidación a la DDJJ de OSEDA (hace falta Railway).
"""

from __future__ import annotations

import datetime
import hashlib
import io
import os
import re
import secrets
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote

from flask import (Blueprint, abort, flash, redirect, render_template, request, send_file, session,
                   url_for)

import almacenamiento
import contable_oseda
import fisca_aplicaciones as FA
import fisca_comprobantes as COMP
import fisca_intereses as FI
import fisca_liquidacion as FL
import fisca_novedades as NOV
import lsd_lector
from pagos_datos import leer_importe
from db import get_connection, hay_columna, puede, usuario_actual, validasesion
from exportar import xlsx

fisca_lsd_bp = Blueprint("fisca_lsd", __name__, url_prefix="/fiscalizacion")
portal_bp = Blueprint("portal", __name__, url_prefix="/empresas")

SQL_ESQUEMA = "sql/fisca_lsd_20261112.sql"
MAX_BYTES = 10 * 1024 * 1024        # un LSD de 2.000 trabajadores ronda 1 MB
CENT = Decimal("0.01")
ESTADOS = {"borrador": ("Sin presentar", "warn"), "presentada": ("Presentada", "ok"),
           "reemplazada": ("Reemplazada", "neutro"), "anulada": ("Anulada", "danger")}
ORIGENES = {"empresa": "La empresa, por su enlace", "interno": "Un usuario del sindicato"}
RE_TOKEN = re.compile(r"^[A-Za-z0-9_-]{30,60}$")

#: Texto de confidencialidad (pedido del 12/11/2026): el mismo en el mail del
#: enlace y en la página donde la empresa sube el archivo. La afiliación
#: sindical es un dato sensible (Ley 25.326, art. 2). Se cambia acá y sale igual
#: en los dos lugares.
CONFIDENCIALIDAD = (
    "Confidencialidad de los datos. La información que se presenta por este medio —datos personales de los "
    "trabajadores, sus remuneraciones y su afiliación sindical— es confidencial y está protegida por la Ley 25.326 "
    "de Protección de Datos Personales; la afiliación sindical es un dato sensible (art. 2). El sindicato la usa "
    "solamente para liquidar y fiscalizar la cuota sindical (Ley 23.551, art. 38), no la cede a terceros y la "
    "guarda con acceso restringido. El enlace es personal de la empresa: no debe reenviarse ni publicarse, y solo "
    "deben usarlo las personas a cargo de la liquidación de sueldos. Si recibieron este enlace por error, avisen "
    "al sindicato y eliminen el mensaje.")


class ErrorPresentacion(ValueError):
    """Un error que se muestra tal cual; `detalle`, los renglones del archivo que fallan."""

    def __init__(self, texto: str, detalle: list[str] | None = None):
        super().__init__(texto)
        self.detalle = detalle or []

    def lista(self) -> list[str]:
        return [super().__str__()] + self.detalle

    def __str__(self) -> str:
        base = super().__str__()
        return base + (" " + " · ".join(self.detalle) if self.detalle else "")


def _pesos(v) -> str:
    return f"{Decimal(str(v or 0)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def falta_esquema(cur) -> bool:
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.tables
                    WHERE table_schema = DATABASE() AND table_name = 'fisca_lsd_presentacion'""")
    return not cur.fetchone()["n"]


# ─────────────────────────────────────────────────────────────────────────────
# Enlaces de las empresas
# ─────────────────────────────────────────────────────────────────────────────

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _guarda_token(cur) -> bool:
    """¿Se guarda el token cifrado para volver a mostrar el enlace? (pedido del
    21/12/2026, `sql/fisca_enlace_token_cifrado_20261221.sql`). Hace falta la
    columna y SIND_FERNET_KEY; sin una de las dos, como antes: solo el hash."""
    import secretos
    return hay_columna(cur, "fisca_enlace_empresa", "token_cifrado") and secretos.hay_clave()


def nuevo_enlace(cur, empresa: dict, id_usuario: int | None) -> str:
    """Genera el enlace de la empresa y corta los anteriores. Devuelve el token.
    En la base queda el hash (con el que entra la empresa) y, si se puede, el
    token cifrado con SIND_FERNET_KEY, para volver a mostrar el enlace."""
    cuit = FL._digitos(empresa["CUIT"])
    revocar_enlaces(cur, cuit, id_usuario)
    token = secrets.token_urlsafe(32)
    if _guarda_token(cur):
        import secretos
        cur.execute("""INSERT INTO fisca_enlace_empresa (cuit, id_empresa, token_hash, pista, id_usuario, token_cifrado)
                       VALUES (%s, %s, %s, %s, %s, %s)""",
                    (cuit, empresa["id"], _hash(token), token[-4:], id_usuario, secretos.cifrar_secret(token)))
    else:
        cur.execute("""INSERT INTO fisca_enlace_empresa (cuit, id_empresa, token_hash, pista, id_usuario)
                       VALUES (%s, %s, %s, %s, %s)""", (cuit, empresa["id"], _hash(token), token[-4:], id_usuario))
    return token


def con_direccion(cur, enlace: dict | None, empresa: dict, emails: list[str]) -> dict | None:
    """El enlace vigente con su dirección (`url`) y el mail para mandarlo
    (`mailto`) si el token está guardado cifrado; si no, `guardado` = False (se
    generó antes, o falta la clave): para verlo hay que generar otro."""
    if not enlace:
        return enlace
    enlace["url"] = enlace["mailto"] = None
    enlace["guardado"] = bool(enlace.get("token_cifrado"))
    if enlace["guardado"]:
        import secretos
        try:
            token = secretos.descifrar_secret(enlace["token_cifrado"])
        except Exception:                          # noqa: BLE001 — otra clave: como si no estuviera
            enlace["guardado"] = False
            return enlace
        if _hash(token) != enlace["token_hash"]:
            enlace["guardado"] = False
            return enlace
        enlace["url"] = url_enlace(token)
        enlace["mailto"] = mailto(empresa, emails, enlace["url"], _institucion())
    enlace.pop("token_cifrado", None)
    return enlace


def revocar_enlaces(cur, cuit: str, id_usuario: int | None) -> int:
    cur.execute("""UPDATE fisca_enlace_empresa SET revocado = NOW(), id_usuario_revoca = %s
                    WHERE cuit = %s AND revocado IS NULL""", (id_usuario, cuit))
    return cur.rowcount


def enlace_vigente(cur, cuit: str) -> dict | None:
    cur.execute("""SELECT e.*, u.nombre AS usuario FROM fisca_enlace_empresa e
                     LEFT JOIN s_usuarios u ON u.id = e.id_usuario
                    WHERE e.cuit = %s AND e.revocado IS NULL ORDER BY e.id DESC LIMIT 1""", (cuit,))
    return cur.fetchone()


def enlace_por_token(cur, token: str) -> dict | None:
    if not RE_TOKEN.match(token or ""):
        return None
    cur.execute("""SELECT e.id, e.cuit, e.id_empresa, p.razon_social, p.nombre_fantasia
                     FROM fisca_enlace_empresa e
                     LEFT JOIN p_empresas p ON p.CUIT = CAST(e.cuit AS UNSIGNED)
                    WHERE e.token_hash = %s AND e.revocado IS NULL""", (_hash(token),))
    return cur.fetchone()


def url_enlace(token: str) -> str:
    """El enlace completo. SIND_URL_PUBLICA (https://aeda.seggestion.com.ar) manda
    si está: desde el IIS de la red local, url_for armaría una dirección que
    la empresa no puede abrir."""
    base = os.getenv("SIND_URL_PUBLICA", "").strip().rstrip("/")
    if base:
        return base + url_for("portal.empresa", token=token)
    return url_for("portal.empresa", token=token, _external=True)


def url_instructivo(enlace: str) -> str:
    """El instructivo en PDF de la empresa: cuelga de su enlace (portal.instructivo)."""
    return enlace.rstrip("/") + "/instructivo.pdf"


def mailto(empresa: dict, emails: list[str], enlace: str, inst: dict | None = None) -> str:
    """El mail para mandarle el enlace a la empresa, listo para el cliente de
    correo. Un mailto no puede adjuntar archivos: el instructivo va como
    dirección, y se abre también desde el botón «Instructivo» del enlace."""
    sigla = (inst or {}).get("sigla") or "el sindicato"
    asunto = f"Cuota sindical: enlace para ver la cuota del mes y la nómina — {empresa.get('razon_social') or ''}"
    cuerpo = (
        f"Estimados:\n\nDesde este enlace ven todos los meses la cuota sindical de {sigla}, calculada con la DDJJ "
        f"(F.931) que presentan a ARCA; cargan la de los afiliados que no están en esa DDJJ —a mano o con el archivo "
        f"de liquidación del Libro de Sueldos Digital que su sistema de sueldos genera para ARCA— e informan las "
        f"altas y bajas de afiliados.\n\n{enlace}\n\n"
        f"Instructivo de uso (PDF), con la cuenta donde se paga la cuota y el correo para consultas:\n"
        f"{url_instructivo(enlace)}\n\n"
        "Saludos.\n\n— \n" + CONFIDENCIALIDAD)
    return (f"mailto:{','.join(emails)}?subject={quote(asunto)}&body={quote(cuerpo)}")


#: Área de los contactos (c_areas_contacto) a la que van el enlace y las planillas.
AREA_CUOTA = "Cuota Sindical"


def emails_empresa(cur, empresa: dict) -> list[str]:
    """A qué mails del empleador van el enlace y las planillas: los de sus
    contactos activos del área «Cuota Sindical» (pedido del 31/12/2026). Si no
    tiene ninguno con mail, el de la ficha y los de todos sus contactos activos."""
    vistos, salida = set(), []
    cur.execute("""SELECT c.email, a.nombre AS area FROM s_contactos c
                     LEFT JOIN c_areas_contacto a ON a.id = c.id_area_contacto
                    WHERE c.entidad_tipo = 'empresa' AND c.entidad_id = %s
                      AND c.activo = 1 AND c.email IS NOT NULL ORDER BY c.principal DESC, c.id""", (empresa["id"],))
    contactos = cur.fetchall()
    textos = [f["email"] for f in contactos if f["area"] == AREA_CUOTA and "@" in f["email"]]
    if not textos:
        textos = [empresa.get("email") or ""] + [f["email"] for f in contactos]
    for t in textos:
        for m in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", t or ""):
            if m.lower() not in vistos:
                vistos.add(m.lower())
                salida.append(m)
    return salida


def contactos_cuota(cur, id_empresa: int | None) -> list[dict]:
    """Nombre y correo de los contactos del área «Cuota Sindical», para mostrarle a
    la empresa quién recibe el enlace (pedido del 31/12/2026). Solo los del área:
    los demás contactos cargados no se muestran en el portal."""
    if not id_empresa:
        return []
    cur.execute("""SELECT c.nombre, c.email FROM s_contactos c
                     JOIN c_areas_contacto a ON a.id = c.id_area_contacto
                    WHERE c.entidad_tipo = 'empresa' AND c.entidad_id = %s AND a.nombre = %s
                      AND c.activo = 1 AND c.email IS NOT NULL ORDER BY c.principal DESC, c.id""", (id_empresa, AREA_CUOTA))
    vistos, salida = set(), []
    for f in cur.fetchall():
        m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", f["email"] or "")
        if m and m[0].lower() not in vistos:
            vistos.add(m[0].lower())
            salida.append({"nombre": (f["nombre"] or "").strip(), "email": m[0]})
    return salida


# ─────────────────────────────────────────────────────────────────────────────
# La planilla
# ─────────────────────────────────────────────────────────────────────────────

def _cuota(remuneracion, alicuota: Decimal) -> Decimal:
    return (Decimal(str(remuneracion or 0)) * alicuota / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def armar_planilla(lectura: dict, padron: dict, alicuota: Decimal, altas: dict | None = None) -> dict:
    """
    La planilla de cuota sindical del archivo, sin base de datos (la prueban los
    tests). `padron` es el de FL.leer_padron. `altas`, las que informó la
    empresa y están pendientes ({cuil: {apellido_nombres, fecha, id_afiliado}},
    fisca_novedades.altas_pendientes): la cuota ya las toma desde su fecha, con
    fuente «alta», estén o no en el archivo.

    {"cuit", "periodo", "lineas": [{cuil, id_afiliado, nombre, remuneracion,
    cuota, fuente, activo, retenido, fecha_alta, fecha_baja}], "trabajadores",
    "no_afiliados", "activos", "en_archivo", "fuera_nomina", "afiliados",
    "remuneracion", "importe", "retenido"}
    """
    cab = lectura["cabecera"]
    cuit, periodo = cab["cuit"], f"{cab['periodo']:06d}"
    del_periodo = FL.afiliados_del_periodo(periodo, padron)
    activos = FL.activos_por_empleador(periodo, padron, del_periodo).get(cuit, {})

    altas = _altas_del_periodo(altas, periodo, activos)
    lineas, no_afiliados = {}, 0
    for t in lectura["trabajadores"]:
        a = del_periodo.get(t["cuil"])
        alta = altas.get(t["cuil"])
        if not a and not alta:
            no_afiliados += 1
            continue
        base = (t["f931"] or {}).get("base_imponible_5") or Decimal("0")
        ret = [c["importe"] for c in t["conceptos"]
               if (c["codigo"] or "").strip() == lsd_lector.CONCEPTO_CUOTA_SINDICAL and c["dc"] == "D"]
        lineas[t["cuil"]] = {"cuil": t["cuil"], "id_afiliado": (a or alta)["id_afiliado"],
                             "nombre": (a or alta)["apellido_nombres"], "remuneracion": base,
                             "fuente": "alta" if alta else "lsd", "activo": t["cuil"] in activos,
                             "retenido": sum(ret, Decimal("0")) if ret else None,
                             "fecha_alta": (a or {}).get("fecha_alta"), "fecha_baja": (a or {}).get("fecha_baja")}
    for cuil, alta in altas.items():
        lineas.setdefault(cuil, _linea_alta(cuil, alta, Decimal("0")))
    for cuil, a in activos.items():
        lineas.setdefault(cuil, {"cuil": cuil, "id_afiliado": a["id_afiliado"], "nombre": a["apellido_nombres"],
                                 "remuneracion": Decimal("0"), "fuente": "sin_lsd", "activo": True,
                                 "retenido": None, "fecha_alta": a["fecha_alta"], "fecha_baja": a["fecha_baja"]})

    salida = []
    for l in lineas.values():
        if l["fuente"] == "lsd" and l["remuneracion"] <= 0 and not l["activo"]:
            continue                   # en el archivo en cero y no es de su nómina: no aporta nada
        l["cuota"] = _cuota(l["remuneracion"], alicuota) if l["remuneracion"] > 0 else Decimal("0.00")
        salida.append(l)
    salida.sort(key=lambda l: (l["fuente"] == "sin_lsd", (l["nombre"] or "").upper(), l["cuil"]))
    return _totales(cuit, periodo, salida, activos, no_afiliados,
                    sum(1 for t in lectura["trabajadores"] if t["f931"]))


def _altas_del_periodo(altas: dict | None, periodo: str, activos: dict) -> dict:
    """Las altas pendientes que cuentan en el período: con fecha de alta hasta el
    último día del mes y que no figuran ya como activos del empleador."""
    hasta = FL.limites(periodo)[1]
    return {c: a for c, a in (altas or {}).items() if c not in activos and a["fecha"] and a["fecha"] <= hasta}


def _linea_alta(cuil: str, alta: dict, remuneracion: Decimal) -> dict:
    return {"cuil": cuil, "id_afiliado": alta.get("id_afiliado"), "nombre": alta.get("apellido_nombres"),
            "remuneracion": remuneracion, "fuente": "alta", "activo": False, "retenido": None,
            "fecha_alta": alta.get("fecha"), "fecha_baja": None}


def _totales(cuit: str, periodo: str, salida: list[dict], activos: dict, no_afiliados: int,
             trabajadores: int) -> dict:
    retenidos = [l["retenido"] for l in salida if l["retenido"] is not None]
    return {
        "cuit": cuit, "periodo": periodo, "lineas": salida,
        "trabajadores": trabajadores,
        "no_afiliados": no_afiliados,
        "activos": len(activos),
        "en_archivo": sum(1 for l in salida if l["activo"] and l["fuente"] in ("lsd", "manual")
                          and (l["fuente"] == "lsd" or l["cuota"] > 0)),
        "altas": sum(1 for l in salida if l["fuente"] == "alta"),
        "fuera_nomina": sum(1 for l in salida if not l["activo"]),
        "afiliados": sum(1 for l in salida if l["cuota"] > 0),
        "remuneracion": sum((l["remuneracion"] or 0 for l in salida), Decimal("0")),
        "importe": sum((l["cuota"] for l in salida), Decimal("0")),
        "retenido": sum(retenidos, Decimal("0")) if retenidos else None,
    }


def _remuneracion_de_cuota(cuota, alicuota: Decimal) -> Decimal:
    """La remuneración que corresponde a una cuota cargada a mano: cuota × 100 /
    alícuota, al centavo (sin alícuota, cero)."""
    cuota, alicuota = Decimal(str(cuota or 0)), Decimal(str(alicuota or 0))
    if cuota <= 0 or alicuota <= 0:
        return Decimal("0.00")
    return (cuota * 100 / alicuota).quantize(CENT, rounding=ROUND_HALF_UP)


def armar_planilla_manual(cuit: str, periodo: str, cuotas: dict, padron: dict, alicuota: Decimal,
                          altas: dict | None = None) -> dict:
    """
    La planilla de una carga A MANO (sin el archivo del Libro de Sueldos
    Digital): un renglón por afiliado activo de la empresa en el período (su
    nómina según el padrón), con la CUOTA que cargó la empresa (fuente
    «manual»; sin cargar, cero), y uno por cada alta pendiente que cuenta en el
    período (fuente «alta»). `cuotas`: {cuil: Decimal}. Sin base de datos.

    La empresa carga la cuota, no la remuneración (pedido del 04/12/2026: que
    la empresa no la vea en el portal). La remuneración de cada renglón se
    calcula: cuota × 100 / alícuota, al centavo; es la que se graba y se ve
    adentro (y la que se controla contra la DDJJ de OSEDA).
    """
    del_periodo = FL.afiliados_del_periodo(periodo, padron)
    activos = FL.activos_por_empleador(periodo, padron, del_periodo).get(cuit, {})
    altas = _altas_del_periodo(altas, periodo, activos)
    salida = []
    for cuil, a in activos.items():
        salida.append({"cuil": cuil, "id_afiliado": a["id_afiliado"], "nombre": a["apellido_nombres"],
                       "remuneracion": None, "fuente": "manual", "activo": True, "retenido": None,
                       "fecha_alta": a["fecha_alta"], "fecha_baja": a["fecha_baja"]})
    for cuil, alta in altas.items():
        salida.append(_linea_alta(cuil, alta, None))
    for l in salida:
        l["cuota"] = Decimal(str(cuotas.get(l["cuil"]) or 0)).quantize(CENT, rounding=ROUND_HALF_UP)
        l["remuneracion"] = _remuneracion_de_cuota(l["cuota"], alicuota)
    salida.sort(key=lambda l: (l["fuente"] == "alta", (l["nombre"] or "").upper(), l["cuil"]))
    return _totales(cuit, periodo, salida, activos, 0, len(salida))


def validar(lectura: dict, cuit_esperado: str | None = None) -> list[str]:
    """Los errores que impiden usar el archivo (vacío = se puede)."""
    errores = list(lectura["errores"])
    cab = lectura["cabecera"]
    if not cab:
        return errores or ["El archivo no tiene el registro 01."]
    if cab["envio"] not in ("SJ", "RE"):
        errores.append(f"Identificación del envío «{cab['envio']}»: tiene que ser SJ o RE.")
    if cuit_esperado and cab["cuit"] != cuit_esperado:
        errores.append(f"El archivo es del CUIT {cab['cuit']} y este enlace es del CUIT {cuit_esperado}.")
    periodo = f"{cab['periodo'] or 0:06d}"
    if not FL.periodo_valido(periodo):
        errores.append(f"El período del registro 01 («{cab['periodo']}») no es válido.")
    elif FL.limites(periodo)[0] > datetime.date.today():
        errores.append(f"El período {periodo[:4]}-{periodo[4:]} todavía no empezó.")
    if not any(t["f931"] for t in lectura["trabajadores"]):
        errores.append("El archivo no trae trabajadores (registros 04).")
    return errores


def calcular(cur, lectura: dict) -> dict:
    par = FL.parametros(cur)
    periodo = f"{lectura['cabecera']['periodo']:06d}"
    padron = FL.leer_padron(cur, *FL.limites(periodo))
    altas = NOV.altas_pendientes(cur, lectura["cabecera"]["cuit"])
    return {**armar_planilla(lectura, padron, par["alicuota"], altas), **par, "carga": "archivo"}


def calcular_manual(cur, cuit: str, periodo: str, cuotas: dict) -> dict:
    par = FL.parametros(cur)
    padron = FL.leer_padron(cur, *FL.limites(periodo))
    altas = NOV.altas_pendientes(cur, cuit)
    return {**armar_planilla_manual(cuit, periodo, cuotas, padron, par["alicuota"], altas), **par,
            "carga": "manual"}


def cuotas_de(cur, id_pres: int) -> dict:
    cur.execute("SELECT cuil, cuota FROM fisca_lsd_manual WHERE id_presentacion = %s", (id_pres,))
    return {f["cuil"]: f["cuota"] for f in cur.fetchall()}


def plan_actual(cur, pres: dict) -> dict:
    """La planilla de una presentación con el padrón de hoy: del archivo o de
    lo cargado a mano."""
    if pres.get("carga") == "manual":
        return calcular_manual(cur, pres["cuit"], pres["periodo"], cuotas_de(cur, pres["id"]))
    return calcular(cur, _leer(pres["archivo"], pres["cuit"]))


def _leer(contenido: bytes, cuit_esperado: str | None) -> dict:
    lectura = lsd_lector.leer_liquidacion(contenido)
    errores = validar(lectura, cuit_esperado)
    if errores:
        mas = [f"… y {len(errores) - 15} más."] if len(errores) > 15 else []
        raise ErrorPresentacion("El archivo no se puede usar. No se guardó nada.", errores[:15] + mas)
    return lectura


# ─────────────────────────────────────────────────────────────────────────────
# Presentaciones
# ─────────────────────────────────────────────────────────────────────────────

def guardar_borrador(cur, contenido: bytes, nombre: str, origen: str, cuit_esperado: str | None,
                     id_enlace: int | None, id_usuario: int | None, ip: str | None) -> int:
    """Lee el archivo, arma la planilla y la guarda sin presentar. Devuelve el id."""
    if not contenido:
        raise ErrorPresentacion("El archivo está vacío.")
    if len(contenido) > MAX_BYTES:
        raise ErrorPresentacion(f"El archivo pesa más de {MAX_BYTES // (1024 * 1024)} MB: no es un Libro de Sueldos Digital.")
    lectura = _leer(contenido, cuit_esperado)
    plan = calcular(cur, lectura)
    cab = lectura["cabecera"]
    # Un solo borrador por CUIT: subir otro archivo descarta el que no se presentó.
    cur.execute("DELETE FROM fisca_lsd_presentacion WHERE cuit = %s AND estado = 'borrador'", (cab["cuit"],))
    cur.execute("""INSERT INTO fisca_lsd_presentacion
                     (cuit, periodo, envio, tipo_liq, nro_liquidacion, archivo_nombre, archivo_sha256, archivo,
                      trabajadores, no_afiliados, afiliados_activos, activos_en_archivo, afiliados, remuneracion,
                      importe, retenido, estado, origen, id_enlace, id_usuario, ip)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'borrador', %s, %s, %s, %s)""",
                (cab["cuit"], plan["periodo"], cab["envio"], cab["tipo_liq"] or None, cab["nro_liquidacion"],
                 (nombre or "liquidacion.txt")[:200], hashlib.sha256(contenido).hexdigest(), contenido,
                 plan["trabajadores"], plan["no_afiliados"], plan["activos"], plan["en_archivo"], plan["afiliados"],
                 plan["remuneracion"], plan["importe"], plan["retenido"], origen, id_enlace, id_usuario,
                 (ip or "")[:45] or None))
    return cur.lastrowid


MAX_CUOTA = Decimal("999999999.99")


def leer_cuotas(form, prefijo: str = "cuota_") -> tuple[dict, list[str]]:
    """{cuil: Decimal} de los campos «cuota_<cuil>» del formulario de la carga a
    mano, y los errores. Vacío es cero."""
    cuotas, errores = {}, []
    for k in form:
        if not k.startswith(prefijo):
            continue
        cuil = FL._digitos(k[len(prefijo):])
        texto = (form.get(k) or "").strip()
        if len(cuil) != 11 or not texto:
            continue
        v = leer_importe(texto)
        if v is None or v < 0 or Decimal(str(v)) > MAX_CUOTA:
            errores.append(f"CUIL {cuil}: «{texto}» no es un importe de cuota.")
            continue
        cuotas[cuil] = Decimal(str(v)).quantize(CENT)
    return cuotas, errores


def leer_presentacion(cur, id_pres: int, cuit: str | None = None, bloquear: bool = False) -> dict | None:
    cur.execute(f"""SELECT p.*, e.razon_social, e.id AS id_empresa, u.nombre AS usuario
                      FROM fisca_lsd_presentacion p
                      LEFT JOIN p_empresas e ON e.CUIT = CAST(p.cuit AS UNSIGNED)
                      LEFT JOIN s_usuarios u ON u.id = p.id_usuario
                     WHERE p.id = %s {'AND p.cuit = %s' if cuit else ''}
                     {'FOR UPDATE' if bloquear else ''}""", (id_pres, cuit) if cuit else (id_pres,))
    return cur.fetchone()


def planilla_de(cur, pres: dict) -> dict:
    """La planilla de una presentación: si es la vigente, la liquidación grabada
    (es lo que se cobra); si no se presentó, se reemplazó o se anuló, la que
    sale de su archivo con el padrón de hoy (la liquidación ya es de otra)."""
    if pres.get("carga") == "manual":
        plan = plan_actual(cur, pres)
    else:
        plan = calcular(cur, lsd_lector.leer_liquidacion(pres["archivo"]))
    if pres["estado"] == "presentada" and pres["id_liquidacion"]:
        cur.execute("""SELECT d.cuil, d.id_afiliado, COALESCE(d.apellido_nombres, a.apellido_nombres) AS nombre,
                              d.remuneracion, d.cuota, d.fuente, d.activo, a.fecha_alta, a.fecha_baja
                         FROM fisca_liquidacion_detalle d
                         LEFT JOIN p_afiliados a ON a.id_afiliado = d.id_afiliado
                        WHERE d.id_liquidacion = %s
                        ORDER BY d.fuente = 'sin_lsd', nombre, d.cuil""", (pres["id_liquidacion"],))
        ret = {l["cuil"]: l["retenido"] for l in plan["lineas"]}
        plan["lineas"] = [dict(l, retenido=ret.get(l["cuil"])) for l in cur.fetchall()]
        # En la planilla del enlace, pres["importe"] es lo que informó la empresa, sin
        # la escala: acá van los totales de la liquidación, que es lo que se muestra.
        tot = pres
        if pres.get("carga") == "manual":
            tot = {"afiliados": sum(1 for l in plan["lineas"] if l["cuota"] > 0),
                   "remuneracion": sum((l["remuneracion"] for l in plan["lineas"]), Decimal("0")),
                   "importe": sum((l["cuota"] for l in plan["lineas"]), Decimal("0"))}
        for k in ("afiliados", "remuneracion", "importe", "en_archivo", "fuera_nomina", "activos"):
            plan[k] = {"afiliados": tot["afiliados"], "remuneracion": tot["remuneracion"],
                       "importe": tot["importe"], "en_archivo": pres["activos_en_archivo"],
                       "activos": pres["afiliados_activos"],
                       "fuera_nomina": sum(1 for l in plan["lineas"] if not l["activo"])}[k]
    plan["vencimiento"] = FI.vencimiento_931(cur, plan["cuit"], plan["periodo"])
    return plan


TOLERANCIA_DDJJ = Decimal("1.00")     # el redondeo del recibo mueve centavos


def control_ddjj(plan: dict) -> dict:
    """Compara la remuneración de cada renglón con la Remuneración imponible 5 de
    la DDJJ de OSEDA de ese CUIL y ese CUIT en el período (en la carga a mano, la
    calculada desde la cuota). Agrega a cada línea `ddjj` (None si no está en la
    DDJJ de este CUIT) y `dif` (presentado − DDJJ). Devuelve {"error"} si
    Railway no responde, o los contadores."""
    try:
        filas = contable_oseda.ddjj_del_periodo(plan["periodo"], [l["cuil"] for l in plan["lineas"]])
    except contable_oseda.ContableNoDisponible as e:
        return {"error": str(e)}
    rem: dict[str, Decimal] = {}
    for f in filas:
        if FL._digitos(f["cuit"]) == plan["cuit"]:
            rem[f["cuil"]] = rem.get(f["cuil"], Decimal("0")) + Decimal(str(f["rem5"] or 0))
    # Una cuota cargada a mano mueve hasta medio centavo: × 100 / alícuota son unos 20 centavos de remuneración.
    tolerancia = TOLERANCIA_DDJJ if plan.get("carga") != "manual" else max(
        TOLERANCIA_DDJJ, (Decimal("0.5") / Decimal(str(plan["alicuota"] or 1))).quantize(CENT))
    con, dif, suma = 0, 0, Decimal("0")
    for l in plan["lineas"]:
        l["ddjj"] = rem.get(l["cuil"])
        l["dif"] = None
        if l["ddjj"] is None:
            continue
        con += 1
        l["dif"] = Decimal(str(l["remuneracion"] or 0)) - l["ddjj"]
        if abs(l["dif"]) >= tolerancia:
            dif += 1
            suma += l["dif"]
    return {"error": None, "con_ddjj": con, "con_diferencia": dif, "diferencia": suma,
            "cuota_diferencia": _cuota(suma, plan["alicuota"]) if suma else Decimal("0")}


def _nota(pres: dict, plan: dict, aeda: dict | None) -> str:
    quien = "la empresa" if pres["origen"] == "empresa" else "el sindicato"
    if pres.get("carga") == "manual":
        partes = [f"Liquidada con las cuotas que cargó a mano {quien} el {datetime.date.today():%d/%m/%Y}, "
                  f"sin el Libro de Sueldos Digital (presentación {pres['id']})."]
    else:
        partes = [f"Liquidada con el Libro de Sueldos Digital que presentó {quien} el "
                  f"{datetime.date.today():%d/%m/%Y} (liquidación N.º {pres['nro_liquidacion'] or '—'}, "
                  f"presentación {pres['id']})."]
    if plan["activos"] and not plan["en_archivo"]:
        partes.append("Ningún afiliado activo del empleador "
                      + ("tiene cuota cargada." if pres.get("carga") == "manual" else "figura en el archivo."))
    if plan.get("altas"):
        partes.append(f"{plan['altas']} alta(s) informada(s) por la empresa, pendiente(s) de aprobación.")
    if plan["fuera_nomina"] - plan.get("altas", 0) > 0:
        partes.append(f"{plan['fuera_nomina'] - plan.get('altas', 0)} afiliado(s) en el archivo sin relación laboral "
                      "con el empleador en el padrón.")
    if aeda:
        partes.append(aeda["texto"])
    return " ".join(partes)[:500]


def presentar(cur, id_pres: int, id_usuario: int | None, cuit: str | None = None) -> dict:
    """La planilla pasa a ser la liquidación de ese CUIT y período. Devuelve
    {"id_liquidacion", "importe", "afiliados", "reemplazadas"}."""
    pres = leer_presentacion(cur, id_pres, cuit, bloquear=True)
    if not pres:
        raise ErrorPresentacion("No existe esa presentación.")
    if pres["estado"] != "borrador":
        raise ErrorPresentacion("Esa presentación ya se presentó o se descartó.")
    if pres.get("carga") == "manual":          # la planilla del enlace, completada con el archivo
        return confirmar_planilla(cur, pres["cuit"], pres["periodo"], cuotas_de(cur, id_pres), pres["origen"],
                                  pres["id_enlace"], id_usuario, pres["ip"])
    plan = plan_actual(cur, pres)
    periodo, hoy = plan["periodo"], datetime.date.today()
    vto = FI.vencimiento_931(cur, pres["cuit"], periodo)

    cur.execute("""SELECT id, cuit, origen, estado, importe, afiliados, observaciones,
                          aeda_importe, aeda_afiliados, id_aeda
                     FROM fisca_liquidacion WHERE cuit = %s AND periodo = %s FOR UPDATE""", (pres["cuit"], periodo))
    ya = cur.fetchone()
    aeda = FL._aeda(ya, hoy) if ya else None
    nota = _nota(pres, plan, aeda)
    valores = (hoy, vto, plan["alicuota"], plan["afiliados"], plan["remuneracion"], plan["importe"], nota,
               plan["activos"], plan["en_archivo"], aeda and aeda["importe"], aeda and aeda["afiliados"],
               aeda and aeda["id"], id_usuario)
    if ya:
        cur.execute("""UPDATE fisca_liquidacion
                          SET fecha = %s, vencimiento = %s, alicuota = %s, afiliados = %s, remuneracion = %s,
                              importe = %s, origen = 'lsd', estado = 'vigente', observaciones = %s,
                              afiliados_activos = %s, activos_con_ddjj = %s,
                              aeda_importe = %s, aeda_afiliados = %s, id_aeda = %s, id_usuario = %s
                        WHERE id = %s""", valores + (ya["id"],))
        id_liq = ya["id"]
        cur.execute("DELETE FROM fisca_liquidacion_detalle WHERE id_liquidacion = %s", (id_liq,))
    else:
        cur.execute("""INSERT INTO fisca_liquidacion
                         (fecha, vencimiento, alicuota, afiliados, remuneracion, importe, observaciones,
                          afiliados_activos, activos_con_ddjj, aeda_importe, aeda_afiliados, id_aeda, id_usuario,
                          cuit, periodo, origen, estado)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'lsd', 'vigente')""",
                    valores + (pres["cuit"], periodo))
        id_liq = cur.lastrowid
    if plan["lineas"]:
        cur.executemany("""INSERT INTO fisca_liquidacion_detalle
                             (id_liquidacion, cuil, id_afiliado, apellido_nombres, remuneracion, cuota, fuente, activo)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                        [(id_liq, l["cuil"], l["id_afiliado"], (l["nombre"] or None) and l["nombre"][:100],
                          l["remuneracion"] or 0, l["cuota"], l["fuente"], 1 if l["activo"] else 0)
                         for l in plan["lineas"]])
    cur.execute("""UPDATE fisca_lsd_presentacion SET estado = 'reemplazada'
                    WHERE cuit = %s AND periodo = %s AND estado = 'presentada' AND id <> %s""",
                (pres["cuit"], periodo, id_pres))
    reemplazadas = cur.rowcount
    cur.execute("""UPDATE fisca_lsd_presentacion
                      SET estado = 'presentada', presentado = NOW(), id_liquidacion = %s,
                          afiliados_activos = %s, activos_en_archivo = %s, afiliados = %s, no_afiliados = %s,
                          remuneracion = %s, importe = %s, retenido = %s,
                          id_usuario = COALESCE(id_usuario, %s)
                    WHERE id = %s""",
                (id_liq, plan["activos"], plan["en_archivo"], plan["afiliados"], plan["no_afiliados"],
                 plan["remuneracion"], plan["importe"], plan["retenido"], id_usuario, id_pres))
    return {"id_liquidacion": id_liq, "importe": plan["importe"], "afiliados": plan["afiliados"],
            "periodo": periodo, "reemplazadas": reemplazadas, "vencimiento": vto}


def descartar(cur, id_pres: int, cuit: str | None = None) -> bool:
    cur.execute(f"""DELETE FROM fisca_lsd_presentacion WHERE id = %s AND estado = 'borrador'
                    {'AND cuit = %s' if cuit else ''}""", (id_pres, cuit) if cuit else (id_pres,))
    return cur.rowcount > 0


def anular(cur, id_pres: int, id_usuario: int | None, motivo: str) -> dict:
    """Anula una presentación vigente: la liquidación de ese CUIT y período vuelve
    a la DDJJ de OSEDA (la lee de Railway; sin Railway no se anula nada)."""
    pres = leer_presentacion(cur, id_pres, bloquear=True)
    if not pres or pres["estado"] != "presentada":
        raise ErrorPresentacion("Solo se anula una presentación vigente.")
    texto = f"Anulada el {datetime.date.today():%d/%m/%Y}: {motivo}"[:500]
    cur.execute("UPDATE fisca_lsd_presentacion SET estado = 'anulada', observaciones = %s WHERE id = %s",
                (texto, id_pres))
    if not pres["id_liquidacion"]:
        return {"ddjj": None}
    cur.execute("UPDATE fisca_liquidacion SET origen = 'ddjj' WHERE id = %s AND origen = 'lsd'", (pres["id_liquidacion"],))
    try:
        r = FL.generar(cur, pres["periodo"], id_usuario, FL.calcular(cur, pres["periodo"]), solo_cuit=pres["cuit"])
    except FL.ErrorLiquidacion as e:
        raise ErrorPresentacion(str(e)) from e
    return {"ddjj": r}


def presentaciones(cur, cuit: str | None = None, periodo: str | None = None, estado: str | None = None,
                   limite: int = 1000) -> list[dict]:
    cond, args = ["1 = 1"], []
    if cuit:
        cond.append("p.cuit = %s"); args.append(cuit)
    if periodo:
        cond.append("p.periodo = %s"); args.append(periodo)
    if estado:
        cond.append("p.estado = %s"); args.append(estado)
    cur.execute(f"""SELECT p.id, p.cuit, p.periodo, p.carga, p.envio, p.tipo_liq, p.nro_liquidacion, p.archivo_nombre,
                           p.trabajadores, p.no_afiliados, p.afiliados_activos, p.activos_en_archivo, p.afiliados,
                           p.remuneracion, p.importe, p.retenido, p.estado, p.origen, p.id_liquidacion,
                           p.presentado, p.creado, p.observaciones, e.razon_social, u.nombre AS usuario
                      FROM fisca_lsd_presentacion p
                      LEFT JOIN p_empresas e ON e.CUIT = CAST(p.cuit AS UNSIGNED)
                      LEFT JOIN s_usuarios u ON u.id = p.id_usuario
                     WHERE {' AND '.join(cond)}
                     ORDER BY p.periodo DESC, COALESCE(p.presentado, p.creado) DESC
                     LIMIT {int(limite)}""", args)
    return cur.fetchall()


def _aaaamm(f) -> str:
    return f.strftime("%Y%m") if f else ""


def planilla_xlsx(pres: dict, plan: dict, inst: dict | None = None, portal: bool = False) -> bytes:
    """La planilla en Excel, con el formato de la de aportes del art. 38 (la que
    lee Importar Cuotas): CUIT, período y empresa en la fila 3, renglones desde la 5."""
    nombre = pres.get("razon_social") or ""
    sigla = (inst or {}).get("sigla") or (inst or {}).get("nombre") or "Sindicato"
    encabezado = [
        f"{sigla} — Planilla de cuota sindical (Ley 23.551, art. 38) · Libro de Sueldos Digital",
        f"Liquidación N.º {pres.get('nro_liquidacion') or '—'} · Alícuota {str(plan['alicuota']).replace('.', ',')} % · "
        f"Vence el {plan['vencimiento']:%d/%m/%Y} · Total a pagar $ {_pesos(plan['importe'])}",
        f"Cuit: {pres['cuit']}   Período: {plan['periodo']}   Empresa: {nombre}   ",
    ]
    manual = portal and plan.get("carga") == "manual"     # a la empresa no se le muestra la remuneración
    columnas = [{"titulo": "CUIL", "tipo": "t"}, {"titulo": "Beneficiario"}, {"titulo": "Período", "tipo": "t"},
                {"titulo": "Remuneración", "tipo": "n"}, {"titulo": "Cuota", "tipo": "n"},
                {"titulo": "Alta", "tipo": "t"}, {"titulo": "Baja", "tipo": "t"},
                {"titulo": "Retenido en el recibo", "tipo": "n"}, {"titulo": "Observación"}]
    filas = []
    for l in plan["lineas"]:
        obs = []
        if l["fuente"] == "sin_lsd":
            obs.append("Activo de la empresa que no está en el archivo")
        elif not l["activo"]:
            obs.append("Sin relación laboral con la empresa en el padrón")
        filas.append([l["cuil"], l["nombre"] or "", plan["periodo"],
                      "" if manual else _pesos(l["remuneracion"]), _pesos(l["cuota"]),
                      _aaaamm(l.get("fecha_alta")), _aaaamm(l.get("fecha_baja")),
                      _pesos(l["retenido"]) if l.get("retenido") is not None else "", "; ".join(obs)])
    filas.append(["", "Total", "", "" if manual else _pesos(plan["remuneracion"]), _pesos(plan["importe"]), "", "",
                  _pesos(plan["retenido"]) if plan.get("retenido") is not None else "", ""])
    return xlsx(f"Cuota {plan['periodo']}", columnas, filas, encabezado=encabezado)


def _nombre_planilla(pres: dict) -> str:
    return f"Cuota sindical {pres['periodo'][:4]}-{pres['periodo'][4:]} {pres['cuit']}.xlsx"


def _institucion() -> dict:
    """Sigla y nombre del sindicato para el portal (no hay sesión, así que el
    context processor de app.py no los pone)."""
    from institucion import encabezado
    try:
        return encabezado()
    except Exception:            # noqa: BLE001 — el portal se muestra igual, sin el nombre
        import logging
        logging.getLogger(__name__).exception("No se pudieron leer los datos del sindicato")
        return {}


def datos_empleador(cur, empresa: dict) -> dict:
    """La solapa «Cuota sindical» de Empleadores: enlace vigente, presentaciones
    y los mails a los que se manda el enlace."""
    if falta_esquema(cur):
        return {"falta_esquema": True, "sql": SQL_ESQUEMA}
    cuit = FL._digitos(empresa.get("CUIT"))
    sin_novedades = NOV.falta_esquema(cur)
    emails = emails_empresa(cur, empresa)
    return {"falta_esquema": False, "enlace": con_direccion(cur, enlace_vigente(cur, cuit), empresa, emails),
            "presentaciones": presentaciones(cur, cuit=cuit, limite=100),
            "emails": emails, "estados": ESTADOS,
            "novedades": [] if sin_novedades else NOV.novedades(cur, cuit=cuit, limite=100),
            "estados_nov": NOV.ESTADOS, "tipos_nov": NOV.TIPOS}


# ─────────────────────────────────────────────────────────────────────────────
# La cuota del período según la DDJJ de OSEDA (pedido del 04/12/2026)
# ─────────────────────────────────────────────────────────────────────────────

#: De dónde sale la cuota del período, con las palabras de la empresa.
ORIGENES_CUOTA = {"ddjj": ("Su DDJJ de OSEDA", "info"), "lsd": ("El Libro de Sueldos Digital", "ok"),
                  "aeda": ("Liquidación anterior", "neutro"), "nomina": ("Nómina", "neutro")}
#: De dónde sale la cuota de cada afiliado (fisca_liquidacion.FUENTES), para la empresa.
#: «nuevo»: está hoy en su nómina pero empezó después del mes (no tiene cuota de ese mes).
FUENTES_PORTAL = {"ddjj": ("En su DDJJ", "ok"), "escala": ("No está en su DDJJ", "naranja"),
                  "sin_ddjj": ("No está en su DDJJ", "warn"), "lsd": ("En el archivo", "ok"),
                  "sin_lsd": ("No está en el archivo", "warn"), "manual": ("Cargada por ustedes", "info"),
                  "alta": ("Alta informada", "info"), "aeda": ("Liquidación anterior", "neutro"),
                  "nomina": ("Nómina", "neutro"), "nuevo": ("Ingresó después", "neutro")}
#: Los renglones a los que la empresa les puede cargar la cuota: los que no salen de su DDJJ.
FUENTES_EDITABLES = ("escala", "sin_ddjj", "manual", "alta")
#: Sin cuota informada por la empresa ni por su DDJJ (adentro, por la escala o en cero).
FUENTES_SIN_INFORMAR = ("escala", "sin_ddjj")
TOLERANCIA_SALDO = Decimal("0.01")


def cuota_informada(importe, lineas: list[dict]) -> Decimal:
    """La cuota del mes que ve la empresa (pedido del 31/12/2026: a quien no está
    en su DDJJ no se le pone importe): la de la liquidación menos lo que adentro
    se liquidó por la escala del convenio. `lineas`: su detalle."""
    escala = sum((Decimal(str(l["cuota"] or 0)) for l in lineas if l["fuente"] == "escala"), Decimal("0"))
    return max(Decimal(str(importe or 0)) - escala, Decimal("0.00"))


def cambio_la_cuota(confirmado, importe, informada) -> bool:
    """¿La cuota cambió después de confirmar la planilla? Se compara con lo que ve
    la empresa y también con el total de la liquidación, que es lo que guardaban
    las confirmadas hasta el 31/12/2026 (incluía la escala)."""
    if confirmado is None:
        return False
    return all(abs(Decimal(str(confirmado)) - Decimal(str(v or 0))) > TOLERANCIA_SALDO for v in (importe, informada))


def actualizar_con_ddjj(conn, cuit: str, periodo: str) -> dict:
    """Liquida con la DDJJ de OSEDA (y lo que cargó la empresa) el período del
    CUIT (FL.liquidar_cuit), en su propia transacción. Nunca corta la página: si
    Railway no responde o algo falla, devuelve el aviso y se muestra lo que ya
    estaba liquidado. {"con_ddjj": [...], "liquidados": [...], "aviso": str|None}"""
    import logging
    hoy = datetime.date.today()
    nota = f"Liquidada con su DDJJ de OSEDA al entrar la empresa por su enlace el {hoy:%d/%m/%Y}."
    try:
        conn.begin()
        with conn.cursor() as cur:
            r = FL.liquidar_cuit(cur, cuit, [periodo], nota=nota)
        conn.commit()
        return {**r, "aviso": None}
    except FL.ErrorLiquidacion as e:
        conn.rollback()
        logging.getLogger(__name__).warning("Enlace %s: sin la DDJJ de OSEDA: %s", cuit, e)
        aviso = "En este momento no pudimos consultar su DDJJ de OSEDA: se muestra la cuota ya calculada."
    except Exception:            # noqa: BLE001 — la página se muestra igual, con lo ya liquidado
        conn.rollback()
        logging.getLogger(__name__).exception("Enlace %s: no se pudo liquidar con la DDJJ de OSEDA", cuit)
        aviso = "No pudimos actualizar la cuota con su DDJJ de OSEDA: se muestra la ya calculada."
    return {"con_ddjj": [], "liquidados": [], "aviso": aviso}


def estado_cuota(c: dict, hoy: datetime.date | None = None) -> tuple[str, str]:
    """(texto, tipo) de la cuota de un mes para la empresa, por el saldo y el vencimiento."""
    hoy = hoy or datetime.date.today()
    if c["importe"] <= 0:
        return "Sin cuota", "neutro"
    if c["saldo"] <= TOLERANCIA_SALDO:
        return "Pagada", "ok"
    vencida = bool(c.get("vencimiento") and c["vencimiento"] < hoy)
    if c["aplicado"] > 0:
        return ("Pago parcial, vencida", "danger") if vencida else ("Pago parcial", "warn")
    return ("Vencida", "danger") if vencida else ("A pagar", "info")


def sin_cuota(filas: list[dict], cuotas: dict) -> list[dict]:
    """Los renglones que no dejan confirmar la planilla (pedido del 31/12/2026:
    «dejar confirmar en cero solo si se informa baja»): vacíos o en cero, sin una
    baja que valga para el mes (`baja_vale`, NOV.bajas_informadas). Lo que vale
    es lo que se confirma (`cuotas`) en las casillas y, en lo demás, la cuota de
    su DDJJ. Sin base de datos."""
    salida = []
    for f in filas:
        if f["fuente"] == "nuevo" or f.get("baja_vale"):
            continue                        # empezó después del mes, o se fue
        v = cuotas.get(f["cuil"]) if f["fuente"] in FUENTES_EDITABLES else f["cuota"]
        if not v or Decimal(str(v)) <= 0:
            salida.append(f)
    return salida


def error_sin_cuota(faltan: list[dict], periodo: str) -> ErrorPresentacion:
    """El mensaje para la empresa, con cada afiliado y qué hacer."""
    detalle = []
    for f in faltan:
        quien = f"{f['nombre'] or '(alta informada)'} (CUIL {f['cuil']})"
        baja = f.get("baja_pendiente")
        if f["fuente"] == "alta":
            que = "carguen su cuota o retiren el alta que informaron."
        elif baja:
            que = (f"la baja que informaron es del {baja['fecha']:%d/%m/%Y}, posterior al mes: carguen su cuota "
                   "del mes.")
        elif f["fuente"] in FUENTES_EDITABLES:
            que = "carguen su cuota o informen su baja."
        else:
            que = "en su DDJJ figura sin remuneración: informen su baja o comuníquense con el sindicato."
        detalle.append(f"{quien}: {que}")
    return ErrorPresentacion(
        f"No se confirmó la planilla de {periodo[:4]}-{periodo[4:]}: hay {len(faltan)} afiliado(s) sin cuota. Un "
        "afiliado puede quedar vacío o en 0 solo si informaron su baja, con fecha hasta el último día del mes.", detalle)


def renglones_grilla(lineas: list[dict], valores: dict, altas: dict, nomina: list[dict], periodo: str,
                     solo_lectura: bool = False) -> list[dict]:
    """
    Los renglones de la grilla del enlace, sin base de datos: los de la cuota
    del mes (`lineas`: el detalle de la liquidación o lo que daría), más las
    altas pendientes que cuentan en el mes y todavía no tienen cuota, más los de
    su nómina de hoy que empezaron después del mes (sin cuota, para poder
    informar su baja). A cada uno: `editable` (la empresa le carga la cuota: no
    sale de su DDJJ), `valor` (lo que va en la casilla: de `valores`, {cuil:
    {"cuota"}}, lo confirmado o el borrador), y de la nómina de hoy `en_nomina` y `baja_pendiente`.
    El que adentro va por la escala sale sin cuota (None): la empresa no la informó.
    Primero los que se pueden cargar, después el resto; cada grupo por nombre.
    """
    hasta = FL.limites(periodo)[1]
    hoy_por_cuil = {n["cuil"]: n for n in nomina}
    filas = {}
    for l in lineas:
        f = dict(l)
        f["editable"] = not solo_lectura and f["fuente"] in FUENTES_EDITABLES
        f["valor"] = (valores.get(f["cuil"]) or {}).get("cuota") if f["editable"] else None
        if f["fuente"] == "escala":
            f["cuota"] = None
        filas[f["cuil"]] = f
    for cuil, a in altas.items():
        if cuil in filas or not a.get("fecha") or a["fecha"] > hasta:
            continue
        filas[cuil] = {"cuil": cuil, "nombre": a.get("apellido_nombres"), "fuente": "alta", "activo": False,
                       "cuota": Decimal("0.00"), "antiguedad": None, "editable": not solo_lectura,
                       "valor": None if solo_lectura else (valores.get(cuil) or {}).get("cuota"),
                       "fecha_alta": a["fecha"]}
    for cuil, n in hoy_por_cuil.items():
        if cuil not in filas:
            filas[cuil] = {"cuil": cuil, "nombre": n["apellido_nombres"], "fuente": "nuevo", "activo": True,
                           "cuota": None, "antiguedad": None, "editable": False, "valor": None,
                           "desde": n.get("fecha_inicio")}
    for f in filas.values():
        n = hoy_por_cuil.get(f["cuil"])
        f["en_nomina"] = bool(n)
        f["baja_pendiente"] = n["baja_pendiente"] if n else None
        if f["fuente"] == "alta" and not f.get("fecha_alta"):
            f["fecha_alta"] = (altas.get(f["cuil"]) or {}).get("fecha")
    return sorted(filas.values(), key=lambda f: (not f["editable"], (f["nombre"] or "").upper(), f["cuil"]))


def grilla_empresa(cur, cuit: str, periodo: str) -> dict:
    """
    La cuota del mes para el enlace, en una grilla: la liquidación vigente (con
    lo pagado y el saldo) y sus renglones (sin la remuneración) y, si todavía no
    hay liquidación —no llegó la DDJJ y no cargaron nada—, la nómina con las
    casillas vacías (`preliminar`, sin grabar nada). `total`, `a_pagar` y el
    estado son sobre lo informado, sin la escala (`cuota_informada`).
    Lo presentado con el Libro de Sueldos Digital entero (origen «lsd») se
    muestra sin poder cambiarlo.
    """
    par = FL.parametros(cur)
    liq = None
    if not FA.falta_esquema(cur):
        liq = next((l for l in FA.liquidaciones_de(cur, cuit) if str(l["periodo"]) == periodo), None)
    cargadas = FL.cuotas_cargadas(cur, periodo, cuit).get(cuit, {})
    borrador = carga_del_mes(cur, cuit, periodo, "borrador")
    confirmada = carga_del_mes(cur, cuit, periodo, "presentada")
    # Lo que va en las casillas: lo del borrador (completado con el archivo) o lo confirmado.
    valores = ({c: {"cuota": v} for c, v in cuotas_de(cur, borrador["id"]).items()} if borrador
               else {c: {"cuota": v["cuota"]} for c, v in cargadas.items()})
    if liq:
        cur.execute("""SELECT d.cuil, COALESCE(d.apellido_nombres, a.apellido_nombres) AS nombre, d.fuente,
                              d.activo, d.antiguedad, d.cuota
                         FROM fisca_liquidacion_detalle d
                         LEFT JOIN p_afiliados a ON a.id_afiliado = d.id_afiliado
                        WHERE d.id_liquidacion = %s""", (liq["id"],))
        lineas = cur.fetchall()
        pagos = [a for a in FA.aplicaciones_de(cur, cuit) if a["id_liquidacion"] == liq["id"] and not a["muerta"]]
    else:
        padron = FL.leer_padron(cur, *FL.limites(periodo))
        e = FL.armar(periodo, padron, [], par["alicuota"], FL.leer_escalas(cur), {cuit: cargadas}).get(cuit)
        lineas, pagos = (e["lineas"] if e else []), []
    solo_lectura = bool(liq and liq["origen"] == "lsd")
    sin_novedades = NOV.falta_esquema(cur)
    altas = {} if sin_novedades else NOV.altas_pendientes(cur, cuit)
    filas = renglones_grilla(lineas, valores, altas, NOV.nomina(cur, cuit), periodo, solo_lectura)
    bajas = NOV.bajas_informadas(cur, cuit, *FL.limites(periodo))
    for f in filas:
        f["baja_vale"] = bajas.get(f["cuil"])
    total = (cuota_informada(liq["importe"], lineas) if liq
             else sum((f["cuota"] for f in filas if f["cuota"] is not None), Decimal("0")))
    a_pagar = Decimal("0")
    if liq:
        a_pagar = max(total - liq["aplicado"], Decimal("0"))
        if total <= 0 and any(l["fuente"] in FUENTES_SIN_INFORMAR for l in lineas):
            liq["estado_txt"], liq["estado_tipo"] = "Falta cargar", "warn"
        else:
            liq["estado_txt"], liq["estado_tipo"] = estado_cuota(
                {**liq, "importe": total, "saldo": total - liq["aplicado"]})
    return {"periodo": periodo, "liq": liq, "pagos": pagos, "filas": filas, "alicuota": par["alicuota"],
            "preliminar": liq is None, "solo_lectura": solo_lectura, "borrador": borrador,
            "confirmada": confirmada,
            "cambio": bool(confirmada and liq and cambio_la_cuota(confirmada["importe"] or 0, liq["importe"], total)),
            "editables": sum(1 for f in filas if f["editable"]),
            "cargadas": len(cargadas),
            "total": total, "a_pagar": a_pagar,
            "vencimiento": liq["vencimiento"] if liq else FI.vencimiento_931(cur, cuit, periodo),
            "sin_novedades": sin_novedades}


#: El nombre de la planilla que confirma la empresa en su enlace (fisca_lsd_presentacion.archivo_nombre).
NOMBRE_PLANILLA = "Planilla del enlace"


def carga_del_mes(cur, cuit: str, periodo: str, estado: str) -> dict | None:
    """La última planilla del enlace (carga «manual») del CUIT y el mes en ese
    estado: «borrador» (completada con el archivo, sin confirmar) o
    «presentada» (confirmada)."""
    cur.execute("""SELECT id, estado, presentado, creado, importe, afiliados, archivo_nombre, origen, id_liquidacion,
                          (archivo IS NOT NULL) AS con_archivo
                     FROM fisca_lsd_presentacion
                    WHERE cuit = %s AND periodo = %s AND carga = 'manual' AND estado = %s
                    ORDER BY id DESC LIMIT 1""", (cuit, periodo, estado))
    return cur.fetchone()


def confirmar_planilla(cur, cuit: str, periodo: str, cuotas: dict, origen: str, id_enlace: int | None,
                       id_usuario: int | None, ip: str | None) -> dict:
    """
    La empresa confirma la planilla del mes: es su PRESENTACIÓN (pedido del
    04/12/2026: «un botón para confirmar planilla y que se genere la
    presentación»). Guarda lo que cargó en las casillas —la cuota de los que no
    están en su DDJJ y de sus altas pendientes; lo demás no se guarda— en una
    presentación «manual» presentada (si había un borrador completado con el
    archivo, es ése, con su archivo; la presentada anterior del mes queda
    «reemplazada») y liquida el mes con su DDJJ y esas cuotas
    (FL.liquidar_cuit). Se confirma aunque todo salga de la DDJJ. Sin Railway
    no se guarda nada. Con un afiliado vacío o en cero y sin su baja informada no
    se confirma (`sin_cuota`; se mira con la DDJJ recién leída, y quien llama
    deshace todo). La casilla vacía de una baja que vale se guarda como 0, igual
    que si lo hubieran escrito: adentro se liquida en cero y no por la escala.
    """
    g = grilla_empresa(cur, cuit, periodo)
    if g["solo_lectura"]:
        raise ErrorPresentacion("La cuota de este mes ya está presentada con el Libro de Sueldos Digital: para "
                                "cambiarla, comuníquense con el sindicato.")
    if not any(f["fuente"] != "nuevo" for f in g["filas"]):
        raise ErrorPresentacion("En el mes no hay afiliados en la empresa: no hay planilla que confirmar. Si falta "
                                "alguien, informen el alta.")
    editables = {f["cuil"] for f in g["filas"] if f["editable"]}
    cuotas = {c: Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP) for c, v in cuotas.items() if c in editables}
    for f in g["filas"]:
        if f["editable"] and f["baja_vale"]:
            cuotas.setdefault(f["cuil"], Decimal("0.00"))
    ip = (ip or "")[:45] or None
    borrador = g["borrador"]
    if borrador:
        id_pres = borrador["id"]
        cur.execute("DELETE FROM fisca_lsd_manual WHERE id_presentacion = %s", (id_pres,))
        cur.execute("""UPDATE fisca_lsd_presentacion
                          SET estado = 'presentada', presentado = NOW(), origen = %s, trabajadores = %s,
                              id_enlace = COALESCE(%s, id_enlace), id_usuario = COALESCE(%s, id_usuario),
                              ip = COALESCE(%s, ip)
                        WHERE id = %s""", (origen, len(g["filas"]), id_enlace, id_usuario, ip, id_pres))
    else:
        cur.execute("""INSERT INTO fisca_lsd_presentacion
                         (cuit, periodo, carga, archivo_nombre, trabajadores, estado, presentado, origen, id_enlace,
                          id_usuario, ip)
                       VALUES (%s, %s, 'manual', %s, %s, 'presentada', NOW(), %s, %s, %s, %s)""",
                    (cuit, periodo, NOMBRE_PLANILLA, len(g["filas"]), origen, id_enlace, id_usuario, ip))
        id_pres = cur.lastrowid
    cur.execute("""UPDATE fisca_lsd_presentacion SET estado = 'reemplazada'
                    WHERE cuit = %s AND periodo = %s AND carga = 'manual' AND estado = 'presentada' AND id <> %s""",
                (cuit, periodo, id_pres))
    reemplazadas = cur.rowcount
    if cuotas:
        cur.executemany("INSERT INTO fisca_lsd_manual (id_presentacion, cuil, cuota) VALUES (%s, %s, %s)",
                        [(id_pres, c, v) for c, v in sorted(cuotas.items())])
    quien = "la empresa por su enlace" if origen == "empresa" else "el sindicato"
    try:
        FL.liquidar_cuit(cur, cuit, [periodo], id_usuario=id_usuario, forzar=True,
                         nota=f"Planilla confirmada por {quien} el {datetime.date.today():%d/%m/%Y} "
                              f"(presentación {id_pres}).")
    except FL.ErrorLiquidacion as e:
        raise ErrorPresentacion("En este momento no pudimos consultar su DDJJ de OSEDA: no se confirmó nada. "
                                "Prueben de nuevo en un rato.") from e
    faltan = sin_cuota(grilla_empresa(cur, cuit, periodo)["filas"], cuotas)
    if faltan:
        raise error_sin_cuota(faltan, periodo)
    cur.execute("""SELECT id, importe, afiliados, afiliados_activos, remuneracion, vencimiento
                     FROM fisca_liquidacion WHERE cuit = %s AND periodo = %s AND estado = 'vigente'""",
                (cuit, periodo))
    liq = cur.fetchone()
    informada = Decimal("0")
    if liq:
        cur.execute("SELECT fuente, remuneracion, cuota FROM fisca_liquidacion_detalle WHERE id_liquidacion = %s",
                    (liq["id"],))
        detalle = cur.fetchall()
        informada = cuota_informada(liq["importe"], detalle)
        por_escala = [d for d in detalle if d["fuente"] == "escala"]
        cur.execute("""UPDATE fisca_lsd_presentacion
                          SET id_liquidacion = %s, afiliados_activos = %s, activos_en_archivo = %s, afiliados = %s,
                              remuneracion = %s, importe = %s
                        WHERE id = %s""",
                    (liq["id"], liq["afiliados_activos"], len(cuotas), liq["afiliados"] - len(por_escala),
                     liq["remuneracion"] - sum((d["remuneracion"] for d in por_escala), Decimal("0")),
                     informada, id_pres))
    return {"id_presentacion": id_pres, "cargadas": len(cuotas), "liquidacion": liq, "periodo": periodo,
            "id_liquidacion": liq and liq["id"], "importe": liq["importe"] if liq else Decimal("0"),
            "informada": informada,
            "afiliados": liq["afiliados"] if liq else 0, "reemplazadas": reemplazadas,
            "vencimiento": liq["vencimiento"] if liq else FI.vencimiento_931(cur, cuit, periodo)}


def cuotas_del_archivo(lectura: dict, editables: set, alicuota: Decimal) -> dict:
    """{cuil: cuota} de los afiliados de `editables` que están en el archivo del
    Libro de Sueldos Digital: su Remuneración imponible 5 (registro 04) por la
    alícuota. Sin base de datos."""
    salida = {}
    for t in lectura["trabajadores"]:
        if t["cuil"] in editables and t["f931"]:
            salida[t["cuil"]] = _cuota(t["f931"].get("base_imponible_5") or 0, alicuota)
    return salida


def completar_con_archivo(cur, cuit: str, periodo: str, contenido: bytes, nombre: str, origen: str,
                          id_enlace: int | None, id_usuario: int | None, ip: str | None) -> dict:
    """La empresa sube el archivo del Libro de Sueldos Digital para completar las
    casillas: los afiliados que no están en su DDJJ toman la cuota del archivo
    (los que no están en el archivo conservan lo que había). Queda como
    BORRADOR de la planilla del mes, con el archivo: cuenta recién cuando la
    empresa la confirma (`confirmar_planilla`). No liquida nada."""
    if not contenido:
        raise ErrorPresentacion("Elijan el archivo del Libro de Sueldos Digital.")
    if len(contenido) > MAX_BYTES:
        raise ErrorPresentacion(f"El archivo pesa más de {MAX_BYTES // (1024 * 1024)} MB: no es un Libro de Sueldos Digital.")
    lectura = _leer(contenido, cuit)
    per = f"{lectura['cabecera']['periodo']:06d}"
    if per != periodo:
        raise ErrorPresentacion(f"El archivo es de {per[:4]}-{per[4:]} y la cuota de esta página es de "
                                f"{periodo[:4]}-{periodo[4:]}.")
    g = grilla_empresa(cur, cuit, periodo)
    if g["solo_lectura"]:
        raise ErrorPresentacion("La cuota de este mes ya está presentada con el Libro de Sueldos Digital: para "
                                "cambiarla, comuníquense con el sindicato.")
    editables = {f["cuil"] for f in g["filas"] if f["editable"]}
    if not editables:
        raise ErrorPresentacion("No hay cuotas que completar: todos los afiliados del mes están en su DDJJ.")
    del_archivo = cuotas_del_archivo(lectura, editables, g["alicuota"])
    if not del_archivo:
        raise ErrorPresentacion("El archivo no trae a ninguno de los afiliados que no están en su DDJJ.")
    previas = {f["cuil"]: f["valor"] for f in g["filas"] if f["editable"] and f["valor"] is not None}
    cuotas = {**previas, **del_archivo}
    cur.execute("""DELETE FROM fisca_lsd_presentacion
                    WHERE cuit = %s AND periodo = %s AND carga = 'manual' AND estado = 'borrador'""", (cuit, periodo))
    cur.execute("""INSERT INTO fisca_lsd_presentacion
                     (cuit, periodo, carga, archivo_nombre, archivo_sha256, archivo, trabajadores, estado, origen,
                      id_enlace, id_usuario, ip)
                   VALUES (%s, %s, 'manual', %s, %s, %s, %s, 'borrador', %s, %s, %s, %s)""",
                (cuit, periodo, f"{NOMBRE_PLANILLA} · {nombre or 'liquidacion.txt'}"[:200],
                 hashlib.sha256(contenido).hexdigest(), contenido, len(g["filas"]), origen, id_enlace, id_usuario,
                 (ip or "")[:45] or None))
    id_pres = cur.lastrowid
    cur.executemany("INSERT INTO fisca_lsd_manual (id_presentacion, cuil, cuota) VALUES (%s, %s, %s)",
                    [(id_pres, c, v) for c, v in sorted(cuotas.items())])
    return {"id_presentacion": id_pres, "del_archivo": len(del_archivo),
            "faltan": len(editables - set(cuotas))}


def planilla_pdf(cur, pres: dict, inst: dict | None = None) -> io.BytesIO:
    """La planilla confirmada en PDF (pedido del 04/12/2026: «un pdf de la
    planilla que el empleador pueda descargar»): el membrete del sindicato, la
    empresa, el mes, cuándo se confirmó, el vencimiento, cada afiliado con su
    cuota y de dónde sale —sin la remuneración, como en el enlace—, el total y
    dónde se paga. Los renglones son los de la liquidación del mes; si cambió
    después de confirmarla (una DDJJ rectificada), lo dice."""
    from xml.sax.saxutils import escape

    import instructivo_empresa
    import institucion
    import pagos_pdf as PP
    periodo = str(pres["periodo"])
    cur.execute("""SELECT l.*, e.razon_social FROM fisca_liquidacion l
                     LEFT JOIN p_empresas e ON e.CUIT = CAST(l.cuit AS UNSIGNED)
                    WHERE l.id = %s""", (pres["id_liquidacion"],))
    liq = cur.fetchone() or {}
    cur.execute("""SELECT d.cuil, COALESCE(d.apellido_nombres, a.apellido_nombres) AS nombre, d.fuente, d.activo,
                          d.cuota
                     FROM fisca_liquidacion_detalle d
                     LEFT JOIN p_afiliados a ON a.id_afiliado = d.id_afiliado
                    WHERE d.id_liquidacion = %s ORDER BY nombre, d.cuil""", (pres["id_liquidacion"],))
    lineas = cur.fetchall()
    informada = cuota_informada(liq.get("importe"), lineas)      # sin la escala, como en el enlace
    aviso = None if pres["estado"] == "presentada" else "Reemplazada por una posterior"
    doc = PP._Doc("Planilla de cuota sindical", f"{periodo[:4]}-{periodo[4:]}", aviso)
    doc.datos("EMPLEADOR", [("Razón social", PP._txt(liq.get("razon_social") or pres.get("razon_social"))),
                            ("CUIT", PP._cuit(pres["cuit"]))])
    doc.datos("PLANILLA", [
        ("Mes", f"{periodo[:4]}-{periodo[4:]}"),
        ("Confirmada", pres["presentado"].strftime("%d/%m/%Y %H:%M") if pres.get("presentado") else None),
        ("Presentación N.º", str(pres["id"])),
        ("Alícuota", f"{Decimal(str(liq.get('alicuota') or 0)):.2f} %".replace(".", ",") if liq.get("alicuota") else None),
        ("Afiliados con cuota", str(sum(1 for l in lineas if l["cuota"] > 0 and l["fuente"] != "escala"))),
        ("Vence", PP._fecha(liq.get("vencimiento"))),
        ("Cuota del mes", PP._pesos(informada))])
    filas = []
    for l in lineas:
        texto = FUENTES_PORTAL.get(l["fuente"], (l["fuente"], ""))[0]
        if l["fuente"] == "ddjj" and not l["activo"]:
            texto += " · no figura en su nómina"
        filas.append([PP._txt(l["cuil"]), PP._txt(l["nombre"]) or "(alta informada)", escape(texto),
                      "Sin informar" if l["fuente"] in FUENTES_SIN_INFORMAR
                      else PP._pesos(l["cuota"]).replace("$ ", "")])
    doc.tabla("AFILIADOS", ["CUIL", "Apellido y nombres", "De dónde sale", "Cuota"], filas, [2.6, 7.4, 4.4, 2.6],
              derecha=(3,), total=("Total", PP._pesos(informada).replace("$ ", "")))
    if liq.get("importe") is not None and cambio_la_cuota(pres.get("importe"), liq["importe"], informada):
        doc.story.append(doc.P(f"Al confirmarla la cuota era {PP._pesos(pres['importe'])}: cambió después (su DDJJ se "
                               "rectificó o cambió el padrón). Esta planilla muestra la cuota de hoy.",
                               fontSize=8.5, textColor=doc.RED, spaceAfter=8))
    pago = pago_cuota_portal()
    cuenta = instructivo_empresa.filas_cuenta(pago)
    if cuenta:
        doc.datos("DÓNDE SE PAGA", cuenta)
        for linea in (pago.get("indicaciones") or "").splitlines():
            if linea.strip():
                doc.story.append(doc.P(escape(linea.strip()), fontSize=8.5, spaceAfter=3))
    else:
        doc.story.append(doc.P("Pidan al sindicato los datos de la cuenta para pagar la cuota.", fontSize=8.5,
                               spaceAfter=6))
    doc.story.append(doc.P(escape(CONFIDENCIALIDAD), fontSize=7, leading=9, textColor=doc.MUTED, spaceBefore=8))
    return doc.pdf(f"Planilla cuota sindical {periodo[:4]}-{periodo[4:]}")


def nombre_planilla_pdf(pres: dict) -> str:
    p = str(pres["periodo"])
    return f"Planilla cuota sindical {p[:4]}-{p[4:]} CUIT {pres['cuit']}.pdf"


# ─────────────────────────────────────────────────────────────────────────────
# Portal de la empresa (sin sesión: el enlace es la credencial)
# ─────────────────────────────────────────────────────────────────────────────

def _enlace_o_404(cur, token: str) -> dict:
    enlace = enlace_por_token(cur, token)
    if not enlace:
        abort(404)
    return enlace


@portal_bp.before_request
def _token_con_formato():
    """Un token que ni siquiera tiene el formato no va a la base."""
    if not RE_TOKEN.match((request.view_args or {}).get("token") or ""):
        abort(404)


@portal_bp.app_template_global("pago_cuota_portal")
def pago_cuota_portal() -> dict:
    """La cuenta donde se paga la cuota y el contacto (institucion.pago_cuota),
    para el bloque «Pago de la cuota y consultas» y el pie del portal. Si no
    se pueden leer, el portal se muestra igual, sin ellos."""
    import institucion
    try:
        return institucion.pago_cuota()
    except Exception:            # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("No se pudieron leer los datos de pago de la cuota")
        return {}


@portal_bp.errorhandler(404)
def _portal_404(_e):
    return render_template("portal/invalido.html", inst=_institucion()), 404


def periodo_anterior(hoy: datetime.date | None = None) -> str:
    """El mes anterior, «AAAAMM»: el que normalmente se presenta."""
    hoy = hoy or datetime.date.today()
    m = hoy.year * 12 + hoy.month - 2
    return f"{m // 12:04d}{m % 12 + 1:02d}"


def _pagina_empresa(token: str, errores: list[str] | None = None, estado: int = 200, form=None,
                    error_en: str | None = None, actualizar: bool = False):
    """La página de la empresa. `error_en`: el bloque al que va el error (la
    grilla de las cuotas, la baja de un renglón, el comprobante o el alta) para mostrarlo ahí y
    no arriba de todo. `actualizar`: antes de mostrar la cuota, liquidarla con
    la DDJJ de OSEDA (al entrar, no al volver a mostrar la página con un error)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
        periodo = periodo_anterior()
        ddjj = actualizar_con_ddjj(conn, enlace["cuit"], periodo) if actualizar else None
        with conn.cursor() as cur:
            cur.execute("UPDATE fisca_enlace_empresa SET ultimo_uso = NOW(), usos = usos + 1 WHERE id = %s",
                        (enlace["id"],))
            sin_carga = falta_esquema_manual(cur)
            grilla = grilla_empresa(cur, enlace["cuit"], periodo)
            contactos = contactos_cuota(cur, enlace.get("id_empresa"))
            novedades = [] if grilla["sin_novedades"] else NOV.novedades(cur, cuit=enlace["cuit"], limite=60)
            sin_comprobantes = COMP.falta_esquema(cur)
            comprobantes = [] if sin_comprobantes else COMP.comprobantes(cur, cuit=enlace["cuit"], limite=24)
    if sin_carga:
        for f in grilla["filas"]:
            f["editable"] = False
        grilla["editables"] = 0
    # Lo que escribieron, si la página vuelve con un error al guardar.
    textos = {k[6:]: v for k, v in (form or {}).items() if k.startswith("cuota_")} if error_en == "cuotas" else {}
    return render_template("portal/empresa.html", enlace=enlace, token=token, g=grilla, ddjj=ddjj, textos=textos,
                           contactos=contactos, comprobantes=comprobantes, sin_comprobantes=sin_comprobantes,
                           estados_comp=COMP.ESTADOS,
                           origenes_cuota=ORIGENES_CUOTA, fuentes_cuota=FUENTES_PORTAL,
                           confidencialidad=CONFIDENCIALIDAD, novedades=novedades,
                           sin_novedades=grilla["sin_novedades"], estados_nov=NOV.ESTADOS, tipos_nov=NOV.TIPOS,
                           hoy=datetime.date.today(), form=form or {}, error_en=error_en,
                           ficha_mb=NOV.DOC.MAX_MB, inst=_institucion(), max_mb=MAX_BYTES // (1024 * 1024),
                           errores=errores if not error_en else None,
                           errores_bloque=errores if error_en else None), estado


@portal_bp.route("/<token>")
def empresa(token):
    return _pagina_empresa(token, actualizar=True)


# ── La cuota del mes: lo que carga la empresa ───────────────────────────────

@portal_bp.route("/<token>/confirmar", methods=["POST"])
def confirmar(token):
    """La empresa confirma la planilla del mes con lo que cargó: queda la presentación."""
    cuotas_form, errores = leer_cuotas(request.form)
    if errores:
        return _pagina_empresa(token, errores, 422, form=request.form, error_en="cuotas")
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
            if falta_esquema_manual(cur):
                raise ErrorPresentacion("Por ahora las cuotas no se pueden cargar por acá: avisen al sindicato.")
            r = confirmar_planilla(cur, enlace["cuit"], periodo_anterior(), cuotas_form, "empresa", enlace["id"],
                                   None, request.remote_addr)
        conn.commit()
    except ErrorPresentacion as e:
        conn.rollback()
        return _pagina_empresa(token, e.lista(), 422, form=request.form, error_en="cuotas")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    flash(f"Planilla confirmada: la cuota de {r['periodo'][:4]}-{r['periodo'][4:]} es $ {_pesos(r['informada'])} y vence "
          f"el {r['vencimiento']:%d/%m/%Y}. La pueden descargar en PDF.")
    return redirect(url_for("portal.empresa", token=token) + "#cuota")


@portal_bp.route("/<token>/planilla/<int:id_pres>.pdf")
def planilla_pdf_portal(token, id_pres):
    """La planilla confirmada, en PDF, para la empresa."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
            pres = leer_presentacion(cur, id_pres, enlace["cuit"])
            if (not pres or pres.get("carga") != "manual" or pres["estado"] not in ("presentada", "reemplazada")
                    or not pres["id_liquidacion"]):
                abort(404)
            buf = planilla_pdf(cur, pres)
    buf.seek(0)
    return send_file(buf, mimetype="application/pdf", as_attachment=True, download_name=nombre_planilla_pdf(pres))


@portal_bp.route("/<token>/completar", methods=["POST"])
def completar(token):
    """Completa las cuotas que faltan con el archivo del Libro de Sueldos Digital."""
    archivo = request.files.get("archivo")
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
            if falta_esquema_manual(cur):
                raise ErrorPresentacion("Por ahora las cuotas no se pueden cargar por acá: avisen al sindicato.")
            contenido = archivo.read(MAX_BYTES + 1) if archivo else b""
            r = completar_con_archivo(cur, enlace["cuit"], periodo_anterior(), contenido,
                                      archivo.filename if archivo else "", "empresa", enlace["id"], None,
                                      request.remote_addr)
        conn.commit()
    except ErrorPresentacion as e:
        conn.rollback()
        return _pagina_empresa(token, e.lista(), 422, error_en="cuotas")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    texto = (f"Con el archivo se completaron {r['del_archivo']} cuota(s). Revisen la planilla y confírmenla: "
             "hasta entonces no cuenta.")
    if r["faltan"]:
        texto += (f" {r['faltan']} afiliado(s) no están en el archivo: carguen su cuota a mano o, si ya no trabajan "
                  "en la empresa, informen su baja.")
    flash("!" + texto)
    return redirect(url_for("portal.empresa", token=token) + "#cuota")


# ── Nómina: altas y bajas (fisca_novedades.py) ──────────────────────────────

@portal_bp.route("/<token>/alta", methods=["POST"])
def alta(token):
    """La empresa informa el alta de un CUIL, con la ficha de afiliación si la adjunta."""
    ficha = None
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
            if NOV.falta_esquema(cur):
                raise NOV.ErrorNovedad("Por ahora no se pueden informar altas por acá: avisen al sindicato.")
            ficha = NOV.guardar_ficha(request.files.get("ficha"))
            NOV.informar_alta(cur, enlace["cuit"], request.form.get("cuil"), request.form.get("apellido_nombres"),
                              request.form.get("fecha"), request.form.get("observaciones"), ficha, "empresa",
                              enlace["id"], request.remote_addr)
        conn.commit()
    except NOV.ErrorNovedad as e:
        conn.rollback()
        if ficha:
            almacenamiento.borrar(ficha["ruta"])
        return _pagina_empresa(token, [str(e)], 422, form=request.form, error_en="alta")
    except Exception:
        conn.rollback()
        if ficha:
            almacenamiento.borrar(ficha["ruta"])
        raise
    finally:
        conn.close()
    flash("Alta informada. El sindicato la revisa; mientras tanto, carguen su cuota del mes en la grilla.")
    return redirect(url_for("portal.empresa", token=token) + "#novedades")


@portal_bp.route("/<token>/comprobante", methods=["POST"])
def comprobante(token):
    """La empresa sube el comprobante de la transferencia. No registra el pago:
    eso lo hace el recibo que se emite desde el extracto."""
    archivo = None
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
            if COMP.falta_esquema(cur):
                raise COMP.ErrorComprobante("Por ahora no se pueden subir comprobantes por acá: avisen al sindicato.")
            datos = COMP.validar(request.form)
            COMP.controlar_tope(cur, enlace["cuit"])
            archivo = COMP.guardar_archivo(request.files.get("archivo"))
            COMP.informar(cur, enlace["cuit"], datos, archivo, enlace["id"], request.remote_addr)
        conn.commit()
    except COMP.ErrorComprobante as e:
        conn.rollback()
        return _pagina_empresa(token, [str(e)], 422, form=request.form, error_en="comprobante")
    except Exception:
        conn.rollback()
        if archivo:
            almacenamiento.borrar(archivo["ruta"])
        raise
    finally:
        conn.close()
    flash("Comprobante recibido. El pago va a figurar cuando el sindicato emita el recibo.")
    return redirect(url_for("portal.empresa", token=token) + "#comprobantes")


@portal_bp.route("/<token>/comprobante/<int:id_comp>/retirar", methods=["POST"])
def retirar_comprobante(token, id_comp):
    with get_connection() as conn:
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
            hecho = not COMP.falta_esquema(cur) and COMP.retirar(cur, id_comp, enlace["cuit"])
    flash("Comprobante retirado." if hecho else "!Ese comprobante ya lo vio el sindicato: no se puede retirar.")
    return redirect(url_for("portal.empresa", token=token) + "#comprobantes")


@portal_bp.route("/<token>/baja", methods=["POST"])
def baja(token):
    """La empresa informa la baja de un CUIL que el padrón tiene activo."""
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
            if NOV.falta_esquema(cur):
                raise NOV.ErrorNovedad("Por ahora no se pueden informar bajas por acá: avisen al sindicato.")
            NOV.informar_baja(cur, enlace["cuit"], request.form.get("cuil"), request.form.get("fecha"),
                              request.form.get("observaciones"), "empresa", enlace["id"], request.remote_addr)
        conn.commit()
    except NOV.ErrorNovedad as e:
        conn.rollback()
        return _pagina_empresa(token, [str(e)], 422, form=request.form, error_en="baja")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    flash("Baja informada. El sindicato la revisa: hasta que la apruebe, la cuota del mes lo sigue incluyendo.")
    return redirect(url_for("portal.empresa", token=token) + "#cuota")


@portal_bp.route("/<token>/novedad/<int:id_nov>/retirar", methods=["POST"])
def retirar_novedad(token, id_nov):
    with get_connection() as conn:
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
            ok = NOV.retirar(cur, id_nov, enlace["cuit"])
    flash("Novedad retirada." if ok else "!Esa novedad ya fue revisada por el sindicato: no se puede retirar.")
    return redirect(url_for("portal.empresa", token=token) + "#novedades")


def falta_esquema_manual(cur) -> bool:
    """Sin la columna `carga` o sin la `cuota` de fisca_lsd_manual
    (sql/fisca_lsd_manual_cuota_20261204.sql) la empresa no puede cargar cuotas."""
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_schema = DATABASE()
                      AND ((table_name = 'fisca_lsd_presentacion' AND column_name = 'carga')
                        OR (table_name = 'fisca_lsd_manual' AND column_name = 'cuota'))""")
    return (cur.fetchone() or {}).get("n", 0) < 2


@portal_bp.route("/<token>/instructivo.pdf")
def instructivo(token):
    """El instructivo en PDF, con los datos de pago y de contacto de hoy y el
    nombre y el CUIT de la empresa. Se abre en el navegador (no se descarga)."""
    import instructivo_empresa
    with get_connection() as conn:
        with conn.cursor() as cur:
            enlace = _enlace_o_404(cur, token)
    buf, nombre = instructivo_empresa.pdf({"razon_social": enlace.get("razon_social"), "cuit": enlace["cuit"]})
    return _pdf_en_linea(buf, nombre)


def _pdf_en_linea(buf: io.BytesIO, nombre: str):
    buf.seek(0)
    respuesta = send_file(buf, mimetype="application/pdf", as_attachment=False, download_name=nombre)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


# ─────────────────────────────────────────────────────────────────────────────
# Adentro: Presentaciones LSD y el enlace en Empleadores
# ─────────────────────────────────────────────────────────────────────────────

def _guardia():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede(url_for("fisca_lsd.lista")):
        flash("!No tenés permiso para las presentaciones del Libro de Sueldos Digital.")
        return redirect(url_for("menu"))
    return None


def _id_usuario():
    return (usuario_actual() or {}).get("id")


@fisca_lsd_bp.route("/lsd")
def lista(errores: list[str] | None = None, estado_http: int = 200):
    salida = _guardia()
    if salida:
        return salida
    periodo = FL.periodo_valido(request.args.get("periodo"))
    estado = request.args.get("estado") if request.args.get("estado") in ESTADOS else None
    # Novedades de las empresas (altas y bajas): por defecto las pendientes.
    nov_estado = request.args.get("nov", "pendiente")
    nov_estado = nov_estado if nov_estado in NOV.ESTADOS or nov_estado == "todas" else "pendiente"
    novedades, sin_novedades = [], True
    # Comprobantes de transferencia: por defecto los que nadie vio.
    comp_estado = request.args.get("comp", "pendiente")
    comp_estado = comp_estado if comp_estado in COMP.ESTADOS or comp_estado == "todos" else "pendiente"
    comprobantes, sin_comprobantes = [], True
    with get_connection() as conn:
        with conn.cursor() as cur:
            if falta_esquema(cur):
                flash(f"!Falta correr {SQL_ESQUEMA}: hasta entonces no se pueden recibir presentaciones.")
                filas = []
            else:
                filas = presentaciones(cur, periodo=periodo, estado=estado)
                sin_novedades = NOV.falta_esquema(cur)
                if not sin_novedades:
                    novedades = NOV.novedades(cur, estado=None if nov_estado == "todas" else nov_estado)
                sin_comprobantes = COMP.falta_esquema(cur)
                if not sin_comprobantes:
                    comprobantes = COMP.comprobantes(cur, estado=None if comp_estado == "todos" else comp_estado)
    return render_template("fisca/lsd.html", filas=filas, periodo=periodo, estado=estado, estados=ESTADOS,
                           origenes=ORIGENES, max_mb=MAX_BYTES // (1024 * 1024), errores=errores,
                           novedades=novedades, sin_novedades=sin_novedades, nov_estado=nov_estado,
                           estados_nov=NOV.ESTADOS, tipos_nov=NOV.TIPOS, sql_novedades=NOV.SQL_ESQUEMA,
                           comprobantes=comprobantes, sin_comprobantes=sin_comprobantes, comp_estado=comp_estado,
                           estados_comp=COMP.ESTADOS, sql_comprobantes=COMP.SQL_ESQUEMA,
                           puede_empleador=puede(url_for("empleadores.abm_empleadores"))), estado_http


@fisca_lsd_bp.route("/lsd/instructivo.pdf")
def instructivo_interno():
    """El mismo instructivo que ve la empresa, para mirarlo o adjuntarlo a mano.
    Con ?id_empresa= sale a nombre de ese empleador."""
    salida = _guardia()
    if salida:
        return salida
    import instructivo_empresa
    empresa = None
    if (request.args.get("id_empresa") or "").isdigit():
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT razon_social, CUIT FROM p_empresas WHERE id = %s", (int(request.args["id_empresa"]),))
                f = cur.fetchone()
        if f:
            empresa = {"razon_social": f["razon_social"], "cuit": FL._digitos(f["CUIT"])}
    buf, nombre = instructivo_empresa.pdf(empresa)
    return _pdf_en_linea(buf, nombre)


@fisca_lsd_bp.route("/lsd/subir", methods=["POST"])
def subir_interno():
    salida = _guardia()
    if salida:
        return salida
    archivo = request.files.get("archivo")
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            contenido = archivo.read(MAX_BYTES + 1) if archivo else b""
            id_pres = guardar_borrador(cur, contenido, archivo.filename if archivo else "", "interno", None,
                                       None, _id_usuario(), request.remote_addr)
        conn.commit()
    except ErrorPresentacion as e:
        conn.rollback()
        return lista(e.lista(), 422)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return redirect(url_for("fisca_lsd.ficha", id_pres=id_pres))


@fisca_lsd_bp.route("/lsd/<int:id_pres>")
def ficha(id_pres):
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            pres = leer_presentacion(cur, id_pres)
            if not pres:
                flash("!No existe esa presentación.")
                return redirect(url_for("fisca_lsd.lista"))
            plan = planilla_de(cur, pres)
    control = control_ddjj(plan)
    return render_template("fisca/lsd_ficha.html", pres=pres, plan=plan, control=control, estados=ESTADOS,
                           origenes=ORIGENES,
                           fuentes=FL.FUENTES, fuente_tipo=FL.FUENTE_TIPO,
                           puede_empleador=puede(url_for("empleadores.abm_empleadores")),
                           puede_liquidacion=puede(url_for("fisca_liq.liquidacion")))


@fisca_lsd_bp.route("/lsd/<int:id_pres>/confirmar", methods=["POST"])
def confirmar_interno(id_pres):
    salida = _guardia()
    if salida:
        return salida
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            r = presentar(cur, id_pres, _id_usuario())
        conn.commit()
        flash(f"Presentada: la cuota sindical {r['periodo'][:4]}-{r['periodo'][4:]} quedó liquidada con el archivo, "
              f"{r['afiliados']} afiliado(s), $ {_pesos(r['importe'])}."
              + (f" Reemplaza a {r['reemplazadas']} presentación(es) anterior(es)." if r["reemplazadas"] else ""))
    except ErrorPresentacion as e:
        conn.rollback()
        flash("!" + str(e))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return redirect(url_for("fisca_lsd.ficha", id_pres=id_pres))


@fisca_lsd_bp.route("/lsd/<int:id_pres>/descartar", methods=["POST"])
def descartar_interno(id_pres):
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            flash("Se descartó el archivo." if descartar(cur, id_pres) else "!Solo se descarta lo que no se presentó.")
    return redirect(url_for("fisca_lsd.lista"))


@fisca_lsd_bp.route("/lsd/<int:id_pres>/anular", methods=["POST"])
def anular_interno(id_pres):
    salida = _guardia()
    if salida:
        return salida
    motivo = (request.form.get("motivo") or "").strip()
    if not motivo:
        flash("!Para anular una presentación hay que decir por qué.")
        return redirect(url_for("fisca_lsd.ficha", id_pres=id_pres))
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            r = anular(cur, id_pres, _id_usuario(), motivo)
        conn.commit()
        d = r["ddjj"]
        flash("Presentación anulada." + (" La liquidación del período volvió a la DDJJ de OSEDA." if d and
                                         (d["reliquidadas"] or d["iguales"] or d["nuevas"]) else
                                         " En la DDJJ de OSEDA no hay base: la liquidación quedó anulada." if d else ""))
    except ErrorPresentacion as e:
        conn.rollback()
        flash("!" + str(e))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return redirect(url_for("fisca_lsd.ficha", id_pres=id_pres))


@fisca_lsd_bp.route("/lsd/<int:id_pres>/planilla.xlsx")
def planilla_interno(id_pres):
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            pres = leer_presentacion(cur, id_pres)
            if not pres:
                abort(404)
            plan = planilla_de(cur, pres)
    return send_file(io.BytesIO(planilla_xlsx(pres, plan, _institucion())), as_attachment=True,
                     download_name=_nombre_planilla(pres),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@fisca_lsd_bp.route("/lsd/<int:id_pres>/planilla.pdf")
def planilla_pdf_interno(id_pres):
    """La planilla del enlace confirmada, en PDF: la misma que descarga la empresa."""
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            pres = leer_presentacion(cur, id_pres)
            if not pres or pres.get("carga") != "manual" or not pres["id_liquidacion"]:
                flash("!Esa presentación no tiene planilla en PDF.")
                return redirect(url_for("fisca_lsd.lista"))
            buf = planilla_pdf(cur, pres)
    return _pdf_en_linea(buf, nombre_planilla_pdf(pres))


@fisca_lsd_bp.route("/lsd/<int:id_pres>/archivo")
def archivo_interno(id_pres):
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            pres = leer_presentacion(cur, id_pres)
    if not pres or not pres["archivo"]:
        abort(404)
    return send_file(io.BytesIO(pres["archivo"]), as_attachment=True,
                     download_name=pres["archivo_nombre"].split(" · ", 1)[-1], mimetype="text/plain")


# ── Novedades de las empresas: aprobar o rechazar (fisca_novedades.py) ──────

def _volver_novedades():
    v = request.form.get("volver") or ""
    return v if v.startswith("/") and not v.startswith("//") else url_for("fisca_lsd.lista") + "#novedades"


@fisca_lsd_bp.route("/lsd/novedad/<int:id_nov>/aprobar", methods=["POST"])
def aprobar_novedad(id_nov):
    salida = _guardia()
    if salida:
        return salida
    conn = get_connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            hecho = NOV.aprobar(cur, id_nov, _id_usuario())
        conn.commit()
        flash("Novedad aprobada: " + hecho + ".")
        import afiliados as AF
        AF._aplicar_en_oseda()      # un alta de titular deja su fila en la bandeja
    except NOV.ErrorNovedad as e:
        conn.rollback()
        flash("!" + str(e))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return redirect(_volver_novedades())


def _aviso_ceros(cur, id_nov: int) -> str | None:
    """El cartel al rechazar una baja que respaldaba una cuota confirmada en cero
    (NOV.ceros_sin_respaldo). Si no se puede averiguar, el rechazo sigue igual."""
    try:
        periodos = NOV.ceros_sin_respaldo(cur, id_nov)
        if not periodos:
            return None
        nov = NOV.una(cur, id_nov)
        cur.execute("""SELECT (SELECT MIN(razon_social) FROM p_empresas WHERE CUIT = %s) AS empresa,
                              (SELECT MIN(apellido_nombres) FROM p_afiliados WHERE cuil = %s) AS nombre""",
                    (int(nov["cuit"]), nov["cuil"]))
        n = cur.fetchone()
    except Exception:            # noqa: BLE001 — es solo un aviso
        import logging
        logging.getLogger(__name__).exception("Novedad %s: no se pudo ver si quedó una cuota en cero", id_nov)
        return None
    meses = ", ".join(f"{p[:4]}-{p[4:]}" for p in periodos)
    return (f"{n['nombre'] or nov['apellido_nombres'] or 'El afiliado'} (CUIL {nov['cuil']}) quedó con la cuota "
            f"confirmada en cero en {meses}, en la planilla de {n['empresa'] or 'la empresa'} (CUIT {nov['cuit']}), por "
            "la baja que rechazaste. Rechazarla no cambia ese importe. Para corregirlo: la empresa carga la cuota en su "
            "enlace y vuelve a confirmar (solo el mes que muestra su enlace, el anterior al actual), o anulá la "
            "presentación en Presentaciones LSD y la cuota se vuelve a calcular.")


@fisca_lsd_bp.route("/lsd/novedad/<int:id_nov>/rechazar", methods=["POST"])
def rechazar_novedad(id_nov):
    salida = _guardia()
    if salida:
        return salida
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                NOV.rechazar(cur, id_nov, request.form.get("motivo"), _id_usuario())
                aviso = _aviso_ceros(cur, id_nov)
        flash("Novedad rechazada. La empresa ve el motivo en su enlace.")
        if aviso:
            flash("!" + aviso)
    except NOV.ErrorNovedad as e:
        flash("!" + str(e))
    return redirect(_volver_novedades())


@fisca_lsd_bp.route("/lsd/novedad/<int:id_nov>/ficha")
def ficha_novedad(id_nov):
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            nov = NOV.una(cur, id_nov)
    ruta = NOV.ruta_ficha(nov)
    if not ruta:
        abort(404)
    return send_file(ruta, download_name=nov["ficha_nombre"] or ruta.name,
                     mimetype=NOV.DOC.MIME.get(ruta.suffix.lower(), "application/octet-stream"))


# ── Comprobantes de transferencia de las empresas (fisca_comprobantes.py) ───

@fisca_lsd_bp.route("/lsd/comprobante/<int:id_comp>/archivo")
def archivo_comprobante(id_comp):
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            comp = None if COMP.falta_esquema(cur) else COMP.uno(cur, id_comp)
    ruta = COMP.ruta_archivo(comp)
    if not ruta:
        abort(404)
    return send_file(ruta, download_name=comp["archivo_nombre"] or ruta.name,
                     mimetype=COMP.DOC.MIME.get(ruta.suffix.lower(), "application/octet-stream"))


@fisca_lsd_bp.route("/lsd/comprobante/<int:id_comp>/visto", methods=["POST"])
def visto_comprobante(id_comp):
    salida = _guardia()
    if salida:
        return salida
    with get_connection() as conn:
        with conn.cursor() as cur:
            hecho = not COMP.falta_esquema(cur) and COMP.marcar_visto(cur, id_comp, _id_usuario())
    flash("Comprobante marcado como visto." if hecho else "!Ese comprobante ya estaba visto o la empresa lo retiró.")
    comp = request.form.get("comp")
    comp = comp if comp in COMP.ESTADOS or comp == "todos" else "pendiente"
    return redirect(url_for("fisca_lsd.lista", comp=comp) + "#comprobantes")


@fisca_lsd_bp.route("/lsd/enlace/<int:id_empresa>", methods=["POST"])
def enlace(id_empresa):
    """Genera (o vuelve a generar) o revoca el enlace de una empresa. El enlace
    nuevo se muestra una sola vez, en la solapa Cuota sindical del empleador o,
    con `volver_liq`, en la ficha de esa liquidación."""
    salida = _guardia()
    if salida:
        return salida
    accion = request.form.get("accion")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, CUIT, razon_social, email FROM p_empresas WHERE id = %s", (id_empresa,))
            emp = cur.fetchone()
            if not emp or len(FL._digitos(emp["CUIT"])) != 11:
                flash("!El empleador no existe o no tiene un CUIT de 11 dígitos.")
                return redirect(url_for("empleadores.abm_empleadores"))
            if accion == "revocar":
                n = revocar_enlaces(cur, FL._digitos(emp["CUIT"]), _id_usuario())
                flash("Enlace revocado: la empresa ya no puede entrar con él." if n else "!No tenía enlace vigente.")
            else:
                token = nuevo_enlace(cur, emp, _id_usuario())
                session["sind_enlace_nuevo"] = {"id_empresa": emp["id"], "url": url_enlace(token)}
                flash("Enlace generado. Copialo o mandalo por mail." + (
                    "" if _guarda_token(cur) else " Copialo ahora: después no se vuelve a mostrar."))
    volver_liq = request.form.get("volver_liq", type=int)
    if volver_liq:          # desde la ficha de una liquidación (pedido del 21/12/2026)
        return redirect(url_for("fisca_liq.liquidacion_ficha", id_liq=volver_liq))
    return redirect(url_for("empleadores.abm_empleadores", edit=id_empresa, solapa="cuota"))
