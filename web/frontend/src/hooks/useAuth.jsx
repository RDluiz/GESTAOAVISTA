import { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react'
import { login as apiLogin } from '../api/auth'
import api from '../api/client'
import { limparTodosEstadosPersistidos } from './usePersistedState'

const AuthContext = createContext(null)

// Token expira em ACCESS_TOKEN_EXPIRE_MINUTES (60min no backend, ver
// app/config.py) contados a partir do LOGIN, sem renovação — quem ficasse
// mexendo no sistema por mais de uma hora era jogado pro login do nada, no
// meio de uma busca. Aqui a sessão se renova sozinha enquanto o usuário
// está ativo (mexeu na tela há pouco tempo); quem realmente ficar parado
// continua sendo deslogado quando o token vencer de verdade.
const VERIFICA_A_CADA_MS = 5 * 60 * 1000       // checa a cada 5 min
const JANELA_ATIVIDADE_MS = 20 * 60 * 1000     // só renova se mexeu nos últimos 20 min
const EVENTOS_ATIVIDADE = ['mousedown', 'keydown', 'scroll', 'touchstart']

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => {
    try { return JSON.parse(localStorage.getItem('oncoprod_user')) } catch { return null }
  })
  const ultimaAtividadeRef = useRef(Date.now())

  useEffect(() => {
    if (!user) return

    const marcarAtividade = () => { ultimaAtividadeRef.current = Date.now() }
    EVENTOS_ATIVIDADE.forEach(ev => window.addEventListener(ev, marcarAtividade, { passive: true }))

    const intervalo = setInterval(() => {
      const inativoPor = Date.now() - ultimaAtividadeRef.current
      if (inativoPor > JANELA_ATIVIDADE_MS) return  // parado há muito tempo — deixa expirar
      api.post('/auth/refresh')
        .then(r => {
          localStorage.setItem('oncoprod_token', r.data.access_token)
        })
        .catch(() => { /* falha pontual — tenta de novo na próxima checagem */ })
    }, VERIFICA_A_CADA_MS)

    return () => {
      EVENTOS_ATIVIDADE.forEach(ev => window.removeEventListener(ev, marcarAtividade))
      clearInterval(intervalo)
    }
  }, [user])

  const login = useCallback(async (username, password) => {
    const data = await apiLogin(username, password)
    localStorage.setItem('oncoprod_token', data.access_token)
    const u = {
      username: data.username,
      role: data.role,
      setor: data.setor || null,
      trocar_senha: !!data.trocar_senha,
    }
    localStorage.setItem('oncoprod_user', JSON.stringify(u))
    setUser(u)
    return u
  }, [])

  // Chamada após o usuário concluir a troca obrigatória de senha:
  // limpa a flag para que o modal não reabra.
  const marcarSenhaTrocada = useCallback(() => {
    setUser(u => {
      const atualizado = { ...u, trocar_senha: false }
      localStorage.setItem('oncoprod_user', JSON.stringify(atualizado))
      return atualizado
    })
  }, [])

  // 07/12/2026 (Fase 3B, item d): o Sair avisa o servidor ANTES de apagar o
  // token daqui — o servidor derruba os tokens deste usuário em todos os
  // aparelhos. Sem resposta (rede, token já vencido), sai do mesmo jeito: a
  // limpeza local fica no finally. semRedirect401: um 401 aqui não recarrega
  // a página no meio da saída (client.js).
  const logout = useCallback(async () => {
    try {
      if (localStorage.getItem('oncoprod_token')) {
        await api.post('/auth/logout', null, { timeout: 5000, semRedirect401: true })
      }
    } catch { /* sai do mesmo jeito */ } finally {
      localStorage.removeItem('oncoprod_token')
      localStorage.removeItem('oncoprod_user')
      localStorage.removeItem('oncoprod_consultor')
      limparTodosEstadosPersistidos()
      setUser(null)
    }
  }, [])

  return (
    <AuthContext.Provider value={{ user, login, logout, marcarSenhaTrocada }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth deve estar dentro de AuthProvider')
  return ctx
}
