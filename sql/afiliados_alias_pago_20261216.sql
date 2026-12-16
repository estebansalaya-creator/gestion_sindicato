-- ===========================================================================
-- p_afiliados.alias_pago — el alias de la cuenta, al lado del CBU
-- (pedido del 16/12/2026: «poder agregar alias para el pago como en gestion_adm»)
--
-- El de gestion_adm (sql/p_afiliados_alias_pago_20260907.sql). Con los dos
-- cargados la transferencia va al CBU: un CBU identifica una cuenta y no
-- cambia; un alias se puede reasignar a otra cuenta y el banco no avisa. El
-- alias es el respaldo para cuando no hay CBU, no un reemplazo.
--
-- Sin este script la app anda igual, sin el alias (db.hay_columna). Se puede
-- correr con el sitio andando: no hace falta reiniciar. Idempotente.
-- En DBeaver, «Ejecutar script» (Alt+X), sobre la base `sindicato`.
-- ===========================================================================

SET @hay := (SELECT COUNT(*) FROM information_schema.COLUMNS
              WHERE TABLE_SCHEMA = 'sindicato' AND TABLE_NAME = 'p_afiliados' AND COLUMN_NAME = 'alias_pago');

SET @sql := IF(@hay = 0,
  'ALTER TABLE p_afiliados ADD COLUMN alias_pago VARCHAR(50) NULL
     COMMENT ''Alias de la cuenta para pagos: se usa si no hay CBU'' AFTER cbu_pago',
  'SELECT ''p_afiliados.alias_pago ya existe'' AS aviso');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;
