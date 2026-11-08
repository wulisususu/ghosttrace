import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { LanguageProvider, type Lang } from "../i18n";

export function renderWithProviders(ui: ReactElement, route = "/", lang?: Lang) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <LanguageProvider initial={lang}>
        <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
      </LanguageProvider>
    </QueryClientProvider>,
  );
}

/** Route-table fetch double: each test declares the API responses it relies on. */
export function mockFetch(routes: Record<string, { status?: number; body: unknown } | ((init?: RequestInit) => { status?: number; body: unknown })>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    const key = Object.keys(routes).find((k) => url === k || url.startsWith(k + "?") || (k.endsWith("*") && url.startsWith(k.slice(0, -1))));
    if (!key) return new Response(JSON.stringify({ error: { code: "not_found", message: url } }), { status: 404 });
    const entry = typeof routes[key] === "function" ? (routes[key] as (i?: RequestInit) => { status?: number; body: unknown })(init) : routes[key];
    const e = entry as { status?: number; body: unknown };
    return new Response(e.status === 204 ? null : JSON.stringify(e.body), { status: e.status ?? 200 });
  });
  vi.stubGlobal("fetch", fn);
  return calls;
}

export const ME = { actor_id: "admin", roles: ["viewer", "operator", "approver", "admin"], via: "session" };
