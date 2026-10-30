import { useState, useEffect, useRef, useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import api from '../api/client'

/**
 * Hook que busca a data da última importação e invalida o cache
 * do React Query quando detecta uma nova importação.
 *
 * @param {string} metaKey - chave em /api/meta/importacoes (ex: 'vendas')
 * @returns {{ data: string|null, refresh: () => void }}
 *
 * `refresh` relê a data na hora (ex.: logo após uma importação). Antes o hook
 * só devolvia `data` e a ContratosPage chamava `refreshImportDate()` →
 * "refreshImportDate is not a function" após importar (B2, 30/10/2026).
 */
export function useImportDate(metaKey) {
  const [data, setData] = useState(null)
  const prevRef = useRef(null)
  const queryClient = useQueryClient()

  const refresh = useCallback(() => {
    if (!metaKey) return
    api.get('/meta/importacoes')
      .then(({ data: d }) => {
        const nova = d[metaKey] ?? null
        setData(nova)

        // Se detectou nova importação (data mudou), invalida todo cache
        if (prevRef.current && prevRef.current !== nova) {
          queryClient.invalidateQueries()
        }
        prevRef.current = nova
      })
      .catch(() => {})
  }, [metaKey, queryClient])

  useEffect(() => { refresh() }, [refresh])

  return { data, refresh }
}
