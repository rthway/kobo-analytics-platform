import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { BarList, TrendChart } from "@/components/charts";
import { FilterBar } from "@/components/filters";
import { Card, Failed, Loading, PageHeader } from "@/components/ui";
import { api, query } from "@/lib/api";
import { cn, formatDate, formatNumber, percent } from "@/lib/format";
import { useFilters, useLabels, type Filters } from "@/lib/hooks";
import type { Count, Dashboard as Data } from "@/lib/types";

export const useDashboard = (filters: Filters) =>
  useQuery({ queryKey: ["dashboard", filters], queryFn: () => api.get<Data>(`/analytics/dashboard${query(filters)}`), placeholderData: keepPreviousData });

function Kpi({ label, value, note, to }: { label: string; value: number; note: string; to?: string }) {
  const body = (
    <>
      <p className="text-xs font-medium text-ink-2">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{formatNumber(value)}</p>
      <p className="mt-0.5 text-xs text-ink-2">{note}</p>
    </>
  );
  const style = "block rounded-lg border border-line bg-surface p-4";
  return to ? <Link to={to} className={cn(style, "hover:border-brand")}>{body}</Link> : <div className={style}>{body}</div>;
}

export default function Dashboard() {
  const { filters, setFilter, clear } = useFilters();
  const label = useLabels();
  const { data, error, refetch, isPlaceholderData } = useDashboard(filters);
  const bars = (rows: Count[] = [], key?: keyof Filters) =>
    rows.map((r) => ({ key: r.value ?? "", label: label(r.value), value: r.count, onClick: key && r.value ? () => setFilter(key, r.value!) : undefined }));
  const plural = { national: "country", province: "province", district: "district", municipality: "municipality", ward: "ward" };
  return (
    <>
      <PageHeader title="Dashboard" description={data?.period.first ? `Program dates ${formatDate(data.period.first)} to ${formatDate(data.period.last)}` : "Nutrition screening"} />
      <FilterBar filters={filters} setFilter={setFilter} clear={clear} />
      {error ? <Failed error={error} retry={() => void refetch()} /> : !data ? <Loading /> : (
        <div className={cn("space-y-4 transition-opacity", isPlaceholderData && "opacity-60")} aria-busy={isPlaceholderData}>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            <Kpi label="Submissions" value={data.totals.submissions} note="Forms sent from the field" />
            <Kpi label="Children screened" value={data.totals.children} note={data.totals.submissions ? `${(data.totals.children / data.totals.submissions).toFixed(1)} per submission` : "–"} />
            <Kpi label="Needs attention" value={data.totals.needs_attention} note={`${percent(data.totals.needs_attention, data.totals.children)} not recorded as normal`} />
            <Kpi label="Measured before" value={data.totals.measured_before} note={`${percent(data.totals.measured_before, data.totals.children)} of children`} />
            <Kpi label="Data quality warnings" value={data.totals.quality_flagged} note="Children with a suspicious value" to={`/data${query({ ...filters, quality_flag: "any" })}`} />
          </div>
          <div className="grid gap-4 xl:grid-cols-3">
            <Card title="Children screened per month" className="xl:col-span-2"><TrendChart data={data.trend} /></Card>
            <Card title="Screening status"><BarList items={bars(data.distributions.final_status, "final_status")} total={data.totals.children} /></Card>
          </div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <Card title={`Children by ${plural[data.geography.level]}`}>
              <BarList
                total={data.totals.children}
                items={data.geography.rows.map((r) => ({
                  key: r.id ?? "none", label: r.name, value: r.children, note: `${formatNumber(r.attention)} need attention (${percent(r.attention, r.children)})`,
                  onClick: r.id && r.id !== filters.organization_id ? () => setFilter("organization_id", r.id!) : undefined,
                }))}
              />
            </Card>
            <Card title="Age group (months)"><BarList items={bars(data.distributions.age_group, "age_group")} total={data.totals.children} /></Card>
            <Card title="Sex"><BarList items={bars(data.distributions.sex, "sex")} total={data.totals.children} /></Card>
          </div>
          <p className="text-xs text-ink-2">“Needs attention” counts children whose final status in the form is anything other than normal. The form does not record follow-up visits, so follow-up completion cannot be shown.</p>
        </div>
      )}
    </>
  );
}
