-- ─────────────────────────────────────────────────────────────────────────────
-- Cobros de AEDA cargados como fiscalización que son la cuota sindical del mes:
-- pasan a recibo de cuota sindical. Pedido del 21/12/2026.
--
--   AEDA-RC-18359  30/11/2026  $ 228.070,04  CUIT 20045150772 (Laffite)  período 2026-10
--   AEDA-RC-18360  30/11/2026  $ 348.319,33  CUIT 20044428793 (Gadyl)    período 2026-10
--
-- Los dos los cargó ROMINA con cheque (VALORES A DEPOSITAR) y el concepto 149
-- INGRESOS POR FISCALIZACION, pero son la cuota del mes: todos los cobros anteriores
-- de esos CUIT son cuota sindical (concepto 146), uno por mes, y no hay acta ni
-- acuerdo. El importador copia el concepto de AEDA y no vuelve a tocar un cobro
-- importado, así que se corrige acá.
--
-- Qué cambia: la clase del recibo (fiscalizacion → cuota_sindical), el talonario
-- (X 0092 → X 0091, los de AEDA; el número sigue siendo el del cobro) y el motivo y
-- la descripción del renglón («CUOTA SINDICAL 2026-10 · razón (CUIT …)»). El importe,
-- la cuenta, el libro de fondos, el cheque y lo aplicado a la cuota no cambian.
--
-- Se corre en la base sindicato (Railway), por partes, y se mira antes del COMMIT.
-- Para sumar otro cobro: un renglón más en el INSERT de @cobros.
-- ─────────────────────────────────────────────────────────────────────────────

USE sindicato;

DROP TEMPORARY TABLE IF EXISTS tmp_cobros_fisca_a_cuota;
CREATE TEMPORARY TABLE tmp_cobros_fisca_a_cuota (
  nro_orden VARCHAR(30) PRIMARY KEY,
  nro       INT NOT NULL,
  cuit      VARCHAR(11) NOT NULL,
  periodo   CHAR(6) NOT NULL
);
INSERT INTO tmp_cobros_fisca_a_cuota VALUES
  ('AEDA-RC-18359', 18359, '20045150772', '202610'),
  ('AEDA-RC-18360', 18360, '20044428793', '202610');

-- 1. Lo que hay hoy (clase fiscalizacion, motivo INGRESOS POR FISCALIZACION)
SELECT o.id, o.nro_orden, o.clase, o.id_talonario, o.nro_recibo, o.importe_total, o.estado,
       mi.descripcion AS motivo, d.descripcion, d.periodo, d.cuit
  FROM tmp_cobros_fisca_a_cuota x
  JOIN ingreso_ordenes o ON o.nro_orden = x.nro_orden
  JOIN ingreso_ordenes_detalle d ON d.id_orden = o.id
  LEFT JOIN c_motivos_de_ingreso mi ON mi.id = d.id_motivo_ingreso;

SET @tal_cuota := (SELECT CAST(valor AS UNSIGNED) FROM s_configuracion
                    WHERE modulo = 'fiscalizacion' AND parametro = 'talonario_recibos_aeda_cuota');
SET @motivo := (SELECT id FROM c_motivos_de_ingreso WHERE descripcion = 'CUOTA SINDICAL' ORDER BY activo DESC, id LIMIT 1);

-- 2. Controles: el talonario y el motivo existen, y los números no están usados en X 0091 (ya_usados = 0).
SELECT @tal_cuota AS talonario_x0091, @motivo AS motivo_cuota_sindical,
       (SELECT COUNT(*) FROM ingreso_ordenes o JOIN tmp_cobros_fisca_a_cuota x ON o.nro_recibo = x.nro
         WHERE o.id_talonario = @tal_cuota AND o.nro_orden <> x.nro_orden) AS ya_usados;

-- 3. El cambio
START TRANSACTION;

UPDATE ingreso_ordenes o
  JOIN tmp_cobros_fisca_a_cuota x ON x.nro_orden = o.nro_orden
   SET o.clase = 'cuota_sindical', o.id_talonario = @tal_cuota
 WHERE o.clase = 'fiscalizacion' AND @tal_cuota IS NOT NULL;

UPDATE ingreso_ordenes_detalle d
  JOIN ingreso_ordenes o ON o.id = d.id_orden
  JOIN tmp_cobros_fisca_a_cuota x ON x.nro_orden = o.nro_orden
  LEFT JOIN p_empresas e ON e.CUIT = x.cuit
   SET d.id_motivo_ingreso = @motivo,
       d.descripcion = LEFT(CONCAT('CUOTA SINDICAL ', LEFT(x.periodo, 4), '-', RIGHT(x.periodo, 2),
                                   IF(e.razon_social IS NULL, '', CONCAT(' · ', TRIM(e.razon_social))),
                                   ' (CUIT ', x.cuit, ')'), 200)
 WHERE @motivo IS NOT NULL;

-- 4. Cómo quedó: cuota_sindical, X 0091 con el número del cobro y CUOTA SINDICAL.
SELECT o.nro_orden, o.clase, t.letra, t.punto_de_venta, o.nro_recibo,
       mi.descripcion AS motivo, d.descripcion, d.periodo, d.cuit
  FROM tmp_cobros_fisca_a_cuota x
  JOIN ingreso_ordenes o ON o.nro_orden = x.nro_orden
  JOIN ingreso_ordenes_detalle d ON d.id_orden = o.id
  LEFT JOIN c_talonario t ON t.id = o.id_talonario
  LEFT JOIN c_motivos_de_ingreso mi ON mi.id = d.id_motivo_ingreso;

-- Si está bien:  COMMIT;
-- Si no:         ROLLBACK;
