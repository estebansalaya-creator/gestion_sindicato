-- =============================================================================
-- fisca_liquidacion_ajuste_20261230.sql — Liquidaciones de ajuste de saldo
-- =============================================================================
--
-- Agrega el origen «ajuste» a fisca_liquidacion: la liquidación que deja en cero
-- el saldo a favor de un empleador que ya no tiene afiliados activos (pedido del
-- 30/12/2026). Las crea ajustar_saldos_favor.py. No cambia ningún dato.
--
-- Va ANTES de correr el script. Idempotente.

USE sindicato;
SET NAMES utf8mb4;

ALTER TABLE fisca_liquidacion
  MODIFY origen ENUM('nomina','ddjj','aeda','lsd','ajuste') NOT NULL
         COMMENT 'De dónde salió la remuneración; ajuste = deja en cero un saldo a favor';
