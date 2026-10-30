// ErrorBoundary global (pilar 8) — pega erros de renderização da árvore,
// registra o ticket automaticamente e mostra uma tela de recuperação.
import { Component } from 'react'
import { montarTicket, enviarTicket } from '../utils/errorReporter'

export default class ErrorBoundary extends Component {
  state = { erro: null }

  static getDerivedStateFromError(erro) {
    return { erro }
  }

  componentDidCatch(erro, info) {
    // B3 (30/10/2026): passava o objeto cru e o ticket chegava sem rota,
    // versão, usuário e ações — montarTicket() é quem preenche isso.
    enviarTicket(montarTicket({
      mensagem: erro?.message || String(erro),
      stack: `${erro?.stack || ''}\n--- componente ---\n${info?.componentStack || ''}`,
      origem: 'boundary',
    }))
  }

  render() {
    if (this.state.erro) {
      return (
        <div className="min-h-screen flex items-center justify-center bg-gray-100 p-8">
          <div className="bg-white rounded-2xl shadow-xl p-10 max-w-md w-full text-center">
            <div className="text-5xl mb-4">⚠️</div>
            <h2 className="text-xl font-bold text-gray-800 mb-2">Algo deu errado</h2>
            <p className="text-sm text-gray-500 mb-6">
              O erro foi registrado automaticamente (rota, versão e ações são
              enviados ao log de erros). Recarregue para continuar.
            </p>
            <button
              onClick={() => window.location.reload()}
              className="w-full bg-brand-600 hover:bg-brand-700 text-white font-semibold py-2.5 rounded-lg transition"
            >
              Recarregar página
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
