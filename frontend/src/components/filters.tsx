import { useQuery } from "@tanstack/react-query";
import { ChevronDown, X } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { formatBs } from "@/lib/bs";
import { formatDate } from "@/lib/format";
import { useLabels, useOrganizations, type FilterKey, type Filters } from "@/lib/hooks";
import type { Organization } from "@/lib/types";
import { DatePicker } from "./date-picker";
import { Button, Field, Select } from "./ui";

export const FILTER_NAMES: Record<FilterKey, string> = {
  date_from: "From date (BS)", date_to: "To date (BS)", organization_id: "Area", sex: "Sex", age_group: "Age group (months)",
  final_status: "Screening status", muac_status: "MUAC status", wfh_status: "Weight-for-height status",
  measured_before: "Measured before", caste: "Caste / ethnicity", disability: "Disability", quality_flag: "Data quality",
};
/** "15 Poush 2083 BS (30 Dec 2026)" */
export const describeDate = (date: string) => (formatBs(date) ? `${formatBs(date)} (${formatDate(date)})` : formatDate(date));
const LEVELS = ["province", "district", "municipality", "ward"] as const;
const LEVEL_NAMES = { province: "Province", district: "District", municipality: "Municipality", ward: "Ward" };

/** Province → district → municipality → ward selects, offering only areas the API returned to this user. */
export function AreaFilter({ value, onChange }: { value?: string; onChange: (id?: string) => void }) {
  const organizations = useOrganizations().data ?? [];
  const byId = new Map(organizations.map((o) => [o.id, o]));
  const selected = value ? byId.get(value) : undefined;
  const path = selected?.path ?? [];
  const options = (level: (typeof LEVELS)[number]): Organization[] => {
    const above = path.map((id) => byId.get(id)).filter((o) => o && LEVELS.indexOf(o.organization_type as never) < LEVELS.indexOf(level));
    const parent = above.at(-1);
    return organizations.filter((o) => o.organization_type === level && (!parent || o.path.includes(parent.id)));
  };
  return LEVELS.map((level) => {
    const list = options(level);
    // Wards of every municipality at once would be meaningless ("Ward 1" many times).
    const usable = list.length > 0 && (level !== "ward" || new Set(list.map((o) => o.parent_id)).size === 1);
    if (!usable) return null;
    const current = path.find((id) => byId.get(id)?.organization_type === level) ?? "";
    const parentId = path.filter((id) => byId.has(id) && LEVELS.indexOf(byId.get(id)!.organization_type as never) < LEVELS.indexOf(level)).at(-1);
    return (
      <Field key={level} label={LEVEL_NAMES[level]}>
        {(p) => (
          <Select {...p} value={current} onChange={(e) => onChange(e.target.value || (byId.get(parentId ?? "")?.organization_type === "national" ? undefined : parentId))}>
            <option value="">All</option>
            {list.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </Select>
        )}
      </Field>
    );
  });
}

export function FilterBar({ filters, setFilter, clear }: { filters: Filters; setFilter: (key: FilterKey, value?: string) => void; clear: () => void }) {
  const label = useLabels();
  const options = useQuery({ queryKey: ["filter-options"], queryFn: () => api.get<Record<string, string[]>>("/data/filter-options"), staleTime: 60_000 }).data;
  const organizations = useOrganizations().data;
  const [more, setMore] = useState(false);
  const active = Object.entries(filters) as [FilterKey, string][];
  const select = (key: FilterKey) => (
    <Field key={key} label={FILTER_NAMES[key]}>
      {(p) => (
        <Select {...p} value={filters[key] ?? ""} onChange={(e) => setFilter(key, e.target.value)}>
          <option value="">All</option>
          {key === "quality_flag" && <option value="any">Any warning</option>}
          {options?.[key]?.map((v) => <option key={v} value={v}>{label(v)}</option>)}
        </Select>
      )}
    </Field>
  );
  const describe = (key: FilterKey, value: string) => {
    if (key === "organization_id") return organizations?.find((o) => o.id === value)?.name ?? "Selected area";
    if (key.startsWith("date")) return describeDate(value);
    return value === "any" ? "Any warning" : label(value);
  };
  return (
    <section aria-label="Filters" className="mb-4 rounded-lg border border-line bg-surface p-3">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
        <Field label={FILTER_NAMES.date_from}>{(p) => <DatePicker id={p.id} max={filters.date_to} value={filters.date_from} onChange={(date) => setFilter("date_from", date)} />}</Field>
        <Field label={FILTER_NAMES.date_to}>{(p) => <DatePicker id={p.id} min={filters.date_from} value={filters.date_to} onChange={(date) => setFilter("date_to", date)} />}</Field>
        <AreaFilter value={filters.organization_id} onChange={(id) => setFilter("organization_id", id)} />
        {select("sex")}
        {select("final_status")}
        {more && (["age_group", "muac_status", "wfh_status", "measured_before", "caste", "disability", "quality_flag"] as const).map(select)}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="ghost" size="sm" onClick={() => setMore(!more)} aria-expanded={more}>
          <ChevronDown className={more ? "rotate-180" : ""} />{more ? "Fewer filters" : "More filters"}
        </Button>
        {active.map(([key, value]) => (
          <button key={key} type="button" onClick={() => setFilter(key, undefined)} className="inline-flex items-center gap-1 rounded-full bg-brand-soft px-2.5 py-1 text-xs text-brand" aria-label={`Remove filter ${FILTER_NAMES[key]}`}>
            {FILTER_NAMES[key]}: {describe(key, value)}<X className="size-3" aria-hidden />
          </button>
        ))}
        {active.length > 0 && <Button variant="ghost" size="sm" onClick={clear}>Clear all</Button>}
      </div>
    </section>
  );
}
