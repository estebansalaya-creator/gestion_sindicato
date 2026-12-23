-- Tesorería › Panel de Ingresos — 23/12/2026
--
-- Lo percibido por mes, concepto, cuenta y empleador (tesoreria_ingresos.py). Sin tablas nuevas: solo la
-- opción de menú 79, después del Panel de Control. Se la da a quien hoy tiene el Panel de Control (61);
-- después se ajusta en Permisos por Usuario.
--
-- Correrlo ENTERO: en DBeaver, «Ejecutar script» (Alt+X). Idempotente. El menú se lee al iniciar sesión:
-- salir y volver a entrar.

USE sindicato;
SET NAMES utf8mb4;

INSERT INTO s_menu (id, padre_id, nombre, url, icono_svg, orden, nivel, activo) VALUES
  (79, 60, 'Panel de Ingresos', '/tesoreria/ingresos', NULL, 1, 2, 1)
ON DUPLICATE KEY UPDATE nombre = VALUES(nombre), url = VALUES(url), padre_id = VALUES(padre_id),
  orden = VALUES(orden), nivel = VALUES(nivel), activo = 1;

-- El mismo ícono que Recibos Emitidos.
UPDATE s_menu m JOIN (SELECT icono_svg FROM s_menu WHERE id = 76) r
   SET m.icono_svg = r.icono_svg
 WHERE m.id = 79 AND m.icono_svg IS NULL;

INSERT IGNORE INTO s_menu_usuario (usuario_id, menu_id)
SELECT usuario_id, 79 FROM s_menu_usuario WHERE menu_id = 61;

-- Verificación
SELECT m.id, m.nombre, m.url, (SELECT COUNT(*) FROM s_menu_usuario mu WHERE mu.menu_id = m.id) AS usuarios
  FROM s_menu m WHERE m.id = 79;
