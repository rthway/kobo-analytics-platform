import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { App } from "@/app";
import { BS_YEARS, daysInMonth, formatBs, nepalDay, toBs, toIso } from "@/lib/bs";
import { formatDate, formatNumber, labelFor } from "@/lib/format";
import { dashboard, me, serve } from "./server";

const open = (path = "/") => {
  history.replaceState(null, "", path);
  render(<App />);
  return userEvent.setup();
};

describe("signing in", () => {
  it("validates, reports a refusal, asks for a code, then opens the dashboard", async () => {
    let attempt = 0;
    const calls = serve({
      "POST /auth/login": () => {
        attempt += 1;
        if (attempt === 1) throw [401, "Email or password is incorrect"];
        if (attempt === 2) throw [401, "mfa_required"];
        return { access_token: "t" };
      },
      "GET /auth/me": me(),
    }, null);
    const user = open();
    const submit = await screen.findByRole("button", { name: "Sign in" });
    await user.click(submit);
    expect(await screen.findByText("Enter your email")).toBeVisible();
    await user.type(screen.getByLabelText("Email"), "a@example.org");
    await user.type(screen.getByLabelText("Password"), "secret");
    await user.click(submit);
    expect(await screen.findByRole("alert")).toHaveTextContent("incorrect");
    await user.click(submit);
    await user.type(await screen.findByLabelText("6-digit code"), "123456");
    await user.click(submit);
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeVisible();
    expect(calls.filter((c) => c.key === "POST /auth/login").at(-1)?.body).toMatchObject({ otp: "123456" });
    expect(JSON.stringify({ ...localStorage })).not.toContain("token");
  });

  it("forces a temporary password to be replaced", async () => {
    serve({}, me({ must_change_password: true }));
    const user = open();
    await user.type(await screen.findByLabelText("New password"), "short");
    await user.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Use at least 12 characters")).toBeVisible();
    expect(screen.queryByRole("navigation")).toBeNull();
  });
});

describe("navigation", () => {
  it("shows only permitted pages and blocks direct links to others", async () => {
    serve({}, me({ permissions: ["dashboard.view", "data.view"] }));
    open("/users");
    expect(await screen.findByText("You do not have access to this page.")).toBeVisible();
    const links = within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link").map((l) => l.textContent);
    expect(links).toEqual(["Dashboard", "Data Explorer", "Analytics", "Settings"]);
  });
});

describe("dashboard", () => {
  it("shows figures, filters through the API and drills down", async () => {
    const calls = serve();
    const user = open();
    expect(await screen.findByText("1,23,456")).toBeVisible();
    expect(screen.getAllByText("Moderate").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: /^Bagmati/ }));
    await waitFor(() => expect(calls.at(-1)?.url.searchParams.get("organization_id")).toBe("bg"));
    expect(screen.getByLabelText("Province")).toHaveValue("bg");
    await user.selectOptions(screen.getByLabelText("District"), "dl");
    await waitFor(() => expect(calls.at(-1)?.url.searchParams.get("organization_id")).toBe("dl"));
    await user.selectOptions(screen.getByLabelText("District"), "");
    await waitFor(() => expect(location.search).toBe("?organization_id=bg"));
    await user.click(screen.getByRole("button", { name: "Clear all" }));
    await waitFor(() => expect(location.search).toBe(""));
  });

  it("handles errors and empty results", async () => {
    serve({ "GET /analytics/dashboard": () => { throw [403, "Not allowed here"]; } });
    open();
    expect(await screen.findByRole("alert")).toHaveTextContent("Not allowed here");
  });

  it("shows an empty state", async () => {
    serve({ "GET /analytics/dashboard": { ...dashboard, totals: { submissions: 0, children: 0, needs_attention: 0, measured_before: 0, quality_flagged: 0 }, trend: [], distributions: {}, geography: { level: "ward", rows: [] } } });
    open();
    expect((await screen.findAllByText("No records match these filters")).length).toBeGreaterThan(1);
  });
});

describe("data explorer", () => {
  const records = {
    total: 60,
    items: [{ id: "r1", child_name: "***", sex: "female", final_status: "mam", quality_flags: ["zscore_implausible"] }],
    columns: [
      { key: "child_name", label: "Child name", kind: "text", masked: true }, { key: "sex", label: "Sex", kind: "code", masked: false },
      { key: "final_status", label: "Final status", kind: "code", masked: false }, { key: "quality_flags", label: "Quality flags", kind: "list", masked: false },
    ],
  };
  it("pages, sorts and searches on the server, hides masked values, and exports visible columns", async () => {
    const calls = serve({ "GET /data/children": records, "POST /exports": { id: "e1" }, "GET /exports": [] });
    const user = open("/data?sex=female");
    expect(await screen.findByText("Hidden")).toBeVisible();
    const last = () => calls.filter((c) => c.key === "GET /data/children").at(-1)!.url.searchParams;
    expect(last().get("sex")).toBe("female");
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(last().get("page")).toBe("2"));
    await user.click(screen.getByRole("button", { name: "Sex" }));
    await waitFor(() => expect([last().get("sort"), last().get("page")]).toEqual(["sex", "1"]));
    expect(screen.queryByRole("button", { name: "Child name" })).toBeNull();
    await user.type(screen.getByLabelText("Search"), "abc");
    await waitFor(() => expect(last().get("search")).toBe("abc"));
    await user.click(screen.getByRole("button", { name: "Columns" }));
    await user.click(await screen.findByRole("menuitemcheckbox", { name: "Child name" }));
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Download" }));
    await user.click(within(await screen.findByRole("group", { name: "Columns shown" })).getByRole("menuitem", { name: "CSV" }));
    expect(await screen.findByRole("heading", { name: "Reports" })).toBeVisible();
    expect(calls.find((c) => c.key === "POST /exports")?.body).toEqual({
      entity: "children", file_format: "csv", filters: { sex: "female" }, columns: ["sex", "final_status", "quality_flags"],
    });
  });
  it("offers pages of up to 100,000 rows, requesting only the columns shown and drawing only some rows", async () => {
    const many = { ...records, total: 100_000, items: Array.from({ length: 5000 }, (_, i) => ({ ...records.items[0], id: `r${i}` })) };
    const calls = serve({ "GET /data/children": (_: unknown, url: URL) => (url.searchParams.get("page_size") === "5000" ? many : records) });
    const user = open("/data");
    await screen.findByText("Hidden");
    const size = screen.getByLabelText("Rows per page");
    expect(within(size).getAllByRole("option").map((o) => (o as HTMLOptionElement).value)).toEqual(["25", "50", "100", "200", "500", "1000", "5000", "20000", "100000"]);
    await user.selectOptions(size, "5000");
    expect(await screen.findByText("Page 1 of 20")).toBeVisible();
    const last = calls.filter((c) => c.key === "GET /data/children").at(-1)!.url.searchParams;
    expect([last.get("page_size"), last.getAll("columns")]).toEqual(["5000", ["child_name", "sex", "final_status", "quality_flags"]]);
    expect(screen.getByRole("table")).toHaveAttribute("aria-rowcount", "5001");
    expect(screen.getAllByRole("row").length).toBeLessThan(200);
  });
});

describe("Nepali dates", () => {
  it("converts both ways for every month it knows", () => {
    for (const year of BS_YEARS) for (let month = 1; month <= 12; month++) for (const day of [1, daysInMonth(year, month)]) expect(toBs(toIso({ year, month, day }))).toEqual({ year, month, day });
    expect(formatBs("2015-04-25")).toBe("12 Baisakh 2072 BS");
    expect(formatBs("2026-12-30")).toBe("15 Poush 2083 BS");
    expect([toBs("1943-04-13"), toBs(""), toBs(null)]).toEqual([null, null, null]);
    expect(nepalDay("2026-12-29T18:15:00Z")).toBe("2026-12-30");
  });
  it("picks a BS day and filters with the Gregorian date", async () => {
    const calls = serve();
    const user = open("/?date_from=2026-12-20");
    expect(await screen.findByRole("button", { name: /Remove filter From date/ })).toHaveTextContent("5 Poush 2083 BS (20 Dec 2026)");
    await user.click(screen.getByLabelText("To date (BS)"));
    const calendar = within(await screen.findByRole("dialog", { name: "Choose a date (BS)" }));
    await user.selectOptions(calendar.getByLabelText("Year (BS)"), "2083");
    await user.selectOptions(calendar.getByLabelText("Month"), "9");
    expect(calendar.getByRole("button", { name: /^4 Poush 2083/ })).toBeDisabled(); // before "From date"
    await user.click(calendar.getByRole("button", { name: "15 Poush 2083 BS, 30 Dec 2026" }));
    await waitFor(() => expect(calls.at(-1)?.url.searchParams.get("date_to")).toBe("2026-12-30"));
    expect(screen.getByLabelText("To date (BS)")).toHaveTextContent("15 Poush 2083");
  });
});

describe("import", () => {
  const batch = {
    id: "b1", file_name: "export.xlsx", status: "ready", uploaded_by: "a@example.org", issue_count: 0, issues: [],
    targets: [
      { kind: "submission", optional: false, fields: [{ name: "_uuid", type: "uuid", required: true, automatic: true }, { name: "province", type: "code", required: true, automatic: false }] },
      { kind: "child", optional: false, fields: [{ name: "sex", type: "code", required: false, automatic: false }, { name: "weight", type: "number", required: false, automatic: false }] },
    ],
    layout: {
      selected: { submission: "Main", child: "child" },
      sheets: [
        { name: "Main", columns: [{ name: "_uuid", type: "text" }, { name: "Region", type: "text" }], suggested: { submission: { _uuid: "_uuid" } } },
        { name: "child", columns: [{ name: "sex", type: "text" }, { name: "Mass", type: "number" }], suggested: { child: { sex: "sex" } } },
      ],
    },
    field_mapping: { submission: { sheet: "Main", fields: { _uuid: "_uuid", province: "Region" } }, child: { sheet: "child", fields: { sex: "sex" } } },
    preview: {
      sheets: { child: 3 }, columns: { child: [{ name: "x", mapped_to: null, is_new: true }] },
      counts: { total: 5, valid: 4, invalid: 0, new: 2, existing: 2, updated: 1, unchanged: 1, conflicts: 0, geography_failures: 1, duplicates_in_file: 0, missing_required: 0, warnings: 0, children: 3, quality_flagged: 0 },
      missing_organizations: [{ type: "province", path: ["madhesh"] }], sample: [],
    },
  };
  it("asks for field matches first, and requires the required ones", async () => {
    let status = "matching";
    const calls = serve({
      "GET /imports/b1": () => ({ ...batch, status, ...(status === "matching" && { preview: null, field_mapping: null }) }),
      "PUT /imports/b1/mapping": () => { status = "ready"; return { id: "b1" }; },
    });
    const user = open("/import/b1");
    const next = await screen.findByRole("button", { name: "Confirm matches and preview" });
    expect(next).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^Import \d/ })).toBeNull();
    await user.selectOptions(screen.getByLabelText("Column for province"), "Region");
    expect(within(screen.getByLabelText("Column for weight")).getByRole("option", { name: /^sex/ })).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Column for weight"), "Mass");
    await user.click(next);
    expect(await screen.findByRole("button", { name: "Import 3 submissions" })).toBeEnabled();
    expect(calls.find((c) => c.key.startsWith("PUT"))?.body).toEqual({
      submission: { sheet: "Main", fields: { _uuid: "_uuid", province: "Region" } }, child: { sheet: "child", fields: { sex: "sex", weight: "Mass" } },
    });
    await user.click(screen.getByRole("button", { name: "Change field matches" }));
    expect(await screen.findByLabelText("Column for province")).toHaveValue("Region");
  });
  it("updates only the ticked columns, with location fields together", async () => {
    let status = "matching";
    const targets = batch.targets.map((t) => ({ ...t, fields: [...t.fields, ...(t.kind === "submission" ? [{ name: "palika", type: "code", required: true, automatic: false }] : [])].map((f) => ({ ...f, updatable: !f.automatic })) }));
    const mapping = { submission: { sheet: "Main", fields: { _uuid: "_uuid", province: "Region", palika: "Town" } }, child: { sheet: "child", fields: { sex: "sex", weight: "Mass" } } };
    const chosen = { submission: { ...mapping.submission, update: ["province", "palika"] }, child: { ...mapping.child, update: ["weight"] } };
    const calls = serve({
      "GET /imports/b1": () => ({ ...batch, targets, status, field_mapping: status === "matching" ? mapping : chosen, ...(status === "matching" && { preview: null }) }),
      "PUT /imports/b1/mapping": () => { status = "ready"; return { id: "b1" }; },
      "POST /imports/b1/confirm": { id: "b1" },
    });
    const user = open("/import/b1");
    expect(await screen.findByLabelText(/All matched columns/)).toBeChecked();
    expect(screen.queryByLabelText("Update weight")).toBeNull();
    await user.click(screen.getByLabelText(/Only the columns I choose/));
    const next = screen.getByRole("button", { name: "Confirm matches and preview" });
    expect(next).toBeDisabled();
    await user.click(screen.getByLabelText("Update sex"));
    await user.selectOptions(screen.getByLabelText("Column for sex"), "");
    expect(screen.getByLabelText("Update sex")).toBeDisabled();
    expect(next).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Column for sex"), "sex");
    await user.click(screen.getByLabelText("Update weight"));
    await user.click(screen.getByLabelText("Update province"));
    expect(screen.getByLabelText("Update palika")).toBeChecked();
    await user.click(next);
    expect(await screen.findByText("Province, Palika, Weight (kg)")).toBeInTheDocument();
    expect(calls.find((c) => c.key.startsWith("PUT"))?.body).toEqual(chosen);
    await user.click(screen.getByLabelText(/do not add new records/));
    expect(screen.queryByLabelText(/Create these areas/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Import 1 submissions" }));
    await waitFor(() => expect(calls.find((c) => c.key.endsWith("confirm"))?.body).toEqual({ mode: "update_only", create_missing_organizations: false }));
  });
  it("uploads, previews, and saves only after explicit choices", async () => {
    const calls = serve({ "POST /imports": { id: "b1" }, "GET /imports/b1": batch, "POST /imports/b1/confirm": { id: "b1" } });
    const user = open("/import");
    await user.upload(await screen.findByLabelText(/Choose an .xlsx/), new File(["x"], "export.xlsx"));
    expect(await screen.findByRole("button", { name: "Import 3 submissions" })).toBeEnabled();
    await user.click(screen.getByLabelText(/Leave them unchanged/));
    await user.click(screen.getByLabelText(/Create these areas/));
    await user.click(screen.getByRole("button", { name: "Import 3 submissions" }));
    await waitFor(() => expect(calls.find((c) => c.key.endsWith("confirm"))?.body).toEqual({ mode: "insert_only", create_missing_organizations: true }));
  });
});

describe("user management", () => {
  it("creates a user and shows the temporary password once", async () => {
    const roles = { roles: [{ id: "r1", name: "Data Viewer", description: "", permissions: [], is_system: true, grantable: true }, { id: "r2", name: "Boss", description: "", permissions: [], is_system: true, grantable: false }], permissions: [] };
    const calls = serve({ "GET /users": { total: 0, items: [] }, "GET /roles": roles, "POST /users": { temporary_password: "Temp-123" } });
    const user = open("/users");
    await user.click(await screen.findByRole("button", { name: "Add user" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Create user" }));
    expect(await dialog.findByText("Choose at least one area")).toBeVisible();
    await user.type(dialog.getByLabelText("Full name"), "Bina");
    await user.type(dialog.getByLabelText("Email"), "b@example.org");
    expect(dialog.getByLabelText("Boss")).toBeDisabled();
    await user.click(dialog.getByLabelText("Data Viewer"));
    await user.click(dialog.getByLabelText(/^Dolakha/));
    await user.click(dialog.getByRole("button", { name: "Create user" }));
    expect(await screen.findByText("Temp-123")).toBeVisible();
    expect(calls.find((c) => c.key === "POST /users")?.body).toEqual({ email: "b@example.org", full_name: "Bina", role_ids: ["r1"], organization_ids: ["dl"] });
  });
});

describe("formatting", () => {
  it("is consistent", () => {
    expect(formatDate("2026-01-05")).toBe("5 Jan 2026");
    expect(formatNumber(1234567)).toBe("12,34,567");
    expect([labelFor(null), labelFor("mam"), labelFor("brahmin_chhetri"), labelFor("6-23"), labelFor("yes"), labelFor("x", { x: "Y" })]).toEqual(["Not recorded", "MAM", "Brahmin chhetri", "6-23", "Yes", "Y"]);
  });
});
