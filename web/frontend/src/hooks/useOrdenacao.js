import { useMemo, useCallback } from 'react'
import { usePersistedState } from './usePersistedState'
import { ordenarLinhas, proximaOrdem } from '../utils/ordenacao'

/**
 * Ordenação por clique no cabeçalho para tabelas feitas à mão (23/11/2026).
 *
 *   const TIPOS = { valor: 'num', vencimento: 'data', cliente: 'texto' }   // constante do módulo
 *   const { ordenadas, ordem, alternar } = useOrdenacao(rows, TIPOS, 'titulos_inad_ordem')
 *
 * Use `ordenadas` em TUDO que vem da tabela — render, "Selecionar todos",
 * Copiar, e-mail, notificação — para o que sai da tela seguir a ordem da tela.
 * A ordem escolhida fica salva (troca de aba/F5) e é limpa no logout.
 * `tipos` precisa ser estável (constante ou useMemo), senão reordena a cada render.
 */
export function useOrdenacao(rows, tipos, chavePersist) {
  const [ordem, setOrdem] = usePersistedState(chavePersist, { col: null, dir: 'asc' })
  const tipo = ordem?.col ? (tipos?.[ordem.col] || 'texto') : null
  const ordenadas = useMemo(
    () => (ordem?.col ? ordenarLinhas(rows, ordem.col, ordem.dir, tipo) : rows),
    [rows, ordem, tipo],
  )
  const alternar = useCallback(
    col => setOrdem(o => proximaOrdem(o, col, tipos?.[col] || 'texto')),
    [setOrdem, tipos],
  )
  return { ordenadas, ordem: ordem || { col: null, dir: 'asc' }, alternar }
}
