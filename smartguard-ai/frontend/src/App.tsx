import { QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ServerOff } from 'lucide-react'
import { Component, lazy, type ReactNode } from 'react'
import { createBrowserRouter, Navigate, RouterProvider, useRouteError } from 'react-router-dom'
import { Lens } from '@/components/brand'
import { Button, ConfirmProvider, Empty, Notice, ToastProvider } from '@/components/ui'
import { ForcedPasswordPage } from '@/features/auth/ForcedPasswordPage'
import { LoginPage } from '@/features/auth/LoginPage'
import { DashboardPage } from '@/features/dashboard/DashboardPage'
import { AppShell } from '@/layout/AppShell'
import { ApiError } from '@/lib/api'
import { RealtimeProvider } from '@/lib/realtime'
import { SessionProvider, useSession } from '@/lib/session'

const SetupPage = lazy(() => import('@/features/setup/SetupPage').then((m) => ({ default: m.SetupPage })))
const SystemPage = lazy(() => import('@/features/system/SystemPage').then((m) => ({ default: m.SystemPage })))
const SettingsPage = lazy(() => import('@/features/settings/SettingsPage').then((m) => ({ default: m.SettingsPage })))
const SettingsIndex = lazy(() => import('@/features/settings/SettingsPage').then((m) => ({ default: m.SettingsIndex })))
const ZonesSection = lazy(() => import('@/features/settings/ZonesSection').then((m) => ({ default: m.ZonesSection })))
const BehaviorSection = lazy(() => import('@/features/settings/BehaviorSection').then((m) => ({ default: m.BehaviorSection })))
const RiskSection = lazy(() => import('@/features/settings/RiskSection').then((m) => ({ default: m.RiskSection })))
const EnvironmentSection = lazy(() => import('@/features/settings/environment/EnvironmentSection').then((m) => ({ default: m.EnvironmentSection })))
const HomeAssistantSection = lazy(() =>
  import('@/features/settings/environment/HomeAssistantSection').then((m) => ({ default: m.HomeAssistantSection })),
)
const AlertsSection = lazy(() => import('@/features/settings/alerts/AlertsSection').then((m) => ({ default: m.AlertsSection })))
const TelegramSection = lazy(() => import('@/features/settings/alerts/TelegramSection').then((m) => ({ default: m.TelegramSection })))
const WhatsAppSection = lazy(() => import('@/features/settings/alerts/WhatsAppSection').then((m) => ({ default: m.WhatsAppSection })))
const GeneralSection = lazy(() => import('@/features/settings/GeneralSection').then((m) => ({ default: m.GeneralSection })))
const UsersSection = lazy(() => import('@/features/settings/UsersSection').then((m) => ({ default: m.UsersSection })))
const CamerasPage = lazy(() => import('@/features/cameras/CamerasPage').then((m) => ({ default: m.CamerasPage })))
const CameraPage = lazy(() => import('@/features/cameras/CameraPage').then((m) => ({ default: m.CameraPage })))
const ZonesPage = lazy(() => import('@/features/zones/ZonesPage').then((m) => ({ default: m.ZonesPage })))
const RecordingsLayout = lazy(() => import('@/features/recordings/RecordingsLayout').then((m) => ({ default: m.RecordingsLayout })))
const ReplayPage = lazy(() => import('@/features/recordings/ReplayPage').then((m) => ({ default: m.ReplayPage })))
const ClipsPage = lazy(() => import('@/features/recordings/ClipsPage').then((m) => ({ default: m.ClipsPage })))
const AnalysisLayout = lazy(() => import('@/features/analysis/AnalysisLayout').then((m) => ({ default: m.AnalysisLayout })))
const AnalysisIndex = lazy(() => import('@/features/analysis/AnalysisLayout').then((m) => ({ default: m.AnalysisIndex })))
const PatternsPage = lazy(() => import('@/features/analysis/PatternsPage').then((m) => ({ default: m.PatternsPage })))
const BehaviorPage = lazy(() => import('@/features/behavior/BehaviorPage').then((m) => ({ default: m.BehaviorPage })))
const IncidentsPage = lazy(() => import('@/features/incidents/IncidentsPage').then((m) => ({ default: m.IncidentsPage })))
const IncidentPage = lazy(() => import('@/features/incidents/IncidentPage').then((m) => ({ default: m.IncidentPage })))
const StorageSection = lazy(() => import('@/features/settings/StorageSection').then((m) => ({ default: m.StorageSection })))
const DetectionSection = lazy(() => import('@/features/settings/DetectionSection').then((m) => ({ default: m.DetectionSection })))
const CamerasSection = lazy(() => import('@/features/settings/cameras/CamerasSection').then((m) => ({ default: m.CamerasSection })))
const AddCameraPage = lazy(() => import('@/features/settings/cameras/AddCameraPage').then((m) => ({ default: m.AddCameraPage })))
const EditCameraPage = lazy(() => import('@/features/settings/cameras/EditCameraPage').then((m) => ({ default: m.EditCameraPage })))
const AccountPage = lazy(() => import('@/features/account/AccountPage').then((m) => ({ default: m.AccountPage })))

function PageError() {
  const error = useRouteError()
  return (
    <Notice
      tone="critical"
      title="Esta página encontrou um erro"
      action={
        <Button small onClick={() => location.reload()}>
          Recarregar
        </Button>
      }
    >
      {error instanceof Error ? error.message : 'Erro desconhecido'}
    </Notice>
  )
}

const router = createBrowserRouter([
  {
    element: <AppShell />,
    children: [
      {
        errorElement: <PageError />,
        children: [
          { index: true, element: <DashboardPage /> },
          { path: 'cameras', element: <CamerasPage /> },
          { path: 'cameras/:id', element: <CameraPage /> },
          { path: 'cameras/:id/zonas', element: <ZonesPage /> },
          { path: 'incidentes', element: <IncidentsPage /> },
          { path: 'incidentes/:id', element: <IncidentPage /> },
          {
            path: 'gravacoes',
            element: <RecordingsLayout />,
            children: [
              { index: true, element: <ReplayPage /> },
              { path: 'salvos', element: <ClipsPage /> },
            ],
          },
          {
            path: 'analise',
            element: <AnalysisLayout />,
            children: [
              { index: true, element: <AnalysisIndex /> },
              { path: 'padroes', element: <PatternsPage /> },
              { path: 'comportamento', element: <BehaviorPage /> },
            ],
          },
          { path: 'sistema', element: <SystemPage /> },
          {
            path: 'configuracoes',
            element: <SettingsPage />,
            children: [
              { index: true, element: <SettingsIndex /> },
              { path: 'cameras', element: <CamerasSection /> },
              { path: 'cameras/nova', element: <AddCameraPage /> },
              { path: 'cameras/:id', element: <EditCameraPage /> },
              { path: 'zonas', element: <ZonesSection /> },
              { path: 'ia', element: <DetectionSection /> },
              { path: 'comportamento', element: <BehaviorSection /> },
              { path: 'risco', element: <RiskSection /> },
              { path: 'ambiente', element: <EnvironmentSection /> },
              { path: 'home-assistant', element: <HomeAssistantSection /> },
              { path: 'alertas', element: <AlertsSection /> },
              { path: 'telegram', element: <TelegramSection /> },
              { path: 'whatsapp', element: <WhatsAppSection /> },
              { path: 'armazenamento', element: <StorageSection /> },
              { path: 'local', element: <GeneralSection /> },
              { path: 'usuarios', element: <UsersSection /> },
            ],
          },
          { path: 'conta', element: <AccountPage /> },
          { path: '*', element: <Navigate to="/" replace /> },
        ],
      },
    ],
  },
])

const Opening = () => (
  <div role="status" className="grid min-h-dvh place-items-center bg-deep">
    <Lens className="size-16 animate-pulse" />
    <span className="sr-only">Abrindo o SmartGuard AI</span>
  </div>
)

function Gate() {
  const { access } = useSession()
  switch (access.state) {
    case 'loading':
      return <Opening />
    case 'unreachable':
      return (
        <main className="grid min-h-dvh place-items-center bg-deep">
          <Empty
            icon={ServerOff}
            title="O servidor não respondeu"
            action={
              <Button variant="primary" onClick={access.retry}>
                Tentar de novo
              </Button>
            }
          >
            {access.error.message}
          </Empty>
        </main>
      )
    case 'setup':
      return <SetupPage />
    case 'anonymous':
      return <LoginPage />
    case 'signed-in':
      return access.me.user.must_change_password ? (
        <ForcedPasswordPage />
      ) : (
        <RealtimeProvider>
          <RouterProvider router={router} />
        </RealtimeProvider>
      )
  }
}

/** Última barreira: um erro de programação mostra uma explicação em vez de uma tela vazia. */
class CrashGuard extends Component<{ children: ReactNode }, { error?: Error }> {
  override state: { error?: Error } = {}
  static getDerivedStateFromError(error: Error) {
    return { error }
  }
  override render() {
    if (!this.state.error) return this.props.children
    return (
      <main className="grid min-h-dvh place-items-center p-4">
        <Notice
          tone="critical"
          title="O painel encontrou um erro"
          action={
            <Button small onClick={() => location.reload()}>
              Recarregar
            </Button>
          }
        >
          {this.state.error.message} A gravação e a análise continuam no servidor.
        </Notice>
      </main>
    )
  }
}

export function createQueryClient() {
  return new QueryClient({
    queryCache: new QueryCache(),
    defaultOptions: {
      queries: {
        staleTime: 10_000,
        // Erros do servidor podem ser passageiros. Falta de permissão e dados inválidos não são.
        retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      },
    },
  })
}

const client = createQueryClient()

export function App() {
  return (
    <CrashGuard>
      <QueryClientProvider client={client}>
        <ToastProvider>
          <ConfirmProvider>
            <SessionProvider>
              <Gate />
            </SessionProvider>
          </ConfirmProvider>
        </ToastProvider>
      </QueryClientProvider>
    </CrashGuard>
  )
}
