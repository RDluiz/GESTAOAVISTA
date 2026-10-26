import api from './client'

// Planilha "KPI DE PROCESSOS DIÁRIO" — ver services/kpi_processos.py no backend.
// Caminhos SEM o prefixo /api (o client já põe — ver tests/test_frontend_rotas_api.py).
export const getKpiStatus = () => api.get('/kpi/status').then(r => r.data)
export const getKpiCargas = (limite = 30) => api.get('/kpi/cargas', { params: { limite } }).then(r => r.data)
export const enviarKpiPlanilha = (arquivo, forcar = false) => {
  const fd = new FormData()
  fd.append('file', arquivo)
  return api.post('/kpi/importar', fd, { params: { forcar }, timeout: 600000 }).then(r => r.data)
}

// Fase 2 — ligação checklist ↔ contrato ↔ venda (services/kpi_ligacao.py).
export const getKpiLigacao = () => api.get('/kpi/ligacao').then(r => r.data)
export const getKpiFunil = (params = {}) => api.get('/kpi/funil', { params }).then(r => r.data)
