# Administrator guide

How to create the first administrator, manage users, and recover access.

**There is no default login.** Passwords are stored only as hashes, so nobody can look one up. A forgotten password is replaced, not recovered.

Commands below are for a local setup. On a production server, use `docker compose -f docker-compose.yml -f docker-compose.prod.yml` in place of `docker compose` (see [Deployment](DEPLOYMENT.md)).

## Create the first administrator

Start the application first ([README](../README.md#start-locally)), then run this in the project folder:

```sh
docker compose run --rm api python -m app.cli create-admin you@example.org "Your Name"
```

1. Copy the temporary password it prints. It is shown only once.
2. Open the site (locally http://localhost:8080) and sign in with that email and password.
3. Choose a new password: at least 12 characters, with three of lower case, upper case, digits and symbols.
4. Turn on two-step verification under **Settings**.

The account is a Super Administrator for the whole country. Create a second one for another trusted person, so that one lost password does not lock everyone out.

## Add a user

**User Management → Add user.** Enter a name and email, then choose:

- **Roles**: what the user can do.
- **Areas**: where they can do it. An area includes everything below it, so a district includes its municipalities and wards.

Give the temporary password to the user privately. It is shown only once, and they must change it at first sign-in. An email address cannot be changed later.

## Built-in roles

| Role | View data | Names, phones, locations | Download | Import | Manage users | Audit logs | Organizations, settings | Edit roles |
|---|---|---|---|---|---|---|---|---|
| Super Administrator | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| National Administrator | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | |
| Province Administrator | ✓ | ✓ | ✓ | | ✓ | ✓ | | |
| District Administrator | ✓ | ✓ | ✓ | | ✓ | ✓ | | |
| Municipality Administrator | ✓ | ✓ | ✓ | | ✓ | ✓ | | |
| Data Analyst, Data Viewer | ✓ | masked | ✓ | | | | | |

A role does not set the area: a Province Administrator sees only the areas assigned to them. Give each person the smallest role and area they need.

Only Super and National Administrators can import or download the import template. A custom role with the import permission could too, so do not add it to one unless you mean to.

Built-in roles cannot be edited. A Super Administrator can add others under **User Management → Roles → Add role**.

## Demo users

To try out access rules on a **test** installation, after the first start:

```sh
docker compose run --rm api python -m app.cli create-demo
```

This adds two demo provinces with synthetic records and one user per level, then prints one password shared by all of them.

| Sign in as | Role | Sees | Children |
|---|---|---|---|
| `demo.national@example.org` | National Administrator | Everything | 21 + any other records |
| `demo.province.a@example.org` | Province Administrator | Province A | 15 |
| `demo.province.b@example.org` | Province Administrator | Province B | 6 |
| `demo.district.a1@example.org` | District Administrator | District A1 | 10 |
| `demo.district.a2@example.org` | District Administrator | District A2 | 5 |
| `demo.municipality.north@example.org` | Municipality Administrator | A1 North and its wards | 6 |
| `demo.municipality.south@example.org` | Municipality Administrator | A1 South | 4 |
| `demo.ward.1@example.org` | Data Viewer | Ward 1 of A1 North | 1 |
| `demo.ward.2@example.org` | Data Viewer | Ward 2 of A1 North | 2 |

The command refuses to run in production. Do not run it where real records are kept: the demo national administrator can see everything, and there is no command to remove the demo data.

## Change or remove access

| Task | User Management |
|---|---|
| Change name, roles or areas | **Edit** |
| Replace a forgotten password | **Reset password**. Signs the user out everywhere and unlocks the account |
| Someone leaves | **Deactivate**. Signs them out immediately; their history is kept |
| See what a user did | **Activity**, or **Audit Logs** for everyone |

Administrators cannot change their own access, grant permissions they do not have, or manage anyone with an area outside their own.

## Sign-in problems

| Problem | What to do |
|---|---|
| Forgot password | Ask another administrator to use **Reset password** |
| No administrator can sign in | Run `create-admin` with a **different** email, sign in, then reset the old account |
| Correct password refused | The account may be locked: 5 wrong passwords or codes lock it for 15 minutes. Wait, or have it reset. It may also be deactivated |
| "Too many attempts" | Wait a minute |
| Lost phone used for two-step verification | If still signed in somewhere, turn it off under **Settings**. Otherwise create a new account with a different email and deactivate the old one. **Reset password** does not turn two-step verification off |
| `create-admin` says "Run the seed command first" | `docker compose run --rm api python -m app.cli seed` |
| `create-admin` fails with a duplicate email error | That account already exists. Reset its password instead |

## Configuration

Secrets and limits are in `.env`, created by `scripts/create-env.sh`. **Administrator passwords are not in `.env`**; the passwords there are for the database and Redis. Never commit or share this file.

| Setting | Purpose |
|---|---|
| `SECRET_KEY` | Signs sessions and encrypts two-step verification keys. Changing it breaks two-step verification for everyone who uses it |
| `POSTGRES_PASSWORD`, `DB_OWNER_PASSWORD`, `DB_APP_PASSWORD` | Database accounts. Read only when the database is first created; editing them later does not change the database |
| `REDIS_PASSWORD` | Cache and job queue |
| `BACKUP_PASSPHRASE` | Encrypts backups. Keep a copy elsewhere: backups cannot be read without it |
| `BACKUP_KEEP_DAYS` | Days to keep backups (30) |
| `TLS_CERT_DIR` | Certificate folder, production only |
| `MAX_UPLOAD_MB`, `MAX_EXPORT_ROWS` | Upload and download limits (50 MB, 500,000 rows) |

Run `docker compose up -d` after changing limits. The platform name and form-code labels are changed in the application, under **Settings → Platform**.
