import * as Menu from "@radix-ui/react-dropdown-menu";
import {
  BarChart3, Building2, ChevronRight, ClipboardList, Database, FileDown, History, LayoutDashboard, LogOut, Menu as MenuIcon, Moon, Settings, Sun, Upload, Users, X,
} from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useSearchParams } from "react-router-dom";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/format";
import { useOrganizations, useSettings } from "@/lib/hooks";
import { Button, Loading } from "./ui";

export const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, permission: "dashboard.view" },
  { to: "/data", label: "Data Explorer", icon: Database, permission: "data.view" },
  { to: "/analytics", label: "Analytics", icon: BarChart3, permission: "dashboard.view" },
  { to: "/reports", label: "Reports", icon: FileDown, permission: "data.export" },
  { to: "/import", label: "Data Import", icon: Upload, permission: "import.run" },
  { to: "/imports", label: "Import History", icon: History, permission: "import.run" },
  { to: "/users", label: "User Management", icon: Users, permission: "users.manage" },
  { to: "/organizations", label: "Organizations", icon: Building2, permission: "organizations.manage" },
  { to: "/audit", label: "Audit Logs", icon: ClipboardList, permission: "audit.view" },
  { to: "/settings", label: "Settings", icon: Settings, permission: null },
] as const;

function Breadcrumb() {
  const { me } = useAuth();
  const [params] = useSearchParams();
  const organizations = useOrganizations().data;
  const selected = organizations?.find((o) => o.id === params.get("organization_id"));
  const names = selected
    ? selected.path.map((id) => organizations?.find((o) => o.id === id)?.name).filter(Boolean)
    : [me?.organizations.map((o) => o.name).join(", ") || "No area assigned"];
  return (
    <nav aria-label="Area" className="min-w-0 flex-1">
      <ol className="flex items-center gap-1 truncate">
        {names.map((name, i) => (
          <li key={i} className={cn("flex min-w-0 items-center gap-1", i < names.length - 1 && "hidden text-ink-2 sm:flex")}>
            {i > 0 && <ChevronRight className="hidden size-3.5 shrink-0 sm:block" aria-hidden />}
            <span className="truncate">{name}</span>
          </li>
        ))}
      </ol>
    </nav>
  );
}

export function Layout() {
  const { me, can, signOut } = useAuth();
  const [open, setOpen] = useState(false);
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === "dark");
  const { pathname } = useLocation();
  const name = useSettings().data?.platform_name ?? "Nutrition Data Platform";
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    document.title = name;
  }, [name]);
  const toggleTheme = () => {
    const theme = dark ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
    setDark(!dark);
  };
  return (
    <div className="min-h-dvh lg:pl-60">
      <a href="#main" className="sr-only z-50 rounded bg-brand p-2 text-brand-ink focus:not-sr-only focus:fixed focus:top-2 focus:left-2">Skip to content</a>
      {open && <div className="fixed inset-0 z-30 bg-black/50 lg:hidden" onClick={() => setOpen(false)} aria-hidden />}
      <aside id="sidebar" className={cn("fixed inset-y-0 left-0 z-40 flex w-60 flex-col border-r border-line bg-surface lg:visible lg:translate-x-0", open ? "translate-x-0" : "invisible -translate-x-full")}>
        <div className="flex h-14 items-center gap-2.5 border-b border-line px-4">
          <img src="/icon.svg" alt="" className="size-7" />
          <span className="leading-tight font-semibold">{name}</span>
          <button type="button" className="ml-auto lg:hidden" aria-label="Close menu" onClick={() => setOpen(false)}><X className="size-5" /></button>
        </div>
        <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto p-2">
          {NAV.filter((n) => !n.permission || can(n.permission)).map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => cn("flex items-center gap-2.5 rounded-md px-3 py-2 text-ink-2 hover:bg-muted", isActive && "bg-brand-soft font-medium text-brand hover:bg-brand-soft")}>
              <Icon className="size-4" aria-hidden />{label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <header className="sticky top-0 z-20 flex h-14 items-center gap-2 border-b border-line bg-surface px-4">
        <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open menu" aria-expanded={open} aria-controls="sidebar" onClick={() => setOpen(true)}><MenuIcon /></Button>
        <Breadcrumb />
        <Button variant="ghost" size="icon" aria-label={dark ? "Use light theme" : "Use dark theme"} onClick={toggleTheme}>{dark ? <Sun /> : <Moon />}</Button>
        <Menu.Root>
          <Menu.Trigger asChild>
            <Button variant="ghost" aria-label="Your account">
              <span className="grid size-7 place-items-center rounded-full bg-brand text-xs text-brand-ink" aria-hidden>{me?.full_name[0]?.toUpperCase()}</span>
              <span className="hidden max-w-40 truncate sm:block">{me?.full_name}</span>
            </Button>
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Content align="end" sideOffset={6} className="z-50 min-w-56 rounded-md border border-line bg-surface p-1 shadow-lg">
              <div className="px-3 py-2">
                <p className="truncate font-medium">{me?.email}</p>
                <p className="text-xs text-ink-2">{me?.roles.join(", ")}</p>
              </div>
              <Menu.Item className="flex cursor-pointer items-center gap-2 rounded px-3 py-2 outline-none data-highlighted:bg-muted" onSelect={() => void signOut()}><LogOut className="size-4" />Sign out</Menu.Item>
            </Menu.Content>
          </Menu.Portal>
        </Menu.Root>
      </header>
      <main id="main" className="mx-auto max-w-[100rem] p-4 lg:p-6"><Suspense fallback={<Loading />}><Outlet /></Suspense></main>
    </div>
  );
}
