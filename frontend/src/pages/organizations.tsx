import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, Pencil, Plus } from "lucide-react";
import { useState } from "react";
import { Alert, Badge, Button, Card, Dialog, Empty, Failed, Field, Input, Loading, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/format";
import { useOrganizations } from "@/lib/hooks";
import type { Organization, OrgType } from "@/lib/types";

const TYPES: OrgType[] = ["national", "province", "district", "municipality", "ward"];

function OrgForm({ org, parent, all, onClose }: { org?: Organization; parent?: Organization; all: Organization[]; onClose: () => void }) {
  const queries = useQueryClient();
  const allowed = parent ? TYPES.slice(TYPES.indexOf(parent.organization_type) + 1) : [];
  const [type, setType] = useState<OrgType>(org?.organization_type ?? allowed[0] ?? "ward");
  const [name, setName] = useState(org?.name ?? "");
  const [code, setCode] = useState(org?.code ?? "");
  const [aliases, setAliases] = useState(org?.aliases.join(", ") ?? "");
  const [parentId, setParentId] = useState(org?.parent_id ?? parent?.id ?? "");
  const [active, setActive] = useState(org?.is_active ?? true);
  const parents = org ? all.filter((o) => TYPES.indexOf(o.organization_type) < TYPES.indexOf(org.organization_type) && !o.path.includes(org.id)) : [];
  const save = useMutation({
    mutationFn: () => {
      const body = { name: name.trim(), code: code.trim(), aliases: aliases.split(",").map((a) => a.trim()).filter(Boolean) };
      if (!org) return api.post("/organizations", { ...body, organization_type: type, parent_id: parent!.id });
      return api.patch(`/organizations/${org.id}`, { ...body, ...(active !== org.is_active && { is_active: active }), ...(parentId !== org.parent_id && { parent_id: parentId }) });
    },
    onSuccess: async () => { await queries.invalidateQueries({ queryKey: ["organizations"] }); onClose(); },
  });
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      {save.error && <Alert>{save.error.message}</Alert>}
      {!org && <Field label="Level">{(p) => <Select {...p} value={type} onChange={(e) => setType(e.target.value as OrgType)}>{allowed.map((t) => <option key={t}>{t}</option>)}</Select>}</Field>}
      <Field label="Name">{(p) => <Input {...p} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
      <Field label="KoboToolbox code" hint={type === "ward" ? "The ward number, for example 3" : "Exactly as it appears in the export, for example parsa_bahudarmai_m"}>{(p) => <Input {...p} required maxLength={100} value={code} onChange={(e) => setCode(e.target.value)} />}</Field>
      <Field label="Other codes for the same area" hint="Separate with commas. Used when exports spell the code differently.">{(p) => <Input {...p} value={aliases} onChange={(e) => setAliases(e.target.value)} />}</Field>
      {org?.parent_id && parents.length > 0 && (
        <>
          <Field label="Belongs to" hint="Moving an area changes which users can see its records.">{(p) => <Select {...p} value={parentId} onChange={(e) => setParentId(e.target.value)}>{parents.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select>}</Field>
          <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={active} onChange={(e) => setActive(e.target.checked)} /><span>Active<span className="block text-xs text-ink-2">Users assigned to an inactive area lose access through it.</span></span></label>
        </>
      )}
      <Button type="submit" busy={save.isPending}>{org ? "Save changes" : "Add"}</Button>
    </form>
  );
}

function Node({ org, childrenOf, depth, onEdit, onAdd }: { org: Organization; childrenOf: Map<string, Organization[]>; depth: number; onEdit: (o: Organization) => void; onAdd: (o: Organization) => void }) {
  const children = childrenOf.get(org.id) ?? [];
  const [open, setOpen] = useState(depth < 3);
  return (
    <li>
      <div className="flex flex-wrap items-center gap-2 border-t border-line py-1.5" style={{ paddingLeft: `${depth * 1.25}rem` }}>
        <button type="button" className={cn("rounded p-1 hover:bg-muted", !children.length && "invisible")} aria-expanded={open} aria-label={`${open ? "Collapse" : "Expand"} ${org.name}`} onClick={() => setOpen(!open)}><ChevronRight className={cn("size-4 transition-transform", open && "rotate-90")} /></button>
        <span className="font-medium">{org.name}</span><Badge>{org.organization_type}</Badge>{!org.is_active && <Badge tone="warn">Inactive</Badge>}
        <code className="hidden text-xs text-ink-2 md:inline">{[org.code, ...org.aliases].join(", ")}</code>
        <span className="ml-auto flex">
          {org.organization_type !== "ward" && <Button size="sm" variant="ghost" aria-label={`Add below ${org.name}`} onClick={() => onAdd(org)}><Plus />Add</Button>}
          <Button size="sm" variant="ghost" aria-label={`Edit ${org.name}`} onClick={() => onEdit(org)}><Pencil />Edit</Button>
        </span>
      </div>
      {open && children.length > 0 && <ul>{children.map((c) => <Node key={c.id} org={c} childrenOf={childrenOf} depth={depth + 1} onEdit={onEdit} onAdd={onAdd} />)}</ul>}
    </li>
  );
}

export default function Organizations() {
  const { data, error } = useOrganizations();
  const [form, setForm] = useState<{ org?: Organization; parent?: Organization } | null>(null);
  const childrenOf = new Map<string, Organization[]>();
  const ids = new Set(data?.map((o) => o.id));
  for (const o of data ?? []) if (o.parent_id) childrenOf.set(o.parent_id, [...(childrenOf.get(o.parent_id) ?? []), o].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })));
  const roots = data?.filter((o) => !o.parent_id || !ids.has(o.parent_id)) ?? [];
  return (
    <>
      <PageHeader title="Organizations" description="Provinces, districts, municipalities and wards. Users see their area and everything below it." />
      <Card>{error ? <Failed error={error} /> : !data ? <Loading /> : !roots.length ? <Empty>No area is assigned to you</Empty> : <ul>{roots.map((o) => <Node key={o.id} org={o} childrenOf={childrenOf} depth={0} onEdit={(org) => setForm({ org })} onAdd={(parent) => setForm({ parent })} />)}</ul>}</Card>
      <Dialog open={!!form} onClose={() => setForm(null)} title={form?.org ? `Edit ${form.org.name}` : `Add below ${form?.parent?.name}`}>{form && <OrgForm {...form} all={data ?? []} onClose={() => setForm(null)} />}</Dialog>
    </>
  );
}
