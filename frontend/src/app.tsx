import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Component, lazy, useState, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout, NAV } from "./components/layout";
import { Alert, Button, Loading } from "./components/ui";
import { ApiError } from "./lib/api";
import { AuthProvider, useAuth } from "./lib/auth";
import { ChangePassword, Login } from "./pages/login";

const Dashboard = lazy(() => import("./pages/dashboard"));
const Explorer = lazy(() => import("./pages/explorer"));
const Analytics = lazy(() => import("./pages/analytics"));
const Reports = lazy(() => import("./pages/reports"));
const ImportPage = lazy(() => import("./pages/import"));
const ImportHistory = lazy(() => import("./pages/import-history"));
const Users = lazy(() => import("./pages/users"));
const Organizations = lazy(() => import("./pages/organizations"));
const Audit = lazy(() => import("./pages/audit"));
const Settings = lazy(() => import("./pages/settings"));

class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="mx-auto max-w-md space-y-3 p-10">
        <Alert>This page stopped working.</Alert>
        <Button onClick={() => location.reload()}>Reload</Button>
      </div>
    );
  }
}

/** Hides pages a user cannot use. The API enforces the same permissions on every request. */
function Allowed({ permission, children }: { permission: string; children: ReactNode }) {
  return useAuth().can(permission) ? children : <Alert tone="warn">You do not have access to this page.</Alert>;
}

function Pages() {
  const { me, loading, can } = useAuth();
  if (loading) return <Loading />;
  if (!me) return <Login />;
  if (me.must_change_password) return <ChangePassword />;
  const home = can("dashboard.view") ? <Dashboard /> : <Navigate to={NAV.find((n) => !n.permission || can(n.permission))!.to} replace />;
  const guarded = (permission: string, page: ReactNode) => <Allowed permission={permission}>{page}</Allowed>;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={home} />
        <Route path="data" element={guarded("data.view", <Explorer />)} />
        <Route path="analytics" element={guarded("dashboard.view", <Analytics />)} />
        <Route path="reports" element={guarded("data.export", <Reports />)} />
        <Route path="import/:id?" element={guarded("import.run", <ImportPage />)} />
        <Route path="imports" element={guarded("import.run", <ImportHistory />)} />
        <Route path="users" element={guarded("users.manage", <Users />)} />
        <Route path="organizations" element={guarded("organizations.manage", <Organizations />)} />
        <Route path="audit" element={guarded("audit.view", <Audit />)} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<Alert tone="warn">This page does not exist.</Alert>} />
      </Route>
    </Routes>
  );
}

export function App() {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500), refetchOnWindowFocus: false } },
      }),
  );
  return (
    <ErrorBoundary>
      <QueryClientProvider client={client}>
        <BrowserRouter><AuthProvider><Pages /></AuthProvider></BrowserRouter>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
