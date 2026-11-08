import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { post } from "../api/client";
import { ErrorState } from "../components/ui";

export function LoginPage() {
  const [token, setToken] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const client = useQueryClient();
  return (
    <div className="grid min-h-full place-items-center p-4">
      <form className="w-full max-w-sm space-y-4 rounded-lg border border-line bg-panel p-6" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          await post("/api/v1/session", { token });
          setToken("");
          await client.invalidateQueries();
        } catch (err) { setError(err); } finally { setBusy(false); }
      }}>
        <div>
          <h1 className="text-lg font-semibold">Sign in to GhostTrace</h1>
          <p className="text-sm text-muted">Use an API token configured in <code>GHOSTTRACE_TOKENS</code>. The token is exchanged for an HttpOnly session cookie and is not stored by the browser.</p>
        </div>
        <label className="block text-sm">
          API token
          <input type="password" autoComplete="off" required minLength={16} value={token} onChange={(e) => setToken(e.target.value)}
            className="mt-1 w-full rounded-md border border-line bg-sunken px-2 py-1.5" />
        </label>
        {error ? <ErrorState error={error} /> : null}
        <button type="submit" disabled={busy} className="w-full rounded-md bg-accent px-3 py-2 text-sm font-medium text-white disabled:opacity-50">
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
