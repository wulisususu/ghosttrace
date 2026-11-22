import { Navigate, Route, Routes } from "react-router-dom";
import { ApiError } from "./api/client";
import { useMe } from "./api/hooks";
import { Layout } from "./components/Layout";
import { useI18n } from "./i18n";
import { ErrorState, Loading } from "./components/ui";
import { GuidePage } from "./pages/Guide";
import { DiagnosisPage, IncidentDetailPage, IncidentsPage } from "./pages/Incidents";
import { LoginPage } from "./pages/Login";
import { DashboardPage, TargetsPage, TraceDetailPage, TracesPage } from "./pages/Observe";
import { FaultLabPage, RunnersPage, SecurityPage, SettingsPage } from "./pages/Operations";
import {
  PatchReviewPage, PatchesPage, ReproductionsPage, VerificationDetailPage, VerificationsPage,
} from "./pages/Repair";

export function App() {
  const me = useMe();
  const { t } = useI18n();
  if (me.isLoading) return <div className="p-6"><Loading label={t("common.checkingSession")} /></div>;
  if (me.error instanceof ApiError && me.error.status === 401) return <LoginPage />;
  if (me.error) return <div className="p-4"><ErrorState error={me.error} onRetry={() => void me.refetch()} /></div>;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<DashboardPage />} />
        <Route path="guide" element={<GuidePage />} />
        <Route path="guide/:incidentId" element={<GuidePage />} />
        <Route path="targets" element={<TargetsPage />} />
        <Route path="traces" element={<TracesPage />} />
        <Route path="traces/:taskId" element={<TraceDetailPage />} />
        <Route path="incidents" element={<IncidentsPage />} />
        <Route path="incidents/:id" element={<IncidentDetailPage />} />
        <Route path="diagnoses/:id" element={<DiagnosisPage />} />
        <Route path="reproductions" element={<ReproductionsPage />} />
        <Route path="patches" element={<PatchesPage />} />
        <Route path="patches/:id" element={<PatchReviewPage />} />
        <Route path="verifications" element={<VerificationsPage />} />
        <Route path="verifications/:id" element={<VerificationDetailPage />} />
        <Route path="security" element={<SecurityPage />} />
        <Route path="lab" element={<FaultLabPage />} />
        <Route path="runners" element={<RunnersPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
