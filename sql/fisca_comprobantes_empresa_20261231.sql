-- =============================================================================
-- fisca_comprobantes_empresa_20261231.sql — La empresa, por su enlace: el
-- comprobante de la transferencia con la que pagó la cuota
-- =============================================================================
--
-- Pedido del 31/12/2026: en su enlace (fisca_lsd.py) la empresa sube el
-- comprobante de la transferencia (PDF o imagen) con el mes, la fecha y el
-- importe. El sindicato lo ve en Presentaciones LSD y lo marca como visto.
--
-- NO registra el pago ni toca la cuenta corriente: eso lo sigue haciendo el
-- recibo que se emite desde el extracto del banco.
--
-- Requiere sql/fisca_lsd_20261112.sql. Correrlo ENTERO: en DBeaver, «Ejecutar
-- script» (Alt+X). Idempotente.

USE sindicato;
SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS fisca_comprobante_empresa (
  id             INT NOT NULL AUTO_INCREMENT,
  cuit           VARCHAR(11) NOT NULL,
  periodo        CHAR(6) NOT NULL       COMMENT 'AAAAMM de la cuota que dice pagar',
  fecha          DATE NOT NULL          COMMENT 'Fecha de la transferencia',
  importe        DECIMAL(18,2) NOT NULL COMMENT 'El que informó la empresa',
  observaciones  VARCHAR(300) NULL,
  archivo_nombre VARCHAR(255) NOT NULL  COMMENT 'Nombre original',
  archivo        VARCHAR(80) NOT NULL   COMMENT 'Nombre generado en SIND_ADJUNTOS/comprobantes_empresa/',
  archivo_bytes  INT NOT NULL,
  estado         ENUM('pendiente','visto','retirado') NOT NULL DEFAULT 'pendiente',
  id_enlace      INT NULL,
  ip             VARCHAR(45) NULL,
  creado         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  resuelto       DATETIME NULL          COMMENT 'Cuándo se marcó como visto o se retiró',
  id_usuario     INT NULL               COMMENT 'Quién lo marcó como visto',
  PRIMARY KEY (id),
  KEY ix_comp_cuit (cuit, estado),
  KEY ix_comp_estado (estado, creado),
  CONSTRAINT fk_comp_enlace FOREIGN KEY (id_enlace) REFERENCES fisca_enlace_empresa (id),
  CONSTRAINT fk_comp_usuario FOREIGN KEY (id_usuario) REFERENCES s_usuarios (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='Comprobantes de transferencia que suben las empresas por su enlace';

-- Verificación ----------------------------------------------------------------
SELECT table_name, table_comment FROM information_schema.tables
 WHERE table_schema = DATABASE() AND table_name = 'fisca_comprobante_empresa';
