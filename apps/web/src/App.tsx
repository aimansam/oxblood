import { Navigate, Route, Routes } from 'react-router-dom';
import { AppShell } from '@/components/AppShell';
import { ParticipantShell } from '@/components/ParticipantShell';
import { RequireAuth, RequireOperator, RequireParticipant } from '@/components/RequireAuth';
import { MyMissionPage } from '@/features/mission/MyMissionPage';
import { ExercisesPage } from '@/features/exercises/ExercisesPage';
import { CompetitionPage } from '@/features/competition/CompetitionPage';
import { InfrastructurePage } from '@/features/infrastructure/InfrastructurePage';
import { MissionControlPage } from '@/features/mission/MissionControlPage';
import { ReportDetail } from '@/features/reports/ReportDetail';
import { ReportsPage } from '@/features/reports/ReportsPage';
import { ScoreboardPage } from '@/features/scoreboard/ScoreboardPage';
import { ScoreboardScreen } from '@/features/scoreboard/ScoreboardScreen';
import { SettingsPage } from '@/features/settings/SettingsPage';
import { LoginPage } from '@/features/login/LoginPage';
import { PlayersPage } from '@/features/players/PlayersPage';
import { MySkillsPage, PlayerSkillsPage } from '@/features/skills/SkillsPages';
import { ThreatMapPage } from '@/features/threat-map/ThreatMapView';
import { WizardProvider } from '@/features/wizard/WizardProvider';
import { OverviewPage } from '@/features/overview/OverviewPage';
import { OrganizationDetail } from '@/features/scenarios/OrganizationDetail';
import { ChangePasswordPage } from '@/features/login/ChangePasswordPage';
import { OrganizationsPage } from '@/features/scenarios/OrganizationsPage';

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/change-password" element={<ChangePasswordPage />} />
      <Route element={<RequireAuth />}>
        <Route path="live/:id" element={<ThreatMapPage />} />
        <Route element={<RequireParticipant />}>
          <Route element={<ParticipantShell />}>
            <Route path="mission" element={<MyMissionPage />} />
            <Route path="skills" element={<MySkillsPage />} />
          </Route>
        </Route>
        <Route element={<RequireOperator />}>
          <Route path="scoreboard/screen" element={<ScoreboardScreen />} />
          <Route
            element={
              <WizardProvider>
                <AppShell />
              </WizardProvider>
            }
          >
            <Route index element={<OverviewPage />} />
            <Route path="exercises" element={<ExercisesPage />} />
            <Route path="mission-control" element={<MissionControlPage />} />
            <Route path="infrastructure" element={<InfrastructurePage />} />
            <Route path="scoreboard" element={<ScoreboardPage />} />
            <Route path="reports" element={<ReportsPage />} />
            <Route path="reports/:id" element={<ReportDetail />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="players" element={<PlayersPage />} />
            <Route path="players/:id/skills" element={<PlayerSkillsPage />} />
            <Route path="teams" element={<Navigate to={`/players${window.location.search}`} replace />} />
            <Route path="competition" element={<CompetitionPage />} />
            <Route path="organizations" element={<OrganizationsPage />} />
            <Route path="organizations/:id" element={<OrganizationDetail />} />
            <Route path="*" element={<OverviewPage />} />
          </Route>
        </Route>
      </Route>
    </Routes>
  );
}
