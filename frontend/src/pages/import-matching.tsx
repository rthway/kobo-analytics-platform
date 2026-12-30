import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Alert, Badge, Button, Card, Select, Table, type Tone } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatNumber } from "@/lib/format";
import { useLabels } from "@/lib/hooks";
import type { ColumnType, FieldMapping, ImportDetail, ImportTarget } from "@/lib/types";

const TITLES: Record<string, string> = { submission: "Submissions", child: "Children", health_worker: "Health workers" };
const FIELDS: Record<string, string> = {
  start: "Form started", end: "Form finished", ward: "Ward", _gps_latitude: "GPS latitude", _gps_longitude: "GPS longitude", _gps_altitude: "GPS altitude", _gps_precision: "GPS precision",
  _id: "Kobo ID", _uuid: "Submission UUID", "meta/rootUuid": "Original submission UUID", _submission_time: "Submitted at", _validation_status: "Validation status", _status: "Kobo status", _submitted_by: "Submitted by", __version__: "Form version",
  child_sn: "Child number", sex: "Sex", dob: "Date of birth", age_months: "Age (months)", muac: "MUAC (mm)", muac_status: "MUAC status", height: "Height (cm)", height_corrected: "Corrected height (cm)", weight: "Weight (kg)",
  zscore: "Weight-for-height z-score", wfh_status: "Weight-for-height status", caste: "Caste / ethnicity", method: "Height method", hw_name: "Name", hw_post: "Post", hw_mobile: "Mobile",
};
const TYPES: Record<string, string> = { local_datetime: "date and time", utc_datetime: "date and time", date: "date", code: "choice", text: "text", int: "whole number", number: "number", uuid: "identifier" };

/** A column whose content cannot be what the field expects. Dates may be stored as text, so that is fine. */
function mismatch(field: string, column?: ColumnType) {
  if (!column || column === "empty") return false;
  if (field === "int" || field === "number") return column !== "number";
  return ["date", "local_datetime", "utc_datetime"].includes(field) && column === "number";
}

function initial(batch: ImportDetail): FieldMapping {
  if (batch.field_mapping) return batch.field_mapping;
  const { sheets, selected } = batch.layout!;
  return Object.fromEntries(Object.entries(selected).map(([kind, name]) => [kind, { sheet: name, fields: sheets.find((s) => s.name === name)!.suggested[kind]! }]));
}

function SheetMatch({ batch, target, mapping, change }: { batch: ImportDetail; target: ImportTarget; mapping: FieldMapping; change: (next: FieldMapping) => void }) {
  const label = useLabels();
  const { kind, fields, optional } = target;
  const match = mapping[kind];
  const candidates = batch.layout!.sheets.filter((s) => s.suggested[kind]);
  const sheet = candidates.find((s) => s.name === match?.sheet);
  const taken = Object.entries(mapping).filter(([k]) => k !== kind).map(([, m]) => m.sheet);
  const used = new Set(Object.values(match?.fields ?? {}));
  const unused = sheet?.columns.filter((c) => !used.has(c.name)) ?? [];

  const chooseSheet = (name: string) => {
    const { [kind]: _, ...rest } = mapping;
    change(name ? { ...rest, [kind]: { sheet: name, fields: candidates.find((s) => s.name === name)!.suggested[kind]! } } : rest);
  };
  const chooseColumn = (field: string, column: string) => {
    const { [field]: _, ...rest } = match!.fields;
    change({ ...mapping, [kind]: { sheet: match!.sheet, fields: column ? { ...rest, [field]: column } : rest } });
  };
  const status = (field: ImportTarget["fields"][number], column?: string): [string, Tone] => {
    if (!column) return field.required ? ["Choose a column", "danger"] : ["Left empty", "neutral"];
    if (mismatch(field.type, sheet?.columns.find((c) => c.name === column)?.type)) return ["Different type of data", "warn"];
    return column === field.name || column.endsWith(`/${field.name}`) ? ["Matched", "ok"] : ["Please check", "brand"];
  };

  return (
    <Card title={TITLES[kind] ?? label(kind)} action={match && <span className="text-xs text-ink-2">{Object.keys(match.fields).length} of {fields.length} fields matched</span>}>
      <label className="mb-3 block max-w-sm text-xs font-medium text-ink-2">
        Sheet in the file
        <Select className="mt-1" value={match?.sheet ?? ""} onChange={(e) => chooseSheet(e.target.value)}>
          <option value="">{optional ? "Do not import" : "Choose a sheet"}</option>
          {candidates.map((s) => <option key={s.name} disabled={taken.includes(s.name)}>{s.name}</option>)}
        </Select>
      </label>
      {match && sheet && (
        <>
          <Table label={`${TITLES[kind] ?? kind} fields`}>
            <thead><tr><th>Field in the platform</th><th>Column in the file</th><th>Result</th></tr></thead>
            <tbody>{fields.map((field) => {
              const column = match.fields[field.name];
              const [text, tone] = status(field, column);
              return (
                <tr key={field.name}>
                  <td className="min-w-40">{FIELDS[field.name] ?? label(field.name)}{field.required && <span className="text-danger" title="Required"> *</span>}<span className="block text-xs text-ink-2">{TYPES[field.type]}</span></td>
                  <td className="min-w-52">{field.automatic ? <span className="text-ink-2">{column ?? "Not in this file"}</span> : (
                    <Select aria-label={`Column for ${field.name}`} aria-invalid={field.required && !column ? true : undefined} value={column ?? ""} onChange={(e) => chooseColumn(field.name, e.target.value)}>
                      <option value="">– none –</option>
                      {sheet.columns.map((c) => <option key={c.name} value={c.name} disabled={c.name !== column && used.has(c.name)}>{c.name} ({c.type})</option>)}
                    </Select>
                  )}</td>
                  <td className="whitespace-nowrap">{field.automatic && column ? <Badge tone="ok">Automatic</Badge> : <Badge tone={tone}>{text}</Badge>}</td>
                </tr>
              );
            })}</tbody>
          </Table>
          {unused.length > 0 && (
            <details className="mt-3 text-xs text-ink-2">
              <summary className="cursor-pointer">{formatNumber(unused.length)} columns are not matched. Their original values are still kept with each record.</summary>
              <p className="mt-1 break-words">{unused.map((c) => c.name).join(", ")}</p>
            </details>
          )}
        </>
      )}
    </Card>
  );
}

export function Matching({ batch, onSaved }: { batch: ImportDetail; onSaved: () => void }) {
  const { me } = useAuth();
  const navigate = useNavigate();
  const queries = useQueryClient();
  const [mapping, setMapping] = useState(() => initial(batch));
  const save = useMutation({
    mutationFn: () => api.put(`/imports/${batch.id}/mapping`, mapping),
    onSuccess: async () => { await queries.invalidateQueries({ queryKey: ["import", batch.id] }); onSaved(); },
  });
  const cancel = useMutation({ mutationFn: () => api.post(`/imports/${batch.id}/cancel`), onSuccess: () => navigate("/import") });
  if (batch.uploaded_by !== me?.email) return <Alert tone="warn">Only {batch.uploaded_by} can match the fields of this import.</Alert>;
  const incomplete = batch.targets.some((t) => {
    const match = mapping[t.kind];
    return match ? t.fields.some((f) => f.required && !match.fields[f.name]) : !t.optional;
  });
  const error = save.error ?? cancel.error;
  return (
    <>
      <Alert tone="neutral">Check that each field takes its values from the right column. Fields marked * are required. Nothing is saved yet; the next step shows a preview.</Alert>
      {batch.targets.map((t) => <SheetMatch key={t.kind} batch={batch} target={t} mapping={mapping} change={setMapping} />)}
      <Card>
        {error && <div className="mb-3"><Alert>{error.message}</Alert></div>}
        {incomplete && <p className="mb-3 text-danger">Match every required field to continue.</p>}
        <div className="flex flex-wrap gap-2">
          <Button busy={save.isPending} disabled={incomplete} onClick={() => save.mutate()}>Confirm matches and preview</Button>
          <Button variant="outline" busy={cancel.isPending} onClick={() => cancel.mutate()}>Cancel this import</Button>
        </div>
      </Card>
    </>
  );
}
