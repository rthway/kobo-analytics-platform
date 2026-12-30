import { vi } from "vitest";
import type { Dashboard, Me, Organization } from "@/lib/types";

const org = (id: string, name: string, organization_type: Organization["organization_type"], path: string[]): Organization => ({
  id, name, organization_type, path, code: id, parent_id: path.at(-2) ?? null, aliases: [], is_active: true,
});
export const ORGS = [
  org("np", "Nepal", "national", ["np"]),
  org("bg", "Bagmati", "province", ["np", "bg"]),
  org("dl", "Dolakha", "district", ["np", "bg", "dl"]),
  org("bh", "Bhimeshwor", "municipality", ["np", "bg", "dl", "bh"]),
];
export const ALL = ["dashboard.view", "data.view", "data.view_pii", "data.export", "import.run", "users.manage", "roles.manage", "organizations.manage", "audit.view", "settings.manage"];
export const me = (over: Partial<Me> = {}): Me => ({
  id: "u1", email: "a@example.org", full_name: "Asha", must_change_password: false, mfa_enabled: false, roles: ["Tester"], permissions: ALL, organizations: [ORGS[0]!], ...over,
});
export const dashboard: Dashboard = {
  totals: { submissions: 1200, children: 123456, needs_attention: 10, measured_before: 5, quality_flagged: 2 },
  period: { first: "2026-01-01", last: "2026-03-01" },
  geography: { level: "province", rows: [{ id: "bg", name: "Bagmati", children: 100, attention: 10 }] },
  trend: [{ month: "2026-01", children: 100, attention: 10 }],
  distributions: { final_status: [{ value: "normal", count: 90 }, { value: "mam", count: 10 }], sex: [{ value: "female", count: 100 }], age_group: [] },
  quality_flags: [], health_worker_posts: [],
};

type Reply = unknown | ((init: RequestInit, url: URL) => unknown);
/** Stubs fetch. Keys are "METHOD /path"; a thrown number becomes that HTTP status. */
export function serve(routes: Record<string, Reply> = {}, user: Me | null = me()) {
  const calls: { key: string; url: URL; body: unknown }[] = [];
  const all: Record<string, Reply> = {
    "POST /auth/refresh": () => { if (!user) throw 401; return { access_token: "t" }; },
    "GET /auth/me": () => user, "GET /settings": { platform_name: "Test Platform", code_labels: { mam: "Moderate" } }, "GET /organizations": ORGS,
    "GET /data/filter-options": { sex: ["female", "male"], final_status: ["normal", "mam"] }, "GET /analytics/dashboard": dashboard, ...routes,
  };
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const url = new URL(input, "http://x");
    const key = `${init.method ?? "GET"} ${url.pathname.replace("/api", "")}`;
    calls.push({ key, url, body: typeof init.body === "string" ? JSON.parse(init.body) : init.body });
    if (!(key in all)) return new Response(JSON.stringify({ detail: `no stub for ${key}` }), { status: 404 });
    try {
      const reply = all[key];
      return new Response(JSON.stringify(typeof reply === "function" ? reply(init, url) : reply), { status: 200 });
    } catch (e) {
      const [status, detail] = Array.isArray(e) ? e : [e, "refused"];
      return new Response(JSON.stringify({ detail }), { status: status as number });
    }
  });
  return calls;
}
