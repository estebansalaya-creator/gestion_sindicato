-- Agente ARCA del sindicato — 11/12/2026
--
-- Pedido: «crear el agente como en gestion_adm, las credenciales son las mismas pero cuando ingresa
-- a arca, tiene que bajar de asociacion empleados de despachantes de aduana».
--
-- Mis Comprobantes no tiene web service y ARCA rechaza la clave fiscal desde Railway: lo baja una
-- PC de administrador con el agente ARCA (C:\web\agente_arca_pc, el mismo programa que usa OSEDA,
-- instalado con -Perfil aeda). Ver agente_arca.py.
--
--   arca_agentes            las PCs con el agente: token (sólo el hash), administrador, último contacto
--   arca_agente_pedidos     cada pedido de descarga y su resultado, con el log de la PC
--   arca_credencial_estado  la cuenta de logins rechazados (ARCA bloquea la clave a los tres)
--   s_menu 213              Administración del Sistema › Agente ARCA (/agente-arca)
--
-- CORRERLO DESPUÉS DE DESPLEGAR EL CÓDIGO (si la opción aparece antes que la ruta, da 404).
-- Correrlo ENTERO: en DBeaver, «Ejecutar script» (Alt+X). Idempotente. Va con el usuario dueño de
-- la base (root): app_sindicato no puede crear tablas.

USE sindicato;
SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS arca_agentes (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    nombre          VARCHAR(80)  NOT NULL COMMENT 'La PC, como la nombró el administrador',
    id_usuario      INT          NOT NULL COMMENT 'Administrador dueño del token (s_usuarios)',
    token_hash      CHAR(64)     NOT NULL COMMENT 'sha256 del token; el token no se guarda',
    creado_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ultimo_contacto DATETIME         NULL,
    ultima_ip       VARCHAR(64)      NULL,
    version         VARCHAR(20)      NULL,
    revocado_at     DATETIME         NULL,
    revocado_por    VARCHAR(120)     NULL,
    UNIQUE KEY uq_agente_token (token_hash),
    KEY ix_agente_usuario (id_usuario)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='PCs con el agente ARCA (Mis Comprobantes desde la conexión de la PC)';

CREATE TABLE IF NOT EXISTS arca_agente_pedidos (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    estado            ENUM('pendiente','tomada','ok','error') NOT NULL DEFAULT 'pendiente',
    automatico        TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '1 = el pedido diario, 0 = «Descargar ahora»',
    pedido_en         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    pedido_por        INT              NULL COMMENT 's_usuarios.id; NULL en el automático',
    pedido_por_nombre VARCHAR(120)     NULL,
    id_agente         INT              NULL COMMENT 'La PC que lo tomó',
    host_agente       VARCHAR(80)      NULL,
    tomada_en         DATETIME         NULL,
    desde             DATE             NULL COMMENT 'Fechas de emisión pedidas a ARCA',
    hasta             DATE             NULL,
    fin               DATETIME         NULL,
    resumen           VARCHAR(400)     NULL,
    error             TEXT             NULL,
    log               MEDIUMTEXT       NULL COMMENT 'El log de la corrida en la PC',
    -- Un solo pedido abierto a la vez: los cerrados quedan en NULL y no chocan.
    abierto           TINYINT GENERATED ALWAYS AS (IF(estado IN ('pendiente','tomada'), 1, NULL)) STORED,
    UNIQUE KEY uq_pedido_abierto (abierto),
    KEY ix_pedido_en (pedido_en)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='Pedidos de descarga de Mis Comprobantes al agente ARCA';

CREATE TABLE IF NOT EXISTS arca_credencial_estado (
    clave   VARCHAR(40)  NOT NULL PRIMARY KEY,
    fallos  INT          NOT NULL DEFAULT 0 COMMENT 'Logins rechazados seguidos',
    ultimo  DATETIME         NULL,
    motivo  VARCHAR(300)     NULL,
    host    VARCHAR(80)      NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='Logins de la clave fiscal de Mis Comprobantes: con 1 rechazo se deja de intentar';

-- La opción de menú (solo si el id 213 está libre; si no, el siguiente).
INSERT INTO s_menu (id, padre_id, nombre, url, icono_svg, orden, nivel, activo)
SELECT IF(x.id_ocupado, NULL, 213), 200, 'Agente ARCA', '/agente-arca', NULL, 12, 2, 1
  FROM (SELECT MAX(id = 213) AS id_ocupado, MAX(url = '/agente-arca') AS ya_esta FROM s_menu) x
 WHERE NOT COALESCE(x.ya_esta, 0);

UPDATE s_menu SET padre_id = 200, nivel = 2, activo = 1, orden = 12 WHERE url = '/agente-arca';

-- A los que tienen el rol Administrador: la pantalla igual sólo la usan ellos.
INSERT IGNORE INTO s_menu_usuario (usuario_id, menu_id)
SELECT ur.usuario_id, m.id
  FROM s_usuario_rol ur
  JOIN s_roles r ON r.id = ur.rol_id AND r.nombre = 'Administrador' AND r.activo = 1
  JOIN s_menu m  ON m.url = '/agente-arca';

-- Verificación.
SELECT m.id, m.nombre, m.url,
       (SELECT COUNT(*) FROM s_menu_usuario mu WHERE mu.menu_id = m.id) AS usuarios
  FROM s_menu m WHERE m.url = '/agente-arca';
SHOW TABLES LIKE 'arca_agente%';
