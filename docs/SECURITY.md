# Security review and threat model

**Protected data:** names, birth dates, phone numbers, health measurements and locations of children; names and phone numbers of guardians and health workers.

| Threat | Protection | Test |
|---|---|---|
| Reading another area's data by changing parameters | Scope from the database; 404 outside it; row-level security | `test_isolation.py` |
| Leak through exports or cache | Same query builder; access re-checked at download; area in cache key | `test_isolation.py` |
| Administrator raising their own or others' access | Cannot edit self, grant permissions they lack, or act outside their area | `test_auth_users.py` |
| Password guessing | Argon2id, lockout, limits in Nginx and API, optional two-step verification | `test_auth_users.py` |
| Stolen session | Short tokens, rotation with reuse detection, immediate revocation | `test_auth_users.py` |
| CSRF, XSS, clickjacking | SameSite=Strict cookie plus custom header; React escaping; Content-Security-Policy; no framing | `test_auth_users.py` |
| SQL injection | SQLAlchemy parameters; sort and column names from a fixed list | `test_data.py` |
| Malicious workbook | Signature, macro and unpacked-size checks; defusedxml; formulas never run | `test_imports.py` |
| Formula injection in downloads | Text starting with `= + - @` is prefixed with `'` | `test_data.py` |
| Hiding misuse | Append-only audit log, protected by privileges and a trigger | `test_auth_users.py` |
| Personal data in logs | No query strings, bodies or database messages are logged | review |
| Stolen backup | AES-256 encryption with a separate passphrase | restore exercise |

## Remaining risks

- **Server administrators** can read the database. Use full-disk encryption and limit server access.
- **Masked data can still identify someone** in a small ward (age, sex and caste together). Give viewer accounts accordingly.
- **Self-service password reset by email is not included**; it needs a mail server. Administrators issue temporary passwords.
- **Two-step verification is optional.** Require it by policy for administrators.
- The audit log can be altered by the PostgreSQL superuser. Ship container logs elsewhere if that matters.
- An independent penetration test is recommended before real data is loaded.
- Confirm legal requirements for children's health data, including retention, with the responsible authority.
