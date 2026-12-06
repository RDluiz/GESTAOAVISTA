/**
 * PncpTab — cruzamento entre os nossos contratos e o PNCP.
 *
 * A pergunta que esta aba responde: "em quais dos meus clientes um concorrente
 * está fornecendo o mesmo princípio ativo que eu forneço?"
 *
 * A busca é feita sempre pelo princípio ativo (nunca pela marca) e restrita ao
 * CNPJ do órgão que já está na base de contratos — por isso um achado aqui é
 * sempre o mesmo comprador, não um órgão de nome parecido.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  RefreshCw, AlertTriangle, Search, ExternalLink, X, Radar,
  ShieldAlert, ShieldCheck, HelpCircle, Circle, Clock, StopCircle,
} from 'lucide-react'
import DataTable from './DataTable'
import {
  getResumoPncp, getCruzamentos, getAlvosPncp, varrerPncp, getStatusVarredura,
  cancelarVarredura,
} from '../api/pncp'
import EsferaFiltro, { TODAS_ESFERAS, paramEsferas } from './EsferaFiltro'
import { PNCP_STATUS, corPncp, fmtDataPncp } from '../utils/pncp'
import { fmtBRL } from '../utils/format'

const COLS = [
  'STATUS', 'FAIXA', 'PRINCIPIO_ATIVO', 'ORGAO_CONTRATO', 'UASG', 'UF_CLIENTE', 'FORNECEDOR',
  'CNPJ_FORNECEDOR', 'TIPO', 'MODALIDADE', 'QTD_HOMOLOGADA',
  'PRECO_HOMOLOGADO', 'VALOR_HOMOLOGADO', 'DATA_PUBLICACAO', 'FIM_VIGENCIA',
  'CONTRATOS_NOSSOS', 'NUMERO_CONTROLE', 'OBJETO', 'DESCRICAO_ITEM',
]

// Rótulo da faixa do matcher da §2.5 (T4.2). '' = linha antiga/sem
// classificação; 'atual' = casou pelo matcher estrito (produção de sempre).
const FAIXA_ROT = { atual: 'casamento atual', nova: '§2.5 nova', relacionada: '§2.5 relacionada' }

/* ═══════════════════════════════════════════════════════════════
   MODAL DE DETALHE DO ACHADO
   ═══════════════════════════════════════════════════════════════ */
function AchadoModal({ achado, onClose }) {
  if (!achado) return null
  const linhas = [
    ['Princípio ativo',    achado.principio_ativo],
    ['Órgão (contrato)',   achado.orgao_contrato],
    ['Órgão (PNCP)',       achado.orgao_pncp],
    ['Unidade',            achado.unidade],
    ['UASG',               achado.uasg],
    ['UF / Município',     [achado.uf_pncp, achado.municipio].filter(Boolean).join(' / ')],
    ['Nossos contratos',   achado.contratos_nossos],
    ['Tipo / Modalidade',  [achado.tipo, achado.modalidade].filter(Boolean).join(' · ')],
    // Só empenhos têm origem: é a contratação que gerou o comprometimento.
    ['Contratação de origem', achado.contratacao_origem],
    ['Situação',           achado.situacao],
    ['Fornecedor vencedor', achado.fornecedor || '— não divulgado —'],
    ['CNPJ do fornecedor', achado.cnpj_fornecedor],
    ['Qtd. homologada',    achado.qtd_homologada],
    ['Preço homologado',   achado.preco_homologado ? fmtBRL(achado.preco_homologado) : ''],
    ['Valor homologado',   achado.valor_homologado ? fmtBRL(achado.valor_homologado) : ''],
    ['Valor estimado',     achado.valor_estimado ? fmtBRL(achado.valor_estimado) : ''],
    ['Publicação',         fmtDataPncp(achado.data_publicacao)],
    ['Fim de vigência',    fmtDataPncp(achado.fim_vigencia)],
    ['Nº controle PNCP',   achado.numero_controle],
  ].filter(([, v]) => v !== '' && v !== null && v !== undefined && v !== 0)

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-3xl max-h-[85vh] overflow-auto"
           onClick={e => e.stopPropagation()}>
        <div className="flex items-start justify-between px-6 py-4 border-b sticky top-0 bg-white">
          <div>
            <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-semibold border ${corPncp(achado.status)}`}>
              {PNCP_STATUS[achado.status]?.label ?? achado.status}
            </span>
            <h2 className="text-lg font-bold text-gray-800 mt-1">{achado.principio_ativo}</h2>
            <p className="text-xs text-gray-500">{achado.orgao_contrato}</p>
          </div>
          <button onClick={onClose} className="p-1 rounded hover:bg-gray-100">
            <X size={18} className="text-gray-400" />
          </button>
        </div>

        <div className="p-6 space-y-4">
          {achado.objeto && (
            <div className="bg-gray-50 rounded-lg p-3">
              <p className="text-[10px] font-semibold text-gray-500 uppercase tracking-wide mb-1">Objeto</p>
              <p className="text-sm text-gray-700">{achado.objeto}</p>
            </div>
          )}
          {achado.descricao_item && (
            <div className="bg-blue-50 rounded-lg p-3">
              <p className="text-[10px] font-semibold text-blue-600 uppercase tracking-wide mb-1">Item que casou com o princípio ativo</p>
              <p className="text-sm text-gray-700">{achado.descricao_item}</p>
            </div>
          )}

          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2">
            {linhas.map(([k, v]) => (
              <div key={k} className="border-b border-gray-100 py-1.5">
                <dt className="text-[10px] font-medium text-gray-400 uppercase tracking-wide">{k}</dt>
                <dd className="text-sm text-gray-800 break-words">{String(v)}</dd>
              </div>
            ))}
          </dl>

          {achado.link && (
            <a href={achado.link} target="_blank" rel="noreferrer"
               className="inline-flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition">
              <ExternalLink size={15} /> Abrir no portal PNCP
            </a>
          )}
        </div>
      </div>
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   ABA
   ═══════════════════════════════════════════════════════════════ */
export default function PncpTab({ onCruzamentosAtualizados }) {
  const [resumo, setResumo]   = useState(null)
  const [rows, setRows]       = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState('')
  const [achado, setAchado]   = useState(null)
  //: Esfera do órgão publicador (30/10/2026) — filtro de servidor.
  const [esferas, setEsferas] = useState(TODAS_ESFERAS)
  const [contagemEsfera, setContagemEsfera] = useState(null)
  // ADICIONADO em 10/11/2026: aviso quando o teto de 5.000 corta a listagem.
  const [corte, setCorte]     = useState({ truncado: false, total: 0, total_sem_limite: 0 })

  const [filtros, setFiltros] = useState({ uf: '', principio_ativo: '', cliente: '', status: '', tipo: '', empresa: '', faixa: '' })
  const [config, setConfig]   = useState({
    dias: 365, limite: 50, incluir_vencedor: true, escopo: 'recentes', precisao: 'amplo',
    fora_da_carteira: false,
  })
  const [alvos, setAlvos]     = useState(null)     // prévia de quantos alvos serão varridos
  const [varredura, setVarredura] = useState(null) // estado do polling
  const [canario, setCanario] = useState(null)     // estado do canário de contrato (T1.2)
  const [completude, setCompletude] = useState(null) // canário de completude (T2.5.3)
  const timerRef = useRef(null)

  /* ─── Carga inicial e polling ───────────────────────────── */
  function carregar() {
    setLoading(true); setError('')
    const params = {}
    if (filtros.uf)              params.uf = filtros.uf.trim()
    if (filtros.principio_ativo) params.principio_ativo = filtros.principio_ativo.trim()
    if (filtros.cliente)         params.cliente = filtros.cliente.trim()
    if (filtros.status)          params.status = filtros.status
    if (filtros.tipo)            params.tipo = filtros.tipo
    // Empresa filtra SÓ a listagem (fornecedor do que já coletamos) — nunca
    // vai para a varredura, que é por UF/princípio ativo/cliente.
    if (filtros.empresa)         params.empresa = filtros.empresa.trim()
    // T4.2: faixa do matcher da §2.5 (só listagem — nunca vai à varredura).
    if (filtros.faixa)           params.faixa = filtros.faixa
    const esf = paramEsferas(esferas)
    if (esf)                     params.esferas = esf

    Promise.all([getCruzamentos(params), getResumoPncp()])
      .then(([cruz, res]) => {
        setRows(cruz.cruzamentos ?? [])
        setContagemEsfera(cruz.contagem_esfera ?? null)
        // ADICIONADO em 10/11/2026: estado de corte da listagem (Tarefa A1).
        setCorte({
          truncado: Boolean(cruz.truncado),
          total: cruz.total ?? (cruz.cruzamentos?.length ?? 0),
          total_sem_limite: cruz.total_sem_limite ?? (cruz.total ?? 0),
        })
        setResumo(res)
        if (cruz.erro) setError(cruz.erro)
      })
      .catch(e => setError(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }

  useEffect(() => () => clearInterval(timerRef.current), [])
  // 30/10/2026: cartões e chips faziam setF(...) e logo depois
  // setTimeout(carregar, 0) — o carregar era o do render ANTERIOR e buscava
  // com o filtro velho ("um clique atrasado": clicar "Novo ficou conosco"
  // depois de "Perdemos o novo" trazia os perdidos). Filtro de tela é
  // estado; a busca é efeito desse estado. Roda também na abertura.
  useEffect(() => { carregar() }, [filtros.status, filtros.tipo, filtros.faixa, esferas.join(',')]) // eslint-disable-line react-hooks/exhaustive-deps

  // Prévia: quantos alvos os filtros atuais alcançam
  function previaAlvos() {
    const params = { limite: config.limite, escopo: config.escopo }
    if (config.fora_da_carteira) params.fora_da_carteira = true
    if (filtros.uf)              params.uf = filtros.uf.trim()
    if (filtros.principio_ativo) params.principio_ativo = filtros.principio_ativo.trim()
    if (filtros.cliente)         params.cliente = filtros.cliente.trim()
    getAlvosPncp(params).then(r => setAlvos(r.total ?? 0)).catch(() => setAlvos(null))
  }
  // Debounce obrigatório: uma UASG ainda não cacheada faz o backend consultar o
  // PNCP para traduzi-la em CNPJ. Sem espera, digitar "925998" dispararia uma
  // consulta por caractere.
  useEffect(() => {
    const t = setTimeout(previaAlvos, 500)
    return () => clearTimeout(t)
  }, [filtros.uf, filtros.principio_ativo, filtros.cliente, config.limite, config.escopo])

  function iniciarPolling() {
    clearInterval(timerRef.current)
    timerRef.current = setInterval(async () => {
      try {
        const st = await getStatusVarredura()
        setVarredura(st)
        // O estado do canário vem do próprio /varredura/status (lido do
        // app_meta — nunca dispara rede nova).
        if (st?.canario) setCanario(st.canario)
        if (st?.completude) setCompletude(st.completude)
        if (!st.rodando) {
          clearInterval(timerRef.current)
          carregar()
          onCruzamentosAtualizados?.()
        }
      } catch { clearInterval(timerRef.current) }
    }, 2000)
  }

  function varrer() {
    setError('')
    const body = {
      dias: Number(config.dias) || 365,
      limite: Number(config.limite) || 50,
      incluir_vencedor: config.incluir_vencedor,
      escopo: config.escopo,
      precisao: config.precisao,
      fora_da_carteira: config.fora_da_carteira,
      uf: filtros.uf.trim() || null,
      principio_ativo: filtros.principio_ativo.trim() || null,
      cliente: filtros.cliente.trim() || null,
    }
    varrerPncp(body)
      .then(() => { setVarredura({ rodando: true, mensagem: 'Iniciando…', atual: 0, total: 0 }); iniciarPolling() })
      .catch(e => setError(e.response?.data?.detail || String(e)))
  }

  function setF(k, v) { setFiltros(f => ({ ...f, [k]: v })) }
  function setC(k, v) { setConfig(c => ({ ...c, [k]: v })) }

  /* ─── Linhas para a tabela ──────────────────────────────── */
  const tabela = useMemo(() => rows.map(r => ({
    STATUS:            PNCP_STATUS[r.status]?.celula ?? r.status,
    // T4.2: faixa do matcher da §2.5 — vazia (linha antiga) não ganha selo.
    FAIXA:             r.faixa ? FAIXA_ROT[r.faixa] || r.faixa : '',
    PRINCIPIO_ATIVO:   r.principio_ativo,
    ORGAO_CONTRATO:    r.orgao_contrato,
    UASG:              r.uasg || '',
    UF_CLIENTE:        r.uf_cliente,
    FORNECEDOR:        r.fornecedor || '—',
    CNPJ_FORNECEDOR:   r.cnpj_fornecedor,
    TIPO:              r.tipo,
    MODALIDADE:        r.modalidade,
    QTD_HOMOLOGADA:    r.qtd_homologada,
    PRECO_HOMOLOGADO:  r.preco_homologado,
    VALOR_HOMOLOGADO:  r.valor_homologado,
    DATA_PUBLICACAO:   fmtDataPncp(r.data_publicacao),
    FIM_VIGENCIA:      fmtDataPncp(r.fim_vigencia),
    CONTRATOS_NOSSOS:  r.contratos_nossos,
    NUMERO_CONTROLE:   r.numero_controle,
    OBJETO:            r.objeto,
    DESCRICAO_ITEM:    r.descricao_item,
    _raw:              r,
  })), [rows])

  // Espelha `tipo_identificador` do backend, só para o usuário conferir se o
  // que ele digitou foi lido como esperava.
  const rotuloCliente = useMemo(() => {
    const bruto = filtros.cliente.trim()
    if (!bruto) return ''
    const digitos = bruto.replace(/\D/g, '')
    const numerico = /^[0-9./\- ]+$/.test(bruto)
    if (numerico && digitos.length === 14) return 'Lido como CNPJ'
    if (numerico && digitos.length >= 4 && digitos.length <= 9) return 'Lido como CNPJ parcial ou UASG'
    return 'Lido como nome do órgão'
  }, [filtros.cliente])

  const cards = [
    { key: 'aberto',       label: 'Proposta aberta',   icon: Radar,       color: 'bg-sky-500',     valor: resumo?.aberto },
    { key: 'concorrente',  label: 'Perdemos o novo',   icon: ShieldAlert, color: 'bg-red-500',     valor: resumo?.concorrente },
    { key: 'nosso',        label: 'Novo ficou conosco', icon: ShieldCheck, color: 'bg-emerald-500', valor: resumo?.nosso },
    // 09/11/2026: fracassado/deserto separado de "ainda não divulgado".
    { key: 'sem_vencedor', label: 'Fracassado/deserto', icon: StopCircle,  color: 'bg-orange-500',  valor: resumo?.sem_vencedor },
    { key: 'indefinido',   label: 'Resultado não divulgado', icon: HelpCircle, color: 'bg-amber-500', valor: resumo?.indefinido },
    { key: 'sem_registro', label: 'Nada achado',       icon: Circle,      color: 'bg-gray-400',    valor: resumo?.sem_registro },
    { key: 'sem_itens',    label: 'Sem itens legíveis', icon: Circle,     color: 'bg-gray-300',    valor: resumo?.sem_itens },
  ]

  const indisponivel = resumo && resumo.disponivel === false
  const pct = varredura?.total ? Math.round((varredura.atual / varredura.total) * 100) : 0

  return (
    <div className="space-y-5">
      {indisponivel && (
        <div className="flex items-start gap-3 bg-amber-50 border border-amber-200 rounded-xl p-4 text-sm text-amber-800">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
          <p>Cliente PNCP não encontrado. Confirme se a pasta <code>COMPRAS/monitor_pncp</code> está
             presente e se as dependências dela estão instaladas.</p>
        </div>
      )}
      {/* Canário de contrato (T1.2): a /api/search/ mudou de estrutura e as
          varreduras estão bloqueadas. O estado vem de app_meta via
          /varredura/status — este badge nunca dispara chamada de rede. */}
      {canario && canario.ok === false && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-300 rounded-xl p-4 text-sm text-red-800">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
          <div>
            <p><strong>Alerta: o contrato da API do PNCP mudou.</strong> A estrutura da
               /api/search/ não responde como o sistema espera
               {canario.erro ? ` (${canario.erro})` : ''} — as varreduras estão
               bloqueadas para não gravar "0 achados" em silêncio.</p>
            {canario.campos_ausentes?.length > 0 && (
              <p className="mt-1 text-xs">Campos ausentes: {canario.campos_ausentes.join(', ')}</p>
            )}
            <p className="mt-1 text-xs text-red-600">
              Verificado em {String(canario.verificada_em || '').slice(0, 16).replace('T', ' ')}.
              Avise o responsável pela integração.
            </p>
          </div>
        </div>
      )}
      {/* Canário de completude (T2.5.3): mais de 5% das listas de itens de
          uma rodada vieram no teto do tamanho pedido — assinatura de
          truncamento. O estado vem de app_meta via /varredura/status; este
          badge nunca dispara chamada de rede. */}
      {completude && completude.ok === false && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-300 rounded-xl p-4 text-sm text-red-800">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
          <div>
            <p><strong>Alerta: listas de itens possivelmente truncadas.</strong>{' '}
               {completude.no_teto ?? 0} de {completude.listas ?? 0} listas da
               última rodada vieram com o tamanho exatamente no teto pedido
               ({((completude.fracao_no_teto ?? 0) * 100).toFixed(1)}%) — a
               assinatura estatística de truncamento. As varreduras continuam,
               mas os achados podem estar incompletos.</p>
            {completude.erro && (
              <p className="mt-1 text-xs">{completude.erro}</p>
            )}
            <p className="mt-1 text-xs text-red-600">
              Verificado em {String(completude.verificada_em || '').slice(0, 16).replace('T', ' ')}.
              Avise o responsável pela integração.
            </p>
          </div>
        </div>
      )}
      {error && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{error}</p>
        </div>
      )}

      {/* Cards de resumo — clicáveis para filtrar */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-4">
        {cards.map(({ key, label, icon: Icon, color, valor }) => {
          const statusKey = key.toUpperCase()
          const ativo = filtros.status === statusKey
          return (
            <button key={key}
              onClick={() => setF('status', ativo ? '' : statusKey)}
              className={`bg-white rounded-xl shadow-sm p-4 flex items-center gap-3 text-left transition
                          ${ativo ? 'ring-2 ring-brand-500' : 'hover:shadow-md'}`}>
              <div className={`p-2 rounded-lg ${color}`}><Icon size={16} className="text-white" /></div>
              <div>
                <p className="text-xs text-gray-500">{label}</p>
                <p className="text-base font-bold text-gray-800">
                  {valor === undefined || valor === null ? '—' : valor.toLocaleString('pt-BR')}
                </p>
              </div>
            </button>
          )
        })}
      </div>

      {resumo?.ultima_varredura && (
        <p className="text-xs text-gray-400 flex items-center gap-1.5">
          <Clock size={12} /> Última varredura: {String(resumo.ultima_varredura).slice(0, 16).replace('T', ' ')}
          {' · '}{resumo.alvos_monitorados?.toLocaleString('pt-BR')} alvos monitorados
        </p>
      )}

      <EsferaFiltro valor={esferas} onChange={setEsferas} contagem={contagemEsfera} />

      {/* Tipos de documento achados. O empenho é o mais relevante: mostra
          dinheiro já comprometido, não só intenção de compra. */}
      {resumo?.por_tipo && Object.keys(resumo.por_tipo).length > 0 && (
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-xs text-gray-500">Documentos:</span>
          {Object.entries(resumo.por_tipo).map(([t, n]) => (
            <button key={t} onClick={() => setF('tipo', filtros.tipo === t ? '' : t)}
              title={t === 'Empenho' ? 'Empenho — valor efetivamente comprometido pelo órgão' : t}
              className={`px-2.5 py-1 rounded-lg border text-xs font-medium transition
                ${t === 'Empenho'
                  ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                  : 'bg-gray-50 text-gray-600 border-gray-200'}
                ${filtros.tipo === t ? 'ring-2 ring-brand-500' : 'hover:opacity-80'}`}>
              {t} — {n.toLocaleString('pt-BR')}
            </button>
          ))}
        </div>
      )}

      {/* T4.2: faixa do matcher da §2.5 — o Luiz consegue olhar SÓ as 'nova'
          nas primeiras semanas para calibrar confiança, e ignorá-las se vier
          ruído. Só aparece quando há alguma linha com faixa preenchida. */}
      {rows.some(r => r.faixa) && (
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-xs text-gray-500">Casamento:</span>
          {[['', 'todos'], ['atual', 'atual'], ['nova', '§2.5 nova'], ['relacionada', '§2.5 relacionada'], ['vazia', 'sem classificação']].map(([v, rot]) => (
            <button key={v || 'todos'} onClick={() => setF('faixa', filtros.faixa === v ? '' : v)}
              className={`px-2.5 py-1 rounded-lg border text-xs font-medium transition
                ${v === 'nova' ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : v === 'relacionada' ? 'bg-sky-50 text-sky-700 border-sky-200'
                  : v === 'atual' ? 'bg-gray-50 text-gray-600 border-gray-200'
                  : v === 'vazia' ? 'bg-gray-50 text-gray-400 border-gray-200'
                  : 'bg-gray-50 text-gray-600 border-gray-200'}
                ${filtros.faixa === v ? 'ring-2 ring-brand-500' : 'hover:opacity-80'}`}>
              {rot}
            </button>
          ))}
        </div>
      )}

      {/* Painel de varredura */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Radar size={16} className="text-brand-600" />
          <p className="text-xs font-semibold text-gray-600 uppercase tracking-wide">Varredura no PNCP</p>
        </div>
        <p className="text-xs text-gray-500">
          Busca no PNCP pelo <strong>princípio ativo</strong> dos nossos contratos, restrita ao
          <strong> CNPJ de cada órgão</strong>. Marca quem está fornecendo hoje — mesmo que seja outra marca.
        </p>

        <div className="flex flex-wrap gap-4 items-end">
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">UF</label>
            <input value={filtros.uf} onChange={e => setF('uf', e.target.value)} placeholder="Ex: PB"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-24 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide"
                   title='Vírgula separa moléculas diferentes. ";" ou "+" junta ativos da mesma combinação — ex.: SACUBITRIL;VALSARTANA é 1 produto.'>
              Princípio ativo
            </label>
            <input value={filtros.principio_ativo} onChange={e => setF('principio_ativo', e.target.value)}
              placeholder="Ex: OMALIZUMABE (; combina, , separa)"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-52 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div title="Aceita nome do órgão, CNPJ (08.778.268/0001-60) ou código UASG (925998). O tipo é detectado sozinho.">
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">
              Cliente / Órgão
            </label>
            <input value={filtros.cliente} onChange={e => setF('cliente', e.target.value)}
              placeholder="Nome, CNPJ ou UASG…"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-52 focus:ring-2 focus:ring-brand-500 outline-none" />
            <p className="text-[10px] text-gray-400 mt-0.5">{rotuloCliente}</p>
          </div>
          <div title="Filtra os achados JÁ gravados pelo fornecedor vencedor (nome ou CNPJ). Não afeta a varredura — ela é por princípio ativo/cliente/UF.">
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">
              Empresa / Fornecedor
            </label>
            <input value={filtros.empresa} onChange={e => setF('empresa', e.target.value)}
              placeholder="Ex: ONCOPROD, PFIZER…"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-52 focus:ring-2 focus:ring-brand-500 outline-none" />
            <p className="text-[10px] text-gray-400 mt-0.5">Filtra a listagem — não a varredura</p>
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Período (dias)</label>
            <select value={config.dias} onChange={e => setC('dias', e.target.value)}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
              <option value={90}>90 dias</option>
              <option value={180}>180 dias</option>
              <option value={365}>1 ano</option>
              <option value={730}>2 anos</option>
            </select>
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Máx. alvos</label>
            <input type="number" min={1} max={2000} value={config.limite}
              onChange={e => setC('limite', e.target.value)}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-24 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div title="Contrato recém-vencido é onde o concorrente entra — por isso o padrão inclui os últimos 12 meses.">
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Contratos</label>
            <select value={config.escopo} onChange={e => setC('escopo', e.target.value)}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
              <option value="vigentes">Só vigentes</option>
              <option value="recentes">Vigentes + vencidos há ≤ 12 meses</option>
              <option value="todos">Todos</option>
            </select>
          </div>
          <div title="Amplo confia na relevância da API do PNCP, que já indexa os itens do edital. Conferir itens abre a lista de produtos de cada resultado — mais preciso, porém descarta editais cujos itens não citam o princípio ativo literalmente.">
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Precisão</label>
            <select value={config.precisao} onChange={e => setC('precisao', e.target.value)}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
              <option value="amplo">Amplo — cobertura máxima</option>
              <option value="itens">Conferir itens — mais preciso</option>
            </select>
          </div>
          <label className="flex items-center gap-2 text-xs text-gray-600 pb-2" title="Traz quem ganhou e o preço homologado. Custa 1-2 requisições por resultado.">
            <input type="checkbox" checked={config.incluir_vencedor}
              onChange={e => setC('incluir_vencedor', e.target.checked)} className="rounded" />
            Buscar fornecedor vencedor
          </label>
          <label className="flex items-center gap-2 text-xs text-sky-700 pb-2 font-medium"
                 title="Procura o princípio ativo no cliente informado mesmo sem contrato nosso — é como se abre produto novo em cliente existente. Precisa dos dois campos preenchidos.">
            <input type="checkbox" checked={config.fora_da_carteira}
              onChange={e => setC('fora_da_carteira', e.target.checked)} className="rounded" />
            Buscar mesmo sem contrato nosso
          </label>

          <button onClick={carregar} disabled={loading}
            className="flex items-center gap-2 px-4 py-2 border border-gray-200 text-gray-600 text-sm font-medium rounded-lg hover:bg-gray-50 transition disabled:opacity-50">
            <Search size={15} /> Filtrar
          </button>
          {varredura?.rodando ? (
            <button onClick={() => cancelarVarredura().catch(() => {})}
              disabled={varredura?.cancelar}
              title="Para no próximo alvo. O que já foi encontrado é gravado."
              className="flex items-center gap-2 px-5 py-2 bg-red-600 hover:bg-red-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-60">
              <StopCircle size={15} />
              {varredura?.cancelar ? 'Parando…' : 'Cancelar'}
            </button>
          ) : (
            <button onClick={varrer} disabled={indisponivel || alvos === 0}
              className="flex items-center gap-2 px-5 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
              <RefreshCw size={15} /> Varrer PNCP
            </button>
          )}
          {alvos !== null && !varredura?.rodando && alvos > 0 && (
            <span className="text-xs text-gray-400 pb-2">{alvos.toLocaleString('pt-BR')} alvos nesta seleção</span>
          )}
        </div>

        {/* Sem alvo, a varredura não consulta nada — avisa antes de rodar em vão. */}
        {alvos === 0 && !varredura?.rodando && (
          <div className="flex items-start gap-3 bg-amber-50 border border-amber-200 rounded-lg px-4 py-3 text-xs text-amber-800">
            <AlertTriangle size={15} className="flex-shrink-0 mt-0.5" />
            <p>
              <strong>Nenhum contrato nosso casa com estes filtros</strong> — a varredura não teria o que
              consultar. A busca parte sempre dos nossos contratos: se não temos contrato desse princípio
              ativo nesse órgão, não há alvo.
            </p>
            <p className="mt-1.5">
              {filtros.principio_ativo && filtros.cliente ? (
                <>Para procurar <strong>produto novo neste cliente</strong>, marque{' '}
                <strong>“Buscar mesmo sem contrato nosso”</strong> acima.</>
              ) : (
                <>Tente ampliar <em>Contratos</em> para “Todos” — contratos vencidos há mais de
                12 meses ficam de fora do padrão. Ou revise a UF, o princípio ativo e o cliente.</>
              )}
            </p>
          </div>
        )}

        {/* Progresso */}
        {varredura?.rodando && (
          <div className="space-y-1.5">
            <div className="flex justify-between text-xs text-gray-500">
              <span className="truncate">{varredura.mensagem}</span>
              <span>{varredura.atual}/{varredura.total || '?'}</span>
            </div>
            <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
              <div className="h-full bg-brand-600 transition-all" style={{ width: `${pct}%` }} />
            </div>
          </div>
        )}
        {varredura && !varredura.rodando && varredura.resultado && (
          <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs rounded-lg px-4 py-3">
            Varredura concluída — {(() => {
            const r = varredura.resultado
            const hist = (r.concorrentes ?? 0) - (r.concorrentes_posteriores ?? 0)
            return (<>
              {r.alvos} alvo(s) consultado(s) · <strong>{r.achados} registro(s)</strong> do PNCP.
              {r.alvos_com_concorrente > 0 && (
                <span className="block mt-0.5">
                  <strong>{r.alvos_com_concorrente} contrato(s) com concorrente depois do seu</strong>
                  {' '}— é o que pinta o olho vermelho. Use o chip “Ficou com concorrente”.
                </span>
              )}
              {hist > 0 && (
                <span className="block mt-0.5 opacity-80">
                  Outros {hist} registro(s) de concorrente são ANTERIORES ao fim do seu
                  contrato: histórico do órgão, não perda — por isso não pintam.
                </span>
              )}
              {r.alvos_com_concorrente > 0 && (
                <span className="block mt-0.5 opacity-80">
                  A tela mostra menos que isso quando a dose/apresentação do edital
                  não casa com a do seu contrato (fica amarelo) ou quando o filtro de
                  UF/consultor está ativo.
                </span>
              )}
            </>)
          })()}
            <span className="block mt-0.5 opacity-80">{varredura.resultado.sem_registro} alvo(s) sem registro nenhum.</span>
            {varredura.truncado && (
              <span className="block mt-1 text-amber-700">
                ⚠ Resultado truncado: o teto de páginas foi atingido e parte dos achados
                não foi baixada. Aumente o limite ou restrinja a seleção.
              </span>
            )}
            {varredura.resultado.erros?.length > 0 && (
              <span className="block mt-1 text-amber-700">{varredura.resultado.erros.length} alvo(s) com erro.</span>
            )}
            {/* 05/12/2026: lido só em parte não é erro de busca. */}
            {varredura.resultado.incompletos?.length > 0 && (
              <span className="block mt-1 text-amber-700">
                {varredura.resultado.incompletos.length} alvo(s) lido(s) só em parte — o PNCP não
                respondeu para algumas compras ou vencedores; o que já estava gravado foi mantido.
              </span>
            )}
          </div>
        )}
        {varredura && !varredura.rodando && varredura.erro && (
          <div className="bg-red-50 border border-red-200 text-red-700 text-xs rounded-lg px-4 py-3">{varredura.erro}</div>
        )}
        {/* ADICIONADO em 10/11/2026: aviso quando o limite corta a listagem */}
        {corte.truncado && (
          <div className="bg-amber-50 border border-amber-200 text-amber-800 text-xs rounded-lg px-4 py-3">
            ⚠ Mostrando {corte.total.toLocaleString('pt-BR')} de {corte.total_sem_limite.toLocaleString('pt-BR')} achados — a lista e a exportação estão cortadas; filtre por UF, molécula ou cliente para ver o resto.
          </div>
        )}
      </div>

      {/* Resultado */}
      {loading && (
        <div className="flex items-center justify-center py-10 text-gray-400 text-sm gap-2">
          <RefreshCw size={16} className="animate-spin" /> Carregando cruzamentos…
        </div>
      )}
      {!loading && tabela.length === 0 && (
        <div className="bg-white rounded-xl shadow-sm p-8 text-center text-gray-400 text-sm">
          Nenhum cruzamento gravado ainda. Ajuste os filtros e clique em <strong>Varrer PNCP</strong>.
        </div>
      )}
      {!loading && tabela.length > 0 && (
        <div className="bg-white rounded-xl shadow-sm">
          <div className="px-6 py-4 border-b flex items-center justify-between">
            <h2 className="font-semibold text-gray-700">
              Cruzamentos — {tabela.length.toLocaleString('pt-BR')} achados
            </h2>
            <span className="text-xs text-gray-400">Clique numa linha para ver o detalhe e o link do PNCP</span>
          </div>
          <DataTable
            rows={tabela}
            columns={COLS}
            pageSize={50}
            exportNome="pncp_cruzamentos"
            exportPdf
            onRowClick={row => setAchado(row._raw)}
            colTipos={{
              PRECO_HOMOLOGADO: 'brl', VALOR_HOMOLOGADO: 'brl', QTD_HOMOLOGADA: 'qty',
            }}
            getRowClass={row => row.STATUS?.includes('Concorrente') ? 'bg-red-50' : ''}
          />
        </div>
      )}

      <AchadoModal achado={achado} onClose={() => setAchado(null)} />
    </div>
  )
}
