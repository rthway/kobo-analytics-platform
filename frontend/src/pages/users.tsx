import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useDeferredValue, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Alert, Badge, Button, Card, Dialog, Empty, Failed, Field, Input, Loading, PageHeader, Pager, Table } from "@/components/ui";
import { api, query } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatTime } from "@/lib/format";
import { useOrganizations } from "@/lib/hooks";
import type { AuditEntry, Role, Roles, User } from "@/lib/types";

const useRoles = () => useQuery({ queryKey: ["roles"], queryFn: () => api.get<Roles>("/roles") });

function TemporaryPassword({ value }: { value: string }) {
  return (
    <Alert tone="ok">
      <p>Give this temporary password to the user privately. It is shown only once and must be changed at first sign-in.</p>
      <p className="mt-2 rounded bg-surface px-2 py-1 font-mono text-base text-ink select-all">{value}</p>
    </Alert>
  );
}

function CheckList({ legend, items, selected, onChange, error }: { legend: string; items: { id: string; label: string; note?: string; disabled?: boolean }[]; selected: string[]; onChange: (ids: string[]) => void; error?: string }) {
  const [search, setSearch] = useState("");
  const shown = items.filter((i) => selected.includes(i.id) || `${i.label} ${i.note}`.toLowerCase().includes(search.toLowerCase())).slice(0, 100);
  return (
    <fieldset>
      <legend className="mb-1 text-xs font-medium text-ink-2">{legend}</legend>
      {items.length > 8 && <Input aria-label={`Search ${legend}`} type="search" placeholder="Search" className="mb-1.5" value={search} onChange={(e) => setSearch(e.target.value)} />}
      <div className="max-h-44 space-y-1 overflow-y-auto rounded-md border border-line p-2">
        {shown.map((i) => (
          <label key={i.id} className="flex items-start gap-2">
            <input type="checkbox" className="mt-1" disabled={i.disabled} checked={selected.includes(i.id)} onChange={(e) => onChange(e.target.checked ? [...selected, i.id] : selected.filter((x) => x !== i.id))} />
            <span className={i.disabled ? "text-ink-2" : ""}>{i.label}{i.note && <span className="block text-xs text-ink-2">{i.note}</span>}</span>
          </label>
        ))}
      </div>
      {error && <p className="mt-1 text-xs text-danger">{error}</p>}
    </fieldset>
  );
}

const schema = z.object({
  full_name: z.string().trim().min(1, "Enter a name"),
  email: z.email("Enter a valid email"),
  role_ids: z.array(z.string()).min(1, "Choose at least one role"),
  organization_ids: z.array(z.string()).min(1, "Choose at least one area"),
});

function UserForm({ user, onClose }: { user?: User; onClose: () => void }) {
  const queries = useQueryClient();
  const roles = useRoles().data?.roles ?? [];
  const organizations = useOrganizations().data ?? [];
  const names = new Map(organizations.map((o) => [o.id, o.name]));
  const form = useForm({
    resolver: zodResolver(schema),
    defaultValues: { full_name: user?.full_name ?? "", email: user?.email ?? "", role_ids: user?.roles.map((r) => r.id) ?? [], organization_ids: user?.organizations.map((o) => o.id) ?? [] },
  });
  const { errors } = form.formState;
  const save = useMutation({
    mutationFn: ({ email, ...values }: z.infer<typeof schema>) => (user ? api.patch<{ temporary_password?: string }>(`/users/${user.id}`, values) : api.post<{ temporary_password?: string }>("/users", { email, ...values })),
    onSuccess: async (result) => {
      await queries.invalidateQueries({ queryKey: ["users"] });
      if (!result.temporary_password) onClose();
    },
  });
  if (save.data?.temporary_password) return <div className="space-y-4"><TemporaryPassword value={save.data.temporary_password} /><Button onClick={onClose}>Done</Button></div>;
  return (
    <form className="space-y-4" noValidate onSubmit={form.handleSubmit((v) => save.mutate(v))}>
      {save.error && <Alert>{save.error.message}</Alert>}
      <Field label="Full name" error={errors.full_name?.message}>{(p) => <Input {...p} {...form.register("full_name")} />}</Field>
      <Field label="Email" error={errors.email?.message}>{(p) => <Input {...p} type="email" disabled={!!user} {...form.register("email")} />}</Field>
      <CheckList legend="Roles" error={errors.role_ids?.message} selected={form.watch("role_ids")} onChange={(v) => form.setValue("role_ids", v, { shouldValidate: true })}
        items={roles.map((r) => ({ id: r.id, label: r.name, note: r.description, disabled: !r.grantable }))} />
      <CheckList legend="Areas this user can see" error={errors.organization_ids?.message} selected={form.watch("organization_ids")} onChange={(v) => form.setValue("organization_ids", v, { shouldValidate: true })}
        items={organizations.map((o) => ({ id: o.id, label: o.name, note: o.path.slice(0, -1).map((id) => names.get(id)).filter(Boolean).join(" › ") }))} />
      <div className="flex gap-2"><Button type="submit" busy={save.isPending}>{user ? "Save changes" : "Create user"}</Button><Button variant="outline" onClick={onClose}>Cancel</Button></div>
    </form>
  );
}

function RoleForm({ role, onClose }: { role?: Role; onClose: () => void }) {
  const queries = useQueryClient();
  const { can } = useAuth();
  const permissions = useRoles().data?.permissions ?? [];
  const [name, setName] = useState(role?.name ?? "");
  const [selected, setSelected] = useState(role?.permissions ?? []);
  const save = useMutation({
    mutationFn: () => (role ? api.put(`/roles/${role.id}`, { name, description: role.description, permissions: selected }) : api.post("/roles", { name, permissions: selected })),
    onSuccess: async () => { await queries.invalidateQueries({ queryKey: ["roles"] }); onClose(); },
  });
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      {save.error && <Alert>{save.error.message}</Alert>}
      <Field label="Role name">{(p) => <Input {...p} required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
      <CheckList legend="Permissions" selected={selected} onChange={setSelected} items={permissions.map((x) => ({ id: x.code, label: x.description, disabled: !can(x.code) }))} />
      <Button type="submit" busy={save.isPending} disabled={!name.trim()}>Save role</Button>
    </form>
  );
}

function Activity({ user }: { user: User }) {
  const { data, error } = useQuery({ queryKey: ["activity", user.id], queryFn: () => api.get<AuditEntry[]>(`/users/${user.id}/activity`) });
  if (error) return <Failed error={error} />;
  if (!data) return <Loading />;
  if (!data.length) return <Empty>No activity yet</Empty>;
  return <Table label="Activity"><thead><tr><th>Time</th><th>Action</th><th>IP address</th></tr></thead><tbody>{data.map((a) => <tr key={a.id}><td className="whitespace-nowrap">{formatTime(a.created_at)}</td><td>{a.action}</td><td>{a.ip_address ?? "–"}</td></tr>)}</tbody></Table>;
}

type Open = { kind: "create" } | { kind: "edit" | "activity" | "reset" | "status"; user: User } | { kind: "role"; role?: Role } | null;

export default function Users() {
  const { me, can } = useAuth();
  const queries = useQueryClient();
  const [search, setSearch] = useState("");
  const term = useDeferredValue(search);
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Open>(null);
  const roles = useRoles().data;
  const { data, error } = useQuery({ queryKey: ["users", term, page], queryFn: () => api.get<{ total: number; items: User[] }>(`/users${query({ search: term, page })}`), placeholderData: keepPreviousData });
  const reset = useMutation({ mutationFn: (u: User) => api.post<{ temporary_password: string }>(`/users/${u.id}/reset-password`) });
  const status = useMutation({
    mutationFn: (u: User) => api.patch(`/users/${u.id}`, { is_active: !u.is_active }),
    onSuccess: async () => { await queries.invalidateQueries({ queryKey: ["users"] }); setOpen(null); },
  });
  const close = () => { setOpen(null); reset.reset(); status.reset(); };
  return (
    <>
      <PageHeader title="User Management" description="Users in your area"><Button onClick={() => setOpen({ kind: "create" })}><Plus />Add user</Button></PageHeader>
      <Card>
        <Input aria-label="Search users" type="search" placeholder="Search by name or email" className="mb-3 max-w-sm" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
        {error ? <Failed error={error} /> : !data ? <Loading /> : !data.items.length ? <Empty>No users found</Empty> : (
          <>
            <Table label="Users">
              <thead><tr><th>User</th><th>Roles</th><th>Areas</th><th>Last sign-in</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {data.items.map((u) => (
                  <tr key={u.id}>
                    <td><span className="font-medium">{u.full_name}</span><span className="block text-xs text-ink-2">{u.email}</span></td>
                    <td>{u.roles.map((r) => r.name).join(", ")}</td>
                    <td>{u.organizations.map((o) => o.name).join(", ")}</td>
                    <td className="whitespace-nowrap">{formatTime(u.last_login_at)}</td>
                    <td><Badge tone={u.is_active ? "ok" : "neutral"}>{u.is_active ? "Active" : "Inactive"}</Badge></td>
                    <td className="text-right whitespace-nowrap">
                      <Button size="sm" variant="ghost" onClick={() => setOpen({ kind: "activity", user: u })}>Activity</Button>
                      {u.id !== me?.id && (
                        <>
                          <Button size="sm" variant="ghost" onClick={() => setOpen({ kind: "edit", user: u })}>Edit</Button>
                          <Button size="sm" variant="ghost" onClick={() => setOpen({ kind: "reset", user: u })}>Reset password</Button>
                          <Button size="sm" variant="ghost" onClick={() => setOpen({ kind: "status", user: u })}>{u.is_active ? "Deactivate" : "Activate"}</Button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <Pager page={page} pageSize={25} total={data.total} onPage={setPage} />
          </>
        )}
      </Card>
      {can("roles.manage") && roles && (
        <Card className="mt-4" title="Roles" action={<Button size="sm" variant="outline" onClick={() => setOpen({ kind: "role" })}><Plus />Add role</Button>}>
          <Table label="Roles">
            <thead><tr><th>Role</th><th>Permissions</th><th><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>{roles.roles.map((r) => (
              <tr key={r.id}><td className="font-medium whitespace-nowrap">{r.name}</td><td className="text-ink-2">{r.permissions.join(", ")}</td><td className="text-right">{r.is_system ? <Badge>Built in</Badge> : <Button size="sm" variant="ghost" onClick={() => setOpen({ kind: "role", role: r })}>Edit</Button>}</td></tr>
            ))}</tbody>
          </Table>
        </Card>
      )}
      <Dialog open={open?.kind === "create" || open?.kind === "edit"} onClose={close} title={open?.kind === "edit" ? "Edit user" : "Add user"}>
        <UserForm user={open?.kind === "edit" ? open.user : undefined} onClose={close} />
      </Dialog>
      <Dialog open={open?.kind === "role"} onClose={close} title={open?.kind === "role" && open.role ? "Edit role" : "Add role"}><RoleForm role={open?.kind === "role" ? open.role : undefined} onClose={close} /></Dialog>
      <Dialog open={open?.kind === "activity"} onClose={close} title={open?.kind === "activity" ? `Activity: ${open.user.full_name}` : ""}>{open?.kind === "activity" && <Activity user={open.user} />}</Dialog>
      <Dialog open={open?.kind === "reset"} onClose={close} title="Reset password">
        {open?.kind === "reset" && (reset.data ? <TemporaryPassword value={reset.data.temporary_password} /> : (
          <div className="space-y-4"><p>{open.user.full_name} will be signed out everywhere and will need a new temporary password.</p>{reset.error && <Alert>{reset.error.message}</Alert>}<Button busy={reset.isPending} onClick={() => reset.mutate(open.user)}>Reset password</Button></div>
        ))}
      </Dialog>
      <Dialog open={open?.kind === "status"} onClose={close} title={open?.kind === "status" && open.user.is_active ? "Deactivate user" : "Activate user"}>
        {open?.kind === "status" && (
          <div className="space-y-4">
            <p>{open.user.is_active ? `${open.user.full_name} will be signed out immediately and cannot sign in again until reactivated.` : `${open.user.full_name} will be able to sign in again.`}</p>
            {status.error && <Alert>{status.error.message}</Alert>}
            <Button variant={open.user.is_active ? "danger" : "primary"} busy={status.isPending} onClick={() => status.mutate(open.user)}>{open.user.is_active ? "Deactivate" : "Activate"}</Button>
          </div>
        )}
      </Dialog>
    </>
  );
}
