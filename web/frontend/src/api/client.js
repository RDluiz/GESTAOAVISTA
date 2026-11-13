import axios from 'axios'
import { limparTodosEstadosPersistidos } from '../hooks/usePersistedState'
import { textoDoDetail } from '../utils/mensagemErro'

const api = axios.create({ baseURL: '/api' })

// Injeta token JWT em toda requisição
api.interceptors.request.use(cfg => {
  const token = localStorage.getItem('oncoprod_token')
  if (token) cfg.headers.Authorization = `Bearer ${token}`
  return cfg
})

// Retentativa automática para falhas transitórias (rede instável, backend
// ainda subindo, 502/503 momentâneo) em requisições GET.
//
// Sem isso, um único hiccup na carga inicial de uma página deixava chips de
// consultores/UFs e outros dados vazios até o usuário dar F5 — e como cada
// página busca seus próprios dados de forma independente, o problema se
// repetia (de forma intermitente) em todas as abas. GET é idempotente,
// então repetir a chamada é seguro; POST/PUT/DELETE nunca são retentados
// aqui.
const MAX_RETRIES = 2
const RETRY_DELAYS_MS = [600, 1500]

function esperar(ms) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

// Aviso de escopo fail-closed (achado B3/P2 da auditoria de 11/08/2026): quando
// o backend não consegue aplicar com segurança o filtro de UF/consultor do
// usuário, ele devolve o resultado VAZIO em vez de arriscar mostrar dado de
// fora do setor (ver app/escopo_aviso.py e app/middleware_aviso_escopo.py no
// backend). O corpo da resposta então vem com um campo extra `aviso_escopo`.
// Aqui a gente detecta isso e dispara um evento global para o Layout mostrar
// um banner — sem essa peça o consultor só via "sem dados" sem saber que era
// um bloqueio de segurança, e não um "não tem título/venda mesmo".
function avisarEscopoSeNecessario(res) {
  const aviso = res?.data?.aviso_escopo
  if (aviso) {
    window.dispatchEvent(new CustomEvent('oncoprod:aviso-escopo', { detail: aviso }))
  }
  return res
}

// Redireciona para login se 401; tenta de novo em falhas transitórias de GET
api.interceptors.response.use(
  res => avisarEscopoSeNecessario(res),
  async err => {
    const cfg = err.config
    const status = err.response?.status
    const isGet = (cfg?.method || 'get').toLowerCase() === 'get'
    const falhaTransitoria = !err.response || status >= 500

    if (cfg && isGet && falhaTransitoria) {
      cfg._retryCount = cfg._retryCount ?? 0
      if (cfg._retryCount < MAX_RETRIES) {
        const delay = RETRY_DELAYS_MS[cfg._retryCount] ?? 1500
        cfg._retryCount += 1
        await esperar(delay)
        return api(cfg)
      }
    }

    // B1 (30/10/2026): `detail` do 422 é uma LISTA de objetos e derrubava a
    // tela ao ser desenhado. Normaliza aqui para texto, uma vez para todas as
    // telas; o original fica em `detail_original`.
    const corpo = err.response?.data
    if (corpo && typeof corpo === 'object' && corpo.detail != null && typeof corpo.detail !== 'string') {
      corpo.detail_original = corpo.detail
      corpo.detail = textoDoDetail(corpo.detail)
    }

    // CORRIGIDO em 10/11/2026: o relator de erros (errorReporter.js) marca
    // a requisição com `semRedirect401` — um 401 ali não derruba a sessão
    // nem recarrega a página (era a causa do laço na tela de login).
    if (status === 401 && !cfg?.semRedirect401) {
      localStorage.removeItem('oncoprod_token')
      localStorage.removeItem('oncoprod_user')
      localStorage.removeItem('oncoprod_consultor')
      limparTodosEstadosPersistidos()
      window.location.href = '/login'
    }
    return Promise.reject(err)
  }
)

export default api
