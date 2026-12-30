import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { DatePicker } from "@/components/date-picker";
import { Card, Empty, Failed, Field, Loading, PageHeader, Pager, Select, Table } from "@/components/ui";
import { api, query } from "@/lib/api";
import { formatTime } from "@/lib/format";
import type { AuditEntry } from "@/lib/types";

const GROUPS = { "auth.": "Sign-in and security", "import.": "Imports", "export.": "Downloads", "user.": "User changes", "role.": "Role changes", "organization.": "Organization changes", "settings.": "Settings" };
const text = (value: unknown): string => (Array.isArray(value) ? value.join(", ") : value && typeof value === "object" ? Object.entries(value).map(([k, v]) => `${k}=${text(v)}`).join(", ") : String(value));

export default function Audit() {
  const [filters, setFilters] = useState({ action: "", date_from: "", date_to: "" });
  const [page, setPage] = useState(1);
  const { data, error } = useQuery({ queryKey: ["audit", filters, page], queryFn: () => api.get<{ total: number; items: AuditEntry[] }>(`/audit-logs${query({ ...filters, page })}`), placeholderData: keepPreviousData });
  const set = (change: Partial<typeof filters>) => { setFilters({ ...filters, ...change }); setPage(1); };
  return (
    <>
      <PageHeader title="Audit Logs" description="Who did what, and when. Entries cannot be changed or deleted." />
      <Card>
        <div className="mb-3 grid gap-3 sm:grid-cols-3 lg:max-w-2xl">
          <Field label="Activity">{(p) => <Select {...p} value={filters.action} onChange={(e) => set({ action: e.target.value })}><option value="">All</option>{Object.entries(GROUPS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
          <Field label="From date (BS)">{(p) => <DatePicker id={p.id} max={filters.date_to} value={filters.date_from} onChange={(date_from) => set({ date_from })} />}</Field>
          <Field label="To date (BS)">{(p) => <DatePicker id={p.id} min={filters.date_from} value={filters.date_to} onChange={(date_to) => set({ date_to })} />}</Field>
        </div>
        {error ? <Failed error={error} /> : !data ? <Loading /> : !data.items.length ? <Empty>No activity matches</Empty> : (
          <>
            <Table label="Audit log">
              <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Details</th><th>IP address</th></tr></thead>
              <tbody>{data.items.map((a) => (
                <tr key={a.id}><td className="whitespace-nowrap">{formatTime(a.created_at)}</td><td>{a.user_email ?? "–"}</td><td className="whitespace-nowrap">{a.action}</td><td className="max-w-lg text-xs break-words text-ink-2">{Object.entries(a.details).map(([k, v]) => `${k}: ${text(v)}`).join(" · ")}</td><td>{a.ip_address ?? "–"}</td></tr>
              ))}</tbody>
            </Table>
            <Pager page={page} pageSize={50} total={data.total} onPage={setPage} />
          </>
        )}
      </Card>
    </>
  );
}
