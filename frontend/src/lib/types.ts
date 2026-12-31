export type OrgType = "national" | "province" | "district" | "municipality" | "ward";
export interface OrgRef { id: string; name: string; organization_type: OrgType }
export interface Organization extends OrgRef {
  code: string; parent_id: string | null; path: string[]; aliases: string[]; is_active: boolean;
}
export interface Me {
  id: string; email: string; full_name: string; must_change_password: boolean; mfa_enabled: boolean;
  roles: string[]; permissions: string[]; organizations: OrgRef[];
}
export interface Count { value: string | null; count: number }
export interface GeographyRow { id: string | null; name: string; children: number; attention: number }
export interface Dashboard {
  totals: { submissions: number; children: number; needs_attention: number; measured_before: number; quality_flagged: number };
  period: { first: string | null; last: string | null };
  geography: { level: OrgType; rows: GeographyRow[] };
  trend: { month: string; children: number; attention: number }[];
  distributions: Record<string, Count[]>;
  quality_flags: Count[];
  health_worker_posts: Count[];
}
export interface Column { key: string; label: string; kind: "text" | "code" | "number" | "date" | "datetime" | "list"; masked: boolean }
export interface Records { total: number; items: Record<string, unknown>[]; columns: Column[] }
export interface User {
  id: string; email: string; full_name: string; is_active: boolean; mfa_enabled: boolean; last_login_at: string | null;
  locked_until: string | null; roles: { id: string; name: string }[]; organizations: OrgRef[];
}
export interface Role { id: string; name: string; description: string; is_system: boolean; permissions: string[]; grantable: boolean }
export interface Roles { roles: Role[]; permissions: { code: string; description: string }[] }
export type ImportStatus = "analyzing" | "matching" | "ready" | "queued" | "importing" | "completed" | "failed" | "cancelled";
export interface ImportBatch {
  id: string; file_name: string; file_size: number; checksum: string; status: ImportStatus; mode: string | null;
  source_exported_at: string | null; total_records: number; inserted_records: number; updated_records: number;
  skipped_records: number; failed_records: number; error: string | null; created_at: string; finished_at: string | null;
  uploaded_by: string;
}
export type ColumnType = "number" | "date" | "text" | "empty";
/** kind of record -> its sheet, and field -> column. `update`: the only fields that may change stored records; absent means all. */
export type FieldMapping = Record<string, { sheet: string; fields: Record<string, string>; update?: string[] }>;
export interface ImportTarget { kind: string; optional: boolean; fields: { name: string; type: string; required: boolean; automatic: boolean; updatable: boolean }[] }
export interface ImportDetail extends ImportBatch {
  targets: ImportTarget[];
  layout: null | {
    sheets: { name: string; columns: { name: string; type: ColumnType }[]; suggested: Record<string, Record<string, string>> }[];
    selected: Record<string, string>;
  };
  field_mapping: FieldMapping | null;
  preview: null | {
    sheets: Record<string, number>;
    columns: Record<string, { name: string; mapped_to: string | null; is_new: boolean }[]>;
    counts: Record<string, number>;
    missing_organizations: { type: OrgType; path: string[] }[];
    sample: { row: number; action: string; program_date: string; province: string; district: string; palika: string; ward: number | null; children: number }[];
  };
  issue_count: number;
  issues: { sheet: string; row_number: number; field: string | null; severity: string; code: string; message: string }[];
}
export interface ExportJob {
  id: string; entity: string; file_format: string; filters: Record<string, string>; status: string; row_count: number | null;
  error: string | null; created_at: string; expires_at: string | null; includes_pii: boolean;
}
export interface AuditEntry {
  id: number; created_at: string; user_email: string | null; action: string; target_type: string | null;
  target_id: string | null; ip_address: string | null; details: Record<string, unknown>;
}
export interface AppSettings { platform_name: string; code_labels: Record<string, string> }
