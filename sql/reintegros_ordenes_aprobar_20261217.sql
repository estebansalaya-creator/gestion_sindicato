-- =============================================================================
-- Órdenes de pago de reintegros del 17/12/2026 en borrador → aprobadas (pedido del 17/12/2026)
--
-- Desde hoy, la orden de reintegro que genera un aprobador de pagos sale aprobada
-- (pagos_datos.aprobar_al_crear). Las que se generaron hoy antes del cambio quedaron en
-- borrador: este script las aprueba como lo hace la pantalla, abriendo cada nivel de
-- aprobación configurado y firmándolo. Firma quien generó la orden si es aprobador de
-- ese nivel; si no, el primer aprobador activo del nivel. Queda la nota en la firma.
--
-- Solo órdenes de clase reintegro, en borrador, con fecha 17/12/2026.
-- Se corre a mano en la base sindicato (Railway). Primero mirar el paso 1.
-- =============================================================================

USE sindicato;

-- 1) Las órdenes y los niveles que hay configurados
SELECT o.id, o.nro_orden, o.fecha, o.importe_total, u.nombre AS genero, o.observaciones
  FROM pago_ordenes o LEFT JOIN s_usuarios u ON u.id = o.id_usuario_creacion
 WHERE o.clase = 'reintegro' AND o.estado = 'borrador' AND o.fecha = '2026-12-17'
 ORDER BY o.id;

SELECT c.nivel, u.nombre AS aprobador FROM pago_config_aprobadores c
  JOIN s_usuarios u ON u.id = c.id_usuario WHERE c.activo = 1 ORDER BY c.nivel, c.id_usuario;

-- 2) Aprobarlas
START TRANSACTION;

DROP TEMPORARY TABLE IF EXISTS tmp_ord_aprobar;
CREATE TEMPORARY TABLE tmp_ord_aprobar AS
SELECT o.id, o.id_usuario_creacion
  FROM pago_ordenes o
 WHERE o.clase = 'reintegro' AND o.estado = 'borrador' AND o.fecha = '2026-12-17'
   AND EXISTS (SELECT 1 FROM pago_config_aprobadores WHERE activo = 1);

DROP TEMPORARY TABLE IF EXISTS tmp_niveles;
CREATE TEMPORARY TABLE tmp_niveles AS
SELECT nivel, MIN(id_usuario) AS primero FROM pago_config_aprobadores WHERE activo = 1 GROUP BY nivel;

DELETE ap FROM pago_ordenes_aprobacion ap JOIN tmp_ord_aprobar t ON t.id = ap.id_orden;

INSERT INTO pago_ordenes_aprobacion (id_orden, nivel, estado, id_usuario, fecha, observaciones)
SELECT t.id, n.nivel, 'aprobado',
       IF(EXISTS (SELECT 1 FROM pago_config_aprobadores c WHERE c.activo = 1 AND c.nivel = n.nivel
                     AND c.id_usuario = t.id_usuario_creacion), t.id_usuario_creacion, n.primero),
       NOW(), 'Aprobada por script: órdenes de reintegro del 17/12/2026 que quedaron en borrador.'
  FROM tmp_ord_aprobar t CROSS JOIN tmp_niveles n;

-- (una tabla temporal no se puede leer dos veces en la misma sentencia: va a una variable)
SET @niveles := (SELECT COUNT(*) FROM tmp_niveles);
UPDATE pago_ordenes o JOIN tmp_ord_aprobar t ON t.id = o.id
   SET o.estado = 'aprobada', o.niveles_requeridos = @niveles, o.niveles_aprobados = @niveles;

SELECT COUNT(*) AS aprobadas FROM pago_ordenes o JOIN tmp_ord_aprobar t ON t.id = o.id WHERE o.estado = 'aprobada';

COMMIT;
DROP TEMPORARY TABLE IF EXISTS tmp_ord_aprobar;
DROP TEMPORARY TABLE IF EXISTS tmp_niveles;
