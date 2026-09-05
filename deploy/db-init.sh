#!/usr/bin/env bash
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=api_password="$(cat /run/secrets/api-db-password)" \
  --set=web_password="$(cat /run/secrets/web-db-password)" <<'SQL'
CREATE ROLE c3t_api LOGIN PASSWORD :'api_password';
CREATE ROLE c3t_web LOGIN PASSWORD :'web_password';
SET ROLE c3t_api;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -c 'ALTER SCHEMA public OWNER TO c3t_api;'
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
SET ROLE c3t_api;
\i /opt/c3t/schema.sql
GRANT USAGE ON SCHEMA public TO c3t_web;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO c3t_web;
ALTER DEFAULT PRIVILEGES FOR ROLE c3t_api IN SCHEMA public GRANT SELECT ON TABLES TO c3t_web;
SQL
