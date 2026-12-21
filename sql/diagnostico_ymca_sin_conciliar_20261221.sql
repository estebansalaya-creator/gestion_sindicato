-- ─────────────────────────────────────────────────────────────────────────────
-- Diagnóstico, SOLO LECTURA (21/12/2026): las transferencias de diciembre de la
-- cuota YMCA que en la conciliación 2 siguen pendientes. ¿Tienen recibo? ¿De qué
-- renglón del extracto salió? ¿Hay dos renglones iguales del extracto (el mismo
-- movimiento importado dos veces)?
-- Se corre en la base sindicato (Railway). No cambia nada.
-- ─────────────────────────────────────────────────────────────────────────────

USE sindicato;

-- 1. La conciliación 2: cuenta y fechas.
SELECT id, id_cuenta, periodo, fecha_desde, fecha_hasta, estado FROM conciliacion_header WHERE id = 2;

-- 2. Cada acreditación de diciembre de esa cuenta por un múltiplo de 27.000, con su recibo
--    (si lo hay, por id_extracto_origen) y si está conciliada.
SELECT e.id AS id_extracto, e.fecham, e.ref_nro, e.concepto, e.cuit, e.credito, e.origen,
       (SELECT GROUP_CONCAT(DISTINCT CONCAT(o.nro_orden, ' ', o.clase, ' ', o.estado))
          FROM ingreso_ordenes_detalle d JOIN ingreso_ordenes o ON o.id = d.id_orden
         WHERE d.id_extracto_origen = e.id) AS recibo,
       (SELECT GROUP_CONCAT(ci.estado) FROM conciliacion_items ci WHERE ci.id_extracto = e.id) AS en_conciliacion,
       (SELECT COUNT(*) FROM c_extractos_bancarios e2
         WHERE e2.c_cuentas_de_fondos_id = e.c_cuentas_de_fondos_id AND e2.id <> e.id
           AND e2.fecham = e.fecham AND e2.credito = e.credito
           AND COALESCE(e2.cuit, '') = COALESCE(e.cuit, '')) AS iguales_en_otro_renglon
  FROM c_extractos_bancarios e
 WHERE e.c_cuentas_de_fondos_id = (SELECT id_cuenta FROM conciliacion_header WHERE id = 2)
   AND e.fecham >= '2026-12-01' AND e.credito > 0 AND MOD(e.credito, 27000) = 0
 ORDER BY e.fecham, e.id;

-- 3. Los recibos a afiliados de diciembre: de qué cuenta y de qué renglón del extracto salieron.
SELECT o.id, o.nro_orden, o.fecha, o.id_cuenta, o.importe_total, o.cuil_afiliado, o.estado,
       (SELECT MIN(d.id_extracto_origen) FROM ingreso_ordenes_detalle d WHERE d.id_orden = o.id) AS id_extracto_origen
  FROM ingreso_ordenes o
 WHERE o.clase = 'afiliado' AND o.fecha >= '2026-12-01'
 ORDER BY o.fecha, o.id;
