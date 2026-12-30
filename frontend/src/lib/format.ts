import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export const cn = (...values: ClassValue[]) => twMerge(clsx(values));

const number = new Intl.NumberFormat("en-IN"); // Nepal uses the same digit grouping
export const formatNumber = (n: number) => number.format(n);
export const percent = (part: number, whole: number) => (whole ? `${((100 * part) / whole).toFixed(1)}%` : "–");

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const time = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" });
/** Calendar dates have no time zone; formatting them in UTC keeps the day unchanged. */
export const formatDate = (iso: string | null | undefined) => (iso ? day.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`)) : "–");
export const formatTime = (iso: string | null | undefined) => (iso ? time.format(new Date(iso)) : "–");
export const formatMonth = (month: string) =>
  new Intl.DateTimeFormat("en-GB", { month: "short", year: "2-digit", timeZone: "UTC" }).format(new Date(`${month}-01T00:00:00Z`));

/** Readable form of a Kobo choice code. Administrators can override any label in Settings. */
export function labelFor(code: string | null | undefined, labels: Record<string, string> = {}): string {
  if (code === null || code === undefined || code === "") return "Not recorded";
  if (labels[code]) return labels[code];
  if (/^\d/.test(code)) return code;
  const text = code.replace(/_/g, " ");
  return text.length <= 4 && !["no", "yes", "male", "none"].includes(text) ? text.toUpperCase() : text[0]!.toUpperCase() + text.slice(1);
}
