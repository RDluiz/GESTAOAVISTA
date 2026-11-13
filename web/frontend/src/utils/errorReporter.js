// errorReporter.js — pilar 8 (error reporting).
//
// Coleta tickets de erro com contexto (rota, usuário, versão do build,
// últimas ações, stack) e os envia para POST /api/erros, que grava em
// logs/erros_reporte.jsonl. Se o backend estiver fora (ou o rate limit
// ativo), os tickets ficam numa fila local e são reenviados no próximo boot.
//
// Sanitização (obrigatória): nada de valores de inputs, tokens, senhas ou
// corpos de requisição entram no ticket — só mensagem/stack/labels de UI.
import api from '../api/client'

const CHAVE_FILA = 'oncoprod_erros_pendentes'
const CHAVE_ACOES = 'oncoprod_ultimas_acoes'
const MAX_FILA = 30

function sanitizar(valor, max = 2000) {
  if (typeof valor !== 'string') valor = String(valor ?? '')
  return valor.slice(0, max)
}

/** Registra uma ação do usuário (últimas 10) para contexto do ticket. */
export function registrarAcao(tipo, alvo = '') {
  try {
    const acoes = JSON.parse(localStorage.getItem(CHAVE_ACOES) || '[]')
    acoes.push({
      t: sanitizar(tipo, 20),
      a: sanitizar(alvo, 100),
      rota: sanitizar(window.location.hash || window.location.pathname, 100),
      h: new Date().toISOString().slice(11, 19),
    })
    localStorage.setItem(CHAVE_ACOES, JSON.stringify(acoes.slice(-10)))
  } catch { /* sem storage = sem registro de ações */ }
}

/** Monta o payload do ticket — nunca inclui valores de inputs. */
export function montarTicket(extra = {}) {
  let user = null
  try { user = JSON.parse(localStorage.getItem('oncoprod_user')) } catch { /* não logado */ }
  let acoes = []
  try { acoes = JSON.parse(localStorage.getItem(CHAVE_ACOES) || '[]') || [] } catch { /* ok */ }
  return {
    mensagem: sanitizar(extra.mensagem || '', 2000),
    stack: sanitizar(extra.stack || '', 20000),
    rota: sanitizar(window.location.hash || window.location.pathname, 500),
    versao: sanitizar(window.__APP_VERSION__ || 'dev', 100),
    usuario: sanitizar(user?.username || '', 100),
    acoes: acoes.slice(-10),
    comentario: sanitizar(extra.comentario || '', 4000),
    origem: sanitizar(extra.origem || 'reportar', 50),
  }
}

/** Enfileira e tenta enviar um ticket. */
export function enviarTicket(ticket) {
  try {
    const fila = JSON.parse(localStorage.getItem(CHAVE_FILA) || '[]')
    fila.push(ticket)
    localStorage.setItem(CHAVE_FILA, JSON.stringify(fila.slice(-MAX_FILA)))
  } catch { /* sem storage: tenta enviar direto */ }
  return drenarFila()
}

/** Tenta esvaziar a fila de tickets pendentes (boot ou após reconexão). */
export async function drenarFila() {
  // CORRIGIDO em 10/11/2026: sem token, o POST dava 401, o interceptor
  // apagava a sessão e mandava para /login, a página recarregava e drenava
  // a fila de novo — laço infinito na tela de login (visto no log do
  // backend). Sem login a fila fica guardada; o Layout drena depois.
  let token = ''
  try { token = localStorage.getItem('oncoprod_token') || '' } catch { token = '' }
  if (!token) return
  let fila = []
  try { fila = JSON.parse(localStorage.getItem(CHAVE_FILA) || '[]') } catch { fila = [] }
  while (fila.length) {
    try {
      // `semRedirect401`: relatar um erro nunca pode custar a sessão (client.js).
      await api.post('/erros/', fila[0], { semRedirect401: true })
      fila.shift()
    } catch {
      break // backend fora ou 429 — mantém a fila para a próxima tentativa
    }
  }
  try { localStorage.setItem(CHAVE_FILA, JSON.stringify(fila)) } catch { /* ok */ }
}

/** Captura global de erros não tratados (window.onerror/unhandledrejection). */
export function habilitarCapturaGlobal() {
  const jaLigado = window.__oncoErrorHookAtivo
  if (jaLigado) return
  window.__oncoErrorHookAtivo = true

  window.addEventListener('error', (e) => {
    registrarAcao('erro', e.message)
    enviarTicket(montarTicket({
      mensagem: e.message || 'Erro de script',
      stack: e.error?.stack || '',
      origem: 'erro_nao_tratado',
    }))
  })

  window.addEventListener('unhandledrejection', (e) => {
    const razao = e.reason
    const msg = razao?.message || String(razao || 'Promise rejeitada')
    registrarAcao('promise', msg)
    enviarTicket(montarTicket({
      mensagem: msg,
      stack: razao?.stack || '',
      origem: 'promise_nao_tratada',
    }))
  })
}
