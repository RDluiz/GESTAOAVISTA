import React, { useEffect, useState, useMemo, useRef } from 'react'
import api from '../api/client'
import DataTable from '../components/DataTable'
import ChipsBar from '../components/ChipsBar'
import { calcularChips, MAPA_CONSULTORES, filtrarPorConsultor } from '../utils/consultores'
import { useConsultor } from '../hooks/useConsultor'
import { usePersistedState } from '../hooks/usePersistedState'
import { norm, matchStr, encontrarColuna } from '../utils/search'
import { useImportDate } from '../hooks/useImportDate'
import { useAuth } from '../hooks/useAuth'
import { RefreshCw, AlertTriangle, X, FileText, TrendingUp, CheckSquare, DollarSign, DownloadCloud, Loader2, CheckCircle, Inbox , Clock, Copy, Check, Eye } from 'lucide-react'
import { parseBRL, fmtBRL, fmtBRLM, toDate, isoLocal, hojeMeiaNoite } from '../utils/format'

/* ── coluna de ordenação preferencial ─────────────────────────── */
const COLS_PRIORIDADE = [
  'UF','Nº CONTRATO','CONTRATO','ORGÃO','PRODUTO','LABORATÓRIO','PRINC. ATIVO',
  'COMPRADOR','COMPONENTE','RESPONSABILIDADE',
  'SALDO CONTRATO','QTDE EMPENHO','VALOR TOTAL','EMPENHO','PEDIDO DE VENDA RESERVA',
  'CAD EMPENHO','VIGÊNCIA DO CONTRATO','RESERVA ATUAL','TEM VENDA','STATUS FINANCEIRO',
  'PEDIDO COMPRA','STATUS PEDIDO COMPRA','DIAS EM RESERVA - HISTÓRICO','OBSERVAÇÃO',
]

function ordenarColunas(cols) {
  // RESP_NIVEL é metadado da classificação REME (exato/inferido/ambíguo);
  // vive no tooltip, não vira coluna.
  cols = cols.filter(c => c !== 'RESP_NIVEL')
  const up = cols.map(c => c.toUpperCase())
  const p  = COLS_PRIORIDADE
    .filter(x => up.includes(x.toUpperCase()))
    .map(x => cols.find(c => c.toUpperCase() === x.toUpperCase()) || x)
  return [...p, ...cols.filter(c => !p.includes(c))]
}

/* ── helpers de normalização (acentos) ──────────────────────────── */
// parseBRL, fmtBRL, fmtBRLM importados de '../utils/format'
const fmtM = fmtBRLM

/* ── filtros client-side ───────────────────────────────────────── */
function aplicarFiltros(rows, f, chipConsultor, chipUF) {
  if (!rows.length) return rows
  let r = rows

  const keys = Object.keys(rows[0] ?? {})

  /* chip consultor → filtra pelas UFs do mapa */
  if (chipConsultor) {
    const colCli = ('ORGÃO' in (r[0] || {})) ? 'ORGÃO'
                 : ('ORGAO' in (r[0] || {})) ? 'ORGAO'
                 : ('ÓRGÃO' in (r[0] || {})) ? 'ÓRGÃO'
                 : ('CLIENTE' in (r[0] || {})) ? 'CLIENTE' : null
    r = filtrarPorConsultor(r, chipConsultor, 'UF', colCli)
  }
  /* chip UF individual */
  if (chipUF) {
    r = r.filter(row => String(row['UF'] ?? '').toUpperCase() === chipUF)
  }

  if (f.uf) {
    const ufTermo = f.uf.toUpperCase().trim()
    // Se o termo for o nome de um consultor, expande para as UFs dele
    const ufsDoConsultor = MAPA_CONSULTORES[ufTermo]
    if (ufsDoConsultor) {
      r = r.filter(row => ufsDoConsultor.includes(String(row['UF'] ?? '').toUpperCase()))
    } else {
      r = r.filter(row => matchStr(row['UF'], f.uf))
    }
  }
  if (f.lab)       r = r.filter(row => matchStr(row['LABORATÓRIO'] ?? row['LABORATORIO'], f.lab))
  if (f.produto)   r = r.filter(row => matchStr(row['PRODUTO'], f.produto))
  if (f.principio) r = r.filter(row => matchStr(row['PRINC. ATIVO'] ?? row['PRINCIPIO ATIVO'], f.principio))
  if (f.cliente)   r = r.filter(row => matchStr(row['ORGÃO'] ?? row['ORGAO'] ?? row['CLIENTE'] ?? row['ÓRGÃO'], f.cliente))
  if (f.doc) {
    const d = f.doc.toUpperCase()
    r = r.filter(row => matchStr(row['EMPENHO'], d) || matchStr(row['Nº CONTRATO'] ?? row['CONTRATO'], d))
  }

  /* Filtro de data (DIA/MÊS/ANO) — tenta múltiplas colunas de data */
  if (f.dia || f.mes || f.ano) {
    const colData = encontrarColuna(rows[0], [
      'CAD EMPENHO', 'DATA PEDIDO', 'DATA_PEDIDO', 'DATA LANÇAMENTO',
      'DT PEDIDO', 'DATA', 'DATA_REF_OUTLOOK',
    ])
    if (colData) {
      r = r.filter(row => {
        const v = String(row[colData] ?? '')
        if (!v) return true
        try {
          // toDate ancora a data à MEIA-NOITE LOCAL. `new Date('2026-09-01')`
          // é parseado como UTC: no Brasil vira 31/08 21h, e getDate() devolve
          // 31. O filtro por dia não casava nunca e as linhas do dia 1 caíam
          // no mês anterior (202 linhas medidas em 11/09/2026).
          const d = toDate(v)
          if (!d || isNaN(d.getTime())) return true
          if (f.ano && String(d.getFullYear()) !== f.ano) return false
          if (f.mes && String(d.getMonth() + 1).padStart(2, '0') !== f.mes.padStart(2, '0')) return false
          if (f.dia && String(d.getDate()).padStart(2, '0') !== f.dia.padStart(2, '0')) return false
        } catch { return true }
        return true
      })
    }
  }

  /* Vigência */
  if (f.vigencia) {
    const cv = encontrarColuna(rows[0], [
      'VIGÊNCIA DO CONTRATO', 'VIGENCIA', 'DATA_VENCIMENTO', 'VIGÊNCIA', 'VALIDADE', 'DATA FIM',
    ])
    if (cv) {
      // Meia-noite: comparar data pura com `new Date()` (que carrega a hora)
      // fazia o contrato que vence HOJE cair no grupo "não vigente".
      const hoje = hojeMeiaNoite()
      r = r.filter(row => {
        try {
          const v = String(row[cv] ?? '')
          const d = toDate(v)
          if (!d || isNaN(d.getTime())) return true
          return f.vigencia === 'SIM' ? d >= hoje : d < hoje
        } catch { return true }
      })
    }
  }

  if (f.reservaAtual) {
    r = r.filter(row => String(row['RESERVA ATUAL'] ?? '').toUpperCase() === 'SIM')
  }
  if (f.saldoPositivo) {
    const cs = encontrarColuna(rows[0], ['SALDO CONTRATO', 'SALDO', 'SALDO_CONTRATO', 'SALDO EMPENHO', 'VALOR SALDO'])
    if (cs) r = r.filter(row => parseBRL(row[cs]) > 0)
  }
  return r
}

const FILTROS_VAZIOS = {
  uf: '', lab: '', produto: '', principio: '', cliente: '', doc: '',
  dia: '', mes: '', ano: '', vigencia: '', reservaAtual: false, saldoPositivo: false,
}

// Filtros padrão ao abrir/limpar: "Reserva Ativa" sempre marcado.
const FILTROS_PADRAO = { ...FILTROS_VAZIOS, reservaAtual: true }

export default function RelatorioPage() {
  const { consultor: consultorSalvo, mapaCarregado } = useConsultor()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const [data, setData]             = useState(null)
  const [loading, setLoading]       = useState(false)
  const [error, setError]           = useState('')
  const [loaded, setLoaded]         = useState(false)
  // Persistidos: a última busca feita continua na tela ao trocar de aba ou
  // logar de novo, igual à Auditoria.
  const [filtros, setFiltros]       = usePersistedState('relatorio_filtros', FILTROS_PADRAO)
  const [filtrosApp, setFiltrosApp] = usePersistedState('relatorio_filtros_app', FILTROS_PADRAO)
  const [anos, setAnos]             = useState([])
  const [chipConsultor, setChipConsultor] = usePersistedState('relatorio_chip_consultor', '')
  const [chipUF, setChipUF]               = usePersistedState('relatorio_chip_uf', '')

  // Estados de importação Outlook
  const [outlookDisp, setOutlookDisp]     = useState(null) // null = checking, true/false
  const [outlookImp, setOutlookImp]       = useState(false) // importando agora?
  const [outlookProg, setOutlookProg]     = useState('')
  const [outlookMsgs, setOutlookMsgs]     = useState([])
  const [outlookRes, setOutlookRes]       = useState(null)  // 'ok' | 'erro' | null
  const [outlookDt, setOutlookDt]         = useState(() => {
    const d = new Date(); d.setDate(d.getDate() - 15)
    return isoLocal(d) // YYYY-MM-DD local (toISOString daria AMANHÃ após as 21h)
  })
  const [outlookSub, setOutlookSub]       = useState(false)
  const { data: dataImportReservas, refresh: refreshImportReservas } = useImportDate('reservas')
  const abortRef = useRef(null)

  // Aborta SSE ao desmontar o componente
  useEffect(() => {
    return () => { abortRef.current?.abort() }
  }, [])

  // Seleção de linhas + cópia de Empenho/Órgão
  const [selRows, setSelRows] = useState({})   // chave -> row
  const [copiado, setCopiado] = useState(false)

  function chaveRow(row) {
    return [row['EMPENHO'], row['Nº CONTRATO'] || row['CONTRATO'], row['PRODUTO'], row['ORGÃO'] || row['ORGAO']]
      .map(x => String(x ?? '')).join('|')
  }
  function isSel(row) { return !!selRows[chaveRow(row)] }
  function toggleRow(row) {
    setSelRows(prev => {
      const k = chaveRow(row); const n = { ...prev }
      if (n[k]) delete n[k]; else n[k] = row
      return n
    })
  }
  function toggleAll(rowsF, todosMarcados) {
    setSelRows(prev => {
      const n = { ...prev }
      if (todosMarcados) rowsF.forEach(r => { delete n[chaveRow(r)] })
      else rowsF.forEach(r => { n[chaveRow(r)] = r })
      return n
    })
  }
  const selecionadas = Object.values(selRows)

  // Copia "Empenho — Órgão" dos itens selecionados para a área de transferência
  function copiarEmpenhoOrgao() {
    if (!selecionadas.length) { alert('Marque ao menos um item na tabela.'); return }
    const txt = selecionadas.map(r => {
      const emp = r['EMPENHO'] || r['Nº CONTRATO'] || r['CONTRATO'] || '—'
      const org = r['ORGÃO'] || r['ORGAO'] || r['ÓRGÃO'] || r['CLIENTE'] || '—'
      return `${emp} — ${org}`
    }).join('\n')
    const done = () => { setCopiado(true); setTimeout(() => setCopiado(false), 2000) }
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(txt).then(done).catch(() => {
        const ta = document.createElement('textarea'); ta.value = txt
        document.body.appendChild(ta); ta.select()
        try { document.execCommand('copy') } catch {}
        document.body.removeChild(ta); done()
      })
    } else {
      const ta = document.createElement('textarea'); ta.value = txt
      document.body.appendChild(ta); ta.select()
      try { document.execCommand('copy') } catch {}
      document.body.removeChild(ta); done()
    }
  }

  // Seletor de colunas
  const [visibleCols, setVisibleCols] = useState(null)
  const [showColSel, setShowColSel] = useState(false)
  const [empenhoModal, setEmpenhoModal] = useState(null)
  const [empenhoVendas, setEmpenhoVendas] = useState(null)
  const [empenhoLoading, setEmpenhoLoading] = useState(false)

  useEffect(() => {
    if (visibleCols && visibleCols.length > 0) {
      try { localStorage.setItem('relatorio_visible_cols', JSON.stringify(visibleCols)) } catch {}
    }
  }, [visibleCols])

  // Carrega preferência salva de colunas quando os dados carregam
  useEffect(() => {
    if (!visibleCols && loaded && allCols.length > 0) {
      try {
        const saved = localStorage.getItem('relatorio_visible_cols')
        if (saved) {
          const parsed = JSON.parse(saved)
          const valid = parsed.filter(c => allCols.includes(c))
          if (valid.length > 0) setVisibleCols(valid)
        }
      } catch {}
    }
  }, [loaded])

  useEffect(() => {
    api.get('/vendas/anos').then(r => setAnos(r.data.anos ?? [])).catch(() => {})
    // 07/12/2026 (Fase 3B, item e): importar do Outlook é só do admin (o
    // servidor responde 403 aos outros); para os outros, nem consulta.
    if (isAdmin) {
      api.get('/reservas/outlook_disponivel')
        .then(r => setOutlookDisp(r.data.disponivel))
        .catch(() => setOutlookDisp(false))
    }
    carregar()
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Quando os dados carregam e há um consultor salvo no context,
  // aplica automaticamente o chip de consultor correspondente
  // Só aplica quando o mapa de consultores já foi carregado
  useEffect(() => {
    if (loaded && consultorSalvo && mapaCarregado) {
      setChipConsultor(consultorSalvo)
    }
  }, [loaded, consultorSalvo, mapaCarregado])

  function carregar() {
    setLoading(true); setError('')
    api.get('/relatorio/')
      .then(r => { setData(r.data); setLoaded(true) })
      .catch(e => setError(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }

  /** Importa reservas do Outlook via SSE */
  function importarOutlook() {
    // Cancela importação anterior
    abortRef.current?.abort()
    setOutlookImp(true)
    setOutlookMsgs([])
    setOutlookRes(null)
    setOutlookProg('Conectando ao Outlook...')

    const dataStr = outlookDt.split('-').reverse().join('/')
    const url = `/api/reservas/importar_outlook?data_limite=${encodeURIComponent(dataStr)}&substituir=${outlookSub}`
    const token = localStorage.getItem('oncoprod_token')

    const controller = new AbortController()
    abortRef.current = controller

    fetch(url, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
    }).then(async res => {
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const parts = buf.split('\n\n')
        buf = parts.pop()
        for (const part of parts) {
          if (!part.startsWith('data: ')) continue
          try {
            const evt = JSON.parse(part.slice(6))
            setOutlookMsgs(m => [...m, evt.texto])
            setOutlookProg(evt.texto)
            if (evt.tipo === 'ok') { setOutlookRes('ok'); setOutlookProg(''); refreshImportReservas() }
            if (evt.tipo === 'erro') { setOutlookRes('erro'); setOutlookProg('') }
            if (evt.tipo === 'fim') {
              setOutlookRes('ok')
              setOutlookProg('')
              carregar()
            }
          } catch {}
        }
      }
    }).catch(err => {
      if (err.name !== 'AbortError') {
        setOutlookRes('erro')
        setOutlookMsgs(m => [...m, `Erro: ${err.message}`])
        setOutlookProg('')
      }
    }).finally(() => {
      setOutlookImp(false)
    })
  }

  function cancelarImport() {
    abortRef.current?.abort()
    setOutlookImp(false)
    setOutlookProg('')
  }

  function aplicar(e) { e.preventDefault(); setFiltrosApp({ ...filtros }) }
  function limpar() {
    setFiltros(FILTROS_PADRAO); setFiltrosApp(FILTROS_PADRAO)
    setChipConsultor(''); setChipUF('')
  }
  function setF(k, v) { setFiltros(f => ({ ...f, [k]: v })) }

  function clicarConsultor(nome) {
    if (chipConsultor === nome) { setChipConsultor(''); setChipUF('') }
    else { setChipConsultor(nome); setChipUF('') }
  }
  function clicarUF(uf) {
    if (chipUF === uf) { setChipUF(''); setChipConsultor('') }
    else { setChipUF(uf); setChipConsultor('') }
  }

  async function clicarLinha(row) {
    const empenho = row['EMPENHO'] || ''
    const contrato = row['Nº CONTRATO'] || row['CONTRATO'] || ''
    if (!empenho && !contrato) return
    setEmpenhoModal(row)
    setEmpenhoLoading(true)
    setEmpenhoVendas(null)
    try {
      const termo   = empenho || contrato
      const cliente = row['ORGÃO'] || row['ORGAO'] || row['ÓRGÃO'] || row['CLIENTE'] || ''
      const uf      = row['UF'] || ''
      const r = await api.get('/vendas/busca', { params: { termo, cliente, uf } })
      setEmpenhoVendas(r.data.vendas || [])
    } catch { setEmpenhoVendas([]) }
    finally { setEmpenhoLoading(false) }
  }

  const allRows = data?.dados ?? []
  const allCols = allRows.length > 0 ? Object.keys(allRows[0]) : []
  const cols     = ordenarColunas(allCols)

  // `mapaCarregado` entra nas dependências porque `aplicarFiltros` chama
  // `filtrarPorConsultor`, que lê o mapa carregado por API. Ver o comentário
  // equivalente em ContratosPage.
  const rowsFiltrados = useMemo(
    () => aplicarFiltros(allRows, filtrosApp, chipConsultor, chipUF),
    [allRows, filtrosApp, chipConsultor, chipUF, mapaCarregado]
  )

  /* ── chips computados do relatório (baseados nos dados filtrados) ── */
  const chips = useMemo(
    () => calcularChips(rowsFiltrados, 'UF', 'VALOR TOTAL',
      rowsFiltrados[0] ? (('ORGÃO' in rowsFiltrados[0]) ? 'ORGÃO'
        : ('ORGAO' in rowsFiltrados[0]) ? 'ORGAO'
        : ('ÓRGÃO' in rowsFiltrados[0]) ? 'ÓRGÃO'
        : ('CLIENTE' in rowsFiltrados[0]) ? 'CLIENTE' : null) : null),
    // Sem `mapaCarregado`, os chips de consultor somem quando o relatório
    // chega antes do mapa — e nunca mais recalculam.
    [rowsFiltrados, mapaCarregado]
  )

  /* ── stats do header ─────────────────────────────────────────── */
  const stats = useMemo(() => {
    if (!rowsFiltrados.length) return null
    const total     = rowsFiltrados.length
    const reservas  = rowsFiltrados.filter(r => String(r['RESERVA ATUAL'] ?? '').toUpperCase() === 'SIM').length
    const vlTotal   = rowsFiltrados.reduce((acc, r) => acc + parseBRL(r['VALOR TOTAL']), 0)
    const saldoTotal= rowsFiltrados.reduce((acc, r) => acc + parseBRL(r['SALDO CONTRATO']), 0)
    // média de dias em reserva (quando a coluna existir)
    let mediaDias = 0
    const colDias = encontrarColuna(rowsFiltrados[0], [
      'DIAS EM RESERVA - HISTÓRICO', 'DIAS EM RESERVA', 'DIAS RESERVA', 'DIAS_EM_RESERVA', 'DIAS',
    ])
    if (colDias) {
      const vals = rowsFiltrados.map(r => parseBRL(r[colDias])).filter(n => !isNaN(n) && n > 0)
      if (vals.length) mediaDias = vals.reduce((a, b) => a + b, 0) / vals.length
    }
    return { total, reservas, vlTotal, saldoTotal, mediaDias }
  }, [rowsFiltrados])

  const numAtivos = Object.entries(filtrosApp).filter(([k, v]) =>
    k !== 'reservaAtual' && k !== 'saldoPositivo' && k !== 'dia'
      ? Boolean(v)
      : k === 'dia' ? Boolean(v)
      : v === true
  ).length + (chipConsultor ? 1 : 0) + (chipUF ? 1 : 0)

  return (
    <div className="p-8 space-y-5">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <FileText size={22} className="text-brand-600" />
            Reservas
          </h1>
          <p className="text-gray-500 text-sm mt-0.5">Cruzamento automático de reservas × contratos × vendas</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap justify-end">
          <button onClick={copiarEmpenhoOrgao} disabled={selecionadas.length === 0}
            className={`flex items-center gap-2 px-3 lg:px-4 py-2 text-sm font-medium rounded-lg transition disabled:opacity-50 ${
              copiado ? 'bg-emerald-600 text-white' : 'bg-brand-600 hover:bg-brand-700 text-white'
            }`}
            title={selecionadas.length === 0 ? 'Marque itens na tabela para copiar' : 'Copiar Empenho e Órgão dos selecionados'}>
            {copiado ? <Check size={15} /> : <Copy size={15} />}
            {copiado ? 'Copiado!' : `Copiar Empenho/Órgão${selecionadas.length > 0 ? ` (${selecionadas.length})` : ''}`}
          </button>
          {isAdmin && outlookDisp && (
            <button onClick={() => document.getElementById('outlook-modal').classList.remove('hidden')}
              className="flex items-center gap-2 px-3 lg:px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium rounded-lg transition">
              <DownloadCloud size={15} />
              Importar do Outlook
            </button>
          )}
          <button onClick={carregar} disabled={loading}
            className="flex items-center gap-2 px-3 lg:px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
            {loading ? 'Processando…' : 'Reprocessar'}
          </button>
          {loaded && allCols.length > 0 && (
            <button onClick={() => setShowColSel(true)}
              className="flex items-center gap-1.5 px-3 py-2 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition">
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 17V7m0 10a2 2 0 01-2 2H5a2 2 0 01-2-2V7a2 2 0 012-2h2a2 2 0 012 2m0 10a2 2 0 002 2h2a2 2 0 002-2M9 7a2 2 0 012-2h2a2 2 0 012 2m0 10V7" /></svg>
              Colunas
            </button>
          )}
        </div>
      </div>

      {/* Loading state */}
      {loading && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-10 text-center">
          <RefreshCw size={28} className="animate-spin text-brand-500 mx-auto mb-3" />
          <p className="text-gray-600 font-medium">Cruzando reservas × contratos × vendas…</p>
          <p className="text-gray-400 text-sm mt-1">Isso pode levar alguns segundos</p>
        </div>
      )}

      {/* Erro */}
      {!loading && error && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
          <div>
            <p className="font-medium">Erro ao processar relatório</p>
            <p className="mt-0.5 text-red-600">{error}</p>
          </div>
        </div>
      )}

      {/* Stats header */}
      {!loading && loaded && stats && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          {[
            { label: 'Registros',     value: stats.total.toLocaleString('pt-BR'),    icon: FileText,    color: 'bg-brand-600'   },
            { label: 'Reserva Ativa', value: stats.reservas.toLocaleString('pt-BR'), icon: CheckSquare, color: 'bg-emerald-500' },
            { label: 'Valor Total',   value: fmtBRL(stats.vlTotal),                  icon: DollarSign,  color: 'bg-violet-500'  },
            { label: 'Média Dias em Reserva',
              value: stats.mediaDias > 0 ? `${stats.mediaDias.toLocaleString('pt-BR', { maximumFractionDigits: 1 })} dias` : '—',
              icon: Clock, color: 'bg-sky-500' },
          ].map(({ label, value, icon: Icon, color }) => (
            <div key={label} className="bg-white rounded-xl shadow-sm p-4 flex items-center gap-3">
              <div className={`p-2 rounded-lg ${color}`}>
                <Icon size={16} className="text-white" />
              </div>
              <div>
                <p className="text-xs text-gray-500">{label}</p>
                <p className="text-base font-bold text-gray-800">{value}</p>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Chips consultores/UFs */}
      {!loading && loaded && (
        <ChipsBar
          consultores={chips.consultores}
          ufs={chips.ufs}
          chipConsultor={chipConsultor}
          chipUF={chipUF}
          onClickConsultor={clicarConsultor}
          onClickUF={clicarUF}
          loading={!mapaCarregado}
        />
      )}

      {/* Filtros */}
      {!loading && loaded && (
        <form onSubmit={aplicar} className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
          <div className="flex items-center gap-2 mb-3">
            <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide">Filtros</p>
            {numAtivos > 0 && (
              <span className="px-1.5 py-0.5 bg-brand-100 text-brand-700 rounded-full text-[10px] font-medium">
                {numAtivos} ativos
              </span>
            )}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-3">
            {[
              { key: 'uf',        label: 'UF',               ph: 'Ex: SP' },
              { key: 'lab',       label: 'Laboratório',      ph: 'Contém…' },
              { key: 'produto',   label: 'Produto',          ph: 'Contém…' },
              { key: 'principio', label: 'Princípio Ativo',  ph: 'Contém…' },
              { key: 'cliente',   label: 'Cliente/Órgão',    ph: 'Contém…' },
              { key: 'doc',       label: 'Empenho/Contrato', ph: 'Contém…' },
            ].map(({ key, label, ph }) => (
              <div key={key}>
                <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">{label}</label>
                <input value={filtros[key]} onChange={e => setF(key, e.target.value)} placeholder={ph}
                  className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
              </div>
            ))}
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Ano</label>
              <select value={filtros.ano} onChange={e => setF('ano', e.target.value)}
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none">
                <option value="">Todos</option>
                {anos.map(a => <option key={a} value={a}>{a}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Mês</label>
              <select value={filtros.mes} onChange={e => setF('mes', e.target.value)}
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none">
                <option value="">Todos</option>
                {['01','02','03','04','05','06','07','08','09','10','11','12'].map(m => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Dia</label>
              <input value={filtros.dia} onChange={e => setF('dia', e.target.value.replace(/\D/g, '').slice(0, 2))}
                placeholder="Ex: 15"
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
            </div>
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Vigência</label>
              <select value={filtros.vigencia} onChange={e => setF('vigencia', e.target.value)}
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none">
                <option value="">Todas</option>
                <option value="SIM">Vigentes</option>
                <option value="NÃO">Vencidos</option>
              </select>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-4 mt-3">
            <label className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer select-none">
              <input type="checkbox" checked={filtros.reservaAtual}
                onChange={e => setF('reservaAtual', e.target.checked)} className="accent-brand-600" />
              Reserva Ativa
            </label>
            <label className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer select-none">
              <input type="checkbox" checked={filtros.saldoPositivo}
                onChange={e => setF('saldoPositivo', e.target.checked)} className="accent-brand-600" />
              Saldo &gt; 0
            </label>
            <div className="flex gap-2">
              <button type="submit"
                className="px-4 py-1.5 bg-brand-600 text-white rounded-lg text-sm hover:bg-brand-700 transition font-medium">
                Aplicar
              </button>
              <button type="button" onClick={limpar}
                className="flex items-center gap-1 px-4 py-1.5 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition">
                <X size={12} /> Limpar
              </button>
            </div>
            <span className="ml-auto text-sm text-gray-500">
              {rowsFiltrados.length.toLocaleString('pt-BR')}
              {rowsFiltrados.length !== allRows.length && (
                <span className="text-gray-400"> / {allRows.length.toLocaleString('pt-BR')} total</span>
              )}{' '}registros
            </span>
          </div>
        </form>
      )}

      {/* Tabela */}
      {!loading && loaded && (
        <div className="bg-white rounded-xl shadow-sm">
          {rowsFiltrados.length === 0 ? (
            <div className="p-8 text-center text-gray-400 text-sm">
              {allRows.length === 0
                ? 'Nenhum dado encontrado — importe reservas e contratos primeiro.'
                : 'Nenhum resultado para os filtros aplicados.'}
            </div>
          ) : (<React.Fragment>
            <div className="px-4 py-2 bg-blue-50 border-b text-xs text-blue-600 flex items-center gap-1">
              <span>💡</span> Clique na linha para <strong>selecionar</strong> (para WhatsApp) · use o ícone 👁 para ver as vendas do empenho
              · <Eye size={11} className="inline text-emerald-600 -mt-0.5" fill="currentColor" /> <strong className="text-emerald-700">verde</strong> = já há venda registrada para esse empenho
            </div>
            <DataTable
              columns={cols}
              rows={rowsFiltrados}
              pageSize={50}
              exportNome="relatorio_inteligente"
              exportPdf
              visibleColumns={visibleCols}
              onRowClick={clicarLinha}
              selectable
              isSelected={isSel}
              onToggleRow={toggleRow}
              onToggleAll={toggleAll}
              eyeActive={row => String(row['TEM VENDA'] ?? '').trim().toUpperCase() === 'SIM'}
              colTipos={{
                'QTDE CONTRATO': 'qty', 'SALDO CONTRATO': 'qty',
                'FATURADO CONTRATO': 'qty', 'QTDE EMPENHO': 'qty',
                'VALOR TOTAL': 'brl',
              }}
            />
          </React.Fragment>)}
        </div>
      )}

      {/* ── Modal importação Outlook ────────────────────────────── */}
      <div id="outlook-modal" className="hidden fixed inset-0 z-50 flex items-center justify-center bg-black/40">
        <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg mx-4 p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-bold text-gray-800 flex items-center gap-2">
              <Inbox size={20} className="text-emerald-600" />
              Importar Reservas do Outlook
            </h2>
            {!outlookImp && (
              <button onClick={() => document.getElementById('outlook-modal').classList.add('hidden')}
                className="p-1 rounded hover:bg-gray-100">
                <X size={18} className="text-gray-400" />
              </button>
            )}
          </div>

          {!outlookImp && !outlookRes && (
            <div className="space-y-4">
              <p className="text-sm text-gray-600">
                Importa automaticamente as planilhas de reservas da pasta{' '}
                <strong>Relatorios</strong> do Outlook.
              </p>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Importar a partir de:</label>
                <input type="date" value={outlookDt}
                  onChange={e => setOutlookDt(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
                <p className="text-xs text-gray-400 mt-1">
                  Serão buscados e-mails com anexo desde esta data.
                </p>
              </div>
              <label className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer">
                <input type="checkbox" checked={outlookSub}
                  onChange={e => setOutlookSub(e.target.checked)}
                  className="accent-brand-600" />
                Substituir reservas existentes
              </label>
              <div className="flex gap-2 pt-2">
                <button onClick={importarOutlook}
                  className="flex items-center gap-2 px-5 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white font-medium rounded-lg transition text-sm">
                  <DownloadCloud size={16} />
                  Iniciar Importação
                </button>
                <button onClick={() => document.getElementById('outlook-modal').classList.add('hidden')}
                  className="px-4 py-2.5 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition">
                  Cancelar
                </button>
              </div>
            </div>
          )}

          {/* Progresso da importação */}
          {(outlookImp || outlookRes) && (
            <div className="space-y-3">
              {/* Barra de progresso indeterminada */}
              {outlookImp && (
                <div className="flex items-center gap-3 text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-4 py-3">
                  <Loader2 size={18} className="animate-spin" />
                  <div className="text-sm font-medium">
                    {outlookProg || 'Importando...'}
                  </div>
                </div>
              )}

              {/* Lista de mensagens */}
              {outlookMsgs.length > 0 && (
                <div className="bg-gray-50 rounded-lg border border-gray-200 max-h-48 overflow-y-auto p-3 space-y-1">
                  {outlookMsgs.map((msg, i) => (
                    <p key={i} className="text-xs text-gray-600 leading-relaxed">{msg}</p>
                  ))}
                </div>
              )}

              {/* Resultado */}
              {outlookRes && (
                <div className={`flex items-start gap-2 rounded-lg px-4 py-3 text-sm ${
                  outlookRes === 'ok'
                    ? 'bg-emerald-50 border border-emerald-200 text-emerald-700'
                    : 'bg-red-50 border border-red-200 text-red-700'
                }`}>
                  {outlookRes === 'ok'
                    ? <CheckCircle size={18} className="flex-shrink-0 mt-0.5" />
                    : <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
                  }
                  <span>
                    {outlookRes === 'ok'
                      ? 'Importação concluída com sucesso! O relatório será recarregado automaticamente.'
                      : outlookMsgs[outlookMsgs.length - 1] || 'Erro durante a importação.'}
                  </span>
                </div>
              )}

              {/* Botão cancelar / fechar */}
              <div className="flex gap-2 pt-1">
                {outlookImp && (
                  <button onClick={cancelarImport}
                    className="px-4 py-2 border border-red-200 text-red-600 rounded-lg text-sm hover:bg-red-50 transition">
                    Cancelar
                  </button>
                )}
                {outlookRes && (
                  <button onClick={() => { document.getElementById('outlook-modal').classList.add('hidden'); setOutlookRes(null); setOutlookMsgs([]) }}
                    className="px-4 py-2 bg-gray-800 text-white rounded-lg text-sm hover:bg-gray-700 transition">
                    Fechar
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Modal Empenho (detalhes de venda) ── */}
      {empenhoModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-4xl max-h-[90vh] flex flex-col">
            <div className="flex items-start justify-between px-6 py-4 border-b">
              <div>
                <p className="text-xs font-semibold text-gray-400 uppercase tracking-wide">Detalhes do Empenho</p>
                <p className="text-lg font-bold text-gray-900 mt-0.5">{empenhoModal["EMPENHO"] || empenhoModal["Nº CONTRATO"] || "—"}</p>
                <p className="text-sm text-gray-500">{empenhoModal["ORGÃO"] || empenhoModal["CLIENTE"] || ""}</p>
              </div>
              <button onClick={() => setEmpenhoModal(null)}
                className="p-1.5 rounded-lg text-gray-400 hover:bg-gray-100 hover:text-gray-600 transition">
                <X size={20} />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-6">
              {empenhoLoading && (
                <div className="flex items-center justify-center py-12 text-gray-400 text-sm gap-2">
                  <RefreshCw size={16} className="animate-spin" /> Buscando vendas...
                </div>
              )}
              {!empenhoLoading && (!empenhoVendas || empenhoVendas.length === 0) && (
                <div className="text-center text-gray-400 text-sm py-12">Nenhuma venda encontrada para este empenho.</div>
              )}
              {!empenhoLoading && empenhoVendas && empenhoVendas.length > 0 && (
                <>
                  <p className="text-sm text-gray-500 mb-3">{empenhoVendas.length} venda(s) encontrada(s)</p>
                  <DataTable rows={empenhoVendas} pageSize={25} exportNome={"vendas_empenho_" + (empenhoModal["EMPENHO"] || "")} />
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ── Seletor de Colunas ── */}
      {showColSel && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md mx-4 p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-bold text-gray-800">Colunas do Relatório</h2>
              <button onClick={() => setShowColSel(false)} className="p-1 rounded hover:bg-gray-100">
                <X size={18} className="text-gray-400" />
              </button>
            </div>
            <div className="max-h-72 overflow-y-auto space-y-2">
              {allCols.map(c => {
                const active = !visibleCols || visibleCols.includes(c)
                return (
                  <label key={c} className="flex items-center gap-2.5 px-2 py-1.5 rounded-lg hover:bg-gray-50 cursor-pointer select-none">
                    <input type="checkbox" checked={active}
                      onChange={() => {
                        setVisibleCols(prev => {
                          if (!prev) return allCols.filter(x => x !== c)
                          if (prev.includes(c)) return prev.filter(x => x !== c)
                          return [...prev, c]
                        })
                      }}
                      className="accent-brand-600 w-4 h-4" />
                    <span className="text-sm text-gray-700">{c}</span>
                  </label>
                )
              })}
            </div>
            <div className="flex items-center justify-between mt-4 pt-4 border-t">
              <div className="flex gap-2">
                <button onClick={() => setVisibleCols(allCols)}
                  className="text-xs text-brand-600 hover:underline">Selecionar todas</button>
                <button onClick={() => setVisibleCols([])}
                  className="text-xs text-red-500 hover:underline">Limpar</button>
              </div>
              <button onClick={() => setShowColSel(false)}
                className="px-4 py-2 bg-gray-800 text-white rounded-lg text-sm hover:bg-gray-700 transition">
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
