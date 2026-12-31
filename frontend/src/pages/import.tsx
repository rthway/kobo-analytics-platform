import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileSpreadsheet, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Alert, Badge, Button, Card, Failed, Loading, PageHeader, Table, type Tone } from "@/components/ui";
import { api, download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn, formatDate, formatNumber, formatTime } from "@/lib/format";
import { useLabels } from "@/lib/hooks";
import type { ImportDetail } from "@/lib/types";
import { choosesColumns, FIELDS, Matching } from "./import-matching";

const BUSY = ["analyzing", "queued", "importing"];
const ACTIONS: Record<string, [string, Tone]> = {
  new: ["New", "ok"], update: ["Update", "brand"], unchanged: ["Unchanged", "neutral"], conflict: ["Conflict", "warn"], invalid: ["Invalid", "danger"], unmapped: ["Unknown area", "danger"],
};

function UploadForm() {
  const navigate = useNavigate();
  const [over, setOver] = useState(false);
  const upload = useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return api.post<{ id: string }>("/imports", body);
    },
    onSuccess: ({ id }) => navigate(`/import/${id}`),
  });
  const template = useMutation({ mutationFn: () => download("/imports/template.xlsx", "nutrition-import-template.xlsx") });
  const choose = (file?: File) => file && upload.mutate(file);
  return (
    <Card title="Upload a file" action={<Button size="sm" variant="outline" busy={template.isPending} onClick={() => template.mutate()}><Download />Download template</Button>}>
      {(upload.error ?? template.error) && <div className="mb-3"><Alert>{(upload.error ?? template.error)!.message}</Alert></div>}
      <label
        className={cn("flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed border-line p-10 text-center focus-within:border-brand hover:border-brand", over && "border-brand bg-brand-soft")}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files[0]); }}
      >
        <Upload className="size-6 text-ink-2" aria-hidden />
        <span className="font-medium">{upload.isPending ? "Uploading…" : "Choose an .xlsx file or drop it here"}</span>
        <span className="text-ink-2">You match the fields and check a preview before anything is saved.</span>
        <input type="file" accept=".xlsx" className="sr-only" disabled={upload.isPending} onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      <p className="mt-3 text-xs text-ink-2">Not using KoboToolbox, or correcting a few records? Download the template, fill it in with Excel and upload it here. Its first sheet explains each column.</p>
      <p className="mt-2 text-xs text-ink-2">In KoboToolbox: Data → Downloads → XLS, value format “XML values and headers”, include all versions. Do not edit or re-save that file; its export time decides which version of a record is newer.</p>
    </Card>
  );
}

const Stat = ({ label, value, tone }: { label: string; value: number; tone?: string }) => (
  <div className="rounded-md bg-muted px-3 py-2"><dt className="text-xs text-ink-2">{label}</dt><dd className={cn("text-lg font-semibold tabular-nums", value > 0 && tone)}>{formatNumber(value)}</dd></div>
);

const STEPS = ["Upload", "Match fields", "Preview", "Import"];
const Steps = ({ current }: { current: number }) => (
  <ol className="mb-4 flex flex-wrap gap-x-5 gap-y-2 text-sm" aria-label="Import steps">
    {STEPS.map((name, i) => (
      <li key={name} aria-current={i === current ? "step" : undefined} className={cn("flex items-center gap-2 text-ink-2", i === current && "font-semibold text-ink")}>
        <span className={cn("grid size-6 place-items-center rounded-full border border-line text-xs", i < current && "border-ok text-ok", i === current && "border-brand bg-brand text-brand-ink")}>{i < current ? "✓" : i + 1}</span>{name}
      </li>
    ))}
  </ol>
);

function Confirm({ batch, onRematch }: { batch: ImportDetail; onRematch: () => void }) {
  const { can, me } = useAuth();
  const label = useLabels();
  const navigate = useNavigate();
  const queries = useQueryClient();
  const [mode, setMode] = useState("upsert");
  const [create, setCreate] = useState(false);
  const refresh = () => queries.invalidateQueries({ queryKey: ["import", batch.id] });
  const confirm = useMutation({ mutationFn: () => api.post(`/imports/${batch.id}/confirm`, { mode, create_missing_organizations: create && adds }), onSuccess: refresh });
  const cancel = useMutation({ mutationFn: () => api.post(`/imports/${batch.id}/cancel`), onSuccess: () => navigate("/import") });
  const missing = batch.preview?.missing_organizations ?? [];
  const error = confirm.error ?? cancel.error;
  const c = batch.preview!.counts;
  const adds = mode !== "update_only";
  const willSave = (adds ? c.new! + (create ? c.geography_failures! : 0) : 0) + (mode !== "insert_only" ? c.updated! : 0);
  const columns = Object.values(batch.field_mapping ?? {}).flatMap((m) => m.update ?? []).map((f) => FIELDS[f] ?? label(f));
  if (batch.uploaded_by !== me?.email) return <Alert tone="warn">Only {batch.uploaded_by} can confirm this import.</Alert>;
  return (
    <Card title="Confirm the import">
      <div className="space-y-4">
        {choosesColumns(batch.field_mapping) && <Alert tone="neutral">Only these columns of stored records will change: <strong>{columns.join(", ")}</strong>.</Alert>}
        <fieldset className="space-y-2">
          <legend className="mb-1 text-xs font-medium text-ink-2">Records that already exist</legend>
          {[["upsert", "Update them when this export is newer", "New records are added too. The earlier version is kept in the record's history."], ["update_only", "Update them, and do not add new records", "New records in the file are skipped."], ["insert_only", "Leave them unchanged", "Only new records are added."]].map(([value, title, note]) => (
            <label key={value} className="flex cursor-pointer items-start gap-2">
              <input type="radio" name="mode" className="mt-1" checked={mode === value} onChange={() => setMode(value!)} />
              <span>{title}<span className="block text-xs text-ink-2">{note}</span></span>
            </label>
          ))}
        </fieldset>
        {adds && missing.length > 0 && (
          <Alert tone="warn">
            <p className="font-medium">{formatNumber(c.geography_failures!)} submissions are from areas that are not registered:</p>
            <ul className="my-1 list-disc pl-5">{missing.slice(0, 10).map((m) => <li key={m.path.join()}>{m.path.join(" › ")} ({m.type})</li>)}</ul>
            {can("organizations.manage") ? (
              <label className="flex items-start gap-2">
                <input type="checkbox" className="mt-1" checked={create} onChange={(e) => setCreate(e.target.checked)} />
                <span>Create these areas, including anything below them. If one is a different spelling of an existing area, cancel and add the code as an alias under Organizations instead.</span>
              </label>
            ) : <p>Ask a national administrator to register them. Those rows will not be imported.</p>}
          </Alert>
        )}
        {error && <Alert>{error.message}</Alert>}
        <div className="flex flex-wrap gap-2">
          <Button busy={confirm.isPending} disabled={!willSave} onClick={() => confirm.mutate()}>{willSave ? `Import ${formatNumber(willSave)} submissions` : "Nothing to import"}</Button>
          <Button variant="outline" onClick={onRematch}>Change field matches</Button>
          <Button variant="outline" busy={cancel.isPending} onClick={() => cancel.mutate()}>Cancel this import</Button>
        </div>
      </div>
    </Card>
  );
}

function Batch({ id }: { id: string }) {
  const navigate = useNavigate();
  const queries = useQueryClient();
  const label = useLabels();
  const [rematch, setRematch] = useState(false);
  const { data: batch, error } = useQuery({
    queryKey: ["import", id],
    queryFn: () => api.get<ImportDetail>(`/imports/${id}`),
    refetchInterval: (q) => (q.state.data && BUSY.includes(q.state.data.status) ? 1500 : false),
  });
  const report = useMutation({ mutationFn: () => download(`/imports/${id}/errors.csv`, "issues.csv") });
  const status = batch?.status;
  useEffect(() => {
    if (status !== "completed") return;
    for (const key of ["dashboard", "records", "filter-options", "organizations", "crosstab"]) void queries.invalidateQueries({ queryKey: [key] });
  }, [status, queries]);
  if (error) return <Failed error={error} />;
  if (!batch) return <Loading />;
  const c = batch.preview?.counts;
  const matching = batch.status === "matching" || (batch.status === "ready" && rematch);
  const step = matching ? 1 : batch.status === "analyzing" ? (batch.field_mapping ? 2 : 1) : batch.status === "ready" ? 2 : batch.status === "completed" ? 4 : 3;
  return (
    <div className="space-y-4">
      {!["failed", "cancelled"].includes(batch.status) && <Steps current={step} />}
      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <FileSpreadsheet className="size-5 shrink-0 text-ink-2" aria-hidden />
          <div className="min-w-0 flex-1">
            <p className="font-medium break-words">{batch.file_name}</p>
            <p className="text-xs text-ink-2">{batch.source_exported_at && `Exported ${formatTime(batch.source_exported_at)} · `}Uploaded {formatTime(batch.created_at)} by {batch.uploaded_by}</p>
          </div>
          <Button variant="outline" size="sm" onClick={() => navigate("/import")}>Upload another file</Button>
        </div>
      </Card>
      {BUSY.includes(batch.status) && <Card><Loading label={batch.status === "analyzing" ? "Checking the file…" : "Importing… You can leave this page."} /></Card>}
      {batch.status === "failed" && <Alert>{batch.error}</Alert>}
      {batch.status === "cancelled" && <Alert tone="neutral">This import was cancelled. Nothing was saved.</Alert>}
      {batch.status === "completed" && (
        <Card title="Import finished">
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            <Stat label="Total" value={batch.total_records} /><Stat label="Added" value={batch.inserted_records} tone="text-ok" /><Stat label="Updated" value={batch.updated_records} />
            <Stat label="Skipped" value={batch.skipped_records} /><Stat label="Not imported" value={batch.failed_records} tone="text-danger" />
          </dl>
        </Card>
      )}
      {matching && batch.layout && <Matching key={batch.status} batch={batch} onSaved={() => setRematch(false)} />}
      {batch.status === "ready" && !matching && c && (
        <>
          <Card title="Preview">
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-7">
              <Stat label="Submissions" value={c.total!} /><Stat label="Children" value={c.children!} /><Stat label="Valid" value={c.valid!} /><Stat label="Invalid" value={c.invalid!} tone="text-danger" />
              <Stat label="New" value={c.new!} tone="text-ok" /><Stat label="Already stored" value={c.existing!} /><Stat label="To update" value={c.updated!} /><Stat label="Unchanged (skipped)" value={c.unchanged!} />
              <Stat label="Conflicts (skipped)" value={c.conflicts!} tone="text-warn" /><Stat label="Repeated in file" value={c.duplicates_in_file!} tone="text-danger" /><Stat label="Missing required" value={c.missing_required!} tone="text-danger" />
              <Stat label="Unknown area" value={c.geography_failures!} tone="text-danger" /><Stat label="Unreadable values" value={c.warnings!} tone="text-warn" /><Stat label="Quality warnings" value={c.quality_flagged!} tone="text-warn" />
            </dl>
          </Card>
          <Confirm batch={batch} onRematch={() => setRematch(true)} />
          <Card title="First submissions in the file">
            <Table label="First submissions">
              <thead><tr><th>Row</th><th>Result</th><th>Program date</th><th>Province</th><th>District</th><th>Palika</th><th>Ward</th><th>Children</th></tr></thead>
              <tbody>{batch.preview!.sample.map((s) => (
                <tr key={s.row}><td>{s.row}</td><td><Badge tone={ACTIONS[s.action]?.[1]}>{ACTIONS[s.action]?.[0]}</Badge></td><td className="whitespace-nowrap">{formatDate(s.program_date)}</td><td>{s.province}</td><td>{s.district}</td><td>{s.palika}</td><td>{s.ward ?? "–"}</td><td>{s.children}</td></tr>
              ))}</tbody>
            </Table>
          </Card>
          <Card title="Columns">
            {Object.entries(batch.preview!.columns).map(([sheet, columns]) => (
              <details key={sheet} className="border-t border-line py-2 first:border-0">
                <summary className="cursor-pointer">{label(sheet)}: {formatNumber(batch.preview!.sheets[sheet]!)} rows, {columns.filter((x) => x.mapped_to).length} of {columns.length} columns used</summary>
                <ul className="mt-2 flex flex-wrap gap-1.5">{columns.map((x) => <li key={x.name}><Badge tone={x.mapped_to ? "ok" : "neutral"}>{x.name}{!x.mapped_to && " (kept as original only)"}</Badge></li>)}</ul>
              </details>
            ))}
          </Card>
        </>
      )}
      {!matching && batch.issue_count > 0 && (
        <Card title={`Issues (${formatNumber(batch.issue_count)})`} action={<Button size="sm" variant="outline" busy={report.isPending} onClick={() => report.mutate()}><Download />Download report</Button>}>
          <Table label="Issues">
            <thead><tr><th>Sheet</th><th>Row</th><th>Field</th><th>Type</th><th>Message</th></tr></thead>
            <tbody>{batch.issues.map((i, n) => (
              <tr key={n}><td>{label(i.sheet)}</td><td>{i.row_number}</td><td>{i.field}</td><td><Badge tone={i.severity === "error" ? "danger" : "warn"}>{label(i.severity)}</Badge></td><td>{i.message}</td></tr>
            ))}</tbody>
          </Table>
        </Card>
      )}
    </div>
  );
}

export default function ImportPage() {
  const { id } = useParams();
  return <><PageHeader title="Data Import" description="Add records exported from KoboToolbox" />{id ? <Batch key={id} id={id} /> : <><Steps current={0} /><UploadForm /></>}</>;
}
