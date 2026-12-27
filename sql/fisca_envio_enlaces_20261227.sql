-- ─────────────────────────────────────────────────────────────────────────────
-- Envío del enlace de cuota sindical a todas las empresas (fisca_envio.py,
-- pedido del 27/12/2026): un correo por empresa, con el aviso y su enlace.
--
--   fisca_envio           el envío de un período: asunto, texto, estado
--   fisca_envio_empresa   un renglón por empresa: a qué direcciones y cómo salió
--
-- Se corre en la base sindicato (Railway). Idempotente; no toca otras tablas.
-- ─────────────────────────────────────────────────────────────────────────────

USE sindicato;
SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS fisca_envio (
  id           INT NOT NULL AUTO_INCREMENT,
  periodo      CHAR(6) NOT NULL              COMMENT 'Primer período que se presenta por el enlace (AAAAMM)',
  asunto       VARCHAR(250) NOT NULL,
  cuerpo       MEDIUMTEXT NOT NULL,
  estado       ENUM('borrador','enviando','pausada','enviada') NOT NULL DEFAULT 'borrador',
  nota         VARCHAR(500) NULL             COMMENT 'Por qué quedó pausado',
  id_usuario   INT NULL,
  creado       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  desde        DATETIME NULL,
  hasta        DATETIME NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_fisca_envio_periodo (periodo)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='Envío por correo del enlace de cuota sindical a las empresas';

CREATE TABLE IF NOT EXISTS fisca_envio_empresa (
  id           INT NOT NULL AUTO_INCREMENT,
  id_envio     INT NOT NULL,
  id_empresa   INT NOT NULL,
  para         VARCHAR(600) NOT NULL,
  estado       ENUM('pendiente','enviando','ok','parcial','error') NOT NULL DEFAULT 'pendiente'
               COMMENT '«enviando» que no avanza: se cortó justo ahí, no se sabe si salió',
  error        VARCHAR(600) NULL,
  enviado_at   DATETIME NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_fisca_envio_empresa (id_envio, id_empresa),
  KEY ix_fisca_envio_estado (id_envio, estado),
  CONSTRAINT fk_fisca_envio FOREIGN KEY (id_envio) REFERENCES fisca_envio (id) ON DELETE CASCADE,
  CONSTRAINT fk_fisca_envio_emp FOREIGN KEY (id_empresa) REFERENCES p_empresas (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='Un renglón por empresa del envío del enlace';
