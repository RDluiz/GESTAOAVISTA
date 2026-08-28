import { useState, useEffect, useRef } from 'react'

const PREFIXO = 'oncoprod_persist_'

/**
 * useState que persiste em localStorage — sobrevive à troca de abas/navegação
 * dentro da mesma sessão (o componente desmonta ao navegar entre páginas).
 *
 * A persistência é limpa no logout (ver limparTodosEstadosPersistidos,
 * chamada pelo useAuth) — um novo login sempre começa com os filtros zerados.
 *
 * Uso idêntico a useState, só que a chave precisa ser única por página:
 *   const [filtros, setFiltros] = usePersistedState('reservas_filtros', FILTROS_VAZIOS)
 *
 * Se o valor salvo estiver corrompido ou não existir, cai no valor padrão.
 * Erros de localStorage cheio/indisponível são ignorados silenciosamente —
 * persistência é um bônus, nunca deve quebrar a página.
 */
export function usePersistedState(chave, valorPadrao) {
  const chaveCompleta = PREFIXO + chave
  const [valor, setValor] = useState(() => {
    try {
      const salvo = localStorage.getItem(chaveCompleta)
      if (salvo === null) return valorPadrao
      return JSON.parse(salvo)
    } catch {
      return valorPadrao
    }
  })

  // Evita gravar de novo o valor inicial (que acabou de ser lido de lá).
  const primeiraRenderRef = useRef(true)

  useEffect(() => {
    if (primeiraRenderRef.current) {
      primeiraRenderRef.current = false
      return
    }
    try {
      localStorage.setItem(chaveCompleta, JSON.stringify(valor))
    } catch { /* localStorage indisponível/cheio — ignora */ }
  }, [chaveCompleta, valor])

  return [valor, setValor]
}

/** Limpa um valor persistido (usado pelo botão "Limpar" de cada página, se quiser voltar ao padrão). */
export function limparEstadoPersistido(chave) {
  try { localStorage.removeItem(PREFIXO + chave) } catch { /* ignora */ }
}

/** Limpa todos os filtros/estados persistidos de todas as páginas (chamada no logout). */
export function limparTodosEstadosPersistidos() {
  try {
    const chaves = Object.keys(localStorage).filter(k => k.startsWith(PREFIXO))
    chaves.forEach(k => localStorage.removeItem(k))
  } catch { /* ignora */ }
}
