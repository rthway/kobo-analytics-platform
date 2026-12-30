#!/bin/sh
# A failed backup is reported in the log and retried after 10 minutes. The healthcheck watches /tmp/last-success.
while true; do
    if backup.sh; then
        touch /tmp/last-success
        sleep "${BACKUP_INTERVAL_SECONDS:-86400}"
    else
        echo "BACKUP FAILED" >&2
        sleep 600
    fi
done
