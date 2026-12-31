# Instructivo para la empresa: enlace de cuota sindical

## Qué es este enlace

Con este enlace la empresa ve la cuota sindical de {sigla} del mes, calculada con la DDJJ que presenta a ARCA, carga la de los afiliados que no están en esa DDJJ y mantiene al día la nómina de sus afiliados. Se entra sin usuario ni clave: el enlace es la llave.

- **Es personal de la empresa.** Úsenlo solo las personas a cargo de la liquidación de sueldos; no lo reenvíen ni lo publiquen.
- **Es el mismo todos los meses.** Guárdenlo en favoritos.
- **Si lo pierden o deja de funcionar**, pidan uno nuevo al sindicato. Al generar uno nuevo, el anterior deja de andar.

**Confidencialidad.** Por el enlace circulan datos personales, cuotas, remuneraciones (las del archivo del Libro de Sueldos Digital) y afiliación sindical, que es un dato sensible (Ley 25.326, art. 2). El sindicato los usa solamente para liquidar y fiscalizar la cuota sindical (Ley 23.551, art. 38) y no los cede a terceros.

## Qué van a ver al entrar

La página tiene estos bloques, uno debajo del otro, con el nombre y el CUIT de la empresa arriba. Este instructivo se abre desde el botón **Instructivo** de la página.

| Bloque | Para qué sirve |
| --- | --- |
| Cuota sindical del mes | La cuota de cada afiliado del mes que están pagando: cargar la que falta e informar una baja. |
| Pago de la cuota y consultas | La cuenta donde se paga la cuota y a quién consultar. |
| Subir el comprobante de la transferencia | Avisar que pagaron, con el comprobante del banco. Es opcional. |
| Informar un alta | Agregar a un afiliado que no figura en la grilla, con su ficha de afiliación. |
| Altas y bajas informadas | Seguir el estado de lo que informaron: en revisión, aprobada o rechazada. |

## La cuota del mes

La cuota es la del mes anterior, el que están pagando. Arriba de la grilla figuran el vencimiento, la cuota del mes, lo pagado, lo que falta pagar y si la planilla ya está confirmada. La grilla tiene un renglón por afiliado, con su cuota. No se muestran las remuneraciones.

- **Los que están en su DDJJ** (el F.931 que presentan a ARCA y recibe la obra social OSEDA): la cuota se calcula sola, su Remuneración imponible 5 por la alícuota del sindicato (hoy {alicuota}), y no se cambia. Aparece unos días después de presentar la DDJJ.
- **Los que no están en su DDJJ** (por ejemplo, porque tienen otra obra social) y **las altas que informaron**: tienen una casilla para cargar la cuota. Ver «Cargar las cuotas que faltan».
- **Cada mes confirmen la planilla** (ver «Confirmar la planilla»): es la presentación de la cuota del mes. Si todos están en su DDJJ, no hay nada que cargar: confirmen y paguen.
- Un pago aparece cuando el sindicato emite el recibo.

## Cargar las cuotas que faltan

A mano:

1. En la casilla de cada afiliado que no está en su DDJJ, escriban su cuota del mes: la que le retienen en el recibo de sueldo con el concepto «Cuota Sindical» (la alícuota sobre su remuneración sujeta a aportes). Usen coma para los centavos: `31.250,50`. Con **Enter** o las flechas **↑ ↓** pasan de una casilla a otra.
2. Si alguien ya no trabaja en la empresa, informen su baja (ver «Cómo informar una baja»): solo así su casilla puede quedar vacía o en `0`.
3. El total se calcula mientras escriben. Después confirmen la planilla.

Con el archivo del Libro de Sueldos Digital, en lugar de escribirlas:

1. En su sistema de sueldos, generen el archivo de liquidación del mes para ARCA: el `.txt` de «Liquidación de SyJ – DJ F931». Si en el mes hicieron más de una liquidación (por ejemplo el SAC aparte), usen la última, que trae las bases acumuladas.
2. Debajo de la grilla, en **Completar con el archivo del Libro de Sueldos Digital**, elijan ese archivo y toquen **Completar con el archivo**.
3. El sistema completa las casillas de los que no están en su DDJJ con su Remuneración imponible 5 del archivo. Los que están en su DDJJ no cambian. Si alguno no está en el archivo, la página lo avisa: carguen su cuota a mano o informen su baja.
4. Revisen la grilla y confirmen la planilla: hasta que la confirmen, lo del archivo no cuenta.

- **Una casilla vacía o en `0`** no deja confirmar la planilla, salvo que hayan informado la baja de ese afiliado con fecha hasta el último día del mes.
- **Pueden corregir cuando quieran:** cambian la casilla y vuelven a confirmar. Lo último que confirman es lo que vale.
- **Si después llega la DDJJ con ese afiliado**, su cuota sale de la DDJJ.
- **Si el archivo da error**, la página dice qué falla y en qué renglón: otro CUIT, otro mes o un formato que no es el de ARCA. No se guarda nada.

## Confirmar la planilla

Confirmar la planilla es presentar la cuota sindical del mes.

1. Revisen la grilla: los que están en su DDJJ y lo que cargaron. Cada afiliado tiene que tener su cuota o su baja informada; si falta alguno, la página dice quién y no confirma.
2. Toquen **Confirmar la planilla**. La página pide confirmarlo con el total.
3. Arriba de la grilla queda «Confirmada el …», con la fecha y la hora.
4. Toquen **Descargar la planilla (PDF)**: es el comprobante de lo presentado, con la empresa, el mes, cada afiliado con su cuota, el total, el vencimiento y dónde se paga.

- Si después corrigen algo, confirmen de nuevo: la nueva reemplaza a la anterior.
- Si después llega una DDJJ rectificativa y la cuota cambia, la página lo avisa: revisen y confirmen otra vez.

## Cómo pagar la cuota

La cuota se paga por transferencia o depósito en la cuenta del sindicato. El importe y el vencimiento del mes figuran arriba de la grilla, en el bloque **Cuota sindical**: la cuota vence el mismo día que el F.931 de la empresa, según la terminación de su CUIT.

[[pago]]

Si quieren, suban el comprobante para que el sindicato identifique el pago:

1. En el bloque **Subir el comprobante de la transferencia**, pongan el mes de la cuota, la fecha y el importe transferido.
2. Elijan el archivo del comprobante, en PDF o foto, de hasta 10 MB.
3. Toquen **Subir el comprobante**. Mientras figure como «Recibido» se puede **Retirar**; «Visto» indica que el sindicato ya lo revisó.

El comprobante no registra el pago: el pago figura en la página cuando el sindicato emite el recibo.

## Cómo informar una baja

Si alguien de la grilla ya no trabaja en la empresa:

1. En su renglón, toquen **Informar baja**.
2. Pongan la fecha de baja y, si quieren, el motivo.
3. Toquen **Informar**. El renglón queda como «Baja informada … en revisión».

Hasta que el sindicato apruebe la baja, la cuota del mes lo sigue incluyendo. Si la baja es de ese mes o anterior, su casilla puede quedar vacía o en `0` (es lo mismo: cuota cero) y la planilla se confirma igual, sin esperar la aprobación. Si la baja es posterior al mes, carguen su cuota: ese mes trabajó.

## Cómo informar un alta

Informen el alta de un trabajador afiliado al que le corresponde cuota y que no figura en la grilla: un ingreso nuevo o alguien que se afilió.

1. En el bloque **Informar un alta**, escriban el **CUIL**.
2. **Apellido y nombres**: obligatorio si todavía no es afiliado del sindicato. Si ya lo es, el sistema lo toma del padrón.
3. **Fecha de alta en la empresa**.
4. **Ficha de afiliación**: la ficha firmada por el trabajador, en PDF o foto, de hasta 10 MB. Es opcional, pero agiliza la aprobación de un afiliado nuevo.
5. **Observaciones**, si hace falta aclarar algo.
6. Toquen **Informar el alta**.

Aparece en la grilla como «Alta informada», con una casilla para cargar su cuota del mes, aunque el sindicato todavía la esté revisando. El sistema no acepta un CUIL mal escrito ni el de alguien que ya está en la grilla.

## Seguimiento de altas y bajas

Cada alta o baja informada aparece en **Altas y bajas informadas** con su estado. El sindicato las revisa y recién al aprobarlas cambia el padrón.

| Estado | Qué significa | Efecto en la cuota |
| --- | --- | --- |
| En revisión | El sindicato todavía no la revisó. Se puede **Retirar**. | El alta ya cuenta desde su fecha; la baja todavía no. |
| Aprobada | Quedó en el padrón del sindicato. | El alta sigue en la grilla; la baja sale desde su fecha. |
| Rechazada | El sindicato no la aceptó; debajo figura el motivo. | No cambia nada. |
| Retirada | La retiró la empresa antes de la revisión. | No cambia nada. |

## Preguntas frecuentes

**Cargué mal una cuota.** Corríjanla en su casilla y vuelvan a tocar **Confirmar la planilla**: lo último que confirman es lo que vale.

**Necesito el comprobante de lo que presenté.** Con la planilla confirmada, **Descargar la planilla (PDF)**.

**La cuota de alguien que está en mi DDJJ no coincide.** Sale de la DDJJ que recibió OSEDA. Si la rectificaron, se actualiza sola cuando llega la rectificativa; si no, comuníquense con el sindicato.

**El archivo da error.** Lean los mensajes: dicen qué falla y en qué renglón. Si no lo pueden resolver, carguen las cuotas a mano.

**Alguien de la grilla ya no trabaja en la empresa.** Informen la baja desde su renglón.

**Falta un afiliado en la grilla.** Informen el alta, con la ficha de afiliación si la tienen.

**¿Dónde pago la cuota?** En la cuenta del sindicato que figura en «Cómo pagar la cuota» y en el bloque **Pago de la cuota y consultas** del enlace.

**Cambió la persona que liquida los sueldos.** Pidan al sindicato un enlace nuevo: el anterior deja de funcionar.

## Contacto

[[contacto]]
