import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, ArrowRight, ChevronDown, X } from 'lucide-react'
import { getKpiChecklistItens, getKpiDashboard, getKpiPropostaResumo, procurarKpi } from '../api/kpi'
import { BotaoCsv, Carregando, Pill, Secao, baixarCsv, fmtDia, fmtInt, fmtMi, fmtPct, paramsDe } from './KpiAbas'
import { clicouLinha, useLinhaDoTempo } from './KpiLinhaDoTempo'

/**
 * Capa da página Processos KPI (09/11/2026) e as abas Checklist e Proposta.
 * A capa usa a linguagem da tabela dinâmica "ACOMPANHAMENTO CHECKLIST" que a
 * equipe já conhece; toda conta mora em services/kpi_dashboard.py.
 * Clicar num quadro abre a aba Checklist já filtrada.
 */

export const CAPA_VAZIA = { anos: [], equipe: [], analista: [], industria: [], modalidade: [], status: [], autoriz: [], resultado: [] }
const ROTULO_AUT = { s: 'Sim', n: 'Não', ag: 'Aguardando' }
const COR_AUT = { s: '#16a34a', n: '#dc2626', ag: '#f59e0b' }

export function paramsCapa(c) {
  const p = {}
  for (const k of Object.keys(CAPA_VAZIA)) if (c[k]?.length) p[k] = c[k].join('|')
  return p
}
const capaAtiva = (c) => Object.values(c).some(v => v?.length)

// Seletor de vários valores (como a segmentação da dinâmica).
function Multi({ rotulo, opcoes = [], valor = [], mudar, rotular = (x) => x }) {
  const [aberto, setAberto] = useState(false)
  const [busca, setBusca] = useState('')
  const ref = useRef(null)
  useEffect(() => {
    const fora = (e) => { if (ref.current && !ref.current.contains(e.target)) setAberto(false) }
    document.addEventListener('mousedown', fora)
    return () => document.removeEventListener('mousedown', fora)
  }, [])
  const lista = opcoes.filter(o => !busca || String(rotular(o)).toLowerCase().includes(busca.toLowerCase()))
  const alternar = (o) => mudar(valor.includes(o) ? valor.filter(x => x !== o) : [...valor, o])
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setAberto(a => !a)}
        className={`h-9 px-3 rounded-lg border text-sm inline-flex items-center gap-1.5 ${valor.length ? 'border-brand-600 bg-sky-50 text-brand-900' : 'border-gray-300 bg-white text-gray-700'}`}>
        {rotulo}{valor.length ? `: ${valor.length === 1 ? rotular(valor[0]) : `${valor.length} selecionados`}` : ''}
        <ChevronDown size={14} />
      </button>
      {aberto && (
        <div className="absolute z-20 mt-1 w-64 bg-white border border-gray-200 rounded-lg shadow-lg p-2 flex flex-col gap-1">
          {opcoes.length > 8 && <input value={busca} onChange={e => setBusca(e.target.value)} placeholder="Procurar" className="h-8 rounded border border-gray-300 text-sm px-2 mb-1" />}
          <div className="max-h-64 overflow-y-auto flex flex-col">
            {lista.map(o => (
              <label key={o} className="flex items-center gap-2 px-1.5 py-1 rounded hover:bg-gray-50 text-sm cursor-pointer">
                <input type="checkbox" checked={valor.includes(o)} onChange={() => alternar(o)} /> {rotular(o)}
              </label>))}
            {!lista.length && <span className="text-xs text-gray-500 px-1.5 py-1">Nada encontrado.</span>}
          </div>
          {valor.length > 0 && <button type="button" onClick={() => mudar([])} className="text-xs text-gray-600 underline self-start px-1.5">limpar</button>}
        </div>
      )}
    </div>
  )
}

// Segmentações da capa: ano em botões, o resto em listas.
export function SegmentacoesCapa({ opcoes, capa, mudar, campos = ['equipe', 'analista', 'industria', 'modalidade', 'status', 'autoriz'] }) {
  const set = (k) => (v) => mudar({ ...capa, [k]: v })
  const rot = { equipe: 'Equipe', analista: 'Analista', industria: 'Indústria', modalidade: 'Modalidade', status: 'Status', autoriz: 'Autorização', resultado: 'Resultado do item' }
  const ops = { ...opcoes, autoriz: ['s', 'n', 'ag'] }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-xs font-semibold text-gray-600">Ano</span>
      {(opcoes?.anos || []).map(a => {
        const on = capa.anos.includes(String(a))
        return <button key={a} type="button" onClick={() => set('anos')(on ? capa.anos.filter(x => x !== String(a)) : [...capa.anos, String(a)])}
          className={`h-9 px-3 rounded-lg border text-sm ${on ? 'border-brand-600 bg-brand-700 text-white' : 'border-gray-300 bg-white text-gray-700'}`}>{a}</button>
      })}
      <span className="w-px h-6 bg-gray-200 mx-1" />
      {campos.map(k => <Multi key={k} rotulo={rot[k]} opcoes={ops[k] || []} valor={capa[k]} mudar={set(k)} rotular={k === 'autoriz' ? (x) => ROTULO_AUT[x] || x : undefined} />)}
      {capaAtiva(capa) && <button type="button" onClick={() => mudar(CAPA_VAZIA)} className="h-9 px-2 text-sm text-gray-600 inline-flex items-center gap-1 hover:bg-gray-100 rounded-lg"><X size={14} /> Limpar</button>}
    </div>
  )
}

function Numero({ rotulo, valor, detalhe, onClick }) {
  return (
    <button type="button" onClick={onClick} disabled={!onClick}
      className="text-left bg-white border border-gray-200 rounded-xl px-4 py-3 flex flex-col gap-0.5 enabled:hover:border-brand-600">
      <span className="text-xs font-semibold text-gray-500">{rotulo}</span>
      <span className="text-2xl font-bold text-brand-900 tabular-nums">{valor}</span>
      {detalhe && <span className="text-xs text-gray-600">{detalhe}</span>}
    </button>
  )
}

// Tabela no formato da dinâmica: nome · itens · editais · valor (+ colunas extras).
function TabelaDinamica({ titulo, linhas = [], extra = [], abrir, max = 8, rotular = (x) => x }) {
  const [tudo, setTudo] = useState(false)
  const vis = tudo ? linhas : linhas.slice(0, max)
  const tot = linhas.reduce((a, l) => ({ itens: a.itens + l.itens, editais: a.editais + l.editais, valor: a.valor + (l.valor || 0) }), { itens: 0, editais: 0, valor: 0 })
  return (
    <Secao titulo={titulo} sub={abrir ? 'Clique numa linha para ver os itens.' : undefined}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-700 text-white text-xs"><tr>
            <th className="text-left px-4 py-1.5">{titulo}</th><th className="text-right px-2">Itens</th><th className="text-right px-2">Editais</th>
            <th className="text-right px-2">Valor</th>{extra.map(e => <th key={e.k} className="text-right px-2 whitespace-nowrap" title={e.dica}>{e.rot}</th>)}<th className="w-3" />
          </tr></thead>
          <tbody>{vis.map(l => (
            <tr key={l.nome} onClick={abrir ? () => abrir(l.nome) : undefined} className={`border-t border-gray-100 ${abrir ? 'cursor-pointer hover:bg-sky-50' : ''}`}>
              <td className="px-4 py-1.5">{rotular(l.nome)}</td><td className="text-right px-2 tabular-nums">{fmtInt(l.itens)}</td>
              <td className="text-right px-2 tabular-nums">{fmtInt(l.editais)}</td><td className="text-right px-2 tabular-nums whitespace-nowrap">{fmtMi(l.valor)}</td>
              {extra.map(e => <td key={e.k} className="text-right px-2 tabular-nums whitespace-nowrap">{e.fmt ? e.fmt(l[e.k], l) : l[e.k] ?? '—'}</td>)}<td />
            </tr>))}
          </tbody>
          <tfoot><tr className="border-t-2 border-slate-700 font-semibold">
            <td className="px-4 py-1.5">Total</td><td className="text-right px-2 tabular-nums">{fmtInt(tot.itens)}</td><td className="text-right px-2 tabular-nums">{fmtInt(tot.editais)}</td>
            <td className="text-right px-2 tabular-nums whitespace-nowrap">{fmtMi(tot.valor)}</td>{extra.map(e => <td key={e.k} />)}<td />
          </tr></tfoot>
        </table>
      </div>
      {linhas.length > max && <button type="button" onClick={() => setTudo(t => !t)} className="px-4 py-2 text-xs text-brand-700 underline">{tudo ? 'mostrar menos' : `ver todas (${linhas.length})`}</button>}
    </Secao>
  )
}

const dias = (v) => (v == null ? '—' : `${Math.round(v)} d`)

function Rosca({ a }) {
  const fatias = [['s', a.sim], ['n', a.nao], ['ag', a.aguardando]]
  const tot = fatias.reduce((x, [, v]) => x + v, 0) || 1
  let acc = 0
  return (
    <svg viewBox="0 0 36 36" className="w-28 h-28 shrink-0" role="img" aria-label="Autorização do laboratório">
      {fatias.map(([k, v]) => {
        const p = (v / tot) * 100
        const el = <circle key={k} cx="18" cy="18" r="15.9" fill="none" stroke={COR_AUT[k]} strokeWidth="5"
          strokeDasharray={`${p} ${100 - p}`} strokeDashoffset={-acc} transform="rotate(-90 18 18)" />
        acc += p
        return el
      })}
    </svg>
  )
}

export function Painel({ filtros, capa, mudarCapa, irPara, painelAntigo }) {
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  useEffect(() => {
    setD(null); setErro('')
    getKpiDashboard({ ...paramsDe(filtros), ...paramsCapa(capa) }).then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  }, [JSON.stringify(filtros), JSON.stringify(capa)]) // eslint-disable-line react-hooks/exhaustive-deps
  const abrir = (campo) => (valor) => { mudarCapa({ ...capa, [campo]: [valor] }); irPara('checklist') }
  const k = d?.kpis
  const atencao = [
    painelAntigo?.nao_captados?.total ? [`${fmtInt(painelAntigo.nao_captados.total)} editais publicados no PNCP que não entraram no checklist`, 'nc'] : null,
    painelAntigo?.dl_sem_venda?.total ? [`${fmtInt(painelAntigo.dl_sem_venda.total)} dispensas ganhas sem nenhuma nota (${fmtMi(painelAntigo.dl_sem_venda.valor_total)})`, 'dl'] : null,
    painelAntigo?.saldo?.total ? [`${fmtMi(painelAntigo.saldo.saldo_total)} de saldo de contrato vence em 90 dias`, 'vendas'] : null,
    d?.atencao?.solicitados_parados ? [`${fmtInt(d.atencao.solicitados_parados)} itens "Solicitado" há mais de 7 dias sem resposta do laboratório`, 'checklist', { status: ['Solicitado'] }] : null,
  ].filter(Boolean)
  return (
    <div className="flex flex-col gap-4">
      <div className="bg-white border border-gray-200 rounded-xl p-3">
        <SegmentacoesCapa opcoes={d?.opcoes} capa={capa} mudar={mudarCapa} />
      </div>
      {!d ? <Carregando erro={erro} /> : (<>
        <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))' }}>
          <Numero rotulo="Itens no checklist" valor={fmtInt(k.itens)} detalhe={`${fmtInt(k.editais)} editais`} onClick={() => irPara('checklist')} />
          <Numero rotulo="Valor total" valor={fmtMi(k.valor)} detalhe="soma do Valor Total" />
          <Numero rotulo="Viraram proposta" valor={fmtPct(k.pct_proposta)} detalhe={`${fmtInt(k.proposta)} itens`} onClick={() => irPara('proposta')} />
          <Numero rotulo="Ganhos" valor={fmtPct(k.pct_ganho)} detalhe={`${fmtInt(k.ganhos)} de ${fmtInt(k.disputados)} disputados`} onClick={() => irPara('proposta')} />
          <Numero rotulo="Viraram venda" valor={fmtPct(k.pct_venda)} detalhe={`${fmtInt(k.vendeu)} dos ganhos têm nota`} onClick={() => irPara('vendas')} />
        </div>

        {atencao.length > 0 && (
          <div className="px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 flex flex-col gap-1.5">
            <span className="text-sm font-semibold text-amber-900 flex items-center gap-1.5"><AlertTriangle size={15} /> Precisa de atenção</span>
            {atencao.map(([txt, aba, f]) => (
              <button key={txt} type="button" onClick={() => { if (f) mudarCapa({ ...capa, ...f }); irPara(aba) }}
                className="text-left text-sm text-amber-900 hover:underline inline-flex items-center gap-1">{txt} <ArrowRight size={13} /></button>))}
          </div>
        )}

        <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
          <TabelaDinamica titulo="Status" linhas={d.status} abrir={abrir('status')} />
          <Secao titulo="Autorização do laboratório" sub="Clique para ver os itens.">
            <div className="px-4 pb-4 flex items-center gap-5">
              <Rosca a={d.autorizacao} />
              <div className="flex flex-col gap-1.5 text-sm">
                {[['s', d.autorizacao.sim, d.autorizacao.pct_sim], ['n', d.autorizacao.nao, d.autorizacao.pct_nao], ['ag', d.autorizacao.aguardando, d.autorizacao.pct_aguardando]].map(([c, n, p]) => (
                  <button key={c} type="button" onClick={() => abrir('autoriz')(c)} className="text-left hover:underline flex items-center gap-2">
                    <i className="inline-block w-3 h-3 rounded-sm" style={{ background: COR_AUT[c] }} /> {ROTULO_AUT[c]} <b className="tabular-nums">{fmtPct(p)}</b> <span className="text-gray-500 tabular-nums">{fmtInt(n)}</span>
                  </button>))}
                <span className="text-xs text-gray-600 mt-1">Retorno do laboratório: {dias(d.autorizacao.ld_lab)} em média · abertura × retorno: {dias(d.autorizacao.ld_abertura_ret_lab)}</span>
              </div>
            </div>
          </Secao>
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <TabelaDinamica titulo="Modalidade" linhas={d.modalidade} abrir={abrir('modalidade')} />
          <Secao titulo="Do checklist à venda" sub="Cada etapa sobre a anterior.">
            <div className="px-4 pb-4 flex flex-col gap-2.5">
              {d.funil.map((f, i) => {
                const ant = i ? d.funil[i - 1].itens : f.itens
                const larg = d.funil[0].itens ? (f.itens * 100) / d.funil[0].itens : 0
                return (
                  <div key={f.etapa} className="grid items-center gap-3" style={{ gridTemplateColumns: '90px 1fr 110px' }}>
                    <span className="text-sm text-gray-700">{f.etapa}</span>
                    <div className="h-4 bg-gray-100 rounded"><div className="h-4 rounded" style={{ width: `${larg}%`, background: ['#7dd3fc', '#38bdf8', '#0284c7', '#0c4a6e'][i] }} /></div>
                    <span className="text-sm text-right tabular-nums"><b>{fmtInt(f.itens)}</b>{i > 0 && <span className="text-gray-500"> · {fmtPct(ant ? (f.itens * 100) / ant : null)}</span>}</span>
                  </div>)
              })}
              <p className="text-xs text-gray-500">Ganho = resultado do item na agenda proposta (sobre os que viraram proposta). Vendeu = item com contrato e nota faturada.</p>
            </div>
          </Secao>
        </div>

        <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
          <TabelaDinamica titulo="Indústria" linhas={d.industria} abrir={abrir('industria')} max={10}
            extra={[{ k: 'sim', rot: 'Sim', fmt: fmtPct }, { k: 'nao', rot: 'Não', fmt: fmtPct }, { k: 'aguardando', rot: 'Aguard.', fmt: fmtPct },
              { k: 'ld_lab', rot: 'LD lab', fmt: dias, dica: 'LD TIME LAB — média em dias' },
              { k: 'ld_abertura_ret_lab', rot: 'Abert. × ret. lab', fmt: dias, dica: 'LD TIME ABERTURA X RET LAB — média em dias' }]} />
          <TabelaDinamica titulo="Analista" linhas={d.analista} abrir={abrir('analista')} max={10}
            extra={[{ k: 'ld_lanc', rot: 'LD lanç.', fmt: dias, dica: 'LD TIME LANÇ — média em dias' }]} />
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <TabelaDinamica titulo="Equipe" linhas={d.equipe} abrir={abrir('equipe')} />
          <TabelaDinamica titulo="Ano de abertura" linhas={d.por_ano.map(a => ({ ...a, nome: String(a.ano) }))}
            abrir={(a) => { mudarCapa({ ...capa, anos: [a] }); irPara('checklist') }} />
        </div>
      </>)}
    </div>
  )
}

const ROT_COL = [['codigo', 'Checklist'], ['cliente', 'Cliente'], ['uf', 'UF'], ['modalidade', 'Modalidade'], ['status_checklist', 'Status'],
  ['autoriz', 'Autoriz.'], ['industria', 'Indústria'], ['produto', 'Produto'], ['responsavel_captacao', 'Analista'],
  ['valor_total', 'Valor'], ['data_abertura', 'Abertura'], ['resultado', 'Resultado'], ['vendeu', 'Vendeu']]
const TOM_STATUS = { Proposta: 'info', Negado: 'ruim', Liberado: 'ok', Solicitado: 'alerta', Suspenso: 'neutro', 'Não Participamos': 'neutro' }

export function ChecklistLista({ filtros, capa, mudarCapa }) {
  const abrir = useLinhaDoTempo()
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  const [busca, setBusca] = useState('')
  const [q, setQ] = useState('')
  const [opcoes, setOpcoes] = useState(null)
  const [limite, setLimite] = useState(300)
  useEffect(() => { const t = setTimeout(() => setQ(busca), 400); return () => clearTimeout(t) }, [busca])
  useEffect(() => { getKpiDashboard({ ...paramsDe(filtros) }).then(r => setOpcoes(r.opcoes)).catch(() => {}) }, [JSON.stringify(filtros)]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    setErro('')
    getKpiChecklistItens({ ...paramsDe(filtros), ...paramsCapa(capa), ...(q ? { busca: q } : {}), limite })
      .then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  }, [JSON.stringify(filtros), JSON.stringify(capa), q, limite]) // eslint-disable-line react-hooks/exhaustive-deps
  const exportar = async () => {
    const r = await getKpiChecklistItens({ ...paramsDe(filtros), ...paramsCapa(capa), ...(q ? { busca: q } : {}), limite: 30000 })
    baixarCsv('kpi_checklist.csv', ROT_COL.map(c => c[1]), r.itens.map(x => ROT_COL.map(([c]) => c === 'autoriz' ? ROTULO_AUT[x[c]] || x[c] : c === 'vendeu' ? (x[c] ? 'Sim' : '') : x[c])))
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="bg-white border border-gray-200 rounded-xl p-3 flex flex-col gap-2">
        <SegmentacoesCapa opcoes={opcoes} capa={capa} mudar={mudarCapa} />
        <input value={busca} onChange={e => setBusca(e.target.value)} placeholder="Procurar: checklist, edital, processo, CNPJ, ID ERP, cliente, produto ou molécula (várias palavras valem)"
          className="h-10 rounded-lg border border-gray-300 text-sm px-3 max-w-xl" />
      </div>
      <Secao titulo="Agenda checklist" sub={d ? `${fmtInt(d.total)} itens · ${fmtMi(d.valor_total)} · mais recentes primeiro (abertura) · clique no item para ver a linha do tempo` : ''} acao={<BotaoCsv onClick={exportar} />}>
        {!d ? <Carregando erro={erro} /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-xs text-gray-600"><tr>
                <th className="text-left px-4 py-2">Checklist</th><th className="text-left px-3">Cliente</th><th className="text-left px-3">Produto</th>
                <th className="text-left px-3">Status</th><th className="text-left px-3">Indústria</th><th className="text-left px-3">Analista</th>
                <th className="text-right px-3">Valor</th><th className="text-left px-3">Abertura</th><th className="text-left px-4">Resultado</th></tr></thead>
              <tbody>{d.itens.map(x => (
                <tr key={x.chave} onClick={e => clicouLinha(e, () => abrir({ aba: 'cl', chave: x.chave }))} title="Clique para ver a linha do tempo"
                  className="border-t border-gray-100 align-top cursor-pointer hover:bg-sky-50">
                  <td className="px-4 py-1.5 whitespace-nowrap">{x.codigo}<div className="text-xs text-gray-500">{x.modalidade}</div></td>
                  <td className="px-3 py-1.5 min-w-[180px]">{x.cliente}<div className="text-xs text-gray-500">{x.uf}</div></td>
                  <td className="px-3 py-1.5 min-w-[180px]">{x.produto}</td>
                  <td className="px-3 py-1.5"><Pill tom={TOM_STATUS[x.status_checklist]}>{x.status_checklist}</Pill>
                    {x.autoriz && <div className="text-xs text-gray-500 mt-0.5">Autoriz.: {ROTULO_AUT[x.autoriz] || x.autoriz}</div>}</td>
                  <td className="px-3 py-1.5">{x.industria}</td><td className="px-3 py-1.5">{x.responsavel_captacao}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums whitespace-nowrap">{fmtMi(x.valor_total)}</td>
                  <td className="px-3 py-1.5 whitespace-nowrap">{fmtDia(x.data_abertura)}</td>
                  <td className="px-4 py-1.5 whitespace-nowrap">{x.resultado || '—'}{x.vendeu ? <div className="text-xs text-emerald-700">vendeu</div> : null}</td>
                </tr>))}
                {d.itens.length === 0 && <tr><td colSpan={9} className="px-4 py-6 text-center text-gray-500">Nenhum item com estes filtros.</td></tr>}
              </tbody>
            </table>
            {d.total > d.itens.length && <button type="button" onClick={() => setLimite(l => l + 500)} className="px-4 py-2 text-sm text-brand-700 underline">Mostrar mais ({fmtInt(d.itens.length)} de {fmtInt(d.total)})</button>}
          </div>
        )}
      </Secao>
    </div>
  )
}

const TOM_RES = { Ganho: 'ok', Perdido: 'ruim', Fracassado: 'alerta', Desclassificado: 'alerta' }

export function PropostaResumo({ filtros, capa, mudarCapa }) {
  const abrir = useLinhaDoTempo()
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  const [busca, setBusca] = useState('')
  const [q, setQ] = useState('')
  useEffect(() => { const t = setTimeout(() => setQ(busca), 400); return () => clearTimeout(t) }, [busca])
  useEffect(() => {
    setD(null); setErro('')
    const { autoriz, ...resto } = capa
    getKpiPropostaResumo({ ...paramsDe(filtros), ...paramsCapa({ ...CAPA_VAZIA, ...resto }), ...(q ? { busca: q } : {}) })
      .then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  }, [JSON.stringify(filtros), JSON.stringify(capa), q]) // eslint-disable-line react-hooks/exhaustive-deps
  const k = d?.kpis
  const exportar = () => baixarCsv('kpi_proposta.csv', ['Proposta', 'Checklist', 'Cliente', 'UF', 'Modalidade', 'Status', 'Resultado', 'Produto', 'Fabricante', 'Edital', 'Sessão', 'Subtotal', 'Valor final', 'Concorrente', 'Valor concorrente'],
    (d?.itens || []).map(x => [x.cod_proposta, x.checklist_origem, x.cliente, x.uf, x.modalidade, x.status, x.status_item, x.nome_item, x.fabricante, x.edital, x.data_sessao, x.subtotal, x.valor_final, x.concorrente, x.valor_final_conc]))
  return (
    <div className="flex flex-col gap-4">
      <div className="bg-white border border-gray-200 rounded-xl p-3 flex flex-col gap-2">
        <SegmentacoesCapa opcoes={d?.opcoes} capa={capa} mudar={mudarCapa} campos={['equipe', 'analista', 'industria', 'modalidade', 'status', 'resultado']} />
        <p className="text-xs text-gray-500">Aqui "Status" é o status da proposta e "Indústria" é o fabricante do item. Ano = ano da sessão.</p>
        <input value={busca} onChange={e => setBusca(e.target.value)} placeholder="Procurar: proposta, checklist, edital, CNPJ, cliente, produto, fabricante ou concorrente"
          className="h-10 rounded-lg border border-gray-300 text-sm px-3 max-w-xl" />
      </div>
      {!d ? <Carregando erro={erro} /> : (<>
        <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))' }}>
          <Numero rotulo="Propostas" valor={fmtInt(k.propostas)} detalhe={`${fmtInt(k.itens)} itens`} />
          <Numero rotulo="Ganhos" valor={fmtPct(k.pct_ganho)} detalhe={`${fmtInt(k.ganhos)} de ${fmtInt(k.disputados)} disputados`} />
          <Numero rotulo="Valor ganho" valor={fmtMi(k.valor_ganho)} detalhe={`de ${fmtMi(k.valor_disputado)} disputados`} />
          <Numero rotulo="Perdidos / fracassados" valor={`${fmtInt(k.perdidos)} / ${fmtInt(k.fracassados)}`} />
        </div>
        <div className="grid gap-4 lg:grid-cols-3">
          <Secao titulo="Status da proposta" sub="Clique para filtrar.">
            <table className="w-full text-sm"><tbody>{d.status.map(s => (
              <tr key={s.nome} onClick={() => mudarCapa({ ...capa, status: [s.nome] })} className="border-t border-gray-100 cursor-pointer hover:bg-sky-50">
                <td className="px-4 py-1.5">{s.nome}</td><td className="px-4 text-right tabular-nums">{fmtInt(s.propostas)}</td></tr>))}</tbody></table>
          </Secao>
          <Secao titulo="Resultado do item" sub="Clique para filtrar.">
            <table className="w-full text-sm"><tbody>{d.resultado.map(s => (
              <tr key={s.nome} onClick={() => mudarCapa({ ...capa, resultado: [s.nome] })} className="border-t border-gray-100 cursor-pointer hover:bg-sky-50">
                <td className="px-4 py-1.5"><Pill tom={TOM_RES[s.nome]}>{s.nome}</Pill></td><td className="px-2 text-right tabular-nums">{fmtInt(s.itens)}</td>
                <td className="px-4 text-right tabular-nums whitespace-nowrap">{fmtMi(s.valor)}</td></tr>))}</tbody></table>
          </Secao>
          <Secao titulo="Quem nos venceu" sub="Concorrente informado nos itens perdidos.">
            <table className="w-full text-sm"><tbody>{d.concorrentes.map(c => (
              <tr key={c.nome} onClick={() => setBusca(c.nome)} className="border-t border-gray-100 cursor-pointer hover:bg-sky-50">
                <td className="px-4 py-1.5">{c.nome}</td><td className="px-4 text-right tabular-nums">{fmtInt(c.itens)}</td></tr>))}
              {!d.concorrentes.length && <tr><td className="px-4 py-3 text-gray-500">Nenhum concorrente informado.</td></tr>}</tbody></table>
          </Secao>
        </div>
        <Secao titulo="Fabricante" sub="Taxa de ganho sobre os itens disputados (ganho, perdido, fracassado, desclassificado).">
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead className="bg-slate-700 text-white text-xs"><tr><th className="text-left px-4 py-1.5">Fabricante</th><th className="text-right px-2">Itens</th><th className="text-right px-2">Disputados</th><th className="text-right px-2">Ganhos</th><th className="text-right px-2">% ganho</th><th className="text-right px-4">Valor ganho</th></tr></thead>
            <tbody>{d.fabricante.slice(0, 15).map(f => (
              <tr key={f.nome} onClick={() => mudarCapa({ ...capa, industria: [f.nome] })} className="border-t border-gray-100 cursor-pointer hover:bg-sky-50">
                <td className="px-4 py-1.5">{f.nome}</td><td className="text-right px-2 tabular-nums">{fmtInt(f.itens)}</td><td className="text-right px-2 tabular-nums">{fmtInt(f.disputados)}</td>
                <td className="text-right px-2 tabular-nums">{fmtInt(f.ganhos)}</td><td className="text-right px-2 tabular-nums">{fmtPct(f.pct_ganho)}</td><td className="text-right px-4 tabular-nums whitespace-nowrap">{fmtMi(f.valor_ganho)}</td></tr>))}</tbody>
          </table></div>
        </Secao>
        <Secao titulo="Agenda proposta" sub={`${fmtInt(d.total)} itens · sessões mais recentes primeiro${d.total > d.itens.length ? ` · mostrando ${fmtInt(d.itens.length)}` : ''} · clique no item para ver a linha do tempo`} acao={<BotaoCsv onClick={exportar} />}>
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead className="bg-gray-50 text-xs text-gray-600"><tr><th className="text-left px-4 py-2">Proposta</th><th className="text-left px-3">Cliente</th><th className="text-left px-3">Produto</th><th className="text-left px-3">Status</th><th className="text-left px-3">Resultado</th><th className="text-right px-3">Valor</th><th className="text-left px-3">Sessão</th><th className="text-left px-4">Concorrente</th></tr></thead>
            <tbody>{d.itens.map(x => (
              <tr key={x.chave} onClick={e => clicouLinha(e, () => abrir({ aba: 'pr', chave: x.chave }))} title="Clique para ver a linha do tempo"
                className="border-t border-gray-100 align-top cursor-pointer hover:bg-sky-50">
                <td className="px-4 py-1.5 whitespace-nowrap">{x.cod_proposta}<div className="text-xs text-gray-500">checklist {String(x.checklist_origem ?? '').replace(/\.0$/, '')}</div></td>
                <td className="px-3 py-1.5 min-w-[180px]">{x.cliente}<div className="text-xs text-gray-500">{x.uf} · {x.edital}</div></td>
                <td className="px-3 py-1.5 min-w-[180px]">{x.nome_item}<div className="text-xs text-gray-500">{x.fabricante}</div></td>
                <td className="px-3 py-1.5">{x.status}</td><td className="px-3 py-1.5"><Pill tom={TOM_RES[x.status_item]}>{x.status_item}</Pill></td>
                <td className="px-3 py-1.5 text-right tabular-nums whitespace-nowrap">{fmtMi(x.subtotal)}</td>
                <td className="px-3 py-1.5 whitespace-nowrap">{fmtDia(x.data_sessao)}</td>
                <td className="px-4 py-1.5 min-w-[150px]">{x.concorrente || '—'}</td></tr>))}</tbody>
          </table></div>
        </Secao>
      </>)}
    </div>
  )
}


// ═══ Procurar processo nas duas agendas (23/11/2026) ════════════════════════

const TOM_ST_CL = { Proposta: 'info', Negado: 'ruim', Liberado: 'ok', Solicitado: 'alerta' }

// Itens do processo: primeiro os que casaram com a busca (destacados); o resto
// recolhido — num pregão de 40 itens o INVEGA procurado sumia no meio (23/11/2026).
function ItensDoGrupo({ g }) {
  const [tudo, setTudo] = useState(false)
  const cl = g.checklist, pr = g.propostas.flatMap(p => p.itens)
  const nCasou = cl.filter(i => i.casou).length + pr.filter(i => i.casou).length
  const total = cl.length + pr.length
  const filtra = !tudo && nCasou > 0 && nCasou < total
  const ve = (i) => !filtra || i.casou
  const marca = (i) => (nCasou < total && i.casou ? 'bg-yellow-50 -mx-1 px-1 rounded' : '')
  const escondidos = total - nCasou
  return (<>
    <div className="grid gap-0 md:grid-cols-2 border-t border-gray-100">
      <div className="px-4 py-2">
        <p className="text-[11px] font-semibold text-gray-500 uppercase mb-1">Checklist{cl.length > 1 ? ` · ${cl.length} itens` : ''}</p>
        {cl.length ? cl.filter(ve).map(i => (
          <div key={i.chave} className={`text-sm flex flex-wrap gap-2 py-0.5 ${marca(i)}`}>
            <span className="text-gray-500 tabular-nums w-8">{i.seq}</span><span className="flex-1 min-w-[140px]">{i.produto}</span>
            <Pill tom={TOM_ST_CL[i.status_checklist]}>{i.status_checklist}</Pill>{!i.ativo && <Pill tom="alerta">saiu</Pill>}
          </div>)) : <p className="text-xs text-gray-500">Não está na agenda checklist da planilha.</p>}
        {filtra && cl.length > 0 && !cl.some(ve) && <p className="text-xs text-gray-500">{cl.length} itens — nenhum com o termo procurado.</p>}
      </div>
      <div className="px-4 py-2 md:border-l border-gray-100">
        <p className="text-[11px] font-semibold text-gray-500 uppercase mb-1">Proposta</p>
        {g.propostas.length ? g.propostas.map(p => {
          const vis = p.itens.filter(ve)
          return (
            <div key={p.cod_proposta} className="mb-1.5">
              <div className="text-xs text-gray-600"><b>Proposta {p.cod_proposta}</b> · {p.status}{p.data_sessao ? ` · sessão ${fmtDia(p.data_sessao)}` : ''}
                {filtra && vis.length < p.itens.length ? ` · ${p.itens.length} itens` : ''}</div>
              {vis.map(i => (
                <div key={i.chave} className={`text-sm flex flex-wrap gap-2 py-0.5 ${marca(i)}`}>
                  <span className="text-gray-500 tabular-nums w-8">{i.sequenc_edital}</span><span className="flex-1 min-w-[140px]">{i.nome_item}</span>
                  <Pill tom={TOM_RES[i.status_item]}>{i.status_item}</Pill>{!i.ativo && <Pill tom="alerta">saiu</Pill>}
                  {i.status_item === 'Perdido' && i.concorrente && <span className="text-xs text-gray-500 w-full pl-10">para {i.concorrente}</span>}
                </div>))}
            </div>)
        }) : <p className="text-xs text-gray-500">Ainda não virou proposta.</p>}
      </div>
    </div>
    {nCasou > 0 && nCasou < total && (
      <button type="button" onClick={() => setTudo(t => !t)} className="w-full text-left px-4 py-2 border-t border-gray-100 text-xs text-brand-700 hover:bg-gray-50">
        {tudo ? 'mostrar só os itens procurados' : `ver os outros ${escondidos} itens do processo`}</button>)}
  </>)
}

export function ProcurarProcessos({ filtros, termo }) {
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  const [fora, setFora] = useState(false)
  const [fase, setFase] = useState('')
  const abrirLinha = useLinhaDoTempo()
  useEffect(() => {
    if (!termo?.trim()) { setD(null); return }
    setD(null); setErro('')
    const { de, ate, ...gerais } = paramsDe(filtros)
    procurarKpi({ ...gerais, q: termo.trim(), incluir_fora: fora, limite: 300 })
      .then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  }, [termo, fora, JSON.stringify(filtros)]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!termo?.trim()) return <p className="text-sm text-gray-600">Digite acima o que procura: nº do checklist ou da proposta, edital, processo, CNPJ, cliente, produto, molécula, concorrente...</p>
  if (!d) return <Carregando erro={erro} />
  const grupos = d.grupos.filter(g => !fase || g.fase === fase)
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-gray-700"><b>{fmtInt(d.total)}</b> processos para "<b>{termo}</b>":</span>
        {[['', `Todos (${fmtInt(d.total)})`], ['checklist', `Agenda checklist (${fmtInt(d.por_fase?.checklist)})`], ['proposta', `Agenda proposta (${fmtInt(d.por_fase?.proposta)})`]].map(([k, rot]) => (
          <button key={k} type="button" onClick={() => setFase(k)}
            className={`h-8 px-3 rounded-lg border ${fase === k ? 'border-brand-600 bg-brand-700 text-white' : 'border-gray-300 bg-white text-gray-700'}`}>{rot}</button>))}
        <label className="ml-auto flex items-center gap-1.5 text-xs text-gray-600"><input type="checkbox" checked={fora} onChange={e => setFora(e.target.checked)} /> incluir os que saíram da planilha</label>
      </div>
      {d.total > d.grupos.length && <p className="text-xs text-gray-500">Mostrando os {fmtInt(d.grupos.length)} mais recentes — refine a busca com mais palavras.</p>}
      {grupos.map(g => (
        <section key={g.codigo} className="bg-white border border-gray-200 rounded-xl overflow-hidden">
          <button type="button" onClick={() => abrirLinha({ codigo: g.codigo })} className="w-full text-left px-4 py-3 hover:bg-sky-50 flex flex-wrap items-start gap-x-4 gap-y-1">
            <span className={`text-xs font-semibold px-2 py-0.5 rounded ${g.fase === 'proposta' ? 'bg-violet-100 text-violet-900' : 'bg-sky-100 text-sky-900'}`}>
              {g.fase === 'proposta' ? 'Agenda proposta' : 'Agenda checklist'}</span>
            <span className="font-semibold text-gray-900">{g.sem_checklist ? `Checklist ${g.codigo} (fora da planilha)` : `Checklist ${g.codigo}`}</span>
            <span className="text-sm text-gray-800">{g.cliente} · {g.uf}</span>
            <span className="text-xs text-gray-500">{g.modalidade}{g.cod_edital ? ` · edital ${g.cod_edital}` : ''}{g.cod_processo ? ` · processo ${g.cod_processo}` : ''}{g.data_abertura ? ` · abertura ${fmtDia(g.data_abertura)}` : ''}{g.valor_total ? ` · ${fmtMi(g.valor_total)}` : ''}</span>
            <span className="ml-auto text-xs text-brand-700 underline">linha do tempo</span>
          </button>
          <ItensDoGrupo g={g} />
        </section>))}
      {grupos.length === 0 && <p className="text-sm text-gray-600">Nada encontrado{fase ? ' nesta fase' : ''}. Os filtros gerais (consultor, regional, UF, cliente) também valem aqui.</p>}
    </div>
  )
}
