#!/bin/sh
# Runs once, when the database volume is first created.
# kobo_owner owns the schema and runs migrations; kobo_app is what the application connects as.
# kobo_app is neither owner nor superuser, so row-level security always applies to it.
set -eu
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -v owner_pw="$DB_OWNER_PASSWORD" -v app_pw="$DB_APP_PASSWORD" <<'SQL'
CREATE ROLE kobo_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'owner_pw';
CREATE ROLE kobo_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'app_pw';
CREATE DATABASE kobo OWNER kobo_owner;
REVOKE ALL ON DATABASE kobo FROM PUBLIC;
GRANT CONNECT ON DATABASE kobo TO kobo_app;
SQL
