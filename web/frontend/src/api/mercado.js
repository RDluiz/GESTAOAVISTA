import api from './client'

// Aba Mercado — dados abertos dos estados (services/dados_publicos no backend).
// Caminhos SEM o prefixo /api (o client já põe — ver tests/test_frontend_rotas_api.py).
export const getMercadoOpcoes = () => api.get('/mercado/opcoes').then(r => r.data)
export const getMercadoPainel = (params = {}) => api.get('/mercado/painel', { params, timeout: 120000 }).then(r => r.data)
export const getMercadoCompras = (params = {}) => api.get('/mercado/compras', { params, timeout: 120000 }).then(r => r.data)
export const getMercadoStatus = () => api.get('/mercado/status').then(r => r.data)
export const coletarMercado = (pedido) => api.post('/mercado/coletar', pedido).then(r => r.data)
export const getMercadoPlano = (params = {}) => api.get('/mercado/plano', { params, timeout: 120000 }).then(r => r.data)
export const getMercadoPlanoCobertura = (params = {}) => api.get('/mercado/plano-cobertura', { params, timeout: 120000 }).then(r => r.data)
export const getMercadoPlanoRisco = (params = {}) => api.get('/mercado/plano-risco', { params, timeout: 120000 }).then(r => r.data)
export const reconstruirCobertura = () => api.post('/mercado/reconstruir-cobertura').then(r => r.data)
export const coletarPlano = () => api.post('/mercado/coletar-plano').then(r => r.data)
export const corrigirItemPlano = (dados) => api.post('/mercado/plano-item-correcao', dados).then(r => r.data)
export const getMercadoLicitacoes = (params = {}) => api.get('/mercado/licitacoes', { params, timeout: 120000 }).then(r => r.data)
export const getLicitacoesDoContrato = (params = {}) => api.get('/mercado/licitacoes/contrato', { params, timeout: 60000 }).then(r => r.data)
export const coletarLicitacoes = (pedido) => api.post('/mercado/coletar-licitacoes', pedido).then(r => r.data)
export const apagarCorrecaoItemPlano = (params) => api.delete('/mercado/plano-item-correcao', { params }).then(r => r.data)
// 18/11/2026: situação do estoque da SES-RS nos municípios (só para quem vê o RS)
export const getEstoqueRS = (principio_ativo) => api.get('/mercado/estoque-rs', { params: { principio_ativo } }).then(r => r.data)
