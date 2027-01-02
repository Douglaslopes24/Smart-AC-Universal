import { QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ServerOff } from 'lucide-react'
import { Component, type ReactNode } from 'react'
import { createBrowserRouter, Navigate, RouterProvider, useRouteError } from 'react-router-dom'
import { Lens } from '@/components/brand'
import { Button, ConfirmProvider, Empty, Notice, ToastProvider } from '@/components/ui'
import { ForcedPasswordPage } from '@/features/auth/ForcedPasswordPage'
import { LoginPage } from '@/features/auth/LoginPage'
import { DashboardPage } from '@/features/dashboard/DashboardPage'
import { AppShell } from '@/layout/AppShell'
import { ApiError } from '@/lib/api'
import { page } from '@/lib/page'
import { RealtimeProvider } from '@/lib/realtime'
import { SessionProvider, useSession } from '@/lib/session'

const SetupPage = page(() => import('@/features/setup/SetupPage'), 'SetupPage')
const SystemPage = page(() => import('@/features/system/SystemPage'), 'SystemPage')
const SettingsPage = page(() => import('@/features/settings/SettingsPage'), 'SettingsPage')
const SettingsIndex = page(() => import('@/features/settings/SettingsPage'), 'SettingsIndex')
const ZonesSection = page(() => import('@/features/settings/ZonesSection'), 'ZonesSection')
const BehaviorSection = page(() => import('@/features/settings/BehaviorSection'), 'BehaviorSection')
const RiskSection = page(() => import('@/features/settings/RiskSection'), 'RiskSection')
const EnvironmentSection = page(() => import('@/features/settings/environment/EnvironmentSection'), 'EnvironmentSection')
const HomeAssistantSection = page(() => import('@/features/settings/environment/HomeAssistantSection'), 'HomeAssistantSection')
const AlertsSection = page(() => import('@/features/settings/alerts/AlertsSection'), 'AlertsSection')
const TelegramSection = page(() => import('@/features/settings/alerts/TelegramSection'), 'TelegramSection')
const WhatsAppSection = page(() => import('@/features/settings/alerts/WhatsAppSection'), 'WhatsAppSection')
const GeneralSection = page(() => import('@/features/settings/GeneralSection'), 'GeneralSection')
const UsersSection = page(() => import('@/features/settings/UsersSection'), 'UsersSection')
const CamerasPage = page(() => import('@/features/cameras/CamerasPage'), 'CamerasPage')
const CameraPage = page(() => import('@/features/cameras/CameraPage'), 'CameraPage')
const ZonesPage = page(() => import('@/features/zones/ZonesPage'), 'ZonesPage')
const RecordingsLayout = page(() => import('@/features/recordings/RecordingsLayout'), 'RecordingsLayout')
const ReplayPage = page(() => import('@/features/recordings/ReplayPage'), 'ReplayPage')
const ClipsPage = page(() => import('@/features/recordings/ClipsPage'), 'ClipsPage')
const AnalysisLayout = page(() => import('@/features/analysis/AnalysisLayout'), 'AnalysisLayout')
const AnalysisIndex = page(() => import('@/features/analysis/AnalysisLayout'), 'AnalysisIndex')
const PatternsPage = page(() => import('@/features/analysis/PatternsPage'), 'PatternsPage')
const BehaviorPage = page(() => import('@/features/behavior/BehaviorPage'), 'BehaviorPage')
const IncidentsPage = page(() => import('@/features/incidents/IncidentsPage'), 'IncidentsPage')
const IncidentPage = page(() => import('@/features/incidents/IncidentPage'), 'IncidentPage')
const StorageSection = page(() => import('@/features/settings/StorageSection'), 'StorageSection')
const DetectionSection = page(() => import('@/features/settings/DetectionSection'), 'DetectionSection')
const CamerasSection = page(() => import('@/features/settings/cameras/CamerasSection'), 'CamerasSection')
const AddCameraPage = page(() => import('@/features/settings/cameras/AddCameraPage'), 'AddCameraPage')
const EditCameraPage = page(() => import('@/features/settings/cameras/EditCameraPage'), 'EditCameraPage')
const AccountPage = page(() => import('@/features/account/AccountPage'), 'AccountPage')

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
