import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { post } from "../api/client";
import { Logo, applyTheme, storedTheme } from "../components/Layout";
import { ErrorState, buttonClass } from "../components/ui";
import { LanguageSwitch, useI18n } from "../i18n";

export function LoginPage() {
  const { t } = useI18n();
  const [token, setToken] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const client = useQueryClient();
  // The login page renders without the Layout (and its theme select): still honour the stored choice.
  useEffect(() => applyTheme(storedTheme()), []);
  return (
    <div className="flex min-h-screen flex-wrap" data-testid="login">
      <div className="flex min-h-[360px] flex-[1_1_520px] flex-col justify-between gap-10 bg-fg p-8 text-bg sm:p-12">
        <Logo inverted />
        <div>
          <div className="mb-3 font-mono text-xs uppercase opacity-70">{t("app.tagline")}</div>
          <p className="font-wide text-5xl font-black leading-[1.05] tracking-tight sm:text-6xl">{t("login.headline1")}<br />{t("login.headline2")}</p>
          <p className="mt-4 max-w-md opacity-80">{t("login.pitch")}</p>
        </div>
        <div aria-hidden="true" />
      </div>
      <div className="flex flex-[1_1_420px] flex-col justify-center gap-6 p-8 sm:p-12">
        <div className="flex items-center justify-between gap-3">
          <span className="font-mono text-xs uppercase">{t("login.kicker")}</span>
          <LanguageSwitch />
        </div>
        <h1 className="font-wide text-4xl font-black tracking-tight">{t("login.title")}</h1>
        <form className="flex max-w-md flex-col gap-4" onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            await post("/api/v1/session", { token });
            setToken("");
            await client.invalidateQueries();
          } catch (err) { setError(err); } finally { setBusy(false); }
        }}>
          <label className="flex flex-col gap-1.5">
            <span className="font-mono text-xs uppercase">{t("login.tokenLabel")}</span>
            <input type="password" autoComplete="off" required minLength={16} value={token} onChange={(e) => setToken(e.target.value)}
              className="field-input min-h-[48px]" />
          </label>
          <p className="font-mono text-xs leading-relaxed text-muted">{t("login.tokenHelp")}</p>
          {error ? <ErrorState error={error} /> : null}
          <button type="submit" disabled={busy} className={`${buttonClass("primary")} min-h-[48px] text-[15px]`}>
            {busy ? t("login.submitting") : `${t("login.submit")} →`}
          </button>
        </form>
      </div>
    </div>
  );
}
