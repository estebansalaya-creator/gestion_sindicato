"""
fisca_envio.py — El enlace de cuota sindical a todas las empresas, por correo.

Pedido del 27/12/2026: desde el período 202612 la planilla de cuota sindical se
completa por el enlace de cada empresa (fisca_lsd.py) y la planilla de Excel
deja de usarse. Hay que avisarles y mandarles el enlace. «Prefiero un correo por
empresa, después se complica seguir el hilo de las respuestas»: sale uno por
empresa, con su razón social y su CUIT en el asunto y su propio enlace.

  · A quién: los empleadores con afiliados activos en el período (la regla de
    fisca_liquidacion), a los correos de su ficha y de sus contactos. La pantalla
    muestra la lista y se puede destildar a cualquiera.
  · Desde qué cuenta: REMITENTE, que tiene que estar cargado en Administración ›
    Correo Saliente › Remitentes con su cuenta y su contraseña de aplicación. Si
    falta, NO sale por la cuenta general: sería otro remitente.
  · El enlace: el vigente si se puede volver a leer; si no, uno nuevo (el
    anterior deja de andar). Se genera recién al mandarle a esa empresa.
  · El envío va en segundo plano, de a una (como ben_campanias.py). Cada renglón
    se reserva antes de mandarlo, así dos procesos no le mandan dos veces a la
    misma. Lo que ya salió no se repite; lo que falló se puede volver a mandar.
  · En el registro de envíos (mail_envios) el enlace NO queda: es la llave de la
    empresa.

Pantalla: /fiscalizacion/lsd/envio (botón en Presentaciones LSD), con el permiso
de esa opción.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr

from flask import abort, flash, jsonify, redirect, render_template, request, url_for

import fisca_liquidacion as FL
import fisca_lsd as LSD
import mailer
from ben_campanias import html_del_cuerpo, url_publica
from db import get_connection

log = logging.getLogger(__name__)

SQL_ESQUEMA = "sql/fisca_envio_enlaces_20261227.sql"
#: El primer período que se presenta por el enlace.
PERIODO = "202612"
REMITENTE = "cuotasindical@aeda.com.ar"
CODIGO = "enlace_cuota"        # mail_envios.codigo
PAUSA_SEGUNDOS = 1.0
ERRORES_SEGUIDOS_MAX = 5
DATOS = ("{razon_social}", "{cuit}", "{enlace}", "{instructivo}")
#: Sin estos el correo no sirve: no se guarda un texto que no los tenga.
OBLIGATORIOS = ("{enlace}",)

ASUNTO = "AEDA - Cuota sindical por link desde 12/2026 - {razon_social} - CUIT {cuit}"
CUERPO = """Estimados {razon_social}:

Les informamos que a partir del período diciembre 2026 (202612) inclusive, con vencimiento en enero de 2027, la planilla de cuota sindical de AEDA se completa en línea, desde un link propio de la empresa.

Desde ese período deja de funcionar el sistema anterior: ya no se deberá enviar la planilla en Excel.

EL LINK DE LA EMPRESA

{enlace}

Instructivo de uso (PDF):
{instructivo}

El mismo link sirve para todos los meses, por lo que les pedimos que lo conserven. La planilla de diciembre 2026 estará disponible a partir del 1 de enero de 2027. Hasta esa fecha, el link muestra el período noviembre, que no deben completar por este medio.

Si la planilla la prepara otra persona o un estudio contable, respondan este correo indicando a qué dirección debemos enviarlo.

CÓMO SE COMPLETA

1. Presenten el F.931 como todos los meses. Con esa declaración jurada, el sistema calcula la cuota de los afiliados incluidos en la DDJJ que recibe OSEDA. El cálculo aparece en el link unos días después de la presentación.
2. Ingresen al link y revisen la planilla del mes. Si la DDJJ todavía no figura, pueden cargar ustedes la cuota de cada afiliado, sin esperar.
3. Completen la cuota de los afiliados que no figuren en esa DDJJ, por ejemplo, los que tienen otra obra social. Pueden cargarla a mano o subir el archivo del Libro de Sueldos Digital. Cada afiliado debe tener su cuota: un casillero puede quedar vacío o en 0 solo si informaron la baja de ese afiliado.
4. Si hubo altas o bajas de afiliados, infórmenlas desde la misma página, antes de confirmar.
5. Presionen «Confirmar la planilla». Con ese paso queda hecha la presentación del mes y pueden descargar el comprobante en PDF.

VENCIMIENTO Y PAGO

La cuota sindical vence el mismo día que el F.931 de la empresa. La fecha y los datos de la cuenta para el pago figuran en el link.

CONFIDENCIALIDAD

El link es personal de la empresa y da acceso a datos de los trabajadores. Les pedimos que lo compartan únicamente con quienes se ocupan de la liquidación de sueldos.

CONSULTAS

Por cualquier duda, escriban a sistemas@aeda.com.ar.

Saludos cordiales,

Esteban Gabriel Salaya
Dto. de Sistemas
Asociación Empleados de Despachantes de Aduana (AEDA)"""

ESTADOS = {"borrador": ("Sin enviar", "neutro"), "enviando": ("Enviando", "proceso"),
           "pausada": ("Pausado", "warn"), "enviada": ("Terminado", "ok")}
ESTADOS_EMPRESA = {"pendiente": ("Pendiente", "proceso"), "enviando": ("Sin confirmar", "warn"),
                   "ok": ("Enviado", "ok"), "parcial": ("Enviado en parte", "warn"), "error": ("Error", "danger")}

_LOCK = threading.Lock()
_CORRIENDO: set[int] = set()


# =============================================================================
# El mensaje (sin base: lo prueba tests/test_fisca_envio.py)
# =============================================================================

def cuit_con_guiones(cuit) -> str:
    c = FL._digitos(cuit)
    return f"{c[:2]}-{c[2:10]}-{c[10]}" if len(c) == 11 else c


def completar(texto: str, datos: dict) -> str:
    """Reemplaza los DATOS de una pasada: lo que trae una razón social no se vuelve a leer."""
    return re.sub(r"\{(\w+)\}", lambda m: str(datos[m[1]]) if m[1] in datos else m[0], texto or "")


def datos_de(empresa: dict, enlace: str) -> dict:
    return {"razon_social": " ".join((empresa.get("razon_social") or "").split()),
            "cuit": cuit_con_guiones(empresa.get("CUIT")),
            "enlace": enlace, "instructivo": LSD.url_instructivo(enlace)}


def revisar_texto(asunto: str, cuerpo: str) -> list[str]:
    errores = []
    if not (asunto or "").strip() or not (cuerpo or "").strip():
        errores.append("El asunto y el texto no pueden quedar vacíos.")
    if len(asunto or "") > 250:
        errores.append("El asunto no puede pasar los 250 caracteres.")
    errores += [f"Al texto le falta {d}: sin eso la empresa no recibe su enlace." for d in OBLIGATORIOS
                if d not in (cuerpo or "")]
    if "{enlace}" in (asunto or ""):
        errores.append("El enlace no va en el asunto.")
    return errores


def armar_mensaje(asunto: str, cuerpo: str, datos: dict, emails: list[str], de: dict) -> EmailMessage:
    texto = completar(cuerpo, datos)
    msg = EmailMessage()
    msg["From"] = formataddr((de.get("nombre") or "", de["email"]))
    msg["To"] = ", ".join(emails)
    msg["Subject"] = " ".join(completar(asunto, datos).split())
    if de.get("responder_a"):
        msg["Reply-To"] = de["responder_a"]
    msg.set_content(texto)
    msg.add_alternative('<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;color:#1f2937;'
                        f'max-width:680px">{html_del_cuerpo(texto)}</div>', subtype="html")
    return msg


def resultado(r: dict, emails: list[str]) -> str:
    """«parcial»: el servidor rechazó algunas direcciones y a las otras les llegó
    (mailer.entregar lo devuelve como error, con las rechazadas en el texto)."""
    if r["estado"] == "ok":
        return "ok"
    malas = [e for e in emails if f"{e}:" in (r.get("error") or "")]
    return "parcial" if malas and len(malas) < len(emails) else "error"


# =============================================================================
# Datos
# =============================================================================

def falta_esquema(cur) -> bool:
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.tables
                    WHERE table_schema = DATABASE() AND table_name = 'fisca_envio_empresa'""")
    return not cur.fetchone()["n"]


def leer_envio(cur, crear: bool = False) -> dict:
    """El envío del período. Si no hay, el texto propuesto (con `crear`, lo graba)."""
    cur.execute("SELECT * FROM fisca_envio WHERE periodo = %s", (PERIODO,))
    e = cur.fetchone()
    if not e and crear:
        cur.execute("INSERT IGNORE INTO fisca_envio (periodo, asunto, cuerpo, id_usuario) VALUES (%s, %s, %s, %s)",
                    (PERIODO, ASUNTO, CUERPO, LSD._id_usuario()))
        cur.execute("SELECT * FROM fisca_envio WHERE periodo = %s", (PERIODO,))
        e = cur.fetchone()
    return e or {"id": None, "periodo": PERIODO, "asunto": ASUNTO, "cuerpo": CUERPO, "estado": "borrador",
                 "nota": None, "desde": None, "hasta": None}


def empresas(cur, id_envio: int | None = None) -> list[dict]:
    """Los empleadores con afiliados activos en el período, con sus correos, su
    enlace y cómo salió su correo (si ya se mandó)."""
    desde, hasta = FL.limites(PERIODO)
    activos = FL.activos_por_empleador(PERIODO, FL.leer_padron(cur, desde, hasta))
    cur.execute("SELECT id, CUIT, razon_social, email FROM p_empresas")
    por_cuit = {FL._digitos(e["CUIT"]): e for e in cur.fetchall()}
    cur.execute("SELECT cuit, MAX(ultimo_uso) AS ultimo_uso FROM fisca_enlace_empresa WHERE revocado IS NULL GROUP BY cuit")
    enlaces = {f["cuit"]: f for f in cur.fetchall()}
    cur.execute("SELECT * FROM fisca_envio_empresa WHERE id_envio = %s", (id_envio or 0,))
    envios = {f["id_empresa"]: f for f in cur.fetchall()}
    salida = []
    for cuit, afiliados in activos.items():
        e = por_cuit.get(cuit)
        if not e:
            salida.append({"id": None, "CUIT": cuit, "razon_social": "(no está en Empleadores)", "emails": [],
                           "afiliados": len(afiliados), "enlace": None, "envio": None})
            continue
        # emails_empresa consulta los contactos de una: son pocos cientos y es la misma regla de la ficha.
        emails = [m for m in LSD.emails_empresa(cur, e) if mailer.RE_EMAIL.match(m)]
        salida.append(dict(e, CUIT=cuit, emails=emails, afiliados=len(afiliados), enlace=enlaces.get(cuit),
                           envio=envios.get(e["id"])))
    return sorted(salida, key=lambda x: x["razon_social"] or "")


def se_puede_mandar(e: dict) -> bool:
    """Tiene correo y todavía no le llegó (lo «sin confirmar» se tilda a mano)."""
    return bool(e["id"] and e["emails"]) and (e["envio"] or {}).get("estado") not in ("ok", "parcial")


def remitente(cur) -> tuple[dict | None, str | None]:
    """La cuenta REMITENTE, o el motivo por el que no se puede usar."""
    cur.execute("SELECT * FROM mail_remitentes WHERE email = %s AND activo = 1 ORDER BY id DESC LIMIT 1", (REMITENTE,))
    r = cur.fetchone()
    if not r:
        return None, (f"Falta cargar {REMITENTE} en Administración del Sistema › Correo Saliente › Remitentes, con esa "
                      "misma dirección como cuenta propia y su contraseña de aplicación.")
    if not (r.get("smtp_usuario") and r.get("smtp_password_cif")):
        return None, (f"El remitente {REMITENTE} no tiene cuenta propia: cargale el usuario y la contraseña de "
                      "aplicación en Correo Saliente › Remitentes.")
    return dict(r), None


def impedimento(conn, cur) -> str | None:
    cfg = mailer.config(conn)
    if not cfg.get("activo") or not cfg.get("host"):
        return "El correo saliente está apagado o sin configurar (Administración del Sistema › Correo Saliente)."
    if not LSD._guarda_token(cur):
        return ("El enlace no se puede guardar cifrado (falta SIND_FERNET_KEY o "
                "sql/fisca_enlace_token_cifrado_20261221.sql): después no se podría volver a ver.")
    return remitente(cur)[1]


def token_para(cur, empresa: dict, id_usuario: int | None) -> str:
    """El enlace vigente si se puede volver a leer; si no, uno nuevo."""
    vigente = LSD.enlace_vigente(cur, FL._digitos(empresa["CUIT"]))
    if vigente and vigente.get("token_cifrado"):
        import secretos
        try:
            token = secretos.descifrar_secret(vigente["token_cifrado"])
            if LSD._hash(token) == vigente["token_hash"]:
                return token
        except Exception:                                    # noqa: BLE001 — cifrado con otra clave
            log.warning("El enlace %s no se puede descifrar: se genera otro", vigente["id"])
    return LSD.nuevo_enlace(cur, empresa, id_usuario)


# =============================================================================
# El envío, en segundo plano
# =============================================================================

def corriendo(id_envio: int | None) -> bool:
    with _LOCK:
        return id_envio in _CORRIENDO


def empezar(id_envio: int, base_url: str, uid) -> bool:
    with _LOCK:
        if id_envio in _CORRIENDO:
            return False
        _CORRIENDO.add(id_envio)
    threading.Thread(target=_tanda, args=(id_envio, base_url, uid), daemon=True, name=f"envio-{id_envio}").start()
    return True


def _pausar(cur, id_envio: int, nota: str) -> None:
    cur.execute("UPDATE fisca_envio SET estado = 'pausada', nota = %s WHERE id = %s AND estado = 'enviando'",
                (nota[:500], id_envio))


def _tanda(id_envio: int, base_url: str, uid, pausa: float = PAUSA_SEGUNDOS) -> None:
    seguidos = 0
    try:
        with get_connection() as conn, conn.cursor() as cur:
            while True:
                cur.execute("SELECT * FROM fisca_envio WHERE id = %s", (id_envio,))
                envio = cur.fetchone()
                if not envio or envio["estado"] != "enviando":
                    return                                   # lo pausaron
                cur.execute("""SELECT v.*, e.CUIT, e.razon_social FROM fisca_envio_empresa v
                                 JOIN p_empresas e ON e.id = v.id_empresa
                                WHERE v.id_envio = %s AND v.estado = 'pendiente' ORDER BY v.id LIMIT 1""", (id_envio,))
                v = cur.fetchone()
                if not v:
                    cur.execute("""UPDATE fisca_envio SET estado = 'enviada', hasta = NOW(), nota = NULL
                                    WHERE id = %s AND estado = 'enviando'""", (id_envio,))
                    return
                # Se reserva: si otro proceso ya la tomó, se sigue con la próxima.
                cur.execute("""UPDATE fisca_envio_empresa SET estado = 'enviando', error = NULL, enviado_at = NOW()
                                WHERE id = %s AND estado = 'pendiente'""", (v["id"],))
                if cur.rowcount != 1:
                    continue
                emails = v["para"].split(", ")
                try:
                    de, problema = remitente(cur)
                    if problema:
                        raise mailer.MailError(problema)
                    token = token_para(cur, {"id": v["id_empresa"], "CUIT": v["CUIT"]}, uid)
                    enlace = f"{base_url}/empresas/{token}"
                    msg = armar_mensaje(envio["asunto"], envio["cuerpo"], datos_de(v, enlace), emails, de)
                    registro = completar(envio["cuerpo"], datos_de(v, f"[enlace de la empresa, termina en …{token[-4:]}]"))
                    r = mailer.entregar(conn, msg, codigo=CODIGO, entidad_tipo="empresa", entidad_id=v["id_empresa"],
                                        origen_tipo="enlace_cuota", origen_id=id_envio, id_usuario=uid,
                                        cuerpo_log=registro, de=de)
                except mailer.MailError as e:
                    # De la cuenta o del servidor, no de la empresa: queda pendiente.
                    cur.execute("UPDATE fisca_envio_empresa SET estado = 'pendiente', enviado_at = NULL WHERE id = %s", (v["id"],))
                    _pausar(cur, id_envio, str(e))
                    return
                estado = resultado(r, emails)
                cur.execute("UPDATE fisca_envio_empresa SET estado = %s, error = %s, enviado_at = NOW() WHERE id = %s",
                            (estado, (r["error"] or "")[:600] or None, v["id"]))
                seguidos = seguidos + 1 if estado == "error" else 0
                if seguidos >= ERRORES_SEGUIDOS_MAX:
                    _pausar(cur, id_envio, f"{seguidos} errores seguidos; el último: {r['error']}")
                    return
                if pausa:
                    time.sleep(pausa)
    except Exception as e:                                   # noqa: BLE001
        log.exception("Envío de enlaces %s", id_envio)
        try:
            with get_connection() as conn, conn.cursor() as cur:
                _pausar(cur, id_envio, f"Se cortó: {e}")
        except Exception:                                    # noqa: BLE001
            log.exception("No se pudo pausar el envío %s", id_envio)
    finally:
        with _LOCK:
            _CORRIENDO.discard(id_envio)


# =============================================================================
# Pantalla
# =============================================================================

def _volver():
    return redirect(url_for("fisca_lsd.envio"))


@LSD.fisca_lsd_bp.route("/lsd/envio")
def envio():
    salida = LSD._guardia()
    if salida:
        return salida
    with get_connection() as conn, conn.cursor() as cur:
        if falta_esquema(cur):
            flash(f"!Falta correr {SQL_ESQUEMA}.")
            return redirect(url_for("fisca_lsd.lista"))
        e = leer_envio(cur)
        lista = empresas(cur, e["id"])
        problema = impedimento(conn, cur)
    ejemplo = next((x for x in lista if x["emails"]), None) or {"razon_social": "EMPRESA DE EJEMPLO S.A.", "CUIT": "30000000007"}
    datos = datos_de(ejemplo, url_publica() + "/empresas/(enlace-de-la-empresa)")
    cuenta = {k: sum((x["envio"] or {}).get("estado") == k for x in lista) for k in ESTADOS_EMPRESA}
    return render_template("fisca/envio.html", envio=e, lista=lista, problema=problema, periodo=PERIODO,
                           remitente=REMITENTE, estados=ESTADOS, estados_empresa=ESTADOS_EMPRESA, cuenta=cuenta,
                           sin_correo=sum(not x["emails"] for x in lista), corriendo=corriendo(e["id"]),
                           a_mandar=sum(se_puede_mandar(x) and (x["envio"] or {}).get("estado") != "enviando" for x in lista),
                           se_puede_mandar=se_puede_mandar, asunto=completar(e["asunto"], datos), datos_txt=DATOS,
                           vista=html_del_cuerpo(completar(e["cuerpo"], datos)), cuit=cuit_con_guiones)


@LSD.fisca_lsd_bp.route("/lsd/envio/<accion>", methods=["POST"])
def envio_accion(accion):
    salida = LSD._guardia()
    if salida:
        return salida
    if accion not in ("texto", "probar", "enviar", "pausar", "reanudar"):
        abort(404)
    uid = LSD._id_usuario()
    with get_connection() as conn, conn.cursor() as cur:
        if falta_esquema(cur):
            return _volver()
        e = leer_envio(cur, crear=True)

        if accion == "texto":
            asunto = (request.form.get("asunto") or "").strip()
            cuerpo = (request.form.get("cuerpo") or "").replace("\r\n", "\n").strip()
            errores = revisar_texto(asunto, cuerpo)
            if e["estado"] == "enviando":
                errores.append("Se está enviando: pausalo antes de cambiar el texto.")
            for x in errores:
                flash("!" + x)
            if not errores:
                cur.execute("UPDATE fisca_envio SET asunto = %s, cuerpo = %s WHERE id = %s", (asunto, cuerpo, e["id"]))
                flash("Texto guardado.")
            return _volver()

        if accion == "pausar":
            _pausar(cur, e["id"], "Lo pausó un usuario.")
            flash("Envío pausado: termina el correo que está saliendo y se detiene.")
            return _volver()

        problema = impedimento(conn, cur)
        if problema:
            flash("!" + problema)
            return _volver()

        if accion == "probar":
            destino = (request.form.get("destino") or "").strip()
            if not mailer.RE_EMAIL.match(destino):
                flash("!Esa dirección no es válida.")
                return _volver()
            de, _ = remitente(cur)
            # Con un enlace que no abre nada: la prueba no genera ni cambia el de ninguna empresa.
            datos = datos_de({"razon_social": "EMPRESA DE EJEMPLO S.A.", "CUIT": "30000000007"},
                             url_publica() + "/empresas/este-enlace-es-de-prueba")
            try:
                r = mailer.entregar(conn, armar_mensaje("[PRUEBA] " + e["asunto"], e["cuerpo"], datos, [destino], de),
                                    codigo=CODIGO, origen_tipo="enlace_cuota_prueba", id_usuario=uid,
                                    cuerpo_log=completar(e["cuerpo"], datos), de=de)
                flash(f"Prueba enviada a {destino}." if r["estado"] == "ok" else f"!La prueba no salió: {r['error']}")
            except mailer.MailError as x:
                flash("!" + str(x))
            return _volver()

        if accion == "enviar":
            if e["estado"] in ("enviando", "pausada"):
                flash("!Ya hay un envío en curso: seguilo o reanudalo.")
                return _volver()
            elegidas = {int(x) for x in request.form.getlist("empresa") if x.isdigit()}
            mandar = [x for x in empresas(cur, e["id"]) if x["id"] in elegidas and se_puede_mandar(x)]
            if not mandar:
                flash("!No hay ninguna empresa tildada para mandarle.")
                return _volver()
            # Un solo pedido la pasa a «enviando»: un doble clic no arma dos envíos.
            cur.execute("""UPDATE fisca_envio SET estado = 'enviando', nota = NULL, hasta = NULL, id_usuario = %s,
                                  desde = COALESCE(desde, NOW())
                            WHERE id = %s AND estado IN ('borrador', 'enviada')""", (uid, e["id"]))
            if cur.rowcount != 1:
                flash("!El envío ya empezó.")
                return _volver()
            cur.executemany("""INSERT INTO fisca_envio_empresa (id_envio, id_empresa, para) VALUES (%s, %s, %s)
                               ON DUPLICATE KEY UPDATE para = VALUES(para), error = NULL, enviado_at = NULL,
                                                       estado = 'pendiente'""",
                            [(e["id"], x["id"], ", ".join(x["emails"])) for x in mandar])
            empezar(e["id"], url_publica(), uid)
            flash(f"Envío empezado: {len(mandar)} empresas, de a una. La pantalla se puede cerrar.")
            return _volver()

        # reanudar: pausado, o «enviando» pero se reinició el servidor.
        if e["estado"] not in ("pausada", "enviando"):
            flash("!No hay nada para reanudar.")
            return _volver()
        cur.execute("UPDATE fisca_envio SET estado = 'enviando', nota = NULL WHERE id = %s", (e["id"],))
        flash("Envío reanudado desde donde quedó." if empezar(e["id"], url_publica(), uid) else "Ya se está enviando.")
    return _volver()


@LSD.fisca_lsd_bp.route("/lsd/envio/avance.json")
def envio_json():
    if LSD._guardia():
        return jsonify({"error": "sin permiso"}), 403
    with get_connection() as conn, conn.cursor() as cur:
        e = leer_envio(cur)
        cur.execute("SELECT estado, COUNT(*) AS n FROM fisca_envio_empresa WHERE id_envio = %s GROUP BY estado", (e["id"] or 0,))
        n = {f["estado"]: f["n"] for f in cur.fetchall()}
    return jsonify({"estado": e["estado"], "cuenta": n, "total": sum(n.values()), "corriendo": corriendo(e["id"])})
