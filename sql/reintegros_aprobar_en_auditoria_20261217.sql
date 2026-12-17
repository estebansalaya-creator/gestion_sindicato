-- =============================================================================
-- Reintegros: aprobar las solicitudes que quedaron en auditoría (pedido del 17/12/2026)
--
-- Desde hoy, quien tiene la Auditoría de Reintegros aprueba al cargar. Lo cargado antes
-- que está «en_auditoria» se aprueba acá, como lo hace la pantalla con «Guardar y
-- aprobar»: cada renglón por lo solicitado (o por lo que ya tenga aprobado), la
-- solicitud por la suma, con fecha de hoy y como auditor quien la cargó. Las que no
-- tienen comprobantes adjuntos llevan la misma nota que pone la pantalla.
--
-- No toca borradores, aprobadas, rechazadas, anuladas ni las que tienen orden.
-- Se corre a mano en la base sindicato (Railway). Primero mirar el paso 1.
-- =============================================================================

USE sindicato;

-- 1) Lo que se va a aprobar
SELECT r.id, r.nro_solicitud, r.fecha_solicitud, t.apellido_nombres AS titular,
       r.importe_solicitado, u.nombre AS cargo,
       (SELECT COUNT(*) FROM c_reintegro_afiliados_detalle d
          JOIN c_reintegro_afiliados_detalle_adjunto ad ON ad.id_detalle = d.id
         WHERE d.id_reintegro = r.id) AS comprobantes
  FROM c_reintegro_afiliados r
  JOIN p_afiliados t   ON t.id_afiliado = r.id_afiliado
  LEFT JOIN s_usuarios u ON u.id = r.id_usuario_solicitud
 WHERE r.estado = 'en_auditoria' AND r.id_orden_pago IS NULL
 ORDER BY r.fecha_solicitud, r.id;

-- 2) Aprobarlas
START TRANSACTION;

DROP TEMPORARY TABLE IF EXISTS tmp_reint_aprobar;
CREATE TEMPORARY TABLE tmp_reint_aprobar AS
SELECT r.id,
       (SELECT COUNT(*) FROM c_reintegro_afiliados_detalle d
          JOIN c_reintegro_afiliados_detalle_adjunto ad ON ad.id_detalle = d.id
         WHERE d.id_reintegro = r.id) = 0 AS sin_doc
  FROM c_reintegro_afiliados r
 WHERE r.estado = 'en_auditoria' AND r.id_orden_pago IS NULL
   AND EXISTS (SELECT 1 FROM c_reintegro_afiliados_detalle d WHERE d.id_reintegro = r.id);

UPDATE c_reintegro_afiliados_detalle d
  JOIN tmp_reint_aprobar a ON a.id = d.id_reintegro
   SET d.importe_aprobado = COALESCE(d.importe_aprobado, d.importe_solicitado);

UPDATE c_reintegro_afiliados r
  JOIN tmp_reint_aprobar a ON a.id = r.id
  JOIN (SELECT id_reintegro, SUM(importe_aprobado) AS total
          FROM c_reintegro_afiliados_detalle GROUP BY id_reintegro) s ON s.id_reintegro = r.id
   SET r.estado = 'aprobada',
       r.importe_aprobado = s.total,
       r.fecha_auditoria = CURDATE(),  r.id_usuario_auditoria = r.id_usuario_solicitud,
       r.fecha_aprobacion = CURDATE(), r.id_usuario_aprobacion = r.id_usuario_solicitud,
       r.observaciones = LEFT(CONCAT_WS(' | ', NULLIF(TRIM(r.observaciones), ''),
                              IF(a.sin_doc, 'Auditada sin documentación de respaldo adjunta.', NULL),
                              'Aprobada al pasar la carga a aprobación directa (17/12/2026).'), 500)
 WHERE s.total > 0;

-- Cuántas quedaron aprobadas (tiene que ser la cantidad del paso 1, salvo las de total cero)
SELECT COUNT(*) AS aprobadas FROM c_reintegro_afiliados r JOIN tmp_reint_aprobar a ON a.id = r.id
 WHERE r.estado = 'aprobada';

COMMIT;
DROP TEMPORARY TABLE IF EXISTS tmp_reint_aprobar;
