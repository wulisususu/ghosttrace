import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import { LanguageSwitch, useI18n, type Key } from "../i18n";
import { Badge } from "./ui";

const NAV: { to: string; key: Key; phone?: boolean }[] = [
  { to: "/", key: "nav.overview", phone: true },
  { to: "/guide", key: "nav.guide" },
  { to: "/targets", key: "nav.targets" },
  { to: "/traces", key: "nav.traces" },
  { to: "/incidents", key: "nav.incidents", phone: true },
  { to: "/reproductions", key: "nav.reproductions" },
  { to: "/patches", key: "nav.patches", phone: true },
  { to: "/verifications", key: "nav.verifications" },
  { to: "/security", key: "nav.security" },
  { to: "/lab", key: "nav.lab", phone: true },
  { to: "/runners", key: "nav.runners" },
  { to: "/settings", key: "nav.settings" },
];

type Theme = "system" | "light" | "dark";

export function storedTheme(): Theme {
  try {
    const value = localStorage.getItem("gt-theme");
    return value === "light" || value === "dark" ? value : "system";
  } catch { return "system"; }
}

/** Apply a theme to <html>; also used by the login page, which renders without the Layout. */
export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
}

function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(storedTheme);
  useEffect(() => {
    applyTheme(theme);
    try { localStorage.setItem("gt-theme", theme); } catch { /* storage may be unavailable */ }
  }, [theme]);
  return [theme, setTheme];
}

export function Logo({ inverted = false }: { inverted?: boolean }) {
  return (
    <span className="inline-flex items-center gap-3">
      <svg width="36" height="36" viewBox="0 0 40 40" aria-hidden="true" className="shrink-0">
        <rect width="40" height="40" className={inverted ? "fill-bg" : "fill-fg"} />
        <path d="M11 28V18a9 9 0 0 1 18 0v10l-3-2-3 2-3-2-3 2-3-2z" fill="none" className="stroke-accent" strokeWidth="2.2" strokeLinejoin="round" />
      </svg>
      <span className="font-wide text-2xl font-black tracking-tight">GHOSTTRACE</span>
    </span>
  );
}

function ThemeSelect() {
  const { t } = useI18n();
  const [theme, setTheme] = useTheme();
  return (
    <label className="inline-flex items-center">
      <span className="sr-only">{t("theme.label")}</span>
      <select value={theme} onChange={(e) => setTheme(e.target.value as Theme)} className="min-h-[38px] border-2 border-fg bg-transparent px-2 text-[13px] font-semibold">
        <option value="system">{t("theme.system")}</option>
        <option value="light">{t("theme.light")}</option>
        <option value="dark">{t("theme.dark")}</option>
      </select>
    </label>
  );
}

const navClass = ({ isActive }: { isActive: boolean }) =>
  `whitespace-nowrap border-b-[3px] py-1.5 text-[13px] font-bold uppercase tracking-[0.04em] no-underline ${isActive ? "border-accent" : "border-transparent hover:border-fg"}`;

export function Layout({ children }: { children?: ReactNode }) {
  const me = useMe();
  const client = useQueryClient();
  const { t } = useI18n();
  const [moreOpen, setMoreOpen] = useState(false);
  const location = useLocation();
  useEffect(() => setMoreOpen(false), [location.pathname]);
  return (
    <div className="min-h-full pb-20 md:pb-0">
      <div className="mx-auto flex max-w-[1440px] flex-col gap-4 px-4 pt-5 sm:px-6 lg:px-10">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <NavLink to="/" className="text-fg no-underline" aria-label="GhostTrace"><Logo /></NavLink>
            <Badge tone="hot" icon="" title={t("header.labOnlyHint")}>{t("header.labOnly")}</Badge>
          </div>
          <div className="flex flex-wrap items-center gap-2 sm:gap-3">
            <LanguageSwitch />
            <ThemeSelect />
            {me.data && (
              <>
                <span className="hidden font-mono text-xs lg:inline" title={me.data.roles.join(", ")}>
                  {me.data.actor_id} · {me.data.roles.join(" · ")}
                </span>
                <button type="button" className="min-h-[38px] border-2 border-fg px-3 text-[13px] font-semibold hover:bg-sunken" onClick={async () => {
                  await api("DELETE", "/api/v1/session");
                  await client.invalidateQueries();
                }}>{t("common.signOut")}</button>
              </>
            )}
          </div>
        </header>
        <nav aria-label={t("nav.label")} className="hidden flex-wrap gap-x-5 gap-y-1 border-b border-line pb-1 md:flex">
          {NAV.map((n) => <NavLink key={n.to} to={n.to} end={n.to === "/"} className={navClass}>{t(n.key)}</NavLink>)}
        </nav>
      </div>

      <main className="mx-auto flex min-w-0 max-w-[1440px] flex-col gap-7 px-4 pb-12 pt-6 sm:px-6 lg:px-10">{children ?? <Outlet />}</main>

      {/* Phone: bottom tabs for the four most used areas, "More" opens the full list. */}
      <nav aria-label={t("nav.label")} className="fixed inset-x-0 bottom-0 z-20 border-t-[3px] border-line bg-bg md:hidden">
        {moreOpen && (
          <div id="more-nav" className="grid max-h-[60vh] grid-cols-2 overflow-y-auto border-b border-line">
            {NAV.filter((n) => !n.phone).map((n) => (
              <NavLink key={n.to} to={n.to} className={({ isActive }) => `border-b border-r border-hair px-4 py-3 text-sm font-bold no-underline ${isActive ? "bg-fg text-bg" : ""}`}>
                {t(n.key)}
              </NavLink>
            ))}
          </div>
        )}
        <div className="flex">
          {NAV.filter((n) => n.phone).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"} className={({ isActive }) => `flex min-h-[52px] flex-1 items-center justify-center px-1 text-center text-[13px] font-bold no-underline ${isActive ? "bg-fg text-bg" : ""}`}>
              {t(n.key)}
            </NavLink>
          ))}
          <button type="button" aria-expanded={moreOpen} aria-controls="more-nav" onClick={() => setMoreOpen(!moreOpen)}
            className={`min-h-[52px] flex-1 text-[13px] font-bold ${moreOpen ? "bg-fg text-bg" : ""}`}>{t("common.more")}</button>
        </div>
      </nav>
    </div>
  );
}

export function PageTitle({ title, subtitle, actions, kicker }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; kicker?: ReactNode }) {
  return (
    <div className="grid gap-4 lg:grid-cols-12 lg:items-end">
      <div className="min-w-0 lg:col-span-8">
        {kicker && <div className="mb-1 font-mono text-xs uppercase">{kicker}</div>}
        <h1 className="break-words font-wide text-[34px] font-black leading-[1.02] tracking-tight sm:text-5xl">{title}</h1>
        {subtitle && <div className="mt-2 max-w-3xl text-sm">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 lg:col-span-4 lg:justify-end">{actions}</div>}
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
