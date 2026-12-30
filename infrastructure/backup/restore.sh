#!/bin/sh
# restore.sh <file.dump.enc>: restores into the EMPTY database named by PGDATABASE, as kobo_owner.
set -eu
: "${BACKUP_PASSPHRASE:?}" "${1:?usage: restore.sh <file.dump.enc>}"
umask 077
if [ "$(psql -Atc "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")" != 0 ]; then
    echo "refusing to restore: database '$PGDATABASE' is not empty" >&2
    exit 1
fi
(cd "$(dirname "$1")" && sha256sum -c "$(basename "$1").sha256")
plain="$(mktemp)"
trap 'rm -f "$plain"' EXIT
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:BACKUP_PASSPHRASE -in "$1" -out "$plain"
pg_restore --no-owner --exit-on-error --single-transaction --dbname="$PGDATABASE" "$plain"
echo "restore complete: $(psql -Atc 'SELECT count(*) FROM submissions') submissions"
