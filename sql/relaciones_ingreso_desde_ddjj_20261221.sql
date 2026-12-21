-- =============================================================================
-- relaciones_ingreso_desde_ddjj_20261221.sql — Ingreso de la relación laboral
-- desde la DDJJ de OSEDA, para las que no lo tienen
-- =============================================================================
--
-- Pedido del 21/12/2026: «actualicemos fecha de alta el 01 del período de la
-- DDJJ para los que no tienen». Las relaciones que vinieron de AEDA sin fecha de
-- ingreso (`fecha_inicio` NULL) y que antiguedad_ddjj.py fechó por la DDJJ
-- (`antiguedad_origen = 'ddjj'`) toman como ingreso esa fecha: el día 1 del
-- primer período del tramo de DDJJ de ESE empleador (`fecha_antiguedad`, que ya
-- es el 1.° del mes).
--
-- - `fecha_antiguedad` y su origen no se tocan: la antigüedad da lo mismo.
-- - No se completa si con esa fecha la relación se superpone con otra del mismo
--   afiliado y el mismo empleador (la regla de la ficha): queda en el listado
--   final como «se superpone», para verla a mano.
-- - Cada relación completada deja su renglón en la auditoría del afiliado
--   (p_afiliados_movimientos, campo «Relación laboral»).
-- - «≥» (antiguedad_al_menos = 1): la DDJJ empieza en 1996-07, el primer
--   período que hay; el ingreso puede ser anterior. Se completa igual y lo dice
--   la auditoría.
--
-- Primero se puede correr solo el SELECT de «Vista previa». Para grabar, correr
-- ENTERO (DBeaver: «Ejecutar script», Alt+X). Idempotente: una segunda corrida
-- no encuentra nada.

USE sindicato;
SET NAMES utf8mb4;

-- ── Vista previa ─────────────────────────────────────────────────────────────
SELECT r.id_relacion, r.cuil, a.apellido_nombres, r.cuit_empleador, e.razon_social,
       r.estado, r.fecha_fin, r.fecha_antiguedad AS ingreso_nuevo, r.antiguedad_al_menos
  FROM p_relaciones_laborales r
  JOIN p_afiliados a ON a.cuil = r.cuil
  LEFT JOIN p_empresas e ON e.CUIT = CAST(REPLACE(r.cuit_empleador, '-', '') AS UNSIGNED)
 WHERE r.fecha_inicio IS NULL AND r.fecha_antiguedad IS NOT NULL AND r.antiguedad_origen = 'ddjj'
 ORDER BY a.apellido_nombres;

-- ── Lo que se completa ───────────────────────────────────────────────────────
DROP TEMPORARY TABLE IF EXISTS tmp_ingreso_ddjj;
CREATE TEMPORARY TABLE tmp_ingreso_ddjj AS
SELECT r.id_relacion, r.cuil, r.cuit_empleador, r.fecha_fin, r.fecha_antiguedad AS ingreso,
       r.antiguedad_al_menos, e.razon_social,
       (SELECT a.id_afiliado FROM p_afiliados a WHERE a.cuil = r.cuil ORDER BY a.id_afiliado LIMIT 1) AS id_afiliado,
       EXISTS (SELECT 1 FROM p_relaciones_laborales o
                WHERE o.cuil = r.cuil AND o.id_relacion <> r.id_relacion
                  AND REPLACE(o.cuit_empleador, '-', '') = REPLACE(r.cuit_empleador, '-', '')
                  AND (o.fecha_fin IS NULL OR o.fecha_fin >= r.fecha_antiguedad)
                  AND (r.fecha_fin IS NULL OR o.fecha_inicio IS NULL OR o.fecha_inicio <= r.fecha_fin)) AS se_superpone
  FROM p_relaciones_laborales r
  LEFT JOIN p_empresas e ON e.CUIT = CAST(REPLACE(r.cuit_empleador, '-', '') AS UNSIGNED)
 WHERE r.fecha_inicio IS NULL AND r.fecha_antiguedad IS NOT NULL AND r.antiguedad_origen = 'ddjj'
   AND (r.fecha_fin IS NULL OR r.fecha_fin >= r.fecha_antiguedad);

START TRANSACTION;

INSERT INTO p_afiliados_movimientos
    (id_afiliado, cuil, tipo_movimiento, origen, origen_ref, campo, campo_label,
     valor_anterior, valor_actual, usuario, observaciones)
SELECT t.id_afiliado, t.cuil, 'MODIFICACION', 'SISTEMA', 'sql/relaciones_ingreso_desde_ddjj_20261221.sql',
       'relacion_laboral', 'Relación laboral',
       LEFT(CONCAT(t.cuit_empleador, ' ', IFNULL(t.razon_social, '(no está en el padrón)'), ' · desde ?',
                   IF(t.fecha_fin IS NULL, '', CONCAT(' · hasta ', DATE_FORMAT(t.fecha_fin, '%d/%m/%Y')))), 255),
       LEFT(CONCAT(t.cuit_empleador, ' ', IFNULL(t.razon_social, '(no está en el padrón)'), ' · desde ',
                   DATE_FORMAT(t.ingreso, '%d/%m/%Y'),
                   IF(t.fecha_fin IS NULL, '', CONCAT(' · hasta ', DATE_FORMAT(t.fecha_fin, '%d/%m/%Y')))), 255),
       'script',
       IF(t.antiguedad_al_menos = 1,
          'Ingreso = 1.° del primer período de su DDJJ de OSEDA con este empleador (la DDJJ empieza en 1996-07: puede ser anterior)',
          'Ingreso = 1.° del primer período de su DDJJ de OSEDA con este empleador')
  FROM tmp_ingreso_ddjj t
 WHERE t.se_superpone = 0 AND t.id_afiliado IS NOT NULL;

UPDATE p_relaciones_laborales r
  JOIN tmp_ingreso_ddjj t ON t.id_relacion = r.id_relacion
   SET r.fecha_inicio = t.ingreso
 WHERE t.se_superpone = 0 AND r.fecha_inicio IS NULL;

COMMIT;

-- ── Resultado ────────────────────────────────────────────────────────────────
SELECT IF(t.se_superpone, 'NO: se superpone con otra relación', 'completada') AS resultado,
       t.cuil, t.cuit_empleador, t.razon_social, t.ingreso, t.fecha_fin, t.antiguedad_al_menos
  FROM tmp_ingreso_ddjj t
 ORDER BY t.se_superpone DESC, t.razon_social, t.cuil;

SELECT SUM(se_superpone = 0) AS completadas, SUM(se_superpone = 1) AS se_superponen FROM tmp_ingreso_ddjj;

DROP TEMPORARY TABLE IF EXISTS tmp_ingreso_ddjj;
