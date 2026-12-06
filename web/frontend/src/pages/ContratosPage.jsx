import { useEffect, useState, useMemo, useRef, lazy, Suspense } from 'react'
import api from '../api/client'
import DataTable from '../components/DataTable'
import ChipsBar from '../components/ChipsBar'
import { calcularChips, MAPA_CONSULTORES, filtrarPorConsultor } from '../utils/consultores'
import { useConsultor } from '../hooks/useConsultor'
import { usePersistedState } from '../hooks/usePersistedState'
import { norm, matchStr, normalizarRows, encontrarColuna } from '../utils/search'
import { RefreshCw, AlertTriangle, X, FileText, Package, DollarSign, TrendingUp, CheckSquare, Upload, Clock, Radar, ExternalLink, ShieldAlert, Bell, ClipboardList, CalendarClock, Zap, Compass } from 'lucide-react'
import { parseBRL, fmtBRL, fmtBRLM, toDate, hojeMeiaNoite, hojeISO } from '../utils/format'
import { useImportDate } from '../hooks/useImportDate'
// As seis abas do PNCP entravam no MESMO chunk da página de Contratos: 548 KB
// baixados por quem só queria ver a tabela de contratos, incluindo a SheetJS
// inteira que vinha pendurada na ProspeccaoTab. Renderizar com `tab === 'x' &&`
// evita MONTAR o componente, mas não evita BAIXAR o código — para isso é
// preciso importar sob demanda.
const PncpTab          = lazy(() => import('../components/PncpTab'))
const PncpNovidades    = lazy(() => import('../components/PncpNovidades'))
const RemeTab          = lazy(() => import('../components/RemeTab'))
const PcaTab           = lazy(() => import('../components/PcaTab'))
const OportunidadesTab = lazy(() => import('../components/OportunidadesTab'))
const ProspeccaoTab    = lazy(() => import('../components/ProspeccaoTab'))
import { getFlagsPncp, getFlagDetalhePncp, contarNovidades } from '../api/pncp'
import { flagDaLinha, celulaPncp, corPncp, olhoPncp, fmtDataPncp, diasAte, PNCP_STATUS, PNCP_CHIPS } from '../utils/pncp'
import { varrerItemPncp, varrerParesPncp, getStatusVarredura } from '../api/pncp'
import { getLicitacoesDoContrato } from '../api/mercado'
import EstoqueRS from '../components/EstoqueRS'
import { useRegrasOrgao } from '../hooks/useRegrasOrgao'
import { textoRegra } from '../utils/regras'

/* ═══════════════════════════════════════════════════════════════
   HELPERS
   ═══════════════════════════════════════════════════════════════ */

// parseBRL, fmtBRL, fmtBRLM importados de '../utils/format'
const fmtM = fmtBRLM

/* ═══════════════════════════════════════════════════════════════
   MODAL DE IMPORTAÇÃO DE CONTRATOS
   ═══════════════════════════════════════════════════════════════ */
function ImportModal({ onClose, onImported }) {
  const [file, setFile] = useState(null)
  const [anoMinimo, setAnoMinimo] = useState(2020)
  const [importing, setImporting] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')

  async function handleSubmit(e) {
    e.preventDefault()
    if (!file) return
    setImporting(true)
    setError('')
    setResult(null)
    try {
      const fd = new FormData()
      fd.append('file', file)
      const params = {}
      if (anoMinimo) params.ano_minimo = anoMinimo
      const res = await api.post('/importar/contratos', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
        params,
      })
      setResult(res.data)
      setTimeout(() => { onClose(); onImported?.() }, 1500)
    } catch (err) {
      setError(err.response?.data?.detail || String(err))
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md mx-4 p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-gray-800 flex items-center gap-2">
            <Upload size={20} className="text-brand-600" />
            Importar Contratos
          </h2>
          {!importing && (
            <button onClick={onClose} className="p-1 rounded hover:bg-gray-100">
              <X size={18} className="text-gray-400" />
            </button>
          )}
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <p className="text-sm text-gray-600">
            Selecione a planilha Excel (.xlsx) de contratos. Os dados serão processados e substituirão a base atual.
          </p>
          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1 uppercase tracking-wide">
              Importar a partir de qual ano?
            </label>
            <input
              type="number"
              value={anoMinimo}
              onChange={e => setAnoMinimo(parseInt(e.target.value) || 2020)}
              min={2000}
              max={2030}
              className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-400 outline-none"
            />
            <p className="text-[11px] text-gray-400 mt-1">Contratos com vigência anterior a este ano serão ignorados.</p>
          </div>
          <div className="border-2 border-dashed border-gray-300 rounded-xl p-6 text-center hover:border-brand-400 transition">
            <input
              type="file"
              accept=".xlsx,.xls"
              onChange={e => setFile(e.target.files[0])}
              className="w-full text-sm text-gray-600 file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-medium file:bg-brand-50 file:text-brand-700 hover:file:bg-brand-100"
              required
            />
          </div>

          {error && (
            <div className="bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg px-4 py-3 flex items-start gap-2">
              <AlertTriangle size={16} className="flex-shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {result && (
            <div className="bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm rounded-lg px-4 py-3 flex items-center gap-2">
              <CheckSquare size={16} />
              <span>{result.mensagem} ({result.registros} registros)</span>
            </div>
          )}

          <div className="flex gap-2 pt-2">
            <button type="submit" disabled={!file || importing}
              className="flex-1 px-4 py-2.5 bg-brand-600 hover:bg-brand-700 disabled:opacity-50 text-white font-medium rounded-lg transition text-sm">
              {importing ? 'Importando…' : 'Importar'}
            </button>
            <button type="button" onClick={onClose} disabled={importing}
              className="px-4 py-2.5 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition">
              Cancelar
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   MODAL DE VENDAS DO CONTRATO
   ═══════════════════════════════════════════════════════════════ */
/* Bloco PNCP dentro do modal do contrato.
   Responde: depois que ESTE contrato venceu, quem ficou com o novo?
   O botão busca só este princípio ativo neste órgão — uma consulta, segundos. */
function BlocoPncp({ contrato, flag: flagLeve, onAtualizado }) {
  const [buscando, setBuscando] = useState(false)
  const [erro, setErro] = useState('')
  // 10/11/2026: a lista de flags vem LEVE (sem `itens` nem `historico` — eram
  // 67 MB a cada abertura da aba). O cartão busca o detalhe da sua chave ao
  // abrir e sempre que a flag for recalculada (`data_varredura` muda).
  const [detalhe, setDetalhe] = useState(null)
  useEffect(() => {
    setDetalhe(null)
    if (!flagLeve?.chave) return undefined
    let vivo = true
    getFlagDetalhePncp(flagLeve.chave)
      .then(d => { if (vivo) setDetalhe(d) })
      .catch(() => { /* sem detalhe o cartão mostra só o resumo */ })
    return () => { vivo = false }
  }, [flagLeve?.chave, flagLeve?.data_varredura])
  const flag = detalhe ? { ...flagLeve, ...detalhe } : flagLeve
  const carregandoItens = !detalhe && (flagLeve?.itens_total > 0 || flagLeve?.historico_total > 0)

  const cnpj = contrato.CNPJ ?? ''
  const pa   = contrato.PRINCIPIO_ATIVO ?? contrato['PRINCIPIO ATIVO'] ?? contrato.PRINCIPIOATIVO ?? ''

  function buscar() {
    if (!cnpj || !pa) { setErro('Contrato sem CNPJ ou princípio ativo — não dá para consultar.'); return }
    setBuscando(true); setErro('')
    varrerItemPncp({ cnpj, principio_ativo: pa, dias: 730 })
      .then(r => { if (r.erro) setErro(r.erro); onAtualizado?.() })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setBuscando(false))
  }

  const botao = (
    <button onClick={buscar} disabled={buscando || !cnpj || !pa}
      title={cnpj && pa ? `Busca ${pa} restrita ao CNPJ ${cnpj}` : 'Contrato sem CNPJ ou princípio ativo'}
      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium
                 bg-white/70 border border-current/20 hover:bg-white transition disabled:opacity-50 shrink-0">
      <RefreshCw size={13} className={buscando ? 'animate-spin' : ''} />
      {buscando ? 'Buscando…' : flag ? 'Buscar de novo' : 'Buscar no PNCP'}
    </button>
  )

  if (!flag) {
    return (
      <div className="mb-4 rounded-lg border border-gray-200 bg-gray-50 px-4 py-3">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div>
            <p className="text-xs text-gray-500 flex items-center gap-2">
              <Radar size={14} /> Este item ainda não foi consultado no PNCP.
            </p>
            {/* Deixa explícito o par que será consultado: a busca é sempre pelo
                princípio ativo, restrita ao CNPJ do órgão deste contrato. */}
            {pa && cnpj ? (
              <p className="text-xs text-gray-600 mt-1">
                Buscar <strong>{pa}</strong> no CNPJ <strong>{cnpj}</strong>
              </p>
            ) : (
              <p className="text-xs text-red-600 mt-1">
                {!cnpj && !pa ? 'Contrato sem CNPJ e sem princípio ativo.'
                  : !cnpj ? 'Contrato sem CNPJ do órgão — não dá para restringir a busca.'
                  : 'Contrato sem princípio ativo — não há o que buscar.'}
              </p>
            )}
          </div>
          {botao}
        </div>
        {erro && <p className="text-xs text-red-600 mt-2">{erro}</p>}
      </div>
    )
  }

  const info = PNCP_STATUS[flag.status]
  const achouSucessor = flag.status === 'NOSSO' || flag.status === 'CONCORRENTE'
  const aberto = flag.status === 'ABERTO'
  const dias = aberto ? diasAte(flag.encerramento_proposta) : null
  return (
    <div className={`mb-4 rounded-lg border px-4 py-3 ${corPncp(flag.status)}`}>
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide flex items-center gap-1.5">
            <ShieldAlert size={13} /> Contrato novo — {info?.label ?? flag.status}
            {flag.apresentacao_divergente && (
              <span className="font-normal normal-case tracking-normal opacity-80">
                (~ outra apresentação)
              </span>
            )}
          </p>
          <p className="text-sm mt-1">
            {aberto
              ? <>
                  Disputa em andamento — propostas até{' '}
                  <strong>{fmtDataPncp(flag.encerramento_proposta)}</strong>
                  {dias !== null && (
                    <span className={dias <= 3 ? 'font-bold' : ''}>
                      {dias < 0 ? ' (prazo encerrado)'
                        : dias === 0 ? ' — ENCERRA HOJE'
                        : ` — faltam ${dias} dia(s)`}
                    </span>
                  )}
                  {flag.aberto_inferido && (
                    <span className="block text-xs opacity-80 mt-0.5">
                      Disputa deste princípio ativo no órgão; a apresentação exata não foi confirmada.
                    </span>
                  )}
                </>
              : achouSucessor
              ? <>Ficou com <strong>{flag.fornecedor}</strong>{flag.cnpj_fornecedor ? ` (${flag.cnpj_fornecedor})` : ''}
                  {flag.marca ? <> · marca <strong>{flag.marca}</strong></> : null}
                  {flag.fonte && flag.fonte !== 'PNCP'
                    ? <span className="block text-xs opacity-80 mt-0.5">Fonte: {flag.fonte} (Vencedores e preços)</span> : null}</>
              : flag.achados
                ? <>Nenhum item do PNCP casou com <strong>esta apresentação</strong>. Veja abaixo quem ganhou cada uma.</>
                : 'Nenhum contrato novo encontrado no PNCP para este princípio ativo.'}
          </p>

          {/* Sem sucessor, mostra o registro mais recente que conhecemos —
              ainda que anterior ao vencimento. É o contexto que sobra. */}
          {!achouSucessor && flag.ultimo_fornecedor && (
            <p className="text-xs mt-1.5 bg-white/50 rounded px-2 py-1 inline-block">
              Último registro conhecido:{' '}
              {flag.ultimo_status === 'NOSSO' ? '🟢 ' : flag.ultimo_status === 'CONCORRENTE' ? '🔴 ' : ''}
              <strong>{flag.ultimo_fornecedor}</strong>
              {flag.ultimo_marca ? ` (${flag.ultimo_marca})` : ''}
              {flag.ultimo_data ? ` em ${fmtDataPncp(flag.ultimo_data)}` : ''}
              {flag.ultimo_fonte && flag.ultimo_fonte !== 'PNCP' ? ` · ${flag.ultimo_fonte}` : ''}
              {flag.ultimo_preco ? ` · ${fmtBRL(flag.ultimo_preco)}` : ''}
              {flag.ultimo_descricao ? <span className="opacity-70"> — {flag.ultimo_descricao}</span> : null}
            </p>
          )}
          {!achouSucessor && !flag.ultimo_fornecedor && flag.data_varredura && (
            <p className="text-xs mt-1 opacity-70">
              Nada encontrado na última verificação
              {` (${String(flag.data_varredura).slice(0, 10).split('-').reverse().join('/')})`}.
            </p>
          )}
          {achouSucessor && flag.descricao_item && (
            <p className="text-xs mt-1">
              Item {flag.numero_item ? `nº ${flag.numero_item} ` : ''}casado:{' '}
              <strong>{flag.descricao_item}</strong>
              {flag.nivel_casamento === 'inferido' && (
                <span className="opacity-70"> — apresentação inferida, o PNCP não declarou a forma</span>
              )}
            </p>
          )}
          {/* Acendeu sem casar a apresentação. A regra é do Luiz: marcar mesmo
              assim, porque o órgão provavelmente trocou de apresentação (até
              por mudança da indústria) e é essa que vale daqui em diante. Mas
              a ressalva fica bem visível — e a lista de itens logo abaixo é a
              conferência. */}
          {achouSucessor && flag.apresentacao_divergente && (
            <p className="text-xs mt-1.5 bg-white/60 rounded px-2 py-1.5 border border-current/20">
              <strong>~ Pode ser outra apresentação.</strong> Nenhum item casou
              com a dose/forma do seu contrato — este é o contrato novo do órgão para
              <strong> {pa}</strong>, o mais recente com vencedor declarado. É sinal de que
              o órgão pode ter atualizado a apresentação. Confira na lista abaixo.
            </p>
          )}
          {/* Item mudo: o PNCP não descreveu o item, e a dose/forma vieram do
              OBJETO do edital. É afirmação mais fraca do que casar item a item
              — mesmo quando dose e forma batem — então a tela diz de onde veio. */}
          {achouSucessor && flag.casado_por_objeto && (
            <p className="text-xs mt-1 opacity-80">
              O PNCP não descreveu o item; a apresentação foi lida do{' '}
              <strong>objeto do edital</strong>
              {flag.objeto ? <>: “{String(flag.objeto).slice(0, 120)}”</> : '.'}
            </p>
          )}
          <p className="text-[11px] mt-1 opacity-70">
            Consultado: <strong>{pa}</strong> no CNPJ <strong>{cnpj}</strong>
          </p>
          <p className="text-xs mt-0.5 opacity-80">
            {flag.data_referencia ? `Considerando o que veio depois de ${fmtDataPncp(flag.data_referencia)}` : ''}
            {achouSucessor && [flag.tipo, flag.modalidade].filter(Boolean).length
              ? ` · ${[flag.tipo, flag.modalidade].filter(Boolean).join(' · ')}` : ''}
            {flag.preco_homologado ? ` · Homologado ${fmtBRL(flag.preco_homologado)}` : ''}
            {flag.data_publicacao && achouSucessor ? ` · Publicado ${fmtDataPncp(flag.data_publicacao)}` : ''}
            {flag.achados > 1 ? ` · ${flag.achados} registros` : ''}
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {(achouSucessor ? flag.link : flag.ultimo_link) && (
            <a href={achouSucessor ? flag.link : flag.ultimo_link} target="_blank" rel="noreferrer"
               className="inline-flex items-center gap-1.5 text-xs font-medium underline">
              <ExternalLink size={13} /> Ver no PNCP
            </a>
          )}
          {botao}
        </div>
      </div>

      {/* Item a item: um princípio ativo pode ter várias dosagens, cada uma
          com o seu vencedor. É o que permite julgar quando não casamos.
          Só os POSTERIORES ao fim do nosso contrato — o resto é histórico e
          tem a sua própria seção abaixo. */}
      {flag.itens?.length > 0 && (
        <div className="mt-3 border-t border-current/15 pt-2">
          <p className="text-[10px] font-semibold uppercase tracking-wide opacity-70 mb-1">
            Itens do contrato novo ({flag.itens.length})
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <tbody>
                {flag.itens.map((it, i) => (
                  <tr key={i} className="border-b border-current/10 last:border-0">
                    <td className="py-1 pr-3">{it.descricao || '—'}</td>
                    <td className="py-1 pr-3 whitespace-nowrap font-medium">
                      {it.status === 'NOSSO' ? '🟢 ' : it.status === 'CONCORRENTE' ? '🔴 ' : '🟡 '}
                      {it.fornecedor || 'sem vencedor divulgado'}
                      <MarcaFonte it={it} />
                    </td>
                    <td className="py-1 whitespace-nowrap text-right">
                      {it.preco_homologado ? fmtBRL(it.preco_homologado) : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {carregandoItens && (
        <p className="mt-3 text-[11px] opacity-70">Carregando itens e histórico…</p>
      )}

      <HistoricoDoOrgao flag={flag} />

      {erro && <p className="text-xs text-red-600 mt-2">{erro}</p>}
    </div>
  )
}

/* Marca e origem de um achado que não veio do PNCP (Vencedores e preços, 08/11/2026). */
function MarcaFonte({ it }) {
  if (!it?.marca && (!it?.fonte || it.fonte === 'PNCP')) return null
  return (
    <span className="block font-normal opacity-70">
      {it.marca ? `marca ${it.marca}` : ''}
      {it.marca && it.fonte && it.fonte !== 'PNCP' ? ' · ' : ''}
      {it.fonte && it.fonte !== 'PNCP' ? it.fonte : ''}
    </span>
  )
}

/**
 * Vencedores e preços da molécula no ESTADO do contrato (decisão do Luiz, 08/11/2026).
 * Duas listas: o mesmo cliente (a mesma regra do olho) e os outros compradores —
 * estaduais, municipais e federais — como referência de preço. Carrega só ao abrir.
 */
const ESFERA_ROTULO = { E: 'Estadual', M: 'Municipal', F: 'Federal' }

function ComprasNoEstado({ contrato }) {
  const [aberto, setAberto] = useState(false)
  const [dados, setDados] = useState(null)
  const [erro, setErro] = useState('')
  const cnpj = contrato.CNPJ ?? ''
  const pa = contrato.PRINCIPIO_ATIVO ?? contrato['PRINCIPIO ATIVO'] ?? contrato.PRINCIPIOATIVO ?? ''
  const uf = contrato.UF || contrato.UFCLIENTE || contrato.UF_CLIENTE || contrato.ESTADO || ''
  const orgao = contrato.ORGAO || contrato.ÓRGÃO || contrato.CLIENTE || ''
  if (!uf || !pa) return null

  function abrir() {
    setAberto(v => !v)
    if (dados || erro) return
    getLicitacoesDoContrato({ uf, principio_ativo: pa, cnpj, orgao })
      .then(setDados)
      .catch(e => setErro(e?.response?.data?.detail || 'Não foi possível carregar.'))
  }

  const tabela = (lista) => (
    <div className="overflow-x-auto">
      <table className="w-full text-[11px]">
        <tbody>
          {lista.map((it, i) => (
            <tr key={i} className="border-b border-gray-100 last:border-0">
              <td className="py-1 pr-3 whitespace-nowrap text-gray-500">{it.data ? fmtDataPncp(it.data) : '—'}</td>
              <td className="py-1 pr-3">
                {it.orgao}
                {it.esfera && it.esfera !== 'E' ? <span className="text-gray-400"> · {ESFERA_ROTULO[it.esfera] || it.esfera}</span> : null}
                {it.vigencia_fim ? (
                  <span className={`block ${it.vigencia_fim >= hojeISO() ? 'text-brand-700' : 'text-gray-400'}`}>
                    {it.vigencia_fim >= hojeISO() ? 'contrato vigente até' : 'contrato encerrado em'} {fmtDataPncp(it.vigencia_fim)}
                  </span>) : null}
              </td>
              <td className="py-1 pr-3 whitespace-nowrap font-medium">
                {it.nosso ? '🟢 ' : '🔴 '}{it.fornecedor}
                <span className="block font-normal text-gray-500">{it.marca ? `marca ${it.marca}` : ''}</span>
              </td>
              <td className="py-1 pr-3">{it.descricao}</td>
              <td className="py-1 whitespace-nowrap text-right">
                {it.preco ? fmtBRL(it.preco) : ''}
                <span className="block text-gray-400">{it.quantidade ? `${Number(it.quantidade).toLocaleString('pt-BR')} ${it.unidade || ''}` : ''}</span>
                {it.quantidade_consumida != null && it.quantidade ? (
                  <span className="block text-gray-400" title="Quanto da ata já foi consumido (SES-RS)">
                    consumido {Number(it.quantidade_consumida).toLocaleString('pt-BR')} ({Math.round(100 * it.quantidade_consumida / it.quantidade)}%)
                  </span>) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )

  return (
    <div className="mb-4 rounded-lg border border-gray-200 px-4 py-3">
      <button type="button" onClick={abrir}
        className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-gray-600 hover:text-gray-900">
        <DollarSign size={13} /> Vencedores e preços de {pa} em {uf}
        <span className="font-normal normal-case tracking-normal text-gray-400">— desde 2025, com marca e contratos federais vigentes</span>
        <span aria-hidden>{aberto ? '▾' : '▸'}</span>
      </button>
      {aberto && (
        <div className="mt-2 space-y-3">
          {erro && <p className="text-xs text-red-600">{erro}</p>}
          {!dados && !erro && <p className="text-xs text-gray-400">Carregando…</p>}
          {dados && (
            <>
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-wide text-gray-500 mb-1">
                  Mesmo cliente ({dados.cliente.length})
                </p>
                {dados.cliente.length ? tabela(dados.cliente)
                  : <p className="text-xs text-gray-400">Nenhuma compra deste cliente nas fontes de Vencedores e preços (não quer dizer que não houve — veja a situação de cada estado na aba Mercado).</p>}
              </div>
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-wide text-gray-500 mb-1">
                  Outros compradores no estado ({dados.outros.length}{dados.total_estado > dados.cliente.length + dados.outros.length ? ` dos ${dados.total_estado} mais recentes` : ''})
                </p>
                {dados.outros.length ? tabela(dados.outros) : <p className="text-xs text-gray-400">Nenhuma.</p>}
              </div>
              {String(uf).toUpperCase() === 'RS' && <EstoqueRS principioAtivo={pa} />}
            </>
          )}
        </div>
      )}
    </div>
  )
}

/**
 * Histórico do órgão — o que o órgão comprou ANTES do fim do nosso contrato.
 *
 * Não é sucessão: nada aqui responde "quem ficou com o contrato novo". É o
 * passado daquele órgão naquela molécula, e até 11/09/2026 estava INVISÍVEL —
 * 5.349 registros, 2.649 deles com preço homologado. Para vender, é o que
 * responde duas perguntas que a sucessão não responde: quem é o concorrente
 * instalado aqui, e por quanto ele entrou.
 *
 * Fica recolhido por padrão porque costuma ser longo (há alvos com 63 itens) e
 * não é a resposta principal do cartão — mas o número no título mostra que
 * existe, em vez de deixar o dado escondido.
 */
function HistoricoDoOrgao({ flag }) {
  const [aberto, setAberto] = useState(false)
  const lista = flag?.historico ?? []
  if (!lista.length) return null
  const total = flag.historico_total ?? lista.length
  const cortado = total > lista.length

  return (
    <div className="mt-3 border-t border-current/15 pt-2">
      <button
        type="button"
        onClick={() => setAberto(v => !v)}
        className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide opacity-70 hover:opacity-100"
      >
        <Clock size={12} />
        Histórico do órgão ({total})
        <span className="font-normal normal-case tracking-normal opacity-80">
          — antes do fim do seu contrato
        </span>
        <span aria-hidden>{aberto ? '▾' : '▸'}</span>
      </button>

      {aberto && (
        <div className="mt-1.5">
          <p className="text-[11px] opacity-75 mb-1.5">
            Não é sucessão — é o que este órgão já comprou desta molécula.
            Serve para saber <strong>quem é o concorrente instalado</strong> e{' '}
            <strong>por quanto ele entrou</strong>.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <tbody>
                {lista.map((it, i) => (
                  <tr key={i} className="border-b border-current/10 last:border-0">
                    <td className="py-1 pr-3 whitespace-nowrap opacity-80">
                      {it.data_publicacao ? fmtDataPncp(it.data_publicacao) : '—'}
                    </td>
                    <td className="py-1 pr-3 whitespace-nowrap font-medium">
                      {it.status === 'NOSSO' ? '🟢 ' : it.status === 'CONCORRENTE' ? '🔴 ' : '🟡 '}
                      {it.fornecedor || 'sem vencedor divulgado'}
                      <MarcaFonte it={it} />
                    </td>
                    <td className="py-1 pr-3">{it.descricao || '—'}</td>
                    <td className="py-1 pr-3 whitespace-nowrap text-right">
                      {it.preco_homologado ? fmtBRL(it.preco_homologado) : ''}
                    </td>
                    <td className="py-1 whitespace-nowrap text-right">
                      {it.link && (
                        <a href={it.link} target="_blank" rel="noreferrer"
                           className="inline-flex items-center gap-1 underline opacity-80 hover:opacity-100">
                          <ExternalLink size={11} /> PNCP
                        </a>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {/* "Não vi" nunca é "não existe": se cortou, avisa. */}
          {cortado && (
            <p className="text-[11px] mt-1.5 text-amber-700">
              Mostrando os {lista.length} mais recentes de {total}. Os mais antigos
              não estão nesta lista.
            </p>
          )}
        </div>
      )}
    </div>
  )
}

function ContratoModal({ contrato, onClose, flagsPncp = {}, recarregarFlags }) {
  const [vendas, setVendas] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]   = useState('')

  useEffect(() => {
    const nro    = contrato['Nº CONTRATO'] || contrato.CONTRATO || contrato.NUMEROCONTRATO || ''
    const orgao  = contrato.ORGAO || contrato.ÓRGÃO || contrato.CLIENTE || ''
    const uf     = contrato.UF || contrato.UFCLIENTE || contrato.UF_CLIENTE || contrato.ESTADO || ''
    if (!nro) { setLoading(false); return }
    api.get('/vendas/busca', { params: { termo: nro, cliente: orgao, uf } })
      .then(r => setVendas(normalizarRows(r.data.vendas ?? [])))
      .catch(e => setError(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }, [contrato])

  const titulo = contrato['Nº CONTRATO'] || contrato.CONTRATO || contrato.NUMEROCONTRATO || '—'
  const orgao  = contrato.ORGAO || contrato.ÓRGÃO || contrato.CLIENTE || '—'

  const colsVendas = vendas?.length > 0 ? Object.keys(vendas[0]) : []

  const flagPncp = flagDaLinha(
    flagsPncp,
    contrato.CNPJ,
    contrato.PRINCIPIO_ATIVO ?? contrato['PRINCIPIO ATIVO'] ?? contrato.PRINCIPIOATIVO,
    contrato.DESCRICAO,
  )

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-5xl max-h-[90vh] flex flex-col">
        <div className="flex items-start justify-between px-6 py-4 border-b">
          <div>
            <p className="text-xs font-semibold text-gray-400 uppercase tracking-wide">Contrato</p>
            <h2 className="text-lg font-bold text-gray-900 mt-0.5">{titulo}</h2>
            <p className="text-sm text-gray-500">{orgao}</p>
          </div>
          <button onClick={onClose}
            className="p-1.5 rounded-lg text-gray-400 hover:bg-gray-100 hover:text-gray-600 transition">
            <X size={20} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-6">
          <BlocoPncp contrato={contrato} flag={flagPncp} onAtualizado={recarregarFlags} />
          <ComprasNoEstado contrato={contrato} />
          {loading && (
            <div className="flex items-center justify-center py-12 text-gray-400 text-sm gap-2">
              <RefreshCw size={16} className="animate-spin" /> Carregando vendas…
            </div>
          )}
          {error && (
            <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
              <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{error}</p>
            </div>
          )}
          {!loading && !error && vendas?.length === 0 && (
            <div className="text-center text-gray-400 text-sm py-12">Nenhuma venda encontrada para este contrato.</div>
          )}
          {!loading && !error && vendas?.length > 0 && (
            <>
              {(() => {
                const totalValor = vendas.reduce((acc, v) => {
                  return acc + (parseBRL(v.VALOR_TOTAL || v.valor_total || '0') || 0)
                }, 0)
                return (
                  <div className="grid grid-cols-2 gap-4 mb-4">
                    <div className="bg-brand-50 rounded-lg p-3">
                      <p className="text-xs text-gray-500">Total de Vendas</p>
                      <p className="text-lg font-bold text-brand-700">{vendas.length} registro(s)</p>
                    </div>
                    <div className="bg-emerald-50 rounded-lg p-3">
                      <p className="text-xs text-gray-500">Valor Total</p>
                      <p className="text-lg font-bold text-emerald-700">{fmtBRL(totalValor)}</p>
                    </div>
                  </div>
                )
              })()}
              <DataTable rows={vendas} columns={colsVendas} pageSize={25} exportNome={`vendas_contrato_${titulo}`} />
            </>
          )}
        </div>
      </div>
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   ABA SALDO POR PRODUTO
   ═══════════════════════════════════════════════════════════════ */
function TabSaldoProduto() {
  const [filtros, setFiltros] = useState({ uf: '', lab: '' })
  const [data, setData]   = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  function buscar() {
    setLoading(true); setError('')
    const params = {}
    if (filtros.uf)  params.uf  = filtros.uf
    if (filtros.lab) params.lab = filtros.lab
    api.get('/contratos/saldo_produto', { params })
      .then(r => setData(normalizarRows(r.data.dados ?? r.data)))
      .catch(e => setError(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }

  function setF(k, v) { setFiltros(f => ({ ...f, [k]: v })) }

  const rows = data ?? []
  const cols = rows.length > 0 ? Object.keys(rows[0]) : []

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
        <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">Filtros</p>
        <div className="flex flex-wrap gap-4 items-end">
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">UF</label>
            <input value={filtros.uf} onChange={e => setF('uf', e.target.value)} placeholder="Ex: SP ou nome consultor"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-36 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Laboratório</label>
            <input value={filtros.lab} onChange={e => setF('lab', e.target.value)} placeholder="Contém…"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-48 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <button onClick={buscar} disabled={loading}
            className="flex items-center gap-2 px-5 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
            {loading ? 'Gerando…' : 'Gerar Relatório'}
          </button>
        </div>
      </div>
      {error && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{error}</p>
        </div>
      )}
      {data !== null && !error && rows.length === 0 && (
        <div className="bg-white rounded-xl shadow-sm p-8 text-center text-gray-400 text-sm">Nenhum dado encontrado.</div>
      )}
      {rows.length > 0 && (
        <div className="bg-white rounded-xl shadow-sm">
          <div className="px-6 py-4 border-b">
            <h2 className="font-semibold text-gray-700">Saldo por Produto — {rows.length.toLocaleString('pt-BR')} itens</h2>
          </div>
          <DataTable rows={rows} columns={cols} pageSize={50} exportNome="saldo_por_produto" />
        </div>
      )}
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   ABA PRINCIPAL CONTRATOS
   ═══════════════════════════════════════════════════════════════ */
const FILTROS_VAZIOS = {
  uf: '', lab: '', produto: '', principio_ativo: '', cliente: '', doc: '',
  mes: '', ano: '', vigencia: 'SIM',
}
const FILTROS_LIMPAR = {
  uf: '', lab: '', produto: '', principio_ativo: '', cliente: '', doc: '',
  mes: '', ano: '', vigencia: 'SIM',
}

/* Colunas que ficam visíveis no Modo Visita — a tela que dá para virar para o
   cliente do outro lado da mesa. O critério é o inverso do normal: em vez de
   escolher o que esconder, listamos o que pode aparecer, para que uma coluna
   nova criada no futuro nasça oculta em vez de nascer exposta.

   Fora da lista, de propósito: VL_TOTAL, FATURADO e TAXA_CONVERSAO — valor
   contratado, quanto já faturamos e a taxa de conversão são números internos. */
const VISITA_COLS = [
  'Nº CONTRATO', 'CONTRATO', 'NUMEROCONTRATO',
  'ORGAO', 'UF', 'UF_CLIENTE', 'UFCLIENTE',
  'LABORATORIO', 'PRODUTO', 'DESCRICAO',
  'PRINCIPIO_ATIVO', 'PRINCIPIO ATIVO', 'PRINCIPIOATIVO',
  'COMPRADOR', 'COMPONENTE', 'RESPONSABILIDADE', 'ONCOLOGIA',
  'QTD_CONTRATADA', 'QTD CONTRATADA', 'SALDO',
  'MODALIDADE', 'DATAVENCIMENTO', 'VIGENCIA', 'STATUS',
]

/* Varre no PNCP todos os contratos que estão na tela.
   Trabalha sobre as linhas já filtradas, agrupadas em pares únicos
   (CNPJ do órgão × princípio ativo) — 200 linhas de um mesmo órgão viram
   poucas consultas, não duzentas. */
function BarraVarreduraTela({ rows, recarregarFlags }) {
  const [varredura, setVarredura] = useState(null)
  const [erro, setErro] = useState('')
  const [refazer, setRefazer] = useState(false)
  const timerRef = useRef(null)

  useEffect(() => () => clearInterval(timerRef.current), [])

  const { pares, pendentes } = useMemo(() => {
    const vistos = new Map()
    const semFlag = new Map()
    for (const r of rows) {
      const cnpj = String(r.CNPJ ?? '').trim()
      const pa = String(r.PRINCIPIO_ATIVO ?? r['PRINCIPIO ATIVO'] ?? r.PRINCIPIOATIVO ?? '').trim()
      if (!cnpj || !pa) continue
      const k = `${cnpj}|${pa}`
      if (!vistos.has(k)) vistos.set(k, { cnpj, principio_ativo: pa })
      // "Pendente" = nenhuma linha daquele par foi consultada ainda.
      if (!r._pncp && !semFlag.has(k)) semFlag.set(k, { cnpj, principio_ativo: pa })
    }
    return { pares: [...vistos.values()], pendentes: [...semFlag.values()] }
  }, [rows])

  const alvo = refazer ? pares : pendentes
  const rodando = !!varredura?.rodando

  function iniciar() {
    if (!alvo.length) return
    setErro('')
    varrerParesPncp(alvo)
      .then(() => {
        setVarredura({ rodando: true, mensagem: 'Iniciando…', atual: 0, total: alvo.length })
        clearInterval(timerRef.current)
        timerRef.current = setInterval(async () => {
          try {
            const st = await getStatusVarredura()
            setVarredura(st)
            if (!st.rodando) { clearInterval(timerRef.current); recarregarFlags?.() }
          } catch { clearInterval(timerRef.current) }
        }, 2000)
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
  }

  if (!pares.length) return null
  const pct = varredura?.total ? Math.round((varredura.atual / varredura.total) * 100) : 0

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 px-5 py-3">
      <div className="flex items-center gap-3 flex-wrap">
        <Radar size={15} className="text-brand-600" />
        <p className="text-xs text-gray-600">
          <strong>{pares.length.toLocaleString('pt-BR')}</strong> combinação(ões) de órgão × princípio
          ativo nesta tela
          {pendentes.length > 0
            ? <> · <strong>{pendentes.length.toLocaleString('pt-BR')}</strong> ainda não consultada(s)</>
            : ' · todas já consultadas'}
        </p>

        {pendentes.length === 0 && (
          <label className="flex items-center gap-1.5 text-xs text-gray-500">
            <input type="checkbox" checked={refazer} onChange={e => setRefazer(e.target.checked)}
              className="rounded" />
            Refazer as já consultadas
          </label>
        )}

        <button onClick={iniciar} disabled={rodando || !alvo.length}
          title={`Busca no PNCP o princípio ativo de cada linha, restrito ao CNPJ do órgão`}
          className="ml-auto flex items-center gap-2 px-4 py-1.5 bg-brand-600 hover:bg-brand-700
                     text-white text-xs font-medium rounded-lg transition disabled:opacity-50">
          <RefreshCw size={13} className={rodando ? 'animate-spin' : ''} />
          {rodando ? 'Buscando…' : `Buscar no PNCP (${alvo.length.toLocaleString('pt-BR')})`}
        </button>
      </div>

      {alvo.length > 60 && !rodando && (
        <p className="text-[11px] text-amber-700 mt-1.5">
          São {alvo.length.toLocaleString('pt-BR')} consultas ao PNCP — pode levar vários minutos.
          Filtrar por UF ou laboratório antes deixa a busca mais rápida.
        </p>
      )}

      {rodando && (
        <div className="mt-2 space-y-1">
          <div className="flex justify-between text-[11px] text-gray-500">
            <span className="truncate">{varredura.mensagem}</span>
            <span>{varredura.atual}/{varredura.total || '?'}</span>
          </div>
          <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
            <div className="h-full bg-brand-600 transition-all" style={{ width: `${pct}%` }} />
          </div>
        </div>
      )}

      {/* 13/11/2026: falha da rodada aparecia como "Concluída — undefined alvo(s)". */}
      {varredura && !rodando && varredura.erro && (
        <p className="text-[11px] text-red-600 mt-1.5 font-medium">⚠ A varredura falhou: {varredura.erro}</p>
      )}
      {varredura && !rodando && varredura.resultado && !varredura.erro && (
        <div className="text-[11px] text-emerald-700 mt-1.5 leading-relaxed">
          {/* ACHADO do PNCP e LINHA da tela são unidades diferentes. Dizer
              "294 com concorrente" ao lado de um KPI que diz "3" fez o Luiz
              procurar em 11/09/2026 uma coisa que não existia daquele jeito.
              Agora cada número vem com a sua unidade e o motivo da diferença. */}
          Concluída — {(() => {
            const r = varredura.resultado
            const hist = (r.concorrentes ?? 0) - (r.concorrentes_posteriores ?? 0)
            return (<>
              {r.alvos} alvo(s) consultado(s) · <strong>{r.achados} registro(s)</strong> do PNCP.
              {r.erros?.length > 0 && (
                <span className="block mt-0.5 text-red-700 font-medium">
                  ⚠ {r.erros.length} alvo(s) com erro de busca — não foram consultados de
                  verdade; rode de novo para eles.
                </span>
              )}
              {/* 05/12/2026: lido só em parte não é erro de busca. */}
              {r.incompletos?.length > 0 && (
                <span className="block mt-0.5 text-amber-700">
                  ⚠ {r.incompletos.length} alvo(s) lido(s) só em parte — o PNCP não respondeu
                  para algumas compras ou vencedores; o que já estava gravado foi mantido.
                </span>
              )}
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
        </div>
      )}
      {erro && <p className="text-[11px] text-red-600 mt-1.5">{erro}</p>}
    </div>
  )
}

function TabContratos({ flagsPncp = {}, recarregarFlags }) {
  const { consultor: consultorSalvo, mapaCarregado } = useConsultor()
  const [allRows, setAllRows] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState('')
  const [loaded, setLoaded]   = useState(false)
  // Aviso do painel de Regras (11/11/2026): coluna REGRA ao lado do órgão.
  // As regras chegam por outra chamada, então a coluna é preenchida quando as
  // duas coisas (contratos e regras) estiverem na mão. `_regras` na lista
  // marca com qual conjunto de regras ela foi anotada — sem isso o efeito
  // rodaria para sempre. Um órgão se repete em centenas de contratos: a
  // resposta por (CNPJ, nome, UF) é guardada num Map.
  const regrasOrgao = useRegrasOrgao()
  useEffect(() => {
    if (!regrasOrgao.length || !allRows.length || allRows._regras === regrasOrgao) return
    const memo = new Map()
    const anotadas = allRows.map(r => {
      const o = { cnpj: r.CNPJ, orgao: r.ORGAO || r['ÓRGÃO'] || r.CLIENTE, uf: r.UF_CLIENTE || r.UFCLIENTE || r.UF }
      const k = o.cnpj + '|' + o.orgao + '|' + o.uf
      if (!memo.has(k)) memo.set(k, textoRegra(regrasOrgao, o))
      return { ...r, REGRA: memo.get(k) }
    })
    anotadas._regras = regrasOrgao
    setAllRows(anotadas)
  }, [regrasOrgao, allRows])
  // Persistidos: a última busca feita continua na tela ao trocar de aba ou
  // logar de novo, igual à Auditoria.
  const [filtros, setFiltros] = usePersistedState('contratos_filtros', FILTROS_VAZIOS)
  const [filtrosApp, setFiltrosApp] = usePersistedState('contratos_filtros_app', FILTROS_VAZIOS)
  const [modalContrato, setModalContrato] = useState(null)
  const [showImport, setShowImport]       = useState(false)
  const { data: dataImportContratos, refresh: refreshImportDate } = useImportDate('contratos')
  const [modoVisita, setModoVisita] = useState(false)
  const [chipConsultor, setChipConsultor] = usePersistedState('contratos_chip_consultor', '')
  const [chipUF, setChipUF]               = usePersistedState('contratos_chip_uf', '')
  // Situação do PNCP escolhida na barra da tabela ('' = todas). Guardada como
  // COR do olho — é a mesma classificação que o olho da linha usa.
  const [chipOlho, setChipOlho]           = usePersistedState('contratos_chip_olho', '')

  // Todos os filtros são server-side: evita carregar 40k contratos vencidos,
  // mas permite buscar qualquer contrato pelo lab/produto/doc mesmo sem vigência
  function carregar(f) {
    const filtrosBusca = f ?? filtros
    setLoading(true); setError('')
    const params = { page_size: 20000 }
    if (filtrosBusca.vigencia)  params.vigencia = filtrosBusca.vigencia
    if (filtrosBusca.lab)       params.lab       = filtrosBusca.lab.trim()
    if (filtrosBusca.produto)   params.produto   = filtrosBusca.produto.trim()
    if (filtrosBusca.principio_ativo) params.principio_ativo = filtrosBusca.principio_ativo.trim()
    if (filtrosBusca.cliente)   params.cliente   = filtrosBusca.cliente.trim()
    if (filtrosBusca.doc)       params.doc       = filtrosBusca.doc.trim()
    if (filtrosBusca.uf)        params.uf        = filtrosBusca.uf.trim()
    if (filtrosBusca.ano)       params.ano       = filtrosBusca.ano
    if (filtrosBusca.mes)       params.mes       = filtrosBusca.mes
    // Aplica o consultor global como filtro base, se houver
    if (consultorSalvo)         params.consultor = consultorSalvo
    api.get('/contratos/', { params })
      .then(r => {
        const raw = r.data.contratos ?? r.data ?? []
        setAllRows(normalizarRows(raw))
        setLoaded(true)
      })
      .catch(e => setError(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }

  // Restaura a última busca aplicada (filtrosApp), não uma busca em branco —
  // é o que faz a tela voltar exatamente como estava ao trocar de aba/logar.
  useEffect(() => { carregar(filtrosApp) }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function setF(k, v) { setFiltros(f => ({ ...f, [k]: v })) }

  function aplicar(e) {
    e.preventDefault()
    carregar(filtros)          // sempre re-busca no servidor com todos os filtros
    setFiltrosApp({ ...filtros })
    // chipConsultor/chipUF NÃO são zerados aqui: aplicar outros filtros
    // (produto, laboratório, etc.) deve combinar com o chip já selecionado,
    // não descartá-lo — rowsFiltrados já aplica os chips por cima do
    // resultado do servidor.
  }

  function limpar() {
    setFiltros(FILTROS_LIMPAR)
    setFiltrosApp(FILTROS_LIMPAR)
    setChipConsultor('')
    setChipUF('')
    setChipOlho('')
    carregar(FILTROS_LIMPAR)
  }

  function clicarConsultor(nome) {
    if (chipConsultor === nome) { setChipConsultor(''); setChipUF('') }
    else { setChipConsultor(nome); setChipUF('') }
  }
  function clicarUF(uf) {
    if (chipUF === uf) { setChipUF(''); setChipConsultor('') }
    else { setChipUF(uf); setChipConsultor('') }
  }

  /* ─── Filtros client-side: apenas chips de consultor/UF ──── */
  // Todos os outros filtros são aplicados no servidor via carregar()
  const rowsFiltrados = useMemo(() => {
    if (!allRows.length) return []
    let r = allRows
    if (!chipConsultor && !chipUF) return r
    const row0 = allRows[0]
    const colUF = encontrarColuna(row0, ['UF','UFCLIENTE','UF_CLIENTE','ESTADO'])
    const colCli = encontrarColuna(row0, ['ORGAO','ORGÃO','ÓRGÃO','CLIENTE'])
    if (chipConsultor && colUF) {
      r = filtrarPorConsultor(r, chipConsultor, colUF, colCli)
    }
    if (chipUF && colUF) {
      r = r.filter(row => String(row[colUF] ?? '').toUpperCase() === chipUF.toUpperCase())
    }
    return r
    // `mapaCarregado`: filtrar por consultor também depende do mapa. Sem ele,
    // `filtrarPorConsultor` não reconhece dono nenhum e devolveria lista vazia.
  }, [allRows, chipConsultor, chipUF, mapaCarregado])

  /* ─── Olho do PNCP por linha ─────────────────────────────
     A chave é (CNPJ do órgão, princípio ativo) — a mesma usada na varredura.
     Um contrato pode ter o item de outra marca; o que importa é a molécula.
     A coluna PNCP fica só no export; na tela quem informa é a cor do olho. */
  const rowsComPncp = useMemo(() => {
    if (!rowsFiltrados.length) return rowsFiltrados
    return rowsFiltrados.map(r => {
      const flag = flagDaLinha(
        flagsPncp,
        r.CNPJ,
        r.PRINCIPIO_ATIVO ?? r['PRINCIPIO ATIVO'] ?? r.PRINCIPIOATIVO,
        r.DESCRICAO,
      )
      return { ...r, PNCP: celulaPncp(flag), _pncp: flag ?? null }
    })
  }, [rowsFiltrados, flagsPncp])

  const totalConcorrentes = useMemo(
    () => rowsComPncp.filter(r => r._pncp?.status === 'CONCORRENTE').length,
    [rowsComPncp],
  )
  const totalAbertos = useMemo(
    () => rowsComPncp.filter(r => r._pncp?.status === 'ABERTO').length,
    [rowsComPncp],
  )

  /* ─── Chips de situação do PNCP: legenda e filtro ao mesmo tempo ───
     A cor vem de `olhoPncp`, a MESMA função que pinta o olho da linha —
     assim chip e olho não têm como discordar. Chip sem nenhuma linha
     continua aparecendo (zerado): sumir daria a impressão de que aquela
     situação não existe, quando o certo é dizer que ela está vazia. */
  const chipsOlho = useMemo(() => {
    const cont = {}
    for (const r of rowsComPncp) {
      const c = olhoPncp(r._pncp)?.cor ?? 'cinza'
      cont[c] = (cont[c] ?? 0) + 1
    }
    return PNCP_CHIPS.map(c => ({ ...c, qtd: cont[c.key] ?? 0 }))
  }, [rowsComPncp])

  const rowsVisiveis = useMemo(() => {
    if (!chipOlho) return rowsComPncp
    return rowsComPncp.filter(r => (olhoPncp(r._pncp)?.cor ?? 'cinza') === chipOlho)
  }, [rowsComPncp, chipOlho])

  /* ─── Cor de linha por vencimento ──────────────────────── */
  const getRowClass = useMemo(() => {
    if (!allRows.length) return null
    const row0 = allRows[0]
    const colVig = encontrarColuna(row0, [
      'VIGENCIA','VIGÊNCIA','DATAVENCIMENTO','VIGENCIA DO CONTRATO','DATA FIM','VALIDADE',
    ])
    if (!colVig) return null
    // Meia-noite LOCAL nos dois lados. Antes: `Date.now()` (com a hora) contra
    // uma data parseada como UTC — o contrato que vence HOJE já aparecia
    // vermelho (vencido) e o alerta de 30 dias disparava um dia adiantado.
    const hoje = hojeMeiaNoite().getTime()
    return (row) => {
      try {
        const v = String(row[colVig] ?? '')
        if (!v || v === '' || v === 'nan') return ''
        const d = toDate(v)
        if (!d || isNaN(d.getTime())) return ''
        const dias = Math.round((d.getTime() - hoje) / 86400000)
        if (dias < 0) return 'bg-red-50'
        if (dias <= 30) return 'bg-amber-50 border-l-4 border-amber-400'
      } catch { return '' }
      return ''
    }
  }, [allRows])

  /* ─── Colunas ordenadas ──────────────────────────────────── */
  const cols = useMemo(() => {
    if (!allRows.length) return []
    // Os nomes vêm da tabela `contratos`, em snake_case, e são normalizados
    // para MAIÚSCULA mantendo o underscore (VL_TOTAL, e não VLTOTAL). As duas
    // grafias ficam na lista porque a origem dos dados varia entre a carga do
    // SQL e a planilha importada — e um nome que não casa simplesmente cai
    // para o fim da tabela em vez de ficar onde deveria.
    const priority = ['Nº CONTRATO','CONTRATO','NUMEROCONTRATO','ORGAO','REGRA',
                      'UF','UF_CLIENTE','UFCLIENTE',
                      'LABORATORIO','PRODUTO','DESCRICAO',
                      'PRINCIPIO_ATIVO','PRINCIPIO ATIVO','PRINCIPIOATIVO',
                      'COMPRADOR','COMPONENTE','RESPONSABILIDADE','ONCOLOGIA',
                      'QTD_CONTRATADA','QTD CONTRATADA','SALDO',
                      'MODALIDADE','DATAVENCIMENTO','VIGENCIA','STATUS',
                      'VL_TOTAL','VLTOTAL','FATURADO',
                      'TAXA_CONVERSAO','TAXACONVERSAO']
    // RESP_NIVEL é metadado da classificação (exato/inferido/ambíguo) e vive
    // no tooltip da coluna RESPONSABILIDADE — não vira coluna própria.
    const all = Object.keys(allRows[0]).filter(c => c !== 'RESP_NIVEL')
    const p = priority.filter(c => all.includes(c))
    const ordered = [...p, ...all.filter(c => !p.includes(c))]
    if (modoVisita) return ordered.filter(c => VISITA_COLS.includes(c))
    return ordered
  }, [allRows, modoVisita])

  /* ─── Chips dos dados filtrados ────────────────────────────
     `mapaCarregado` na lista de dependências não é decoração: `calcularChips`
     descobre o dono de cada linha lendo MAPA_CONSULTORES, que é preenchido por
     uma chamada assíncrona à API. Quando os contratos chegavam ANTES do mapa, o
     cálculo rodava com o mapa vazio, nenhuma linha tinha dono e a faixa de
     consultores simplesmente sumia — e como as dependências não incluíam o
     mapa, nunca recalculava. Era o bug do "some e só volta com F5". */
  const chips = useMemo(() => {
    if (!rowsFiltrados.length || !allRows.length) return { consultores: [], ufs: [] }
    const colUF = encontrarColuna(allRows[0], ['UF','UFCLIENTE','UF_CLIENTE','ESTADO']) || Object.keys(allRows[0])[0]
    const colVL = encontrarColuna(allRows[0], ['VLTOTAL','VALORTOTAL','VALOR'])
    const colCli = encontrarColuna(allRows[0], ['ORGAO','ORGÃO','ÓRGÃO','CLIENTE'])
    return calcularChips(rowsFiltrados, colUF, colVL, colCli)
  }, [rowsFiltrados, allRows, mapaCarregado])

  /* ─── Stats do header ────────────────────────────────────── */
  const stats = useMemo(() => {
    if (!rowsFiltrados.length || !allRows.length) return null
    const total = rowsFiltrados.length
    const row0 = allRows[0]
    const colVL = encontrarColuna(row0, ['VLTOTAL','VALORTOTAL','VALOR']) || 'VLTOTAL'
    const colFat = encontrarColuna(row0, ['FATURADO','FATURADOTOTAL']) || 'FATURADO'
    const colConv = encontrarColuna(row0, ['TAXACONVERSAO','TAXA DE CONVERSAO','CONVERSAO'])
    const vlTotal = rowsFiltrados.reduce((acc, r) => acc + (parseBRL(r[colVL]) || 0), 0)
    const fatTotal = colFat && rowsFiltrados[0][colFat] !== undefined
      ? rowsFiltrados.reduce((acc, r) => acc + (parseBRL(r[colFat]) || 0), 0)
      : 0
    let convMedia = 0
    if (colConv) {
      const vals = rowsFiltrados.map(r => {
        const v = String(r[colConv] ?? '0').replace('%', '').replace(',', '.')
        return parseFloat(v) || 0
      }).filter(v => v > 0)
      if (vals.length) convMedia = vals.reduce((a, b) => a + b, 0) / vals.length
    }
    return { total, vlTotal, fatTotal, convMedia }
  }, [rowsFiltrados, allRows])

  const numAtivos = Object.entries(filtrosApp).filter(([k, v]) => Boolean(v)).length
    + (chipConsultor ? 1 : 0) + (chipUF ? 1 : 0)

  return (
    <div className="space-y-5">
      {error && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{error}</p>
        </div>
      )}

      {/* Stats */}
      {loaded && stats && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          {[
            { label: 'Contratos',  value: stats.total.toLocaleString('pt-BR'), icon: FileText,    color: 'bg-brand-600' },
            { label: 'VL Total',   value: fmtM(stats.vlTotal),                 icon: DollarSign,  color: 'bg-violet-500' },
            { label: 'Faturado',   value: fmtM(stats.fatTotal),                icon: CheckSquare, color: 'bg-emerald-500' },
            { label: 'Conversão',  value: stats.convMedia.toFixed(1) + '%',    icon: TrendingUp,  color: 'bg-amber-500' },
          ].map(({ label, value, icon: Icon, color }) => (
            <div key={label} className="bg-white rounded-xl shadow-sm p-4 flex items-center gap-3">
              <div className={`p-2 rounded-lg ${color}`}><Icon size={16} className="text-white" /></div>
              <div>
                <p className="text-xs text-gray-500">{label}</p>
                <p className="text-base font-bold text-gray-800">{value}</p>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Modo Visita */}
      <div className="flex items-center gap-3">
        <button onClick={() => setModoVisita(v => !v)}
          className={`px-3 py-1.5 rounded-lg text-xs font-medium transition border ${
            modoVisita ? "bg-brand-600 text-white border-brand-600" : "bg-white text-gray-600 border-gray-200 hover:border-brand-400"
          }`}>
          {modoVisita ? "👁 Modo Visita Ativo" : "Modo Visita"}
        </button>
      </div>

      {/* Chips */}
      <ChipsBar
        consultores={chips.consultores}
        ufs={chips.ufs}
        chipConsultor={chipConsultor}
        chipUF={chipUF}
        onClickConsultor={clicarConsultor}
        onClickUF={clicarUF}
        loading={(loading && !loaded) || !mapaCarregado}
      />

      {/* Filtros */}
      {loaded && (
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
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">UF</label>
              <input value={filtros.uf} onChange={e => setF('uf', e.target.value)} placeholder="Ex: SP ou LUIZ"
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
            </div>
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Laboratório</label>
              <input value={filtros.lab} onChange={e => setF('lab', e.target.value)} placeholder="Contém…"
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
            </div>
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Produto</label>
              <input value={filtros.produto} onChange={e => setF('produto', e.target.value)} placeholder="Contém…"
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
            </div>
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide"
                     title="Busca só na coluna do princípio ativo (a molécula) — diferente de Produto, que busca no nome comercial.">
                Princípio Ativo
              </label>
              <input value={filtros.principio_ativo} onChange={e => setF('principio_ativo', e.target.value)} placeholder="Ex: PEMBROLIZUMABE"
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
            </div>
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Cliente/Órgão</label>
              <input value={filtros.cliente} onChange={e => setF('cliente', e.target.value)} placeholder="Contém…"
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
            </div>
            <div>
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Empenho/Contrato/Processo</label>
              <input value={filtros.doc} onChange={e => setF('doc', e.target.value)} placeholder="Nº empenho, contrato ou processo…"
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
              <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Ano</label>
              <select value={filtros.ano} onChange={e => setF('ano', e.target.value)}
                className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none">
                <option value="">Todos</option>
                {Array.from({length: 8}, (_, i) => String(2026 - i)).map(a => (
                  <option key={a} value={a}>{a}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex items-center gap-3 mt-3">
            <button type="submit"
              className="px-4 py-1.5 bg-brand-600 text-white rounded-lg text-sm hover:bg-brand-700 transition font-medium">
              Aplicar
            </button>
            <button type="button" onClick={limpar}
              className="flex items-center gap-1 px-4 py-1.5 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition">
              <X size={12} /> Limpar
            </button>
            <button type="button" onClick={() => setShowImport(true)}
              className="flex items-center gap-1.5 px-4 py-1.5 bg-emerald-600 text-white rounded-lg text-sm hover:bg-emerald-700 transition font-medium">
              <Upload size={13} /> Importar
            </button>
            <span className="ml-auto text-sm text-gray-500">
              {rowsFiltrados.length.toLocaleString('pt-BR')}
              {rowsFiltrados.length !== allRows.length && (
                <span className="text-gray-400"> / {allRows.length.toLocaleString('pt-BR')} total</span>
              )}{' '}contratos
            </span>
            <button type="button" onClick={() => carregar(filtrosApp.vigencia)} disabled={loading}
              className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition disabled:opacity-50">
              <RefreshCw size={13} className={loading ? 'animate-spin' : ''} /> Atualizar
            </button>
          </div>
        </form>
      )}

      {loading && !loaded && (
        <div className="flex items-center justify-center py-12 text-gray-400 text-sm gap-2">
          <RefreshCw size={16} className="animate-spin" /> Carregando contratos…
        </div>
      )}

      {/* "Nesta tela" acompanha o chip de situação: filtrar por "ainda não
          buscado" e mandar buscar só aquilo é o caminho curto do dia a dia. */}
      {loaded && rowsVisiveis.length > 0 && (
        <BarraVarreduraTela rows={rowsVisiveis} recarregarFlags={recarregarFlags} />
      )}

      {loaded && (
        <div className="bg-white rounded-xl shadow-sm">
          {rowsFiltrados.length === 0 ? (
            <div className="p-8 text-center text-gray-400 text-sm">
              {allRows.length === 0 ? 'Nenhum contrato encontrado.' : 'Nenhum resultado para os filtros aplicados.'}
            </div>
          ) : (
            <>
              <div className="px-4 py-2 bg-blue-50 border-b text-xs text-blue-600 flex items-center gap-3 flex-wrap">
                <span className="flex items-center gap-1"><span>💡</span> Clique em uma linha para ver as vendas do contrato</span>
                <span className="flex items-center gap-1.5 text-amber-700">
                  <span className="inline-block w-3 h-3 rounded bg-amber-300 border border-amber-400"></span>
                  Vence em ≤ 30 dias
                </span>
                <span className="flex items-center gap-1.5 text-red-600">
                  <span className="inline-block w-3 h-3 rounded bg-red-200 border border-red-300"></span>
                  Vencido
                </span>
                {totalAbertos > 0 && (
                  <span className="flex items-center gap-1.5 text-sky-700 font-medium"
                        title="Conta LINHAS desta tabela, já com os filtros de tela aplicados.">
                    <Radar size={13} />
                    {totalAbertos.toLocaleString('pt-BR')} linha(s) com proposta ABERTA — dá para disputar
                  </span>
                )}
                {totalConcorrentes > 0 && (
                  <span className="flex items-center gap-1.5 text-red-700 font-medium"
                        title={'Conta LINHAS desta tabela, já com os filtros de tela aplicados — '
                             + 'não registros do PNCP. O total da varredura é maior porque conta '
                             + 'cada registro encontrado, inclusive os anteriores ao fim do seu '
                             + 'contrato (histórico do órgão).'}>
                    <ShieldAlert size={13} />
                    {totalConcorrentes.toLocaleString('pt-BR')} linha(s) desta tela perdida(s) para concorrente
                  </span>
                )}
              </div>
              {/* A legenda do olho virou chip: mesma cor, mesmo texto, e agora
                  também filtra. Fica na barra da tabela, junto da busca. */}
              <DataTable
                rows={rowsVisiveis}
                columns={cols}
                pageSize={50}
                exportNome="contratos"
                exportPdf
                exportExtraColumns={['PNCP']}
                onRowClick={row => setModalContrato(row)}
                eyeStatus={row => olhoPncp(row._pncp)}
                chips={chipsOlho}
                chipAtivo={chipOlho}
                onChip={setChipOlho}
                chipsTitulo="Olho (PNCP)" 
                colTipos={{ SALDO: 'qty', FATURADO: 'qty', QTD: 'qty', QTD_CONTRATADA: 'qty' }}
                getRowClass={getRowClass}
              />
            </>
          )}
        </div>
      )}

      {showImport && <ImportModal onClose={() => setShowImport(false)} onImported={() => { carregar(); refreshImportDate(); }} />}
      {modalContrato && (
        <ContratoModal
          contrato={modalContrato}
          flagsPncp={flagsPncp}
          recarregarFlags={recarregarFlags}
          onClose={() => setModalContrato(null)}
        />
      )}
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   PAGE PRINCIPAL
   ═══════════════════════════════════════════════════════════════ */
const TABS = [
  { key: 'contratos',    label: 'Contratos',       icon: FileText },
  { key: 'saldo',        label: 'Saldo por Produto',icon: Package  },
  { key: 'pncp',         label: 'PNCP',            icon: Radar    },
  { key: 'novidades',    label: 'Novidades',       icon: Bell     },
  { key: 'reme',         label: 'REME',            icon: ClipboardList },
  { key: 'pca',          label: 'Plano de Compras',icon: CalendarClock },
  { key: 'oportunidades',label: 'Oportunidades',   icon: Zap },
  { key: 'prospeccao',   label: 'Prospecção',      icon: Compass },
]

export default function ContratosPage() {
  const [tab, setTab] = useState('contratos')

  // Selos do PNCP: carregados uma vez e compartilhados com a aba Contratos.
  // Vêm do cache no banco, então não custa nada — a varredura é que é lenta.
  const [flagsPncp, setFlagsPncp] = useState({})
  const [novidades, setNovidades] = useState(0)

  function recarregarNovidades() {
    contarNovidades().then(r => setNovidades(r.total ?? 0)).catch(() => setNovidades(0))
  }
  function recarregarFlags() {
    getFlagsPncp().then(r => setFlagsPncp(r.flags ?? {})).catch(() => setFlagsPncp({}))
    recarregarNovidades()
  }
  useEffect(() => { recarregarFlags() }, [])

  return (
    <div className="p-8 space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Contratos</h1>
        <p className="text-gray-500 text-sm mt-1">Gestão de contratos, saldo por produto e cruzamento com o PNCP</p>
      </div>

      <div className="flex gap-1 border-b border-gray-200">
        {TABS.map(({ key, label, icon: Icon }) => (
          <button key={key} onClick={() => setTab(key)}
            className={`flex items-center gap-2 px-5 py-2.5 text-sm font-medium border-b-2 transition ${
              tab === key ? 'border-brand-600 text-brand-700' : 'border-transparent text-gray-500 hover:text-gray-700'
            }`}>
            <Icon size={15} />{label}
            {key === 'novidades' && novidades > 0 && (
              <span className="ml-0.5 px-1.5 py-0.5 rounded-full bg-brand-600 text-white text-[10px] font-bold leading-none">
                {novidades > 99 ? '99+' : novidades}
              </span>
            )}
          </button>
        ))}
      </div>

      {tab === 'contratos' && <TabContratos flagsPncp={flagsPncp} recarregarFlags={recarregarFlags} />}
      {tab === 'saldo'     && <TabSaldoProduto />}
      <Suspense fallback={<div className="p-6 text-sm text-slate-500">Carregando…</div>}>
        {tab === 'pncp'      && <PncpTab onCruzamentosAtualizados={recarregarFlags} />}
        {tab === 'novidades' && <PncpNovidades onLidas={recarregarNovidades} />}
        {tab === 'reme'      && <RemeTab />}
        {tab === 'pca'       && <PcaTab />}
        {tab === 'oportunidades' && <OportunidadesTab />}
        {tab === 'prospeccao'    && <ProspeccaoTab />}
      </Suspense>
    </div>
  )
}
