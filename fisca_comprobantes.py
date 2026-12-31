"""
fisca_comprobantes.py — El comprobante de la transferencia que sube la empresa
por su enlace (pedido del 31/12/2026).

En /empresas/<token> (fisca_lsd.py), debajo de los datos de la cuenta, la
empresa sube el comprobante (PDF o imagen) con el mes que paga, la fecha y el
importe. El sindicato lo ve en Presentaciones LSD y lo marca como visto; la
empresa puede retirar uno que todavía no se vio.

Es solo un aviso: NO registra el pago ni toca la cuenta corriente. El pago
aparece, como siempre, con el recibo que se emite desde el extracto del banco.

El archivo va en SIND_ADJUNTOS/comprobantes_empresa/ con un nombre generado.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from pathlib import Path

import almacenamiento
import documentacion as DOC
import fisca_liquidacion as FL
from fisca_novedades import fecha_de
from pagos_datos import leer_importe

SQL_ESQUEMA = "sql/fisca_comprobantes_empresa_20261231.sql"
ESTADOS = {"pendiente": ("Sin ver", "warn"), "visto": ("Visto", "ok"), "retirado": ("Retirado", "neutro")}
#: Cuántos sin ver puede tener una empresa: la página no pide usuario.
MAX_PENDIENTES = 30
MAX_IMPORTE = Decimal("9999999999.99")
DESDE = datetime.date(2020, 1, 1)


class ErrorComprobante(ValueError):
    """Lo que impide recibir o resolver un comprobante: se muestra tal cual."""


def falta_esquema(cur) -> bool:
    cur.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = DATABASE() "
                "AND table_name = 'fisca_comprobante_empresa'")
    return cur.fetchone() is None


def _carpeta() -> Path:
    return DOC.base() / "comprobantes_empresa"


def validar(form, hoy: datetime.date | None = None) -> dict:
    """{periodo, fecha, importe, observaciones} del formulario, o ErrorComprobante."""
    hoy = hoy or datetime.date.today()
    periodo = FL.periodo_valido(form.get("periodo"))
    if not periodo or not f"{DESDE:%Y%m}" <= periodo <= f"{hoy:%Y%m}":
        raise ErrorComprobante("Elijan el mes de la cuota que pagaron (hasta el mes en curso).")
    fecha = fecha_de(form.get("fecha"))
    if not fecha:
        raise ErrorComprobante("Falta la fecha de la transferencia, o no es una fecha.")
    # Un día de margen: el servidor puede no estar en la hora argentina.
    if fecha < DESDE or fecha > hoy + datetime.timedelta(days=1):
        raise ErrorComprobante(f"La fecha de la transferencia ({fecha:%d/%m/%Y}) no puede ser futura ni anterior a 2020.")
    texto = (form.get("importe") or "").strip()
    v = leer_importe(texto)
    if v is None or not 0 < v <= MAX_IMPORTE:       # también descarta nan e inf
        raise ErrorComprobante(f"«{texto}» no es un importe." if texto else "Falta el importe de la transferencia.")
    return {"periodo": periodo, "fecha": fecha, "importe": Decimal(str(v)).quantize(Decimal("0.01")),
            "observaciones": (form.get("observaciones") or "").strip()[:300] or None}


def guardar_archivo(archivo) -> dict:
    """Guarda el archivo subido (FileStorage): {nombre, archivo, bytes, ruta}.
    Si después no se graba el renglón, quien llama lo borra con almacenamiento.borrar()."""
    if not archivo or not archivo.filename:
        raise ErrorComprobante("Falta el archivo del comprobante.")
    original = Path(archivo.filename).name.strip() or "comprobante"
    ext = Path(original).suffix.lower()
    if ext not in DOC.EXTENSIONES:
        raise ErrorComprobante(f"El comprobante tiene que ser un PDF o una imagen (JPG, PNG); «{original}» no lo es.")
    carpeta = _carpeta()
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = uuid.uuid4().hex + ext
    destino = carpeta / nombre
    archivo.save(destino)
    tam = destino.stat().st_size
    if tam == 0 or tam > DOC.MAX_MB * 1024 * 1024:
        destino.unlink(missing_ok=True)
        raise ErrorComprobante(f"El comprobante {'está vacío' if tam == 0 else f'pesa más de {DOC.MAX_MB} MB'}.")
    almacenamiento.respaldar(destino, tipo_mime=DOC.MIME.get(ext, ""))
    return {"nombre": original[-255:], "archivo": nombre, "bytes": tam, "ruta": destino}


def ruta_archivo(comp: dict | None) -> Path | None:
    if not comp or not comp.get("archivo") or "/" in comp["archivo"] or "\\" in comp["archivo"]:
        return None
    p = almacenamiento.local(_carpeta() / comp["archivo"])
    return p if p.is_file() else None


def controlar_tope(cur, cuit: str) -> None:
    cur.execute("SELECT COUNT(*) AS n FROM fisca_comprobante_empresa WHERE cuit = %s AND estado = 'pendiente'", (cuit,))
    if cur.fetchone()["n"] >= MAX_PENDIENTES:
        raise ErrorComprobante(f"Ya hay {MAX_PENDIENTES} comprobantes sin ver: esperen a que el sindicato los revise.")


def informar(cur, cuit: str, datos: dict, archivo: dict, id_enlace=None, ip=None) -> int:
    cur.execute("INSERT INTO fisca_comprobante_empresa (cuit, periodo, fecha, importe, observaciones, archivo_nombre, "
                "archivo, archivo_bytes, id_enlace, ip) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (cuit, datos["periodo"], datos["fecha"], datos["importe"], datos["observaciones"], archivo["nombre"],
                 archivo["archivo"], archivo["bytes"], id_enlace, ip))
    return cur.lastrowid


def comprobantes(cur, cuit: str | None = None, estado: str | None = None, limite: int = 1000) -> list[dict]:
    """Los comprobantes, el último primero, con la empresa y quién lo vio."""
    donde, args = ["1 = 1"], []
    if cuit:
        donde.append("c.cuit = %s")
        args.append(cuit)
    if estado:
        donde.append("c.estado = %s")
        args.append(estado)
    cur.execute(f"""SELECT c.*, u.nombre AS usuario,
                           (SELECT MIN(e.razon_social) FROM p_empresas e
                             WHERE e.CUIT = CAST(c.cuit AS UNSIGNED)) AS razon_social
                      FROM fisca_comprobante_empresa c
                      LEFT JOIN s_usuarios u ON u.id = c.id_usuario
                     WHERE {' AND '.join(donde)} ORDER BY c.id DESC LIMIT {int(limite)}""", args)
    return list(cur.fetchall())


def uno(cur, id_comp: int) -> dict | None:
    cur.execute("SELECT * FROM fisca_comprobante_empresa WHERE id = %s", (id_comp,))
    return cur.fetchone()


def retirar(cur, id_comp: int, cuit: str) -> bool:
    """La empresa retira uno suyo que el sindicato todavía no vio."""
    return bool(cur.execute("UPDATE fisca_comprobante_empresa SET estado = 'retirado', resuelto = NOW() "
                            "WHERE id = %s AND cuit = %s AND estado = 'pendiente'", (id_comp, cuit)))


def marcar_visto(cur, id_comp: int, id_usuario) -> bool:
    return bool(cur.execute("UPDATE fisca_comprobante_empresa SET estado = 'visto', resuelto = NOW(), id_usuario = %s "
                            "WHERE id = %s AND estado = 'pendiente'", (id_usuario, id_comp)))
