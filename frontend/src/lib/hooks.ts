import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "./api";
import { labelFor } from "./format";
import type { AppSettings, Organization } from "./types";

export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: () => api.get<AppSettings>("/settings"), staleTime: 300_000 });
export const useOrganizations = () =>
  useQuery({ queryKey: ["organizations"], queryFn: () => api.get<Organization[]>("/organizations"), staleTime: 60_000 });

export function useLabels() {
  const labels = useSettings().data?.code_labels;
  return useCallback((code: string | null | undefined) => labelFor(code, labels), [labels]);
}

export const FILTER_KEYS = [
  "date_from", "date_to", "organization_id", "sex", "age_group", "final_status", "muac_status", "wfh_status",
  "measured_before", "caste", "disability", "quality_flag",
] as const;
export type FilterKey = (typeof FILTER_KEYS)[number];
export type Filters = Partial<Record<FilterKey, string>>;

/** Filters live in the URL, so views can be bookmarked and Back works. The API re-checks every value. */
export function useFilters() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => {
    const result: Filters = {};
    for (const key of FILTER_KEYS) {
      const value = params.get(key);
      if (value) result[key] = value;
    }
    return result;
  }, [params]);
  const setFilter = useCallback(
    (key: FilterKey, value: string | undefined) =>
      setParams((current) => {
        const next = new URLSearchParams(current);
        if (value) next.set(key, value);
        else next.delete(key);
        next.delete("page");
        return next;
      }),
    [setParams],
  );
  const clear = useCallback(() => setParams({}), [setParams]);
  return { filters, setFilter, clear };
}
