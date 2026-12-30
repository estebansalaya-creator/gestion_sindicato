-- ─────────────────────────────────────────────────────────────────────────────
-- fisca_acta_importes_20261230.sql — Capital e intereses del acta, a mano
-- ─────────────────────────────────────────────────────────────────────────────
--
-- Pedido del 30/12/2026: escribir la deuda de capital y los intereses del acta de
-- fiscalización, como en OSEDA, y que quede guardado el importe calculado.
--
--   deuda, interes_saldo, interes_pagos, total   lo que el acta reclama (lo escrito)
--   *_calculado / deuda_calculada                lo que dio el cálculo; no se edita
--
-- En las actas que ya están, lo calculado es lo que tienen: hasta hoy no se podía
-- modificar. No cambia ningún importe. Sin estas columnas la app sigue como antes.
--
-- Correrlo ENTERO en la base sindicato (DBeaver, «Ejecutar script», Alt+X, como
-- root). Se puede correr más de una vez.
-- ─────────────────────────────────────────────────────────────────────────────

USE sindicato;

SET @hay := (SELECT COUNT(*) FROM information_schema.COLUMNS
              WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'fisca_acta' AND COLUMN_NAME = 'total_calculado');
SET @sql := IF(@hay = 0,
  "ALTER TABLE fisca_acta
     ADD COLUMN deuda_calculada         DECIMAL(15,2) NULL COMMENT 'Saldo de las cuotas según el cálculo' AFTER total,
     ADD COLUMN interes_saldo_calculado DECIMAL(15,2) NULL COMMENT 'Resarcitorio del saldo según el cálculo' AFTER deuda_calculada,
     ADD COLUMN interes_pagos_calculado DECIMAL(15,2) NULL COMMENT 'Resarcitorio de lo pagado tarde según el cálculo' AFTER interes_saldo_calculado,
     ADD COLUMN total_calculado         DECIMAL(15,2) NULL COMMENT 'Total según el cálculo; total es lo que el acta reclama' AFTER interes_pagos_calculado",
  'SELECT ''las columnas ya existían'' AS aviso');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

UPDATE fisca_acta
   SET deuda_calculada = deuda, interes_saldo_calculado = interes_saldo,
       interes_pagos_calculado = interes_pagos, total_calculado = total
 WHERE total_calculado IS NULL;

-- Control
SELECT id, nro_acta, estado, deuda, deuda_calculada, interes_saldo + interes_pagos AS interes,
       interes_saldo_calculado + interes_pagos_calculado AS interes_calculado, total, total_calculado
  FROM fisca_acta ORDER BY id;
