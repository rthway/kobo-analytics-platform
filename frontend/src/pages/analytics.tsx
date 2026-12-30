import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { BarList } from "@/components/charts";
import { FilterBar } from "@/components/filters";
import { Card, Empty, Failed, Field, Loading, PageHeader, Select, Table } from "@/components/ui";
import { api, query } from "@/lib/api";
import { formatNumber, percent } from "@/lib/format";
import { useFilters, useLabels, type Filters } from "@/lib/hooks";
import type { Count } from "@/lib/types";
import { useDashboard } from "./dashboard";

const DIMENSIONS: Record<string, string> = {
  final_status: "Screening status", muac_status: "MUAC status", wfh_status: "Weight-for-height status", oedema: "Oedema",
  previous_status: "Previous status", measured_before: "Measured before", caste: "Caste / ethnicity", disability: "Disability",
  sex: "Sex", age_group: "Age group (months)",
};

function Crosstab({ filters }: { filters: Filters }) {
  const label = useLabels();
  const [row, setRow] = useState("caste");
  const [column, setColumn] = useState("final_status");
  const { data, error } = useQuery({
    queryKey: ["crosstab", row, column, filters],
    queryFn: () => api.get<{ row: string | null; column: string | null; count: number }[]>(`/analytics/crosstab${query({ ...filters, row, column })}`),
  });
  const sum = (match: (c: { row: string | null; column: string | null }) => boolean) => (data ?? []).filter(match).reduce((n, c) => n + c.count, 0);
  const ordered = (key: "row" | "column") => [...new Set(data?.map((c) => c[key]))].sort((a, b) => sum((c) => c[key] === b) - sum((c) => c[key] === a));
  const rows = ordered("row");
  const columns = ordered("column");
  const picker = (name: string, value: string, set: (v: string) => void, other: string) => (
    <Field label={name}>{(p) => (
      <Select {...p} value={value} onChange={(e) => set(e.target.value)}>
        {Object.entries(DIMENSIONS).filter(([k]) => k !== other).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </Select>
    )}</Field>
  );
  return (
    <Card title="Compare two fields" action={<div className="flex gap-2">{picker("Rows", row, setRow, column)}{picker("Columns", column, setColumn, row)}</div>}>
      {error ? <Failed error={error} /> : !data ? <Loading /> : !data.length ? <Empty>No records match these filters</Empty> : (
        <Table label="Comparison">
          <thead><tr><th>{DIMENSIONS[row]}</th>{columns.map((c) => <th key={c ?? ""} className="text-right">{label(c)}</th>)}<th className="text-right">Total</th></tr></thead>
          <tbody>
            {rows.map((r) => {
              const total = sum((c) => c.row === r);
              return (
                <tr key={r ?? ""}>
                  <td className="font-medium">{label(r)}</td>
                  {columns.map((k) => {
                    const n = sum((c) => c.row === r && c.column === k);
                    return (
                      <td key={k ?? ""} className="text-right tabular-nums" style={{ background: `color-mix(in srgb, var(--series-1) ${Math.round((45 * n) / (total || 1))}%, transparent)` }}>
                        {formatNumber(n)} <span className="text-xs text-ink-2">{percent(n, total)}</span>
                      </td>
                    );
                  })}
                  <td className="text-right font-medium tabular-nums">{formatNumber(total)}</td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      )}
      <p className="mt-2 text-xs text-ink-2">Percentages and shading show the share within each row.</p>
    </Card>
  );
}

export default function Analytics() {
  const { filters, setFilter, clear } = useFilters();
  const label = useLabels();
  const { data, error, refetch } = useDashboard(filters);
  const bars = (rows: Count[] = []) => rows.map((r) => ({ key: r.value ?? "", label: label(r.value), value: r.count }));
  return (
    <>
      <PageHeader title="Analytics" description="Breakdowns of every recorded category" />
      <FilterBar filters={filters} setFilter={setFilter} clear={clear} />
      {error ? <Failed error={error} retry={() => void refetch()} /> : !data ? <Loading /> : (
        <div className="space-y-4">
          <Crosstab filters={filters} />
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {["muac_status", "wfh_status", "oedema", "measured_before", "previous_status", "caste", "disability"].map((key) => (
              <Card key={key} title={DIMENSIONS[key]}><BarList items={bars(data.distributions[key])} total={data.totals.children} /></Card>
            ))}
            <Card title="Health worker posts"><BarList items={bars(data.health_worker_posts)} total={data.health_worker_posts.reduce((n, r) => n + r.count, 0)} /></Card>
            <Card title="Data quality warnings"><BarList items={bars(data.quality_flags)} total={data.totals.children} /></Card>
          </div>
        </div>
      )}
    </>
  );
}
