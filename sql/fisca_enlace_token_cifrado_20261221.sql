-- ─────────────────────────────────────────────────────────────────────────────
-- El enlace de la empresa se puede volver a ver y mandar (pedido del 21/12/2026).
--
-- Hasta ahora de fisca_enlace_empresa se guardaba solo el SHA-256 del token: el
-- enlace se veía una vez, al generarlo. Con esta columna se guarda además el
-- token cifrado con SIND_FERNET_KEY (la misma clave del correo saliente; tiene
-- que ser la misma en el IIS local y en Railway), y la solapa «Cuota sindical»
-- del empleador y la ficha de la liquidación muestran el enlace vigente con
-- «Copiar» y «Enviar por mail».
--
-- Los enlaces generados antes no tienen el token: para verlos hay que generar
-- uno nuevo. Sin esta columna la app sigue como antes.
--
-- Se corre en la base sindicato (Railway). No borra ni cambia datos.
-- ─────────────────────────────────────────────────────────────────────────────

USE sindicato;

SET @hay := (SELECT COUNT(*) FROM information_schema.COLUMNS
              WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'fisca_enlace_empresa' AND COLUMN_NAME = 'token_cifrado');
SET @sql := IF(@hay = 0,
  "ALTER TABLE fisca_enlace_empresa ADD COLUMN token_cifrado VARBINARY(255) NULL
     COMMENT 'El token cifrado con SIND_FERNET_KEY, para volver a mostrar el enlace (21/12/2026)' AFTER pista",
  'SELECT ''token_cifrado ya existía'' AS aviso');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

-- Control
SELECT COLUMN_NAME, COLUMN_TYPE FROM information_schema.COLUMNS
 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'fisca_enlace_empresa' AND COLUMN_NAME = 'token_cifrado';
