# Database design

PostgreSQL 16. The schema is defined in `backend/app/models.py` and created by Alembic.

```text
organizations (tree) ─┬─< user_organization_assignments >── users ──< user_roles >── roles ──< role_permissions >── permissions
                      │                                       └──< user_sessions
                      └─< submissions ──< children
                             │   └─────< health_workers
                             └─────────< submission_revisions
datasets ──< dataset_fields      import_batches ──< import_errors
export_jobs      audit_logs      application_settings
```

## Decisions

- **Areas are one table with a parent link** plus `path`, the list of ids from the root. "Inside my area" is `path && my_ids`, one indexed test at any depth. Moving an area rewrites `path` only; records are untouched.
- **A submission points to the lowest registered area.** Unregistered wards stay at municipality level and move down automatically when the ward is added.
- **Children and health workers repeat `organization_id`** so row-level security needs no join. A composite foreign key with cascading update keeps it equal to the submission's.
- **JSONB is used only for** original rows (`raw`), history snapshots, import previews and field matches, export filters, audit details and settings.
- **`submission_revisions`** receives the complete previous state before any update.

## Uniqueness

| Table | Constraint |
|---|---|
| submissions | `(dataset_id, root_uuid)` and `(dataset_id, kobo_uuid)` |
| children | `(submission_id, child_sn)` |
| health_workers | `(submission_id, position)` |
| organizations | `(parent_id, code)` |
| import_batches | `checksum`, while that file is being processed |

## Database roles

| Role | Used by | Rights |
|---|---|---|
| `kobo_owner` | Migrations, backups | Owns the schema |
| `kobo_app` | API, worker | No DDL. Cannot delete submissions, users or batches, change audit logs or change history |

## Row-level security

`submissions`, `children`, `health_workers` and `submission_revisions` have a policy that admits a row only if its area is inside `app.scope`, a setting applied to each transaction from the user's assignments. With no setting, no rows are visible. Imports use `app.system`, because they must detect a record that already exists in another area; they check scope themselves.
