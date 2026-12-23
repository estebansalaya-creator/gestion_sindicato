"""ayuda_contabilidad.py — Manual de Contabilidad."""

CLAVE = "contabilidad"
MODULO = "Contabilidad"

INTRO = """
<p>El <b>plan de cuentas</b> (vino de AEDA y se completa acá), los <b>ejercicios</b> con sus períodos
mensuales, la <b>carga de asientos</b> y el <b>Libro Diario</b>, con las mismas opciones que el de la obra
social, más el resto del módulo contable de la obra social: <b>Libro Mayor</b>, <b>Balance de Sumas y
Saldos</b>, <b>Estado de Resultados</b> y <b>Balance General</b> (en pantalla, Excel y PDF), la
<b>anulación</b> de asientos, las plantillas de <b>asientos automáticos</b>, los <b>índices de inflación</b>
y el <b>RECPAM</b>. Solo los asientos confirmados suman en los informes.</p>
"""

CIRCUITO = [
    ("Plan de cuentas", "Código y nombre; lo demás sale del código."),
    ("Ejercicio", "Se abre con sus períodos mensuales; uno es el de trabajo."),
    ("Asiento", "Se carga en borrador, balanceado, en un período abierto."),
    ("Confirmado", "Queda en el Libro Diario y en lo que se exporta."),
    ("Informes", "Mayor, sumas y saldos, resultados y balance, con los confirmados."),
    ("Cierre", "Un período o ejercicio cerrado no admite asientos ni anulaciones."),
]

SECCIONES = [

{
 "grupo": "Contabilidad",
 "id": "con_plan",
 "titulo": "Plan de Cuentas",
 "url": "/contabilidad/plan",
 "endpoints": ["contabilidad.plan"],
 "resumen": "Las cuentas con su código 9-9-9-99-999 y dónde se usa cada una.",
 "bloques": [
   {"tipo": "pasos", "items": [
     "<b>Nueva cuenta</b> (o el botón de agregar de una cuenta, que propone el código de la "
     "siguiente subcuenta).",
     "Escribí el código: se acepta con puntos o sin los ceros de cada tramo («5.3.0.0.14» es "
     "5-3-0-00-014). Mientras se escribe, la pantalla dice qué sale de él.",
     "El nombre, si es monetaria y si está activa. <b>Guardar cambios</b>.",
   ]},
   {"tipo": "criterio", "html":
    "<b>El código manda.</b> El primer tramo es la clase (activo, pasivo, patrimonio, ingresos, egresos); "
    "el nivel es la posición del último tramo distinto de cero; es <b>imputable</b> si el último tramo "
    "no es cero (si no, es un título); es <b>corriente</b> si no empieza con 1-2 ni 2-2. La cuenta madre "
    "es la más cercana que existe recortando el código: crear un título intermedio hace que las cuentas "
    "de debajo pasen a colgar de él."},
   {"tipo": "campos", "items": [
     ("Dónde se usa", "En la ficha: conceptos, motivos, cuentas de fondos, rubros, imputaciones."),
     ("Monetaria", "Viene sugerida (el activo corriente salvo bienes de cambio, y todo el pasivo). "
      "Revisarla con el contador antes del primer ajuste por inflación."),
   ]},
   {"tipo": "aviso", "html":
    "Una cuenta con cuentas debajo o con usos <b>no cambia de código ni se elimina</b>; si la usa algo "
    "vigente, tampoco se desactiva. Dos cuentas con el mismo nombre bajo la misma madre no se aceptan."},
 ]},


{
 "grupo": "Contabilidad",
 "id": "con_ejercicios",
 "titulo": "Ejercicios",
 "url": "/contabilidad/ejercicios",
 "endpoints": ["cont_ej.ejercicios"],
 "resumen": "Los ejercicios contables con sus períodos mensuales, y cuál es el de trabajo.",
 "bloques": [
   {"tipo": "pasos", "items": [
     "<b>Abrir un ejercicio</b>: nombre y fechas de inicio y cierre. Viene propuesto el año siguiente al último "
     "(o el año en curso si no hay ninguno). El CUIT y la razón social son los de Datos del Sindicato.",
     "Se crean los períodos, uno por mes («Enero 2026»), abiertos.",
     "El primero que se abre queda como <b>ejercicio de trabajo</b>: el que muestran el Libro Diario y la carga. "
     "Se cambia con «Hacerlo el ejercicio de trabajo» en la ficha.",
   ]},
   {"tipo": "criterio", "html":
    "Los ejercicios <b>no se superponen</b>: cada fecha es de un solo período. Desde la ficha (el ojo) se "
    "<b>cierran</b>, <b>bloquean</b> y <b>reabren</b> los períodos de a uno; cerrar el ejercicio cierra todos "
    "los suyos. Un período con asientos en borrador no se cierra: primero se confirman o se eliminan."},
   {"tipo": "aviso", "html":
    "Un período cerrado o bloqueado <b>no admite asientos</b>, y Tesorería <b>no anula</b> pagos, ingresos ni "
    "movimientos de esas fechas. Un ejercicio con asientos no se elimina."},
   {"tipo": "campos", "items": [
     ("Cerrar el ejercicio", "Cierra los períodos y guarda el <b>resultado del ejercicio</b>, el registro del "
      "cierre y una foto del <b>Balance General</b>. No genera el asiento de cierre (refundición de resultados): "
      "si corresponde, se carga antes, a mano, de tipo «cierre». Pide que no queden borradores."),
     ("Reabrir", "Vuelve a abrir el ejercicio y borra su resultado; los períodos se abren de a uno."),
   ]},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_asientos",
 "titulo": "Asientos",
 "url": "/contabilidad/asientos",
 "endpoints": ["cont_diario.carga"],
 "resumen": "La carga de un asiento de partida doble, nuevo o la corrección de un borrador.",
 "bloques": [
   {"tipo": "pasos", "items": [
     "Fecha, tipo (apertura, operación, ajuste, cierre, rectificación), referencia y descripción.",
     "Los renglones: la cuenta (solo imputables y activas), el detalle y el importe en el debe o en el haber. "
     "<b>Agregar renglón</b> propone lo que falta para balancear.",
     "<b>Guardar en borrador</b>, <b>Guardar y cargar otro</b> o <b>Guardar y confirmar</b> (solo si balancea).",
   ]},
   {"tipo": "criterio", "html":
    "El <b>período sale de la fecha</b> y tiene que estar abierto. El <b>número</b> es el siguiente del "
    "ejercicio. Hacen falta al menos dos renglones y el debe igual al haber, al centavo. Un borrador se "
    "corrige o se elimina; un confirmado ya no: se anula (Contabilidad › Anulaciones o «Anular» en su ficha)."},
   {"tipo": "campos", "items": [
     ("Copiar en uno nuevo", "Desde la ficha de un asiento: arma uno nuevo con los mismos renglones y la fecha de hoy."),
   ]},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_diario",
 "titulo": "Libro Diario",
 "url": "/contabilidad/diario",
 "endpoints": ["cont_diario.diario", "cont_diario.asiento"],
 "resumen": "Los asientos del ejercicio, sus exportaciones y la importación.",
 "bloques": [
   {"tipo": "texto", "html":
    "Muestra el <b>ejercicio de trabajo</b> (o el que se elija, o todos), con filtros por período, estado, "
    "tipo y fechas. Arriba, los asientos, los borradores, el total confirmado y los que no balancean. El ojo "
    "abre el asiento con sus renglones."},
   {"tipo": "campos", "items": [
     ("Libro Diario Excel / PDF", "El libro con los filtros de arriba (sin los anulados): cada asiento con sus renglones."),
     ("Asientos Excel / CSV", "Los confirmados del filtro con las columnas del archivo de importación: lo exportado se puede volver a importar."),
     ("Exportar al sistema contable externo", "Los confirmados de un rango de fechas (obligatorio) en el formato de intercambio: la cuenta sin guiones, la fecha como texto, los textos a ancho fijo."),
     ("Modelo para importar", "El archivo de ejemplo con las columnas: N° de asiento (solo agrupa), fecha, tipo, descripción, referencia, código de cuenta, detalle, debe, haber."),
     ("Importar asientos", "Un .xlsx o .csv. Cada asiento entra en <b>borrador</b>, en el período de su fecha y con su número del ejercicio; los que tienen errores se informan y no frenan a los demás."),
     ("Confirmar los borradores", "Confirma los borradores del filtro de una vez; los que no balancean quedan en borrador."),
     ("Renumerar el ejercicio", "Ordena los números del ejercicio: la apertura primero, el resto por fecha. Los números de AEDA se pierden."),
   ]},
   {"tipo": "aviso", "html":
    "Los asientos de AEDA (pagos, pases, ingresos, depósitos) se traen con <b>importar_aeda_asientos.py</b>: "
    "con su número y referencia de AEDA, confirmados si balancean. Los pagos de reintegros, que AEDA deja sin "
    "cuenta, se imputan al gasto del concepto del reintegro. Un asiento anulado se ve tachado, con su motivo en "
    "la ficha. Los asientos que generarían los pagos hechos acá están en <b>Libro de trabajo</b>."},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_libro_trabajo",
 "titulo": "Libro de trabajo",
 "url": "/contabilidad/libro_trabajo",
 "endpoints": ["cont_lt.ver"],
 "resumen": "Los asientos que generarían los pagos del período, para el sistema contable externo.",
 "bloques": [
   {"tipo": "pasos", "items": [
     "Elegí el rango de fechas y <b>Generar los asientos</b>.",
     "Resolvé lo que quedó <b>sin imputar</b>: casi siempre es una cuenta que falta.",
     "<b>Exportar al sistema contable externo</b>: un Excel con el mismo formato que el del Libro Diario.",
   ]},
   {"tipo": "criterio", "html":
    "<b>No se guarda nada</b>: se calcula cada vez desde los pagos, así que corregir una imputación cambia el "
    "asiento la próxima vez. No suma en el Mayor ni en los balances. Los pagos de AEDA cuyo asiento ya está en "
    "el Libro Diario no se repiten."},
   {"tipo": "campos", "items": [
     ("Debe", "Proveedor: el rubro de pasivo de cada factura. Concepto: la cuenta del concepto de gasto o del "
      "motivo de ingreso. Anticipo: su imputación. Reintegro: el concepto de gasto de la solicitud."),
     ("Haber", "La cuenta de fondos de donde salió la plata y cada retención (Imputaciones Contables)."),
     ("Cheques propios", "Un renglón por cheque, con número y vencimiento, contra la cuenta de Imputaciones "
      "Contables, clase Cheques propios. Cuando el cheque se concilia, otro asiento con la fecha del débito la "
      "cancela contra el banco. Vale para pagos desde el 01/12/2026; antes, o sin esa imputación, va al banco."),
   ]},
   {"tipo": "aviso", "html":
    "Un pago sin cuenta no sale en el archivo: queda en la lista de sin imputar, con el motivo. Si un asiento no "
    "cuadra, no se exporta nada hasta corregirlo."},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_mayor",
 "titulo": "Libro Mayor",
 "url": "/contabilidad/mayor",
 "endpoints": ["cont_inf.mayor"],
 "resumen": "Los movimientos de cada cuenta con su saldo corrido.",
 "bloques": [
   {"tipo": "pasos", "items": [
     "Elegí el ejercicio y el rango de períodos (sin elegir, el período de hoy).",
     "Una cuenta, o un rango de códigos (código desde / hasta), o todas.",
     "<b>Ver</b>. Por cuenta: el <b>saldo anterior</b> al rango, cada renglón con su saldo y los totales. El "
     "número del asiento abre su ficha. <b>Excel</b> y <b>PDF</b> exportan lo que se ve.",
   ]},
   {"tipo": "criterio", "html":
    "Saldo = debe − haber: <b>D</b> deudor, <b>A</b> acreedor. Solo los asientos <b>confirmados</b>. Las cuentas "
    "de resultado (ingresos y egresos) arrancan en cero cada ejercicio; las de activo, pasivo y patrimonio traen "
    "lo de antes: desde el último ejercicio con asiento de <b>apertura</b>, o desde el primer asiento si no hay "
    "ninguno (como lo importado de AEDA, que no tiene aperturas)."},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_sumas",
 "titulo": "Balance de Sumas y Saldos",
 "url": "/contabilidad/sumas_saldos",
 "endpoints": ["cont_inf.sumas_saldos"],
 "resumen": "Por cuenta: saldo anterior, debe y haber del rango y saldo final, con el control de que cuadra.",
 "bloques": [
   {"tipo": "texto", "html":
    "Agrupado por clase, con el total de cada una. Arriba dice si <b>cuadra</b>: el debe igual al haber y los "
    "saldos deudores iguales a los acreedores. Se puede ver una sola clase. El código de la cuenta abre su Mayor."},
   {"tipo": "campos", "items": [
     ("Saldo anterior", "Lo que la cuenta traía al día anterior al rango (con la misma regla que el Mayor)."),
     ("Resultados de ejercicios anteriores sin asiento de cierre", "Lo que ganaron o perdieron los ejercicios "
      "anteriores y sigue en las cuentas de resultado porque no hubo refundición. Va en su renglón para que el "
      "balance cuadre; con los asientos de cierre y apertura cargados, no aparece."),
   ]},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_resultados",
 "titulo": "Estado de Resultados",
 "url": "/contabilidad/estado_resultados",
 "endpoints": ["cont_inf.estado_resultados"],
 "resumen": "Ingresos menos egresos del rango, por rubro.",
 "bloques": [
   {"tipo": "texto", "html":
    "Los ingresos (haber − debe) y los egresos (debe − haber) de los asientos confirmados del rango, agrupados por "
    "<b>rubro</b> (el título de nivel 2: 4-1 VENTAS, 5-4 GASTOS FINANCIEROS…; lo que cuelga directo de la clase, "
    "aparte), y el resultado: ganancia o pérdida."},
   {"tipo": "aviso", "html":
    "No cuenta los asientos de tipo <b>cierre</b>: la refundición deja las cuentas de resultado en cero y el "
    "estado mostraría un resultado nulo."},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_balance",
 "titulo": "Balance General",
 "url": "/contabilidad/balance_general",
 "endpoints": ["cont_inf.balance_general"],
 "resumen": "Activo, pasivo y patrimonio neto al cierre de un período, con el resultado del ejercicio.",
 "bloques": [
   {"tipo": "texto", "html":
    "Elegí el ejercicio y el período de corte (sin elegir, el de hoy). Activo y pasivo se separan en corriente "
    "y no corriente según la marca de cada cuenta en el plan; los saldos se agrupan por rubro. Al pie, los "
    "totales: el activo tiene que ser igual al pasivo más el patrimonio neto con los resultados."},
   {"tipo": "campos", "items": [
     ("Resultado del ejercicio", "Ingresos − egresos desde el inicio del ejercicio hasta la fecha de corte."),
     ("Resultados de ejercicios anteriores sin asiento de cierre", "Ver Sumas y Saldos."),
     ("Diferencia", "Si no cuadra, la pantalla lo dice con la diferencia: suele ser una cuenta sin clase."),
   ]},
   {"tipo": "aviso", "html":
    "Acá se consulta. El <b>cierre</b> (que guarda el resultado y la foto del balance) se hace en "
    "Contabilidad › Ejercicios."},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_anulaciones",
 "titulo": "Anulaciones",
 "url": "/contabilidad/anulaciones",
 "endpoints": ["cont_anul.anulaciones"],
 "resumen": "Anular un asiento confirmado, con el motivo.",
 "bloques": [
   {"tipo": "pasos", "items": [
     "Buscá el asiento (ejercicio, período, fechas, número o texto). La última columna dice si se puede anular.",
     "El botón de anular pide <b>por qué</b> (obligatorio).",
     "El asiento queda <b>anulado</b>: tachado en el Diario, con el motivo en su ficha, y deja de sumar en el "
     "Mayor y los balances. Abajo, los últimos anulados.",
   ]},
   {"tipo": "aviso", "html":
    "Solo se anula un asiento <b>confirmado</b> de un período <b>abierto</b>. Un borrador no se anula: se "
    "elimina. Los renglones no se borran y la anulación no se deshace. También se anula desde la ficha del "
    "asiento («Anular el asiento»)."},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_automaticos",
 "titulo": "Asientos Automáticos",
 "url": "/contabilidad/automaticos",
 "endpoints": ["cont_aju.automaticos"],
 "resumen": "Plantillas para los asientos que se repiten, y generarlos en borrador.",
 "bloques": [
   {"tipo": "pasos", "items": [
     "<b>Nueva plantilla</b>: nombre, tipo de asiento, frecuencia (es una etiqueta: nada se genera solo).",
     "Los renglones: la cuenta, cómo sale el importe y a qué lado va (debe, haber o según el signo).",
     "En la grilla, <b>Generar</b>: elegí el período (abierto) y escribí los importes manuales. El asiento queda "
     "en <b>borrador</b> con fecha el último día del período; se revisa y se confirma en el Diario.",
   ]},
   {"tipo": "campos", "items": [
     ("Importe fijo", "El que dice la plantilla."),
     ("% del saldo de otra cuenta", "Un porcentaje de lo que la cuenta base movió (confirmado) en ese período."),
     ("Se escribe al generar", "Lo pide la pantalla de generar."),
   ]},
   {"tipo": "aviso", "html":
    "El asiento tiene que <b>balancear</b>: si con esos importes no cierra, avisa y no se graba. Los renglones "
    "que dan cero se omiten. Generar pide además la opción «Asientos»."},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_indices",
 "titulo": "Índices de Inflación",
 "url": "/contabilidad/indices",
 "endpoints": ["cont_aju.indices"],
 "resumen": "Los índices (IPC…) y su valor en cada período, para el RECPAM.",
 "bloques": [
   {"tipo": "pasos", "items": [
     "<b>Nuevo índice</b> (por ejemplo, IPC INDEC).",
     "Elegí el índice y el ejercicio: aparecen sus períodos. Cada valor se escribe y se guarda en su renglón.",
     "O <b>Traer el IPC de INDEC</b> (la API de series de tiempo de datos.gob.ar, IPC nacional nivel general) "
     "para todo el ejercicio, o <b>Importar archivo</b> con el modelo (fecha o período y valor).",
   ]},
   {"tipo": "criterio", "html":
    "Un valor por período; la <b>variación</b> contra el período anterior se calcula sola. En el archivo, el "
    "valor va con coma decimal o con punto decimal (nunca de miles). El último mes suele publicarse a "
    "mediados del siguiente."},
 ]},

{
 "grupo": "Contabilidad",
 "id": "con_recpam",
 "titulo": "RECPAM",
 "url": "/contabilidad/recpam",
 "endpoints": ["cont_aju.recpam"],
 "resumen": "El resultado por exposición a la inflación de cada período, y su asiento en borrador.",
 "bloques": [
   {"tipo": "texto", "html":
    "Por período del ejercicio: el índice del período anterior y el del período, el coeficiente, la "
    "<b>posición monetaria neta</b> al empezar (activos − pasivos de las cuentas marcadas monetarias, con lo "
    "que traen de antes) y el RECPAM = − PMN × (coeficiente − 1). Negativo es <b>pérdida</b>."},
   {"tipo": "pasos", "items": [
     "Elegí el ejercicio, el índice, la cuenta RECPAM y la contrapartida (por defecto AJUSTE DE CAPITAL). <b>Calcular</b>.",
     "Marcá los períodos y <b>Generar los asientos en borrador</b>: uno de ajuste por período, con fecha el fin "
     "del período (abierto). Pérdida: RECPAM al debe; ganancia, al haber.",
   ]},
   {"tipo": "aviso", "html":
    "<b>Para revisar con el contador</b>: que las cuentas monetarias estén bien marcadas en el plan y la "
    "contrapartida. En la obra social la posición monetaria sumaba activos y pasivos con el mismo signo y el "
    "asiento tenía un solo renglón; acá se corrigió. Generar pide además la opción «Asientos»."},
 ]},

]
