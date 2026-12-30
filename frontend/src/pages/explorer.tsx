import * as Menu from "@radix-ui/react-dropdown-menu";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { flexRender, getCoreRowModel, useReactTable, type ColumnDef, type Row, type VisibilityState } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, ArrowUp, Check, Columns3, Download, EyeOff } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { FilterBar } from "@/components/filters";
import { Alert, Badge, Button, Card, Empty, Failed, Input, Loading, PageHeader, Pager, Select, Table } from "@/components/ui";
import { api, query } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn, formatDate, formatNumber, formatTime } from "@/lib/format";
import { useFilters, useLabels } from "@/lib/hooks";
import type { Column, Records } from "@/lib/types";

const ENTITIES = { children: "Children", submissions: "Submissions", health_workers: "Health workers" };
const PAGE_SIZES = [25, 50, 100, 200, 500, 1000, 5000, 20_000, 100_000];
/** Above this, only the rows on screen are drawn and only the columns shown are requested. */
const LARGE = 200;
const HIDDEN_AT_FIRST: VisibilityState = {
  province: false, district: false, dob: false, height_cm: false, weight_kg: false,
  caste: false, disability: false, previous_status: false, method: false, height_corrected_cm: false, wfh_status: false, oedema: false,
  submission_time: false, kobo_id: false, root_uuid: false, form_version: false, gps_precision: false, started_at: false, ended_at: false, kobo_status: false,
};

function Cell({ column, value, label }: { column: Column; value: unknown; label: (v: string | null) => string }) {
  if (column.masked) return <span className="inline-flex items-center gap-1 text-ink-2" title="You do not have permission to see this"><EyeOff className="size-3.5" aria-hidden />Hidden</span>;
  if (value === null || value === undefined || value === "") return <span className="text-ink-2">–</span>;
  if (column.kind === "list") return <span className="flex flex-wrap gap-1">{(value as string[]).map((v) => <Badge key={v} tone="warn">{label(v)}</Badge>)}</span>;
  if (column.kind === "date") return formatDate(String(value));
  if (column.kind === "datetime") return formatTime(String(value));
  if (column.kind === "code") return column.key === "final_status" && value !== "normal" ? <Badge tone="danger">{label(String(value))}</Badge> : label(String(value));
  return column.kind === "number" ? String(Number(value)) : String(value);
}

type RecordRow = Row<Record<string, unknown>>;
const cells = (row: RecordRow) => row.getVisibleCells().map((c) => <td key={c.id} className="whitespace-nowrap">{flexRender(c.column.columnDef.cell, c.getContext())}</td>);

/** Draws the rows near the visible part of the scroll area; empty rows above and below keep the scrollbar right. */
function VirtualRows({ rows, scroll }: { rows: RecordRow[]; scroll: RefObject<HTMLDivElement | null> }) {
  const virtual = useVirtualizer({ count: rows.length, getScrollElement: () => scroll.current, estimateSize: () => 37, overscan: 20, getItemKey: (i) => rows[i]!.id });
  const shown = virtual.getVirtualItems();
  const before = shown[0]?.start ?? 0;
  const after = virtual.getTotalSize() - (shown.at(-1)?.end ?? 0);
  return (
    <tbody>
      {before > 0 && <tr aria-hidden style={{ height: before }} />}
      {shown.map((v) => <tr key={v.key} ref={virtual.measureElement} data-index={v.index} aria-rowindex={v.index + 2} className="hover:bg-muted/50">{cells(rows[v.index]!)}</tr>)}
      {after > 0 && <tr aria-hidden style={{ height: after }} />}
    </tbody>
  );
}

export default function Explorer() {
  const { can } = useAuth();
  const label = useLabels();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { filters, setFilter, clear } = useFilters();
  const [entity, setEntity] = useState<keyof typeof ENTITIES>("children");
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  const [sort, setSort] = useState<{ key: string; direction: "asc" | "desc" } | null>(null);
  const [pageSize, setPageSize] = useState(25);
  const [visibility, setVisibility] = useState(HIDDEN_AT_FIRST);
  const page = Math.max(1, Number(params.get("page")) || 1);
  const setPage = (n: number) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("page", String(n));
      return next;
    });

  useEffect(() => {
    const timer = setTimeout(() => {
      if (search !== term) {
        setTerm(search);
        setPage(1);
      }
    }, 350);
    return () => clearTimeout(timer);
  });

  const large = pageSize > LARGE;
  const scroll = useRef<HTMLDivElement>(null);
  const [known, setKnown] = useState<{ entity: string; keys: string[] } | null>(null);
  const wanted = large && known?.entity === entity ? known.keys.filter((k) => visibility[k] !== false) : undefined;
  const request = { ...filters, search: term, sort: sort?.key, direction: sort?.direction, page, page_size: pageSize, columns: wanted };
  const { data, error, refetch, isPlaceholderData } = useQuery({
    queryKey: ["records", entity, request],
    queryFn: () => api.get<Records>(`/data/${entity}${query(request)}`),
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[1] === entity ? keepPreviousData(previous) : undefined),
    // Large pages are not kept once left, nor compared row by row with the previous one.
    ...(large && { gcTime: 0, structuralSharing: false }),
  });
  useEffect(() => {
    if (data && !isPlaceholderData) setKnown((k) => (k?.entity === entity ? k : { entity, keys: data.columns.map((c) => c.key) }));
  }, [data, isPlaceholderData, entity]);
  const place = JSON.stringify({ ...request, entity, columns: undefined });
  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = 0;
  }, [place]);
  const columns = useMemo<ColumnDef<Record<string, unknown>>[]>(
    () => (data?.columns ?? []).map((c) => ({ id: c.key, accessorFn: (row) => row[c.key], header: c.label, cell: (info) => <Cell column={c} value={info.getValue()} label={label} /> })),
    [data?.columns, label],
  );
  const table = useReactTable({
    data: data?.items ?? [], columns, state: { columnVisibility: visibility }, onColumnVisibilityChange: setVisibility,
    getCoreRowModel: getCoreRowModel(), manualPagination: true, manualSorting: true, getRowId: (row) => String(row.id),
  });
  const { rows } = table.getRowModel();
  const drawAll = rows.length <= LARGE;
  const exportJob = useMutation({
    mutationFn: ({ file_format, all }: { file_format: string; all: boolean }) =>
      api.post("/exports", { entity, file_format, filters, columns: all ? [] : table.getVisibleLeafColumns().map((c) => c.id) }),
    onSuccess: () => navigate("/reports"),
  });
  const byKey = new Map(data?.columns.map((c) => [c.key, c]));
  const toggleSort = (key: string) => {
    setSort(sort?.key !== key ? { key, direction: "asc" } : sort.direction === "asc" ? { key, direction: "desc" } : null);
    setPage(1);
  };
  const item = "flex cursor-pointer items-center gap-2 rounded px-2.5 py-1.5 outline-none data-highlighted:bg-muted";
  return (
    <>
      <PageHeader title="Data Explorer" description="Individual records in your area">
        <Menu.Root>
          <Menu.Trigger asChild><Button variant="outline"><Columns3 />Columns</Button></Menu.Trigger>
          <Menu.Portal>
            <Menu.Content align="end" sideOffset={6} className="z-50 max-h-96 min-w-60 overflow-y-auto rounded-md border border-line bg-surface p-1 shadow-lg">
              {table.getAllLeafColumns().map((c) => (
                <Menu.CheckboxItem key={c.id} className={item} checked={c.getIsVisible()} onCheckedChange={(v) => c.toggleVisibility(v)} onSelect={(e) => e.preventDefault()}>
                  <span className="grid size-4 place-items-center rounded border border-line"><Menu.ItemIndicator><Check className="size-3" /></Menu.ItemIndicator></span>
                  {String(c.columnDef.header)}
                </Menu.CheckboxItem>
              ))}
            </Menu.Content>
          </Menu.Portal>
        </Menu.Root>
        {can("data.export") && (
          <Menu.Root>
            <Menu.Trigger asChild><Button busy={exportJob.isPending} disabled={!data?.total}><Download />Download</Button></Menu.Trigger>
            <Menu.Portal>
              <Menu.Content align="end" sideOffset={6} className="z-50 min-w-48 rounded-md border border-line bg-surface p-1 shadow-lg">
                {[{ title: "Columns shown", all: false }, { title: "All columns", all: true }].map(({ title, all }) => (
                  <Menu.Group key={title} aria-label={title}>
                    <Menu.Label className="px-2.5 pt-2 pb-1 text-xs text-ink-2">{title}</Menu.Label>
                    <Menu.Item className={item} onSelect={() => exportJob.mutate({ file_format: "xlsx", all })}>Excel (.xlsx)</Menu.Item>
                    <Menu.Item className={item} onSelect={() => exportJob.mutate({ file_format: "csv", all })}>CSV</Menu.Item>
                  </Menu.Group>
                ))}
              </Menu.Content>
            </Menu.Portal>
          </Menu.Root>
        )}
      </PageHeader>
      {exportJob.error && <div className="mb-4"><Alert>{exportJob.error.message}</Alert></div>}
      <FilterBar filters={filters} setFilter={setFilter} clear={clear} />
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">
          <Select aria-label="Record type" className="w-40" value={entity} onChange={(e) => { setEntity(e.target.value as keyof typeof ENTITIES); setSort(null); setPage(1); }}>
            {Object.entries(ENTITIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
          <Input aria-label="Search" type="search" className="min-w-40 flex-1" maxLength={100} placeholder="Search these records" value={search} onChange={(e) => setSearch(e.target.value)} />
          <Select aria-label="Rows per page" className="w-36" value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}>
            {PAGE_SIZES.map((n) => <option key={n} value={n}>{formatNumber(n)} rows</option>)}
          </Select>
        </div>
        {error ? <Failed error={error} retry={() => void refetch()} /> : !data ? <Loading /> : !data.items.length ? <Empty>No records match these filters</Empty> : (
          <div className={cn("transition-opacity", isPlaceholderData && "opacity-60")} aria-busy={isPlaceholderData}>
            <Table label={ENTITIES[entity]} scrollRef={scroll} rowCount={drawAll ? undefined : rows.length + 1} className={drawAll ? undefined : "max-h-[70dvh] overflow-y-auto"}>
              <thead className={drawAll ? undefined : "sticky top-0 z-10 bg-surface shadow-sm"}>
                {table.getHeaderGroups().map((group) => (
                  <tr key={group.id}>
                    {group.headers.map((h) => {
                      const active = sort?.key === h.id ? sort.direction : null;
                      const sortable = !byKey.get(h.id)?.masked && byKey.get(h.id)?.kind !== "list";
                      return (
                        <th key={h.id} aria-sort={active === "asc" ? "ascending" : active === "desc" ? "descending" : undefined}>
                          {sortable ? (
                            <button type="button" className="inline-flex items-center gap-1 hover:text-ink" onClick={() => toggleSort(h.id)}>
                              {flexRender(h.column.columnDef.header, h.getContext())}
                              {active === "asc" && <ArrowUp className="size-3" />}{active === "desc" && <ArrowDown className="size-3" />}
                            </button>
                          ) : flexRender(h.column.columnDef.header, h.getContext())}
                        </th>
                      );
                    })}
                  </tr>
                ))}
              </thead>
              {drawAll ? <tbody>{rows.map((row) => <tr key={row.id} className="hover:bg-muted/50">{cells(row)}</tr>)}</tbody> : <VirtualRows rows={rows} scroll={scroll} />}
            </Table>
            <Pager page={page} pageSize={pageSize} total={data.total} onPage={setPage} />
          </div>
        )}
      </Card>
    </>
  );
}
