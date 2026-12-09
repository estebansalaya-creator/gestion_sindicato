-- Tesorería → Valores de Terceros y Cheques Emitidos — 09/12/2026
--
-- Pedido: «en tesorería agregar valores de terceros y cheques emitidos como en gestion_adm».
--
--   77  Valores de Terceros   /tesoreria/valores            (valores_terceros.py)
--   78  Cheques Emitidos      /tesoreria/cheques_emitidos   (cheques_emitidos.py)
--
-- Van después del Subdiario (orden 8), pegadas: una es lo que entra en cheques y la otra lo que sale.
-- No hace falta ninguna tabla nueva: usan c_valores_de_terceros (+ _movimientos),
-- c_debitos_creditos_bancarios y la conciliación, que ya están.
--
-- A quién: los permisos son por usuario (s_menu_usuario, roles_sin_menu_20261122.sql). Se les da a
-- quienes hoy tienen el Subdiario de Cuentas de Fondos (65). Después se ajusta en Administración ›
-- Permisos por Usuario.
--
-- Las dos opciones se insertan con su id solo si está libre; si no, toman el siguiente. Todo lo demás
-- busca por la URL, así que se puede correr en la base de Railway y en la de localhost aunque los ids
-- no coincidan.
--
-- CORRERLO DESPUÉS DE DESPLEGAR EL CÓDIGO (si la opción aparece antes que la ruta, da 404).
-- Correrlo ENTERO: en DBeaver, «Ejecutar script» (Alt+X). Va en las DOS bases si demo-sindicato
-- despliega el mismo repositorio. Idempotente. Los permisos se releen solos en un minuto.

USE sindicato;
SET NAMES utf8mb4;

INSERT INTO s_menu (id, padre_id, nombre, url, icono_svg, orden, nivel, activo)
SELECT IF(x.id_ocupado, NULL, 77), 60, 'Valores de Terceros', '/tesoreria/valores', NULL, 9, 2, 1
  FROM (SELECT MAX(id = 77) AS id_ocupado, MAX(url = '/tesoreria/valores') AS ya_esta FROM s_menu) x
 WHERE NOT COALESCE(x.ya_esta, 0);

INSERT INTO s_menu (id, padre_id, nombre, url, icono_svg, orden, nivel, activo)
SELECT IF(x.id_ocupado, NULL, 78), 60, 'Cheques Emitidos', '/tesoreria/cheques_emitidos', NULL, 10, 2, 1
  FROM (SELECT MAX(id = 78) AS id_ocupado, MAX(url = '/tesoreria/cheques_emitidos') AS ya_esta FROM s_menu) x
 WHERE NOT COALESCE(x.ya_esta, 0);

-- Si ya estaban (otra corrida), quedan en su lugar y activas.
UPDATE s_menu SET padre_id = 60, nivel = 2, activo = 1, orden = 9  WHERE url = '/tesoreria/valores';
UPDATE s_menu SET padre_id = 60, nivel = 2, activo = 1, orden = 10 WHERE url = '/tesoreria/cheques_emitidos';

-- Íconos: el de Depósitos Bancarios para los valores, el de Extracciones para los cheques (solo si no tienen).
UPDATE s_menu m JOIN (SELECT icono_svg FROM (SELECT icono_svg, url FROM s_menu) y
                        WHERE y.url = '/tesoreria/movimientos/nuevo/deposito' LIMIT 1) r
   SET m.icono_svg = r.icono_svg
 WHERE m.url = '/tesoreria/valores' AND m.icono_svg IS NULL;
UPDATE s_menu m JOIN (SELECT icono_svg FROM (SELECT icono_svg, url FROM s_menu) y
                        WHERE y.url = '/tesoreria/movimientos/nuevo/extraccion' LIMIT 1) r
   SET m.icono_svg = r.icono_svg
 WHERE m.url = '/tesoreria/cheques_emitidos' AND m.icono_svg IS NULL;

-- A quien tiene el Subdiario.
INSERT IGNORE INTO s_menu_usuario (usuario_id, menu_id)
SELECT mu.usuario_id, n.id
  FROM s_menu_usuario mu
  JOIN s_menu sub ON sub.id = mu.menu_id AND sub.url = '/tesoreria/movimientos'
  JOIN s_menu n   ON n.url IN ('/tesoreria/valores', '/tesoreria/cheques_emitidos');

-- Verificación: las opciones de Tesorería y cuántos usuarios tienen cada una.
SELECT m.id, m.nombre, m.url, m.orden,
       (SELECT COUNT(*) FROM s_menu_usuario mu WHERE mu.menu_id = m.id) AS usuarios
  FROM s_menu m WHERE m.padre_id = 60 ORDER BY m.orden, m.id;
