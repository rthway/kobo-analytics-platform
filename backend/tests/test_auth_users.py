import pyotp
import pytest
from sqlalchemy import select, text

from app import worker
from app.common.config import Settings
from app.common.db import session_factory
from app.models import AuditLog, Role
from tests.conftest import PASSWORD

GUARDED = [
    ("GET", "/api/users"), ("GET", "/api/organizations"), ("GET", "/api/data/children"), ("GET", "/api/audit-logs"),
    ("GET", "/api/analytics/dashboard"), ("GET", "/api/exports"), ("GET", "/api/imports"), ("GET", "/api/settings"),
    ("GET", "/api/system-health"), ("GET", "/api/roles"), ("GET", "/api/auth/me"),
]  # fmt: skip


def role_id(name):
    with session_factory()() as db:
        return str(db.scalars(select(Role.id).where(Role.name == name)).one())


def new_user(role, *orgs, email="new@example.org"):
    return {
        "email": email, "full_name": "New User", "role_ids": [role_id(role)], "organization_ids": [str(o) for o in orgs],
    }  # fmt: skip


@pytest.mark.parametrize(("method", "path"), GUARDED)
def test_sign_in_is_required(anonymous, method, path):
    assert anonymous.request(method, path).status_code == 401
    assert anonymous.request(method, path, headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_every_api_route_requires_sign_in_unless_listed(anonymous):
    public = {"/api/auth/login", "/api/auth/refresh", "/api/health/live", "/api/health/ready"}
    checked = 0
    for path, methods in anonymous.get("/api/openapi.json").json()["paths"].items():
        if path in public:
            continue
        url = path.replace("{entity}", "children").replace("{", "").replace("}", "")
        for method in methods:
            assert anonymous.request(method.upper(), url).status_code == 401, (method, path)
            checked += 1
    assert checked > 25


def test_wrong_password_and_unknown_user_look_the_same(login, anonymous):
    email = login("Data Viewer", "dolakha").email
    wrong = anonymous.post("/api/auth/login", json={"email": email, "password": "nope"})
    unknown = anonymous.post("/api/auth/login", json={"email": "nobody@example.org", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_account_locks_after_repeated_failures(login, anonymous):
    email = login("Data Viewer", "dolakha").email
    for _ in range(5):
        anonymous.post("/api/auth/login", json={"email": email, "password": "nope"})
    assert anonymous.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    with session_factory()() as db:
        actions = db.scalars(select(AuditLog.action).where(AuditLog.user_email == email)).all()
    assert "auth.account_locked" in actions


def test_login_is_rate_limited(anonymous):
    codes = [
        anonymous.post("/api/auth/login", json={"email": "a@b.co", "password": "x"}).status_code for _ in range(22)
    ]
    assert codes[-1] == 429


def test_refresh_rotates_and_detects_reuse(login):
    client = login("Data Viewer", "dolakha")
    old = client.cookies["refresh_token"]
    assert client.post("/api/auth/refresh").status_code == 401  # header missing: cross-site form post
    headers = {"X-Requested-With": "fetch"}
    assert client.post("/api/auth/refresh", headers=headers).status_code == 200
    assert client.cookies["refresh_token"] != old
    with session_factory()() as db:
        db.execute(text("UPDATE user_sessions SET last_used_at = now() - interval '1 hour'"))
        db.commit()
    client.cookies.clear()
    client.cookies.set("refresh_token", old)
    assert client.post("/api/auth/refresh", headers=headers).status_code == 401
    assert client.get("/api/auth/me").status_code == 401  # the whole session is revoked


def test_logout_ends_the_session_immediately(login):
    client = login("Data Viewer", "dolakha")
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_mfa(login, anonymous):
    client = login("Data Viewer", "dolakha")
    secret = client.post("/api/auth/mfa/setup", json={"password": PASSWORD}).json()["secret"]
    totp = pyotp.TOTP(secret)
    assert client.post("/api/auth/mfa/enable", json={"code": "000000"}).status_code == 422
    code = totp.now()
    assert client.post("/api/auth/mfa/enable", json={"code": code}).status_code == 204
    body = {"email": client.email, "password": PASSWORD}
    assert anonymous.post("/api/auth/login", json=body).json()["detail"] == "mfa_required"
    assert anonymous.post("/api/auth/login", json=body | {"otp": code}).status_code == 401  # replay
    import time

    fresh = totp.at(int(time.time()) + 30)
    assert anonymous.post("/api/auth/login", json=body | {"otp": fresh}).status_code == 200


def test_new_user_must_change_password_first(login, orgs, anonymous):
    admin = login("District Administrator", "dolakha")
    created = admin.post("/api/users", json=new_user("Data Viewer", orgs["dolakha_bhimeshwor_m"]))
    assert created.status_code == 201, created.text
    temporary = created.json()["temporary_password"]
    token = anonymous.post("/api/auth/login", json={"email": "new@example.org", "password": temporary}).json()
    anonymous.headers["Authorization"] = f"Bearer {token['access_token']}"
    assert anonymous.get("/api/data/children").status_code == 403
    weak = {"current_password": temporary, "new_password": "short"}
    assert anonymous.post("/api/auth/change-password", json=weak).status_code == 422
    strong = {"current_password": temporary, "new_password": "Another-Good-Pass-7"}
    assert anonymous.post("/api/auth/change-password", json=strong).status_code == 204
    assert anonymous.get("/api/data/children").status_code == 200


def test_administrators_cannot_exceed_their_own_access(login, other_province):
    admin = login("District Administrator", "dolakha")
    assert admin.post("/api/users", json=new_user("Data Viewer", other_province["parsa"])).status_code == 403
    assert admin.post("/api/users", json=new_user("Data Viewer", other_province["bagmati"])).status_code == 403
    assert admin.post("/api/users", json=new_user("Super Administrator", other_province["dolakha"])).status_code == 403
    outsider = login("Data Viewer", "parsa")
    superior = login("Province Administrator", "bagmati")
    for target in (outsider, superior):
        assert admin.patch(f"/api/users/{target.user_id}", json={"is_active": False}).status_code == 404
        assert admin.post(f"/api/users/{target.user_id}/reset-password").status_code == 404
    listed = {u["email"] for u in admin.get("/api/users").json()["items"]}
    assert listed == {admin.email}


def test_users_cannot_change_their_own_access(login, orgs):
    admin = login("Super Administrator", "nepal")
    for change in ({"organization_ids": [str(orgs["dolakha"])]}, {"role_ids": [role_id("Data Viewer")]}):
        assert admin.patch(f"/api/users/{admin.user_id}", json=change).status_code == 403


def test_deactivation_takes_effect_immediately(login):
    admin, user = login("Super Administrator", "nepal"), login("Data Viewer", "dolakha")
    assert admin.patch(f"/api/users/{user.user_id}", json={"is_active": False}).status_code == 200
    assert user.get("/api/auth/me").status_code == 401


def test_custom_roles_cannot_escalate(login):
    admin = login("Super Administrator", "nepal")
    role = {"name": "Field Monitor", "permissions": ["dashboard.view"]}
    assert admin.post("/api/roles", json=role).status_code == 201
    assert admin.post("/api/roles", json=role).status_code == 409
    assert login("National Administrator", "nepal").post("/api/roles", json=role).status_code == 403


def test_viewers_cannot_administer(login, orgs):
    viewer = login("Data Viewer", "nepal")
    for path in ("users", "roles", "audit-logs", "imports", "system-health"):
        assert viewer.get(f"/api/{path}").status_code == 403, path
    assert viewer.post("/api/users", json=new_user("Data Viewer", orgs["nepal"])).status_code == 403
    body = {"platform_name": "x", "code_labels": {}}
    assert viewer.put("/api/settings", json=body).status_code == 403


def test_audit_log_is_append_only_and_scoped(login, other_province):
    login("Data Viewer", "parsa")
    local = login("District Administrator", "dolakha")
    emails = {e["user_email"] for e in local.get("/api/audit-logs").json()["items"]}
    assert emails == {local.email}
    assert login("Super Administrator", "nepal").get("/api/audit-logs").json()["total"] >= 3
    with session_factory()() as db, pytest.raises(Exception, match="permission denied"):
        db.execute(text("UPDATE audit_logs SET action = 'x'"))
    with session_factory()() as db, pytest.raises(Exception, match="permission denied"):
        db.execute(text("DELETE FROM audit_logs"))


def test_organization_tree_changes(login, populated):
    admin = login("Super Administrator", "nepal")
    viewer = login("Data Viewer", "bagmati")
    assert viewer.get("/api/data/children").json()["total"] == 3
    # Moving Parsa district under Bagmati moves access with it, with no change to records.
    response = admin.patch(f"/api/organizations/{populated['parsa']}", json={"parent_id": str(populated["bagmati"])})
    assert response.status_code == 200, response.text
    assert viewer.get("/api/data/children").json()["total"] == 4
    assert login("Data Viewer", "madhesh").get("/api/data/children").json()["total"] == 0
    cycle = {"parent_id": str(populated["dolakha_bhimeshwor_m"])}
    assert admin.patch(f"/api/organizations/{populated['dolakha']}", json=cycle).status_code == 422
    duplicate = {
        "name": "X", "code": "dolakha", "organization_type": "district", "parent_id": str(populated["bagmati"]),
    }  # fmt: skip
    assert admin.post("/api/organizations", json=duplicate).status_code == 409


def test_production_refuses_unsafe_settings():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(environment="production", secret_key="short", _env_file=None)
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(environment="production", secret_key="x" * 40, cookie_secure=False, _env_file=None)


def test_health_and_settings(login, anonymous):
    assert anonymous.get("/api/health/live").status_code == 200
    assert anonymous.get("/api/health/ready").json() == {"database": True, "redis": True}
    admin = login("Super Administrator", "nepal")
    body = {"platform_name": "Screening", "code_labels": {"mam": "Moderate"}}
    assert admin.put("/api/settings", json=body).status_code == 200
    assert login("Data Viewer", "dolakha").get("/api/settings").json() == body
    health = admin.get("/api/system-health").json()
    assert (health["database"], health["workers"]) == (True, 0)
    worker._last_beat = -100
    worker._record_heartbeat()
    assert admin.get("/api/system-health").json()["workers"] == 1
