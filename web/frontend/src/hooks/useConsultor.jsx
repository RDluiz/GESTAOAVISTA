import { createContext, useContext, useState, useEffect, useCallback } from 'react'
import { fetchMapaConsultores } from '../utils/consultores'

const STORAGE_KEY = 'oncoprod_consultor'

const ConsultorContext = createContext(null)

// ── Modal que aparece se nenhum consultor foi definido ──────────
function ConsultorModal({ onSelect, mapa, consultores }) {
  const [mostrar, setMostrar] = useState(true)

  function escolher(nome) {
    onSelect(nome)
    setMostrar(false)
  }

  if (!mostrar) return null

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/50 p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md mx-4 p-6">
        <div className="text-center mb-6">
          <div className="inline-flex items-center justify-center w-14 h-14 rounded-full bg-brand-100 mb-3">
            <span className="text-2xl">👤</span>
          </div>
          <h2 className="text-xl font-bold text-gray-900">Selecione seu Consultor</h2>
          <p className="text-sm text-gray-500 mt-1">
            Escolha o consultor para filtrar os dados automaticamente.
            Você pode alterar depois no menu lateral.
          </p>
        </div>

        <div className="space-y-2">
          <button
            onClick={() => escolher('TODOS')}
            className="w-full flex items-center justify-between px-4 py-3 rounded-xl border-2 border-dashed border-gray-200 hover:border-brand-400 hover:bg-brand-50 transition text-left"
          >
            <span className="font-medium text-gray-700">Todos os Consultores</span>
            <span className="text-xs text-gray-400">Ver todos os dados</span>
          </button>

          <div className="border-t border-gray-100 my-2" />

          {consultores.map(nome => (
            <button
              key={nome}
              onClick={() => escolher(nome)}
              className="w-full flex items-center justify-between px-4 py-3 rounded-xl border border-gray-200 hover:border-brand-400 hover:bg-brand-50 transition text-left"
            >
              <div>
                <span className="font-semibold text-gray-800">{nome}</span>
                <span className="text-xs text-gray-400 ml-2">
                  {(mapa[nome] || []).join(', ')}
                </span>
              </div>
              <span className="text-brand-600 text-sm font-medium">Filtrar</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

// ── Provider ────────────────────────────────────────────────────
export function ConsultorProvider({ children }) {
  const [consultor, setConsultorState] = useState(() => {
    try {
      const val = localStorage.getItem(STORAGE_KEY)
      return val === 'TODOS' ? null : val
    } catch { return null }
  })

  // Mapa de consultores carregado dinamicamente da API
  const [mapa, setMapa] = useState({})
  const [consultoresList, setConsultoresList] = useState([])
  const [mapaLoaded, setMapaLoaded] = useState(false)

  // Carrega o mapa de consultores da API no mount.
  //
  // Uma tentativa só não bastava: `fetchMapaConsultores` engole qualquer falha
  // e devolve {}. Nesse caso o mapa ficava "carregado" porém vazio, e a faixa
  // de consultores sumia da tela até alguém dar F5 — sem nenhum aviso de que
  // algo tinha falhado. Aqui um mapa vazio é tratado como falha e tentado de
  // novo, com espera crescente.
  useEffect(() => {
    let vivo = true
    let tentativa = 0

    async function carregar() {
      const m = await fetchMapaConsultores()
      if (!vivo) return
      if (m && Object.keys(m).length) {
        setMapa(m)
        setConsultoresList(Object.keys(m))
        setMapaLoaded(true)
        return
      }
      tentativa += 1
      if (tentativa <= 3) {
        setTimeout(() => { if (vivo) carregar() }, tentativa * 1500)
      } else {
        // Desiste, mas libera a interface: melhor a tela sem os chips do que
        // presa num esqueleto para sempre.
        console.warn('Mapa de consultores indisponível após 4 tentativas.')
        setMapaLoaded(true)
      }
    }

    carregar()
    return () => { vivo = false }
  }, [])

  // Verifica se o usuário logado tem setor fixo
  const [setorFixo, setSetorFixo] = useState(null)

  // No mount, verifica se o usuário logado tem setor definido
  useEffect(() => {
    try {
      const user = JSON.parse(localStorage.getItem('oncoprod_user'))
      if (user?.setor) {
        // Usuário tem setor fixo — aplica automaticamente
        setSetorFixo(user.setor)
        localStorage.setItem(STORAGE_KEY, user.setor)
        setConsultorState(user.setor)
      }
    } catch { /* ignora */ }
  }, [])

  // Mostra o modal APENAS se for admin/supervisor (sem setor fixo)
  // e nunca escolheu um consultor
  const [mostrarModal, setMostrarModal] = useState(false)
  useEffect(() => {
    // Se tem setor fixo, nunca mostra o modal
    if (setorFixo) return

    const salvo = (() => { try { return localStorage.getItem(STORAGE_KEY) } catch { return undefined } })()
    const nuncaEscolheu = salvo === null || salvo === undefined
    if (nuncaEscolheu && window.location.pathname !== '/login' && mapaLoaded) {
      const t = setTimeout(() => setMostrarModal(true), 300)
      return () => clearTimeout(t)
    }
  }, [setorFixo, mapaLoaded])

  const setConsultor = useCallback((nome) => {
    if (nome && nome !== 'TODOS') {
      localStorage.setItem(STORAGE_KEY, nome)
      setConsultorState(nome)
    } else {
      localStorage.setItem(STORAGE_KEY, 'TODOS')
      setConsultorState(null)
    }
    setMostrarModal(false)
    window.location.reload()
  }, [])

  const limparConsultor = useCallback(() => {
    // Se tem setor fixo, não permite limpar — volta ao setor original
    if (setorFixo) {
      localStorage.setItem(STORAGE_KEY, setorFixo)
      setConsultorState(setorFixo)
      window.location.reload()
      return
    }
    localStorage.removeItem(STORAGE_KEY)
    setConsultorState(null)
    setMostrarModal(true)
  }, [setorFixo])

  return (
    <ConsultorContext.Provider value={{
      consultor,           // string | null (null = TODOS)
      setConsultor,
      limparConsultor,
      MAPA: mapa,
      CONSULTORES: consultoresList,
      mapaCarregado: mapaLoaded,
      setorFixo,           // se o usuário tem setor fixo (consultor)
      ufsDoConsultor: consultor ? (mapa[consultor] || []) : [],
    }}>
      {children}
      {mostrarModal && mapaLoaded && (
        <ConsultorModal onSelect={setConsultor} mapa={mapa} consultores={consultoresList} />
      )}
    </ConsultorContext.Provider>
  )
}

export function useConsultor() {
  const ctx = useContext(ConsultorContext)
  if (!ctx) throw new Error('useConsultor deve estar dentro de ConsultorProvider')
  return ctx
}
