import { useEffect, useState, useCallback, useRef } from 'react'
import api from '../api/client'
import DataTable from '../components/DataTable'
import ImportarArquivo from '../components/ImportarArquivo'
import { useAuth } from '../hooks/useAuth'
import { useConsultor } from '../hooks/useConsultor'
import { usePersistedState } from '../hooks/usePersistedState'
import { MAPA_CONSULTORES } from '../utils/consultores'
import { norm, matchStr, expandirUF } from '../utils/search'
import {
  ShoppingCart, TrendingUp, BarChart2, Users, RefreshCw, AlertCircle, Trash2,
  DownloadCloud, Loader2, CheckCircle, X, Clock,
} from 'lucide-react'
import { useImportDate } from '../hooks/useImportDate'
import { textoDoDetail } from '../utils/mensagemErro'
import { fmtBRL, fmtBRLM, parseBRL } from '../utils/format'

const PRIORIDADE_PROD = ['PRODUTO','LABORATÓRIO','QTD','VALOR','CONSUMO/MÊS','TOTAL 12 MESES','ESTOQUE EST.','PREVISÃO COMPRA','ÚLT. COMPRA','CLIENTE','UF','Nº PACIENTES']
const PRIORIDADE_LAB  = ['LABORATÓRIO','QTD','VALOR','ÚLT. COMPRA','QTD ÚLT. COMPRA']
const PRIORIDADE_ORG  = ['ORGÃO','UF','VALOR','COUNT','ÚLT. COMPRA']
const PRIORIDADE_NF   = ['data_emissao','produto','COMPRADOR','COMPONENTE','RESPONSABILIDADE','laboratorio','cliente','uf','quantidade','valor_total','empenho','numero_nf','contrato']
const PRIORIDADE_PREV = ['PRODUTO','LABORATÓRIO','CLIENTE','UF','CONSUMO/MÊS','TOTAL 12 MESES','ESTOQUE EST.','PREVISÃO COMPRA','QTD PREVISÃO','VALOR PREVISÃO']

function ordenar(cols, prior) {
  // RESP_NIVEL é metadado da classificação REME, não coluna de tela.
  cols = cols.filter(c => c !== 'RESP_NIVEL')
  const up = cols.map(c => c.toUpperCase())
  const p  = prior.filter(x => up.includes(x.toUpperCase()))
    .map(x => cols.find(c => c.toUpperCase() === x.toUpperCase()) || x)
  return [...p, ...cols.filter(c => !p.includes(c))]
}

// fmtBRL e parseBRL importados de '../utils/format'
function fmtK(v) {
  const n = typeof v === 'number' ? v : parseBRL(v)
  if (isNaN(n)) return '—'
  return n >= 1e9 ? `${(n / 1e9).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}B`
       : n >= 1e6 ? `${(n / 1e6).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}M`
       : n >= 1e3 ? `${(n / 1e3).toLocaleString('pt-BR', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}K`
       : n.toLocaleString('pt-BR', { minimumFractionDigits: 0, maximumFractionDigits: 0 })
}

function ChipConsultor({ nome, total, ativo, onClick }) {
  return (
    <button onClick={() => onClick(nome)}
      className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
        ativo
          ? 'bg-brand-700 text-white ring-2 ring-brand-400'
          : 'bg-teal-600 text-white hover:bg-teal-700'
      }`}>
      <span>{nome}</span>
      <span className={ativo ? 'text-brand-200' : 'text-teal-200'}>{fmtK(total)}</span>
    </button>
  )
}

function ChipUF({ uf, total, ativo, onClick }) {
  return (
    <button onClick={() => onClick(uf)}
      className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold transition ${
        ativo
          ? 'bg-brand-600 text-white ring-2 ring-brand-300'
          : 'bg-white border border-gray-200 text-gray-700 hover:border-brand-400 hover:text-brand-600'
      }`}>
      <span className={ativo ? 'text-white' : 'text-emerald-600'}>{uf}</span>
      <span className={ativo ? 'text-brand-200' : 'text-gray-400'}>{fmtK(total)}</span>
    </button>
  )
}

function gerarMesesFuturos() {
  const meses = []
  const hoje  = new Date()
  for (let a = hoje.getFullYear(); a <= hoje.getFullYear() + 1; a++) {
    for (let m = 1; m <= 12; m++) {
      if (a === hoje.getFullYear() && m < hoje.getMonth() + 1) continue
      meses.push(`${String(m).padStart(2, '0')}/${a}`)
    }
  }
  return meses
}
const MESES_FUTUROS = gerarMesesFuturos()

export default function VendasPage() {
  const { user } = useAuth()
  const isAdmin  = user?.role === 'admin'
  const { consultor: consultorSalvo } = useConsultor()

  // Persistidos: a última busca feita continua na tela ao trocar de aba ou
  // logar de novo, igual à Auditoria.
  const [aba,           setAba]          = usePersistedState('vendas_aba', 'produtos')
  const [filtros,       setFiltros]      = usePersistedState('vendas_filtros', { uf: '', lab: '', produto: '', principio: '', cliente: '', doc: '', ano: '', mes: '' })
  const [filtrosAtivos, setFiltrosAtivos]= usePersistedState('vendas_filtros_ativos', {})
  const [agrupado,      setAgrupado]     = useState(null)
  const [loadingA,      setLoadingA]     = useState(false)
  const [erroA,         setErroA]        = useState('')
  const [nfs,           setNfs]          = useState(null)
  const [loadingNF,     setLoadingNF]    = useState(false)
  const [paramsPrev,    setParamsPrev]   = useState({ mes_ano: MESES_FUTUROS[0] || '', uf: '', cliente: '', lab: '' })
  const [previsao,      setPrevisao]     = useState(null)
  const [loadingP,      setLoadingP]     = useState(false)
  const [erroP,         setErroP]        = useState('')
  const [anos,          setAnos]         = useState([])

  // Estados de importação Onco+
  const [importOnco,    setImportOnco]   = useState(false)
  const { data: dataImportVendas, refresh: refreshImportVendas } = useImportDate('vendas')
  const [importProg,    setImportProg]   = useState('')
  const [importMsgs,    setImportMsgs]   = useState([])
  const [importRes,     setImportRes]    = useState(null)
  const abortRef = useRef(null)

  // Aborta SSE ao desmontar o componente
  useEffect(() => {
    return () => { abortRef.current?.abort() }
  }, [])

  // MobileLink
  const [mlDisp,        setMlDisp]       = useState(null)
  const [mlModal,       setMlModal]      = useState(false)
  const [mlUser,        setMlUser]       = useState('')
  const [mlPass,        setMlPass]       = useState('')

  // Filtros de chips (G14) — sobreescrevem o campo de UF do painel de filtros
  const [chipConsultor, setChipConsultor] = usePersistedState('vendas_chip_consultor', '')
  const [chipUF,        setChipUF]        = usePersistedState('vendas_chip_uf', '')

  useEffect(() => {
    api.get('/vendas/anos').then(r => setAnos(r.data.anos ?? [])).catch(() => {})
    api.get('/vendas/mobilelink_disponivel').then(r => setMlDisp(r.data.disponivel)).catch(() => setMlDisp(false))
  }, [])

  const carregarAgrupado = useCallback((params = {}) => {
    setLoadingA(true); setErroA('')
    const p = Object.fromEntries(Object.entries(params).filter(([, v]) => v))
    api.get('/vendas/agrupado', { params: p })
      .then(r => setAgrupado(r.data))
      .catch(e => setErroA(e.response?.data?.detail ?? String(e)))
      .finally(() => setLoadingA(false))
  }, [])

  const carregarNFs = useCallback((params = {}) => {
    setLoadingNF(true)
    const p = Object.fromEntries(Object.entries(params).filter(([, v]) => v))
    api.get('/vendas/', { params: p })
      .then(r => setNfs(r.data))
      .catch(() => {})
      .finally(() => setLoadingNF(false))
  }, [])

  // Carrega dados iniciais: se havia uma busca aplicada persistida
  // (filtrosAtivos), refaz exatamente ela — senão cai no consultor global.
  useEffect(() => {
    const params = Object.keys(filtrosAtivos).length > 0
      ? filtrosAtivos
      : (consultorSalvo ? { consultor: consultorSalvo } : {})
    carregarAgrupado(params)
  }, [carregarAgrupado]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (aba === 'nf' && !nfs) carregarNFs(filtrosAtivos)
  }, [aba])

  function aplicarFiltros(e) {
    e.preventDefault()
    const ufExpandida = expandirUF(filtros.uf, MAPA_CONSULTORES)
    const filtrosEnvio = { ...filtros, uf: ufExpandida }
    // Mantém o consultor/UF já selecionado no chip (se houver) por cima do
    // consultor global — aplicar outro filtro (produto, período, etc.) não
    // deve descartar o chip clicado antes.
    if (chipConsultor) filtrosEnvio.consultor = chipConsultor
    else if (consultorSalvo) filtrosEnvio.consultor = consultorSalvo
    if (chipUF && !ufExpandida) filtrosEnvio.uf = chipUF
    const ativos = Object.fromEntries(Object.entries(filtrosEnvio).filter(([, v]) => v))
    setFiltrosAtivos(ativos)
    carregarAgrupado(filtrosEnvio)
    if (aba === 'nf') carregarNFs(filtrosEnvio)
  }

  function limparFiltros() {
    const vazio = Object.fromEntries(Object.keys(filtros).map(k => [k, '']))
    setFiltros(vazio); setFiltrosAtivos({})
    setChipConsultor(''); setChipUF('')
    // Mantém o consultor global como filtro base ao limpar
    const params = consultorSalvo ? { consultor: consultorSalvo } : {}
    carregarAgrupado(params)
    setNfs(null)
  }

  function setF(k, v) { setFiltros(f => ({ ...f, [k]: v })) }

  /** Importa vendas da pasta Onco+ via SSE (igual desktop) */
  function importarOncoPlus() {
    // Cancela importação anterior antes de iniciar nova
    abortRef.current?.abort()
    setImportOnco(true); setImportMsgs([]); setImportRes(null)
    setImportProg('Iniciando importação da pasta Onco+...')

    const controller = new AbortController()
    abortRef.current = controller
    const token = localStorage.getItem('oncoprod_token')

    fetch('/api/vendas/importar_onco', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
    }).then(async res => {
      // CORRIGIDO em 11/08/2026 (auditoria independente, achado B9/P2): antes
      // o código ia direto pra `res.body.getReader()` sem checar `res.ok`.
      // Com token expirado (60 min), a resposta é um 401 em JSON, que não
      // bate com o formato "data: ..." esperado — o loop de parse abaixo
      // simplesmente ignorava cada linha e a tela ficava travada em
      // "Iniciando importação..." sem nenhum erro visível, até o timeout de
      // 10 min do servidor. Agora trata o erro na hora.
      if (!res.ok) {
        let msg = `Erro ${res.status}`
        if (res.status === 401) {
          msg = 'Sessão expirada — faça login novamente para importar.'
        } else {
          try { const j = await res.json(); if (j?.detail) msg = textoDoDetail(j.detail) } catch {}
        }
        setImportRes('erro')
        setImportMsgs(m => [...m, msg])
        setImportProg('')
        return
      }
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
            setImportMsgs(m => [...m, evt.texto])
            setImportProg(evt.texto)
            if (evt.tipo === 'ok') { setImportRes('ok'); setImportProg(''); refreshImportVendas(); carregarAgrupado(consultorSalvo ? { consultor: consultorSalvo } : {}); setNfs(null) }
            if (evt.tipo === 'erro') { setImportRes('erro'); setImportProg('') }
            if (evt.tipo === 'fim') { setImportRes('ok'); setImportProg(''); refreshImportVendas(); carregarAgrupado(consultorSalvo ? { consultor: consultorSalvo } : {}); setNfs(null) }
          } catch {}
        }
      }
    }).catch(err => {
      if (err.name !== 'AbortError') {
        setImportRes('erro')
        setImportMsgs(m => [...m, `Erro: ${err.message}`])
        setImportProg('')
      }
    }).finally(() => setImportOnco(false))
  }

  function cancelarImport() {
    abortRef.current?.abort()
    setImportOnco(false)
    setImportProg('')
  }

  /** Importa via MobileLink (Chrome + Playwright) + Onco+ */
  function importarMobileLink() {
    if (!mlUser) { setMlModal(true); return }
    abortRef.current?.abort()
    setImportOnco(true); setImportMsgs([]); setImportRes(null)
    setImportProg('Iniciando MobileLink (Chrome)...')
    const ctrl = new AbortController(); abortRef.current = ctrl
    const token = localStorage.getItem('oncoprod_token')
    fetch('/api/vendas/importar_mobilelink', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ usuario: mlUser, senha: mlPass }),
      signal: ctrl.signal,
    }).then(async res => {
      // Ver comentário equivalente em importarOncoPlus() — mesmo bug,
      // mesma correção (achado B9/P2 da auditoria de 11/08/2026).
      if (!res.ok) {
        let msg = `Erro ${res.status}`
        if (res.status === 401) {
          msg = 'Sessão expirada — faça login novamente para importar.'
        } else {
          try { const j = await res.json(); if (j?.detail) msg = textoDoDetail(j.detail) } catch {}
        }
        setImportRes('erro')
        setImportMsgs(m => [...m, msg])
        setImportProg('')
        return
      }
      const reader = res.body.getReader(), decoder = new TextDecoder(); let buf = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const parts = buf.split('\n\n'); buf = parts.pop()
        for (const part of parts) {
          if (!part.startsWith('data: ')) continue
          try {
            const evt = JSON.parse(part.slice(6))
            setImportMsgs(m => [...m, evt.texto]); setImportProg(evt.texto)
            if (evt.tipo === 'ok') { setImportRes('ok'); setImportProg(''); refreshImportVendas(); carregarAgrupado(consultorSalvo ? { consultor: consultorSalvo } : {}); setNfs(null) }
            if (evt.tipo === 'erro') { setImportRes('erro'); setImportProg('') }
            if (evt.tipo === 'fim') { setImportRes('ok'); setImportProg(''); refreshImportVendas(); carregarAgrupado(consultorSalvo ? { consultor: consultorSalvo } : {}); setNfs(null) }
          } catch {}
        }
      }
    }).catch(err => {
      if (err.name !== 'AbortError') {
        setImportRes('erro'); setImportMsgs(m => [...m, `Erro: ${err.message}`]); setImportProg('')
      }
    }).finally(() => setImportOnco(false))
  }

  // Clique em chip de consultor
  function clicarConsultor(nome) {
    if (chipConsultor === nome) {
      setChipConsultor(''); setChipUF('')
      // Fallback para o consultor global quando desativa o chip
      const params = consultorSalvo ? { ...filtros, consultor: consultorSalvo } : { ...filtros }
      carregarAgrupado(params)
      if (aba === 'nf') carregarNFs(params)
    } else {
      setChipConsultor(nome); setChipUF('')
      const params = { ...filtros, consultor: nome, uf: '' }
      carregarAgrupado(params)
      if (aba === 'nf') carregarNFs(params)
    }
  }

  function clicarUF(uf) {
    const novo = uf === chipUF ? '' : uf
    setChipUF(novo); setChipConsultor('')
    const params = { ...filtros, uf: novo }
    setFiltros(params)
    setFiltrosAtivos(novo ? { ...filtrosAtivos, uf: novo } : { ...filtrosAtivos, uf: '' })
    carregarAgrupado(params)
    if (aba === 'nf') carregarNFs(params)
  }

  function carregarPrevisao() {
    setLoadingP(true); setErroP('')
    const p = Object.fromEntries(Object.entries(paramsPrev).filter(([, v]) => v))
    api.get('/vendas/previsao', { params: p })
      .then(r  => setPrevisao(r.data))
      .catch(e => setErroP(e.response?.data?.detail ?? String(e)))
      .finally(() => setLoadingP(false))
  }

  const consultores   = agrupado?.consultores ?? []
  const ufs           = agrupado?.ufs ?? []
  const totalGeral    = agrupado?.total_geral ?? 0
  const registros     = agrupado?.registros_analisados ?? 0

  let rowsProd = agrupado?.produtos     ?? []
  let rowsLab  = agrupado?.laboratorios ?? []
  let rowsOrg  = agrupado?.orgaos       ?? []

  const rowsNF    = nfs?.vendas ?? []
  const rowsPrev  = previsao?.dados ?? []

  const colsProd  = ordenar(rowsProd.length > 0 ? Object.keys(rowsProd[0]) : [], PRIORIDADE_PROD)
  const colsLab   = ordenar(rowsLab.length  > 0 ? Object.keys(rowsLab[0])  : [], PRIORIDADE_LAB)
  const colsOrg   = ordenar(rowsOrg.length  > 0 ? Object.keys(rowsOrg[0])  : [], PRIORIDADE_ORG)
  const colsNF    = ordenar(rowsNF.length   > 0 ? Object.keys(rowsNF[0])   : [], PRIORIDADE_NF)
  const colsPrev  = ordenar(rowsPrev.length > 0 ? Object.keys(rowsPrev[0]) : [], PRIORIDADE_PREV)

  const numAtivos = Object.values(filtrosAtivos).filter(Boolean).length

  const ABAS = [
    { id: 'produtos',     label: 'Produtos',     icon: ShoppingCart, count: rowsProd.length },
    { id: 'laboratorios', label: 'Laboratórios', icon: BarChart2,    count: rowsLab.length  },
    { id: 'orgaos',       label: 'Órgãos',       icon: Users,        count: rowsOrg.length  },
    { id: 'nf',           label: 'NFs',          icon: null,         count: nfs?.total ?? null },
    { id: 'previsao',     label: 'Previsão',     icon: TrendingUp,   count: null },
  ]

  return (
    <div className="p-6 space-y-4">
      {/* Cabeçalho */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <ShoppingCart size={22} className="text-brand-600" />
            Vendas (Faturamento)
          </h1>
          {agrupado && (
            <p className="text-gray-500 mt-0.5 text-sm">
              {fmtBRL(totalGeral)} &nbsp;·&nbsp; {registros.toLocaleString('pt-BR')} registros analisados
            </p>
          )}
        </div>
        {isAdmin && (
          <div className="flex items-center gap-3 flex-wrap">
            <div className="flex flex-col gap-0.5">
              <div className="flex items-center gap-2 flex-wrap">
                {mlDisp && (
                  <button onClick={importarMobileLink} disabled={importOnco}
                    className="flex items-center gap-2 px-4 py-2 bg-purple-600 hover:bg-purple-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-60">
                    {importOnco ? <Loader2 size={15} className="animate-spin" /> : <DownloadCloud size={15} />}
                    MobileLink + Onco+
                  </button>
                )}
                <button onClick={importarOncoPlus} disabled={importOnco}
                  className="flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-60">
                  {importOnco ? <Loader2 size={15} className="animate-spin" /> : <DownloadCloud size={15} />}
                  {importOnco ? 'Importando…' : 'Importar Onco+'}
                </button>
              </div>
              {dataImportVendas && (
                <span className="flex items-center gap-1 text-[10px] text-gray-400 pl-1">
                  <Clock size={10} /> Última: {dataImportVendas}
                </span>
              )}
            </div>
            <ImportarArquivo endpoint="/importar/vendas" accept=".xlsx,.xls,.csv" label="Upload Manual"
              metaKey="vendas"
              onSuccess={() => { carregarAgrupado(filtrosAtivos); setNfs(null) }} />
            <button
              onClick={() => {
                if (window.confirm('Apagar TODA a base de vendas? Não pode ser desfeito.'))
                  api.delete('/vendas/').then(() => { setAgrupado(null); setNfs(null); carregarAgrupado(consultorSalvo ? { consultor: consultorSalvo } : {}) })
              }}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm border border-red-200 text-red-600 hover:bg-red-50 transition">
              <Trash2 size={15} /> Apagar Vendas
            </button>
          </div>
        )}
      </div>

      {/* Chips */}
      {consultores.length > 0 && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-gray-400 uppercase tracking-wide mr-1">Consultores:</span>
            {consultores.map(c => (
              <ChipConsultor key={c.nome} nome={c.nome} total={c.total}
                ativo={chipConsultor === c.nome} onClick={clicarConsultor} />
            ))}
          </div>
          {ufs.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 border-t pt-2">
              <span className="text-xs font-semibold text-gray-400 uppercase tracking-wide mr-1">UFs:</span>
              {ufs.map(u => (
                <ChipUF key={u.uf} uf={u.uf} total={u.total}
                  ativo={chipUF === u.uf} onClick={clicarUF} />
              ))}
            </div>
          )}
        </div>
      )}

      {/* Filtros */}
      <form onSubmit={aplicarFiltros} className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
        <div className="flex items-center gap-2 mb-3">
          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide">Filtros</p>
          {numAtivos > 0 && (
            <span className="px-1.5 py-0.5 bg-brand-100 text-brand-700 rounded-full text-[10px] font-medium">
              {numAtivos} ativos
            </span>
          )}
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2">
          {[
            { k: 'uf',        label: 'UF',              ph: 'SP' },
            { k: 'lab',       label: 'Laboratório',     ph: 'Contém…' },
            { k: 'produto',   label: 'Produto',         ph: 'Contém…' },
            { k: 'principio', label: 'Princípio Ativo', ph: 'Contém…' },
            { k: 'cliente',   label: 'Cliente/Órgão',   ph: 'Contém…' },
            { k: 'doc',       label: 'Empenho/NF',      ph: 'Contém…' },
          ].map(({ k, label, ph }) => (
            <div key={k}>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">{label}</label>
              <input value={filtros[k]} onChange={e => setF(k, e.target.value)} placeholder={ph}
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
        </div>
        <div className="flex items-center gap-3 mt-3">
          <button type="submit"
            className="px-4 py-1.5 bg-brand-600 text-white rounded-lg text-sm hover:bg-brand-700 transition font-medium">
            Aplicar
          </button>
          <button type="button" onClick={limparFiltros}
            className="px-4 py-1.5 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition">
            Limpar
          </button>
          <button type="button" onClick={() => carregarAgrupado(filtrosAtivos)} disabled={loadingA}
            className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 disabled:opacity-50 transition">
            <RefreshCw size={13} className={loadingA ? 'animate-spin' : ''} /> Atualizar
          </button>
        </div>
      </form>

      {erroA && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertCircle size={18} className="flex-shrink-0 mt-0.5" /><p>{erroA}</p>
        </div>
      )}

      {/* Abas */}
      <div className="flex gap-1 border-b border-gray-200">
        {ABAS.map(({ id, label, icon: Icon, count }) => (
          <button key={id} onClick={() => setAba(id)}
            className={`flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 transition ${
              aba === id ? 'border-brand-600 text-brand-700' : 'border-transparent text-gray-500 hover:text-gray-700'
            }`}>
            {Icon && <Icon size={14} />}
            {label}
            {count !== null && count > 0 && (
              <span className="ml-1 px-1.5 py-0.5 bg-gray-100 text-gray-600 rounded-full text-[10px] font-medium">
                {count.toLocaleString('pt-BR')}
              </span>
            )}
          </button>
        ))}
      </div>

      {/* Conteúdo das abas */}
      {loadingA && aba !== 'nf' && aba !== 'previsao' && (
        <div className="flex items-center justify-center py-12 text-gray-400 gap-2 text-sm">
          <RefreshCw size={16} className="animate-spin" /> Carregando…
        </div>
      )}

      {!loadingA && aba === 'produtos' && (
        <div className="bg-white rounded-xl shadow-sm">
          {rowsProd.length === 0
            ? <div className="p-8 text-center text-gray-400 text-sm">Nenhum dado. Importe vendas primeiro.</div>
            : <DataTable columns={colsProd} rows={rowsProd} pageSize={50} exportNome="vendas_produtos" exportPdf />}
        </div>
      )}

      {!loadingA && aba === 'laboratorios' && (
        <div className="bg-white rounded-xl shadow-sm">
          {rowsLab.length === 0
            ? <div className="p-8 text-center text-gray-400 text-sm">Nenhum dado.</div>
            : <DataTable columns={colsLab} rows={rowsLab} pageSize={50} exportNome="vendas_laboratorios" />}
        </div>
      )}

      {!loadingA && aba === 'orgaos' && (
        <div className="bg-white rounded-xl shadow-sm">
          {rowsOrg.length === 0
            ? <div className="p-8 text-center text-gray-400 text-sm">Nenhum dado.</div>
            : <DataTable columns={colsOrg} rows={rowsOrg} pageSize={50} exportNome="vendas_orgaos" />}
        </div>
      )}

      {aba === 'nf' && (
        <div className="bg-white rounded-xl shadow-sm">
          {loadingNF
            ? <div className="flex items-center justify-center py-12 text-gray-400 gap-2 text-sm"><RefreshCw size={16} className="animate-spin" /> Carregando NFs…</div>
            : rowsNF.length === 0
              ? <div className="p-8 text-center text-gray-400 text-sm">Nenhuma NF encontrada.</div>
              : <DataTable columns={colsNF} rows={rowsNF} pageSize={50} exportNome="vendas_notas_fiscais" />
          }
        </div>
      )}

      {aba === 'previsao' && (
        <div className="space-y-4">
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
            <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">Parâmetros</p>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div>
                <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Mês/Ano</label>
                <select value={paramsPrev.mes_ano} onChange={e => setParamsPrev(p => ({ ...p, mes_ano: e.target.value }))}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
                  {MESES_FUTUROS.map(m => <option key={m} value={m}>{m}</option>)}
                </select>
              </div>
              {[
                { k: 'uf',      label: 'UF',          ph: 'SP' },
                { k: 'cliente', label: 'Cliente',      ph: 'Contém…' },
                { k: 'lab',     label: 'Laboratório',  ph: 'Contém…' },
              ].map(({ k, label, ph }) => (
                <div key={k}>
                  <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">{label}</label>
                  <input value={paramsPrev[k]} onChange={e => setParamsPrev(p => ({ ...p, [k]: e.target.value }))} placeholder={ph}
                    className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
                </div>
              ))}
            </div>
            <div className="mt-4 flex items-center gap-4">
              <button onClick={carregarPrevisao} disabled={loadingP}
                className="flex items-center gap-2 px-5 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
                <RefreshCw size={15} className={loadingP ? 'animate-spin' : ''} />
                {loadingP ? 'Gerando…' : 'Gerar Previsão'}
              </button>
              {previsao && (
                <span className="text-sm text-gray-500">
                  {rowsPrev.length.toLocaleString('pt-BR')} itens &nbsp;·&nbsp; Total estimado: {fmtBRL(previsao.total_valor)}
                </span>
              )}
            </div>
          </div>
          {erroP && (
            <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
              <AlertCircle size={18} className="flex-shrink-0 mt-0.5" /><p>{erroP}</p>
            </div>
          )}
          {previsao && !erroP && (
            <div className="bg-white rounded-xl shadow-sm">
              {rowsPrev.length === 0
                ? <div className="p-8 text-center text-gray-400 text-sm">Nenhum item com previsão para este mês.</div>
                : <DataTable columns={colsPrev} rows={rowsPrev} pageSize={50} exportNome="vendas_previsao" />}
            </div>
          )}
        </div>
      )}

      {/* Modal credenciais MobileLink */}
      {mlModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md mx-4 p-6">
            <h2 className="text-lg font-bold text-gray-800 mb-4">Credenciais MobileLink</h2>
            <p className="text-sm text-gray-600 mb-4">Informe usuário e senha do MobileLink (GrupoSC).</p>
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Usuário</label>
                <input value={mlUser} onChange={e => setMlUser(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm" autoFocus />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Senha</label>
                <input type="password" value={mlPass} onChange={e => setMlPass(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm" />
              </div>
            </div>
            <div className="flex gap-2 mt-4">
              <button onClick={() => { setMlModal(false); if (mlUser) importarMobileLink() }}
                className="flex-1 px-4 py-2.5 bg-purple-600 hover:bg-purple-700 text-white font-medium rounded-lg text-sm">
                Confirmar e Iniciar
              </button>
              <button onClick={() => setMlModal(false)}
                className="px-4 py-2.5 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50">
                Cancelar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal progresso Onco+ */}
      {(importOnco || importRes) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-bold text-gray-800 flex items-center gap-2">
                <DownloadCloud size={20} className="text-emerald-600" />
                Importando da Pasta Onco+
              </h2>
              {!importOnco && (
                <button onClick={() => { setImportRes(null); setImportMsgs([]) }}
                  className="p-1 rounded hover:bg-gray-100">
                  <X size={18} className="text-gray-400" />
                </button>
              )}
            </div>
            {importOnco && (
              <div className="flex items-center gap-3 text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-4 py-3">
                <Loader2 size={18} className="animate-spin" />
                <div className="text-sm font-medium">{importProg || 'Processando...'}</div>
              </div>
            )}
            {importMsgs.length > 0 && (
              <div className="bg-gray-50 rounded-lg border border-gray-200 max-h-48 overflow-y-auto p-3 space-y-1 mt-3">
                {importMsgs.map((msg, i) => <p key={i} className="text-xs text-gray-600 leading-relaxed">{msg}</p>)}
              </div>
            )}
            {importRes && (
              <div className={`flex items-start gap-2 rounded-lg px-4 py-3 text-sm mt-3 ${
                importRes === 'ok'
                  ? 'bg-emerald-50 border border-emerald-200 text-emerald-700'
                  : 'bg-red-50 border border-red-200 text-red-700'
              }`}>
                {importRes === 'ok' ? <CheckCircle size={18} className="flex-shrink-0 mt-0.5" /> : <AlertCircle size={18} className="flex-shrink-0 mt-0.5" />}
                <span>{importRes === 'ok' ? 'Importação concluída!' : importMsgs[importMsgs.length - 1] || 'Erro'}</span>
              </div>
            )}
            <div className="flex gap-2 pt-3">
              {importOnco && <button onClick={cancelarImport} className="px-4 py-2 border border-red-200 text-red-600 rounded-lg text-sm hover:bg-red-50 transition">Cancelar</button>}
              {importRes && <button onClick={() => { setImportRes(null); setImportMsgs([]) }} className="px-4 py-2 bg-gray-800 text-white rounded-lg text-sm hover:bg-gray-700 transition">Fechar</button>}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
