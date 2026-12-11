"""
agente_arca.py — Mis Comprobantes bajado desde las PCs de los administradores
=============================================================================

Portado de gestion_adm (agente_arca.py), pedido del 11/12/2026: «crear el agente como en gestion_adm,
las credenciales son las mismas pero cuando ingresa a arca, tiene que bajar de asociacion empleados de
despachantes de aduana».

EL PROBLEMA
-----------
Mis Comprobantes no tiene web service: se entra al portal de ARCA con la clave fiscal del usuario
delegado, y ARCA rechaza ese login desde las IP de Railway. Hasta ahora el export se bajaba a mano y
se subía en Comprobantes ARCA.

LA SOLUCION
-----------
El mismo programa de las PCs de OSEDA (`C:\\web\\agente_arca_pc`, instalado con `-Perfil aeda`: otra
carpeta, otro token, otra tarea de Windows, puerta local 47613). Cada pocos minutos le pregunta a esta
API si hay un pedido; la primera PC que lo encuentra lo toma, abre el navegador en ESA PC, entra con
la clave fiscal, elige como representada al sindicato (`CUIT_REP`, AEDA 30-65793727-0, no OSEDA), baja
los recibidos y los sube acá, donde se procesan con el importador de la pantalla
(`mis_comprobantes.parsear_export` + `_guardar_registros`).

La PC no tiene la contraseña de la base: sólo habla con esta API. Y no guarda la clave fiscal: se la
da la API en el momento, por HTTPS. La clave se cambia en las variables del servicio web
(`SIND_ARCA_MC_USER`, `SIND_ARCA_MC_PASS`); ninguna PC se toca.

QUIEN PUEDE
-----------
La pantalla (`/agente-arca`) y los tokens, sólo el rol Administrador. El token queda atado al usuario
que lo creó: si deja de ser administrador o se desactiva, el token deja de servir. Se guarda sólo el
hash. «Descargar ahora» lo puede apretar quien tiene Comprobantes ARCA.

LOS PEDIDOS
-----------
`arca_agente_pedidos`: pendiente → tomada (una PC) → ok | error, con el log de la PC. Uno abierto a la
vez (índice único sobre la columna generada `abierto`). Una vez por día, desde HORA_AUTO, la primera
PC que pregunta genera el pedido automático. HORA_AUTO es media hora después que el de OSEDA (07:00):
la misma clave, mejor no las dos a la vez.

EL BLOQUEO DE LA CLAVE
----------------------
Es LA MISMA clave fiscal que usa OSEDA y ARCA la bloquea a los tres rechazos, sumando los de las dos
aplicaciones. Por eso acá el tope es UN rechazo (`MAX_FALLOS`), y si hay `SIND_CONTABLE_*` también se
mira la cuenta de OSEDA (`proc_credencial_estado` de contable, sólo lectura): si allá ya viene
fallando, acá no se intenta. OSEDA no ve los rechazos de acá: en el peor caso son 1 de acá + 2 de
OSEDA, que es justo el tope de ARCA. Con un rechazo, verificar la clave a mano antes de destrabar.

Las tablas: `sql/agente_arca_20261211.sql`.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import secrets
from datetime import date, datetime, time, timedelta

from flask import (Blueprint, Response, flash, jsonify, redirect, render_template,
                   request, session, url_for)

from db import get_connection, puede, tiene_rol, validasesion

log = logging.getLogger(__name__)

agente_arca_bp = Blueprint("agente_arca", __name__, url_prefix="/agente-arca")

ROL = "Administrador"
CLAVE_ESTADO = "arca_mis_comprobantes"
#: La representada: Asociación Empleados de Despachantes de Aduana. La clave fiscal es la misma que la
#: de OSEDA; lo que cambia es a quién se elige en el portal.
CUIT_REP_AEDA = "30657937270"

HORA_AUTO = time(7, 30)
#: Días para atrás de cada corrida. Reimportar no duplica (uq_mis_comp), así que el solapamiento cubre
#: los días sin ninguna PC prendida.
DIAS = int(os.getenv("SIND_ARCA_MC_DIAS", "7"))
#: Un solo rechazo: la clave es compartida con OSEDA (ver arriba).
MAX_FALLOS = 1
#: Una PC que tomó un pedido y no contestó en este tiempo se dio por muerta.
VENCE_TOMADA = timedelta(minutes=45)
INTERVALO_SEG = 120
#: El puerto de la puerta local del agente con perfil aeda (OSEDA usa el 47612).
PUERTO_LOCAL = 47613

NOMBRE_AUTO = "Automático (diario)"
TABLAS = ("arca_agentes", "arca_agente_pedidos", "arca_credencial_estado")


def hay_esquema(cur) -> bool:
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.tables
                    WHERE table_schema = DATABASE() AND table_name IN (%s, %s, %s)""", TABLAS)
    return int(cur.fetchone()["n"] or 0) == len(TABLAS)


def credenciales() -> tuple[str, str, str]:
    usuario = re.sub(r"\D", "", os.getenv("SIND_ARCA_MC_USER", ""))
    clave = os.getenv("SIND_ARCA_MC_PASS", "")
    cuit_rep = re.sub(r"\D", "", os.getenv("SIND_ARCA_MC_CUIT_REP", "")) or CUIT_REP_AEDA
    return usuario, clave, cuit_rep


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _ip() -> str:
    xff = request.headers.get("X-Forwarded-For", "")
    return (xff.split(",")[0].strip() or request.remote_addr or "")[:64]


def _fallos_oseda() -> dict | None:
    """La cuenta de rechazos de la misma clave en OSEDA (contable, sólo lectura), o None si no se
    puede leer (sin SIND_CONTABLE_*, Railway caído, sin permiso sobre la tabla)."""
    try:
        import contable_oseda
        conn = contable_oseda._conexion()
    except Exception:                                       # noqa: BLE001
        return None
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT fallos, ultimo, motivo FROM proc_credencial_estado WHERE clave = %s",
                        (CLAVE_ESTADO,))
            return cur.fetchone() or {"fallos": 0}
    except Exception as e:                                  # noqa: BLE001
        log.info("agente_arca: no se pudo leer la cuenta de OSEDA: %s", e)
        return None
    finally:
        conn.close()


def _estado_credencial(cur, mirar_oseda: bool = True) -> dict:
    cur.execute("SELECT fallos, ultimo, motivo FROM arca_credencial_estado WHERE clave = %s",
                (CLAVE_ESTADO,))
    cred = cur.fetchone() or {}
    fallos = int(cred.get("fallos") or 0)
    oseda = _fallos_oseda() if mirar_oseda else None
    fallos_oseda = int((oseda or {}).get("fallos") or 0)
    return {"fallos": fallos, "fallo_ultimo": cred.get("ultimo"), "fallo_motivo": cred.get("motivo"),
            "bloqueado": fallos >= MAX_FALLOS,
            "oseda_leida": oseda is not None, "fallos_oseda": fallos_oseda,
            "oseda_motivo": (oseda or {}).get("motivo"),
            "bloqueado_oseda": fallos_oseda >= 1}


# =============================================================================
# Pantalla de administración
# =============================================================================

def _solo_admin():
    if not validasesion():
        return redirect(url_for("login"))
    if not tiene_rol(ROL):
        flash("!Sólo los administradores pueden administrar el agente ARCA.")
        return redirect(url_for("menu"))
    return None


def ultimo_pedido(cur) -> dict | None:
    """El último pedido (abierto o cerrado), para Comprobantes ARCA. None sin las tablas."""
    if not hay_esquema(cur):
        return None
    cur.execute("""SELECT id, estado, automatico, pedido_en, pedido_por_nombre, host_agente,
                          fin, resumen, LEFT(error, 300) AS error
                     FROM arca_agente_pedidos ORDER BY id DESC LIMIT 1""")
    return cur.fetchone()


@agente_arca_bp.route("", methods=["GET"])
def index():
    redir = _solo_admin()
    if redir:
        return redir
    agentes, pedidos, estado, esquema = [], [], {}, True
    try:
        with get_connection() as conn, conn.cursor() as cur:
            esquema = hay_esquema(cur)
            if esquema:
                cur.execute("""
                    SELECT a.id, a.nombre, a.creado_at, a.ultimo_contacto, a.ultima_ip, a.version,
                           a.revocado_at, a.revocado_por, u.nombre AS usuario, u.activo AS usuario_activo,
                           EXISTS (SELECT 1 FROM s_usuario_rol ur JOIN s_roles r ON r.id = ur.rol_id
                                    WHERE ur.usuario_id = a.id_usuario AND r.nombre = %s
                                      AND r.activo = 1) AS es_admin
                      FROM arca_agentes a LEFT JOIN s_usuarios u ON u.id = a.id_usuario
                     ORDER BY a.revocado_at IS NOT NULL, a.nombre""", (ROL,))
                agentes = cur.fetchall()
                cur.execute("""SELECT id, estado, automatico, pedido_en, pedido_por_nombre, host_agente,
                                      tomada_en, desde, hasta, fin, resumen, LEFT(error, 400) AS error,
                                      log IS NOT NULL AS tiene_log
                                 FROM arca_agente_pedidos ORDER BY id DESC LIMIT 30""")
                pedidos = cur.fetchall()
                estado = _estado_credencial(cur)
    except Exception as e:                                  # noqa: BLE001
        log.exception("agente_arca.index")
        flash(f"!Error: {e}")
    ahora = datetime.now()
    for a in agentes:
        a["vigente"] = bool(not a["revocado_at"] and a["usuario_activo"] and a["es_admin"])
        a["en_linea"] = bool(a["vigente"] and a["ultimo_contacto"]
                             and ahora - a["ultimo_contacto"] <= timedelta(seconds=INTERVALO_SEG * 3))
    usuario, clave, cuit_rep = credenciales()
    faltan = [n for n, v in (("SIND_ARCA_MC_USER", usuario), ("SIND_ARCA_MC_PASS", clave)) if not v]
    return render_template("comprobantes/agente_arca.html", agentes=agentes, pedidos=pedidos,
                           estado=estado, esquema=esquema, faltan=faltan, cuit_rep=cuit_rep,
                           token_nuevo=session.pop("sind_agente_token", None),
                           url_base=request.host_url.rstrip("/"), puerto=PUERTO_LOCAL,
                           hora_auto=HORA_AUTO.strftime("%H:%M"), dias=DIAS)


@agente_arca_bp.route("/nueva", methods=["POST"])
def nueva():
    redir = _solo_admin()
    if redir:
        return redir
    nombre = (request.form.get("nombre") or "").strip()[:80]
    if not nombre:
        flash("!Poné un nombre para la PC (por ejemplo, «PC de Esteban»).")
        return redirect(url_for("agente_arca.index"))
    token = "aeda_" + secrets.token_urlsafe(32)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO arca_agentes (nombre, id_usuario, token_hash) VALUES (%s, %s, %s)",
                    (nombre, session.get("sind_usuario_id"), _hash(token)))
    # Por la sesión y no por la URL: no tiene que quedar en el historial ni en los logs del proxy.
    session["sind_agente_token"] = {"nombre": nombre, "token": token}
    return redirect(url_for("agente_arca.index"))


@agente_arca_bp.route("/<int:id_agente>/revocar", methods=["POST"])
def revocar(id_agente):
    redir = _solo_admin()
    if redir:
        return redir
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE arca_agentes SET revocado_at = NOW(), revocado_por = %s "
                    "WHERE id = %s AND revocado_at IS NULL",
                    ((session.get("sind_usuario_nombre") or "")[:120] or None, id_agente))
    flash("PC revocada: su agente ya no puede pedir la clave ni subir archivos.")
    return redirect(url_for("agente_arca.index"))


@agente_arca_bp.route("/destrabar", methods=["POST"])
def destrabar():
    """Vuelve a 0 la cuenta de rechazos, después de verificar la clave entrando a mano."""
    redir = _solo_admin()
    if redir:
        return redir
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE arca_credencial_estado SET fallos = 0, motivo = NULL WHERE clave = %s",
                    (CLAVE_ESTADO,))
    flash("Listo: el agente vuelve a intentar el login en el próximo pedido.")
    return redirect(url_for("agente_arca.index"))


@agente_arca_bp.route("/pedido/<int:id_pedido>/log", methods=["GET"])
def ver_log(id_pedido):
    redir = _solo_admin()
    if redir:
        return redir
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT log, error FROM arca_agente_pedidos WHERE id = %s", (id_pedido,))
        p = cur.fetchone()
    if not p:
        return Response("No existe ese pedido.", 404, mimetype="text/plain")
    texto = (p["log"] or "") + (("\n\nERROR: " + p["error"]) if p["error"] else "")
    return Response(texto or "(sin log)", mimetype="text/plain; charset=utf-8")


def pedir_descarga(automatico: bool = False) -> tuple[bool, str]:
    """Deja un pedido pendiente. Devuelve (ok, mensaje)."""
    with get_connection() as conn, conn.cursor() as cur:
        if not hay_esquema(cur):
            return False, "Falta correr sql/agente_arca_20261211.sql en la base."
        cur.execute("SELECT id, estado, host_agente FROM arca_agente_pedidos "
                    "WHERE estado IN ('pendiente', 'tomada') LIMIT 1")
        abierto = cur.fetchone()
        if abierto:
            if abierto["estado"] == "tomada":
                return True, f"Ya hay una descarga en curso ({abierto['host_agente']})."
            return True, "Ya hay un pedido esperando a que lo tome una PC con el agente ARCA."
        try:
            cur.execute("""INSERT INTO arca_agente_pedidos (estado, automatico, pedido_por, pedido_por_nombre)
                           VALUES ('pendiente', %s, %s, %s)""",
                        (1 if automatico else 0, None if automatico else session.get("sind_usuario_id"),
                         NOMBRE_AUTO if automatico else (session.get("sind_usuario_nombre") or "")[:120]))
        except Exception as e:                              # noqa: BLE001
            if "Duplicate" in str(e):
                return True, "Ya hay un pedido esperando a que lo tome una PC con el agente ARCA."
            raise
        cur.execute("SELECT COUNT(*) AS n FROM arca_agentes a JOIN s_usuarios u ON u.id = a.id_usuario "
                    "WHERE a.revocado_at IS NULL AND u.activo = 1 "
                    "AND a.ultimo_contacto >= NOW() - INTERVAL %s SECOND", (INTERVALO_SEG * 3,))
        en_linea = int(cur.fetchone()["n"] or 0)
    if not en_linea:
        return True, ("Pedido registrado, pero ahora no hay ninguna PC con el agente ARCA prendida: "
                      "lo baja la primera que se prenda.")
    return True, ("Pedido registrado. Lo toma la próxima PC con el agente ARCA en menos de dos minutos; "
                  "los comprobantes aparecen acá cuando termina.")


@agente_arca_bp.route("/pedir", methods=["POST"])
def pedir():
    """«Descargar ahora» de Comprobantes ARCA: quien tiene esa pantalla."""
    if not validasesion():
        return redirect(url_for("login"))
    if not (puede(url_for("mis_comp.listado")) or tiene_rol(ROL)):
        flash("!No tenés permiso para Comprobantes ARCA.")
        return redirect(url_for("menu"))
    try:
        ok, mensaje = pedir_descarga()
    except Exception as e:                                  # noqa: BLE001
        log.exception("agente_arca.pedir")
        ok, mensaje = False, f"No se pudo registrar el pedido: {e}"
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": ok, "mensaje": mensaje})
    flash(mensaje if ok else "!" + mensaje)
    return redirect(request.form.get("volver") or url_for("mis_comp.listado"))


# =============================================================================
# API del agente de las PCs
# =============================================================================
#
# Sin sesión: cada ruta valida el token. Todo por POST y JSON. Las rutas tienen que quedar
# igual que las de gestion_adm: el programa de las PCs es el mismo.

def _agente():
    """El agente del token, o None. Actualiza su último contacto."""
    aut = request.headers.get("Authorization", "")
    token = aut[7:].strip() if aut.lower().startswith("bearer ") else ""
    if not token:
        return None
    with get_connection() as conn, conn.cursor() as cur:
        if not hay_esquema(cur):
            return None
        cur.execute("""
            SELECT a.id, a.nombre, a.id_usuario, u.nombre AS usuario
              FROM arca_agentes a
              JOIN s_usuarios u ON u.id = a.id_usuario AND u.activo = 1
             WHERE a.token_hash = %s AND a.revocado_at IS NULL
               AND EXISTS (SELECT 1 FROM s_usuario_rol ur JOIN s_roles r ON r.id = ur.rol_id
                            WHERE ur.usuario_id = a.id_usuario AND r.nombre = %s AND r.activo = 1)
        """, (_hash(token), ROL))
        ag = cur.fetchone()
        if ag:
            cur.execute("UPDATE arca_agentes SET ultimo_contacto = NOW(), ultima_ip = %s, version = %s "
                        "WHERE id = %s",
                        (_ip(), (request.headers.get("X-Agente-Version") or "")[:20] or None, ag["id"]))
    return ag


def _no_autorizado():
    return jsonify({"error": "Token inválido, revocado, o su administrador ya no tiene el rol. "
                             "Pedí uno nuevo en Administración del Sistema › Agente ARCA."}), 401


def _host(ag) -> str:
    return f"PC {ag['nombre']}"[:80]


def _cerrar_vencidas(cur) -> None:
    cur.execute("""UPDATE arca_agente_pedidos
                      SET estado = 'error', fin = NOW(),
                          error = CONCAT(COALESCE(host_agente, 'La PC'),
                                         ' tomó el pedido y no contestó en %s minutos.')
                    WHERE estado = 'tomada' AND tomada_en < %s""",
                (int(VENCE_TOMADA.total_seconds() // 60), datetime.now() - VENCE_TOMADA))


def _crear_automatico_si_toca(cur) -> None:
    """El pedido del día, una vez: si ya hubo uno automático hoy —bien o mal— no se repite (reintentar
    solo, con la clave fiscal, es como se la bloquea), ni si hoy ya hubo una descarga buena."""
    ahora = datetime.now()
    if ahora.time() < HORA_AUTO:
        return
    hoy0 = datetime.combine(ahora.date(), time(0))
    cur.execute("SELECT 1 FROM arca_agente_pedidos WHERE (automatico = 1 OR estado = 'ok') "
                "AND pedido_en >= %s LIMIT 1", (hoy0,))
    if cur.fetchone():
        return
    try:
        cur.execute("INSERT INTO arca_agente_pedidos (estado, automatico, pedido_por_nombre) "
                    "VALUES ('pendiente', 1, %s)", (NOMBRE_AUTO,))
    except Exception as e:                                  # noqa: BLE001
        if "Duplicate" not in str(e):                       # ya hay uno abierto: se usa ése
            raise


def _cerrar_con_error(cur, id_pedido, msg) -> None:
    cur.execute("UPDATE arca_agente_pedidos SET estado = 'error', fin = NOW(), error = %s "
                "WHERE id = %s AND estado = 'pendiente'", (msg, id_pedido))


@agente_arca_bp.route("/api/hola", methods=["POST"])
def api_hola():
    ag = _agente()
    if not ag:
        return _no_autorizado()
    return jsonify({"ok": True, "nombre": ag["nombre"], "usuario": ag["usuario"],
                    "intervalo": INTERVALO_SEG})


@agente_arca_bp.route("/api/tomar", methods=["POST"])
def api_tomar():
    """El pedido a correr, con las credenciales, o {"pedido": null}. La clave sólo sale si hay un pedido
    tomado por ESTA PC y la clave no viene fallando, ni acá ni en OSEDA."""
    ag = _agente()
    if not ag:
        return _no_autorizado()
    with get_connection() as conn, conn.cursor() as cur:
        _cerrar_vencidas(cur)
        _crear_automatico_si_toca(cur)
        cur.execute("SELECT id FROM arca_agente_pedidos WHERE estado = 'pendiente' ORDER BY id LIMIT 1")
        pedido = cur.fetchone()
        if not pedido:
            return jsonify({"pedido": None, "intervalo": INTERVALO_SEG})

        est = _estado_credencial(cur)
        if est["bloqueado"] or est["bloqueado_oseda"]:
            donde = ("acá" if est["bloqueado"] else "en OSEDA")
            motivo = est["fallo_motivo"] if est["bloqueado"] else est["oseda_motivo"]
            msg = (f"No se intenta: la clave fiscal fue rechazada {donde} ({motivo or 's/d'}). ARCA la "
                   f"bloquea a los tres rechazos sumando OSEDA y el sindicato. Verificala entrando a mano y "
                   f"destrabala en Agente ARCA{' (y en el de OSEDA)' if est['bloqueado_oseda'] else ''}.")
            _cerrar_con_error(cur, pedido["id"], msg)
            return jsonify({"pedido": None, "aviso": msg, "intervalo": INTERVALO_SEG})

        usuario, clave, cuit_rep = credenciales()
        if not (usuario and clave):
            msg = "Faltan SIND_ARCA_MC_USER o SIND_ARCA_MC_PASS en las variables del servicio web."
            _cerrar_con_error(cur, pedido["id"], msg)
            return jsonify({"pedido": None, "aviso": msg, "intervalo": INTERVALO_SEG})

        hasta = date.today() - timedelta(days=1)            # ARCA publica hasta ayer
        desde = hasta - timedelta(days=DIAS)
        # Sólo una PC gana: el UPDATE filtra por 'pendiente' y rowcount dice quién.
        cur.execute("""UPDATE arca_agente_pedidos
                          SET estado = 'tomada', tomada_en = NOW(), id_agente = %s, host_agente = %s,
                              desde = %s, hasta = %s
                        WHERE id = %s AND estado = 'pendiente'""",
                    (ag["id"], _host(ag), desde, hasta, pedido["id"]))
        if cur.rowcount == 0:
            return jsonify({"pedido": None, "intervalo": INTERVALO_SEG})

    log.info("Agente ARCA: %s toma el pedido %s", _host(ag), pedido["id"])
    return jsonify({"pedido": pedido["id"], "desde": desde.isoformat(), "hasta": hasta.isoformat(),
                    "usuario": usuario, "clave": clave, "cuit_rep": cuit_rep,
                    "intervalo": INTERVALO_SEG})


def _pedido_de(cur, ag, id_pedido):
    """El pedido, sólo si lo tomó esta PC y sigue abierto."""
    cur.execute("SELECT id FROM arca_agente_pedidos WHERE id = %s AND estado = 'tomada' AND id_agente = %s",
                (id_pedido, ag["id"]))
    return cur.fetchone()


@agente_arca_bp.route("/api/login", methods=["POST"])
def api_login():
    """La PC avisa cómo le fue con el login: es lo que lleva la cuenta."""
    ag = _agente()
    if not ag:
        return _no_autorizado()
    d = request.get_json(silent=True) or {}
    with get_connection() as conn, conn.cursor() as cur:
        if not _pedido_de(cur, ag, d.get("pedido")):
            return jsonify({"error": "Ese pedido no es de esta PC."}), 409
        if d.get("ok"):
            cur.execute("""INSERT INTO arca_credencial_estado (clave, fallos, ultimo, motivo, host)
                           VALUES (%s, 0, NOW(), NULL, %s)
                           ON DUPLICATE KEY UPDATE fallos = 0, ultimo = NOW(), motivo = NULL,
                                                   host = VALUES(host)""", (CLAVE_ESTADO, _host(ag)))
        else:
            cur.execute("""INSERT INTO arca_credencial_estado (clave, fallos, ultimo, motivo, host)
                           VALUES (%s, 1, NOW(), %s, %s)
                           ON DUPLICATE KEY UPDATE fallos = fallos + 1, ultimo = NOW(),
                                                   motivo = VALUES(motivo), host = VALUES(host)""",
                        (CLAVE_ESTADO, (d.get("motivo") or "")[:300] or None, _host(ag)))
    return jsonify({"ok": True})


@agente_arca_bp.route("/api/subir", methods=["POST"])
def api_subir():
    """El export bajado del portal: se procesa con el importador de Comprobantes ARCA."""
    ag = _agente()
    if not ag:
        return _no_autorizado()
    id_pedido = request.form.get("pedido", type=int)
    archivo = request.files.get("archivo")
    texto_log = (request.form.get("log") or "")[-400_000:]
    with get_connection() as conn, conn.cursor() as cur:
        p = _pedido_de(cur, ag, id_pedido)
    if not p:
        return jsonify({"error": "Ese pedido no es de esta PC o ya se cerró."}), 409
    if not archivo or not archivo.filename:
        return jsonify({"error": "Falta el archivo."}), 400

    from mis_comprobantes import _guardar_registros, parsear_export
    try:
        registros, avisos = parsear_export(archivo)
        nuevos = act = 0
        with get_connection() as conn, conn.cursor() as cur:
            conn.begin()
            if registros:
                nuevos, act = _guardar_registros(cur, registros)
            cur.execute("SELECT COUNT(*) AS n FROM f_mis_comprobantes m "
                        "WHERE m.id_comprobante IS NULL AND m.ignorado = 0")
            pendientes = int(cur.fetchone()["n"] or 0)
            resumen = (f"{len(registros)} comprobantes ({nuevos} nuevos, {act} actualizados)"
                       + (f" · {pendientes} pendientes de cargar" if pendientes else "")
                       + f" · {_host(ag)}")
            if avisos:
                resumen += f" · {len(avisos)} filas con aviso"
            cur.execute("""UPDATE arca_agente_pedidos SET estado = 'ok', fin = NOW(), resumen = %s,
                                  error = %s, log = %s
                            WHERE id = %s""",
                        (resumen[:400], "\n".join(avisos)[:60000] or None, texto_log or None, p["id"]))
            conn.commit()
    except Exception as e:                                  # noqa: BLE001
        log.exception("agente_arca.subir")
        _fallar(p["id"], f"No se pudo procesar el archivo: {type(e).__name__}: {e}", texto_log)
        return jsonify({"error": str(e)}), 422
    return jsonify({"ok": True, "resumen": resumen})


def _fallar(id_pedido, error: str, texto_log: str = "") -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE arca_agente_pedidos SET estado = 'error', fin = NOW(), error = %s, log = %s "
                    "WHERE id = %s", (error[:60000], texto_log[-400_000:] or None, id_pedido))


@agente_arca_bp.route("/api/fallo", methods=["POST"])
def api_fallo():
    ag = _agente()
    if not ag:
        return _no_autorizado()
    d = request.get_json(silent=True) or {}
    with get_connection() as conn, conn.cursor() as cur:
        p = _pedido_de(cur, ag, d.get("pedido"))
    if not p:
        return jsonify({"error": "Ese pedido no es de esta PC o ya se cerró."}), 409
    _fallar(p["id"], f"{_host(ag)}: {d.get('error') or 'error sin detalle'}", d.get("log") or "")
    return jsonify({"ok": True})
