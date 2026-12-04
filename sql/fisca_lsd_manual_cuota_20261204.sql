-- ============================================================================
-- fisca_lsd_manual_cuota_20261204.sql
-- Carga a mano de la cuota sindical (portal de las empresas): por privacidad
-- de los datos, la empresa ya no carga la remuneración de cada afiliado sino
-- directamente la cuota (pedido del 04/12/2026).
--
--   fisca_lsd_manual.remuneracion  →  fisca_lsd_manual.cuota
--
-- Al 04/12/2026 no había ninguna carga a mano, así que la tabla está vacía y
-- el cambio no convierte datos. Si hubiera filas, las borra (eran remuneraciones,
-- no cuotas): las presentaciones manuales en borrador quedan sin renglones.
-- Correr en la base `sindicato` (local y Railway) junto con el deploy: la app
-- nueva no ofrece la carga a mano hasta que exista la columna `cuota`.
-- ============================================================================

DELETE FROM fisca_lsd_manual;

ALTER TABLE fisca_lsd_manual
  CHANGE COLUMN remuneracion cuota DECIMAL(18,2) NOT NULL DEFAULT 0 COMMENT 'Cuota sindical cargada por la empresa',
  COMMENT = 'Cuotas cargadas a mano en una presentación (carga = manual), sin la remuneración';

-- Verificación ----------------------------------------------------------------
SELECT column_name, column_type FROM information_schema.columns
 WHERE table_schema = DATABASE() AND table_name = 'fisca_lsd_manual';
