"""
afiliados.py — ABM del padrón de afiliados (`p_afiliados`).

Sigue al ABM de empleadores en estructura y en pantalla: solapas Listado y
Datos, edición por `?edit=<id>`, formulario en grilla de 12 columnas. Lo que
agrega es lo que un afiliado tiene y una empresa no:

- **Grupo familiar.** Titular y familiares comparten `cuil_titular`. La ficha
  muestra el grupo entero y permite agregar un familiar con el titular y el
  domicilio ya cargados (`?familiar_de=<CUIL del titular>`).
- **Baja lógica, nunca DELETE.** De `p_afiliados` cuelgan por FK reintegros,
  comprobantes y la auditoría, y la baja de una persona es un dato del padrón,
  no un error que se borra. Lleva fecha y motivo (`p_motivo_movimiento`); la
  de un titular se lleva a su grupo.
- **Auditoría.** Cada cambio deja una fila por campo en
  `p_afiliados_movimientos`, con usuario y fecha. Es la solapa «Movimientos».
- **Atributos.** Las marcas activas de `p_afiliado_atributo` se tildan en la
  ficha. La «AEDA — Afiliado al Gremio» que vino de la obra social está
  desactivada: en la base del gremio todos lo son.
- **Contactos**, con el mismo parcial que empleadores (entidad `afiliado`).
- **Empleadores.** El historial de `p_relaciones_laborales`, con período desde
  y hasta. El empleador de la ficha es el de la relación vigente: se cambia en
  la solapa, no en el formulario, para que no haya dos lugares que digan cosas
  distintas. En el alta sí se carga, y nace la primera relación.
- **Documentación** adjunta, con el parcial de documentacion.py.
- **Foto** (`p_afiliados.foto`, afiliado_foto.py): la recorta del DNI la carga
  de DNI (afiliados_dni.py) y se cambia o se quita desde la ficha.
- **Aportes OSEDA**, solo si alguien del grupo tiene o tuvo DDJJ de OSEDA:
  la ficha la pide aparte, ya dibujada (`aportes`, afiliado_aportes.py).

**Dos opciones de menú, una pantalla.** «Consulta del padrón»
(`/afiliados/padron?ver=ID`) es de solo lectura; «ABM de afiliados»
(`/afiliados?edit=ID`) modifica. El permiso es la opción de menú (`db.puede`):
quien tiene el ABM ve en la consulta los botones para editar, y quien no lo
tiene y entra a /afiliados por URL termina en la consulta. El control está en
el servidor, en cada GET y POST del ABM; esconder los botones es solo la parte
visible.

Los datos vienen de AEDA por `importar_aeda_afiliados.py`. Apellido y nombres
van juntos en un solo campo, `apellido_nombres`, como los guarda AEDA: no hay
regla que los separe bien (falla con los apellidos compuestos), y dos campos
que nadie separaba solo confundían (`sql/afiliados_apellido_nombres_20261110.sql`).
"""

import io
import logging
import re
from datetime import date, datetime

from flask import (Blueprint, render_template, request, redirect, url_for,
                   session, flash, jsonify, send_file)

import afiliado_aportes as _aportes
import afiliado_foto as _foto
import almacenamiento
import arca_padron
import contactos as _contactos
import contable_oseda
import oseda_aeda
import documentacion as _doc
import paginar
import recibos_afiliado as _ra
from exportar import xlsx
from db import get_connection, hay_columna, puede, validasesion
from empleadores import cuit_valido     # CUIL y CUIT comparten el dígito verificador

log = logging.getLogger(__name__)

afiliados_bp = Blueprint("afiliados", __name__, template_folder="templates")

TITULAR = 0
ARGENTINA = 12

#: Columna → etiqueta, en el orden del formulario. Es a la vez lo que el
#: formulario edita y lo que la auditoría compara: si una columna se agrega al
#: formulario y no acá, se guarda sin dejar rastro.
CAMPOS = {
    "cuil":                       "CUIL",
    "cod_parentesco":             "Parentesco",
    "cuil_titular":               "CUIL del titular",
    "tipo_documento":             "Tipo de documento",
    "nro_documento":              "Documento",
    "apellido_nombres":           "Apellido y nombres",
    "sexo":                       "Sexo",
    "fecha_nacimiento":           "Fecha de nacimiento",
    "estado_civil":               "Estado civil",
    "nacionalidad":               "Nacionalidad",
    "cuit_empleador":             "Empleador",
    "domicilio_calle":            "Calle",
    "domicilio_numero":           "Número",
    "domicilio_piso":             "Piso",
    "domicilio_depto":            "Depto",
    "localidad":                  "Localidad",
    "codigo_postal":              "Código postal",
    "provincia":                  "Provincia",
    "cbu_pago":                   "CBU",
    "alias_pago":                 "Alias de pago",
    "incapacidad":                "Discapacidad",
    "fecha_alta":                 "Fecha de alta",
    "fecha_certificado_estudios": "Certificado de estudios",
    "observaciones":              "Observaciones",
}

#: Los cambia la baja o la reactivación, nunca el formulario.
CAMPOS_ESTADO = {
    "activo":         "Activo",
    "fecha_baja":     "Fecha de baja",
    "id_motivo_baja": "Motivo de baja",
}

#: Al cargar un familiar se copia el domicilio del titular: casi siempre es el
#: mismo, y reescribirlo es donde aparecen las diferencias de tipeo.
CAMPOS_DOMICILIO = ["domicilio_calle", "domicilio_numero", "domicilio_piso",
                    "domicilio_depto", "localidad", "codigo_postal", "provincia"]


# ─────────────────────────────────────────────────────────────────────────────
# Validaciones
# ─────────────────────────────────────────────────────────────────────────────

def digitos(valor) -> str:
    return "".join(c for c in (valor or "") if c.isdigit())


def cbu_valido(cbu: str) -> bool:
    """
    Los dos dígitos verificadores del CBU: uno cierra el bloque de banco y
    sucursal (8 dígitos), el otro el de la cuenta (14). Igual que con el CUIT,
    no prueba que la cuenta exista, pero frena el error de tipeo, que en un CBU
    se descubre recién cuando rebota la transferencia.
    """
    if len(cbu) != 22 or not cbu.isdigit():
        return False

    def cierra(bloque: str, pesos) -> bool:
        suma = sum(int(d) * p for d, p in zip(bloque[:-1], pesos))
        return (10 - suma % 10) % 10 == int(bloque[-1])

    return (cierra(cbu[:8], (7, 1, 3, 9, 7, 1, 3))
            and cierra(cbu[8:], (3, 9, 7, 1, 3, 9, 7, 1, 3, 9, 7, 1, 3)))


def _fecha_form(valor, etiqueta, errores) -> date | None:
    valor = (valor or "").strip()
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        errores.append(f"{etiqueta}: «{valor}» no es una fecha.")
        return None


def _datos_del_form(form, errores) -> dict:
    def txt(nombre, largo):
        return (form.get(nombre) or "").strip()[:largo] or None

    def num(nombre):
        v = (form.get(nombre) or "").strip()
        return int(v) if v.isdigit() else None

    sexo = form.get("sexo")
    return {
        # Se aceptan guiones y puntos al pegar desde una constancia de CUIL.
        "cuil":                       digitos(form.get("cuil")) or None,
        "cod_parentesco":             num("cod_parentesco"),
        "cuil_titular":               digitos(form.get("cuil_titular")) or None,
        "tipo_documento":             txt("tipo_documento", 2),
        "nro_documento":              digitos(form.get("nro_documento")),
        # Sin espacios de más: «PEREZ  JUAN» y «PEREZ JUAN» son la misma
        # persona al buscar.
        "apellido_nombres":           " ".join((form.get("apellido_nombres") or "").split())[:100]
                                      or None,
        "sexo":                       sexo if sexo in ("M", "F", "X") else None,
        "fecha_nacimiento":           _fecha_form(form.get("fecha_nacimiento"),
                                                  "Fecha de nacimiento", errores),
        "estado_civil":               num("estado_civil"),
        "nacionalidad":               num("nacionalidad"),
        "cuit_empleador":             digitos(form.get("cuit_empleador")) or None,
        "domicilio_calle":            txt("domicilio_calle", 100),
        "domicilio_numero":           txt("domicilio_numero", 5),
        "domicilio_piso":             txt("domicilio_piso", 4),
        "domicilio_depto":            txt("domicilio_depto", 4),
        "localidad":                  txt("localidad", 20),
        "codigo_postal":              txt("codigo_postal", 8),
        "provincia":                  num("provincia"),
        "cbu_pago":                   digitos(form.get("cbu_pago")) or None,
        "alias_pago":                 (form.get("alias_pago") or "").strip() or None,
        "incapacidad":                1 if form.get("incapacidad") else 0,
        "fecha_alta":                 _fecha_form(form.get("fecha_alta"),
                                                  "Fecha de alta", errores),
        "fecha_certificado_estudios": _fecha_form(form.get("fecha_certificado_estudios"),
                                                  "Certificado de estudios", errores),
        "observaciones":              (form.get("observaciones") or "").strip() or None,
    }


def _validar(cur, d: dict, antes: dict | None, cat: dict, errores: list[str]):
    """Valida y completa `d` en el lugar. `antes` es la ficha guardada, o None en el alta."""
    id_actual = antes["id_afiliado"] if antes else 0

    if not d["apellido_nombres"]:
        errores.append("Falta el apellido y nombres.")
    if d["cod_parentesco"] not in cat["codigos_parentesco"]:
        errores.append("Elegí el parentesco.")

    if d["cuil"]:
        if len(d["cuil"]) != 11 or not cuit_valido(d["cuil"]):
            errores.append(f"El CUIL {d['cuil']} no es válido: no verifica el dígito de "
                           "control. Revisá que no falte ni sobre un número.")
        else:
            cur.execute("SELECT apellido_nombres FROM p_afiliados "
                        "WHERE cuil = %s AND id_afiliado <> %s", (d["cuil"], id_actual))
            otro = cur.fetchone()
            if otro:
                errores.append(f"El CUIL {d['cuil']} ya es de «{otro['apellido_nombres']}».")

    if d["cod_parentesco"] == TITULAR:
        if not d["cuil"]:
            errores.append("El titular necesita CUIL: es lo que agrupa a su familia.")
        d["cuil_titular"] = d["cuil"]
    else:
        ct = d["cuil_titular"]
        if not ct:
            errores.append("Falta el CUIL del titular del grupo.")
        elif len(ct) != 11 or not cuit_valido(ct):
            errores.append(f"El CUIL del titular {ct} no es válido.")
        elif ct == d["cuil"]:
            errores.append("Un familiar no puede ser su propio titular. Si es titular, "
                           "elegí el parentesco «Titular».")
        elif antes is None or antes["cuil_titular"] != ct:
            # Solo cuando cambia: hay familiares importados de AEDA cuyo titular
            # no está, y exigirlo siempre impediría corregirles un teléfono.
            cur.execute("SELECT 1 FROM p_afiliados WHERE cuil = %s AND cod_parentesco = 0",
                        (ct,))
            if not cur.fetchone():
                errores.append(f"No hay un titular con CUIL {ct}. Cargá primero al titular.")

    # Dejar de ser titular con familiares colgados deja al grupo sin cabeza.
    if antes and antes["cod_parentesco"] == TITULAR and d["cod_parentesco"] != TITULAR:
        cur.execute("SELECT COUNT(*) AS n FROM p_afiliados "
                    "WHERE cuil_titular = %s AND id_afiliado <> %s", (antes["cuil"], id_actual))
        n = cur.fetchone()["n"]
        if n:
            errores.append(f"Es titular de un grupo con {n} familiar(es). Para que pase "
                           "a ser familiar, primero hay que mover a su grupo.")

    if not d["nro_documento"] and d["cuil"] and len(d["cuil"]) == 11:
        d["nro_documento"] = d["cuil"][2:10]
    if len(d["nro_documento"]) > 8:
        errores.append("El documento tiene más de 8 dígitos.")
    # El alias con la regla del archivo de transferencias (como gestion_adm): si acá
    # se aceptara uno que allá se rechaza, saltaría recién al generar el archivo.
    if d.get("alias_pago") and not es_alias(d["alias_pago"]):
        errores.append(f"El alias «{d['alias_pago'][:50]}» no es válido: entre 6 y 20 caracteres, "
                       "letras, números, punto y guion.")
    if d["cbu_pago"] and not cbu_valido(d["cbu_pago"]):
        errores.append(f"El CBU {d['cbu_pago']} no es válido: no cierran sus dígitos "
                       "verificadores.")
    if d["cuit_empleador"] and (len(d["cuit_empleador"]) != 11
                                or not cuit_valido(d["cuit_empleador"])):
        errores.append(f"El CUIT del empleador {d['cuit_empleador']} no es válido.")
    elif d["cuit_empleador"] and antes is None:
        # En el alta el empleador abre el historial: tiene que estar en el
        # padrón de empleadores y la relación se ata al CUIL.
        cur.execute("SELECT 1 FROM p_empresas WHERE CUIT = %s", (d["cuit_empleador"],))
        if not cur.fetchone():
            errores.append(f"El CUIT {d['cuit_empleador']} no está en el padrón de empleadores: "
                           "cargalo primero en Empleadores.")
        if not d["cuil"]:
            errores.append("Para registrar el empleador hace falta el CUIL del afiliado.")
    if d["fecha_nacimiento"] and d["fecha_nacimiento"] > date.today():
        errores.append("La fecha de nacimiento es posterior a hoy.")


# ─────────────────────────────────────────────────────────────────────────────
# Auditoría
# ─────────────────────────────────────────────────────────────────────────────

def _usuario() -> str:
    return (session.get("sind_usuario_email") or session.get("sind_usuario_nombre")
            or "desconocido")[:80]


def _texto(valor) -> str | None:
    """Forma comparable de un valor: dos None, '' y 0 de un checkbox no son lo mismo."""
    if valor is None or valor == "":
        return None
    if isinstance(valor, date):
        return valor.isoformat()
    return str(valor)


def _legible(campo: str, valor, cat: dict) -> str | None:
    """
    El valor como lo entiende una persona: «3 · Hijo soltero…» y no «3».

    Se guarda así y no el código pelado porque el catálogo puede cambiar de
    descripción mañana, y la auditoría tiene que decir lo que se vio hoy.
    """
    if valor is None or valor == "":
        return None
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if campo in ("incapacidad", "activo"):
        return "sí" if int(valor) else "no"
    mapa = cat["etiquetas"].get(campo)
    if mapa is not None:
        desc = mapa.get(str(valor))
        return f"{valor} · {desc}" if desc else str(valor)
    return str(valor)[:255]


def _registrar(cur, id_afiliado, cuil, antes: dict, despues: dict, campos: dict,
               tipo: str, cat: dict, vigencia=None, observaciones=None) -> int:
    """Una fila de `p_afiliados_movimientos` por cada campo de `campos` que cambió."""
    filas = []
    for col, etiqueta in campos.items():
        if _texto(antes.get(col)) == _texto(despues.get(col)):
            continue
        filas.append((
            id_afiliado, cuil, vigencia,
            "CAMBIO_CUIL" if (col == "cuil" and tipo == "MODIFICACION") else tipo,
            col, etiqueta,
            _legible(col, antes.get(col), cat), _legible(col, despues.get(col), cat),
            _usuario(), observaciones,
        ))
    if filas:
        cur.executemany("""
            INSERT INTO p_afiliados_movimientos
                (id_afiliado, cuil, fecha_vigencia, tipo_movimiento, origen, origen_ref,
                 campo, campo_label, valor_anterior, valor_actual, usuario, observaciones)
            VALUES (%s, %s, %s, %s, 'MANUAL', 'ABM de afiliados', %s, %s, %s, %s, %s, %s)
        """, filas)
    return len(filas)


# ─────────────────────────────────────────────────────────────────────────────
# Lecturas
# ─────────────────────────────────────────────────────────────────────────────

def _catalogos(cur) -> dict:
    cat = {}
    cur.execute("SELECT codigo, descripcion FROM p_parentesco ORDER BY codigo")
    cat["parentescos"] = cur.fetchall()
    cur.execute("SELECT codigo, descripcion FROM p_tipo_documento "
                "ORDER BY codigo = 'DU' DESC, descripcion")
    cat["tipos_doc"] = cur.fetchall()
    cur.execute("SELECT codigo, descripcion FROM p_estado_civil ORDER BY codigo")
    cat["estados_civiles"] = cur.fetchall()
    cur.execute("SELECT codigo, descripcion FROM p_nacionalidad "
                "ORDER BY codigo = 12 DESC, descripcion")
    cat["nacionalidades"] = cur.fetchall()
    cur.execute("SELECT codigo, nombre FROM p_provincia ORDER BY nombre")
    cat["provincias"] = cur.fetchall()
    cur.execute("SELECT id, nombre FROM p_motivo_movimiento "
                "WHERE activo = 1 AND es_alta = 0 ORDER BY nombre")
    cat["motivos_baja"] = cur.fetchall()
    cur.execute("SELECT id, nombre FROM p_motivo_movimiento")
    motivos_todos = cur.fetchall()
    cur.execute("SELECT id, rotulo, descripcion FROM p_afiliado_atributo "
                "WHERE activo = 1 ORDER BY id")
    cat["atributos"] = cur.fetchall()

    cat["codigos_parentesco"] = {p["codigo"] for p in cat["parentescos"]}
    cat["etiquetas"] = {
        "cod_parentesco": {str(p["codigo"]): p["descripcion"] for p in cat["parentescos"]},
        "tipo_documento": {p["codigo"]: p["descripcion"] for p in cat["tipos_doc"]},
        "estado_civil":   {str(p["codigo"]): p["descripcion"] for p in cat["estados_civiles"]},
        "nacionalidad":   {str(p["codigo"]): p["descripcion"] for p in cat["nacionalidades"]},
        "provincia":      {str(p["codigo"]): p["nombre"] for p in cat["provincias"]},
        "id_motivo_baja": {str(m["id"]): m["nombre"] for m in motivos_todos},
    }
    return cat


#: La regla del alias de `transferencias_formatos.es_alias` (que importa este módulo:
#: no se puede importar de allá). Si una cambia, la otra también.
_RE_ALIAS = re.compile(r"^[A-Za-z0-9.\-]{6,20}$")


def es_alias(valor) -> bool:
    v = (valor or "").strip()
    return bool(_RE_ALIAS.match(v)) and not v.isdigit()


def hay_alias(cur) -> bool:
    """Si `p_afiliados.alias_pago` existe (sql/afiliados_alias_pago_20261216.sql). Sin el
    script todo sigue andando sin el alias: no se lee ni se graba."""
    return hay_columna(cur, "p_afiliados", "alias_pago")


def _campos(cur) -> dict:
    return CAMPOS if hay_alias(cur) else {k: v for k, v in CAMPOS.items() if k != "alias_pago"}


def _afiliado(cur, id_afiliado) -> dict | None:
    columnas = ", ".join(["id_afiliado"] + list(_campos(cur)) + list(CAMPOS_ESTADO) + ["foto"])
    cur.execute(f"SELECT {columnas} FROM p_afiliados WHERE id_afiliado = %s", (id_afiliado,))
    return cur.fetchone()


def _atributos_de(cur, id_afiliado) -> set[int]:
    cur.execute("SELECT id_atributo FROM p_atributos_por_afiliado WHERE id_afiliado = %s",
                (id_afiliado,))
    return {f["id_atributo"] for f in cur.fetchall()}


def _guardar_atributos(cur, id_afiliado, cuil, elegidos: set[int], cat: dict) -> int:
    """Sincroniza las marcas tildadas y deja cada cambio en la auditoría."""
    actuales = _atributos_de(cur, id_afiliado)
    rotulos = {a["id"]: a["rotulo"] for a in cat["atributos"]}
    elegidos &= set(rotulos)    # un id inventado en el POST no entra
    cambios = 0
    for id_atr in elegidos - actuales:
        cur.execute("INSERT INTO p_atributos_por_afiliado (id_atributo, id_afiliado, usuario) "
                    "VALUES (%s, %s, %s)", (id_atr, id_afiliado, _usuario()[:60]))
        cambios += _registrar(cur, id_afiliado, cuil, {"a": "no"}, {"a": "sí"},
                              {"a": f"Atributo {rotulos[id_atr]}"}, "MODIFICACION", cat)
    for id_atr in (actuales - elegidos) & set(rotulos):
        cur.execute("DELETE FROM p_atributos_por_afiliado "
                    "WHERE id_atributo = %s AND id_afiliado = %s", (id_atr, id_afiliado))
        cambios += _registrar(cur, id_afiliado, cuil, {"a": "sí"}, {"a": "no"},
                              {"a": f"Atributo {rotulos[id_atr]}"}, "MODIFICACION", cat)
    return cambios


# ─────────────────────────────────────────────────────────────────────────────
# Historial de empleadores (p_relaciones_laborales)
# ─────────────────────────────────────────────────────────────────────────────

def _vigente(r: dict, hoy: date | None = None) -> bool:
    """
    Vigente: activa y sin egreso, o con egreso de hoy en adelante. Se mira la
    fecha y no solo `estado`: una relación cargada con egreso futuro deja de
    estar vigente sola cuando llega el día.
    """
    hoy = hoy or date.today()
    return r["estado"] == "activa" and (r["fecha_fin"] is None or r["fecha_fin"] >= hoy)


def _relaciones(cur, cuil) -> list[dict]:
    """El historial de una persona: las vigentes primero, después de la más nueva a la más vieja."""
    if not cuil:
        return []
    # La razón social por id y, si la relación vino de AEDA sin id (una
    # empresa que todavía no estaba en el padrón), por CUIT.
    cur.execute("""
        SELECT r.id_relacion, r.cuit_empleador, r.fecha_inicio, r.fecha_fin, r.categoria,
               r.estado, r.observaciones, r.fecha_antiguedad, r.antiguedad_origen,
               r.antiguedad_al_menos, r.antiguedad_nota,
               COALESCE(e1.razon_social, e2.razon_social) AS razon_social,
               COALESCE(e1.id, e2.id) AS id_empresa
          FROM p_relaciones_laborales r
          LEFT JOIN p_empresas e1 ON e1.id = r.id_empleador
          LEFT JOIN p_empresas e2 ON r.id_empleador IS NULL
                                 AND r.cuit_empleador REGEXP '^[0-9]+$'
                                 AND e2.CUIT = CAST(r.cuit_empleador AS UNSIGNED)
         WHERE r.cuil = %s
    """, (cuil,))
    hoy = date.today()
    # list(): sin filas, PyMySQL devuelve una tupla vacía, que no se ordena.
    filas = list(cur.fetchall())
    for f in filas:
        f["vigente"] = _vigente(f, hoy)
    filas.sort(key=lambda f: (not f["vigente"], -(f["fecha_inicio"] or date.min).toordinal(),
                              -f["id_relacion"]))
    return filas


def _texto_relacion(r: dict) -> str:
    """Una relación como la lee una persona: así queda en la auditoría."""
    partes = [f"{r['cuit_empleador']} {r.get('razon_social') or '(no está en el padrón)'}",
              "desde " + (r["fecha_inicio"].strftime("%d/%m/%Y") if r["fecha_inicio"] else "?")]
    if r["fecha_fin"]:
        partes.append("hasta " + r["fecha_fin"].strftime("%d/%m/%Y"))
    if r.get("categoria"):
        partes.append(r["categoria"])
    return " · ".join(partes)[:255]


def _se_superponen(d1, h1, d2, h2) -> bool:
    """Dos períodos se pisan. Sin desde es «desde siempre»; sin hasta, «hasta hoy y después»."""
    return (d1 or date.min) <= (h2 or date.max) and (d2 or date.min) <= (h1 or date.max)


def _relacion_del_form(cur, form, antes: dict | None, otras: list[dict],
                       errores: list[str]) -> dict:
    cuit = digitos(form.get("rel_cuit"))
    empresa = None
    if not cuit:
        errores.append("Falta el CUIT del empleador.")
    elif len(cuit) != 11 or not cuit_valido(cuit):
        errores.append(f"El CUIT {cuit} no es válido.")
    else:
        cur.execute("SELECT id, razon_social FROM p_empresas WHERE CUIT = %s", (cuit,))
        empresa = cur.fetchone()
        if not empresa:
            errores.append(f"El CUIT {cuit} no está en el padrón de empleadores: "
                           "cargalo primero en Empleadores.")

    desde = _fecha_form(form.get("rel_desde"), "Desde", errores)
    hasta = _fecha_form(form.get("rel_hasta"), "Hasta", errores)
    # Las de AEDA sin fecha de ingreso (411) se pueden seguir editando sin
    # inventarles una; una nueva, no.
    if not desde and not (antes and antes["fecha_inicio"] is None):
        errores.append("Falta la fecha desde.")
    if desde and desde > date.today():
        errores.append("La fecha desde es posterior a hoy.")
    if desde and hasta and hasta < desde:
        errores.append("La fecha hasta es anterior a la fecha desde.")
    for o in otras:
        if empresa and o["cuit_empleador"] == cuit and _se_superponen(
                desde, hasta, o["fecha_inicio"], o["fecha_fin"]):
            errores.append(f"Ya hay una relación con {empresa['razon_social']} en ese período "
                           f"({_texto_relacion(o)}).")
            break

    hoy = date.today()
    if hasta:
        estado = "activa" if hasta >= hoy else "inactiva"
    else:
        # Sin egreso: las que vinieron inactivas de AEDA siguen así hasta que
        # alguien les ponga la fecha; una nueva sin egreso está vigente.
        estado = "inactiva" if (antes and antes["estado"] == "inactiva") else "activa"
    return {"cuit_empleador": cuit, "id_empleador": empresa["id"] if empresa else None,
            "razon_social": empresa["razon_social"] if empresa else None,
            "fecha_inicio": desde, "fecha_fin": hasta, "estado": estado,
            "categoria": (form.get("rel_categoria") or "").strip()[:60] or None,
            "observaciones": (form.get("rel_observaciones") or "").strip()[:255] or None}


def _sincronizar_empleador(cur, af: dict, cat: dict):
    """El empleador de la ficha pasa a ser el de la relación vigente más nueva, o ninguno."""
    cur.execute("""SELECT cuit_empleador FROM p_relaciones_laborales
                    WHERE cuil = %s AND estado = 'activa'
                      AND (fecha_fin IS NULL OR fecha_fin >= CURDATE())
                    ORDER BY fecha_inicio IS NULL, fecha_inicio DESC, id_relacion DESC
                    LIMIT 1""", (af["cuil"],))
    f = cur.fetchone()
    nuevo = f["cuit_empleador"] if f else None
    if (af["cuit_empleador"] or None) != nuevo:
        cur.execute("UPDATE p_afiliados SET cuit_empleador = %s WHERE id_afiliado = %s",
                    (nuevo, af["id_afiliado"]))
        _registrar(cur, af["id_afiliado"], af["cuil"], {"cuit_empleador": af["cuit_empleador"]},
                   {"cuit_empleador": nuevo}, {"cuit_empleador": "Empleador"}, "MODIFICACION", cat,
                   observaciones="El empleador vigente del historial")


# ─────────────────────────────────────────────────────────────────────────────
# Rutas
# ─────────────────────────────────────────────────────────────────────────────

@afiliados_bp.route("/afiliados/empleador")
def buscar_empleador():
    """Razón social de un CUIT, para mostrarla debajo del campo mientras se tipea."""
    if not validasesion():
        return jsonify({"error": "sesión vencida"}), 401
    cuit = digitos(request.args.get("cuit"))
    if len(cuit) != 11:
        return jsonify({})
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, razon_social FROM p_empresas WHERE CUIT = %s", (cuit,))
            return jsonify(cur.fetchone() or {})


@afiliados_bp.route("/afiliados/arca")
def consultar_arca():
    """
    La consulta a ARCA de la ficha (botón «Consultar ARCA», y sola en el alta
    cuando se completan tipo y número de documento y sexo). Por `cuil`, o por
    `documento` y `sexo`: ARCA dice qué CUIL tiene ese documento y se traen sus
    datos (arca_padron.py). JSON:

        ok, cuil, cuil_calculado, candidatos   (varios CUIL: se elige uno)
        datos      apellido_nombres, fecha_nacimiento, sexo, nro_documento,
                   fecha_fallecimiento, estado_clave y domicilio (con la
                   provincia ya en el código del padrón, por nombre: el idProvincia de ARCA no es codigo_arca)
        ya_existe  {id_afiliado, apellido_nombres, url} si ese CUIL ya está en el
                   padrón y no es la ficha abierta (`id`): no se completa nada
        error, no_configurado

    Sin el certificado de ARCA contesta `no_configurado` con el cálculo del CUIL:
    la ficha lo usa igual.
    """
    if not validasesion():
        return jsonify({"ok": False, "error": "La sesión venció: volvé a ingresar."}), 401
    if not puede_abm():
        return jsonify({"ok": False, "error": "No tenés permiso para modificar el padrón."}), 403
    cuil = digitos(request.args.get("cuil"))
    documento = digitos(request.args.get("documento"))
    sexo = (request.args.get("sexo") or "").upper()
    id_actual = request.args.get("id", type=int)
    calculado = arca_padron.cuil_de(documento, sexo) if documento else ""
    if len(cuil) != 11 and not 7 <= len(documento) <= 8:
        return jsonify({"ok": False, "error": "Cargá el CUIL, o el número de documento (7 u 8 dígitos)."})
    ok, motivo = arca_padron.configurado()
    if not ok:
        return jsonify({"ok": False, "no_configurado": True, "cuil_calculado": calculado,
                        "error": f"No se puede consultar ARCA: {motivo}."})
    try:
        r = arca_padron.buscar(cuil, documento, sexo)
    except arca_padron.NoEncontrado as e:
        return jsonify({"ok": False, "cuil_calculado": calculado,
                        "error": f"ARCA no encontró a esa persona ({e})."})
    except (arca_padron.ErrorARCA, ValueError) as e:
        log.warning("Consulta a ARCA (cuil %s, documento %s): %s", cuil, documento, e)
        return jsonify({"ok": False, "cuil_calculado": calculado, "error": f"No se pudo consultar ARCA: {e}"})
    salida = {"ok": True, "cuil_calculado": calculado, "candidatos": r["candidatos"], "datos": None, "ya_existe": None}
    p = r["persona"]
    if p:
        salida["cuil"] = p["cuil"] or (r["candidatos"][0] if r["candidatos"] else "")
        dom = p.get("domicilio") or {}
        with get_connection() as conn:
            with conn.cursor() as cur:
                if dom.get("provincia"):
                    cur.execute("SELECT codigo, nombre FROM p_provincia")
                    dom["provincia_codigo"] = arca_padron.provincia_codigo(dom["provincia"], cur.fetchall())
                cur.execute("""SELECT id_afiliado, apellido_nombres FROM p_afiliados
                                WHERE cuil = %s AND id_afiliado <> %s LIMIT 1""", (salida["cuil"], id_actual or 0))
                otro = cur.fetchone()
        if otro:
            salida["ya_existe"] = dict(otro, url=url_for("afiliados.abm_afiliados", edit=otro["id_afiliado"]))
        # Lo que entra en las columnas del padrón (p_afiliados), cortado a su largo.
        salida["datos"] = {
            "apellido_nombres": (p["apellido_nombres"] or p["razon_social"] or "")[:100],
            "fecha_nacimiento": p["fecha_nacimiento"], "fecha_fallecimiento": p["fecha_fallecimiento"],
            "sexo": p["sexo"] or {"20": "M", "27": "F"}.get(salida["cuil"][:2], ""),
            "nro_documento": (p["nro_documento"] or (salida["cuil"][2:10].lstrip("0") if salida["cuil"][:2]
                              in arca_padron.PREFIJOS_PERSONA else ""))[:8],
            "estado_clave": p["estado_clave"],
            "domicilio": {"domicilio_calle": (dom.get("calle") or "")[:100],
                          "domicilio_numero": (dom.get("numero") or "")[:5],
                          "domicilio_piso": (dom.get("piso") or "")[:4],
                          "domicilio_depto": (dom.get("depto") or "")[:4],
                          "localidad": (dom.get("localidad") or "")[:20],
                          "codigo_postal": (dom.get("codigo_postal") or "")[:8],
                          "provincia": dom.get("provincia_codigo")} if dom else {},
            "domicilio_texto": " ".join(x for x in (dom.get("calle"), dom.get("numero"),
                                                   ("piso " + dom["piso"]) if dom.get("piso") else "",
                                                   dom.get("depto"), "·", dom.get("localidad"),
                                                   dom.get("codigo_postal"), dom.get("provincia")) if x).strip(" ·"),
        }
    return jsonify(salida)


def puede_abm() -> bool:
    return puede(url_for("afiliados.abm_afiliados"))


def puede_consulta() -> bool:
    # El ABM incluye la consulta: quien puede modificar el padrón puede verlo.
    return puede(url_for("afiliados.padron")) or puede_abm()


@afiliados_bp.route("/afiliados/padron")
def padron():
    """Consulta del padrón: listado y ficha, sin modificar nada."""
    if not validasesion():
        return redirect(url_for("login"))
    if not puede_consulta():
        flash("!No tenés permiso para consultar el padrón.")
        return redirect(url_for("menu"))
    return _pantalla(None, set(), [], modo="consulta")


@afiliados_bp.route("/afiliados", methods=["GET", "POST"])
def abm_afiliados():
    if not validasesion():
        return redirect(url_for("login"))
    if not puede_abm():
        # A la consulta y no a un error: quien llegó con un link del ABM igual
        # puede ver la ficha que buscaba.
        id_af = request.args.get("edit") or request.form.get("id") or None
        if not puede_consulta():
            flash("!No tenés permiso para el padrón de afiliados.")
            return redirect(url_for("menu"))
        flash("!No tenés permiso para modificar el padrón: se abrió la consulta.")
        return redirect(url_for("afiliados.padron", ver=id_af))

    errores: list[str] = []
    afiliado = None
    atributos_sel: set[int] = set()

    if request.method == "POST":
        accion = request.form.get("accion", "")
        id_af = int(request.form.get("id") or 0)

        if accion in ("baja", "reactivar") and id_af:
            return _cambiar_estado(accion, id_af)

        if accion in ("nuevo", "guardar"):
            with get_connection() as conn:
                conn.begin()        # todo o nada: ficha, grupo, atributos y auditoría
                try:
                    with conn.cursor() as cur:
                        cat = _catalogos(cur)
                        antes = _afiliado(cur, id_af) if accion == "guardar" else None
                        if accion == "guardar" and antes is None:
                            conn.rollback()
                            flash("Ese afiliado no existe.")
                            return redirect(url_for("afiliados.abm_afiliados"))

                        d = _datos_del_form(request.form, errores)
                        if antes is not None:
                            # El empleador de una ficha existente lo maneja
                            # la solapa Empleadores, no el formulario.
                            d["cuit_empleador"] = antes["cuit_empleador"]
                        _validar(cur, d, antes, cat, errores)
                        elegidos = {int(x) for x in request.form.getlist("atributos")
                                    if x.isdigit()}

                        if not errores:
                            if antes is None:
                                id_af = _insertar(cur, d, cat)
                                oseda_aeda.anotar(cur, [dict(d, id_afiliado=id_af)], "ALTA",
                                                  _usuario_oseda())
                                flash(f"Afiliado «{d['apellido_nombres']}» creado.")
                            else:
                                _actualizar(cur, antes, d, cat)
                                flash("Cambios guardados.")
                            _guardar_atributos(cur, id_af, d["cuil"], elegidos, cat)
                            conn.commit()
                            if antes is None:
                                _aplicar_en_oseda([id_af])
                            return redirect(url_for("afiliados.abm_afiliados", edit=id_af))
                        conn.rollback()
                except Exception:
                    conn.rollback()
                    raise

            # Con errores se devuelve lo tipeado, no lo guardado: perder una
            # ficha entera por un CUIL mal escrito es peor que el error.
            afiliado = dict(d, id_afiliado=id_af or None,
                            activo=antes["activo"] if antes else 1,
                            fecha_baja=antes["fecha_baja"] if antes else None,
                            id_motivo_baja=antes["id_motivo_baja"] if antes else None,
                            foto=antes.get("foto") if antes else None)
            atributos_sel = elegidos

    return _pantalla(afiliado, atributos_sel, errores, modo="abm")


def _guardia_abm(id_af):
    """None si puede modificar el padrón; si no, a dónde mandarlo."""
    if not validasesion():
        return redirect(url_for("login"))
    if not puede_abm():
        flash("!No tenés permiso para modificar el padrón.")
        return redirect(url_for("afiliados.padron", ver=id_af))
    return None


@afiliados_bp.route("/afiliados/<int:id_af>/empleadores", methods=["POST"])
def empleadores(id_af):
    """Alta, edición y eliminación de una relación del historial de empleadores."""
    salida = _guardia_abm(id_af)
    if salida:
        return salida
    volver = url_for("afiliados.abm_afiliados", edit=id_af, solapa="empleadores")
    accion = request.form.get("accion", "")
    id_rel = int(request.form.get("id_relacion") or 0)

    with get_connection() as conn:
        conn.begin()        # relación, empleador de la ficha y auditoría: todo o nada
        try:
            with conn.cursor() as cur:
                cat = _catalogos(cur)
                af = _afiliado(cur, id_af)
                if af is None:
                    conn.rollback()
                    flash("!Ese afiliado no existe.")
                    return redirect(url_for("afiliados.abm_afiliados"))
                if not af["cuil"]:
                    conn.rollback()
                    flash("!Sin CUIL no se puede registrar el historial de empleadores: "
                          "cargá primero el CUIL en la ficha.")
                    return redirect(volver)

                todas = _relaciones(cur, af["cuil"])
                antes = next((r for r in todas if r["id_relacion"] == id_rel), None)
                if id_rel and antes is None:
                    conn.rollback()
                    flash("!Esa relación laboral ya no existe.")
                    return redirect(volver)

                campo = {"relacion_laboral": "Relación laboral"}
                if accion == "borrar" and antes:
                    cur.execute("DELETE FROM p_relaciones_laborales WHERE id_relacion = %s", (id_rel,))
                    _registrar(cur, id_af, af["cuil"], {"relacion_laboral": _texto_relacion(antes)},
                               {"relacion_laboral": None}, campo, "MODIFICACION", cat,
                               observaciones="Eliminada del historial de empleadores")
                    flash("Relación laboral eliminada.")
                else:
                    errores: list[str] = []
                    otras = [r for r in todas if r["id_relacion"] != id_rel]
                    r = _relacion_del_form(cur, request.form, antes, otras, errores)
                    if errores:
                        conn.rollback()
                        for e in errores:
                            flash("!" + e)
                        return redirect(volver)
                    cols = ["cuit_empleador", "id_empleador", "fecha_inicio", "fecha_fin",
                            "estado", "categoria", "observaciones"]
                    if antes:
                        cur.execute(f"UPDATE p_relaciones_laborales SET "
                                    f"{', '.join(c + ' = %s' for c in cols)} WHERE id_relacion = %s",
                                    [r[c] for c in cols] + [id_rel])
                        if antes["fecha_inicio"] != r["fecha_inicio"]:
                            # La fecha cargada a mano manda sobre la calculada
                            # por antiguedad_ddjj.py (sql/antiguedad_20261114.sql).
                            cur.execute("""UPDATE p_relaciones_laborales
                                              SET fecha_antiguedad = NULL, antiguedad_origen = NULL,
                                                  antiguedad_al_menos = 0, antiguedad_nota = NULL
                                            WHERE id_relacion = %s""", (id_rel,))
                        flash("Relación laboral actualizada.")
                    else:
                        cur.execute(f"INSERT INTO p_relaciones_laborales (cuil, {', '.join(cols)}) "
                                    f"VALUES (%s, {', '.join(['%s'] * len(cols))})",
                                    [af["cuil"]] + [r[c] for c in cols])
                        flash("Relación laboral agregada.")
                    _registrar(cur, id_af, af["cuil"],
                               {"relacion_laboral": _texto_relacion(antes) if antes else None},
                               {"relacion_laboral": _texto_relacion(r)}, campo, "MODIFICACION", cat,
                               vigencia=r["fecha_inicio"] if not antes else None)
                _sincronizar_empleador(cur, af, cat)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return redirect(volver)


@afiliados_bp.route("/afiliados/<int:id_af>/documentacion", methods=["POST"])
def documentacion(id_af):
    """Subir o eliminar un documento del afiliado."""
    salida = _guardia_abm(id_af)
    if salida:
        return salida
    volver = url_for("afiliados.abm_afiliados", edit=id_af, solapa="documentacion")
    accion = request.form.get("accion", "")
    campo = {"documentacion": "Documentación"}
    nuevo_archivo, a_borrar = None, None

    with get_connection() as conn:
        conn.begin()
        try:
            with conn.cursor() as cur:
                cat = _catalogos(cur)
                af = _afiliado(cur, id_af)
                if af is None:
                    conn.rollback()
                    flash("!Ese afiliado no existe.")
                    return redirect(url_for("afiliados.abm_afiliados"))
                if accion == "borrar":
                    doc = _doc.uno(cur, "afiliado", id_af, int(request.form.get("id_documento") or 0))
                    if not doc:
                        conn.rollback()
                        flash("!Ese documento ya no existe.")
                        return redirect(volver)
                    a_borrar = _doc.borrar(cur, doc)
                    _registrar(cur, id_af, af["cuil"],
                               {"documentacion": f"{doc['tipo']} · {doc['nombre_original']}"},
                               {"documentacion": None}, campo, "MODIFICACION", cat,
                               observaciones="Documento eliminado")
                    flash(f"«{doc['nombre_original']}» eliminado.")
                else:
                    try:
                        nuevo = _doc.guardar(cur, "afiliado", id_af, request.form.get("id_tipo_doc"),
                                             request.files.get("archivo"),
                                             request.form.get("observaciones"), _usuario())
                    except _doc.DocumentoError as e:
                        conn.rollback()
                        flash(f"!{e}")
                        return redirect(volver)
                    nuevo_archivo = nuevo["archivo"]
                    _registrar(cur, id_af, af["cuil"], {"documentacion": None},
                               {"documentacion": f"{nuevo['tipo']} · {nuevo['nombre_original']}"},
                               campo, "MODIFICACION", cat, observaciones="Documento agregado")
                    flash(f"«{nuevo['nombre_original']}» agregado como {nuevo['tipo']}.")
            conn.commit()
        except Exception:
            conn.rollback()
            if nuevo_archivo:
                almacenamiento.borrar(nuevo_archivo)
            raise
    # Recién con la fila borrada de verdad se borra el archivo.
    if a_borrar:
        almacenamiento.borrar(a_borrar)
    return redirect(volver)


@afiliados_bp.route("/afiliados/<int:id_af>/documentacion/<int:id_documento>")
def ver_documento(id_af, id_documento):
    """El archivo, en el navegador: lo puede ver quien puede consultar el padrón."""
    if not validasesion():
        return redirect(url_for("login"))
    if not puede_consulta():
        flash("!No tenés permiso para consultar el padrón.")
        return redirect(url_for("menu"))
    with get_connection() as conn:
        with conn.cursor() as cur:
            doc = _doc.uno(cur, "afiliado", id_af, id_documento)
    real = _doc.ruta(doc) if doc else None
    if not real:
        flash("!El archivo no está en el servidor.")
        return redirect(request.referrer or url_for("afiliados.padron", ver=id_af))
    return send_file(real, mimetype=doc["mime_type"] or None, as_attachment=False,
                     download_name=doc["nombre_original"])


@afiliados_bp.route("/afiliados/<int:id_af>/foto")
def foto_archivo(id_af):
    """La foto de la ficha: la ve quien puede consultar el padrón."""
    if not validasesion():
        return ("", 401)
    if not puede_consulta():
        return ("", 403)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT foto FROM p_afiliados WHERE id_afiliado = %s", (id_af,))
            fila = cur.fetchone()
    real = _foto.ruta((fila or {}).get("foto"))
    if not real:
        return ("", 404)
    # El nombre cambia con cada foto nueva: se puede guardar en caché.
    return send_file(real, mimetype="image/jpeg", max_age=86400)


@afiliados_bp.route("/afiliados/<int:id_af>/foto", methods=["POST"])
def foto(id_af):
    """Cambiar la foto (una imagen cualquiera: se recorta la cara si la encuentra) o quitarla."""
    salida = _guardia_abm(id_af)
    if salida:
        return salida
    volver = url_for("afiliados.abm_afiliados", edit=id_af)
    accion = request.form.get("accion", "")
    nueva = None
    if accion == "cambiar":
        arch = request.files.get("foto")
        if not arch or not arch.filename:
            flash("!Elegí la foto.")
            return redirect(volver)
        contenido = arch.read()
        if len(contenido) > _doc.MAX_MB * 1024 * 1024:
            flash(f"!La foto supera los {_doc.MAX_MB} MB.")
            return redirect(volver)
        import lector_dni
        try:
            retrato = lector_dni.retrato(contenido)
        except lector_dni.LectorError as e:
            flash(f"!{e}")
            return redirect(volver)
    elif accion != "quitar":
        return redirect(volver)

    vieja = None
    with get_connection() as conn:
        conn.begin()
        try:
            with conn.cursor() as cur:
                cat = _catalogos(cur)
                af = _afiliado(cur, id_af)
                if af is None:
                    conn.rollback()
                    flash("!Ese afiliado no existe.")
                    return redirect(url_for("afiliados.abm_afiliados"))
                vieja = af.get("foto")
                if accion == "cambiar":
                    nueva = _foto.guardar(id_af, retrato)
                    cur.execute("UPDATE p_afiliados SET foto = %s WHERE id_afiliado = %s",
                                (_foto.relativa(nueva), id_af))
                    _registrar(cur, id_af, af["cuil"], {"foto": "con foto" if vieja else None},
                               {"foto": "nueva, subida a mano"}, {"foto": "Foto"}, "MODIFICACION", cat)
                else:
                    cur.execute("UPDATE p_afiliados SET foto = NULL WHERE id_afiliado = %s", (id_af,))
                    _registrar(cur, id_af, af["cuil"], {"foto": "con foto" if vieja else None},
                               {"foto": None}, {"foto": "Foto"}, "MODIFICACION", cat,
                               observaciones="Foto quitada")
            conn.commit()
        except Exception:
            conn.rollback()
            if nueva:
                almacenamiento.borrar(nueva)
            raise
    # La anterior se borra recién con la fila al día.
    _foto.borrar(vieja)
    flash("Foto cambiada." if accion == "cambiar" else "Foto quitada.")
    return redirect(volver)


def _grupo(cur, cuil_titular) -> list[dict]:
    """Los integrantes del grupo familiar, el titular incluido."""
    cur.execute("""
        SELECT a.id_afiliado, a.cuil, a.apellido_nombres, a.cod_parentesco,
               p.descripcion AS parentesco, a.activo, a.fecha_baja,
               TIMESTAMPDIFF(YEAR, a.fecha_nacimiento, CURDATE()) AS edad
          FROM p_afiliados a
          LEFT JOIN p_parentesco p ON p.codigo = a.cod_parentesco
         WHERE a.cuil_titular = %s
         ORDER BY a.cod_parentesco, a.fecha_nacimiento
    """, (cuil_titular,))
    return list(cur.fetchall())


@afiliados_bp.route("/afiliados/<int:id_af>/aportes")
def aportes(id_af):
    """
    La solapa «Aportes OSEDA» de la ficha (afiliado_aportes.py), en HTML para
    meter en su panel. 204 si nadie del grupo tiene ni tuvo DDJJ de OSEDA: la
    ficha no muestra la solapa. Va aparte de la ficha para que abrirla no
    espere a Railway; si Railway no responde, la solapa sale con el aviso.
    """
    if not validasesion():
        return "", 401
    if not puede_consulta():
        return "", 403
    s, error = None, None
    with get_connection() as conn:
        with conn.cursor() as cur:
            af = _afiliado(cur, id_af)
            if af is None:
                return "", 404
            grupo = _grupo(cur, af["cuil_titular"]) if af.get("cuil_titular") else []
            try:
                s = _aportes.solapa(cur, af, grupo)
            except contable_oseda.ContableNoDisponible as e:
                log.warning("aportes OSEDA de %s: %s", af.get("cuil"), e)
                error = str(e)
    if s is None and error is None:
        return "", 204
    return render_template("afiliados/_aportes_oseda.html", s=s, error=error)


def _insertar(cur, d: dict, cat: dict) -> int:
    campos = _campos(cur)
    columnas = list(campos) + ["activo", "cod_obra_social"]
    valores = [d[c] for c in campos] + [1, ""]
    cur.execute(f"INSERT INTO p_afiliados ({', '.join(columnas)}) "
                f"VALUES ({', '.join(['%s'] * len(columnas))})", valores)
    id_af = cur.lastrowid
    _registrar(cur, id_af, d["cuil"], {"activo": None}, {"activo": 1},
               {"activo": "Activo"}, "ALTA", cat, vigencia=d["fecha_alta"] or date.today())
    if d["cuit_empleador"] and d["cuil"]:
        cur.execute("SELECT id, razon_social FROM p_empresas WHERE CUIT = %s", (d["cuit_empleador"],))
        emp = cur.fetchone() or {}
        rel = {"cuit_empleador": d["cuit_empleador"], "razon_social": emp.get("razon_social"),
               "fecha_inicio": d["fecha_alta"] or date.today(), "fecha_fin": None, "categoria": None}
        cur.execute("INSERT INTO p_relaciones_laborales "
                    "(cuil, cuit_empleador, id_empleador, fecha_inicio, estado, observaciones) "
                    "VALUES (%s, %s, %s, %s, 'activa', 'Cargada con el alta del afiliado')",
                    (d["cuil"], d["cuit_empleador"], emp.get("id"), rel["fecha_inicio"]))
        _registrar(cur, id_af, d["cuil"], {"relacion_laboral": None},
                   {"relacion_laboral": _texto_relacion(rel)},
                   {"relacion_laboral": "Relación laboral"}, "ALTA", cat)
    return id_af


def _actualizar(cur, antes: dict, d: dict, cat: dict):
    campos = _campos(cur)
    asignaciones = ", ".join(f"{c} = %s" for c in campos)
    cur.execute(f"UPDATE p_afiliados SET {asignaciones} WHERE id_afiliado = %s",
                [d[c] for c in campos] + [antes["id_afiliado"]])
    _registrar(cur, antes["id_afiliado"], d["cuil"], antes, d, campos, "MODIFICACION", cat)

    # Un titular que cambia de CUIL arrastra a su grupo y a sus relaciones
    # laborales, que lo referencian por CUIL y no por id. Sin esto, corregir un
    # CUIL mal cargado dejaría a la familia apuntando a un titular que ya no
    # existe.
    viejo, nuevo = antes["cuil"], d["cuil"]
    if viejo and nuevo and viejo != nuevo:
        if antes["cod_parentesco"] == TITULAR:
            cur.execute("SELECT id_afiliado, cuil, cuil_titular FROM p_afiliados "
                        "WHERE cuil_titular = %s AND id_afiliado <> %s",
                        (viejo, antes["id_afiliado"]))
            for f in cur.fetchall():
                cur.execute("UPDATE p_afiliados SET cuil_titular = %s WHERE id_afiliado = %s",
                            (nuevo, f["id_afiliado"]))
                _registrar(cur, f["id_afiliado"], f["cuil"], f, {"cuil_titular": nuevo},
                           {"cuil_titular": "CUIL del titular"}, "MODIFICACION", cat,
                           observaciones="Cambió el CUIL del titular")
        cur.execute("UPDATE p_relaciones_laborales SET cuil = %s WHERE cuil = %s",
                    (nuevo, viejo))


def _texto_baja(fecha_baja, id_motivo, cat: dict) -> str | None:
    """«25/11/2026 · RENUNCIA»: la baja en un renglón, fecha y motivo juntos."""
    if not fecha_baja:
        return None
    motivo = cat["etiquetas"]["id_motivo_baja"].get(str(id_motivo)) if id_motivo else None
    return " · ".join(x for x in (fecha_baja.strftime("%d/%m/%Y"), motivo) if x)


#: La baja y la reactivación son UN movimiento (pedido del 25/11/2026, como en
#: gestion_adm desde el 19/11/2026). Antes eran tres renglones —Activo sí → no,
#: Fecha de baja y Motivo de baja— para algo que es un solo hecho. El renglón de
#: la baja queda en `campo = 'fecha_baja'`, como en gestion_adm, y el motivo va
#: en el valor; el de la reactivación, en `campo = 'estado'` (no 'activo': ese
#: se muestra como sí/no), con la baja que se deshizo como valor anterior.
CAMPO_BAJA = {"fecha_baja": "Baja"}
CAMPO_REACTIVACION = {"estado": "Reactivación"}


# ── Atributo AEDA en OSEDA (ver oseda_aeda.py) ───────────────────────────────

def _usuario_oseda() -> str:
    # En OSEDA los usuarios figuran con nombre y apellido («Paula Suarez»).
    return (session.get("sind_usuario_nombre") or session.get("sind_usuario_email")
            or "desconocido")[:80]


def _aplicar_en_oseda(ids=None):
    """
    Después de confirmar en `sindicato`: aplica en OSEDA lo que quedó en la
    bandeja (de esas personas, o toda con `ids=None`). El cambio en el gremio ya
    está grabado: si OSEDA falla no se deshace nada, se avisa y lo reintenta
    sincronizar_oseda_aeda.py. Por eso esta es la única excepción capturada.
    """
    try:
        conteo = oseda_aeda.procesar(ids)
    except Exception:
        log.exception("OSEDA: no se pudo procesar la bandeja de %s", ids)
        flash("!No se pudo actualizar el atributo AEDA en OSEDA: quedó pendiente.")
        return
    texto = oseda_aeda.resumen(conteo)
    if texto:
        flash(texto)
    if conteo.get("PENDIENTE") and not conteo.get("sin_configurar"):
        flash(f"!OSEDA no respondió: el atributo AEDA quedó pendiente "
              f"({conteo.get('error', 'sin detalle')}).")


def _cambiar_estado(accion: str, id_af: int):
    """Baja o reactivación. La baja de un titular se lleva a su grupo (siempre).
    Cada una deja un solo renglón en la auditoría (ver CAMPO_BAJA)."""
    with get_connection() as conn:
        conn.begin()
        try:
            with conn.cursor() as cur:
                cat = _catalogos(cur)
                antes = _afiliado(cur, id_af)
                if antes is None:
                    conn.rollback()
                    flash("Ese afiliado no existe.")
                    return redirect(url_for("afiliados.abm_afiliados"))

                if accion == "reactivar":
                    cur.execute("UPDATE p_afiliados SET activo = 1, fecha_baja = NULL, "
                                "id_motivo_baja = NULL WHERE id_afiliado = %s", (id_af,))
                    baja = _texto_baja(antes["fecha_baja"], antes["id_motivo_baja"], cat)
                    _registrar(cur, id_af, antes["cuil"],
                               {"estado": "Baja" + (f" {baja}" if baja else "")}, {"estado": "Activo"},
                               CAMPO_REACTIVACION, "REACTIVACION", cat, vigencia=date.today())
                    oseda_aeda.anotar(cur, [antes], "REACTIVACION", _usuario_oseda())
                    conn.commit()
                    flash("Afiliado reactivado.")
                    _aplicar_en_oseda([id_af])
                    return redirect(url_for("afiliados.abm_afiliados", edit=id_af))

                errores = []
                fecha_baja = _fecha_form(request.form.get("fecha_baja"), "Fecha de baja",
                                         errores) or date.today()
                motivo = request.form.get("id_motivo_baja", "")
                id_motivo = int(motivo) if motivo.isdigit() else None
                if id_motivo is None:
                    errores.append("Elegí el motivo de la baja.")
                if errores:
                    conn.rollback()
                    for e in errores:
                        flash(e)
                    return redirect(url_for("afiliados.abm_afiliados", edit=id_af))

                # La baja de un titular se lleva a su grupo, siempre (decidido el
                # 17/11/2026): un familiar no sigue afiliado sin su titular.
                ids = [id_af]
                if antes["cod_parentesco"] == TITULAR:
                    cur.execute("SELECT id_afiliado FROM p_afiliados "
                                "WHERE cuil_titular = %s AND id_afiliado <> %s AND activo = 1",
                                (antes["cuil"], id_af))
                    ids += [f["id_afiliado"] for f in cur.fetchall()]

                for i in ids:
                    previo = antes if i == id_af else _afiliado(cur, i)
                    cur.execute("UPDATE p_afiliados SET activo = 0, fecha_baja = %s, "
                                "id_motivo_baja = %s WHERE id_afiliado = %s",
                                (fecha_baja, id_motivo, i))
                    _registrar(cur, i, previo["cuil"], {"fecha_baja": previo["fecha_baja"]},
                               {"fecha_baja": _texto_baja(fecha_baja, id_motivo, cat)}, CAMPO_BAJA, "BAJA",
                               cat, vigencia=fecha_baja,
                               observaciones=None if i == id_af else "Baja del grupo con el titular")
                    # Solo el titular: en OSEDA el atributo AEDA no va en familiares,
                    # y anotar() los saltea.
                    oseda_aeda.anotar(cur, [previo], "BAJA", _usuario_oseda())
                conn.commit()
                flash("Afiliado dado de baja." if len(ids) == 1 else
                      f"Baja del titular y de {len(ids) - 1} familiar(es).")
                _aplicar_en_oseda(ids)
        except Exception:
            conn.rollback()
            raise
    return redirect(url_for("afiliados.abm_afiliados", edit=id_af))


# =============================================================================
# Listado (paginado en el servidor)
#
# Hasta el 11/11/2026 el listado mandaba el padrón entero (5.617 personas, 8,5 MB
# de HTML) y filtraba en el navegador: en Railway tardaba en armarse y en
# dibujarse. Ahora filtros, orden y página viajan en la URL y la base devuelve
# una página (paginar.py). Los índices ya estaban bien: lo lento era el volumen.
# =============================================================================

PARAMS_LISTADO = ("q", "estado", "tipo", "sexo", "edad_desde", "edad_hasta",
                  "atributo", "orden", "dir", "tam", "pagina")

# Columna de la grilla → expresión para ORDER BY. Lo que llega en ?orden= se
# busca acá: nunca se pega en el SQL.
ORDEN_LISTADO = {
    "cuil":         "a.cuil",
    "nombre":       "a.apellido_nombres",
    "estado":       "a.activo",
    "parentesco":   "p.descripcion",
    "cuil_titular": "a.cuil_titular",
    "documento":    "a.nro_documento",
    "edad":         "edad",
    "empleador":    "e.razon_social",
    "localidad":    "a.localidad",
}

# Edad en años cumplidos, la misma que se muestra.
SQL_EDAD = "TIMESTAMPDIFF(YEAR, a.fecha_nacimiento, CURDATE())"

SQL_LISTADO_FROM = """
      FROM p_afiliados a
      LEFT JOIN p_parentesco p ON p.codigo = a.cod_parentesco
      LEFT JOIN p_empresas e
             ON a.cuit_empleador REGEXP '^[0-9]+$'
            AND e.CUIT = CAST(a.cuit_empleador AS UNSIGNED)
"""


def _entero(valor, minimo=0, maximo=150):
    try:
        n = int(str(valor).strip())
    except (TypeError, ValueError):
        return None
    return n if minimo <= n <= maximo else None


def _filtros_listado(args) -> dict:
    """Los filtros del listado, validados. Sin ?estado= arranca en Activos, que
    es lo que se busca casi siempre (y a donde vuelve «Quitar filtro»)."""
    estado = args.get("estado") or "activo"
    orden = args.get("orden") if args.get("orden") in ORDEN_LISTADO else "nombre"
    return {
        "q":          (args.get("q") or "").strip()[:100],
        "estado":     estado if estado in ("activo", "baja", "todos") else "activo",
        "tipo":       args.get("tipo") if args.get("tipo") in ("titular", "familiar") else "",
        "sexo":       args.get("sexo") if args.get("sexo") in ("F", "M", "X", "-") else "",
        "edad_desde": _entero(args.get("edad_desde")),
        "edad_hasta": _entero(args.get("edad_hasta")),
        "atributo":   (args.get("atributo") or "").strip(),
        "orden":      orden,
        "dir":        "desc" if args.get("dir") == "desc" else "asc",
        "tam":        paginar.tamano(args.get("tam")),
        "pagina":     paginar.pagina(args.get("pagina")),
    }


def _hay_filtros(f: dict) -> bool:
    return bool(f["q"] or f["estado"] != "activo" or f["tipo"] or f["sexo"]
                or f["edad_desde"] is not None or f["edad_hasta"] is not None
                or f["atributo"])


def _args_listado(f: dict) -> dict:
    """Los filtros como van en la URL (sin los que están en su valor de siempre)."""
    return {
        "q": f["q"] or None,
        "estado": None if f["estado"] == "activo" else f["estado"],
        "tipo": f["tipo"] or None, "sexo": f["sexo"] or None,
        "edad_desde": f["edad_desde"], "edad_hasta": f["edad_hasta"],
        "atributo": f["atributo"] or None,
        "orden": None if f["orden"] == "nombre" else f["orden"],
        "dir": None if f["dir"] == "asc" else f["dir"],
        "tam": None if f["tam"] == paginar.TAMANO_DEFAULT else f["tam"],
    }


def _where_listado(f: dict) -> tuple[str, list]:
    cond, params = [], []
    if f["estado"] == "activo":
        cond.append("a.activo = 1")
    elif f["estado"] == "baja":
        cond.append("a.activo = 0")

    if f["tipo"] == "titular":
        cond.append("a.cod_parentesco = 0")
    elif f["tipo"] == "familiar":
        cond.append("COALESCE(a.cod_parentesco, -1) <> 0")

    if f["sexo"] == "-":
        cond.append("COALESCE(a.sexo, '') = ''")
    elif f["sexo"]:
        cond.append("a.sexo = %s")
        params.append(f["sexo"])

    # Con un extremo puesto, quien no tiene fecha de nacimiento queda afuera:
    # no hay forma de saber si entra en el rango.
    if f["edad_desde"] is not None:
        cond.append(f"a.fecha_nacimiento IS NOT NULL AND {SQL_EDAD} >= %s")
        params.append(f["edad_desde"])
    if f["edad_hasta"] is not None:
        cond.append(f"a.fecha_nacimiento IS NOT NULL AND {SQL_EDAD} <= %s")
        params.append(f["edad_hasta"])

    # Solo cuentan los atributos activos: uno desactivado (la «AEDA» que vino
    # de la obra social) ni se muestra ni se ofrece en el filtro.
    existe = ("EXISTS (SELECT 1 FROM p_atributos_por_afiliado x "
              "JOIN p_afiliado_atributo t ON t.id = x.id_atributo AND t.activo = 1 "
              "WHERE x.id_afiliado = a.id_afiliado{extra})")
    if f["atributo"] == "con":
        cond.append(existe.format(extra=""))
    elif f["atributo"] == "sin":
        cond.append("NOT " + existe.format(extra=""))
    elif f["atributo"].isdigit():
        cond.append(existe.format(extra=" AND x.id_atributo = %s"))
        params.append(int(f["atributo"]))

    # Cada palabra tiene que aparecer en algún dato: «perez cordoba» encuentra
    # al Pérez de Córdoba. La collation de la base no distingue mayúsculas ni
    # acentos. Los números se comparan sin guiones («20-12345678-3»).
    for palabra in f["q"].split()[:6]:
        txt = f"%{palabra}%"
        partes = ["a.apellido_nombres LIKE %s", "a.localidad LIKE %s", "e.razon_social LIKE %s"]
        params += [txt, txt, txt]
        digitos = re.sub(r"\D", "", palabra)
        if digitos:
            num = f"%{digitos}%"
            partes += ["a.cuil LIKE %s", "a.cuil_titular LIKE %s", "a.nro_documento LIKE %s"]
            params += [num, num, num]
        cond.append("(" + " OR ".join(partes) + ")")

    return ("WHERE " + " AND ".join(cond)) if cond else "", params


def _consultar_listado(cur, f: dict, atributos_activos: list[dict], paginado=True):
    """(filas, total) del listado con los filtros de `f`. Sin `paginado`, todas
    las que cumplen (la exportación a Excel)."""
    where, params = _where_listado(f)
    cur.execute(f"SELECT COUNT(*) AS n {SQL_LISTADO_FROM} {where}", params)
    total = cur.fetchone()["n"]

    sentido = "DESC" if f["dir"] == "desc" else "ASC"
    col = ORDEN_LISTADO[f["orden"]]
    # Los vacíos van al final en los dos sentidos: ordenar por edad no tiene
    # que empezar por los que no tienen fecha de nacimiento.
    orden = f"{col} IS NULL, {col} {sentido}, a.apellido_nombres, a.id_afiliado"
    limite = ""
    if paginado:
        # Una página pedida más allá del final muestra la última (paginador
        # hace la misma cuenta para los enlaces).
        paginas = max(1, -(-total // f["tam"]))
        offset = (min(f["pagina"], paginas) - 1) * f["tam"]
        limite = f"LIMIT {int(f['tam'])} OFFSET {int(offset)}"

    cur.execute(f"""
        SELECT a.id_afiliado, a.cuil, a.cuil_titular, a.cod_parentesco,
               p.descripcion AS parentesco,
               a.apellido_nombres AS nombre_completo,
               a.nro_documento, a.localidad, a.activo, a.fecha_baja,
               {SQL_EDAD} AS edad, a.sexo,
               e.razon_social AS empleador,
               -- CAST: GROUP_CONCAT de enteros vuelve binario y pymysql lo
               -- entrega como bytes.
               (SELECT GROUP_CONCAT(CAST(x.id_atributo AS CHAR))
                  FROM p_atributos_por_afiliado x
                 WHERE x.id_afiliado = a.id_afiliado) AS atributos
        {SQL_LISTADO_FROM} {where}
        ORDER BY {orden}
        {limite}
    """, params)
    filas = cur.fetchall()

    # Las marcas de cada uno, en el orden del catálogo y solo las activas.
    activos = [atr["id"] for atr in atributos_activos]
    por_id = {atr["id"]: atr for atr in atributos_activos}
    for fila in filas:
        tiene = {int(i) for i in (fila["atributos"] or "").split(",") if i.isdigit()}
        fila["atributos"] = [por_id[i] for i in activos if i in tiene]
    return filas, total


@afiliados_bp.route("/afiliados/exportar")
def exportar_listado():
    """El listado a Excel con los filtros de la pantalla: todas las filas que
    cumplen, no solo la página que se ve."""
    if not validasesion():
        return redirect(url_for("login"))
    if not puede_consulta():
        flash("!No tenés permiso para consultar el padrón.")
        return redirect(url_for("menu"))

    f = _filtros_listado(request.args)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, rotulo, descripcion FROM p_afiliado_atributo "
                        "WHERE activo = 1 ORDER BY id")
            filas, _total = _consultar_listado(cur, f, cur.fetchall(), paginado=False)

    columnas = [{"titulo": "CUIL", "tipo": "t"}, {"titulo": "Apellido y nombres", "tipo": ""},
                {"titulo": "Estado", "tipo": ""}, {"titulo": "Fecha de baja", "tipo": ""},
                {"titulo": "Parentesco", "tipo": ""}, {"titulo": "CUIL titular", "tipo": "t"},
                {"titulo": "Documento", "tipo": "t"}, {"titulo": "Edad", "tipo": "n"},
                {"titulo": "Sexo", "tipo": ""}, {"titulo": "Empleador", "tipo": ""},
                {"titulo": "Localidad", "tipo": ""}, {"titulo": "Atributos", "tipo": ""}]
    datos = [[
        r["cuil"] or "", r["nombre_completo"] or "",
        "Activo" if r["activo"] else "Baja",
        r["fecha_baja"].strftime("%d/%m/%Y") if r["fecha_baja"] else "",
        r["parentesco"] or "",
        r["cuil_titular"] if r["cod_parentesco"] != TITULAR and r["cuil_titular"] else "",
        r["nro_documento"] or "", "" if r["edad"] is None else str(r["edad"]),
        r["sexo"] or "", r["empleador"] or "", r["localidad"] or "",
        ", ".join(atr["rotulo"] for atr in r["atributos"]),
    ] for r in filas]

    nombre = "Padron de afiliados"
    return send_file(
        io.BytesIO(xlsx(nombre, columnas, datos)),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True, download_name=f"Padron_de_afiliados_{datetime.now():%Y%m%d_%H%M}.xlsx",
    )


def _pantalla(afiliado, atributos_sel, errores, modo: str):
    """
    Arma la pantalla en sus dos modos. La consulta abre la ficha con ?ver=ID;
    el ABM, con ?edit=ID o ?familiar_de=CUIL.
    """
    consulta = modo == "consulta"
    endpoint = "afiliados.padron" if consulta else "afiliados.abm_afiliados"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cat = _catalogos(cur)
            edit_id = (request.args.get("ver" if consulta else "edit") or "").strip()
            familiar_de = "" if consulta else digitos(request.args.get("familiar_de"))

            if afiliado is None and edit_id.isdigit():
                afiliado = _afiliado(cur, int(edit_id))
                if afiliado is None:
                    flash("Ese afiliado no existe.")
                else:
                    atributos_sel = _atributos_de(cur, afiliado["id_afiliado"])

            # Alta de un familiar desde la ficha del titular: grupo y domicilio
            # ya puestos, el parentesco por elegir.
            if afiliado is None and familiar_de:
                cur.execute("SELECT * FROM p_afiliados WHERE cuil = %s AND cod_parentesco = 0",
                            (familiar_de,))
                titular = cur.fetchone()
                if titular:
                    afiliado = {c: titular[c] for c in CAMPOS_DOMICILIO}
                    afiliado.update(cuil_titular=familiar_de, cod_parentesco=None,
                                    nacionalidad=ARGENTINA, tipo_documento="DU",
                                    fecha_alta=date.today())

            # Alta desde la carga de DNI: lo que dice el código del frente ya puesto.
            if afiliado is None and not consulta and request.args.get("nuevo") and request.args.get("nro_documento"):
                fn = request.args.get("fecha_nacimiento") or ""
                afiliado = {"tipo_documento": request.args.get("tipo_documento") or "DU",
                            "nro_documento": digitos(request.args.get("nro_documento"))[:8],
                            "apellido_nombres": (request.args.get("apellido_nombres") or "").upper()[:100],
                            "fecha_nacimiento": date.fromisoformat(fn) if re.match(r"^\d{4}-\d{2}-\d{2}$", fn) else None,
                            "sexo": request.args.get("sexo") if request.args.get("sexo") in ("M", "F", "X") else None,
                            "nacionalidad": ARGENTINA, "fecha_alta": date.today(), "cod_parentesco": TITULAR}

            editando = bool(afiliado and afiliado.get("id_afiliado"))
            grupo, contactos_af, movimientos, empleador = [], [], [], None
            relaciones, documentos, tipos_doc_adj, doc_faltantes = [], [], [], []
            cfg_social, recibos_social, transf_social = None, [], []
            reintegros_af, puede_reint = [], puede("/reintegros/solicitud") or puede("/reintegros/auditoria") or puede("/reintegros/ordenes")
            areas = _contactos.areas(cur)
            ref = afiliado or {}
            if ref.get("cuil_titular"):
                grupo = _grupo(cur, ref["cuil_titular"])
            if ref.get("cuit_empleador"):
                cur.execute("SELECT id, razon_social FROM p_empresas WHERE CUIT = %s",
                            (ref["cuit_empleador"],))
                empleador = cur.fetchone()
            if editando:
                relaciones = _relaciones(cur, afiliado.get("cuil"))
                documentos = _doc.de(cur, "afiliado", afiliado["id_afiliado"])
                tipos_doc_adj = _doc.tipos(cur, "afiliado")
                doc_faltantes = _doc.faltantes(cur, "afiliado", afiliado["id_afiliado"])
                contactos_af = _contactos.de(cur, "afiliado", afiliado["id_afiliado"])
                cur.execute("""
                    SELECT fecha, fecha_vigencia, tipo_movimiento, origen, campo_label,
                           valor_anterior, valor_actual, usuario, observaciones
                      FROM p_afiliados_movimientos
                     WHERE id_afiliado = %s
                     ORDER BY fecha DESC, id_movimiento DESC
                     LIMIT 300
                """, (afiliado["id_afiliado"],))
                movimientos = cur.fetchall()
                # Solapa «Cuota social»: los recibos al afiliado (la cuota social YMCA que
                # transfiere) y sus transferencias del extracto sin recibo (recibos_afiliado.py).
                # Solapa «Reintegros»: los gastos en que es beneficiario o que están a su nombre.
                if puede_reint:
                    import reintegros_datos as _reint
                    try:
                        reintegros_af = _reint.del_afiliado(cur, afiliado["id_afiliado"])
                    except Exception:
                        # Sin la columna clase_reintegro (falta el script de 11/11/2026) u otra tabla.
                        log.exception("No se pudieron leer los reintegros del afiliado")
                cfg_social = _ra.config(cur)
                if cfg_social:
                    recibos_social = _ra.del_afiliado(cur, afiliado.get("cuil"))
                    transf_social = _ra.transferencias_sin_recibo(cur, afiliado.get("cuil"), cfg_social)

            # Una página del listado, con los filtros de la URL (ver «Listado»).
            filtros = _filtros_listado(request.args)
            afiliados, total = _consultar_listado(cur, filtros, cat["atributos"])

    return render_template(
        "afiliados/abm_afiliados.html",
        modo=modo, puede_abm=puede_abm(), puede_dni=puede("/afiliados/dni"),
        afiliados=afiliados, afiliado=afiliado, editando=editando,
        f=filtros, hay_filtros=_hay_filtros(filtros), endpoint_listado=endpoint,
        pag=paginar.paginador(total, filtros["pagina"], filtros["tam"], endpoint,
                              _args_listado(filtros)),
        args_export=_args_listado(filtros),
        atributos_sel=atributos_sel, grupo=grupo, empleador=empleador,
        contactos=contactos_af, areas_contacto=areas, movimientos=movimientos,
        relaciones=relaciones, documentos=documentos, tipos_doc_adj=tipos_doc_adj,
        doc_faltantes=doc_faltantes, doc_extensiones=sorted(_doc.EXTENSIONES), doc_max_mb=_doc.MAX_MB,
        cfg_social=cfg_social, recibos_social=recibos_social, transf_social=transf_social,
        reintegros_af=reintegros_af, puede_reint=puede_reint,
        puede_cargar_reint=puede("/reintegros/solicitud"),
        puede_emitir_recibo=puede("/fiscalizacion/recibos"), puede_ver_recibo=puede("/fiscalizacion/recibos") or puede("/tesoreria/recibos"),
        errores=errores, hoy=date.today(),
        motivo_baja=cat["etiquetas"]["id_motivo_baja"].get(str((afiliado or {}).get("id_motivo_baja"))),
        **cat,
    )
