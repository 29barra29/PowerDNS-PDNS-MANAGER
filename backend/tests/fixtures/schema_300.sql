-- PDNS Manager 3.0.0 - Datenbankschema (nur Struktur, keine Daten).
-- Ausgangspunkt fuer tests/test_migrations_db.py (Upgrade 3.0.0 -> aktueller Stand). Der Test fuehrt nur die
-- CREATE-TABLE-Statements dieser Datei aus (Parser wie tests/dbutil.py::schema_241_statements). Nicht von Hand
-- aendern - neu erzeugen.
--
-- Quelle: Tag v3.0.0, init_db() des 3.0.0-Codes gegen eine leere mariadb:11-Datenbank (scripts/dev/test-db.sh),
-- danach mariadb-dump --no-data; behalten wurden nur die CREATE-TABLE-Bloecke.
-- Die Tabellen-Optionen "AUTO_INCREMENT=... DEFAULT CHARSET=... COLLATE=..." wurden entfernt (wie beim
-- 2.4.1-Fixture): create_all legt die Tabellen ohne Collation-Vorgabe an, sie erben die Vorgabe der Datenbank.
-- Mit gepinnter Collation (unicode_ci aus test-db.sh) wiche das Upgrade-Schema auf Servern mit anderer Vorgabe
-- (GitHub-CI: utf8mb4_uca1400_ai_ci) von der Neuinstallation ab. Spalten mit eigener Collation (JSON als
-- longtext utf8mb4_bin, users.external_issuer/external_id utf8mb4_bin) bleiben, so legt sie auch die
-- Neuinstallation an.
-- Erzeugt mit (Repo-Wurzel, Testimage pdnsmgr-test:w301; das Root-Passwort steht in scripts/dev/test-db.sh):
--
--   D=$(mktemp -d) && git archive v3.0.0 VERSION backend | tar -x -C "$D"
--   scripts/dev/test-db.sh up && scripts/dev/test-db.sh create schema_300
--   scripts/dev/with-slot.sh docker run --rm -i --network pdnsmgr-test-net -v "$D/backend:/src:ro" \
--     -e JWT_SECRET_KEY=x -e DB_POOL_SIZE=0 -e DATABASE_URL="$(scripts/dev/test-db.sh url schema_300)" \
--     pdnsmgr-test:w301 bash -c 'cp -r /src /work/backend && cd /work/backend && python -' <<'PY'
--   import asyncio, app.models.models
--   from app.core.database import init_db, engine
--   async def main():
--       await init_db()
--       await engine.dispose()
--   asyncio.run(main())
--   PY
--   docker exec -e MYSQL_PWD="$ROOT_PW" pdnsmgr-test-db mariadb-dump -uroot --no-data --skip-comments \
--     --compact --skip-dump-date --skip-add-drop-table schema_300 \
--     | python3 -c 'import re,sys; print("\n".join(re.sub(r"\) ENGINE=InnoDB[^;\n]*;\n$", ") ENGINE=InnoDB;\n", m.group(0)) for m in re.finditer(r"CREATE TABLE .*?;\n", sys.stdin.read(), re.S)), end="")' \
--     > backend/tests/fixtures/schema_300.body.sql   # anschliessend unter diesen Kopf gesetzt
--   scripts/dev/test-db.sh drop schema_300; rm -rf "$D"
--
-- Stand der Erzeugung: v3.0.0 (ecdb455), mariadb-dump 11.8.6, 12 Tabellen.

CREATE TABLE `acme_tokens` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(100) NOT NULL,
  `token_prefix` varchar(16) NOT NULL,
  `token_hash` varchar(128) NOT NULL,
  `allowed_zones` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL CHECK (json_valid(`allowed_zones`)),
  `created_by_id` int(11) DEFAULT NULL,
  `created_at` datetime NOT NULL,
  `last_used_at` datetime DEFAULT NULL,
  `last_used_ip` varchar(64) DEFAULT NULL,
  `is_active` tinyint(1) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ix_acme_tokens_token_hash` (`token_hash`),
  KEY `ix_acme_tokens_token_prefix` (`token_prefix`)
) ENGINE=InnoDB;

CREATE TABLE `audit_logs` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `timestamp` datetime NOT NULL,
  `action` varchar(50) NOT NULL,
  `resource_type` varchar(50) NOT NULL,
  `resource_name` varchar(255) DEFAULT NULL,
  `server_name` varchar(100) DEFAULT NULL,
  `details` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin DEFAULT NULL CHECK (json_valid(`details`)),
  `status` varchar(20) DEFAULT NULL,
  `error_message` text DEFAULT NULL,
  `user_id` int(11) DEFAULT NULL,
  `zone_name` varchar(255) DEFAULT NULL,
  `revert_of_id` int(11) DEFAULT NULL,
  `actor_username` varchar(100) DEFAULT NULL,
  `client_ip` varchar(64) DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_audit_logs_user_id` (`user_id`),
  KEY `ix_audit_logs_zone_ts` (`zone_name`,`timestamp`),
  KEY `ix_audit_logs_timestamp` (`timestamp`),
  KEY `ix_audit_logs_revert_of_id` (`revert_of_id`)
) ENGINE=InnoDB;

CREATE TABLE `dyndns_tokens` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `name` varchar(100) NOT NULL,
  `token_prefix` varchar(20) NOT NULL,
  `token_hash` varchar(128) NOT NULL,
  `hostnames` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL CHECK (json_valid(`hostnames`)),
  `allowed_types` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL CHECK (json_valid(`allowed_types`)),
  `ttl` int(11) NOT NULL DEFAULT 60,
  `update_ptr` tinyint(1) NOT NULL DEFAULT 0,
  `is_active` tinyint(1) NOT NULL DEFAULT 1,
  `created_at` datetime NOT NULL,
  `updated_at` datetime DEFAULT NULL,
  `last_used_at` datetime DEFAULT NULL,
  `last_used_ip` varchar(64) DEFAULT NULL,
  `last_ip_v4` varchar(15) DEFAULT NULL,
  `last_ip_v6` varchar(45) DEFAULT NULL,
  `last_result` varchar(32) DEFAULT NULL,
  `last_changed_at` datetime DEFAULT NULL,
  `stale_servers` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin DEFAULT NULL CHECK (json_valid(`stale_servers`)),
  PRIMARY KEY (`id`),
  UNIQUE KEY `ix_dyndns_tokens_token_hash` (`token_hash`),
  KEY `ix_dyndns_tokens_user_id` (`user_id`),
  KEY `ix_dyndns_tokens_token_prefix` (`token_prefix`)
) ENGINE=InnoDB;

CREATE TABLE `panel_tokens` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `name` varchar(100) NOT NULL,
  `token_prefix` varchar(20) NOT NULL,
  `token_hash` varchar(128) NOT NULL,
  `created_at` datetime NOT NULL,
  `last_used_at` datetime DEFAULT NULL,
  `last_used_ip` varchar(64) DEFAULT NULL,
  `is_active` tinyint(1) NOT NULL,
  `scope_zones` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin DEFAULT NULL CHECK (json_valid(`scope_zones`)),
  `permission` varchar(10) NOT NULL DEFAULT 'manage',
  `expires_at` datetime DEFAULT NULL,
  `allow_admin` tinyint(1) NOT NULL DEFAULT 0,
  `revoked_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ix_panel_tokens_token_hash` (`token_hash`),
  KEY `ix_panel_tokens_token_prefix` (`token_prefix`),
  KEY `ix_panel_tokens_user_id` (`user_id`)
) ENGINE=InnoDB;

CREATE TABLE `server_configs` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(100) NOT NULL,
  `display_name` varchar(255) DEFAULT NULL,
  `url` varchar(500) NOT NULL,
  `api_key` text NOT NULL,
  `description` text DEFAULT NULL,
  `is_active` tinyint(1) DEFAULT NULL,
  `allow_writes` tinyint(1) DEFAULT NULL,
  `sort_order` int(11) DEFAULT NULL,
  `created_at` datetime DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `name` (`name`)
) ENGINE=InnoDB;

CREATE TABLE `system_settings` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `key` varchar(100) NOT NULL,
  `value` text DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ix_system_settings_key` (`key`)
) ENGINE=InnoDB;

CREATE TABLE `user_zone_access` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `zone_name` varchar(255) NOT NULL,
  `permission` varchar(20) DEFAULT NULL,
  `created_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_user_zone_access_user_id` (`user_id`),
  KEY `ix_user_zone_access_zone_name` (`zone_name`)
) ENGINE=InnoDB;

CREATE TABLE `users` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `username` varchar(100) NOT NULL,
  `email` varchar(255) DEFAULT NULL,
  `hashed_password` varchar(255) NOT NULL,
  `display_name` varchar(255) DEFAULT NULL,
  `role` varchar(20) NOT NULL,
  `is_active` tinyint(1) DEFAULT NULL,
  `created_at` datetime DEFAULT NULL,
  `last_login` datetime DEFAULT NULL,
  `phone` varchar(50) DEFAULT NULL,
  `company` varchar(255) DEFAULT NULL,
  `street` varchar(255) DEFAULT NULL,
  `postal_code` varchar(20) DEFAULT NULL,
  `city` varchar(100) DEFAULT NULL,
  `country` varchar(100) DEFAULT NULL,
  `date_of_birth` datetime DEFAULT NULL,
  `preferred_language` varchar(10) DEFAULT NULL,
  `totp_enabled` tinyint(1) NOT NULL,
  `totp_secret` varchar(512) DEFAULT NULL,
  `totp_pending_secret` varchar(512) DEFAULT NULL,
  `webauthn_user_handle` varchar(64) DEFAULT NULL,
  `must_change_password` tinyint(1) NOT NULL DEFAULT 0,
  `auth_source` varchar(16) NOT NULL DEFAULT 'local',
  `external_issuer` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin DEFAULT NULL,
  `external_id` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin DEFAULT NULL,
  `sessions_revoked_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ix_users_username` (`username`),
  UNIQUE KEY `uq_users_external` (`auth_source`,`external_issuer`,`external_id`),
  UNIQUE KEY `email` (`email`)
) ENGINE=InnoDB;

CREATE TABLE `webauthn_credentials` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `name` varchar(100) NOT NULL,
  `credential_id` varchar(512) NOT NULL,
  `public_key` text NOT NULL,
  `sign_count` int(11) NOT NULL,
  `transports` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin DEFAULT NULL CHECK (json_valid(`transports`)),
  `aaguid` varchar(64) DEFAULT NULL,
  `created_at` datetime NOT NULL,
  `last_used_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ix_webauthn_credentials_credential_id` (`credential_id`),
  KEY `ix_webauthn_credentials_user_id` (`user_id`)
) ENGINE=InnoDB;

CREATE TABLE `webhook_deliveries` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `delivery_id` varchar(36) NOT NULL,
  `event_id` varchar(36) NOT NULL,
  `webhook_id` int(11) NOT NULL,
  `user_id` int(11) NOT NULL,
  `event` varchar(64) NOT NULL,
  `zone_name` varchar(255) DEFAULT NULL,
  `audit_log_id` int(11) DEFAULT NULL,
  `body` mediumtext NOT NULL,
  `signature` varchar(80) NOT NULL,
  `status` varchar(16) NOT NULL DEFAULT 'queued',
  `attempts` int(11) NOT NULL DEFAULT 0,
  `max_attempts` int(11) NOT NULL DEFAULT 6,
  `next_attempt_at` datetime NOT NULL,
  `last_attempt_at` datetime DEFAULT NULL,
  `last_status_code` int(11) DEFAULT NULL,
  `last_error_code` varchar(32) DEFAULT NULL,
  `last_error` varchar(512) DEFAULT NULL,
  `last_response_excerpt` varchar(1024) DEFAULT NULL,
  `last_duration_ms` int(11) DEFAULT NULL,
  `created_at` datetime NOT NULL,
  `delivered_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `delivery_id` (`delivery_id`),
  KEY `ix_wd_webhook_created` (`webhook_id`,`created_at`),
  KEY `ix_wd_created` (`created_at`),
  KEY `ix_wd_user_status` (`user_id`,`status`),
  KEY `ix_wd_due` (`status`,`next_attempt_at`)
) ENGINE=InnoDB;

CREATE TABLE `webhooks` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `name` varchar(100) NOT NULL,
  `url` text NOT NULL,
  `secret` text NOT NULL,
  `events` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL CHECK (json_valid(`events`)),
  `is_active` tinyint(1) NOT NULL,
  `created_at` datetime NOT NULL,
  `scope` varchar(16) NOT NULL DEFAULT 'own',
  `updated_at` datetime DEFAULT NULL,
  `last_success_at` datetime DEFAULT NULL,
  `last_failure_at` datetime DEFAULT NULL,
  `consecutive_failures` int(11) NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  KEY `ix_webhooks_user_id` (`user_id`)
) ENGINE=InnoDB;

CREATE TABLE `zone_templates` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) NOT NULL,
  `description` text DEFAULT NULL,
  `records` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL CHECK (json_valid(`records`)),
  `created_at` datetime DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `name` (`name`)
) ENGINE=InnoDB;
