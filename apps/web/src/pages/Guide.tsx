import { Link, useNavigate, useParams } from "react-router-dom";
import {
  useDiagnoses, useExperiments, useIncident, useIncidentPatches, useIncidentReproductions, useIncidents,
  usePatchApprovals, usePatchLabApplies, usePatchVerifications,
} from "../api/hooks";
import { PageTitle } from "../components/Layout";
import { Badge, Card, EmptyState, Loading, Select, type Tone } from "../components/ui";
import { useI18n, type Key } from "../i18n";
import { shortId } from "../lib/format";
import { deriveSteps, nextStep, pickPatch, type GuideState, type GuideStep } from "../lib/guide";

/** Guide state → badge shape (the console's rule: a word and a shape, never colour alone). */
const STATE_TONE: Record<GuideState, { tone: Tone; icon: string }> = {
  not_started: { tone: "off", icon: "•" },
  in_progress: { tone: "progress", icon: "◌" },
  waiting: { tone: "progress", icon: "⧗" },
  real: { tone: "done", icon: "✓" },
  simulated: { tone: "sim", icon: "◇" },
  verified: { tone: "done", icon: "✓✓" },
  done: { tone: "done", icon: "✓" },
  attention: { tone: "hot", icon: "!" },
  failed: { tone: "hot", icon: "✕" },
};
const LEGEND: GuideState[] = ["real", "simulated", "verified", "failed", "attention", "waiting", "in_progress", "done", "not_started"];

export function GuideBadge({ state }: { state: GuideState }) {
  const { t } = useI18n();
  const { tone, icon } = STATE_TONE[state];
  return <Badge tone={tone} icon={icon} title={t(`guide.stateHint.${state}` as Key)}>{t(`guide.state.${state}` as Key)}</Badge>;
}

export function GuidePage() {
  const { t, incidentTitle } = useI18n();
  const { incidentId = "" } = useParams();
  const navigate = useNavigate();
  const open = useIncidents({ state: "open" });
  const all = useIncidents({ state: "" });
  const fallback = open.data?.items[0]?.id ?? all.data?.items[0]?.id ?? "";
  const id = incidentId || fallback;

  const incident = useIncident(id);
  const experiments = useExperiments();
  const diagnoses = useDiagnoses(id);
  const reproductions = useIncidentReproductions(id);
  const patches = useIncidentPatches(id);
  const patch = pickPatch(patches.data ?? []);
  const verifications = usePatchVerifications(patch?.id ?? "");
  const approvals = usePatchApprovals(patch?.id ?? "");
  const applies = usePatchLabApplies(patch?.id ?? "");

  const listsLoading = open.isLoading || all.isLoading;
  const steps = deriveSteps({
    incident: id ? incident.data ?? null : null,
    experiments: experiments.data ?? [],
    diagnoses: diagnoses.data ?? [],
    reproductions: reproductions.data ?? [],
    patches: patches.data ?? [],
    verifications: verifications.data ?? [],
    approvals: approvals.data ?? [],
    applies: applies.data ?? [],
  });
  const next = nextStep(steps);
  const choices = all.data?.items ?? [];

  return (
    <>
      <PageTitle kicker={t("guide.kicker")} title={t("guide.title")} subtitle={t("guide.subtitle")} />

      <div className="grid gap-7 lg:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-8">
          {listsLoading ? <Loading /> : choices.length === 0 ? (
            <EmptyState title={t("guide.noIncident")}>
              <p>{t("guide.noIncidentHint")} <Link to="/lab">{t("nav.lab")} →</Link></p>
            </EmptyState>
          ) : (
            <Select label={t("guide.pick")} value={id} onChange={(v) => navigate(`/guide/${v}`)}
              options={choices.map((i) => ({
                value: i.id,
                label: `${i.severity} · ${i.title ? incidentTitle(i.title) : shortId(i.id)} · ${shortId(i.id)}${i.id === fallback ? ` (${t("guide.newestOpen")})` : ""}`,
              }))} />
          )}
          {next ? <NextBox step={next} index={steps.indexOf(next)} /> : (
            <Card variant="ink"><p className="font-semibold">{t("guide.allDone")}</p></Card>
          )}
        </div>
        <Card index="?" title={t("guide.legend")} className="lg:col-span-4">
          <ul className="flex flex-col gap-2 text-[13px]">
            {LEGEND.map((s) => (
              <li key={s} className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] items-start gap-3">
                <span><GuideBadge state={s} /></span><span>{t(`guide.stateHint.${s}` as Key)}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <ol aria-label={t("guide.title")} className="flex flex-col">
        {steps.map((step, n) => <StepRow key={step.id} step={step} n={n} isNext={step === next} />)}
      </ol>

      <p className="border-t border-line pt-3 font-mono text-xs">{t("guide.readOnly")}</p>
    </>
  );
}

function NextBox({ step, index }: { step: GuideStep; index: number }) {
  const { t } = useI18n();
  return (
    <Card variant="signal">
      <div className="font-mono text-xs uppercase">{t("guide.next")} · {t("guide.stepN", { n: index + 1 })}</div>
      <div className="font-wide text-2xl font-black uppercase leading-tight">{t(`guide.step.${step.id}.title` as Key)}</div>
      <p className="mt-1">{t(`guide.step.${step.id}.action` as Key)}</p>
      {step.why && <p className="mt-1 text-[13px]">{t(`guide.why.${step.why}` as Key)}</p>}
      <Link to={step.link} className="mt-2 inline-block border-2 border-current px-3 py-1 text-[13px] font-bold uppercase no-underline">
        {t("guide.open")} →
      </Link>
    </Card>
  );
}

function StepRow({ step, n, isNext }: { step: GuideStep; n: number; isNext: boolean }) {
  const { t, status } = useI18n();
  return (
    <li data-step={step.id} data-state={step.state} aria-current={isNext ? "step" : undefined}
      className={`grid gap-x-6 gap-y-2 border-b border-line py-4 md:grid-cols-[56px_minmax(0,2fr)_minmax(0,3fr)] ${isNext ? "border-l-[6px] border-l-accent pl-3" : ""}`}>
      <div className="font-wide text-3xl font-black leading-none tabular">{String(n + 1).padStart(2, "0")}</div>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-wide text-[15px] font-extrabold uppercase tracking-[0.02em]">{t(`guide.step.${step.id}.title` as Key)}</h2>
          <GuideBadge state={step.state} />
        </div>
        <p className="mt-1 text-[13px]">{t(`guide.step.${step.id}.proves` as Key)}</p>
        {step.why && <p className="mt-1 font-mono text-xs">{t(`guide.why.${step.why}` as Key)}</p>}
        {step.note && <p className="mt-1 font-mono text-xs text-muted">{t(`guide.why.${step.note}` as Key)}</p>}
      </div>
      <div className="min-w-0">
        {step.facts.length > 0 && (
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 font-mono text-xs">
            {step.facts.map((f) => (
              <div key={f.label} className="contents">
                <dt className="uppercase">{t(f.label as Key)}</dt>
                <dd className="break-all">{f.kind === "id" ? shortId(f.value) : f.kind === "status" ? status(f.value) : f.kind === "bool" ? t(f.value === "true" ? "common.yes" : "common.no") : f.value}</dd>
              </div>
            ))}
          </dl>
        )}
        <Link to={step.link} className="mt-2 inline-block text-[13px] font-bold">{t("guide.open")} →</Link>
      </div>
    </li>
  );
}
