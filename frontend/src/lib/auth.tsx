import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, refresh, setSignedOutHandler, setToken } from "./api";
import type { Me } from "./types";

interface Auth {
  me: Me | null;
  loading: boolean;
  can: (permission: string) => boolean;
  signIn: (email: string, password: string, otp?: string) => Promise<void>;
  signOut: () => Promise<void>;
  reload: () => Promise<void>;
}
const Context = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const queries = useQueryClient();
  const clear = useCallback(() => {
    setToken(null);
    setMe(null);
    queries.clear(); // the next person on this computer must not see cached records
  }, [queries]);
  const reload = useCallback(async () => setMe(await api.get<Me>("/auth/me")), []);

  useEffect(() => {
    setSignedOutHandler(clear);
    void refresh()
      .then((ok) => (ok ? reload() : undefined))
      .catch(clear)
      .finally(() => setLoading(false));
  }, [clear, reload]);

  const value = useMemo<Auth>(
    () => ({
      me,
      loading,
      reload,
      can: (permission) => me?.permissions.includes(permission) ?? false,
      signIn: async (email, password, otp) => {
        const { access_token } = await api.post<{ access_token: string }>("/auth/login", { email, password, otp: otp || null });
        queries.clear();
        setToken(access_token);
        await reload();
      },
      signOut: async () => {
        await api.post("/auth/logout").catch(() => {});
        clear();
      },
    }),
    [me, loading, reload, clear, queries],
  );
  return <Context value={value}>{children}</Context>;
}

export function useAuth(): Auth {
  const value = useContext(Context);
  if (!value) throw new Error("useAuth outside AuthProvider");
  return value;
}
