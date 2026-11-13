import api from './client'

// Ficha da molécula (services/molecula_ficha.py no backend).
// Caminhos SEM o prefixo /api (o client já põe — ver tests/test_frontend_rotas_api.py).
// Endereço da ficha da molécula — usado nos links das abas Prospecção e
// Oportunidades (abrem numa aba nova do navegador).
export const urlFichaMolecula = nome => (nome ? `/moleculas?nome=${encodeURIComponent(String(nome).trim())}` : null)

export const getSugestoesMolecula = (q) => api.get('/moleculas/sugestoes', { params: { q } }).then(r => r.data)
// filtros: { uf: 'PB,CE', consultor, esfera: 'E,M', meses, meses_externos }
export const getFichaMolecula = (nome, filtros = {}) => api.get('/moleculas/ficha', { params: { nome, ...filtros }, timeout: 60000 }).then(r => r.data)
export const getMercadoMolecula = (nome, filtros = {}) => api.get('/moleculas/mercado', { params: { nome, ...filtros }, timeout: 120000 }).then(r => r.data)
