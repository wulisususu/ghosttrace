import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { en, type Dict } from "./en";
import { zh } from "./zh";

export type Lang = "en" | "zh";
export const LANGS: Record<Lang, Dict> = { en, zh };
const STORAGE_KEY = "gt-lang";

type Leaves<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${P}${K}` : T[K] extends Record<string, string>
    ? string extends keyof T[K] ? never : Leaves<T[K], `${P}${K}.`>
    : Leaves<T[K], `${P}${K}.`>;
}[keyof T & string];

/** Every static UI string key, e.g. "nav.overview". Dynamic maps (status, rules) use `status()` / `rule()`. */
export type Key = Leaves<Omit<Dict, "status" | "rules" | "integrationNames" | "integrationNotes" | "scenarios">>;
type Vars = Record<string, string | number>;

function lookup(dict: Dict, key: string): string | undefined {
  let node: unknown = dict;
  for (const part of key.split(".")) {
    if (node === null || typeof node !== "object") return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return typeof node === "string" ? node : undefined;
}

export function format(template: string, vars?: Vars): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => (name in vars ? String(vars[name]) : match));
}

export function translate(lang: Lang, key: Key, vars?: Vars): string {
  return format(lookup(LANGS[lang], key) ?? lookup(en, key) ?? key, vars);
}

function readStoredLang(): Lang {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    return value === "zh" || value === "en" ? value : "en";
  } catch {
    return "en";
  }
}

export interface I18n {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: Key, vars?: Vars) => string;
  /** Human label for an API status value; unknown values fall back to the value itself. */
  status: (value?: string | null) => string;
  /** Rule title: the Chinese dictionary when present, else the title the API sent. */
  rule: (id?: string | null, apiTitle?: string | null) => string;
  /** Incident titles start with a rule ID ("R10 …"): show that rule's title in the current language. */
  incidentTitle: (title?: string | null) => string;
  integrationName: (name: string) => string;
  integrationNote: (note: string) => string;
  scenario: (id: string, apiTitle: string) => string;
  ago: (iso?: string | null) => string;
}

export function makeI18n(lang: Lang, setLang: (lang: Lang) => void): I18n {
  const dict = LANGS[lang];
  const t = (key: Key, vars?: Vars) => translate(lang, key, vars);
  return {
    lang, setLang, t,
    status: (v) => {
      const raw = (v ?? "").trim();
      if (!raw) return dict.common.unknown;
      return dict.status[raw.toLowerCase()] ?? dict.status[raw] ?? raw.replace(/_/g, " ");
    },
    rule: (id, apiTitle) => (id && dict.rules[id]) || apiTitle || id || "—",
    incidentTitle: (title) => {
      if (!title) return "—";
      const match = /^(R\d+)\s+/.exec(title);
      return match && dict.rules[match[1]] ? `${match[1]} ${dict.rules[match[1]]}` : title;
    },
    integrationName: (name) => dict.integrationNames[name] ?? name.replace(/_/g, " "),
    integrationNote: (note) => dict.integrationNotes[note] ?? note,
    scenario: (id, apiTitle) => dict.scenarios[id] ?? apiTitle,
    ago: (iso) => {
      if (!iso) return "—";
      const seconds = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
      if (Number.isNaN(seconds)) return "—";
      if (seconds < 60) return t("time.secondsAgo", { n: Math.max(seconds, 0) });
      if (seconds < 3600) return t("time.minutesAgo", { n: Math.round(seconds / 60) });
      if (seconds < 86400) return t("time.hoursAgo", { n: Math.round(seconds / 3600) });
      return t("time.daysAgo", { n: Math.round(seconds / 86400) });
    },
  };
}

// Outside a provider (isolated component tests) the UI falls back to English.
const I18nContext = createContext<I18n>(makeI18n("en", () => {}));

export function LanguageProvider({ children, initial }: { children: ReactNode; initial?: Lang }) {
  const [lang, setLangState] = useState<Lang>(() => initial ?? readStoredLang());
  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
    try { localStorage.setItem(STORAGE_KEY, lang); } catch { /* storage may be unavailable */ }
  }, [lang]);
  const setLang = useCallback((next: Lang) => setLangState(next), []);
  const value = useMemo(() => makeI18n(lang, setLang), [lang, setLang]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18n {
  return useContext(I18nContext);
}

export function LanguageSwitch({ className = "" }: { className?: string }) {
  const { lang, setLang, t } = useI18n();
  return (
    <div role="group" aria-label={t("lang.label")} className={`inline-flex border-2 border-fg ${className}`}>
      {(["en", "zh"] as const).map((code) => (
        <button key={code} type="button" aria-pressed={lang === code} onClick={() => setLang(code)}
          className={`min-h-[34px] px-3 text-[13px] font-semibold ${lang === code ? "bg-fg text-bg" : "hover:bg-sunken"}`}
          lang={code === "zh" ? "zh-CN" : "en"}>
          {code === "en" ? "EN" : "中文"}
        </button>
      ))}
    </div>
  );
}
