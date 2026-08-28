import React from 'react'
import ReactDOM from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import { habilitarCapturaGlobal, drenarFila } from './utils/errorReporter'
import './index.css'

// Captura global de erros não tratados + tenta reenviar tickets pendentes
habilitarCapturaGlobal()
drenarFila()

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5 * 60 * 1000,     // 5 min: dados ficam frescos por 5 min
      gcTime: 10 * 60 * 1000,        // 10 min: mantém em cache mesmo após sair da tela
      retry: 1,
      refetchOnWindowFocus: false,   // não refaz requisição ao voltar pra aba
    },
  },
})

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </React.StrictMode>
)
