import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Alert, Badge, Button, Card, Failed, Field, Input, Loading, PageHeader, Table } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatTime } from "@/lib/format";
import { useSettings } from "@/lib/hooks";
import type { AppSettings } from "@/lib/types";
import { PasswordForm } from "./login";

function Mfa() {
  const { me, reload } = useAuth();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const setup = useMutation({ mutationFn: () => api.post<{ secret: string; uri: string }>("/auth/mfa/setup", { password }) });
  const enable = useMutation({ mutationFn: () => api.post("/auth/mfa/enable", { code }), onSuccess: async () => { setup.reset(); setPassword(""); setCode(""); await reload(); } });
  const disable = useMutation({ mutationFn: () => api.post("/auth/mfa/disable", { password }), onSuccess: async () => { setPassword(""); await reload(); } });
  const error = setup.error ?? enable.error ?? disable.error;
  return (
    <Card title="Two-step verification" action={<Badge tone={me?.mfa_enabled ? "ok" : "neutral"}>{me?.mfa_enabled ? "On" : "Off"}</Badge>}>
      {error && <div className="mb-3"><Alert>{error.message}</Alert></div>}
      {setup.data ? (
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); enable.mutate(); }}>
          <p>Add this key to an authenticator app, then enter the code it shows.</p>
          <p className="rounded bg-muted px-2 py-1 font-mono break-all select-all">{setup.data.secret}</p>
          <Field label="6-digit code">{(p) => <Input {...p} inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />}</Field>
          <Button type="submit" busy={enable.isPending}>Turn on</Button>
        </form>
      ) : (
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); (me?.mfa_enabled ? disable : setup).mutate(); }}>
          <p className="text-ink-2">Ask for a code from your phone as well as your password. Recommended for administrators.</p>
          <Field label="Confirm your password">{(p) => <Input {...p} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
          <Button type="submit" variant={me?.mfa_enabled ? "danger" : "primary"} disabled={!password} busy={setup.isPending || disable.isPending}>{me?.mfa_enabled ? "Turn off" : "Set up"}</Button>
        </form>
      )}
    </Card>
  );
}

function Sessions() {
  const queries = useQueryClient();
  const { data, error } = useQuery({ queryKey: ["sessions"], queryFn: () => api.get<{ id: string; ip_address: string | null; user_agent: string; last_used_at: string; current: boolean }[]>("/auth/sessions") });
  const revoke = useMutation({ mutationFn: (id: string) => api.delete(`/auth/sessions/${id}`), onSuccess: () => queries.invalidateQueries({ queryKey: ["sessions"] }) });
  return (
    <Card title="Where you are signed in">
      {error ? <Failed error={error} /> : !data ? <Loading /> : (
        <Table label="Sessions"><tbody>{data.map((s) => (
          <tr key={s.id}><td><span className="line-clamp-1">{s.user_agent || "Unknown device"}</span><span className="text-xs text-ink-2">{s.ip_address} · {formatTime(s.last_used_at)}</span></td><td className="text-right">{s.current ? <Badge tone="ok">This device</Badge> : <Button size="sm" variant="outline" onClick={() => revoke.mutate(s.id)}>Sign out</Button>}</td></tr>
        ))}</tbody></Table>
      )}
    </Card>
  );
}

function Platform({ initial }: { initial: AppSettings }) {
  const queries = useQueryClient();
  const [name, setName] = useState(initial.platform_name);
  const [labels, setLabels] = useState(Object.entries(initial.code_labels).map(([k, v]) => `${k} = ${v}`).join("\n"));
  const save = useMutation({
    mutationFn: () => {
      const code_labels: Record<string, string> = {};
      for (const line of labels.split("\n").filter((l) => l.trim())) {
        const at = line.indexOf("=");
        const [code, label] = [line.slice(0, at).trim(), line.slice(at + 1).trim()];
        if (at < 1 || !code || !label) throw new Error(`Write each label as code = label. Check: ${line}`);
        code_labels[code] = label;
      }
      return api.put("/settings", { platform_name: name, code_labels });
    },
    onSuccess: () => queries.invalidateQueries({ queryKey: ["settings"] }),
  });
  return (
    <Card title="Platform">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        {save.error && <Alert>{save.error.message}</Alert>}{save.isSuccess && <Alert tone="ok">Saved</Alert>}
        <Field label="Platform name">{(p) => <Input {...p} required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Labels for form codes" hint="One per line, for example: fchv = Female Community Health Volunteer">{(p) => <textarea {...p} rows={6} className="w-full rounded-md border border-line bg-surface p-2.5 font-mono text-xs" value={labels} onChange={(e) => setLabels(e.target.value)} />}</Field>
        <Button type="submit" busy={save.isPending}>Save</Button>
      </form>
    </Card>
  );
}

function Health() {
  const { data, error } = useQuery({ queryKey: ["health"], queryFn: () => api.get<{ database: boolean; redis: boolean; workers: number; disk_free_gb: number }>("/system-health"), refetchInterval: 30_000 });
  const state = (ok: boolean, good = "Working", bad = "Not responding") => <Badge tone={ok ? "ok" : "danger"}>{ok ? good : bad}</Badge>;
  return (
    <Card title="System health">
      {error ? <Failed error={error} /> : !data ? <Loading /> : (
        <Table label="System health"><tbody>
          <tr><td>Database</td><td className="text-right">{state(data.database)}</td></tr><tr><td>Cache and queue (Redis)</td><td className="text-right">{state(data.redis)}</td></tr>
          <tr><td>Background workers</td><td className="text-right">{state(data.workers > 0, `${data.workers} running`, "None running")}</td></tr><tr><td>Free disk space</td><td className="text-right">{data.disk_free_gb} GB</td></tr>
        </tbody></Table>
      )}
    </Card>
  );
}

export default function Settings() {
  const { can } = useAuth();
  const settings = useSettings().data;
  const [changed, setChanged] = useState(false);
  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title="Password">{changed && <div className="mb-3"><Alert tone="ok">Password changed. Other devices were signed out.</Alert></div>}<PasswordForm onDone={() => setChanged(true)} /></Card>
        <Mfa /><Sessions />
        {can("settings.manage") && <><Health />{settings && <Platform initial={settings} />}</>}
      </div>
    </>
  );
}
