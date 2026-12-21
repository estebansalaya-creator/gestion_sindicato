-- ─────────────────────────────────────────────────────────────────────────────
-- Cheques en cartera de recibos anulados (21/12/2026).
--
-- Tesorería › Anulaciones saca de la cartera los cheques que entraron con la
-- orden de ingreso que se anula. importar_aeda_fondos.py, al anular un cobro que
-- AEDA anuló o borró, no lo hacía: el cheque quedaba «en cartera» con el recibo
-- anulado. El importador ya lo hace; este script corrige los que quedaron.
--
-- Se corre en la base sindicato (Railway). Primero los SELECT de control; el
-- COMMIT está comentado: revisar y descomentar.
-- ─────────────────────────────────────────────────────────────────────────────

USE sindicato;

-- 1. Los cheques en cartera que entraron con una orden de ingreso anulada.
DROP TEMPORARY TABLE IF EXISTS tmp_valores_anular;
CREATE TEMPORARY TABLE tmp_valores_anular AS
SELECT v.id AS id_valor, v.nro_cheque, v.importe, v.razon_social_librador, v.observaciones,
       o.id AS id_ingreso, COALESCE(o.id_usuario_anulacion, m.id_usuario) AS id_usuario, o.nro_orden, o.nro_recibo, o.fecha, o.fecha_anulacion, o.motivo_anulacion
  FROM c_valores_de_terceros v
  JOIN c_valores_de_terceros_movimientos m ON m.id_valor = v.id AND m.estado_anterior IS NULL
  JOIN ingreso_ordenes o ON o.id = m.id_ingreso AND o.estado = 'anulado'
 WHERE v.estado = 'en_cartera';

SELECT * FROM tmp_valores_anular ORDER BY fecha, id_valor;
SELECT COUNT(*) AS cheques, SUM(importe) AS total FROM tmp_valores_anular;

-- 2. Para revisar aparte: cheques en cartera sin orden de ingreso de entrada
--    (vinieron de AEDA sin su cobro). No se tocan.
SELECT v.id, v.nro_cheque, v.importe, v.fecha_vencimiento, v.razon_social_librador, v.observaciones
  FROM c_valores_de_terceros v
 WHERE v.estado = 'en_cartera'
   AND NOT EXISTS (SELECT 1 FROM c_valores_de_terceros_movimientos m
                    WHERE m.id_valor = v.id AND m.id_ingreso IS NOT NULL)
 ORDER BY v.fecha_vencimiento;

-- 3. Salen de la cartera, con su movimiento (lo mismo que Tesorería › Anulaciones).
START TRANSACTION;

INSERT INTO c_valores_de_terceros_movimientos (id_valor, estado_anterior, estado_nuevo, motivo, id_ingreso, id_usuario)
SELECT t.id_valor, 'en_cartera', 'anulado',
       LEFT(CONCAT('Anulación de la orden ', t.nro_orden, ' (corrección del 21/12/2026)',
                   IFNULL(CONCAT(': ', t.motivo_anulacion), '')), 200),
       t.id_ingreso, t.id_usuario
  FROM tmp_valores_anular t;

UPDATE c_valores_de_terceros v JOIN tmp_valores_anular t ON t.id_valor = v.id
   SET v.estado = 'anulado', v.actualizado = NOW()
 WHERE v.estado = 'en_cartera';

-- Control: tiene que dar 0.
SELECT COUNT(*) AS quedan_en_cartera
  FROM c_valores_de_terceros v
  JOIN c_valores_de_terceros_movimientos m ON m.id_valor = v.id AND m.estado_anterior IS NULL
  JOIN ingreso_ordenes o ON o.id = m.id_ingreso AND o.estado = 'anulado'
 WHERE v.estado = 'en_cartera';

-- COMMIT;
-- ROLLBACK;
