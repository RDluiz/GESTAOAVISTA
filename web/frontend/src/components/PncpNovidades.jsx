/**
 * Monitor de novidades do PNCP.
 *
 * Responde à pergunta "ontem não estava, hoje está": lista os achados que
 * surgiram num alvo que JÁ tinha sido varrido antes. A primeira varredura de
 * um alvo nunca gera novidade — ela é a linha de base.
 *
 * Traz também a visão por órgão: o que está sendo monitorado em cada CNPJ.
 */
import { useEffect, useMemo, useState } from 'react'
import {
  Bell, BellOff, RefreshCw, ExternalLink, Check, Building2, Search, AlertTriangle,
} from 'lucide-react'
import DataTable from './DataTable'
import { getNovidades, marcarLidas, getMonitor } from '../api/pncp'
import EsferaFiltro, { TODAS_ESFERAS, paramEsferas } from './EsferaFiltro'
import { PNCP_STATUS, fmtDataPncp, chipsDeAchados, corDoStatus } from '../utils/pncp'
import { fmtBRL } from '../utils/format'

const COLS_NOV = [
  'STATUS', 'PRINCIPIO_ATIVO', 'ITEM', 'ORGAO', 'UF', 'FORNECEDOR',
  'PRECO_HOMOLOGADO', 'PUBLICACAO', 'DETECTADO_EM', 'TIPO', 'MODALIDADE', 'NUMERO_CONTROLE',
]

export default function PncpNovidades({ onLidas }) {
  const [aba, setAba] = useState('novidades')

  const [novidades, setNovidades] = useState([])
  const [orgaos, setOrgaos] = useState([])
  const [loading, setLoading] = useState(false)
  const [erro, setErro] = useState('')
  const [naoLidas, setNaoLidas] = useState(true)
  const [cliente, setCliente] = useState('')
  const [marcando, setMarcando] = useState(false)
  //: Chip de situação ligado ('' = todos). Mesma barra da tela de Contratos.
  const [chipSituacao, setChipSituacao] = useState('')
  //: Esfera do órgão publicador (30/10/2026) — filtro de servidor.
  const [esferas, setEsferas] = useState(TODAS_ESFERAS)
  const [contagemEsfera, setContagemEsfera] = useState(null)

  // `clienteForcado`: o clique num órgão passa o CNPJ direto (30/10/2026).
  // Antes fazia setCliente(...) e chamava o carregar logo depois — ele lia o
  // cliente ANTERIOR e mostrava as novidades do órgão errado.
  function carregar(clienteForcado) {
    setLoading(true); setErro('')
    const params = {}
    const cli = (typeof clienteForcado === 'string' ? clienteForcado : cliente).trim()
    if (cli) params.cliente = cli
    params.apenas_nao_lidas = naoLidas
    if (!naoLidas) params.dias = 30
    const esf = paramEsferas(esferas)
    if (esf) params.esferas = esf

    Promise.all([getNovidades(params), getMonitor(cli ? { cliente: cli } : {})])
      .then(([n, m]) => {
        setNovidades(n.novidades ?? [])
        setContagemEsfera(n.contagem_esfera ?? null)
        setOrgaos(m.orgaos ?? [])
        if (n.erro) setErro(n.erro)
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }

  useEffect(() => { carregar() }, [naoLidas, esferas.join(',')]) // eslint-disable-line react-hooks/exhaustive-deps

  function marcarTodas() {
    setMarcando(true)
    marcarLidas(null)
      .then(() => { carregar(); onLidas?.() })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setMarcando(false))
  }

  const linhas = useMemo(() => novidades.map(r => ({
    STATUS:           PNCP_STATUS[r.status]?.celula ?? r.status,
    PRINCIPIO_ATIVO:  r.principio_ativo,
    ITEM:             r.descricao_item || '—',
    ORGAO:            r.orgao_contrato || r.orgao_pncp,
    UF:               r.uf_cliente,
    FORNECEDOR:       r.fornecedor || '—',
    PRECO_HOMOLOGADO: r.preco_homologado,
    PUBLICACAO:       fmtDataPncp(r.data_publicacao),
    DETECTADO_EM:     String(r.primeira_vez_em || '').slice(0, 16).replace('T', ' '),
    TIPO:             r.tipo,
    MODALIDADE:       r.modalidade,
    NUMERO_CONTROLE:  r.numero_controle,
    _link:            r.link,
    //: status cru — o chip filtra por ele sem depender do texto exibido
    _status:          r.status,
  })), [novidades])

  /* ─── Chips de situação ────────────────────────────────────────────
     Os mesmos da tela de Contratos, com uma diferença que a tela precisa
     dizer: ali a unidade é a LINHA DE CONTRATO, aqui é a NOVIDADE (um
     registro do PNCP). Um mesmo contrato pode render várias novidades, então
     os dois números não têm por que bater — foi exatamente essa confusão que
     custou uma caçada ao Luiz em 11/09/2026. Por isso o rótulo diz
     "Situação (novidades)" e não "Olho (PNCP)". */
  const chipsSituacao = useMemo(() => chipsDeAchados(novidades), [novidades])

  const linhasVisiveis = useMemo(() => {
    if (!chipSituacao) return linhas
    return linhas.filter(l => corDoStatus(l._status) === chipSituacao)
  }, [linhas, chipSituacao])

  const totalNovidadesOrgaos = orgaos.reduce((a, o) => a + (o.novidades || 0), 0)

  return (
    <div className="space-y-5">
      <div className="flex gap-1 border-b border-gray-200">
        {[
          { k: 'novidades', label: `Novidades${novidades.length ? ` (${novidades.length})` : ''}`, icon: Bell },
          { k: 'orgaos',    label: 'Monitor por órgão', icon: Building2 },
        ].map(({ k, label, icon: Icon }) => (
          <button key={k} onClick={() => setAba(k)}
            className={`flex items-center gap-2 px-4 py-2 text-sm font-medium border-b-2 transition ${
              aba === k ? 'border-brand-600 text-brand-700' : 'border-transparent text-gray-500 hover:text-gray-700'
            }`}>
            <Icon size={14} />{label}
          </button>
        ))}
      </div>

      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
        <div className="flex items-end gap-3 flex-wrap">
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">
              Filtrar por órgão
            </label>
            <input value={cliente} onChange={e => setCliente(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && carregar()}
              placeholder="Nome, CNPJ ou UASG…"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-56 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <label className="flex items-center gap-2 text-xs text-gray-600 pb-2">
            <input type="checkbox" checked={naoLidas} onChange={e => setNaoLidas(e.target.checked)}
              className="rounded" />
            Só não lidas
          </label>
          <button onClick={carregar} disabled={loading}
            className="flex items-center gap-2 px-4 py-2 border border-gray-200 text-gray-600 text-sm rounded-lg hover:bg-gray-50 transition disabled:opacity-50">
            <Search size={14} /> Filtrar
          </button>
          {novidades.length > 0 && naoLidas && (
            <button onClick={marcarTodas} disabled={marcando}
              className="ml-auto flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
              {marcando ? <RefreshCw size={14} className="animate-spin" /> : <Check size={14} />}
              Marcar todas como lidas
            </button>
          )}
        </div>
        <div className="mt-3">
          <EsferaFiltro valor={esferas} onChange={setEsferas} contagem={contagemEsfera} />
        </div>
        <p className="text-[11px] text-gray-400 mt-2">
          Novidade é o achado que apareceu num alvo <strong>já varrido antes</strong>. A primeira
          varredura de um item é a linha de base e não gera alerta. A verificação roda sozinha
          uma vez por dia, quando o sistema é aberto.
        </p>
      </div>

      {erro && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{erro}</p>
        </div>
      )}

      {loading && (
        <div className="flex items-center justify-center py-10 text-gray-400 text-sm gap-2">
          <RefreshCw size={16} className="animate-spin" /> Carregando…
        </div>
      )}

      {/* ── Novidades ─────────────────────────────────────────── */}
      {!loading && aba === 'novidades' && (
        linhas.length === 0 ? (
          <div className="bg-white rounded-xl shadow-sm p-10 text-center">
            <BellOff size={28} className="mx-auto text-gray-300 mb-2" />
            <p className="text-sm text-gray-500">
              {naoLidas ? 'Nenhuma novidade pendente.' : 'Nada novo nos últimos 30 dias.'}
            </p>
            <p className="text-xs text-gray-400 mt-1">
              Novidades aparecem aqui quando um item surge no PNCP num alvo que já vinha sendo monitorado.
            </p>
          </div>
        ) : (
          <div className="bg-white rounded-xl shadow-sm">
            <div className="px-6 py-4 border-b flex items-center justify-between">
              <h2 className="font-semibold text-gray-700 flex items-center gap-2">
                <Bell size={15} className="text-brand-600" />
                {chipSituacao
                  ? <>{linhasVisiveis.length.toLocaleString('pt-BR')} de {linhas.length.toLocaleString('pt-BR')} novidade(s)</>
                  : <>{linhas.length.toLocaleString('pt-BR')} novidade(s)</>}
              </h2>
              <span className="text-xs text-gray-400">Clique numa linha para abrir no PNCP</span>
            </div>
            <DataTable
              ordemInicial={{ col: 'PUBLICACAO', dir: 'desc' }}  // regra do Luiz (30/10/2026): mais novo primeiro
              rows={linhasVisiveis}
              columns={COLS_NOV}
              pageSize={50}
              exportNome="pncp_novidades"
              exportPdf
              onRowClick={row => row._link && window.open(row._link, '_blank', 'noopener')}
              colTipos={{ PRECO_HOMOLOGADO: 'brl' }}
              chips={chipsSituacao}
              chipAtivo={chipSituacao}
              onChip={setChipSituacao}
              chipsTitulo="Situação (novidades)"
              getRowClass={row => row.STATUS?.includes('Concorrente') ? 'bg-red-50' : ''}
            />
          </div>
        )
      )}

      {/* ── Monitor por órgão ─────────────────────────────────── */}
      {!loading && aba === 'orgaos' && (
        orgaos.length === 0 ? (
          <div className="bg-white rounded-xl shadow-sm p-10 text-center text-sm text-gray-400">
            Nenhum órgão monitorado ainda. Rode uma varredura na aba PNCP.
          </div>
        ) : (
          <div className="bg-white rounded-xl shadow-sm overflow-hidden">
            <div className="px-6 py-4 border-b">
              <h2 className="font-semibold text-gray-700">
                {orgaos.length.toLocaleString('pt-BR')} órgão(s) monitorado(s)
                {totalNovidadesOrgaos > 0 && (
                  <span className="ml-2 text-xs font-normal text-brand-700">
                    · {totalNovidadesOrgaos} novidade(s)
                  </span>
                )}
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="bg-gray-50 border-b">
                  <tr className="text-left text-gray-600">
                    {['Órgão', 'CNPJ', 'UASG', 'UF', 'Princípios', 'Itens',
                      'Concorrente', 'Nosso', 'Novidades', 'Última varredura'].map(h => (
                      <th key={h} className="px-4 py-2.5 font-medium whitespace-nowrap">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {orgaos.map(o => (
                    <tr key={o.cnpj_orgao}
                        className={`hover:bg-brand-50 cursor-pointer ${o.novidades > 0 ? 'bg-amber-50' : ''}`}
                        onClick={() => { setCliente(o.cnpj_orgao); setAba('novidades'); carregar(o.cnpj_orgao) }}>
                      <td className="px-4 py-2 max-w-xs truncate">{o.orgao || '—'}</td>
                      <td className="px-4 py-2 whitespace-nowrap text-gray-500">{o.cnpj_orgao}</td>
                      <td className="px-4 py-2 whitespace-nowrap text-gray-500">{o.uasg || '—'}</td>
                      <td className="px-4 py-2">{o.uf}</td>
                      <td className="px-4 py-2 text-right">{o.principios}</td>
                      <td className="px-4 py-2 text-right">{o.itens}</td>
                      <td className="px-4 py-2 text-right text-red-600 font-medium">{o.concorrente || ''}</td>
                      <td className="px-4 py-2 text-right text-emerald-600 font-medium">{o.nosso || ''}</td>
                      <td className="px-4 py-2 text-right">
                        {o.novidades > 0
                          ? <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-brand-600 text-white text-xs font-semibold">{o.novidades}</span>
                          : <span className="text-gray-300">—</span>}
                      </td>
                      <td className="px-4 py-2 whitespace-nowrap text-gray-400 text-xs">
                        {String(o.ultima_varredura || '').slice(0, 16).replace('T', ' ') || '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      )}
    </div>
  )
}
