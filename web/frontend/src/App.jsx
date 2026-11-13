import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { lazy, Suspense } from 'react'
import { AuthProvider } from './hooks/useAuth'
import { ConsultorProvider } from './hooks/useConsultor'
import ProtectedRoute from './components/ProtectedRoute'
import ErrorBoundary from './components/ErrorBoundary'

// Lazy Loading — cada página só baixa quando o usuário navega até ela
const LoginPage = lazy(() => import('./pages/LoginPage'))
const Layout = lazy(() => import('./components/Layout'))
const DashboardPage = lazy(() => import('./pages/DashboardPage'))
const ContratosPage = lazy(() => import('./pages/ContratosPage'))
const RegrasPage = lazy(() => import('./pages/RegrasPage'))
const RelatorioPage = lazy(() => import('./pages/RelatorioPage'))
const VendasPage = lazy(() => import('./pages/VendasPage'))
const UsersPage = lazy(() => import('./pages/UsersPage'))
const CmmPage = lazy(() => import('./pages/CmmPage'))
const ReservasPage = lazy(() => import('./pages/ReservasPage'))
const ClientesUnificadosPage = lazy(() => import('./pages/ClientesUnificadosPage'))
const VinculosOrgaoPage = lazy(() => import('./pages/VinculosOrgaoPage'))
const KpiProcessosPage = lazy(() => import('./pages/KpiProcessosPage'))
const AjustesPage = lazy(() => import('./pages/AjustesPage'))
const TitulosPage = lazy(() => import('./pages/TitulosPage'))
const AuditoriaPage = lazy(() => import('./pages/AuditoriaPage'))
const DashboardComparativoPage = lazy(() => import('./pages/DashboardComparativoPage'))
const ConfiguracoesPage = lazy(() => import('./pages/ConfiguracoesPage'))
const MercadoPage = lazy(() => import('./pages/MercadoPage'))
const MoleculasPage = lazy(() => import('./pages/MoleculasPage'))

function Loading() {
  return (
    <div className="flex items-center justify-center h-screen bg-gray-50">
      <div className="flex flex-col items-center gap-3">
        <div className="w-8 h-8 border-2 border-brand-600 border-t-transparent rounded-full animate-spin" />
        <p className="text-sm text-gray-500">Carregando…</p>
      </div>
    </div>
  )
}

export default function App() {
  return (
    <ErrorBoundary>
      <AuthProvider>
        <ConsultorProvider>
          <BrowserRouter>
            <Suspense fallback={<Loading />}>
              <Routes>
                <Route path="/login" element={<LoginPage />} />
                <Route element={<ProtectedRoute><Layout /></ProtectedRoute>}>
                  <Route path="/" element={<Navigate to="/relatorio" replace />} />
                  <Route path="/dashboard" element={<DashboardPage />} />
                  <Route path="/contratos" element={<ContratosPage />} />
                  <Route path="/relatorio" element={<RelatorioPage />} />
                  <Route path="/vendas" element={<VendasPage />} />
                  <Route path="/usuarios" element={<UsersPage />} />
                  <Route path="/cmm" element={<CmmPage />} />
                  <Route path="/reservas" element={<ReservasPage />} />
                  <Route path="/clientes-unificados" element={<ClientesUnificadosPage />} />
                  <Route path="/vinculos-orgao" element={<VinculosOrgaoPage />} />
                  <Route path="/processos-kpi" element={<KpiProcessosPage />} />
                  <Route path="/ajustes" element={<AjustesPage />} />
                  <Route path="/titulos" element={<TitulosPage />} />
                  <Route path="/auditoria" element={<AuditoriaPage />} />
                  <Route path="/dashboard-comparativo" element={<DashboardComparativoPage />} />
                  <Route path="/configuracoes" element={<ConfiguracoesPage />} />
                  <Route path="/mercado" element={<MercadoPage />} />
                  <Route path="/regras" element={<RegrasPage />} />
                  <Route path="/moleculas" element={<MoleculasPage />} />
                </Route>
                <Route path="*" element={<Navigate to="/relatorio" replace />} />
              </Routes>
            </Suspense>
          </BrowserRouter>
        </ConsultorProvider>
      </AuthProvider>
    </ErrorBoundary>
  )
}
