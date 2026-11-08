import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import { Badge } from "./ui";

const NAV: { to: string; label: string; section: string }[] = [
  { to: "/", label: "Dashboard", section: "Observe" },
  { to: "/targets", label: "Targets", section: "Observe" },
  { to: "/traces", label: "Agent Traces", section: "Observe" },
  { to: "/incidents", label: "Incidents", section: "Diagnose" },
  { to: "/reproductions", label: "Reproduction Jobs", section: "Repair" },
  { to: "/patches", label: "AI Patch Review", section: "Repair" },
  { to: "/verifications", label: "Verification Results", section: "Repair" },
  { to: "/security", label: "Security Events", section: "Operate" },
  { to: "/lab", label: "Fault Lab", section: "Operate" },
  { to: "/runners", label: "Runner Status", section: "Operate" },
  { to: "/settings", label: "Settings & Audit", section: "Operate" },
];

type Theme = "system" | "light" | "dark";

function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try { return (localStorage.getItem("gt-theme") as Theme) || "system"; } catch { return "system"; }
  });
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
    try { localStorage.setItem("gt-theme", theme); } catch { /* storage may be unavailable */ }
  }, [theme]);
  return [theme, setTheme];
}

export function Layout({ children }: { children?: ReactNode }) {
  const me = useMe();
  const client = useQueryClient();
  const [theme, setTheme] = useTheme();
  const [open, setOpen] = useState(false);
  const sections = [...new Set(NAV.map((n) => n.section))];
  return (
    <div className="min-h-full md:flex">
      <aside className={`border-b border-line bg-panel md:sticky md:top-0 md:h-screen md:w-60 md:shrink-0 md:border-b-0 md:border-r ${open ? "" : ""}`}>
        <div className="flex items-center justify-between px-4 py-3">
          <div className="flex items-center gap-2 font-semibold">
            <span aria-hidden="true" className="grid h-7 w-7 place-items-center rounded-md bg-accent text-white">◗</span>
            GhostTrace
          </div>
          <button className="rounded border border-line px-2 py-1 text-xs md:hidden" aria-expanded={open}
            aria-controls="main-nav" onClick={() => setOpen(!open)}>Menu</button>
        </div>
        <nav id="main-nav" aria-label="Main" className={`${open ? "block" : "hidden"} px-2 pb-3 md:block`}>
          {sections.map((section) => (
            <div key={section} className="mb-3">
              <div className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-muted">{section}</div>
              {NAV.filter((n) => n.section === section).map((n) => (
                <NavLink key={n.to} to={n.to} end={n.to === "/"} onClick={() => setOpen(false)}
                  className={({ isActive }) => `block rounded-md px-2 py-1.5 text-sm ${isActive ? "bg-accent/15 font-medium text-accent" : "hover:bg-sunken"}`}>
                  {n.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2 border-b border-line bg-bg/90 px-4 py-2 backdrop-blur">
          <div className="flex items-center gap-2 text-xs">
            <Badge tone="warn" title="Repairs are only ever applied to the dedicated lab">Lab only</Badge>
            <span className="hidden text-muted sm:inline">Evidence-driven failure diagnosis, reproduction and verified repair</span>
          </div>
          <div className="flex items-center gap-2 text-sm">
            <label className="text-xs">
              <span className="sr-only">Theme</span>
              <select value={theme} onChange={(e) => setTheme(e.target.value as Theme)}
                className="rounded border border-line bg-panel px-1 py-0.5">
                <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
              </select>
            </label>
            {me.data && (
              <>
                <span className="text-xs"><b>{me.data.actor_id}</b> <span className="text-muted">({me.data.roles.join(", ")})</span></span>
                <button className="rounded border border-line px-2 py-0.5 text-xs" onClick={async () => {
                  await api("DELETE", "/api/v1/session");
                  await client.invalidateQueries();
                }}>Sign out</button>
              </>
            )}
          </div>
        </header>
        <main className="mx-auto min-w-0 max-w-[1500px] space-y-4 p-4">{children ?? <Outlet />}</main>
      </div>
    </div>
  );
}

export function PageTitle({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-2">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {subtitle && <p className="text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function useRoles(): Set<string> {
  const me = useMe();
  return new Set(me.data?.roles ?? []);
}

export function hasRole(roles: Set<string>, role: string): boolean {
  return roles.has(role) || roles.has("admin");
}
