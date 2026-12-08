-- Contabilidad: el resto del módulo de gestion_adm — 08/12/2026
--
-- Pedido: «copiar módulo [contabilidad de gestion_adm] pero no importar asientos de ningún lado todavía».
-- Las pantallas nuevas (contabilidad_informes.py, contabilidad_anulaciones.py, contabilidad_ajustes.py)
-- usan tablas que ya están en la base (vinieron de contable con CREATE TABLE ... LIKE): c_balance_general,
-- c_cierres, c_indices_inflacion(_periodos), c_asientos_automaticos(_lineas) y las columnas de anulación
-- de c_asientos. No hace falta ninguna tabla nueva: este script solo agrega las opciones de menú.
--
--   95  Libro Mayor                /contabilidad/mayor               (ya estaba en el menú, sin pantalla)
--   96  Balance de Sumas y Saldos  /contabilidad/sumas_saldos
--   97  Estado de Resultados       /contabilidad/estado_resultados
--   98  Balance General            /contabilidad/balance_general
--   99  Anulaciones                /contabilidad/anulaciones
--  110  Asientos Automáticos       /contabilidad/automaticos
--  111  Índices de Inflación       /contabilidad/indices
--  112  RECPAM                     /contabilidad/recpam
--
-- A quién: los permisos son por usuario (s_menu_usuario, roles_sin_menu_20261122.sql). Los informes
-- (95 a 98) a quien hoy tiene el Libro Diario (94); Anulaciones, Asientos Automáticos, Índices y RECPAM
-- a quien tiene la carga de Asientos (93). Después se ajusta en Administración › Permisos por Usuario.
--
-- Correrlo ENTERO: en DBeaver, «Ejecutar script» (Alt+X). Va en las DOS bases si demo-sindicato
-- despliega el mismo repositorio. Idempotente. Los permisos se releen solos en un minuto.

USE sindicato;
SET NAMES utf8mb4;   -- los acentos de «Índices» y «Automáticos», también desde la consola de mysql

INSERT INTO s_menu (id, padre_id, nombre, url, icono_svg, orden, nivel, activo) VALUES
  ( 95, 90, 'Libro Mayor',               '/contabilidad/mayor',             NULL,  5, 2, 1),
  ( 96, 90, 'Balance de Sumas y Saldos', '/contabilidad/sumas_saldos',      NULL,  6, 2, 1),
  ( 97, 90, 'Estado de Resultados',      '/contabilidad/estado_resultados', NULL,  7, 2, 1),
  ( 98, 90, 'Balance General',           '/contabilidad/balance_general',   NULL,  8, 2, 1),
  ( 99, 90, 'Anulaciones',               '/contabilidad/anulaciones',       NULL,  9, 2, 1),
  (110, 90, 'Asientos Automáticos',      '/contabilidad/automaticos',       NULL, 10, 2, 1),
  (111, 90, 'Índices de Inflación',      '/contabilidad/indices',           NULL, 11, 2, 1),
  (112, 90, 'RECPAM',                    '/contabilidad/recpam',            NULL, 12, 2, 1)
ON DUPLICATE KEY UPDATE nombre = VALUES(nombre), url = VALUES(url), padre_id = VALUES(padre_id),
  orden = VALUES(orden), nivel = VALUES(nivel), activo = 1;

-- Íconos: los informes, el del Libro Diario; el resto, el de Asientos (solo si no tienen uno).
UPDATE s_menu m JOIN (SELECT icono_svg FROM s_menu WHERE id = 94) r
   SET m.icono_svg = r.icono_svg
 WHERE m.id IN (95, 96, 97, 98) AND m.icono_svg IS NULL;
UPDATE s_menu m JOIN (SELECT icono_svg FROM s_menu WHERE id = 93) r
   SET m.icono_svg = r.icono_svg
 WHERE m.id IN (99, 110, 111, 112) AND m.icono_svg IS NULL;

INSERT IGNORE INTO s_menu_usuario (usuario_id, menu_id)
SELECT mu.usuario_id, n.id
  FROM s_menu_usuario mu
  JOIN (SELECT 95 AS id UNION SELECT 96 UNION SELECT 97 UNION SELECT 98) n
 WHERE mu.menu_id = 94;

INSERT IGNORE INTO s_menu_usuario (usuario_id, menu_id)
SELECT mu.usuario_id, n.id
  FROM s_menu_usuario mu
  JOIN (SELECT 99 AS id UNION SELECT 110 UNION SELECT 111 UNION SELECT 112) n
 WHERE mu.menu_id = 93;

-- Verificación: las opciones de Contabilidad y cuántos usuarios tienen cada una.
SELECT m.id, m.nombre, m.url, m.orden,
       (SELECT COUNT(*) FROM s_menu_usuario mu WHERE mu.menu_id = m.id) AS usuarios
  FROM s_menu m WHERE m.padre_id = 90 ORDER BY m.orden;
