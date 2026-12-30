import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatMonth, formatNumber, percent } from "@/lib/format";
import type { Dashboard } from "@/lib/types";
import { Empty, Table } from "./ui";

export interface BarItem { key: string; label: string; value: number; note?: string; onClick?: () => void }

/** Horizontal bars with the value beside each one: readable without colour, hover or a separate table. */
export function BarList({ items, total, max = 12 }: { items: BarItem[]; total: number; max?: number }) {
  if (!items.length || !total) return <Empty>No records match these filters</Empty>;
  const shown = items.slice(0, max);
  const rest = items.slice(max);
  if (rest.length) shown.push({ key: "__other", label: `${rest.length} others`, value: rest.reduce((sum, i) => sum + i.value, 0) });
  const top = Math.max(...shown.map((i) => i.value), 1);
  return (
    <ul className="space-y-1">
      {shown.map((item) => {
        const row = (
          <>
            <span className="flex items-baseline justify-between gap-3">
              <span className="truncate" title={item.label}>{item.label}</span>
              <span className="shrink-0 tabular-nums">
                {formatNumber(item.value)} <span className="text-xs text-ink-2">{percent(item.value, total)}</span>
              </span>
            </span>
            <span className="mt-1 block h-2 rounded-r bg-muted" aria-hidden>
              <span className="block h-2 min-w-0.5 rounded-r bg-(--series-1)" style={{ width: `${(100 * item.value) / top}%` }} />
            </span>
            {item.note && <span className="mt-0.5 block text-xs text-ink-2">{item.note}</span>}
          </>
        );
        return (
          <li key={item.key}>
            {item.onClick ? (
              <button type="button" onClick={item.onClick} className="block w-full rounded px-1.5 py-1 text-left hover:bg-muted" aria-label={`${item.label}: ${item.value}. Show details`}>
                {row}
              </button>
            ) : (
              <div className="px-1.5 py-1">{row}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function TrendChart({ data }: { data: Dashboard["trend"] }) {
  if (!data.length) return <Empty>No dated records match these filters</Empty>;
  const rows = data.map((d) => ({ month: formatMonth(d.month), attention: d.attention, other: d.children - d.attention }));
  return (
    <>
      <div className="h-64" role="img" aria-label="Children screened per month. The table below has the same numbers.">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} maxBarSize={36}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="month" tickLine={false} axisLine={{ stroke: "var(--line)" }} tick={{ fill: "var(--ink-2)", fontSize: 12 }} />
            <YAxis allowDecimals={false} width={48} tickLine={false} axisLine={false} tick={{ fill: "var(--ink-2)", fontSize: 12 }} tickFormatter={formatNumber} />
            <Tooltip
              cursor={{ fill: "var(--muted)" }}
              formatter={(value) => formatNumber(Number(value))}
              contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 6, color: "var(--ink)" }}
              itemStyle={{ color: "var(--ink)" }}
            />
            <Legend iconType="square" iconSize={10} formatter={(value) => <span style={{ color: "var(--ink-2)" }}>{value}</span>} />
            <Bar isAnimationActive={false} dataKey="other" name="Normal or not recorded" stackId="a" fill="var(--series-1)" stroke="var(--surface)" strokeWidth={1} />
            <Bar isAnimationActive={false} dataKey="attention" name="Needs attention" stackId="a" fill="var(--series-2)" stroke="var(--surface)" strokeWidth={1} radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <details className="mt-2 text-xs">
        <summary className="cursor-pointer text-ink-2">Show as table</summary>
        <Table label="Children screened per month">
          <thead><tr><th>Month</th><th>Screened</th><th>Needs attention</th></tr></thead>
          <tbody>
            {data.map((d) => (
              <tr key={d.month}><td>{formatMonth(d.month)}</td><td>{formatNumber(d.children)}</td><td>{formatNumber(d.attention)}</td></tr>
            ))}
          </tbody>
        </Table>
      </details>
    </>
  );
}
