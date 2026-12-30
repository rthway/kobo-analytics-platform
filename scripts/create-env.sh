#!/bin/sh
# Create .env with random secrets. Refuses to overwrite an existing file.
set -eu
cd "$(dirname "$0")/.."
[ ! -e .env ] || { echo ".env already exists" >&2; exit 1; }
umask 077
secret() { openssl rand -hex 32; }
while IFS= read -r line; do
    case "$line" in
        SECRET_KEY= | *_PASSWORD= | BACKUP_PASSPHRASE=) printf '%s%s\n' "$line" "$(secret)" ;;
        *) printf '%s\n' "$line" ;;
    esac
done <.env.example >.env
echo "Created .env. Store BACKUP_PASSPHRASE somewhere else too: backups cannot be read without it."
