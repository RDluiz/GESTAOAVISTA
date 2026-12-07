import { useEffect, useState, useCallback, useRef, useMemo } from 'react'
import api from '../api/client'
import { useAuth } from '../hooks/useAuth'
import { useConsultor } from '../hooks/useConsultor'
import { usePersistedState } from '../hooks/usePersistedState'
import DataTable from '../components/DataTable'
import ImportarArquivo from '../components/ImportarArquivo'
import ChipsBar from '../components/ChipsBar'
import { Database, Trash2, RefreshCw, AlertCircle, CheckCircle2, Info, Monitor, X, DollarSign, Clock, Hash, AlertTriangle } from 'lucide-react'


// 07/12/2026 (Fase 3B, item e): caminho relativo, como as outras telas. O
// endereço fixo (localhost, porta 8000) só funcionava no próprio servidor:
// pelo túnel, "localhost" é o computador do consultor.
const API_BASE = '/api'

const COL_ALERTA = 'ALERTA INADIMPLÊNCIA'

const COLS_PRIORITY = [
  'CHAVE_VBA', 'CONTRATO', 'PROCESSO', 'ORGAO', 'UF', 'UF_CLIENTE', 'ESTADO',
  'PRODUTO', 'PRINCIPIO_ATIVO', 'DESCRICAO', 'LABORATORIO',
  'RESERVA ATUAL', 'RESERVA_ATUAL', 'QUANTIDADE', 'VALOR', 'DATA_REF_OUTLOOK',
]

// Campos que podem trazer o nome do cliente na linha de reserva, em ordem
// de preferência — a planilha de reservas varia a coluna conforme a origem.
const CAMPOS_CLIENTE_RESERVA = [
  'CLIENTE CONTRATO', 'CLIENTE FATURAMENTO', 'ORGAO', 'ORGÃO', 'CLIENTE',
]

// Mesma normalização do backend (app/utils/normalize.py): sem acento, sem
// caixa, sem espaços nas pontas — para cruzar o nome do cliente da reserva
// com o nome do cliente na planilha de inadimplência (fontes diferentes).
function normCliente(s) {
  return String(s ?? '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim()
}

function clienteDaLinha(row) {
  for (const campo of CAMPOS_CLIENTE_RESERVA) {
    if (row[campo]) return row[campo]
  }
  return ''
}

function normalizarRows(rows) {
  return rows.map(row => {
    const novo = {}
    for (const [k, v] of Object.entries(row)) {
      novo[k.toUpperCase()] = v
    }
    return novo
  })
}

function Badge({ ok, children }) {
  return (
    <span className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full font-medium ${ok ? 'bg-emerald-100 text-emerald-700' : 'bg-gray-100 text-gray-500'}`}>
      {children}
    </span>
  )
}

export default function ReservasPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'

  const [rows, setRows]       = useState([])
  const [cols, setCols]       = useState([])
  const [total, setTotal]     = useState(0)
  const [meta, setMeta]       = useState(null)
  const [loading, setLoading] = useState(false)
  const [aviso, setAviso]     = useState(null)
  const [erro, setErro]       = useState(null)
  const [substituir, setSubstituir] = useState(false)
  const [outlookDisponivel, setOutlookDisponivel] = useState(null)  // null=checking, true/false
  const [dataLimite, setDataLimite] = useState(() => {
    const hoje = new Date()
    return `${String(hoje.getDate()).padStart(2,'0')}/${String(hoje.getMonth()+1).padStart(2,'0')}/${hoje.getFullYear()}`
  })
  const [substituirOutlook, setSubstituirOutlook] = useState(false)
  const [importandoOutlook, setImportandoOutlook] = useState(false)
  const [progressoOutlook, setProgressoOutlook] = useState([])  // [{tipo, texto}]
  const [resultadoOutlook, setResultadoOutlook] = useState(null) // 'ok'|'erro'
  const [totais, setTotais]   = useState(null)
  const abortOutlookRef = useRef(null)

  // Clientes com título em PERDA ou RECUPERAÇÃO (>90 dias de atraso) —
  // mapa por nome normalizado, usado para sinalizar as reservas na tabela.
  const [riscoMap, setRiscoMap] = useState(new Map())

  useEffect(() => {
    api.get('/titulos/inadimplencia/clientes-risco')
      .then(r => {
        const m = new Map()
        for (const c of (r.data?.clientes ?? [])) {
          m.set(normCliente(c.cliente), c)
        }
        setRiscoMap(m)
      })
      .catch(() => {})
  }, [])

  // Aborta SSE Outlook ao desmontar
  useEffect(() => {
    return () => { abortOutlookRef.current?.abort() }
  }, [])

  // Filtros — persistidos: sobrevivem à troca de aba e a um novo login,
  // igual à Auditoria (a última busca feita continua na tela).
  const [uf, setUf]         = usePersistedState('reservas_uf', '')
  const [atual, setAtual]   = usePersistedState('reservas_atual', '')
  const [termo, setTermo]   = usePersistedState('reservas_termo', '')

  // Chips consultores/UFs
  const [chips, setChips]               = useState({ consultores: [], ufs: [] })
  const [chipConsultor, setChipConsultor] = usePersistedState('reservas_chip_consultor', '')
  const [chipUF, setChipUF]               = usePersistedState('reservas_chip_uf', '')

  useEffect(() => {
    if (!isAdmin) return
    api.get('/reservas/outlook_disponivel')
      .then(r => setOutlookDisponivel(r.data.disponivel))
      .catch(() => setOutlookDisponivel(false))
  }, [isAdmin])

  // Chips de consultores/UFs — com autocorreção.
  //
  // Antes era UMA chamada no mount com `.catch(() => {})`. Se o backend
  // respondesse 200 com `consultores: []` (lista de consultores ainda não
  // lida: banco ocupado numa importação, cache recém-invalidado por outro
  // processo, API subindo) ou se a chamada falhasse de vez, a faixa de
  // consultores sumia e NADA a trazia de volta — só o F5. O retry do axios
  // não ajuda aqui: ele só cobre erro de rede/5xx, não um 200 incompleto.
  //
  // Agora: resposta sem consultores (ou com `consultores_ok === false`) é
  // tratada como incompleta e tentada de novo com espera crescente; e a
  // busca também se repete quando o mapa de consultores do contexto termina
  // de carregar e quando a aba volta a ficar visível com a faixa vazia.
  const { MAPA, mapaCarregado } = useConsultor()
  const qtdConsultoresMapa = Object.keys(MAPA || {}).length
  const chipsReqRef = useRef(0)
  const chipsTimerRef = useRef(null)

  const carregarChips = useCallback(() => {
    const req = ++chipsReqRef.current
    clearTimeout(chipsTimerRef.current)
    let tentativa = 0

    const tentar = () => {
      api.get('/reservas/chips')
        .then(r => {
          if (req !== chipsReqRef.current) return  // chamada mais nova já assumiu
          const d = r.data || {}
          const consultores = Array.isArray(d.consultores) ? d.consultores : []
          const ufs = Array.isArray(d.ufs) ? d.ufs : []
          setChips(prev => {
            // Nunca troca uma faixa boa por uma incompleta (há UFs mas não
            // vieram consultores). Base vazia de verdade (sem UFs) limpa tudo.
            if (!consultores.length && ufs.length && prev.consultores.length) {
              return { ...prev, ufs }
            }
            return { consultores, ufs }
          })
          const incompleta = d.consultores_ok === false || (!consultores.length && ufs.length > 0)
          if (incompleta) agendar()
        })
        .catch(() => { if (req === chipsReqRef.current) agendar() })
    }
    const agendar = () => {
      tentativa += 1
      if (tentativa > 5) return
      chipsTimerRef.current = setTimeout(tentar, Math.min(tentativa * 2000, 8000))
    }
    tentar()
  }, [])

  // Mount + quando o mapa de consultores do contexto fica pronto/muda.
  useEffect(() => {
    carregarChips()
  }, [carregarChips, mapaCarregado, qtdConsultoresMapa])

  // Aba volta a ficar visível com a faixa de consultores vazia → busca de novo.
  const chipsRef = useRef(chips)
  chipsRef.current = chips
  useEffect(() => {
    const onVis = () => {
      if (document.visibilityState === 'visible' && !chipsRef.current.consultores.length) {
        carregarChips()
      }
    }
    document.addEventListener('visibilitychange', onVis)
    return () => {
      document.removeEventListener('visibilitychange', onVis)
      clearTimeout(chipsTimerRef.current)
      chipsReqRef.current += 1  // invalida respostas pendentes após desmontar
    }
  }, [carregarChips])

  const carregarMeta = useCallback(() => {
    api.get('/reservas/meta')
      .then(r => setMeta(r.data))
      .catch(() => {})
  }, [])

  // Cruza cada linha com o mapa de clientes em risco (nome normalizado).
  function riscoDaLinha(row) {
    const nome = clienteDaLinha(row)
    if (!nome) return null
    return riscoMap.get(normCliente(nome)) || null
  }

  function getRowClassReserva(row) {
    return riscoDaLinha(row) ? 'bg-red-50 hover:bg-red-100/70' : ''
  }

  // Injeta a coluna de alerta só quando há dados de risco carregados —
  // evita "piscar" a coluna vazia antes do /clientes-risco responder.
  const rowsExibidas = useMemo(() => {
    if (riscoMap.size === 0) return rows
    return rows.map(row => {
      const r = riscoDaLinha(row)
      return {
        ...row,
        [COL_ALERTA]: r
          ? `⚠ ${r.zona === 'perda' ? 'Título em perda' : 'Título em recuperação'} — ${r.dias_atraso}d atraso`
          : '',
      }
    })
  }, [rows, riscoMap]) // eslint-disable-line react-hooks/exhaustive-deps

  const colsExibidas = useMemo(() => {
    if (riscoMap.size === 0 || cols.length === 0) return cols
    return cols.includes(COL_ALERTA) ? cols : [COL_ALERTA, ...cols]
  }, [cols, riscoMap])

  const qtdReservasRisco = useMemo(
    () => rowsExibidas.filter(r => r[COL_ALERTA]).length,
    [rowsExibidas],
  )

  // Função base de fetch — usada por todos os caminhos
  function fetchReservas(params) {
    setLoading(true); setErro(null); setAviso(null)
    api.get('/reservas/', { params })
      .then(r => {
        const data = r.data
        setTotal(data.total ?? 0)
        if (data.aviso) setAviso(data.aviso)
        // 10/11/2026: a lista é limitada no servidor; antes o corte era mudo.
        else if (data.truncado) setAviso(
          `Mostrando as primeiras ${Number(data.limite).toLocaleString('pt-BR')} de `
          + `${Number(data.total).toLocaleString('pt-BR')} reservas — filtre por UF, consultor ou `
          + 'reserva atual para ver o resto. Os totais no rodapé são do conjunto inteiro.')
        const normalized = normalizarRows(data.reservas ?? [])
        setRows(normalized)
        if (normalized.length > 0) {
          const allCols = Object.keys(normalized[0])
          const priorizadas = COLS_PRIORITY.filter(c => allCols.includes(c))
          const restantes   = allCols.filter(c => !COLS_PRIORITY.includes(c))
          setCols([...priorizadas, ...restantes])
        } else { setCols([]) }
      })
      .catch(e => { setErro(e.response?.data?.detail ?? 'Erro ao carregar reservas.'); setRows([]); setCols([]) })
      .finally(() => setLoading(false))
    // Busca totais em paralelo
    api.get('/reservas/totais', { params })
      .then(r => setTotais(r.data))
      .catch(() => {})
  }

  // Carrega usando os filtros de texto do form (respeitando chips ativos)
  const carregar = useCallback(() => {
    const params = {}
    if (uf)           params.uf    = uf
    else if (chipUF)  params.uf    = chipUF
    if (atual)        params.atual = atual === 'sim'
    if (termo)        params.termo = termo
    if (chipConsultor) params.consultor = chipConsultor
    fetchReservas(params)
  }, [uf, atual, termo, chipConsultor, chipUF]) // eslint-disable-line react-hooks/exhaustive-deps

  // Chip handlers — passam parâmetros diretamente sem depender de state async
  function clicarConsultor(nome) {
    if (chipConsultor === nome) {
      setChipConsultor(''); setChipUF('')
      fetchReservas(buildParams({}))
    } else {
      setChipConsultor(nome); setChipUF('')
      fetchReservas(buildParams({ consultor: nome }))
    }
  }
  function clicarUF(novaUF) {
    if (chipUF === novaUF) {
      setChipUF(''); setChipConsultor('')
      fetchReservas(buildParams({}))
    } else {
      setChipUF(novaUF); setChipConsultor('')
      fetchReservas(buildParams({ uf: novaUF }))
    }
  }
  function buildParams(override) {
    const p = { ...override }
    if (atual && !('atual' in p)) p.atual = atual === 'sim'
    if (termo && !p.termo) p.termo = termo
    return p
  }

  useEffect(() => {
    carregarMeta()
    carregar()
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function handleBuscar(e) {
    e.preventDefault()
    // Não zera chipConsultor/chipUF aqui: buscar por outro campo (produto,
    // órgão, etc.) deve combinar com o consultor/UF já selecionado no chip,
    // não descartá-lo. `carregar()` já inclui chipConsultor nos params.
    carregar()
  }

  function limpar() {
    setUf(''); setAtual(''); setTermo('')
    setChipConsultor(''); setChipUF('')
    fetchReservas({})
  }

  function handleImportSuccess() {
    carregarMeta()
    carregar()
    carregarChips()
  }

  function handleApagar() {
    if (!window.confirm('Apagar TODOS os dados de reservas? Esta ação não pode ser desfeita.')) return
    api.delete('/reservas/')
      .then(() => {
        setRows([])
        setCols([])
        setTotal(0)
        setMeta(null)
        setTotais(null)
        setAviso('Banco de reservas apagado.')
      })
      .catch(e => setErro(e.response?.data?.detail ?? 'Erro ao apagar reservas.'))
  }

  function iniciarImportacaoOutlook() {
    if (importandoOutlook) return
    // Cancela importação anterior
    abortOutlookRef.current?.abort()
    setImportandoOutlook(true)
    setProgressoOutlook([])
    setResultadoOutlook(null)

    const params = new URLSearchParams({
      data_limite: dataLimite,
      substituir: substituirOutlook ? 'true' : 'false',
    })
    const url = `${API_BASE}/reservas/importar_outlook?${params.toString()}`

    // Precisa do token JWT no header — EventSource nativo não suporta headers,
    // então usamos fetch com ReadableStream para consumir o SSE manualmente.
    const token = localStorage.getItem('oncoprod_token') || sessionStorage.getItem('oncoprod_token')
    const controller = new AbortController()
    abortOutlookRef.current = controller

    fetch(url, {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      signal: controller.signal,
    }).then(async res => {
      if (!res.ok) {
        const err = await res.text()
        setProgressoOutlook(prev => [...prev, { tipo: 'erro', texto: `Erro HTTP ${res.status}: ${err}` }])
        setResultadoOutlook('erro')
        setImportandoOutlook(false)
        return
      }
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() // guarda linha incompleta

        for (const line of lines) {
          if (!line.startsWith('data:')) continue
          try {
            const msg = JSON.parse(line.slice(5).trim())
            setProgressoOutlook(prev => [...prev, { tipo: msg.tipo, texto: msg.texto }])
            if (msg.tipo === 'ok') {
              setResultadoOutlook('ok')
              setImportandoOutlook(false)
              carregarMeta()
              carregar()
            } else if (msg.tipo === 'erro') {
              setResultadoOutlook('erro')
              setImportandoOutlook(false)
            } else if (msg.tipo === 'fim') {
              setImportandoOutlook(false)
            }
          } catch (_) { /* linha mal formada — ignora */ }
        }
      }
      setImportandoOutlook(false)
    }).catch(err => {
      if (err.name === 'AbortError') return
      setProgressoOutlook(prev => [...prev, { tipo: 'erro', texto: String(err) }])
      setResultadoOutlook('erro')
      setImportandoOutlook(false)
    })
  }

  return (
    <div className="p-8 space-y-6">
      {/* Cabeçalho */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Database size={22} className="text-brand-600" />
            Reservas
          </h1>
          <p className="text-gray-500 mt-1 text-sm">Painel de reservas importadas</p>
        </div>

        {/* Ações admin */}
        {isAdmin && (
          <div className="flex flex-wrap items-center gap-3">
            {/* Toggle substituir/mesclar */}
            <label className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={substituir}
                onChange={e => setSubstituir(e.target.checked)}
                className="accent-brand-600"
              />
              Substituir ao importar
            </label>

            <ImportarArquivo
              endpoint={`/reservas/importar${substituir ? '?substituir=true' : ''}`}
              accept=".xlsx,.xls,.csv"
              label="Importar Reservas"
              metaKey="reservas"
              onSuccess={handleImportSuccess}
            />

            <button
              onClick={handleApagar}
              className="flex items-center gap-2 px-3 py-2 rounded-lg text-sm border border-red-200 text-red-600 hover:bg-red-50 transition"
            >
              <Trash2 size={14} />
              Apagar Banco
            </button>
          </div>
        )}
      </div>

      {/* Importação Outlook (G18) */}
      {isAdmin && outlookDisponivel === true && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-4">
          <div className="flex items-center gap-2">
            <Monitor size={18} className="text-brand-600 flex-shrink-0" />
            <h2 className="font-semibold text-gray-700">Importar do Outlook (nativo)</h2>
            <span className="px-2 py-0.5 bg-emerald-100 text-emerald-700 rounded-full text-[10px] font-medium">Outlook detectado</span>
          </div>
          <p className="text-xs text-gray-500">
            Lê diretamente a pasta de reservas do Outlook instalado nesta máquina — idêntico ao botão "Reservas" da versão desktop.
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Importar a partir de</label>
              <input type="text" value={dataLimite} onChange={e => setDataLimite(e.target.value)}
                placeholder="DD/MM/AAAA"
                className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-36 focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
            <label className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer select-none mb-0.5">
              <input type="checkbox" checked={substituirOutlook} onChange={e => setSubstituirOutlook(e.target.checked)} className="accent-brand-600" />
              Substituir existentes
            </label>
            <button onClick={iniciarImportacaoOutlook} disabled={importandoOutlook}
              className="flex items-center gap-2 px-5 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
              <RefreshCw size={15} className={importandoOutlook ? 'animate-spin' : ''} />
              {importandoOutlook ? 'Importando…' : 'Importar do Outlook'}
            </button>
          </div>
          {progressoOutlook.length > 0 && (
            <div className={`rounded-lg border p-3 max-h-44 overflow-y-auto text-xs font-mono space-y-0.5 ${
              resultadoOutlook === 'ok'   ? 'bg-emerald-50 border-emerald-200' :
              resultadoOutlook === 'erro' ? 'bg-red-50 border-red-200' : 'bg-gray-50 border-gray-200'
            }`}>
              {progressoOutlook.map((m, i) => (
                <div key={i} className={m.tipo==='erro' ? 'text-red-700' : m.tipo==='ok' ? 'text-emerald-700 font-semibold' : 'text-gray-600'}>
                  {m.tipo==='ok' ? '✓ ' : m.tipo==='erro' ? '✗ ' : '› '}{m.texto}
                </div>
              ))}
              {importandoOutlook && <div className="text-gray-400 flex items-center gap-1"><RefreshCw size={10} className="animate-spin" /> aguardando Outlook…</div>}
            </div>
          )}
        </div>
      )}

      {isAdmin && outlookDisponivel === false && (
        <div className="flex items-start gap-3 bg-amber-50 border border-amber-200 rounded-xl p-3 text-sm text-amber-700">
          <Info size={16} className="flex-shrink-0 mt-0.5" />
          <p>Outlook não detectado nesta máquina. Use a importação por arquivo acima.</p>
        </div>
      )}

      {/* Chips Consultores/UFs */}
      <ChipsBar
        consultores={chips.consultores}
        ufs={chips.ufs}
        chipConsultor={chipConsultor}
        chipUF={chipUF}
        onClickConsultor={clicarConsultor}
        onClickUF={clicarUF}
        loading={loading && !rows.length && !chips.consultores.length}
      />

      {/* Meta cards */}
      {meta && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          <div className="bg-white rounded-xl shadow-sm p-4">
            <p className="text-xs text-gray-500 uppercase tracking-wide">Total de registros</p>
            <p className="text-2xl font-bold text-gray-800 mt-1">{meta.total?.toLocaleString('pt-BR') ?? '—'}</p>
          </div>
          <div className="bg-white rounded-xl shadow-sm p-4">
            <p className="text-xs text-gray-500 uppercase tracking-wide">UFs</p>
            <p className="text-2xl font-bold text-gray-800 mt-1">{meta.ufs?.length ?? '—'}</p>
          </div>
          <div className="bg-white rounded-xl shadow-sm p-4">
            <p className="text-xs text-gray-500 uppercase tracking-wide">Data Referência</p>
            <p className="text-lg font-bold text-gray-800 mt-1">{meta.data_mais_recente ?? '—'}</p>
          </div>
          <div className="bg-white rounded-xl shadow-sm p-4 flex items-center gap-3">
            {meta.tem_dados
              ? <CheckCircle2 size={28} className="text-emerald-500 flex-shrink-0" />
              : <AlertCircle  size={28} className="text-amber-400  flex-shrink-0" />
            }
            <div>
              <p className="text-xs text-gray-500">Status</p>
              <p className="text-sm font-semibold text-gray-700">{meta.tem_dados ? 'Com dados' : 'Vazio'}</p>
            </div>
          </div>
        </div>
      )}

      {/* Alertas */}
      {aviso && (
        <div className="flex items-center gap-3 bg-amber-50 border border-amber-200 text-amber-800 rounded-xl px-4 py-3 text-sm">
          <Info size={16} className="flex-shrink-0" />
          {aviso}
        </div>
      )}
      {erro && (
        <div className="flex items-center gap-3 bg-red-50 border border-red-200 text-red-700 rounded-xl px-4 py-3 text-sm">
          <AlertCircle size={16} className="flex-shrink-0" />
          {erro}
        </div>
      )}
      {qtdReservasRisco > 0 && (
        <div className="flex items-center gap-3 bg-red-50 border border-red-200 text-red-700 rounded-xl px-4 py-3 text-sm">
          <AlertTriangle size={16} className="flex-shrink-0" />
          <span>
            <strong>{qtdReservasRisco}</strong> reserva{qtdReservasRisco !== 1 ? 's' : ''} nesta lista
            {' '}{qtdReservasRisco !== 1 ? 'são' : 'é'} de cliente{qtdReservasRisco !== 1 ? 's' : ''} com título em
            {' '}<strong>perda</strong> ou <strong>recuperação</strong> (atraso superior a 90 dias) — linhas destacadas em vermelho.
          </span>
        </div>
      )}

      {/* Filtros */}
      <form onSubmit={handleBuscar} className="bg-white rounded-xl shadow-sm p-5">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {/* UF */}
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">UF</label>
            {meta?.ufs?.length > 0 ? (
              <select
                value={uf}
                onChange={e => setUf(e.target.value)}
                className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-400"
              >
                <option value="">Todas</option>
                {meta.ufs.map(u => <option key={u} value={u}>{u}</option>)}
              </select>
            ) : (
              <input
                value={uf}
                onChange={e => setUf(e.target.value)}
                placeholder="Ex: SP"
                className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-400"
              />
            )}
          </div>

          {/* Reserva Atual */}
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Reserva Atual</label>
            <select
              value={atual}
              onChange={e => setAtual(e.target.value)}
              className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-400"
            >
              <option value="">Todas</option>
              <option value="sim">Sim</option>
              <option value="nao">Não</option>
            </select>
          </div>

          {/* Busca */}
          <div className="sm:col-span-2 lg:col-span-2">
            <label className="block text-xs font-medium text-gray-600 mb-1">Busca livre</label>
            <input
              value={termo}
              onChange={e => setTermo(e.target.value)}
              placeholder="Produto, órgão, contrato…"
              className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-400"
            />
          </div>
        </div>

        <div className="flex gap-3 mt-4">
          <button
            type="submit"
            className="px-4 py-2 bg-brand-600 text-white rounded-lg text-sm hover:bg-brand-700 transition font-medium"
          >
            Buscar
          </button>
          <button
            type="button"
            onClick={limpar}
            className="px-4 py-2 border border-gray-200 rounded-lg text-sm text-gray-600 hover:bg-gray-50 transition"
          >
            Limpar
          </button>
          <button
            type="button"
            onClick={() => { carregarMeta(); carregar() }}
            disabled={loading}
            className="flex items-center gap-2 px-4 py-2 border border-gray-200 rounded-lg text-sm text-gray-600 hover:bg-gray-50 transition"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
            Atualizar
          </button>
          {total > 0 && (
            <span className="ml-auto self-center text-sm text-gray-500">
              {total.toLocaleString('pt-BR')} registro{total !== 1 ? 's' : ''}
            </span>
          )}
        </div>
      </form>

      {/* Tabela */}
      <div className="bg-white rounded-xl shadow-sm overflow-hidden">
        {loading ? (
          <div className="py-16 text-center text-gray-400 text-sm">Carregando…</div>
        ) : cols.length === 0 ? (
          <div className="py-16 text-center text-gray-400 text-sm space-y-2">
            <Database size={32} className="mx-auto text-gray-300" />
            <p>Nenhum dado encontrado.</p>
            {isAdmin && <p className="text-xs">Use o botão <strong>Importar Reservas</strong> para carregar uma planilha.</p>}
          </div>
        ) : (
          <DataTable columns={colsExibidas} rows={rowsExibidas} pageSize={50} getRowClass={getRowClassReserva} />
        )}
      </div>

      {/* Totalizador fixo no final */}
      {totais && totais.total > 0 && (
        <div className="sticky bottom-0 bg-white border border-gray-200 rounded-xl shadow-lg px-6 py-4 flex items-center justify-around gap-6 flex-wrap z-40">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-brand-100">
              <Hash size={18} className="text-brand-700" />
            </div>
            <div>
              <p className="text-[10px] text-gray-500 uppercase tracking-wide font-medium">Registros</p>
              <p className="text-lg font-bold text-gray-800">{totais.total.toLocaleString('pt-BR')}</p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-emerald-100">
              <DollarSign size={18} className="text-emerald-700" />
            </div>
            <div>
              <p className="text-[10px] text-gray-500 uppercase tracking-wide font-medium">Valor Total</p>
              <p className="text-lg font-bold text-gray-800">
                {totais.soma_valor.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-amber-100">
              <Clock size={18} className="text-amber-700" />
            </div>
            <div>
              <p className="text-[10px] text-gray-500 uppercase tracking-wide font-medium">Média Dias em Reserva</p>
              <p className="text-lg font-bold text-gray-800">
                {totais.media_dias > 0
                  ? `${totais.media_dias.toLocaleString('pt-BR', { maximumFractionDigits: 1 })} dias`
                  : '—'}
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
