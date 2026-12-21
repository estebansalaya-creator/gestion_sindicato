-- ─────────────────────────────────────────────────────────────────────────────
-- Conciliación: un comprobante del libro se aplica en partes (pedido del 21/12/2026).
--
-- Caso: una orden de ingreso de $ 57.000 que el banco acreditó en dos
-- transferencias, una de $ 30.000 y otra de $ 27.000. Como en gestion_adm, al
-- vincularla con la de 30.000 se aplica solo por 30.000 y le quedan 27.000 de
-- saldo, que sigue en «Comprobantes del sistema» para vincularse con la otra.
--
-- Para eso un renglón del libro tiene que poder estar en más de un vínculo: se
-- cambia la clave ÚNICA de conciliacion_comprobantes.id_debito_credito por un
-- índice común (la FK sigue). Lo pendiente de cada renglón es su importe menos lo
-- que ya se concilió (conciliacion_comprobantes.importe).
--
-- Sin este script la app sigue como antes: el comprobante se vincula entero y la
-- diferencia queda en el vínculo («Imputar el saldo» la completa).
--
-- Se corre en la base sindicato (Railway). No borra ni cambia datos.
-- ─────────────────────────────────────────────────────────────────────────────

USE sindicato;

-- 1. El índice común, para la FK (MySQL no deja sacar la clave única si la FK se queda sin índice).
SET @hay := (SELECT COUNT(*) FROM information_schema.STATISTICS
              WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'conciliacion_comprobantes'
                AND INDEX_NAME = 'ix_cc_debito_credito');
SET @sql := IF(@hay = 0,
  'ALTER TABLE conciliacion_comprobantes ADD KEY ix_cc_debito_credito (id_debito_credito)',
  'SELECT ''ix_cc_debito_credito ya existía'' AS aviso');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

-- 2. Fuera la clave única.
SET @hay := (SELECT COUNT(*) FROM information_schema.STATISTICS
              WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'conciliacion_comprobantes'
                AND INDEX_NAME = 'uq_cc_debito_credito');
SET @sql := IF(@hay > 0,
  'ALTER TABLE conciliacion_comprobantes DROP INDEX uq_cc_debito_credito',
  'SELECT ''uq_cc_debito_credito ya no estaba'' AS aviso');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

-- Control: id_debito_credito tiene que salir con NON_UNIQUE = 1 y ninguna fila con 0.
SELECT INDEX_NAME, NON_UNIQUE FROM information_schema.STATISTICS
 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'conciliacion_comprobantes'
   AND COLUMN_NAME = 'id_debito_credito';
