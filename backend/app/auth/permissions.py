"""Permission catalogue and initial roles. Roles are data: administrators can add more."""

PERMISSIONS = {
    "dashboard.view": "View dashboards and analytics",
    "data.view": "Browse individual records",
    "data.view_pii": "See names, phone numbers and exact locations unmasked",
    "data.export": "Download records",
    "import.run": "Upload and apply Excel imports",
    "users.manage": "Create and manage users",
    "roles.manage": "Create and edit roles",
    "organizations.manage": "Create and edit organizations",
    "audit.view": "View audit logs",
    "settings.manage": "Change application settings and view system health",
}
_VIEW = ["dashboard.view", "data.view"]
_ADMIN = [*_VIEW, "data.view_pii", "data.export", "users.manage", "audit.view"]
ROLES: dict[str, tuple[str, list[str]]] = {
    "Super Administrator": ("Full access", list(PERMISSIONS)),
    "National Administrator": (
        "Manages the national programme",
        [*_ADMIN, "import.run", "organizations.manage", "settings.manage"],
    ),
    "Province Administrator": ("Manages an assigned province", [*_ADMIN, "import.run"]),
    "District Administrator": ("Manages an assigned district", [*_ADMIN, "import.run"]),
    "Municipality Administrator": ("Manages an assigned municipality", _ADMIN),
    "Data Viewer": ("Views and downloads masked data", [*_VIEW, "data.export"]),
    "Data Analyst": ("Analyses and downloads masked data", [*_VIEW, "data.export"]),
}
