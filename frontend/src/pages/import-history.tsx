import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, Empty, Failed, Loading, PageHeader, Pager, Table, type Tone } from "@/components/ui";
import { api, query } from "@/lib/api";
import { formatNumber, formatTime } from "@/lib/format";
import { useLabels } from "@/lib/hooks";
import type { ImportBatch } from "@/lib/types";

const TONES: Partial<Record<ImportBatch["status"], Tone>> = { completed: "ok", failed: "danger", matching: "warn", ready: "warn", analyzing: "brand", queued: "brand", importing: "brand" };

export default function ImportHistory() {
  const label = useLabels();
  const [page, setPage] = useState(1);
  const { data, error } = useQuery({ queryKey: ["imports", page], queryFn: () => api.get<{ total: number; items: ImportBatch[] }>(`/imports${query({ page })}`), placeholderData: keepPreviousData });
  return (
    <>
      <PageHeader title="Import History"><Button asChild><Link to="/import">New import</Link></Button></PageHeader>
      <Card>
        {error ? <Failed error={error} /> : !data ? <Loading /> : !data.items.length ? <Empty>No files have been imported yet</Empty> : (
          <>
            <Table label="Imports">
              <thead><tr><th>Uploaded</th><th>File</th><th>By</th><th>Status</th><th>Total</th><th>Added</th><th>Updated</th><th>Skipped</th><th>Failed</th></tr></thead>
              <tbody>
                {data.items.map((b) => (
                  <tr key={b.id}>
                    <td className="whitespace-nowrap">{formatTime(b.created_at)}</td>
                    <td className="min-w-56"><Link className="break-words text-brand hover:underline" to={`/import/${b.id}`}>{b.file_name}</Link><span className="block font-mono text-xs text-ink-2" title={b.checksum}>SHA-256 {b.checksum.slice(0, 12)}…</span></td>
                    <td>{b.uploaded_by}</td>
                    <td><Badge tone={TONES[b.status]}>{b.status === "ready" ? "Waiting for confirmation" : b.status === "matching" ? "Waiting for field matching" : label(b.status)}</Badge></td>
                    {[b.total_records, b.inserted_records, b.updated_records, b.skipped_records, b.failed_records].map((n, i) => <td key={i} className="tabular-nums">{formatNumber(n)}</td>)}
                  </tr>
                ))}
              </tbody>
            </Table>
            <Pager page={page} pageSize={25} total={data.total} onPage={setPage} />
          </>
        )}
      </Card>
    </>
  );
}
