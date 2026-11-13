import api from './client'

export const getResumoPncp   = ()             => api.get('/pncp/resumo').then(r => r.data)
export const getFlagsPncp    = ()             => api.get('/pncp/flags').then(r => r.data)
/** Itens e histórico de UMA flag — o cartão do contrato pede ao abrir (10/11/2026). */
export const getFlagDetalhePncp = (chave)     => api.get('/pncp/flags/detalhe', { params: { chave } }).then(r => r.data)
export const getCruzamentos  = (params = {})  => api.get('/pncp/cruzamentos', { params }).then(r => r.data)
export const getAlvosPncp    = (params = {})  => api.get('/pncp/alvos', { params }).then(r => r.data)
export const varrerPncp      = (body)         => api.post('/pncp/varrer', body).then(r => r.data)
/** Busca um único item (órgão × princípio ativo). Síncrona — leva alguns segundos. */
export const varrerItemPncp  = (body)         => api.post('/pncp/item', body).then(r => r.data)
export const getStatusVarredura = ()          => api.get('/pncp/varredura/status').then(r => r.data)
/** Pede para a varredura parar no próximo alvo; o que já foi achado é gravado. */
export const cancelarVarredura  = ()          => api.post('/pncp/cancelar').then(r => r.data)

export const contarNovidades   = ()            => api.get('/pncp/novidades/contagem').then(r => r.data)
export const getNovidades      = (params = {}) => api.get('/pncp/novidades', { params }).then(r => r.data)
export const marcarLidas       = (ids = null)  => api.post('/pncp/novidades/marcar_lidas', { ids }).then(r => r.data)
export const getMonitor        = (params = {}) => api.get('/pncp/monitor', { params }).then(r => r.data)

/** Varre uma lista explícita de pares {cnpj, principio_ativo} — os da tela. */
export const varrerParesPncp = (pares, extra = {}) =>
  api.post('/pncp/varrer', { pares, limite: pares.length, dias: 730, ...extra }).then(r => r.data)
