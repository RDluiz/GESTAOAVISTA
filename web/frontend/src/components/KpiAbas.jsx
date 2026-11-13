import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, ChevronDown, Download, ExternalLink, Filter, X } from 'lucide-react'
import {
  apagarKpiMotivo, conferirKpiDl, decidirKpiNaoCaptado, getKpiDlAndamento, getKpiMudancas, getKpiMudancasCargas,
  getKpiQualidade, getKpiDispensas, getKpiNaoCaptados, getKpiProdutosMolecula, getKpiSaldo,
  salvarKpiMotivo, salvarKpiProdutoMolecula,
} from '../api/kpi'
import { linhaCSV } from '../utils/format'
import { useRegrasOrgao } from '../hooks/useRegrasOrgao'
import { regrasDoOrgao, textoRegra, TIPOS_REGRA } from '../utils/regras'
import { clicouLinha, useLinhaDoTempo } from './KpiLinhaDoTempo'

/**
 * Abas do painel Processos KPI (fases 3 e 4) — o painel simulado de 23/10/2026
 * ligado aos dados reais. Toda regra mora no backend (services/kpi_painel.py,
 * services/kpi_nao_captados.py); aqui só há exibição.
 *
 * Datas chegam como "AAAA-MM-DD": fatiar a string evita o fuso do navegador
 * (tests/test_frontend_fuso.py).
 */

export const fmtDia = (s) => (s ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '—')
export const fmtInt = (n) => (n == null ? '—' : Number(n).toLocaleString('pt-BR'))
export const fmtPct = (n) => (n == null ? '—' : `${Number(n).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`)
export const fmtMi = (n) => {
  if (n == null) return '—'
  const v = Number(n)
  if (Math.abs(v) >= 1e6) return `R$ ${(v / 1e6).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} mi`
  if (Math.abs(v) >= 1e3) return `R$ ${Math.round(v / 1e3).toLocaleString('pt-BR')} mil`
  return `R$ ${v.toLocaleString('pt-BR', { maximumFractionDigits: 0 })}`
}

export function baixarCsv(nome, cabecalho, linhas) {
  const txt = '﻿' + [linhaCSV(cabecalho), ...linhas.map(linhaCSV)].join('\r\n')
  const url = URL.createObjectURL(new Blob([txt], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a'); a.href = url; a.download = nome; a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const pill = {
  ok: 'bg-emerald-100 text-emerald-800', neutro: 'bg-gray-100 text-gray-700',
  alerta: 'bg-amber-100 text-amber-800', ruim: 'bg-red-100 text-red-800', info: 'bg-sky-100 text-sky-900',
}
export const Pill = ({ tom = 'neutro', children }) => (
  <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap ${pill[tom]}`}>{children}</span>
)

export function Secao({ titulo, sub, acao, children }) {
  return (
    <section className="bg-white border border-gray-200 rounded-xl overflow-hidden">
      <div className="px-4 pt-4 pb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-gray-900">{titulo}</h2>
          {sub && <p className="text-xs text-gray-600 mt-0.5">{sub}</p>}
        </div>
        {acao}
      </div>
      {children}
    </section>
  )
}

export const BotaoCsv = ({ onClick }) => (
  <button type="button" onClick={onClick} className="inline-flex items-center gap-1.5 px-3 h-9 rounded-lg border border-gray-300 bg-white text-sm text-gray-700 hover:bg-gray-50">
    <Download size={14} /> Exportar
  </button>
)

export function Carregando({ erro }) {
  if (erro) return <div className="px-4 py-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-800">{erro}</div>
  return <div className="px-4 py-6 text-sm text-gray-600">Carregando...</div>
}

export function Card({ rotulo, valor, detalhe, tom }) {
  const cor = tom === 'ruim' ? 'text-red-700' : tom === 'alerta' ? 'text-amber-700' : 'text-brand-900'
  return (
    <div className="bg-white border border-gray-200 rounded-xl px-4 py-3 flex flex-col gap-1">
      <span className="text-xs font-semibold uppercase tracking-wide text-gray-500">{rotulo}</span>
      <span className={`text-2xl font-bold ${cor}`}>{valor}</span>
      {detalhe && <span className="text-xs text-gray-600">{detalhe}</span>}
    </div>
  )
}

export function Barra({ rotulo, valor, pct, largura, cor = '#0284c7' }) {
  return (
    <div className="grid items-center gap-3" style={{ gridTemplateColumns: 'minmax(120px, 160px) 1fr 120px' }}>
      <span className="text-sm text-gray-700">{rotulo}</span>
      <div className="h-3.5 bg-gray-100 rounded"><div className="h-3.5 rounded" style={{ width: `${Math.max(0, Math.min(100, largura))}%`, background: cor }} /></div>
      <span className="text-sm text-right tabular-nums"><b>{valor}</b>{pct ? <span className="text-gray-500"> · {pct}</span> : null}</span>
    </div>
  )
}

const pctDe = (a, b) => (b ? (a * 100) / b : 0)

// ═══ Filtros (consultor, regional, UF, cliente, período) ═══════════════════

export const FILTROS_VAZIOS = { consultor: '', regional: '', ufs: [], clientes: [], cliente: '', produto: '', de: '', ate: '' }

/** Filtros da tela → parâmetros da API (vazios ficam de fora). */
export function paramsDe(f) {
  const p = {}
  if (f.consultor) p.consultor = f.consultor
  if (f.regional) p.regional = f.regional
  if (f.ufs?.length) p.ufs = f.ufs.join(',')
  if (f.clientes?.length) p.clientes = f.clientes.join(',')
  if (f.cliente?.trim()) p.cliente = f.cliente.trim()
  if (f.produto?.trim()) p.produto = f.produto.trim()
  if (f.de) p.de = f.de
  if (f.ate) p.ate = f.ate
  return p
}

function SeletorUfs({ opcoes, valor, mudar }) {
  const [aberto, setAberto] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    const fora = (e) => { if (ref.current && !ref.current.contains(e.target)) setAberto(false) }
    document.addEventListener('mousedown', fora)
    return () => document.removeEventListener('mousedown', fora)
  }, [])
  const alterna = (uf) => mudar(valor.includes(uf) ? valor.filter(u => u !== uf) : [...valor, uf].sort())
  return (
    <div className="relative" ref={ref}>
      <button type="button" onClick={() => setAberto(a => !a)} aria-expanded={aberto}
        className="h-10 min-w-[120px] px-3 rounded-lg border border-gray-300 bg-white text-sm flex items-center justify-between gap-2">
        <span className="truncate">{valor.length ? valor.join(', ') : 'Todas as UFs'}</span><ChevronDown size={14} />
      </button>
      {aberto && (
        <div className="absolute z-30 mt-1 w-64 bg-white border border-gray-200 rounded-xl shadow-lg p-3">
          <div className="grid grid-cols-4 gap-1.5">
            {opcoes.map(uf => (
              <button key={uf} type="button" onClick={() => alterna(uf)}
                className={`h-8 rounded-md text-xs font-semibold border ${valor.includes(uf) ? 'bg-brand-700 text-white border-brand-700' : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'}`}>{uf}</button>
            ))}
          </div>
          {valor.length > 0 && <button type="button" onClick={() => mudar([])} className="mt-2 text-xs text-gray-600 underline">Limpar UFs</button>}
        </div>
      )}
    </div>
  )
}

const semAcento = (t) => String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
const fmtCnpj = (c) => (c && c.length === 14 ? `${c.slice(0, 2)}.${c.slice(2, 5)}.${c.slice(5, 8)}/${c.slice(8, 12)}-${c.slice(12)}` : c || '')

/**
 * Cliente pelo CNPJ. O nome do mesmo cliente muda entre o ERP, o checklist e o
 * PNCP ("DEPART DE LOGIS ESPLANADA DO MINIST" × "MINISTERIO DA SAUDE"); o CNPJ
 * não — e no PNCP o backend ainda segue os vínculos aprovados (UASG/CNPJ
 * publicador). Enter sem escolher da lista = "nome contém" (texto livre).
 */
function SeletorClientes({ opcoes, filtros, mudar }) {
  const [txt, setTxt] = useState('')
  const [aberto, setAberto] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    const fora = (e) => { if (ref.current && !ref.current.contains(e.target)) setAberto(false) }
    document.addEventListener('mousedown', fora)
    return () => document.removeEventListener('mousedown', fora)
  }, [])
  const sugestoes = useMemo(() => {
    const q = semAcento(txt).trim(), qd = txt.replace(/\D/g, '')
    let l = (opcoes?.clientes || []).filter(c => !filtros.clientes.includes(c.cnpj))
    if (filtros.ufs.length) l = l.filter(c => c.uf.split(', ').some(u => filtros.ufs.includes(u)))
    if (q) l = l.filter(c => [c.nome, ...(c.nomes || [])].some(n => semAcento(n).includes(q)) || (qd.length >= 3 && c.cnpj.includes(qd)))
    return l.slice(0, 40)
  }, [txt, opcoes, filtros.clientes, filtros.ufs])
  const add = (cnpj) => { mudar({ ...filtros, clientes: [...filtros.clientes, cnpj] }); setTxt(''); setAberto(false) }
  const texto = () => { if (txt.trim()) { mudar({ ...filtros, cliente: txt.trim() }); setTxt(''); setAberto(false) } }
  return (
    <div className="relative" ref={ref}>
      <input value={txt} onChange={e => { setTxt(e.target.value); setAberto(true) }} onFocus={() => setAberto(true)}
        onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); texto() } if (e.key === 'Escape') setAberto(false) }}
        placeholder="nome ou CNPJ" aria-label="Cliente" className="h-10 w-60 rounded-lg border border-gray-300 bg-white text-sm px-2" />
      {aberto && (
        <div className="absolute z-30 mt-1 w-[420px] max-w-[90vw] max-h-80 overflow-auto bg-white border border-gray-200 rounded-xl shadow-lg py-1">
          {txt.trim() && (
            <button type="button" onClick={texto} className="w-full text-left px-3 py-2 text-sm hover:bg-gray-50 border-b border-gray-100">
              Nome contém "<b>{txt.trim()}</b>" <span className="text-xs text-gray-500">(Enter)</span>
            </button>
          )}
          {sugestoes.map(c => (
            <button key={c.cnpj} type="button" onClick={() => add(c.cnpj)} className="w-full text-left px-3 py-2 hover:bg-sky-50">
              <div className="text-sm text-gray-900">{c.nome}</div>
              <div className="text-xs text-gray-500">{c.uf} · CNPJ {fmtCnpj(c.cnpj)} · {Number(c.itens).toLocaleString('pt-BR')} itens no checklist</div>
            </button>
          ))}
          {sugestoes.length === 0 && !txt.trim() && <div className="px-3 py-2 text-sm text-gray-500">Digite parte do nome ou do CNPJ.</div>}
        </div>
      )}
    </div>
  )
}

/**
 * Marca e/ou molécula ("keytruda", "pembrolizumabe"). O backend casa pelo nome
 * comercial OU pela molécula; a marca vira a molécula para chegar ao PNCP.
 * Aplica 600 ms depois de parar de digitar, ou no Enter.
 */
function CampoProduto({ opcoes, filtros, mudar }) {
  const [txt, setTxt] = useState(filtros.produto || '')
  useEffect(() => { setTxt(filtros.produto || '') }, [filtros.produto])
  useEffect(() => {
    const t = setTimeout(() => { if ((txt || '') !== (filtros.produto || '')) mudar({ ...filtros, produto: txt }) }, 600)
    return () => clearTimeout(t)
  }, [txt]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <input list="kpi-produtos" value={txt} onChange={e => setTxt(e.target.value)} aria-label="Produto ou molécula"
        onKeyDown={e => { if (e.key === 'Enter') mudar({ ...filtros, produto: txt }) }}
        placeholder="marca ou molécula" className="h-10 w-52 rounded-lg border border-gray-300 bg-white text-sm px-2" />
      <datalist id="kpi-produtos">{(opcoes?.produtos || []).slice(0, 1500).map(p => <option key={`${p.tipo}|${p.termo}`} value={p.termo}>{p.tipo} · {p.itens} itens</option>)}</datalist>
    </>
  )
}

export function ChipsClientes({ opcoes, filtros, mudar }) {
  const porCnpj = Object.fromEntries((opcoes?.clientes || []).map(c => [c.cnpj, c]))
  if (!filtros.clientes.length && !filtros.cliente) return null
  return (
    <div className="flex flex-wrap gap-1.5 items-center">
      <span className="text-xs text-gray-600">Clientes:</span>
      {filtros.clientes.map(cn => (
        <span key={cn} className="inline-flex items-center gap-1 pl-2.5 pr-1 h-7 rounded-full bg-sky-100 text-sky-900 text-xs font-semibold">
          {porCnpj[cn]?.nome || fmtCnpj(cn)} <span className="font-normal text-sky-800">{porCnpj[cn]?.uf}</span>
          <button type="button" aria-label="Tirar cliente" onClick={() => mudar({ ...filtros, clientes: filtros.clientes.filter(c => c !== cn) })}
            className="w-5 h-5 rounded-full hover:bg-sky-200 flex items-center justify-center"><X size={12} /></button>
        </span>
      ))}
      {filtros.cliente && (
        <span className="inline-flex items-center gap-1 pl-2.5 pr-1 h-7 rounded-full bg-gray-100 text-gray-800 text-xs font-semibold">
          nome contém "{filtros.cliente}"
          <button type="button" aria-label="Tirar texto" onClick={() => mudar({ ...filtros, cliente: '' })}
            className="w-5 h-5 rounded-full hover:bg-gray-200 flex items-center justify-center"><X size={12} /></button>
        </span>
      )}
    </div>
  )
}

/**
 * Barra de filtros comum a todas as abas. O consultor começa no consultor
 * escolhido no menu lateral; quem tem setor fixo não troca (o backend aplica o
 * setor de qualquer jeito — filtro de tela só estreita).
 */
export function BarraFiltros({ opcoes, filtros, mudar, setorFixo }) {
  const set = (k) => (e) => mudar({ ...filtros, [k]: e.target.value })
  const consultorSel = opcoes?.consultores?.find(c => c.nome === filtros.consultor)
  const ativos = ['consultor', 'regional', 'cliente', 'produto', 'de', 'ate'].filter(k => filtros[k]).length
    + (filtros.ufs.length ? 1 : 0) + (filtros.clientes.length ? 1 : 0)
  const campo = 'h-10 rounded-lg border border-gray-300 bg-white text-sm px-2'
  const rotulo = 'flex flex-col gap-1 text-xs font-semibold text-gray-600'
  return (
    <div className="bg-white border border-gray-200 rounded-xl p-3 flex flex-col gap-2">
      <span className="flex items-center gap-1.5 text-sm font-semibold text-gray-800"><Filter size={15} /> Filtros — valem para todas as abas</span>
      <div className="flex flex-wrap items-end gap-3">
                <label className={rotulo}>Consultor
          <select value={filtros.consultor} onChange={set('consultor')} disabled={!!setorFixo} className={`${campo} min-w-[150px] disabled:bg-gray-50`}>
            {!setorFixo && <option value="">Todos</option>}
            {(opcoes?.consultores || []).map(c => <option key={c.nome} value={c.nome}>{c.nome}</option>)}
            {setorFixo && !opcoes?.consultores?.some(c => c.nome === setorFixo) && <option value={setorFixo}>{setorFixo}</option>}
          </select>
        </label>
        <label className={rotulo}>Regional da planilha
          <select value={filtros.regional} onChange={set('regional')} className={`${campo} min-w-[160px]`}>
            <option value="">Todas</option>
            {(opcoes?.regionais || []).map(r => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
        <div className={rotulo}>UF<SeletorUfs opcoes={opcoes?.ufs || []} valor={filtros.ufs} mudar={(ufs) => mudar({ ...filtros, ufs })} /></div>
        <div className={rotulo}>Cliente<SeletorClientes opcoes={opcoes} filtros={filtros} mudar={mudar} /></div>
        <div className={rotulo}>Produto / molécula<CampoProduto opcoes={opcoes} filtros={filtros} mudar={mudar} /></div>
        <div className={rotulo}>Abertura do checklist
          <span className="flex items-center gap-1.5">
            <input type="date" aria-label="Abertura de" value={filtros.de} onChange={set('de')} className={`${campo} w-[150px]`} />
            <span className="text-gray-500 font-normal">a</span>
            <input type="date" aria-label="Abertura até" value={filtros.ate} onChange={set('ate')} className={`${campo} w-[150px]`} />
          </span>
        </div>
        {ativos > 0 && (
          <button type="button" onClick={() => mudar({ ...FILTROS_VAZIOS, consultor: setorFixo || '' })}
            className="h-10 px-3 rounded-lg text-sm text-gray-700 hover:bg-gray-100 inline-flex items-center gap-1"><X size={14} /> Limpar</button>
        )}
      </div>
      <ChipsClientes opcoes={opcoes} filtros={filtros} mudar={mudar} />
      {filtros.produto && (
        <p className="text-xs text-gray-600">Produto/molécula "<b>{filtros.produto}</b>": casa pelo nome comercial (checklist, proposta, contrato) ou pela molécula; no PNCP, que só tem molécula, vale a molécula. O aviso de títulos vencidos não usa este filtro.</p>
      )}
      {filtros.clientes.length > 0 && (
        <p className="text-xs text-gray-600">Cliente pelo CNPJ: vale no checklist, nos contratos e no PNCP — lá também pelos vínculos aprovados em Vínculos PNCP (quem publica nem sempre é quem compra).</p>
      )}
      {consultorSel && (
        <p className="text-xs text-gray-600">
          {consultorSel.nome}: {consultorSel.ufs.length ? consultorSel.ufs.join(', ') : 'sem UF'}
          {consultorSel.clientes_exclusivos ? ` · ${consultorSel.clientes_exclusivos} clientes exclusivos` : ''}
          {' '}— mesma regra de consultor das outras telas (clientes exclusivos de outro consultor saem; os dele entram em qualquer UF).
        </p>
      )}
      {!filtros.de && !filtros.ate && <p className="text-xs text-gray-500">Período padrão do funil: abertura desde 01/01/2025 até 90 dias atrás (folga para o item virar nota).</p>}
    </div>
  )
}

// ═══ Visão geral ═══════════════════════════════════════════════════════════

export function VisaoGeral({ dados, irPara }) {
  if (!dados) return <Carregando />
  if (dados.vazio) return <div className="text-sm text-gray-600">Ainda não há carga da planilha.</div>
  const dl = dados.dl || {}
  const t = dados.titulos || {}
  const nc = dados.nao_captados || {}
  const cores = ['#7dd3fc', '#38bdf8', '#0284c7', '#0c4a6e']
  const passos = [
    ['Entrou no checklist', dl.checklist], ['Cotado', dl.cotados], ['Ganho', dl.ganhos], ['Vendeu', dl.vendeu],
  ]
  const modalidades = [...(dados.modalidades || [])].sort((a, b) => (b.pct_ganho_venda || 0) - (a.pct_ganho_venda || 0))
  const maior = Math.max(...modalidades.map(m => m.pct_ganho_venda || 0), 1)
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))' }}>
        <Card rotulo="Dispensa → venda" valor={fmtPct(dl.pct_checklist_venda)}
          detalhe={`${fmtInt(dl.vendeu)} de ${fmtInt(dl.checklist)} itens do checklist viraram nota · ${fmtPct(dl.pct_ganho_venda)} dos ganhos`} />
        <Card rotulo="DL ganha sem venda" valor={fmtMi(dados.dl_sem_venda?.valor_total)} tom="alerta"
          detalhe={`${fmtInt(dados.dl_sem_venda?.total)} itens com contrato e nenhuma nota · ${fmtInt(dados.dl_sem_venda?.com_motivo)} com motivo`} />
        <Card rotulo="Não captados no PNCP" valor={fmtInt(nc.total)} tom={nc.total ? 'ruim' : undefined}
          detalhe={`contratações com molécula que já cotamos · ${fmtInt(nc.abertos)} abertas hoje${nc.edital_sem_o_item ? ` · mais ${fmtInt(nc.edital_sem_o_item)} editais captados sem o item` : ''}`} />
        <Card rotulo="Saldo vence em 90 dias" valor={fmtMi(dados.saldo?.saldo_total)}
          detalhe={`${fmtMi(dados.saldo?.saldo_sem_nota)} em itens sem nenhuma nota`} />
      </div>

      {t.checklists > 0 && (
        <div className="px-4 py-3 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-900 flex flex-wrap items-center gap-x-3 gap-y-1">
          <AlertTriangle size={16} className="flex-shrink-0" />
          <span><b>{fmtInt(t.checklists)} checklists</b> abertos desde {fmtDia(t.desde)} são de clientes com título vencido há mais de 30 dias.</span>
          {t.clientes?.[0] && (
            <span>{t.clientes[0].cliente} ({t.clientes[0].uf}) tem {fmtInt(t.clientes[0].checklists)} e {fmtMi(t.clientes[0].valor_vencido)} vencidos há {fmtInt(t.clientes[0].dias_atraso)} dias.</span>
          )}
          <Link to="/titulos" className="font-semibold text-amber-900 underline">Ver em Títulos</Link>
        </div>
      )}

      <div className="grid gap-4" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))' }}>
        <Secao titulo="Funil da dispensa" sub={`Abertura de ${fmtDia(dados.de)} a ${fmtDia(dados.ate)} · com os filtros acima`}>
          <div className="px-4 pb-4 flex flex-col gap-2.5">
            {passos.map(([r, v], i) => (
              <Barra key={r} rotulo={r} valor={fmtInt(v)} pct={i ? fmtPct(pctDe(v, dl.checklist)) : ''}
                largura={pctDe(v, dl.checklist)} cor={cores[i]} />
            ))}
            <p className="text-xs text-gray-500">Vendeu = item com contrato (mesmo CNPJ, processo e item) e quantidade faturada maior que zero.</p>
          </div>
        </Secao>
        <Secao titulo="Ganho → venda por modalidade" sub="Referência: todas as regionais e clientes · mesma regra e período">
          <div className="px-4 pb-4 flex flex-col gap-2.5">
            {modalidades.map(m => (
              <Barra key={m.chave} rotulo={m.chave} valor={fmtPct(m.pct_ganho_venda)} largura={(m.pct_ganho_venda || 0) * 100 / maior}
                cor={m.chave === 'Dispensa' ? '#b45309' : '#0284c7'} />
            ))}
            <p className="text-xs text-gray-500">
              Mediana até a 1ª nota: {modalidades.filter(m => m.dias_1a_nf_mediana != null)
                .map(m => `${m.chave.toLowerCase()} ${fmtInt(m.dias_1a_nf_mediana)} dias`).join(' · ')}
            </p>
          </div>
        </Secao>
      </div>

      <Secao titulo="Abertos hoje e não captados" sub="Os que fecham primeiro"
        acao={<button type="button" onClick={() => irPara('nc')} className="text-sm font-semibold text-brand-700 hover:underline">Ver os {fmtInt(nc.total)}</button>}>
        <TabelaNc itens={nc.top_abertos || []} />
      </Secao>

      <p className="text-xs text-gray-500">
        Ligação com contratos: {fmtPct(dados.ligacao?.aceitacao?.pct_ganhos_com_contrato)} dos itens ganhos até {fmtDia(dados.ligacao?.aceitacao?.corte)} (meta 92%).
        Fontes: planilha KPI, contratos, vendas, títulos e o radar do PNCP do sistema (Prospecção, Oportunidades, Cruzamentos).
      </p>
    </div>
  )
}

// ═══ Dispensas ═════════════════════════════════════════════════════════════

const ROTULO_POR = { uf: 'UF', regional: 'Regional', cliente: 'Cliente', modalidade: 'Modalidade' }

export function Dispensas({ filtros }) {
  const abrir = useLinhaDoTempo()
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  const [editando, setEditando] = useState(null)
  const [por, setPor] = useState('uf')
  const chave = JSON.stringify(filtros) + por
  const carregar = () => getKpiDispensas({ ...paramsDe(filtros), por }).then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  useEffect(() => { setD(null); setErro(''); carregar() }, [chave]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <Carregando erro={erro} />
  if (d.vazio) return <div className="text-sm text-gray-600">Ainda não há carga da planilha.</div>
  const f = d.por_uf, sv = d.sem_venda
  const linhas = [...(f.linhas || []), { chave: 'Total', ...f.total, total: true }]
  const exportarUf = () => baixarCsv(`dispensa_por_${por}.csv`,
    [ROTULO_POR[por], 'Checklist', 'Cotados', 'Ganhos', 'Vendeu', '% checklist→venda', '% cotado→venda', '% ganho→venda', 'Faturado'],
    linhas.map(l => [l.chave, l.checklist, l.cotados, l.ganhos, l.vendeu, l.pct_checklist_venda, l.pct_cotado_venda, l.pct_ganho_venda, l.faturado]))
  const exportarSv = () => baixarCsv('dl_ganha_sem_venda.csv',
    ['Cliente', 'UF', 'Edital', 'Produto', 'Contrato', 'Valor contratado', 'Vigência', 'Motivo', 'Detalhe', 'Registrado por'],
    sv.itens.map(i => [i.cliente, i.uf, i.edital, i.produto, i.contrato, i.valor_contratado, i.vigencia, i.motivo?.motivo, i.motivo?.texto, i.motivo?.usuario]))
  return (
    <div className="flex flex-col gap-4">
      <Secao titulo={`Dispensa por ${ROTULO_POR[por].toLowerCase()}`}
        sub={`Checklist → cotado → ganho → vendeu · abertura de ${fmtDia(f.de)} a ${fmtDia(f.ate)}${f.linhas_total ? ` · mostrando os ${fmtInt(f.linhas.length)} maiores de ${fmtInt(f.linhas_total)}` : ''}`}
        acao={<div className="flex gap-2 items-center">
          <select value={por} onChange={e => setPor(e.target.value)} aria-label="Agrupar por" className="h-9 rounded-lg border border-gray-300 text-sm px-2">
            {Object.entries(ROTULO_POR).map(([k, r]) => <option key={k} value={k}>Agrupar por {r.toLowerCase()}</option>)}
          </select><BotaoCsv onClick={exportarUf} /></div>}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-xs text-gray-600"><tr>
              <th className="text-left px-4 py-2">{ROTULO_POR[por]}</th><th className="text-right px-3 py-2">Checklist</th><th className="text-right px-3 py-2">Cotados</th>
              <th className="text-right px-3 py-2">Ganhos</th><th className="text-right px-3 py-2">Vendeu</th>
              <th className="text-right px-3 py-2">% checklist → venda</th><th className="text-right px-3 py-2">% ganho → venda</th>
              <th className="text-right px-4 py-2">Faturado</th></tr></thead>
            <tbody>{linhas.map(l => (
              <tr key={l.chave} className={`border-t border-gray-100 ${l.total ? 'font-semibold bg-gray-50' : ''}`}>
                <td className="px-4 py-2">{l.chave}</td><td className="text-right px-3 py-2">{fmtInt(l.checklist)}</td>
                <td className="text-right px-3 py-2">{fmtInt(l.cotados)}</td><td className="text-right px-3 py-2">{fmtInt(l.ganhos)}</td>
                <td className="text-right px-3 py-2">{fmtInt(l.vendeu)}</td><td className="text-right px-3 py-2">{fmtPct(l.pct_checklist_venda)}</td>
                <td className="text-right px-3 py-2">{fmtPct(l.pct_ganho_venda)}</td><td className="text-right px-4 py-2">{fmtMi(l.faturado)}</td>
              </tr>))}</tbody>
          </table>
        </div>
      </Secao>

      <Secao titulo="DL ganha, com contrato, sem nenhuma nota"
        sub={`${fmtInt(sv.total)} itens · ${fmtMi(sv.valor_total)} contratados · ${fmtInt(sv.com_motivo)} com motivo registrado · maiores valores primeiro`}
        acao={<BotaoCsv onClick={exportarSv} />}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-xs text-gray-600"><tr>
              <th className="text-left px-4 py-2">Cliente</th><th className="text-left px-3 py-2">Edital</th><th className="text-left px-3 py-2">Produto</th>
              <th className="text-left px-3 py-2">Contrato</th><th className="text-right px-3 py-2">Valor contratado</th>
              <th className="text-left px-3 py-2">Vigência</th><th className="text-left px-4 py-2">Motivo</th></tr></thead>
            <tbody>{sv.itens.map(i => (
              <tr key={i.chave} onClick={e => clicouLinha(e, () => abrir({ aba: 'cl', chave: i.chave }))} title="Clique para ver a linha do tempo"
                className="border-t border-gray-100 align-top cursor-pointer hover:bg-sky-50">
                <td className="px-4 py-2 min-w-[200px]">{i.cliente}<div className="text-xs text-gray-500">{i.uf}</div></td>
                <td className="px-3 py-2 whitespace-nowrap">{i.edital || '—'}</td>
                <td className="px-3 py-2">{i.produto}</td>
                <td className="px-3 py-2 whitespace-nowrap">{i.contrato}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap">{fmtMi(i.valor_contratado)}</td>
                <td className="px-3 py-2">{i.vigencia ? <Pill tom={i.vencido ? 'ruim' : 'ok'}>{i.vencido ? 'venceu' : 'vence'} {fmtDia(i.vigencia)}</Pill> : '—'}</td>
                <td className="px-4 py-2 min-w-[190px]">
                  {editando === i.chave
                    ? <FormMotivo item={i} motivos={sv.motivos} fechar={() => setEditando(null)} salvo={() => { setEditando(null); carregar() }} />
                    : i.motivo
                      ? <button type="button" onClick={() => setEditando(i.chave)} className="text-left">
                          <Pill tom="info">{i.motivo.motivo}</Pill>
                          {i.motivo.texto && <div className="text-xs text-gray-600 mt-1">{i.motivo.texto}</div>}
                          <div className="text-xs text-gray-500 mt-0.5">{i.motivo.usuario} · {fmtDia(i.motivo.em)}</div>
                        </button>
                      : <button type="button" onClick={() => setEditando(i.chave)} className="px-3 h-8 rounded-lg border border-brand-600 text-brand-700 text-xs font-semibold hover:bg-brand-50">Registrar motivo</button>}
                </td>
              </tr>))}
              {sv.itens.length === 0 && <tr><td colSpan={7} className="px-4 py-6 text-center text-gray-500">Nenhuma DL ganha sem venda neste filtro.</td></tr>}
            </tbody>
          </table>
        </div>
      </Secao>
    </div>
  )
}

function FormMotivo({ item, motivos, fechar, salvo }) {
  const [motivo, setMotivo] = useState(item.motivo?.motivo || motivos[0])
  const [texto, setTexto] = useState(item.motivo?.texto || '')
  const [erro, setErro] = useState('')
  const [salvando, setSalvando] = useState(false)
  const salvar = () => {
    setSalvando(true); setErro('')
    salvarKpiMotivo(item.chave, motivo, texto).then(salvo)
      .catch(e => setErro(e?.response?.data?.detail || e.message)).finally(() => setSalvando(false))
  }
  const apagar = () => apagarKpiMotivo(item.chave).then(salvo).catch(e => setErro(e?.response?.data?.detail || e.message))
  return (
    <div className="flex flex-col gap-1.5">
      <select value={motivo} onChange={e => setMotivo(e.target.value)} className="h-8 rounded border border-gray-300 text-xs px-2">
        {motivos.map(m => <option key={m}>{m}</option>)}
      </select>
      <input value={texto} onChange={e => setTexto(e.target.value)} placeholder={motivo === 'Outro' ? 'Descreva (obrigatório)' : 'Detalhe (opcional)'}
        className="h-8 rounded border border-gray-300 text-xs px-2" />
      {erro && <span className="text-xs text-red-700">{erro}</span>}
      <div className="flex gap-1.5">
        <button type="button" disabled={salvando} onClick={salvar} className="px-2.5 h-7 rounded bg-brand-700 text-white text-xs font-semibold disabled:opacity-50">Salvar</button>
        <button type="button" onClick={fechar} className="px-2.5 h-7 rounded border border-gray-300 text-xs">Cancelar</button>
        {item.motivo && <button type="button" onClick={apagar} className="px-2.5 h-7 rounded text-xs text-red-700">Apagar</button>}
      </div>
    </div>
  )
}

// ═══ Não captados ══════════════════════════════════════════════════════════

const ROTULO_CLASSE = {
  nao_captado: 'Não captados', edital_sem_o_item: 'Edital captado, item não',
  data_remarcada: 'Captado (data remarcada)', captado: 'Captados',
}

/** Selo(s) da regra do órgão; nada quando o órgão não tem regra. */
function AvisoRegra({ regras, orgao }) {
  const achadas = regrasDoOrgao(regras, orgao)
  if (!achadas.length) return null
  return (
    <div className="mt-1 flex flex-col gap-0.5">
      {achadas.map(r => (
        <span key={r.id} title={r.texto || ''}
          className={'inline-block self-start px-1.5 py-0.5 rounded border text-[11px] font-semibold ' + (TIPOS_REGRA[r.tipo]?.cor || '')}>
          {TIPOS_REGRA[r.tipo]?.rotulo || r.tipo}{r.texto ? <span className="font-normal"> — {r.texto}</span> : null}
        </span>
      ))}
    </div>
  )
}

function TabelaNc({ itens, decidir }) {
  // Aviso do painel de Regras (11/11/2026): edital não captado de órgão com
  // regra de captação (não cotar, inadimplente, só exclusivos…).
  const regrasOrgao = useRegrasOrgao()
  const abrir = useLinhaDoTempo()
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-gray-50 text-xs text-gray-600"><tr>
          <th className="text-left px-4 py-2">Órgão</th><th className="text-left px-3 py-2">UF</th>
          <th className="text-left px-3 py-2">Moléculas que já cotamos</th><th className="text-left px-3 py-2">Modalidade</th>
          <th className="text-left px-3 py-2">Fim da proposta</th><th className="text-left px-3 py-2">Conferência</th>
          {decidir && <th className="text-left px-4 py-2">Decisão</th>}</tr></thead>
        <tbody>{itens.map(r => (
          <tr key={r.numero_controle}
            onClick={r.codigo_checklist ? e => clicouLinha(e, () => abrir({ codigo: r.codigo_checklist })) : undefined}
            title={r.codigo_checklist ? `Clique para ver a linha do tempo do checklist ${r.codigo_checklist}` : undefined}
            className={`border-t border-gray-100 align-top ${r.codigo_checklist ? 'cursor-pointer hover:bg-sky-50' : ''}`}>
            <td className="px-4 py-2 min-w-[200px]">{r.orgao}{r.unidade ? <div className="text-xs text-gray-500">{r.unidade}</div> : null}
              <AvisoRegra regras={regrasOrgao} orgao={{ cnpj: r.cnpj_orgao, orgao: r.orgao, unidade: r.unidade, uf: r.uf }} />
              {r.link && <a href={r.link} target="_blank" rel="noreferrer" className="text-xs inline-flex items-center gap-1 mt-0.5">PNCP <ExternalLink size={11} /></a>}</td>
            <td className="px-3 py-2">{r.uf}</td>
            <td className="px-3 py-2">{r.moleculas}</td>
            <td className="px-3 py-2 whitespace-nowrap">{r.modalidade}</td>
            <td className="px-3 py-2 whitespace-nowrap">{r.encerramento ? fmtDia(r.encerramento) : `pub. ${fmtDia(r.data_publicacao)}`}
              {r.aberto ? <div><Pill tom="ok">aberto</Pill></div> : null}</td>
            <td className="px-3 py-2">{r.orgao_no_checklist ? <Pill tom="alerta">Órgão que já cotamos</Pill> : <Pill>Órgão novo</Pill>}
              {r.codigo_checklist && <div className="text-xs text-gray-500 mt-0.5">checklist {r.codigo_checklist} ({r.casou_por})</div>}</td>
            {decidir && (
              <td className="px-4 py-2 whitespace-nowrap">
                {r.decisao
                  ? <span className="flex items-center gap-2"><Pill tom="info">{r.decisao === 'ja_captado' ? 'Já captado' : 'Não é nosso'}</Pill>
                      <button type="button" onClick={() => decidir(r, null)} className="text-xs text-gray-600 underline">desfazer</button></span>
                  : <span className="flex gap-1.5">
                      <button type="button" onClick={() => decidir(r, 'ja_captado')} className="px-2.5 h-7 rounded border border-gray-300 text-xs hover:bg-gray-50">Já captado</button>
                      <button type="button" onClick={() => decidir(r, 'nao_e_nosso')} className="px-2.5 h-7 rounded border border-gray-300 text-xs hover:bg-gray-50">Não é nosso</button>
                    </span>}
              </td>)}
          </tr>))}
          {itens.length === 0 && <tr><td colSpan={7} className="px-4 py-6 text-center text-gray-500">Nada neste filtro.</td></tr>}
        </tbody>
      </table>
    </div>
  )
}

// ═══ De-para produto comercial → molécula ══════════════════════════════════

const ROTULO_ORIGEM = { manual: 'Manual', catalogo: 'Catálogo (marca)', nome_generico: 'Genérico no nome' }

function LinhaDePara({ r, salvo }) {
  const [pa, setPa] = useState(r.origem === 'pendente' ? '' : (r.principio_ativo || ''))
  const [estado, setEstado] = useState('')
  const salvar = (valor) => {
    setEstado('salvando')
    salvarKpiProdutoMolecula(r.chave, r.produto, valor)
      .then(() => { setEstado(''); salvo() })
      .catch(e => setEstado(e?.response?.data?.detail || e.message))
  }
  return (
    <tr className="border-t border-gray-100 align-top">
      <td className="px-4 py-2 min-w-[220px]">{r.produto}<div className="text-xs text-gray-500">item {r.chave.startsWith('N:') ? 'sem código' : r.chave}</div></td>
      <td className="px-3 py-2 text-right">{fmtInt(r.itens)}</td>
      <td className="px-3 py-2">{r.origem === 'pendente' ? <Pill tom="alerta">Sem molécula</Pill> : <Pill tom={r.origem === 'manual' ? 'info' : 'neutro'}>{ROTULO_ORIGEM[r.origem]}</Pill>}
        {r.usuario && <div className="text-xs text-gray-500 mt-0.5">{r.usuario} · {fmtDia(r.em)}</div>}</td>
      <td className="px-4 py-2 min-w-[300px]">
        <div className="flex gap-1.5">
          <input list="kpi-moleculas" value={pa} onChange={e => setPa(e.target.value)} placeholder="princípio ativo"
            aria-label={`Molécula de ${r.produto}`} className="h-8 flex-1 rounded border border-gray-300 text-xs px-2" />
          <button type="button" disabled={!pa.trim() || estado === 'salvando'} onClick={() => salvar(pa)}
            className="px-2.5 h-8 rounded bg-brand-700 text-white text-xs font-semibold disabled:opacity-40">Salvar</button>
          {r.origem === 'manual' && <button type="button" onClick={() => salvar('')} className="px-2 h-8 rounded text-xs text-gray-600 underline">desfazer</button>}
        </div>
        {estado && estado !== 'salvando' && <div className="text-xs text-red-700 mt-1">{estado}</div>}
        {estado === 'salvando' && <div className="text-xs text-gray-600 mt-1">Salvando e refazendo os não captados...</div>}
      </td>
    </tr>
  )
}

/**
 * Produtos do checklist cuja molécula o sistema não acha pelo código do item
 * (services/kpi_produtos.py). Sem molécula, o item não entra no cruzamento com
 * o PNCP. O automático (catálogo pela marca, genérico no nome) já vale; o
 * manual vence sempre e não é apagado pela recarga.
 */
function DeParaProdutos({ mudou }) {
  const [d, setD] = useState(null)
  const [aberto, setAberto] = useState(false)
  const [verAuto, setVerAuto] = useState(false)
  const carregar = () => getKpiProdutosMolecula().then(setD).catch(() => setD({ pendentes: [], automaticos: [], manuais: [], moleculas_conhecidas: [] }))
  useEffect(() => { carregar() }, [])
  if (!d) return null
  const pend = d.pendentes.reduce((a, r) => a + (r.itens || 0), 0)
  const linhas = verAuto ? [...d.manuais, ...d.automaticos] : d.pendentes
  return (
    <Secao titulo={`Produtos do checklist sem molécula (${fmtInt(d.pendentes.length)})`}
      sub={`O checklist traz o nome comercial; a molécula vem do código do item (proposta e contratos). Estes ${fmtInt(d.pendentes.length)} produtos (${fmtInt(pend)} itens) não resolvem assim e ficam fora do cruzamento com o PNCP. ${fmtInt(d.automaticos.length)} outros foram resolvidos sozinhos pelo catálogo ou pelo nome genérico; ${fmtInt(d.manuais.length)} preenchidos à mão.`}
      acao={<button type="button" onClick={() => setAberto(a => !a)} className="px-3 h-9 rounded-lg border border-gray-300 bg-white text-sm text-gray-700 hover:bg-gray-50 inline-flex items-center gap-1.5">
        {aberto ? 'Fechar' : 'Preencher'} <ChevronDown size={14} className={aberto ? 'rotate-180' : ''} /></button>}>
      {aberto && (
        <>
          <div className="px-4 pb-2 flex gap-2">
            <button type="button" onClick={() => setVerAuto(false)} className={`px-3 h-8 rounded-full text-xs font-semibold border ${!verAuto ? 'bg-brand-700 text-white border-brand-700' : 'bg-white text-gray-700 border-gray-300'}`}>Sem molécula ({fmtInt(d.pendentes.length)})</button>
            <button type="button" onClick={() => setVerAuto(true)} className={`px-3 h-8 rounded-full text-xs font-semibold border ${verAuto ? 'bg-brand-700 text-white border-brand-700' : 'bg-white text-gray-700 border-gray-300'}`}>Já resolvidos — conferir ({fmtInt(d.automaticos.length + d.manuais.length)})</button>
          </div>
          <datalist id="kpi-moleculas">{d.moleculas_conhecidas.map(m => <option key={m} value={m} />)}</datalist>
          <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-xs text-gray-600 sticky top-0"><tr>
                <th className="text-left px-4 py-2">Produto (nome comercial)</th><th className="text-right px-3 py-2">Itens</th>
                <th className="text-left px-3 py-2">Origem</th><th className="text-left px-4 py-2">Molécula</th></tr></thead>
              <tbody>{linhas.map(r => <LinhaDePara key={r.chave} r={r} salvo={() => { carregar(); mudou?.() }} />)}
                {linhas.length === 0 && <tr><td colSpan={4} className="px-4 py-6 text-center text-gray-500">Nada aqui.</td></tr>}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Secao>
  )
}

export function NaoCaptados({ filtros }) {
  const regrasOrgao = useRegrasOrgao()
  const [classe, setClasse] = useState('nao_captado')
  const [abertos, setAbertos] = useState(false)
  const [decididos, setDecididos] = useState(false)
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  const params = { ...paramsDe(filtros), classe, somente_abertos: abertos, incluir_decididos: decididos, limite: 2000 }
  const carregar = () => getKpiNaoCaptados(params).then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  useEffect(() => { setD(null); setErro(''); carregar() }, [JSON.stringify(filtros), classe, abertos, decididos]) // eslint-disable-line react-hooks/exhaustive-deps
  const decidir = (r, decisao) => decidirKpiNaoCaptado(r.numero_controle, decisao).then(carregar)
    .catch(e => setErro(e?.response?.data?.detail || e.message))
  const c = d?.contagem || {}
  const chip = (on) => `px-3 h-8 rounded-full text-xs font-semibold border ${on ? 'bg-brand-700 text-white border-brand-700' : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'}`
  const exportar = () => baixarCsv(`pncp_${classe}.csv`,
    ['Órgão', 'UF', 'Moléculas', 'Modalidade', 'Publicação', 'Fim da proposta', 'Órgão já cotado', 'Checklist', 'Decisão', 'Link', 'Regra do órgão'],
    (d?.itens || []).map(r => [r.orgao, r.uf, r.moleculas, r.modalidade, r.data_publicacao, r.encerramento,
      r.orgao_no_checklist ? 'sim' : 'não', r.codigo_checklist, r.decisao, r.link,
      textoRegra(regrasOrgao, { cnpj: r.cnpj_orgao, orgao: r.orgao, unidade: r.unidade, uf: r.uf })]))
  return (
    <div className="flex flex-col gap-4">
    <DeParaProdutos mudou={carregar} />
    <Secao titulo="Contratações do PNCP × checklist"
      sub="Mesma UF, órgão compatível (CNPJ, raiz, vínculo aprovado, UASG ou nome), abertura a até 7 dias do fim da proposta e molécula em comum. Universo: o radar do PNCP do sistema, desde 2025."
      acao={<BotaoCsv onClick={exportar} />}>
      <div className="px-4 pb-3 flex flex-wrap gap-2 items-center">
        {Object.keys(ROTULO_CLASSE).map(k => (
          <button key={k} type="button" className={chip(classe === k)} onClick={() => setClasse(k)}>
            {ROTULO_CLASSE[k]} ({fmtInt(c[k] || 0)})
          </button>))}
        <label className="flex items-center gap-1.5 text-xs text-gray-700 ml-2"><input type="checkbox" checked={abertos} onChange={e => setAbertos(e.target.checked)} /> Só abertos hoje{d ? ` (${fmtInt(d.abertos)})` : ''}</label>
        <label className="flex items-center gap-1.5 text-xs text-gray-700"><input type="checkbox" checked={decididos} onChange={e => setDecididos(e.target.checked)} /> Mostrar decididos ({fmtInt(d?.decididos || 0)})</label>
      </div>
      {!d ? <Carregando erro={erro} /> : (
        <>
          {erro && <div className="mx-4 mb-2 text-sm text-red-700">{erro}</div>}
          <TabelaNc itens={d.itens} decidir={decidir} />
          {d.total > d.itens.length && <p className="px-4 py-2 text-xs text-gray-500">Mostrando {fmtInt(d.itens.length)} de {fmtInt(d.total)}. Use Exportar ou filtre.</p>}
          <p className="px-4 py-2 text-xs text-gray-500">Calculado em {fmtDia(d.calculado_em)} {d.calculado_em?.slice(11, 16)} — refeito a cada carga da planilha e uma vez por dia.</p>
        </>
      )}
    </Secao>
    </div>
  )
}

// ═══ Saldo a vencer ════════════════════════════════════════════════════════

export function SaldoVencer({ filtros }) {
  const abrir = useLinhaDoTempo()
  const [dias, setDias] = useState(90)
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  useEffect(() => {
    setD(null)
    setErro('')
    getKpiSaldo({ ...paramsDe(filtros), dias }).then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  }, [JSON.stringify(filtros), dias]) // eslint-disable-line react-hooks/exhaustive-deps
  const exportar = () => baixarCsv(`saldo_vence_${dias}d.csv`,
    ['Órgão', 'UF', 'Contrato', 'Produto', 'Vigência', 'Dias', 'Qtd contratada', 'Qtd faturada', 'Saldo (qtd)', 'Saldo R$'],
    (d?.itens || []).map(r => [r.orgao, r.uf, r.contrato, r.produto, r.vigencia, r.dias, r.qtd_contratada, r.faturado, r.saldo, r.saldo_rs]))
  return (
    <Secao titulo={`Saldo que vence em até ${dias} dias`}
      sub={d ? `${fmtInt(d.total)} itens · ${fmtMi(d.saldo_total)} de saldo · ${fmtMi(d.saldo_sem_nota)} em itens sem nenhuma nota · contratos vigentes assinados desde 2025 · menos dias primeiro` : ''}
      acao={<div className="flex gap-2 items-center">
        <select value={dias} onChange={e => setDias(Number(e.target.value))} className="h-9 rounded-lg border border-gray-300 text-sm px-2">
          {[30, 60, 90, 180].map(n => <option key={n} value={n}>{n} dias</option>)}
        </select><BotaoCsv onClick={exportar} /></div>}>
      {!d ? <Carregando erro={erro} /> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-xs text-gray-600"><tr>
              <th className="text-left px-4 py-2">Órgão</th><th className="text-left px-3 py-2">UF</th><th className="text-left px-3 py-2">Contrato</th>
              <th className="text-left px-3 py-2">Produto</th><th className="text-left px-3 py-2">Vence em</th>
              <th className="text-right px-3 py-2">Já faturado</th><th className="text-right px-4 py-2">Saldo</th></tr></thead>
            <tbody>{d.itens.map(r => (
              <tr key={r.id} onClick={e => clicouLinha(e, () => abrir({ contrato_id: r.id }))} title="Clique para ver a linha do tempo"
                className="border-t border-gray-100 cursor-pointer hover:bg-sky-50">
                <td className="px-4 py-2">{r.orgao}</td><td className="px-3 py-2">{r.uf}</td>
                <td className="px-3 py-2 whitespace-nowrap">{r.contrato}</td><td className="px-3 py-2">{r.produto}</td>
                <td className="px-3 py-2"><Pill tom={r.dias <= 15 ? 'ruim' : r.dias <= 45 ? 'alerta' : 'neutro'}>{r.dias} dias</Pill>
                  <div className="text-xs text-gray-500">{fmtDia(r.vigencia)}</div></td>
                <td className="px-3 py-2 text-right whitespace-nowrap">{r.sem_nota ? <Pill tom="ruim">nenhuma nota</Pill> : `${fmtInt(r.faturado)} un.`}</td>
                <td className="px-4 py-2 text-right whitespace-nowrap font-semibold">{fmtMi(r.saldo_rs)}<div className="text-xs text-gray-500 font-normal">{fmtInt(r.saldo)} un.</div></td>
              </tr>))}
              {d.itens.length === 0 && <tr><td colSpan={7} className="px-4 py-6 text-center text-gray-500">Nenhum saldo vencendo neste prazo.</td></tr>}
            </tbody>
          </table>
        </div>)}
    </Secao>
  )
}


// ═══ Andamento das DL no PNCP ══════════════════════════════════════════════

const ETAPAS = [
  ['', 'Todas'], ['contrato', 'Contrato/empenho publicado'], ['resultado', 'Resultado publicado'],
  ['aviso', 'Só o aviso'], ['revogada', 'Revogada/suspensa'], ['aguardando', 'Sem publicação (até 60 dias)'],
  ['sem_publicacao', 'Sem publicação no radar (+60 dias)'], ['divergencia', 'Ganhamos × PNCP diz outro'],
]
const PILL_ETAPA = {
  contrato: ['ok', 'Contrato/empenho'], resultado: ['info', 'Resultado'], aviso: ['neutro', 'Aviso'],
  revogada: ['ruim', 'Revogada'], sem_publicacao: ['alerta', 'Sem publicação no radar'],
}

function BotaoConferir({ r, feito }) {
  const [estado, setEstado] = useState('')
  if (r.conferencia === 'confere') return <Pill tom="ok">Processo confere</Pill>
  if (!r.numero_controle) return null
  const ir = () => {
    setEstado('...')
    conferirKpiDl(r.codigo).then(x => {
      if (x.resultado === 'erro') setEstado(x.mensagem)
      else { setEstado(x.resultado === 'confere' ? 'Confere' : `Não confere (PNCP: proc. ${x.processo_pncp || '—'})`); feito() }
    }).catch(e => setEstado(e?.response?.data?.detail || e.message))
  }
  return (
    <div className="flex flex-col gap-1">
      <button type="button" disabled={estado === '...'} onClick={ir}
        className="px-2.5 h-7 rounded border border-gray-300 text-xs hover:bg-gray-50 disabled:opacity-50 whitespace-nowrap">
        {estado === '...' ? 'Consultando o PNCP...' : 'Conferir no PNCP'}</button>
      {estado && estado !== '...' && <span className="text-xs text-gray-600 max-w-[200px]">{estado}</span>}
    </div>
  )
}

export function AndamentoDl({ filtros }) {
  const abrir = useLinhaDoTempo()
  const [etapa, setEtapa] = useState('')
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  const params = { ...paramsDe(filtros), ...(etapa ? { etapa } : {}) }
  const carregar = () => getKpiDlAndamento(params).then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  useEffect(() => { setD(null); setErro(''); carregar() }, [JSON.stringify(filtros), etapa]) // eslint-disable-line react-hooks/exhaustive-deps
  const r = d?.resumo || {}
  const c = d?.contagem || {}
  const conta = { '': r.dispensas, contrato: c.contrato, resultado: c.resultado, aviso: c.aviso, revogada: c.revogada,
    aguardando: r.sem_publicacao_ate_60d, sem_publicacao: r.sem_publicacao_mais_60d, divergencia: r.divergencia_ganho_x_concorrente }
  const chip = (on) => `px-3 h-8 rounded-full text-xs font-semibold border ${on ? 'bg-brand-700 text-white border-brand-700' : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'}`
  const exportar = () => baixarCsv('andamento_dl.csv',
    ['Cliente', 'UF', 'Edital', 'Processo', 'Abertura', 'Nosso resultado', 'Etapa no PNCP', 'Publicado em', 'Vencedor', 'Nós vencemos', 'Preço', 'Conferência', 'Link'],
    (d?.itens || []).map(x => [x.cliente, x.uf, x.cod_edital, x.cod_processo, x.data_abertura, x.resultado_nosso, x.etapa,
      x.data_publicacao, x.vencedor, x.nosso_venceu == null ? '' : (x.nosso_venceu ? 'sim' : 'não'), x.preco, x.conferencia, x.link]))
  return (
    <div className="flex flex-col gap-4">
      {d && (
        <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))' }}>
          <Card rotulo="DL com publicação no radar" valor={fmtPct(r.pct_publicadas)}
            detalhe={`${fmtInt(r.publicadas)} de ${fmtInt(r.dispensas)} dispensas do checklist (desde 2025)`} />
          <Card rotulo="Vencedor no PNCP" valor={`${fmtInt(r.nos_vencemos)} × ${fmtInt(r.concorrente_venceu)}`}
            detalhe="nós × concorrente, na molécula que cotamos" />
          <Card rotulo="Ganhamos × PNCP diz outro" valor={fmtInt(r.divergencia_ganho_x_concorrente)} tom={r.divergencia_ganho_x_concorrente ? 'alerta' : undefined}
            detalhe="a conferir pelo nº do processo" />
          <Card rotulo="Sem publicação" valor={fmtInt((r.sem_publicacao_ate_60d || 0) + (r.sem_publicacao_mais_60d || 0))}
            detalhe={`${fmtInt(r.sem_publicacao_ate_60d)} com até 60 dias (normal: a DL sai depois da homologação)`} />
        </div>
      )}
      <Secao titulo="Andamento das dispensas no PNCP"
        sub="Para cada DL do checklist, a publicação correspondente no radar do PNCP do sistema: mesmo órgão (CNPJ, vínculo, UASG ou nome), molécula em comum e publicação de 30 dias antes a 240 dias depois da abertura. 'Sem publicação no radar' não quer dizer que não foi publicada: o radar só varre parte das moléculas e órgãos. 'Conferir no PNCP' compara o nº do processo e fixa (ou descarta) o casamento."
        acao={<BotaoCsv onClick={exportar} />}>
        <div className="px-4 pb-3 flex flex-wrap gap-2">
          {ETAPAS.map(([k, rot]) => <button key={k} type="button" className={chip(etapa === k)} onClick={() => setEtapa(k)}>{rot} ({fmtInt(conta[k] || 0)})</button>)}
        </div>
        {!d ? <Carregando erro={erro} /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-xs text-gray-600"><tr>
                <th className="text-left px-4 py-2">Cliente</th><th className="text-left px-3 py-2">Edital / processo</th>
                <th className="text-left px-3 py-2">Abertura</th><th className="text-left px-3 py-2">Nosso resultado</th>
                <th className="text-left px-3 py-2">No PNCP</th><th className="text-left px-3 py-2">Vencedor</th>
                <th className="text-left px-4 py-2">Conferência</th></tr></thead>
              <tbody>{d.itens.map(x => {
                const [tom, rot] = PILL_ETAPA[x.etapa] || ['neutro', x.etapa]
                return (
                  <tr key={x.codigo} onClick={e => clicouLinha(e, () => abrir({ codigo: x.codigo }))} title="Clique para ver a linha do tempo"
                    className="border-t border-gray-100 align-top cursor-pointer hover:bg-sky-50">
                    <td className="px-4 py-2 min-w-[200px]">{x.cliente}<div className="text-xs text-gray-500">{x.uf} · {x.moleculas}</div></td>
                    <td className="px-3 py-2 whitespace-nowrap">{x.cod_edital || '—'}<div className="text-xs text-gray-500">{x.cod_processo || ''}</div></td>
                    <td className="px-3 py-2 whitespace-nowrap">{fmtDia(x.data_abertura)}<div className="text-xs text-gray-500">há {fmtInt(x.dias_desde_abertura)} dias</div></td>
                    <td className="px-3 py-2">{x.resultado_nosso || <span className="text-gray-500">{x.status_checklist}</span>}</td>
                    <td className="px-3 py-2"><Pill tom={x.etapa === 'sem_publicacao' && x.dias_desde_abertura <= 60 ? 'neutro' : tom}>{x.etapa === 'sem_publicacao' && x.dias_desde_abertura <= 60 ? 'Aguardando' : rot}</Pill>
                      {x.data_publicacao && <div className="text-xs text-gray-500 mt-0.5">publicado {fmtDia(x.data_publicacao)}</div>}
                      {x.link && <a href={x.link} target="_blank" rel="noreferrer" className="text-xs inline-flex items-center gap-1">PNCP <ExternalLink size={11} /></a>}</td>
                    <td className="px-3 py-2 min-w-[180px]">{x.vencedor
                      ? <><Pill tom={x.nosso_venceu ? 'ok' : 'ruim'}>{x.nosso_venceu ? 'Nós' : 'Concorrente'}</Pill>
                          <div className="text-xs mt-0.5">{x.vencedor}</div>{x.preco ? <div className="text-xs text-gray-500">R$ {Number(x.preco).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}</div> : null}</>
                      : <span className="text-gray-400">—</span>}</td>
                    <td className="px-4 py-2"><BotaoConferir r={x} feito={carregar} /></td>
                  </tr>)
              })}
                {d.itens.length === 0 && <tr><td colSpan={7} className="px-4 py-6 text-center text-gray-500">Nada neste filtro.</td></tr>}
              </tbody>
            </table>
          </div>
        )}
      </Secao>
    </div>
  )
}


// ═══ O que mudou (histórico de mudanças) ═══════════════════════════════════

const ROTULO_TIPO = { novo: 'Entrou', saiu: 'Saiu da planilha', voltou: 'Voltou', alterado: 'Mudou', trocou_item: 'Trocou o código do item' }
const ROTULO_ABA = { cl: 'Checklist', pr: 'Proposta' }

const fmtDiaHora = (s) => (s ? fmtDia(s) + (s.length >= 16 ? ` ${s.slice(11, 16)}` : '') : '—')

// Quando aconteceu: data do fato (de uma coluna da planilha) ou, sem ela, o
// intervalo entre a planilha anterior e a que mostrou a mudança.
function Quando({ x }) {
  if (x.data_fato) return <span title={`Data tirada da coluna "${x.rotulo_fonte}" da planilha. Apareceu na planilha de ${fmtDia(x.visto_em)}.`}>
    em <b>{fmtDiaHora(x.data_fato)}</b> <span className="text-gray-400">({x.rotulo_fonte})</span></span>
  if (x.visto_desde) return <span title="A planilha não traz a data deste acontecimento.">entre {fmtDia(x.visto_desde)} e {fmtDia(x.visto_em)}</span>
  return <span>visto em {fmtDia(x.visto_em)}</span>
}

export function Mudancas({ filtros }) {
  const [cargas, setCargas] = useState(null)
  const [carga, setCarga] = useState('')
  const [sel, setSel] = useState({})          // {aba, tipo, campo, de_valor, para_valor}
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  const abrir = useLinhaDoTempo()
  const [modo, setModo] = useState('planilha')   // planilha | periodo (data do fato)
  const [periodo, setPeriodo] = useState({ de: '', ate: '' })
  useEffect(() => { getKpiMudancasCargas().then(setCargas).catch(() => setCargas([])) }, [])
  const porPeriodo = modo === 'periodo' && (periodo.de || periodo.ate)
  useEffect(() => {
    setD(null); setErro('')
    const alvo = porPeriodo
      ? { ...(periodo.de ? { fato_de: periodo.de } : {}), ...(periodo.ate ? { fato_ate: periodo.ate } : {}) }
      : (carga ? { carga_id: carga } : {})
    getKpiMudancas({ ...paramsDe(filtros), ...alvo, ...sel })
      .then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  }, [JSON.stringify(filtros), carga, JSON.stringify(sel), porPeriodo ? JSON.stringify(periodo) : '']) // eslint-disable-line react-hooks/exhaustive-deps
  const pt = d?.por_tipo || {}
  const n = (k) => pt[k] || 0
  const ativo = Object.keys(sel).length > 0
  const exportar = () => baixarCsv(`kpi_mudancas_${d?.carga?.data_planilha || `${periodo.de}_${periodo.ate}`}.csv`,
    ['Aba', 'Visto na planilha de', 'O quê', 'Campo', 'De', 'Para', 'Data do fato', 'Fonte da data', 'Planilha anterior', 'Checklist', 'Cliente', 'UF', 'Edital', 'Produto', 'Modalidade', 'Lançamento', 'Abertura/Sessão'],
    (d?.itens || []).map(x => [ROTULO_ABA[x.aba], x.visto_em, ROTULO_TIPO[x.tipo], x.rotulo_campo, x.de, x.para, x.data_fato, x.rotulo_fonte, x.visto_desde, x.codigo, x.cliente, x.uf, x.cod_edital, x.produto, x.modalidade, x.data_lancamento, x.data_abertura]))
  const semHistorico = cargas && cargas.every(c => !c.mudancas)
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs font-semibold text-gray-600">Ver por
          <select value={modo} onChange={e => { setModo(e.target.value); setSel({}) }} className="h-10 rounded-lg border border-gray-300 bg-white text-sm px-2">
            <option value="planilha">Planilha (o que mudou de um dia para o outro)</option>
            <option value="periodo">Data do acontecimento (período)</option>
          </select>
        </label>
        {modo === 'periodo' ? (<>
          <label className="flex flex-col gap-1 text-xs font-semibold text-gray-600">De
            <input type="date" value={periodo.de} onChange={e => { setPeriodo(p => ({ ...p, de: e.target.value })); setSel({}) }} className="h-10 rounded-lg border border-gray-300 text-sm px-2" /></label>
          <label className="flex flex-col gap-1 text-xs font-semibold text-gray-600">Até
            <input type="date" value={periodo.ate} onChange={e => { setPeriodo(p => ({ ...p, ate: e.target.value })); setSel({}) }} className="h-10 rounded-lg border border-gray-300 text-sm px-2" /></label>
          <p className="text-xs text-gray-500 pb-2 max-w-md">Usa a data que a planilha traz (lançamento, retorno do laboratório, sessão, adjudicação, homologação). Quando a planilha não tem a data, vale a da planilha em que a mudança apareceu.{!porPeriodo && <b> Escolha o período.</b>}</p>
        </>) : (
        <label className="flex flex-col gap-1 text-xs font-semibold text-gray-600">Planilha
          <select value={carga} onChange={e => { setCarga(e.target.value); setSel({}) }} className="h-10 rounded-lg border border-gray-300 bg-white text-sm px-2 min-w-[230px]">
            <option value="">Última com mudanças</option>
            {(cargas || []).map(c => <option key={c.id} value={c.id}>{fmtDia(c.data_planilha)} · {fmtInt(c.mudancas)} mudanças</option>)}
          </select>
        </label>)}
        {modo === 'planilha' && d?.carga?.data_planilha && <p className="text-sm text-gray-700 pb-2">Planilha de <b>{fmtDia(d.carga.data_planilha)}</b> comparada com a de <b>{fmtDia(d.comparada_com)}</b>.</p>}
      </div>

      {modo === 'planilha' && d?.dias_sem_planilha?.length > 0 && (
        <div className="px-4 py-3 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-900">
          Sem planilha importada em <b>{d.dias_sem_planilha.map(fmtDia).join(', ')}</b> (sistema desligado, feriado ou e-mail não enviado).
          O que mudou nesses dias aparece junto aqui: um item lançado num desses dias consta como "Entrou" em {fmtDia(d.carga?.data_planilha)}, e as etapas intermediárias não ficam registradas.
          Veja a data de lançamento na coluna "O que mudou".
        </div>
      )}

      {semHistorico && (
        <div className="px-4 py-3 rounded-lg bg-sky-50 border border-sky-200 text-sm text-sky-900">
          O histórico começou a ser gravado em 26/10/2026. A próxima planilha importada já aparece aqui, comparada com a anterior: o que entrou, o que saiu e cada mudança de status, valor e data.
        </div>
      )}

      {d && d.total + Object.keys(pt).length > 0 && (
        <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))' }}>
          <Card rotulo="Checklist: entraram" valor={fmtInt(n('cl|novo'))} detalhe={`${fmtInt(n('cl|voltou'))} voltaram`} />
          <Card rotulo="Checklist: mudanças" valor={fmtInt(n('cl|alterado'))} detalhe="status, datas, valores" />
          <Card rotulo="Checklist: saíram" valor={fmtInt(n('cl|saiu'))} tom={n('cl|saiu') ? 'alerta' : undefined} detalhe="continuam no sistema, marcados como fora" />
          <Card rotulo="Proposta: entraram / mudanças" valor={`${fmtInt(n('pr|novo'))} / ${fmtInt(n('pr|alterado'))}`} detalhe={`${fmtInt(n('pr|saiu'))} saíram`} />
        </div>
      )}

      {d?.transicoes?.length > 0 && (
        <Secao titulo="Mudanças de status" sub="Clique para ver os itens.">
          <div className="px-4 pb-4 flex flex-wrap gap-2">
            {d.transicoes.map((t, i) => {
              const on = sel.campo === t.campo && sel.de_valor === (t.de ?? '') && sel.para_valor === (t.para ?? '')
              return (
                <button key={i} type="button" onClick={() => setSel(on ? {} : { aba: t.aba, tipo: 'alterado', campo: t.campo, de_valor: t.de ?? '', para_valor: t.para ?? '' })}
                  className={`px-3 py-1.5 rounded-lg border text-left text-xs ${on ? 'bg-brand-700 text-white border-brand-700' : 'bg-white border-gray-300 hover:bg-gray-50'}`}>
                  <span className={on ? 'text-sky-100' : 'text-gray-500'}>{t.rotulo}</span><br />
                  <span className="font-semibold">{t.de ?? '(vazio)'} → {t.para ?? '(vazio)'}</span> <span className={`ml-1 px-1.5 rounded-full ${on ? 'bg-white/20' : 'bg-gray-100'}`}>{t.campo === 'status' ? `${fmtInt(t.documentos)} propostas · ${fmtInt(t.n)} itens` : t.campo === 'status_checklist' ? `${fmtInt(t.n)} itens · ${fmtInt(t.documentos)} checklists` : fmtInt(t.n)}</span>
                </button>)
            })}
          </div>
        </Secao>
      )}

      <Secao titulo={ativo ? 'Itens da mudança selecionada' : 'Todas as mudanças'}
        sub={d ? `${fmtInt(d.total)} registros${d.campos && Object.keys(d.campos).length ? ' · ' + Object.entries(d.campos).slice(0, 6).map(([k, v]) => `${k} ${fmtInt(v)}`).join(' · ') : ''}` : ''}
        acao={<div className="flex gap-2 items-center">
          <select value={sel.tipo && !sel.campo ? `${sel.aba}|${sel.tipo}` : ''} onChange={e => { const [a, t] = e.target.value.split('|'); setSel(e.target.value ? { aba: a, tipo: t } : {}) }}
            aria-label="Tipo de mudança" className="h-9 rounded-lg border border-gray-300 text-sm px-2">
            <option value="">Tudo</option>
            {['cl', 'pr'].flatMap(a => ['novo', 'alterado', 'saiu', 'voltou'].map(t => <option key={`${a}|${t}`} value={`${a}|${t}`}>{ROTULO_ABA[a]}: {ROTULO_TIPO[t].toLowerCase()} ({fmtInt(n(`${a}|${t}`))})</option>))}
          </select>
          {ativo && <button type="button" onClick={() => setSel({})} className="h-9 px-2 text-sm text-gray-600 underline">limpar</button>}
          <BotaoCsv onClick={exportar} /></div>}>
        {!d ? <Carregando erro={erro} /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-xs text-gray-600"><tr>
                <th className="text-left px-4 py-2">Cliente</th><th className="text-left px-3 py-2">Checklist / edital</th>
                <th className="text-left px-3 py-2">Produto</th><th className="text-left px-3 py-2">O que mudou</th>
                <th className="text-left px-4 py-2">Histórico</th></tr></thead>
              <tbody>{d.itens.map((x, i) => (
                <tr key={`${x.chave}|${x.campo}|${i}`} onClick={e => clicouLinha(e, () => abrir({ aba: x.aba, chave: x.chave }))} title="Clique para ver a linha do tempo"
                  className="border-t border-gray-100 align-top cursor-pointer hover:bg-sky-50">
                  <td className="px-4 py-2 min-w-[190px]">{x.cliente || '—'}<div className="text-xs text-gray-500">{x.uf} · {ROTULO_ABA[x.aba]}</div></td>
                  <td className="px-3 py-2 whitespace-nowrap">{x.codigo || '—'}<div className="text-xs text-gray-500">{x.cod_edital || ''}</div></td>
                  <td className="px-3 py-2 min-w-[180px]">{x.produto || '—'}<div className="text-xs text-gray-500">{x.modalidade || ''}</div></td>
                  <td className="px-3 py-2 min-w-[220px]">{x.tipo === 'alterado'
                    ? <><span className="text-xs text-gray-500">{x.rotulo_campo}</span><div>{x.de ?? '(vazio)'} → <b>{x.para ?? '(vazio)'}</b></div>
                      <div className="text-xs text-gray-500 mt-1"><Quando x={x} /></div></>
                    : <><Pill tom={x.tipo === 'saiu' ? 'alerta' : x.tipo === 'novo' ? 'ok' : 'info'}>{ROTULO_TIPO[x.tipo]}</Pill>
                      <div className="text-xs text-gray-500 mt-1"><Quando x={x} />
                        {x.data_abertura && <> · {x.aba === 'pr' ? 'sessão' : 'abertura'} {fmtDia(x.data_abertura)}</>}</div></>}</td>
                  <td className="px-4 py-2 whitespace-nowrap">
                    <button type="button" onClick={() => abrir({ aba: x.aba, chave: x.chave })} className="text-xs text-brand-700 underline">ver linha do tempo</button></td>
                </tr>))}
                {d.itens.length === 0 && <tr><td colSpan={5} className="px-4 py-6 text-center text-gray-500">Nenhuma mudança neste filtro.</td></tr>}
              </tbody>
            </table>
            {d.total > d.itens.length && <p className="px-4 py-2 text-xs text-gray-500">Mostrando {fmtInt(d.itens.length)} de {fmtInt(d.total)}. Use Exportar ou filtre.</p>}
          </div>
        )}
      </Secao>
    </div>
  )
}


// ═══ Qualidade dos dados (aba Importação) ══════════════════════════════════

export function QualidadeDados() {
  const [d, setD] = useState(null)
  const [aberto, setAberto] = useState(null)
  useEffect(() => { getKpiQualidade().then(setD).catch(() => setD({ itens: [] })) }, [])
  if (!d) return null
  const grupo = (tratado) => d.itens.filter(i => i.tratado === tratado)
  const Linha = ({ i }) => (
    <tr className="border-t border-gray-100 align-top">
      <td className="px-4 py-2 min-w-[260px]"><b>{i.titulo}</b><div className="text-xs text-gray-600 mt-0.5">{i.explicacao}</div></td>
      <td className="px-3 py-2 text-right whitespace-nowrap"><Pill tom={i.n === 0 ? 'ok' : i.tratado ? 'info' : i.tom}>{fmtInt(i.n)}{i.total ? ` de ${fmtInt(i.total)}` : ''}</Pill></td>
      <td className="px-4 py-2">{i.exemplos?.length > 0 && (aberto === i.id
        ? <div className="text-xs text-gray-700 flex flex-col gap-0.5 max-w-[520px]">{i.exemplos.map((e, k) => <div key={k}>{Object.values(e).filter(v => v != null && v !== '').map(v => typeof v === 'number' ? v.toLocaleString('pt-BR') : v).join(' · ')}</div>)}
            <button type="button" onClick={() => setAberto(null)} className="text-left underline text-gray-500">fechar</button></div>
        : <button type="button" onClick={() => setAberto(i.id)} className="text-xs text-brand-700 underline">ver exemplos</button>)}</td>
    </tr>
  )
  return (
    <Secao titulo="Qualidade dos dados da planilha" sub={`Planilha de ${fmtDia(d.carga?.data_planilha)}. Recalculado a cada carga. Origem: análise de 17 planilhas de out/2026.`}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-xs text-gray-600"><tr><th className="text-left px-4 py-2">Da planilha — a equipe resolve</th><th className="text-right px-3 py-2">Casos</th><th className="px-4 py-2" /></tr></thead>
          <tbody>{grupo(false).map(i => <Linha key={i.id} i={i} />)}</tbody>
          <thead className="bg-gray-50 text-xs text-gray-600"><tr><th className="text-left px-4 py-2">Já tratados pelo sistema na importação</th><th className="text-right px-3 py-2">Casos</th><th className="px-4 py-2" /></tr></thead>
          <tbody>{grupo(true).map(i => <Linha key={i.id} i={i} />)}</tbody>
        </table>
      </div>
    </Secao>
  )
}
