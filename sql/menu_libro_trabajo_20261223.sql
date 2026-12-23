-- Contabilidad › Libro de trabajo — 23/12/2026
--
-- Los asientos que generarían los pagos (contabilidad_libro_trabajo.py). Sin tablas nuevas: solo la opción
-- de menú 113. Se la da a quien hoy tiene el Libro Diario (94); después se ajusta en Permisos por Usuario.
--
-- Correrlo ENTERO: en DBeaver, «Ejecutar script» (Alt+X). Idempotente.

USE sindicato;
SET NAMES utf8mb4;

INSERT INTO s_menu (id, padre_id, nombre, url, icono_svg, orden, nivel, activo) VALUES
  (113, 90, 'Libro de trabajo', '/contabilidad/libro_trabajo', NULL, 13, 2, 1)
ON DUPLICATE KEY UPDATE nombre = VALUES(nombre), url = VALUES(url), padre_id = VALUES(padre_id),
  orden = VALUES(orden), nivel = VALUES(nivel), activo = 1;

UPDATE s_menu m JOIN (SELECT icono_svg FROM s_menu WHERE id = 94) r
   SET m.icono_svg = r.icono_svg
 WHERE m.id = 113 AND m.icono_svg IS NULL;

INSERT IGNORE INTO s_menu_usuario (usuario_id, menu_id)
SELECT usuario_id, 113 FROM s_menu_usuario WHERE menu_id = 94;

-- Verificación
SELECT m.id, m.nombre, m.url, (SELECT COUNT(*) FROM s_menu_usuario mu WHERE mu.menu_id = m.id) AS usuarios
  FROM s_menu m WHERE m.id = 113;
