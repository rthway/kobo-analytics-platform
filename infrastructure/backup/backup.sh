#!/bin/sh
# Encrypted dump of the database named by PGHOST/PGUSER/PGPASSWORD/PGDATABASE.
set -eu
: "${BACKUP_PASSPHRASE:?}" "${BACKUP_DIR:=/backups}" "${BACKUP_KEEP_DAYS:=30}"
umask 077
name="$BACKUP_DIR/kobo-$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "$name.tmp" "$name.enc.tmp"' EXIT
# Dump first, encrypt second: in a pipe, sh would hide a failed pg_dump.
pg_dump --format=custom --no-owner --file="$name.tmp"
pg_restore --list "$name.tmp" >/dev/null
openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass env:BACKUP_PASSPHRASE -in "$name.tmp" -out "$name.enc.tmp"
mv "$name.enc.tmp" "$name.enc"
(cd "$BACKUP_DIR" && sha256sum "$(basename "$name.enc")" >"$name.enc.sha256")
find "$BACKUP_DIR" -name 'kobo-*.dump.enc*' -mtime +"$BACKUP_KEEP_DAYS" -delete
echo "backup complete: $name.enc"
