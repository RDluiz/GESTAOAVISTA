import { useQuery } from '@tanstack/react-query'
import api from '../api/client'

/**
 * Hook que cacheia chamadas à API com React Query.
 *
 * Uso:
 *   const { data, isLoading, error } = useApiQuery('vendas-dashboard', '/vendas/dashboard', { ano_base: 2026 })
 *   const { data, isLoading, error } = useApiQuery('contratos', '/contratos/', { page: 1 })
 */
export function useApiQuery(queryKey, endpoint, params = {}, options = {}) {
  const key = Array.isArray(queryKey) ? queryKey : [queryKey, params]

  return useQuery({
    queryKey: key,
    queryFn: async () => {
      const { data } = await api.get(endpoint, { params })
      return data
    },
    ...options,
  })
}

/**
 * Hook para dados do dashboard — prefixo de cache 'dashboard' invalida
 * automaticamente após importações.
 */
export function useDashboard(params = {}) {
  return useApiQuery(['dashboard', params], '/vendas/dashboard', params, {
    placeholderData: (prev) => prev, // mantém dados antigos enquanto carrega novos
  })
}
