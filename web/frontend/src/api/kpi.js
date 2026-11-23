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

// Fases 3 e 4 — abas do painel (services/kpi_painel.py e services/kpi_nao_captados.py).
export const getKpiPainel = (params = {}) => api.get('/kpi/painel', { params, timeout: 180000 }).then(r => r.data)
export const getKpiDispensas = (params = {}) => api.get('/kpi/dispensas', { params }).then(r => r.data)
export const salvarKpiMotivo = (chave, motivo, texto) => api.post('/kpi/motivo', { chave, motivo, texto }).then(r => r.data)
export const apagarKpiMotivo = (chave) => api.delete(`/kpi/motivo/${encodeURIComponent(chave)}`).then(r => r.data)
export const getKpiNaoCaptados = (params = {}) => api.get('/kpi/nao_captados', { params, timeout: 180000 }).then(r => r.data)
export const decidirKpiNaoCaptado = (numero_controle, decisao) =>
  api.post('/kpi/nao_captados/decisao', { numero_controle, decisao }).then(r => r.data)
export const getKpiSaldo = (params = {}) => api.get('/kpi/saldo_a_vencer', { params }).then(r => r.data)
export const getKpiOpcoes = () => api.get('/kpi/opcoes').then(r => r.data)
export const getKpiProdutosMolecula = () => api.get('/kpi/produtos_molecula').then(r => r.data)
export const salvarKpiProdutoMolecula = (chave, produto, principio_ativo) =>
  api.post('/kpi/produto_molecula', { chave, produto, principio_ativo }, { timeout: 120000 }).then(r => r.data)
export const getKpiDlAndamento = (params = {}) => api.get('/kpi/dl_andamento', { params, timeout: 180000 }).then(r => r.data)
export const conferirKpiDl = (codigo) => api.post('/kpi/dl_andamento/conferir', { codigo }, { timeout: 120000 }).then(r => r.data)
export const getKpiMudancas = (params = {}) => api.get('/kpi/mudancas', { params }).then(r => r.data)
export const getKpiMudancasCargas = () => api.get('/kpi/mudancas/cargas').then(r => r.data)
export const getKpiMudancasItem = (aba, chave) => api.get('/kpi/mudancas/item', { params: { aba, chave } }).then(r => r.data)
// Linha do tempo completa de um item, aberta de qualquer aba (12/11/2026): { aba, chave } | { codigo } | { contrato_id }.
export const getKpiLinhaDoTempo = (params) => api.get('/kpi/linha_do_tempo', { params }).then(r => r.data)
export const getKpiQualidade = () => api.get('/kpi/qualidade').then(r => r.data)

// Capa (09/11/2026) — a dinâmica "Acompanhamento checklist" + funil (services/kpi_dashboard.py).
export const getKpiDashboard = (params = {}) => api.get('/kpi/dashboard', { params, timeout: 180000 }).then(r => r.data)
export const getKpiChecklistItens = (params = {}) => api.get('/kpi/checklist_itens', { params, timeout: 180000 }).then(r => r.data)
export const getKpiPropostaResumo = (params = {}) => api.get('/kpi/proposta_resumo', { params, timeout: 180000 }).then(r => r.data)
// Procurar nas duas agendas (checklist e proposta) de uma vez — 23/11/2026.
export const procurarKpi = (params = {}) => api.get('/kpi/procurar', { params, timeout: 180000 }).then(r => r.data)
