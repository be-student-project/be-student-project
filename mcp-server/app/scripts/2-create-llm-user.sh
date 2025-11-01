#!/usr/bin/env bash
set -euo pipefail

# Fail fast if required env vars are missing
: "${MYSQL_ROOT_PASSWORD:?Missing MYSQL_ROOT_PASSWORD}"
: "${MYSQL_DATABASE:?Missing MYSQL_DATABASE}"
: "${DB_LLM_USER:?Missing DB_LLM_USER}"
: "${DB_LLM_PSW:?Missing DB_LLM_PSW}"
: "${MCP_DB_HOST:?Missing MCP_DB_HOST}"

# Use env vars; nothing hardcoded in the repo
mysql -uroot -p"$MYSQL_ROOT_PASSWORD" <<SQL
CREATE USER IF NOT EXISTS '${DB_LLM_USER}'@'${MCP_DB_HOST}' IDENTIFIED BY '${DB_LLM_PSW}';
ALTER  USER                '${DB_LLM_USER}'@'${MCP_DB_HOST}' IDENTIFIED BY '${DB_LLM_PSW}';
GRANT SELECT ON \`${MYSQL_DATABASE}\`.* TO '${DB_LLM_USER}'@'${MCP_DB_HOST}';
FLUSH PRIVILEGES;
SQL