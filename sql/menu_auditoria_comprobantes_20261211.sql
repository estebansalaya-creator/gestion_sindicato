-- Proveedores → Auditoría de Comprobantes — 11/12/2026
--
-- Pedido: «me falta la opción de auditoría de comprobantes para que pase a la cuenta corriente del
-- proveedor». La pantalla es /comprobantes/auditoria (comprobantes_auditoria.py): aprueba la
-- liquidación abierta que deja la carga y recién ahí el comprobante es deuda. Tener esta opción es
-- además lo que habilita, en la Carga de Comprobantes, «Auditar y liquidar al guardar».
--
--   37  Auditoría de Comprobantes   /comprobantes/auditoria
--
-- Va entre Comprobantes ARCA (3) y Cuenta Corriente (5). No hace falta ninguna tabla nueva.
--
-- A quién: los permisos son por usuario (s_menu_usuario). Se les da a quienes hoy tienen la
-- Aplicación de Comprobantes (36), que es la tarea contable de proveedores; después se ajusta en
-- Administración › Permisos por Usuario.
--
-- El id 37 solo si está libre; si no, el siguiente. Todo lo demás busca por la URL, así que se puede
-- correr en la base de Railway y en la local aunque los ids no coincidan.
--
-- CORRERLO DESPUÉS DE DESPLEGAR EL CÓDIGO (si la opción aparece antes que la ruta, da 404).
-- Correrlo ENTERO: en DBeaver, «Ejecutar script» (Alt+X). Idempotente. Los permisos se releen solos
-- en un minuto.

USE sindicato;
SET NAMES utf8mb4;

INSERT INTO s_menu (id, padre_id, nombre, url, icono_svg, orden, nivel, activo)
SELECT IF(x.id_ocupado, NULL, 37), 30, 'Auditoría de Comprobantes', '/comprobantes/auditoria', NULL, 4, 2, 1
  FROM (SELECT MAX(id = 37) AS id_ocupado, MAX(url = '/comprobantes/auditoria') AS ya_esta FROM s_menu) x
 WHERE NOT COALESCE(x.ya_esta, 0);

UPDATE s_menu SET padre_id = 30, nivel = 2, activo = 1, orden = 4 WHERE url = '/comprobantes/auditoria';

-- El ícono, el de la Auditoría de Reintegros (solo si no tiene).
UPDATE s_menu m JOIN (SELECT icono_svg FROM (SELECT icono_svg, url FROM s_menu) y
                        WHERE y.url = '/reintegros/auditoria' LIMIT 1) r
   SET m.icono_svg = r.icono_svg
 WHERE m.url = '/comprobantes/auditoria' AND m.icono_svg IS NULL;

-- A quien tiene la Aplicación de Comprobantes.
INSERT IGNORE INTO s_menu_usuario (usuario_id, menu_id)
SELECT mu.usuario_id, n.id
  FROM s_menu_usuario mu
  JOIN s_menu ap ON ap.id = mu.menu_id AND ap.url = '/proveedores/cc/aplicaciones'
  JOIN s_menu n  ON n.url = '/comprobantes/auditoria';

-- Verificación: las opciones de Proveedores y cuántos usuarios tienen cada una.
SELECT m.id, m.nombre, m.url, m.orden,
       (SELECT COUNT(*) FROM s_menu_usuario mu WHERE mu.menu_id = m.id) AS usuarios
  FROM s_menu m WHERE m.padre_id = 30 ORDER BY m.orden, m.id;
