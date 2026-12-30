import { useMutation, useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { Link } from "react-router-dom";
import { describeDate, FILTER_NAMES } from "@/components/filters";
import { Alert, Badge, Button, Card, Empty, Failed, Loading, PageHeader, Table, type Tone } from "@/components/ui";
import { api, download } from "@/lib/api";
import { formatBs, nepalDay } from "@/lib/bs";
import { formatNumber, formatTime } from "@/lib/format";
import { useLabels, useOrganizations, type FilterKey } from "@/lib/hooks";
import type { ExportJob } from "@/lib/types";

const TONES: Record<string, Tone> = { completed: "ok", failed: "danger", queued: "brand", running: "brand" };

export default function Reports() {
  const label = useLabels();
  const organizations = useOrganizations().data;
  const { data, error } = useQuery({
    queryKey: ["exports"],
    queryFn: () => api.get<ExportJob[]>("/exports"),
    refetchInterval: (q) => (q.state.data?.some((j) => ["queued", "running"].includes(j.status)) ? 1500 : false),
  });
  const get = useMutation({ mutationFn: (job: ExportJob) => download(`/exports/${job.id}/download`, `${job.entity}.${job.file_format}`) });
  const describe = (job: ExportJob) =>
    Object.entries(job.filters).map(([k, v]) => `${FILTER_NAMES[k as FilterKey] ?? k}: ${k === "organization_id" ? (organizations?.find((o) => o.id === v)?.name ?? "area") : k.startsWith("date") ? describeDate(v) : label(v)}`).join(" · ") || "All records in your area";
  return (
    <>
      <PageHeader title="Reports" description="Your downloads. Every date in a file is also given in BS. Files are deleted after a day; every download is recorded in the audit log.">
        <Button asChild><Link to="/data">New download</Link></Button>
      </PageHeader>
      {get.error && <div className="mb-4"><Alert>{get.error.message}</Alert></div>}
      <Card>
        {error ? <Failed error={error} /> : !data ? <Loading /> : !data.length ? <Empty>Nothing yet. Choose records in the Data Explorer, then press Download.</Empty> : (
          <Table label="Your downloads">
            <thead><tr><th>Requested</th><th>Records</th><th>Filters</th><th>Rows</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>
              {data.map((job) => (
                <tr key={job.id}>
                  <td className="whitespace-nowrap">{formatTime(job.created_at)}<span className="block text-xs text-ink-2">{formatBs(nepalDay(job.created_at))}</span></td>
                  <td className="whitespace-nowrap">{label(job.entity)} ({job.file_format})</td>
                  <td>{describe(job)}{job.error && <p className="text-xs text-warn">{job.error}</p>}</td>
                  <td className="tabular-nums">{job.row_count === null ? "–" : formatNumber(job.row_count)}</td>
                  <td className="space-x-1"><Badge tone={TONES[job.status]}>{label(job.status)}</Badge>{job.includes_pii && <Badge tone="warn">Personal data</Badge>}</td>
                  <td className="text-right">{job.status === "completed" && <Button size="sm" variant="outline" busy={get.isPending && get.variables?.id === job.id} onClick={() => get.mutate(job)}><Download />Save file</Button>}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}
