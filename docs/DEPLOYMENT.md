# Deployment

**Requirements:** a Linux server (4 CPU, 8 GB RAM, encrypted disk), Docker Engine with Compose 2.24+, a domain name and a TLS certificate. Users need Chrome or Edge 111+, Firefox 128+ or Safari 16.4+.

> The container setup was written on a computer without Docker. The CI `stack` job builds the images and tests them on every push; check that it is green. Still rehearse on a test server, because TLS and backups are not part of that job.

## Install

```sh
sh scripts/create-env.sh          # random secrets in .env; store BACKUP_PASSPHRASE elsewhere too
# set TLS_CERT_DIR in .env: a folder with fullchain.pem and privkey.pem, readable by uid 101
alias dc='docker compose -f docker-compose.yml -f docker-compose.prod.yml'
dc up -d --build --wait
dc run --rm api python -m app.cli create-admin you@example.org "Your Name"
```

Sign in with the printed temporary password. Then check the area codes under Organizations, turn on two-step verification, and import a file. Users, roles and lost passwords: [administrator guide](ADMIN_GUIDE.md).

Open only ports 80 and 443. The database, Redis and API are on an internal network.

## Update

```sh
dc exec backup backup.sh
git pull && dc up -d --build --wait     # migrations run first; the API waits for them
```

To go back, check out the previous version. If a migration ran in between, restore the backup as well.

## Backup and restore

The `backup` service writes an encrypted dump to the `backups` volume daily and keeps 30 days. **Copy that volume to another location**; a backup on the same server does not survive losing it.

```sh
dc cp backup:/backups ./offsite
dc stop api worker beat
dc exec postgres psql -U postgres -c "ALTER DATABASE kobo RENAME TO kobo_old" -c "CREATE DATABASE kobo OWNER kobo_owner"
dc exec postgres psql -U postgres -c "REVOKE ALL ON DATABASE kobo FROM PUBLIC" -c "GRANT CONNECT ON DATABASE kobo TO kobo_app"
dc exec backup restore.sh /backups/kobo-YYYYMMDDTHHMMSSZ.dump.enc
dc start api worker beat              # check the data, then drop kobo_old
```

On a new server, start `postgres` first so the database roles exist. Practise a restore every few months.

## Monitoring

| What | Where |
|---|---|
| Database, Redis, workers, disk | Settings → System health |
| Uptime check | `/api/health/ready` (503 when the database is down) |
| Container health, including a missed backup | `dc ps` |
| Logs (JSON, with request ids) | `dc logs api worker` |
| Slow queries (over 2 s) | `dc logs postgres` |
