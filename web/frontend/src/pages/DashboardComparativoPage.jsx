import { useEffect, useMemo, useState } from 'react'
import api from '../api/client'
import { useConsultor } from '../hooks/useConsultor'
import {
  RefreshCw, TrendingUp, TrendingDown, AlertCircle,
  BarChart3, DollarSign, Calendar, Minus,
  Maximize2, Minimize2, ArrowUp, ArrowDown, ChevronsUpDown,
  Download, Printer,
} from 'lucide-react'
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, Cell, ReferenceLine, ComposedChart,
  Line, Legend,
} from 'recharts'
import { parseBRL, fmtBRL, fmtBRLM, fmtNum, fmtVar as fmtPct } from '../utils/format'

/* ─── helpers de cor semântica ─────────────────────────────────── */
function corPct(v) {
  const n = parseFloat(v)
  if (n > 0)  return { bg: 'bg-emerald-500', text: 'text-emerald-600', icon: TrendingUp }
  if (n < 0)  return { bg: 'bg-red-500',     text: 'text-red-600',     icon: TrendingDown }
  return        { bg: 'bg-gray-400',          text: 'text-gray-500',    icon: Minus }
}

/* coluna numérica? (para ordenação / parsing) */
function isNumCol(c) {
  return c === 'Cresc%' || c === 'Var. R$' || c === 'Part.%' || c === 'Acum.%' || (c?.startsWith('Valor'))
}

/* ─── Card KPI padronizado ─────────────────────────────────────── */
function KpiCard({ icon: Icon, iconBg, label, value, badge, badgeColor, sub }) {
  return (
    <div className="bg-white rounded-xl shadow-sm p-3 flex items-start gap-2.5 min-w-0">
      <div className={`p-2 rounded-lg flex-shrink-0 ${iconBg}`}>
        <Icon size={16} className="text-white" />
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-[10px] font-semibold text-gray-400 uppercase tracking-wide leading-none mb-1">{label}</p>
        <p className="text-base font-bold text-gray-800 leading-tight whitespace-nowrap tabular-nums">{value ?? '—'}</p>
        {badge !== undefined && (
          <span className={`inline-flex items-center gap-0.5 text-[10px] font-semibold mt-0.5 ${badgeColor}`}>
            {badge}
          </span>
        )}
        {sub && <p className="text-[10px] text-gray-400 mt-0.5">{sub}</p>}
      </div>
    </div>
  )
}

/* ─── Toggle de métrica %  /  R$ ───────────────────────────────── */
function MetricToggle({ value, onChange, size = 'sm' }) {
  const pad = size === 'sm' ? 'px-2.5 py-1 text-xs' : 'px-3 py-1.5 text-sm'
  return (
    <div className="inline-flex rounded-lg border border-gray-200 overflow-hidden">
      {[['pct', '%'], ['rs', 'R$']].map(([k, l]) => (
        <button key={k} type="button" onClick={() => onChange(k)}
          className={`${pad} font-semibold transition ${
            value === k ? 'bg-brand-600 text-white' : 'bg-white text-gray-500 hover:bg-gray-50'
          }`}>
          {l}
        </button>
      ))}
    </div>
  )
}

/* ─── Modal de visualização expandida ─────────────────────────── */
function ExpandModal({ title, subtitle, headerClass, controls, children, onClose }) {
  // Fecha ao pressionar Escape
  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  return (
    <div className="fixed inset-0 z-[9999] flex items-center justify-center p-4"
      style={{ backgroundColor: 'rgba(0,0,0,0.55)', backdropFilter: 'blur(2px)' }}
      onClick={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="bg-white rounded-2xl shadow-2xl flex flex-col overflow-hidden w-full max-w-6xl"
        style={{ maxHeight: '90vh' }}>
        {/* Header do modal */}
        <div className={`flex items-center justify-between gap-3 px-5 py-3 border-b flex-shrink-0 ${headerClass || 'border-gray-100'}`}>
          <div className="min-w-0">
            <h3 className="font-semibold text-gray-700 text-base truncate">{title}</h3>
            {subtitle && <p className="text-xs text-gray-400 truncate">{subtitle}</p>}
          </div>
          <div className="flex items-center gap-2 flex-shrink-0">
            {controls}
            <button type="button" onClick={onClose}
              title="Fechar"
              className="p-1.5 rounded-lg text-gray-400 hover:text-red-500 hover:bg-gray-50 transition">
              <Minimize2 size={16} />
            </button>
          </div>
        </div>
        {/* Conteúdo com scroll */}
        <div className="overflow-auto flex-1">
          {typeof children === 'function' ? children(true) : children}
        </div>
      </div>
    </div>
  )
}

/* ─── Card expansível (scroll no tamanho atual · maximizar em modal) ─ */
function ExpandableCard({ title, subtitle, controls, compactHeight = 340, headerClass, children }) {
  const [modal, setModal] = useState(false)
  return (
    <>
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 flex flex-col overflow-hidden">
        <div className={`flex items-center justify-between gap-3 px-4 py-2.5 border-b ${headerClass || 'border-gray-100'}`}>
          <div className="min-w-0">
            <h3 className="font-semibold text-gray-700 text-sm truncate">{title}</h3>
            {subtitle && <p className="text-[11px] text-gray-400 truncate">{subtitle}</p>}
          </div>
          <div className="flex items-center gap-2 flex-shrink-0">
            {controls}
            <button type="button" onClick={() => setModal(true)}
              title="Abrir em janela expandida"
              className="p-1.5 rounded-lg text-gray-400 hover:text-brand-600 hover:bg-gray-50 transition">
              <Maximize2 size={15} />
            </button>
          </div>
        </div>
        <div className="overflow-auto" style={{ maxHeight: compactHeight }}>
          {typeof children === 'function' ? children(false) : children}
        </div>
      </div>

      {modal && (
        <ExpandModal title={title} subtitle={subtitle} headerClass={headerClass}
          controls={controls} onClose={() => setModal(false)}>
          {children}
        </ExpandModal>
      )}
    </>
  )
}

/* ─── Tabela ordenável + expansível ────────────────────────────── */
function TabelaComparativa({
  titulo, dados, colunas, acento, compactHeight = 340,
  defaultSort,           // { col, dir }
}) {
  const [sort, setSort] = useState(defaultSort || { col: null, dir: 'desc' })

  // Hook ANTES do early return: se este componente alternar entre dados
  // vazios e preenchidos, o número de hooks renderizados muda e o React
  // derruba a árvore inteira ("Rendered fewer hooks than expected") → tela
  // em branco. Isso acontecia ao filtrar UF + consultor + laboratório.
  const linhas = useMemo(() => {
    if (!sort.col || !dados?.length) return dados
    const num = isNumCol(sort.col)
    const arr = [...dados]
    arr.sort((a, b) => {
      let av = a[sort.col], bv = b[sort.col]
      if (num) {
        av = parseBRL(av); bv = parseBRL(bv)
        av = isNaN(av) ? -Infinity : av
        bv = isNaN(bv) ? -Infinity : bv
        return sort.dir === 'asc' ? av - bv : bv - av
      }
      av = String(av ?? ''); bv = String(bv ?? '')
      return sort.dir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av)
    })
    return arr
  }, [dados, sort])

  if (!dados?.length) return null

  const headerClass = acento === 'green' ? 'border-emerald-200 bg-emerald-50'
                    : acento === 'red'   ? 'border-red-200 bg-red-50'
                    : 'border-gray-100'

  function toggleSort(c) {
    setSort(s => s.col === c
      ? { col: c, dir: s.dir === 'desc' ? 'asc' : 'desc' }
      : { col: c, dir: isNumCol(c) ? 'desc' : 'asc' })
  }

  const SortIcon = ({ c }) => sort.col === c
    ? (sort.dir === 'asc' ? <ArrowUp size={11} /> : <ArrowDown size={11} />)
    : <ChevronsUpDown size={11} className="text-gray-300" />

  return (
    <ExpandableCard title={titulo} headerClass={headerClass} compactHeight={compactHeight}>
      <table className="min-w-full text-sm">
        <thead className="bg-gray-50 sticky top-0 z-10">
          <tr>
            <th className="px-3 py-2 text-left font-medium text-gray-400 w-7 text-xs">#</th>
            {colunas.map(c => {
              // O cabeçalho tem que seguir o alinhamento da célula: as colunas
              // numéricas são text-right, e com <th> fixo em text-left o título
              // ficava na borda esquerda enquanto o número ia para a direita —
              // discrepância que só era visível nas tabelas largas, onde as
              // colunas esticam ("Laboratórios — Comparativo completo").
              const dir = isNumCol(c) ? 'text-right' : 'text-left'
              return (
                <th key={c} onClick={() => toggleSort(c)}
                  className={`px-3 py-2 ${dir} font-medium text-gray-500 whitespace-nowrap text-xs cursor-pointer select-none hover:text-brand-600`}>
                  <span className="inline-flex items-center gap-1">{c}<SortIcon c={c} /></span>
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {linhas.map((d, i) => (
            <tr key={i} className="hover:bg-gray-50 transition-colors">
              <td className="px-3 py-2 text-gray-300 text-xs">{i + 1}</td>
              {colunas.map(c => {
                const val = d[c]
                if (c === 'Cresc%') {
                  const n = parseBRL(val)
                  const Icon = n > 0 ? TrendingUp : n < 0 ? TrendingDown : Minus
                  return (
                    <td key={c} className={`px-3 py-2 text-right font-bold whitespace-nowrap text-xs
                      ${n > 0 ? 'text-emerald-600' : n < 0 ? 'text-red-600' : 'text-gray-400'}`}>
                      <span className="inline-flex items-center justify-end gap-1"><Icon size={11} />{fmtPct(val)}</span>
                    </td>
                  )
                }
                if (c === 'Var. R$') {
                  const n = parseBRL(val)
                  return (
                    <td key={c} className={`px-3 py-2 text-right font-semibold whitespace-nowrap text-xs
                      ${n > 0 ? 'text-emerald-600' : n < 0 ? 'text-red-600' : 'text-gray-400'}`}>
                      {fmtBRL(val)}
                    </td>
                  )
                }
                if (c?.startsWith('Valor'))
                  return <td key={c} className="px-3 py-2 text-right text-gray-600 whitespace-nowrap text-xs">{fmtBRL(val)}</td>
                if (c === 'Part.%' || c === 'Acum.%')
                  return <td key={c} className="px-3 py-2 text-right text-gray-500 whitespace-nowrap text-xs">{Number(val).toFixed(1)}%</td>
                return (
                  <td key={c} className="px-3 py-2 text-gray-700 max-w-[260px] truncate text-xs" title={val}>{val || '—'}</td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </ExpandableCard>
  )
}

/* ─── Gráfico de ranking horizontal (métrica % ou R$) ──────────── */
function ChartRank({ titulo, dados, colNome, metric, compactHeight = 400 }) {
  const fmtVal = v => metric === 'pct' ? `${v > 0 ? '+' : ''}${v.toFixed(1)}%` : fmtBRLM(v)
  const fmtAxis = v => metric === 'pct' ? `${v}%` : fmtBRLM(v)

  return (
    <ExpandableCard title={titulo} compactHeight={compactHeight}
      subtitle={dados?.length ? `${dados.length} itens · clique em expandir para ver todos` : undefined}>
      {(expanded) => {
        if (!dados?.length) return <p className="p-5 text-xs text-gray-400">Sem dados para o período/filtros.</p>
        const key = metric === 'pct' ? 'Cresc%' : 'Var. R$'
        const items = dados.map(d => ({
          nome: String(d[colNome] || '').substring(0, expanded ? 48 : 30),
          val: parseBRL(d[key]) || 0,
        }))
        const plotted = [...items].reverse()   // #1 no topo
        const h = Math.max(140, items.length * (expanded ? 30 : 26) + 20)
        return (
          <div className="p-4">
            <ResponsiveContainer width="100%" height={h}>
              <BarChart data={plotted} layout="vertical" margin={{ top: 0, right: 72, left: 8, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" horizontal={false} />
                <XAxis type="number" tick={{ fontSize: 10 }} tickFormatter={fmtAxis} />
                <YAxis type="category" dataKey="nome" tick={{ fontSize: 10 }} width={expanded ? 230 : 150} />
                <Tooltip formatter={v => [fmtVal(v), metric === 'pct' ? 'Crescimento' : 'Variação R$']}
                  labelStyle={{ fontSize: 11 }} />
                <ReferenceLine x={0} stroke="#d1d5db" />
                <Bar dataKey="val" radius={[0, 4, 4, 0]}
                  label={{ position: 'right', fontSize: 9, formatter: fmtVal }}>
                  {plotted.map((d, i) => <Cell key={i} fill={d.val >= 0 ? '#10b981' : '#ef4444'} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )
      }}
    </ExpandableCard>
  )
}

/* ─── Gráfico de faturamento por item (valor absoluto) ─────────── */
function ChartValor({ titulo, dados, colNome, lbl, compactHeight = 400 }) {
  return (
    <ExpandableCard title={titulo} compactHeight={compactHeight}
      subtitle={dados?.length ? `${dados.length} itens · expanda para ver todos` : undefined}>
      {(expanded) => {
        if (!dados?.length) return <p className="p-5 text-xs text-gray-400">Sem dados.</p>
        const items = dados.map(d => ({
          nome: String(d[colNome] || '').substring(0, expanded ? 48 : 28),
          valor: parseBRL(d[`Valor ${lbl}`]) || 0,
          variacao: parseBRL(d['Var. R$']) || 0,
        })).sort((a, b) => b.valor - a.valor)
        const plotted = [...items].reverse()
        const h = Math.max(140, items.length * (expanded ? 30 : 26) + 20)
        return (
          <div className="p-4">
            <ResponsiveContainer width="100%" height={h}>
              <BarChart data={plotted} layout="vertical" margin={{ top: 0, right: 20, left: 8, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" horizontal={false} />
                <XAxis type="number" tick={{ fontSize: 10 }} tickFormatter={v => fmtBRLM(v)} />
                <YAxis type="category" dataKey="nome" tick={{ fontSize: 10 }} width={expanded ? 230 : 160} />
                <Tooltip formatter={v => [fmtBRL(v), 'Faturamento']} labelStyle={{ fontSize: 11 }} />
                <Bar dataKey="valor" radius={[0, 4, 4, 0]}>
                  {plotted.map((d, i) => <Cell key={i} fill={d.variacao >= 0 ? '#3b82f6' : '#f97316'} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )
      }}
    </ExpandableCard>
  )
}

/* ─── Gráfico Pareto (curva ABC) ───────────────────────────────── */
function ChartPareto({ titulo, dados, colNome, lbl, compactHeight = 320 }) {
  return (
    <ExpandableCard title={titulo} subtitle="Participação acumulada — curva ABC" compactHeight={compactHeight}
      controls={dados?.length ? <span className="text-[11px] text-gray-400">{dados.length} itens</span> : undefined}>
      {(expanded) => {
        if (!dados?.length) return <p className="p-5 text-xs text-gray-400">Sem dados.</p>
        const lim = expanded ? dados.length : Math.min(dados.length, 25)
        const items = dados.slice(0, lim).map(d => ({
          nome: String(d[colNome] || '').substring(0, 20),
          valor: parseBRL(d[`Valor ${lbl}`]) || 0,
          acum: parseFloat(d['Acum.%']) || 0,
        }))
        return (
          <div className="p-4">
            <ResponsiveContainer width="100%" height={expanded ? 420 : 260}>
              <ComposedChart data={items} margin={{ top: 4, right: 40, left: 8, bottom: 50 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" />
                <XAxis dataKey="nome" tick={{ fontSize: 9 }} angle={-35} textAnchor="end" interval={0} />
                <YAxis yAxisId="left" tick={{ fontSize: 10 }} tickFormatter={v => fmtBRLM(v)} />
                <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 10 }} tickFormatter={v => `${v}%`} domain={[0, 100]} />
                <Tooltip formatter={(v, name) => name === 'Acum. %' ? [`${v.toFixed(1)}%`, name] : [fmtBRL(v), name]}
                  labelStyle={{ fontSize: 11 }} />
                <Legend wrapperStyle={{ fontSize: 11, paddingTop: 8 }} />
                <Bar yAxisId="left" dataKey="valor" name="Valor" fill="#2563eb" radius={[3, 3, 0, 0]} />
                <Line yAxisId="right" dataKey="acum" name="Acum. %" type="monotone"
                  stroke="#f59e0b" strokeWidth={2} dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )
      }}
    </ExpandableCard>
  )
}

/* ══════════════════════════════════════════════════════════════════
   ranking client-side a partir do conjunto completo
   ══════════════════════════════════════════════════════════════════ */
function rankear(full, metric, lblComp) {
  const key = metric === 'pct' ? 'Cresc%' : 'Var. R$'
  let arr = (full || []).filter(d => !isNaN(parseBRL(d[key])))
  if (metric === 'pct') {
    // mesma regra do backend: prioriza itens com faturamento relevante no ano comparado
    const ok = arr.filter(d => (parseBRL(d[`Valor ${lblComp}`]) || 0) >= 1000)
    if (ok.length) arr = ok
  }
  const cresc = [...arr].filter(d => parseBRL(d[key]) > 0).sort((a, b) => parseBRL(b[key]) - parseBRL(a[key]))
  const queda = [...arr].filter(d => parseBRL(d[key]) < 0).sort((a, b) => parseBRL(a[key]) - parseBRL(b[key]))
  return { cresc, queda }
}

/* ══════════════════════════════════════════════════════════════════
   rótulos dos dois períodos comparados
   ── Em "Ano × Ano" o rótulo é o próprio ano ("2026"), exatamente como
      antes. Em "Mês × Mês" é "Ago/2026". O rótulo é o que nomeia a coluna
      "Valor <rótulo>" que vem do backend — por isso tudo (tabelas, gráficos,
      exportação) lê daqui, e não mais de cards.ano_base / cards.ano_comp.
   ── O ?? mantém compatibilidade com um backend anterior a esta mudança.
   ══════════════════════════════════════════════════════════════════ */
function lblBaseDe(cards) { return cards?.label_base ?? cards?.ano_base }
function lblCompDe(cards) { return cards?.label_comp ?? cards?.ano_comp }
function descPeriodo(cards) {
  if (!cards) return ''
  const b = lblBaseDe(cards), c = lblCompDe(cards)
  if (cards.modo_comp === 'mes') return `${b} x ${c} (mes a mes)`
  return `${b} x ${c} (Jan ate mes ${cards.mes_ref})`
}

/* ══════════════════════════════════════════════════════════════════
   EXPORTAÇÃO — Excel (CSV) e PDF
   ══════════════════════════════════════════════════════════════════ */
function _num2(v) {
  const n = parseBRL(v)
  return isNaN(n) ? '' : n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function exportarComparativoCSV(data, cards) {
  const esc = v => { const s = String(v ?? ''); return /[";\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const b = lblBaseDe(cards), c = lblCompDe(cards)
  const L = ['﻿']
  L.push('=== DASHBOARD COMPARATIVO DE VENDAS ===')
  L.push(`Exportado em: ${new Date().toLocaleString('pt-BR')}`)
  L.push(`Comparativo: ${descPeriodo(cards)}`)
  L.push('')
  L.push('RESUMO')
  L.push('Indicador;Valor')
  L.push(`Vendas ${b};${_num2(cards.total_base)}`)
  L.push(`Vendas ${c};${_num2(cards.total_comp)}`)
  L.push(`Diferenca;${_num2(cards.diferenca)}`)
  L.push(`Crescimento %;${cards.pct_geral}`)
  L.push(`Itens analisados;${cards.itens_analisados}`)
  L.push(`Em crescimento;${cards.crescendo}`)
  L.push(`Em queda;${cards.caindo}`)
  L.push('')
  const tabela = (titulo, rows, cols) => {
    if (!rows || !rows.length) return
    L.push(titulo)
    L.push(cols.map(esc).join(';'))
    rows.forEach(r => L.push(cols.map(col => esc(r[col])).join(';')))
    L.push('')
  }
  const colsLab  = ['Laboratório', `Valor ${b}`, `Valor ${c}`, 'Var. R$', 'Cresc%']
  const colsProd = ['Produto',     `Valor ${b}`, `Valor ${c}`, 'Var. R$', 'Cresc%']
  const colsCli  = ['Cliente',     `Valor ${b}`, `Valor ${c}`, 'Var. R$', 'Cresc%']
  const colsUF   = ['UF',          `Valor ${b}`, `Valor ${c}`, 'Var. R$', 'Cresc%']
  tabela('LABORATORIOS (completo)', data.full_lab,  colsLab)
  tabela('PRODUTOS (completo)',     data.full_prod, colsProd)
  tabela('CLIENTES (completo)',     data.full_cli,  colsCli)
  tabela('POR UF',                  data.por_uf,    colsUF)
  const csv = L.join('\r\n')
  const a = Object.assign(document.createElement('a'), {
    href: URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' })),
    download: `dashboard_comparativo_${new Date().toISOString().slice(0, 10)}.csv`,
  })
  a.click(); URL.revokeObjectURL(a.href)
}

function exportarComparativoPDF(data, cards, filtros) {
  const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const b = lblBaseDe(cards), c = lblCompDe(cards)
  const colB = `Valor ${b}`, colC = `Valor ${c}`
  const n = v => { const x = parseBRL(v); return isNaN(x) ? 0 : x }
  const vazio = v => v === null || v === undefined || String(v).trim() === ''
  const money = v => 'R$ ' + _num2(v)
  const sinal = v => (n(v) > 0 ? '+' : '') + money(v)
  const compact = v => {
    const x = n(v), s = x < 0 ? '−' : '', a = Math.abs(x)
    if (a >= 1e6) return `${s}R$ ${(a / 1e6).toFixed(1).replace('.', ',')} mi`
    if (a >= 1e3) return `${s}R$ ${(a / 1e3).toFixed(0)} mil`
    return `${s}R$ ${a.toFixed(0)}`
  }
  const pct = v => {
    if (vazio(v)) return '—'
    const x = parseFloat(String(v).replace(',', '.'))
    return isNaN(x) ? '—' : (x > 0 ? '+' : '') + x.toFixed(1).replace('.', ',') + '%'
  }
  const cor = v => n(v) > 0 ? 'pos' : n(v) < 0 ? 'neg' : 'zero'

  /* ─── tabela genérica ─────────────────────────────────────────
     col = { k, t, tipo, w }   tipo: idx | texto | money | delta | pct | share | faixa */
  const tabela = (rows, cols, max) => {
    if (!rows || !rows.length) return '<p class="vazio">Sem itens neste recorte.</p>'
    const cg = cols.some(x => x.w)
      ? `<colgroup>${cols.map(x => `<col style="width:${x.w || 'auto'}"/>`).join('')}</colgroup>` : ''
    const head = cols.map(x =>
      `<th class="${x.tipo === 'texto' ? '' : 'num'}${x.tipo === 'idx' ? ' idx' : ''}">${esc(x.t)}</th>`).join('')
    const body = (max ? rows.slice(0, max) : rows).map((r, i) => '<tr>' + cols.map(x => {
      if (x.tipo === 'idx')   return `<td class="idx">${i + 1}</td>`
      const v = r[x.k]
      if (x.tipo === 'money') return `<td class="num">${money(v)}</td>`
      if (x.tipo === 'delta') return `<td class="num ${cor(v)}">${sinal(v)}</td>`
      if (x.tipo === 'pct')   return `<td class="num ${vazio(v) ? 'zero' : cor(v)}">${pct(v)}</td>`
      if (x.tipo === 'share') return `<td class="num soft">${String(v ?? '').replace('.', ',')}%</td>`
      if (x.tipo === 'faixa') return `<td class="num"><span class="faixa f${esc(v)}">${esc(v)}</span></td>`
      return `<td>${esc(v || '—')}</td>`
    }).join('') + '</tr>').join('')
    return `<table>${cg}<thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`
  }

  /* colunas completas (tabela ocupando a largura da página) */
  const completas = campo => ([
    { tipo: 'idx', t: '#', w: '4%' },
    { k: campo, t: campo, tipo: 'texto', w: '40%' },
    { k: colB, t: colB, tipo: 'money', w: '15%' },
    { k: colC, t: colC, tipo: 'money', w: '15%' },
    { k: 'Var. R$', t: 'Variação R$', tipo: 'delta', w: '16%' },
    { k: 'Cresc%', t: 'Variação %', tipo: 'pct', w: '10%' },
  ])
  /* colunas enxutas (duas tabelas lado a lado) */
  const enxutas = (campo, destaque) => ([
    { tipo: 'idx', t: '#', w: '6%' },
    { k: campo, t: campo, tipo: 'texto', w: '52%' },
    destaque === 'pct'
      ? { k: 'Cresc%', t: 'Variação %', tipo: 'pct', w: '20%' }
      : { k: 'Var. R$', t: 'Variação R$', tipo: 'delta', w: '22%' },
    destaque === 'pct'
      ? { k: 'Var. R$', t: 'Variação R$', tipo: 'delta', w: '22%' }
      : { k: 'Cresc%', t: 'Variação %', tipo: 'pct', w: '20%' },
  ])

  /* ─── rankings calculados aqui: o relatório sai completo,
         independente do botão %/R$ que estiver ligado na tela ─── */
  const rankPor = (full, key) => {
    let arr = (full || []).filter(r => !vazio(r[key]) && !isNaN(parseBRL(r[key])))
    if (key === 'Cresc%') {
      // mesma regra da tela: base pequena não domina o ranking percentual
      const ok = arr.filter(r => n(r[colC]) >= 1000)
      if (ok.length) arr = ok
    }
    return {
      cresc: arr.filter(r => n(r[key]) > 0).sort((x, y) => n(y[key]) - n(x[key])),
      queda: arr.filter(r => n(r[key]) < 0).sort((x, y) => n(x[key]) - n(y[key])),
    }
  }
  const prodRS  = rankPor(data.full_prod, 'Var. R$')
  const prodPct = rankPor(data.full_prod, 'Cresc%')
  const labPct  = rankPor(data.full_lab,  'Cresc%')
  const cliRS   = rankPor(data.full_cli,  'Var. R$')

  /* ─── leitura automática ────────────────────────────────────── */
  const totB = n(cards.total_base), totC = n(cards.total_comp), dif = n(cards.diferenca)
  const g1 = prodRS.cresc[0], p1 = prodRS.queda[0]
  const somaGanhos = prodRS.cresc.reduce((a, r) => a + n(r['Var. R$']), 0)
  const somaPerdas = prodRS.queda.reduce((a, r) => a + n(r['Var. R$']), 0)

  // Curva ABC por POSIÇÃO, não pelo acumulado da linha: o item que ATRAVESSA
  // os 80% pertence à faixa A. Classificar por `acum <= 80` deixaria esse item
  // fora e a faixa A contradiria a frase "N laboratórios respondem por 80%".
  const abc = data.pareto_laboratorios || []
  const acum = r => parseFloat(String(r['Acum.%']).replace(',', '.'))
  const corte = alvo => { const i = abc.findIndex(r => acum(r) >= alvo); return i >= 0 ? i : abc.length - 1 }
  const lim80 = corte(80), lim95 = corte(95)
  const n80 = lim80 + 1
  const abcMarcado = abc.map((r, i) => ({ ...r, Faixa: i <= lim80 ? 'A' : i <= lim95 ? 'B' : 'C' }))
  const resumoABC = ['A', 'B', 'C'].map(f => {
    const itens = abcMarcado.filter(r => r.Faixa === f)
    const soma = itens.reduce((a, r) => a + n(r[colB]), 0)
    return { _n: itens.length, Faixa: f,
             Itens: `${itens.length} laboratório${itens.length === 1 ? '' : 's'}`,
             Valor: soma, Share: totB ? (soma / totB * 100).toFixed(1) : '0.0' }
  }).filter(r => r._n > 0)

  const filtrosAtivos = [
    filtros?.consultor && `Consultor: ${filtros.consultor}`,
    filtros?.uf        && `UF: ${filtros.uf}`,
    filtros?.lab       && `Laboratório contém: ${filtros.lab}`,
    filtros?.produto   && `Produto contém: ${filtros.produto}`,
    filtros?.cliente   && `Cliente contém: ${filtros.cliente}`,
  ].filter(Boolean)

  const periodo = cards.modo_comp === 'mes'
    ? `${b} comparado com ${c}`
    : `${b} comparado com ${c} — acumulado de janeiro até o mês ${cards.mes_ref}`

  const leitura = `As vendas do período somaram <b>${money(totB)}</b>, contra <b>${money(totC)}</b> no período de comparação —
    ${dif >= 0 ? 'um <b class="pos">crescimento</b>' : 'uma <b class="neg">queda</b>'} de
    <b class="${cor(dif)}">${pct(cards.pct_geral)}</b> (${sinal(dif)}). Dos <b>${cards.itens_analisados}</b> itens
    comparados, <b class="pos">${cards.crescendo} cresceram</b> e <b class="neg">${cards.caindo} caíram</b>.`

  const leitura2 = (g1 || p1) ? `Esse saldo é a soma de <b class="pos">${compact(somaGanhos)}</b> ganhos
    contra <b class="neg">${compact(somaPerdas)}</b> perdidos.
    ${g1 ? `Maior ganho: <b>${esc(g1['Produto'])}</b> (${sinal(g1['Var. R$'])}).` : ''}
    ${p1 ? ` Maior perda: <b>${esc(p1['Produto'])}</b> (${sinal(p1['Var. R$'])}).` : ''}` : ''

  const leitura3 = abc.length
    ? `Concentração: <b>${n80}</b> de ${abc.length} laboratórios respondem por 80% do faturamento de ${esc(b)}.` : ''

  const kpi = (rot, val, sub, cls) =>
    `<div class="kpi"><div class="kpi-rot">${esc(rot)}</div><div class="kpi-val ${cls || ''}">${val}</div>${sub ? `<div class="kpi-sub">${sub}</div>` : ''}</div>`
  const secao = (num, titulo, comoLer, corpo) => `
    <section class="sec">
      <h2><span class="sec-n">${num}</span>${esc(titulo)}</h2>
      ${comoLer ? `<p class="como">${comoLer}</p>` : ''}
      ${corpo}
    </section>`
  const duas = (esq, dir) => `<div class="duas"><div>${esq}</div><div>${dir}</div></div>`
  const sub = t => `<h3>${esc(t)}</h3>`

  const html = `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"/>
<title>Relatorio Comparativo de Vendas — ${esc(b)} x ${esc(c)}</title>
<style>
  @page { size: A4 portrait; margin: 14mm 12mm; }
  * { box-sizing: border-box; }
  body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10px; color: #1f2937; margin: 0; }

  .capa { border-bottom: 3px solid #1e3a5f; padding-bottom: 10px; margin-bottom: 14px; }
  .capa h1 { font-size: 19px; color: #1e3a5f; margin: 0 0 3px; letter-spacing: -.2px; }
  .capa .sub { font-size: 12px; color: #374151; font-weight: 600; }
  .capa .meta { font-size: 9px; color: #6b7280; margin-top: 6px; }
  .chips { margin-top: 7px; }
  .chip { display: inline-block; background: #eef2f7; color: #1e3a5f; border: 1px solid #d7e0ea;
          border-radius: 10px; padding: 2px 8px; font-size: 9px; font-weight: 600; margin: 0 4px 4px 0; }
  .chip.neutro { background: #f8fafc; color: #64748b; border-color: #e5e7eb; font-weight: 500; }

  h2 { font-size: 12px; color: #1e3a5f; margin: 0 0 4px; padding-bottom: 4px;
       border-bottom: 1.5px solid #1e3a5f; display: flex; align-items: center; gap: 7px; }
  .sec-n { background: #1e3a5f; color: #fff; border-radius: 4px; font-size: 9px; padding: 1px 6px; font-weight: 700; }
  .sec { margin-bottom: 15px; }
  .como { font-size: 9px; color: #64748b; margin: 0 0 7px; font-style: italic; }
  h3 { font-size: 9.5px; color: #374151; margin: 7px 0 3px; font-weight: 700; }

  .kpis { display: flex; gap: 8px; margin: 8px 0 10px; }
  .kpi { flex: 1 1 0; background: #f8fafc; border: 1px solid #e5e7eb; border-left: 3px solid #1e3a5f;
         border-radius: 6px; padding: 7px 9px; }
  .kpi-rot { font-size: 8px; color: #6b7280; text-transform: uppercase; letter-spacing: .4px; font-weight: 700; }
  .kpi-val { font-size: 15px; font-weight: 700; color: #1e3a5f; margin-top: 2px; }
  .kpi-sub { font-size: 8px; color: #9ca3af; margin-top: 1px; }

  .destaque { background: #f8fafc; border: 1px solid #e5e7eb; border-radius: 6px;
              padding: 9px 11px; font-size: 10px; line-height: 1.55; }
  .destaque + .destaque { margin-top: 6px; }

  table { border-collapse: collapse; width: 100%; margin-bottom: 4px; table-layout: fixed; }
  thead { display: table-header-group; }
  th { background: #1e3a5f; color: #fff; padding: 4px 6px; text-align: left;
       font-size: 8.5px; font-weight: 600; }
  th.num { text-align: right; }
  th.idx, td.idx { text-align: right; color: #9ca3af; }
  th.idx { color: #c7d2de; }
  td { padding: 3px 6px; border-bottom: 1px solid #eceff3; font-size: 8.5px;
       vertical-align: top; overflow-wrap: anywhere; }
  td.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
  td.soft { color: #6b7280; }
  tbody tr:nth-child(even) td { background: #f9fafb; }
  .pos { color: #047857; font-weight: 600; }
  .neg { color: #b91c1c; font-weight: 600; }
  .zero { color: #9ca3af; }
  .vazio { font-size: 9px; color: #9ca3af; font-style: italic; }

  .duas { display: flex; gap: 12px; align-items: flex-start; }
  .duas > div { flex: 1 1 0; min-width: 0; }

  .faixa { display: inline-block; width: 14px; border-radius: 3px; color: #fff;
           font-weight: 700; font-size: 8px; text-align: center; }
  .fA { background: #047857; } .fB { background: #d97706; } .fC { background: #9ca3af; }

  .notas { font-size: 8.5px; color: #6b7280; line-height: 1.5; border-top: 1px solid #e5e7eb;
           padding-top: 7px; }
  .notas b { color: #374151; }
  @media print { h2, h3, .como { break-after: avoid; } .kpis, .destaque, .duas { break-inside: avoid; } }
</style></head><body>

<div class="capa">
  <h1>Relatório Comparativo de Vendas</h1>
  <div class="sub">${esc(periodo)}</div>
  <div class="chips">
    ${filtrosAtivos.length
      ? filtrosAtivos.map(f => `<span class="chip">${esc(f)}</span>`).join('')
      : '<span class="chip neutro">Sem filtros — todos os consultores e UFs</span>'}
  </div>
  <div class="meta">Gestão à Vista · Oncoprod · gerado em ${esc(new Date().toLocaleString('pt-BR'))}</div>
</div>

${secao('1', 'Resumo executivo',
  'Todos os números deste relatório já consideram os filtros listados acima.', `
  <div class="kpis">
    ${kpi(`Vendas ${b}`, money(totB))}
    ${kpi(`Vendas ${c}`, money(totC))}
    ${kpi('Variação', pct(cards.pct_geral), sinal(dif), cor(dif))}
    ${kpi('Itens comparados', String(cards.itens_analisados), `${cards.crescendo} em alta · ${cards.caindo} em queda`)}
  </div>
  <div class="destaque">${leitura}</div>
  ${leitura2 ? `<div class="destaque">${leitura2}</div>` : ''}
  ${leitura3 ? `<div class="destaque">${leitura3}</div>` : ''}
`)}

${secao('2', 'Impacto em reais — o que moveu o faturamento',
  'Ordenado por reais ganhos e perdidos: é o que explica a diferença do resumo. As duas listas somadas dão exatamente a variação total.',
  `${sub(`Maiores ganhos — produtos (${prodRS.cresc.length} em alta)`)}
   ${tabela(prodRS.cresc, completas('Produto'), 12)}
   ${sub(`Maiores perdas — produtos (${prodRS.queda.length} em queda)`)}
   ${tabela(prodRS.queda, completas('Produto'), 12)}`)}

${secao('3', 'Laboratórios — comparativo completo',
  'Todos os laboratórios com movimento em pelo menos um dos dois períodos, do maior ganho para a maior perda.',
  tabela([...(data.full_lab || [])].sort((x, y) => n(y['Var. R$']) - n(x['Var. R$'])), completas('Laboratório')))}

${secao('4', 'Ritmo — maiores variações percentuais',
  'O percentual mostra velocidade, não tamanho: um item pequeno pode crescer 900% e pesar pouco. Itens com menos de R$ 1.000 no período de comparação ficam de fora deste ranking para não distorcê-lo.',
  duas(
    `${sub('Produtos — maior crescimento')}${tabela(prodPct.cresc, enxutas('Produto', 'pct'), 12)}`,
    `${sub('Produtos — maior queda')}${tabela(prodPct.queda, enxutas('Produto', 'pct'), 12)}`
  ))}

${secao('5', 'Laboratórios — extremos percentuais', '',
  duas(
    `${sub('Maior crescimento')}${tabela(labPct.cresc, enxutas('Laboratório', 'pct'), 10)}`,
    `${sub('Maior queda')}${tabela(labPct.queda, enxutas('Laboratório', 'pct'), 10)}`
  ))}

${secao('6', 'Clientes — quem ganhou e quem perdeu volume',
  'Base para priorizar a agenda: quem cresceu merece manutenção, quem caiu merece diagnóstico.',
  duas(
    `${sub('Maiores ganhos em R$')}${tabela(cliRS.cresc, enxutas('Cliente', 'rs'), 12)}`,
    `${sub('Maiores perdas em R$')}${tabela(cliRS.queda, enxutas('Cliente', 'rs'), 12)}`
  ))}

${secao('7', 'Vendas por UF', 'A mesma comparação distribuída geograficamente.',
  tabela([...(data.por_uf || [])].sort((x, y) => n(y[colB]) - n(x[colB])), completas('UF')))}

${secao('8', 'Curva ABC — concentração do faturamento',
  `Faixa A: laboratórios que somam os primeiros 80% do faturamento de ${esc(b)}. Faixa B: de 80% a 95%. Faixa C: a cauda restante. É o mapa de onde o esforço comercial rende mais por visita.`,
  `${tabela(resumoABC, [
      { k: 'Faixa', t: 'Faixa', tipo: 'faixa', w: '10%' },
      { k: 'Itens', t: 'Quantidade', tipo: 'texto', w: '35%' },
      { k: 'Valor', t: `Faturamento ${b}`, tipo: 'money', w: '30%' },
      { k: 'Share', t: '% do total', tipo: 'share', w: '25%' },
    ])}
   ${sub('Detalhe — laboratórios em ordem de faturamento')}
   ${tabela(abcMarcado, [
      { tipo: 'idx', t: '#', w: '5%' },
      { k: 'Faixa', t: 'Faixa', tipo: 'faixa', w: '9%' },
      { k: 'Laboratório', t: 'Laboratório', tipo: 'texto', w: '38%' },
      { k: colB, t: `Faturamento ${b}`, tipo: 'money', w: '20%' },
      { k: 'Part.%', t: 'Participação', tipo: 'share', w: '14%' },
      { k: 'Acum.%', t: 'Acumulado', tipo: 'share', w: '14%' },
    ], 25)}`)}

<div class="notas">
  <b>Como ler os números.</b>
  A <b>variação em R$</b> é a diferença absoluta entre os dois períodos — é ela que soma exatamente a diferença total do resumo.
  A <b>variação %</b> mostra o ritmo: quando não havia venda no período de comparação e há no período base, aparece como +100%; quando os dois períodos são zero, o item não entra nas listas.
  Um traço (—) na coluna de percentual significa que a comparação não é calculável para aquele item.
  <b>Fonte:</b> base de vendas do Gestão à Vista${filtrosAtivos.length ? `, recortada por ${esc(filtrosAtivos.join(' · '))}` : ''}.
</div>

</body></html>`

  const w = window.open('', '_blank', 'width=1200,height=900')
  if (!w) { alert('Permita pop-ups para gerar o PDF.'); return }
  w.document.write(html); w.document.close(); w.focus()
  setTimeout(() => w.print(), 500)
}

/* ══════════════════════════════════════════════════════════════════
   PAGE PRINCIPAL
   ══════════════════════════════════════════════════════════════════ */
export default function DashboardComparativoPage() {
  const hoje = new Date()
  // MAPA vem do ConsultorProvider (estado do React), NÃO do `export let
  // MAPA_CONSULTORES` do módulo: aquele é preenchido por uma chamada async e,
  // como reatribuir um `let` de módulo não dispara render, num F5 direto nesta
  // página a lista de consultores era montada vazia e só sobrava "Todos".
  const { consultor: consultorSalvo, MAPA } = useConsultor()

  const [params, setParams] = useState({
    ano_base: hoje.getFullYear(),
    ano_comp: hoje.getFullYear() - 1,
    mes_ref: hoje.getMonth() + 1,
    modo_mes: false,
    // Comparação mês x mês: cada lado é um par (mês, ano) independente,
    // o que cobre Ago/2026 vs Jul/2026 e também Jan/2026 vs Dez/2025.
    modo_comp: 'ano',            // 'ano' | 'mes'
    mes_base: hoje.getMonth() + 1,
    mes_comp: hoje.getMonth() + 1 > 1 ? hoje.getMonth() : 12,
  })

  // Troca de modo: ao entrar em "Mês x Mês" propõe o mês de referência atual
  // contra o mês imediatamente anterior (virando o ano quando for janeiro).
  function trocarModoComp(modo) {
    setParams(p => {
      if (modo !== 'mes') return { ...p, modo_comp: 'ano', ano_comp: p.ano_base - 1 }
      const mb = p.mes_ref
      const mc = mb > 1 ? mb - 1 : 12
      return {
        ...p, modo_comp: 'mes',
        mes_base: mb, mes_comp: mc,
        ano_comp: mb > 1 ? p.ano_base : p.ano_base - 1,
      }
    })
  }
  const [filtros, setFiltros] = useState({
    uf: '', consultor: consultorSalvo || '', lab: '', produto: '', cliente: '',
  })
  const [data,    setData]    = useState(null)
  // Recorte (período + filtros) que produziu os dados EM TELA. Sem isso não há
  // como saber se o que está desenhado ainda corresponde à barra de filtros.
  const [aplicado, setAplicado] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error,   setError]   = useState('')
  const [anos,    setAnos]    = useState([])
  const [aba,     setAba]     = useState('ranking')   // 'ranking' | 'graficos'

  // Faturamento por mês — ano selecionável, padrão = ano atual
  const [anoMensal,  setAnoMensal]  = useState(hoje.getFullYear())
  const [porMes,     setPorMes]     = useState(null)
  const [loadingMes, setLoadingMes] = useState(false)
  const [errorMes,   setErrorMes]   = useState('')
  const [metric,  setMetric]  = useState('rs')         // 'pct' | 'rs' — padrão: variação em R$
  const [showExport, setShowExport] = useState(false)

  useEffect(() => {
    if (!showExport) return
    const fechar = () => setShowExport(false)
    window.addEventListener('click', fechar)
    return () => window.removeEventListener('click', fechar)
  }, [showExport])

  useEffect(() => {
    api.get('/vendas/anos').then(r => setAnos(r.data.anos || [])).catch(() => {})
  }, [])

  function gerar() {
    setLoading(true); setError('')
    const q = { ...params }
    if (filtros.uf) {
      const u = filtros.uf.toUpperCase().trim()
      const c = MAPA[u]
      q.uf = c ? c.join(';') : filtros.uf
    }
    Object.entries(filtros).forEach(([k, v]) => { if (v && k !== 'uf') q[k] = v })
    // Snapshot do recorte pedido. Ao chegar a resposta ele vira o "recorte em
    // tela"; num erro, os dados antigos são DESCARTADOS — antes eles ficavam
    // desenhados sob o aviso vermelho, e a tela mostrava o resultado do filtro
    // anterior como se fosse o do filtro novo.
    const recorte = { params: { ...params }, filtros: { ...filtros } }
    api.get('/vendas/dashboard', { params: q })
      .then(r => {
        if (r.data.erro) { setError(r.data.erro); setData(null); setAplicado(null) }
        else { setData(r.data); setAplicado(recorte) }
      })
      .catch(e => {
        setError(e.response?.data?.detail || String(e)); setData(null); setAplicado(null)
      })
      .finally(() => setLoading(false))
    carregarPorMes()
  }

  // Faturamento por mês — respeita os filtros da página (consultor, UF, lab,
  // produto, cliente) + ano próprio. O backend (/vendas/por_mes) aplica ainda
  // o setor do usuário logado. Mesma expansão de UF do gerar().
  function carregarPorMes(ano = anoMensal) {
    setLoadingMes(true); setErrorMes('')
    const q = { ano }
    if (filtros.uf) {
      const u = filtros.uf.toUpperCase().trim()
      const c = MAPA[u]
      q.uf = c ? c.join(';') : filtros.uf
    }
    Object.entries(filtros).forEach(([k, v]) => { if (v && k !== 'uf') q[k] = v })
    api.get('/vendas/por_mes', { params: q })
      .then(r => setPorMes(r.data))
      .catch(e => setErrorMes(e.response?.data?.detail || String(e)))
      .finally(() => setLoadingMes(false))
  }

  useEffect(() => { gerar() }, [])

  const consultoresList = Object.keys(MAPA || {}).sort()
  const anosOpts = anos.length > 0 ? anos : ['2026', '2025', '2024', '2023', '2022', '2021']
  // Anos do seletor mensal — garante que o ano atual (padrão) esteja sempre
  // presente; tudo como STRING para evitar chave/valor duplicados no <select>
  const anosMensal = [...new Set([String(anoMensal), ...anosOpts.map(String)])]
  const meses = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
                 'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro']

  const cards = data?.cards
  const grafico = data?.grafico_uf || []
  const lblBase = lblBaseDe(cards)
  const lblComp = lblCompDe(cards)

  const colsLab  = ['Laboratório', `Valor ${lblBase}`, `Valor ${lblComp}`, 'Var. R$', 'Cresc%']
  const colsProd = ['Produto',     `Valor ${lblBase}`, `Valor ${lblComp}`, 'Var. R$', 'Cresc%']
  const colsCli  = ['Cliente',     `Valor ${lblBase}`, `Valor ${lblComp}`, 'Var. R$', 'Cresc%']
  const colsUF   = ['UF',          `Valor ${lblBase}`, `Valor ${lblComp}`, 'Var. R$', 'Cresc%']
  const colsPareto     = ['Laboratório', `Valor ${lblBase}`, 'Part.%', 'Acum.%']
  const colsParetoProd = ['Produto',     `Valor ${lblBase}`, 'Part.%', 'Acum.%']

  /* conjuntos completos (fallback p/ top10 se backend antigo) */
  const fullLab  = data?.full_lab  || []
  const fullProd = data?.full_prod || []
  const fullCli  = data?.full_cli  || []

  const rankLab  = useMemo(() => rankear(fullLab,  metric, lblComp), [fullLab,  metric, lblComp])
  const rankProd = useMemo(() => rankear(fullProd, metric, lblComp), [fullProd, metric, lblComp])
  const rankCli  = useMemo(() => rankear(fullCli,  metric, lblComp), [fullCli,  metric, lblComp])

  const metricKey   = metric === 'pct' ? 'Cresc%' : 'Var. R$'
  const sortCresc   = { col: metricKey, dir: 'desc' }
  const sortQueda   = { col: metricKey, dir: 'asc' }
  // Ordenação de abertura das tabelas de visão geral: variação em R$, do maior
  // para o menor. Independe do toggle %/R$ — quem manda ali é a coluna, não a
  // métrica de ranking. Nas tabelas de "Maior Queda" a ordem segue crescente
  // (mais negativo primeiro), senão a maior queda cairia para o fim da lista.
  const sortRS      = { col: 'Var. R$', dir: 'desc' }
  const metricLabel = metric === 'pct' ? 'crescimento %' : 'variação R$'

  /* Recorte em tela × barra de filtros: se divergirem, o usuário precisa saber
     que está olhando o resultado do pedido ANTERIOR até clicar em Atualizar. */
  const desatualizado = !!aplicado &&
    JSON.stringify({ p: params, f: filtros }) !== JSON.stringify({ p: aplicado.params, f: aplicado.filtros })

  const chipsRecorte = aplicado ? [
    aplicado.filtros.consultor ? `Consultor: ${aplicado.filtros.consultor}` : 'Todos os consultores',
    `${lblBase} vs ${lblComp}`,
    aplicado.filtros.uf      && `UF: ${aplicado.filtros.uf}`,
    aplicado.filtros.lab     && `Lab: ${aplicado.filtros.lab}`,
    aplicado.filtros.produto && `Produto: ${aplicado.filtros.produto}`,
    aplicado.filtros.cliente && `Cliente: ${aplicado.filtros.cliente}`,
  ].filter(Boolean) : []

  /* cards KPI */
  const crescInfo = corPct(cards?.pct_geral)
  const kpiCards = cards ? [
    { icon: DollarSign, iconBg: 'bg-brand-600',  label: `Vendas ${lblBase}`, value: fmtBRLM(cards.total_base), sub: fmtBRL(cards.total_base) },
    { icon: DollarSign, iconBg: 'bg-slate-500',  label: `Vendas ${lblComp}`, value: fmtBRLM(cards.total_comp), sub: fmtBRL(cards.total_comp) },
    { icon: crescInfo.icon, iconBg: crescInfo.bg, label: `Crescimento ${lblBase} vs ${lblComp}`,
      value: fmtPct(cards.pct_geral), badge: `${cards.diferenca < 0 ? '' : '+'}${fmtBRLM(cards.diferenca)}`, badgeColor: crescInfo.text },
    { icon: BarChart3, iconBg: 'bg-violet-500',  label: 'Itens Analisados', value: fmtNum(cards.itens_analisados, 0) },
    { icon: TrendingUp, iconBg: 'bg-emerald-500', label: 'Em Crescimento', value: cards.crescendo,
      badge: cards.crescendo > 0 ? `${((cards.crescendo / cards.itens_analisados) * 100).toFixed(0)}% dos itens` : undefined, badgeColor: 'text-emerald-500' },
    { icon: TrendingDown, iconBg: 'bg-red-500',   label: 'Em Queda', value: cards.caindo,
      badge: cards.caindo > 0 ? `${((cards.caindo / cards.itens_analisados) * 100).toFixed(0)}% dos itens` : undefined, badgeColor: 'text-red-500' },
    cards.modo_comp === 'mes'
      ? { icon: Calendar, iconBg: 'bg-amber-500', label: 'Período', value: lblBase, sub: `vs ${lblComp}` }
      : { icon: Calendar, iconBg: 'bg-amber-500', label: 'Período', value: meses[cards.mes_ref - 1],
          sub: params.modo_mes ? 'Apenas o mês' : `Jan–${meses[cards.mes_ref - 1]}` },
  ] : []

  return (
    <div className="p-6 space-y-5">

      {/* Cabeçalho */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <BarChart3 size={22} className="text-brand-600" />
            Dashboard Comparativo de Vendas
          </h1>
          <p className="text-gray-500 text-sm mt-0.5">
            {params.modo_comp === 'mes' ? 'Análise mês vs mês' : 'Análise ano vs ano'} — crescimento, Top, Pareto
          </p>
        </div>

        {/* Exportar (Excel / PDF) */}
        {data && cards && (
          <div className="relative">
            <button
              onClick={e => { e.stopPropagation(); setShowExport(v => !v) }}
              className="flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition">
              <Download size={15} /> Exportar
            </button>
            {showExport && (
              <div className="absolute right-0 mt-1 w-52 bg-white border border-gray-200 rounded-lg shadow-lg z-50 overflow-hidden">
                <button
                  onClick={() => { setShowExport(false); exportarComparativoCSV(data, cards) }}
                  className="w-full flex items-center gap-2 px-4 py-2.5 text-sm text-gray-700 hover:bg-gray-50 transition">
                  <Download size={15} className="text-emerald-600" /> Exportar Excel (CSV)
                </button>
                <button
                  onClick={() => { setShowExport(false); exportarComparativoPDF(data, cards, aplicado?.filtros) }}
                  className="w-full flex items-center gap-2 px-4 py-2.5 text-sm text-gray-700 hover:bg-gray-50 transition border-t border-gray-100">
                  <Printer size={15} className="text-red-500" /> Exportar PDF
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Filtros */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-9 gap-3 items-end">
          <div>
            <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Comparar</label>
            <select value={params.modo_comp} onChange={e => trocarModoComp(e.target.value)}
              className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
              <option value="ano">Ano × Ano</option>
              <option value="mes">Mês × Mês</option>
            </select>
          </div>

          {params.modo_comp === 'mes' ? (
            <>
              {/* Ordem cronológica: mês anterior à esquerda, mês atual à direita.
                  O backend garante que o mais recente seja sempre o período
                  avaliado, mesmo que os dois sejam preenchidos ao contrário. */}
              <div>
                <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Mês Anterior</label>
                <select value={params.mes_comp} onChange={e => setParams(p => ({ ...p, mes_comp: Number(e.target.value) }))}
                  className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
                  {meses.map((m, i) => <option key={i + 1} value={i + 1}>{m}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Ano</label>
                <select value={params.ano_comp} onChange={e => setParams(p => ({ ...p, ano_comp: Number(e.target.value) }))}
                  className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
                  {anosOpts.map(a => <option key={a} value={a}>{a}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Mês Atual</label>
                <select value={params.mes_base} onChange={e => setParams(p => ({ ...p, mes_base: Number(e.target.value) }))}
                  className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
                  {meses.map((m, i) => <option key={i + 1} value={i + 1}>{m}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Ano</label>
                <select value={params.ano_base} onChange={e => setParams(p => ({ ...p, ano_base: Number(e.target.value) }))}
                  className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
                  {anosOpts.map(a => <option key={a} value={a}>{a}</option>)}
                </select>
              </div>
            </>
          ) : (
            <>
              {/* Também em ordem cronológica: ano anterior à esquerda, ano atual
                  à direita — igual ao modo mês. A troca é garantida no backend. */}
              <div>
                <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Ano Anterior</label>
                <select value={params.ano_comp} onChange={e => setParams(p => ({ ...p, ano_comp: Number(e.target.value) }))}
                  className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
                  {anosOpts.map(a => <option key={a} value={a}>{a}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Ano Atual</label>
                <select value={params.ano_base} onChange={e => setParams(p => ({ ...p, ano_base: Number(e.target.value) }))}
                  className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
                  {anosOpts.map(a => <option key={a} value={a}>{a}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Mês Ref.</label>
                <select value={params.mes_ref} onChange={e => setParams(p => ({ ...p, mes_ref: Number(e.target.value) }))}
                  className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
                  {meses.map((m, i) => <option key={i + 1} value={i + 1}>{m}</option>)}
                </select>
              </div>
              <div className="flex items-end pb-1.5">
                <label className="flex items-center gap-2 text-xs text-gray-600 cursor-pointer select-none">
                  <input type="checkbox" checked={params.modo_mes}
                    onChange={e => setParams(p => ({ ...p, modo_mes: e.target.checked }))}
                    className="accent-brand-600 w-3.5 h-3.5" />
                  Só o mês
                </label>
              </div>
            </>
          )}
          <div>
            <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Consultor</label>
            <select value={filtros.consultor} onChange={e => setFiltros(f => ({ ...f, consultor: e.target.value }))}
              className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm bg-white focus:ring-2 focus:ring-brand-400 outline-none">
              <option value="">Todos</option>
              {consultoresList.map(n => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">UF</label>
            <input value={filtros.uf} onChange={e => setFiltros(f => ({ ...f, uf: e.target.value }))}
              placeholder="Ex: SP"
              className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
          </div>
          <div>
            <label className="block text-[10px] font-semibold text-gray-400 uppercase mb-1">Laboratório</label>
            <input value={filtros.lab} onChange={e => setFiltros(f => ({ ...f, lab: e.target.value }))}
              placeholder="Contém…"
              className="w-full border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
          </div>
          <button onClick={gerar} disabled={loading}
            className="flex items-center justify-center gap-2 px-4 py-1.5 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
            {loading ? 'Gerando…' : 'Atualizar'}
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertCircle size={18} className="flex-shrink-0 mt-0.5" /><p>{error}</p>
        </div>
      )}

      {loading && !data && (
        <div className="flex items-center justify-center py-16 text-gray-400 text-sm gap-2">
          <RefreshCw size={16} className="animate-spin" /> Gerando dashboard…
        </div>
      )}

      {data && cards && (
        <>
          {/* ── Recorte em tela ─────────────────────────────────── */}
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-gray-400 font-medium">Mostrando:</span>
            {chipsRecorte.map((t, i) => (
              <span key={i} className="px-2 py-0.5 rounded-full bg-brand-50 text-brand-700 border border-brand-100 font-medium">
                {t}
              </span>
            ))}
            {desatualizado && (
              <span className="px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 font-semibold">
                filtros alterados — clique em Atualizar
              </span>
            )}
          </div>

          {/* ── KPI Cards ───────────────────────────────────────── */}
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
            {kpiCards.map((c, i) => <KpiCard key={i} {...c} />)}
          </div>

          {/* ── Gráfico UF (com seletor % / R$) ─────────────────── */}
          {grafico.length > 0 && (
            <ExpandableCard
              title="Crescimento por UF"
              compactHeight={360}
              headerClass="border-gray-100"
              controls={<MetricToggle value={metric} onChange={setMetric} />}>
              {(expanded) => {
                const valKey = metric === 'pct' ? 'pct' : 'rs'
                const fmtBar = v => metric === 'pct' ? `${v > 0 ? '+' : ''}${v.toFixed(0)}%` : fmtBRLM(v)
                return (
                  <div className="p-4">
                    <p className="text-xs text-gray-400 mb-3">
                      <span className="inline-flex items-center gap-1 mr-3">
                        <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500 inline-block" /> Crescimento
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <span className="w-2.5 h-2.5 rounded-sm bg-red-500 inline-block" /> Queda
                      </span>
                    </p>
                    <ResponsiveContainer width="100%" height={expanded ? 440 : 280}>
                      <BarChart data={grafico} margin={{ top: 12, right: 12, left: 0, bottom: 4 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" />
                        <XAxis dataKey="nome" tick={{ fontSize: 11 }} />
                        <YAxis tick={{ fontSize: 11 }} tickFormatter={v => metric === 'pct' ? `${v}%` : fmtBRLM(v)} />
                        <Tooltip formatter={v => [metric === 'pct' ? `${Number(v).toFixed(1)}%` : fmtBRL(v),
                          metric === 'pct' ? 'Crescimento' : 'Variação R$']} labelStyle={{ fontSize: 11 }} />
                        <ReferenceLine y={0} stroke="#d1d5db" strokeWidth={1.5} />
                        <Bar dataKey={valKey} radius={[4, 4, 0, 0]}
                          label={{ position: 'top', fontSize: 9, formatter: fmtBar }}>
                          {grafico.map((d, i) => <Cell key={i} fill={(d[valKey] || 0) >= 0 ? '#10b981' : '#ef4444'} />)}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                )
              }}
            </ExpandableCard>
          )}

          {/* ── Faturamento por mês (ano selecionável — padrão ano atual) ── */}
          <ExpandableCard
            title="📅 Faturamento por Mês"
            compactHeight={360}
            subtitle={porMes?.total_geral != null ? `Total ${anoMensal}: ${fmtBRL(porMes.total_geral)}` : undefined}
            controls={
              <select value={String(anoMensal)}
                onChange={e => { const a = Number(e.target.value); setAnoMensal(a); carregarPorMes(a) }}
                className="border border-gray-200 rounded-lg px-2 py-1 text-xs bg-white focus:ring-2 focus:ring-brand-400 outline-none">
                {anosMensal.map(a => <option key={a} value={a}>{a}</option>)}
              </select>
            }>
            {(expanded) => {
              if (loadingMes)
                return <p className="p-5 text-xs text-gray-400 flex items-center gap-1.5"><RefreshCw size={13} className="animate-spin" />Carregando…</p>
              if (errorMes)
                return <p className="p-5 text-xs text-red-500">{errorMes}</p>
              const mesesData = (porMes?.meses ?? []).map(m => ({
                rotulo: `${String(m.mes).padStart(2, '0')}/${m.ano}`,
                total_valor: Number(m.total_valor ?? 0),
              }))
              if (!mesesData.length)
                return <p className="p-5 text-xs text-gray-400">Sem vendas para {anoMensal}.</p>
              return (
                <div className="p-4">
                  <ResponsiveContainer width="100%" height={expanded ? 440 : 280}>
                    <BarChart data={mesesData} margin={{ top: 12, right: 12, left: 0, bottom: 4 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" />
                      <XAxis dataKey="rotulo" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} tickFormatter={fmtBRLM} />
                      <Tooltip formatter={(v) => [fmtBRL(v), 'Vendido']} labelStyle={{ fontSize: 11 }} />
                      <Bar dataKey="total_valor" name="Vendido" fill="#0d9488" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )
            }}
          </ExpandableCard>

          {/* ── Barra de controle: métrica de crescimento/queda ─── */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex gap-1 border-b border-gray-200">
              {[
                { key: 'ranking',  label: '🏆 Ranking & Tabelas' },
                { key: 'graficos', label: '📊 Gráficos de Análise' },
              ].map(t => (
                <button key={t.key} onClick={() => setAba(t.key)}
                  className={`px-5 py-2.5 text-sm font-medium border-b-2 transition ${
                    aba === t.key ? 'border-brand-600 text-brand-700' : 'border-transparent text-gray-500 hover:text-gray-700'
                  }`}>
                  {t.label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2 text-xs text-gray-500">
              <span className="font-medium">Crescimento e queda em:</span>
              <MetricToggle value={metric} onChange={setMetric} />
            </div>
          </div>

          {/* ── ABA RANKING ─────────────────────────────────────── */}
          {aba === 'ranking' && (
            <div className="space-y-5">
              <p className="text-xs text-gray-400">
                Clique nos cabeçalhos para ordenar. Os cards mostram todos os itens com rolagem;
                use o botão <Maximize2 size={11} className="inline" /> para expandir e ver o conjunto completo.
                Ranking de crescimento/queda por <b>{metricLabel}</b>.
              </p>

              {/* Laboratórios — comparativo completo */}
              <TabelaComparativa titulo="🔬 Laboratórios — Comparativo completo"
                dados={fullLab} colunas={colsLab} compactHeight={360} defaultSort={sortRS} />

              {/* Crescimento × queda — métrica selecionada */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <TabelaComparativa titulo="🏆 Produtos — Maior Crescimento"  dados={rankProd.cresc} colunas={colsProd} acento="green" defaultSort={sortCresc} />
                <TabelaComparativa titulo="🔻 Produtos — Maior Queda"        dados={rankProd.queda} colunas={colsProd} acento="red"   defaultSort={sortQueda} />
                <TabelaComparativa titulo="🏆 Laboratórios — Maior Crescimento" dados={rankLab.cresc} colunas={colsLab} acento="green" defaultSort={sortCresc} />
                <TabelaComparativa titulo="🔻 Laboratórios — Maior Queda"    dados={rankLab.queda} colunas={colsLab} acento="red"   defaultSort={sortQueda} />
                <TabelaComparativa titulo="🏆 Clientes — Maior Crescimento"  dados={rankCli.cresc} colunas={colsCli} acento="green" defaultSort={sortCresc} />
                <TabelaComparativa titulo="🔻 Clientes — Maior Queda"        dados={rankCli.queda} colunas={colsCli} acento="red"   defaultSort={sortQueda} />
              </div>

              {/* UF */}
              {data.por_uf?.length > 0 && (
                <TabelaComparativa titulo="🌎 Vendas por UF" dados={data.por_uf} colunas={colsUF} compactHeight={360} defaultSort={sortRS} />
              )}

              {/* Pareto */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <TabelaComparativa titulo="📊 Pareto — Laboratórios" dados={data.pareto_laboratorios} colunas={colsPareto} />
                <TabelaComparativa titulo="📊 Pareto — Produtos"     dados={data.pareto_produtos}    colunas={colsParetoProd} />
              </div>
            </div>
          )}

          {/* ── ABA GRÁFICOS ────────────────────────────────────── */}
          {aba === 'graficos' && (
            <div className="space-y-5">
              <p className="text-xs text-gray-400">
                Mostrando <b>{metricLabel}</b>. Cada card exibe todos os itens com rolagem;
                use <Maximize2 size={11} className="inline" /> para expandir.
                Barras <span className="text-emerald-600 font-semibold">verdes</span> = crescimento ·{' '}
                <span className="text-red-600 font-semibold">vermelhas</span> = queda ·{' '}
                <span className="text-blue-600 font-semibold">azuis</span> = faturamento.
              </p>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <ChartRank titulo={`🔬 Laboratórios — Crescimento (${metricLabel})`} dados={rankLab.cresc}  colNome="Laboratório" metric={metric} />
                <ChartRank titulo={`🔻 Laboratórios — Queda (${metricLabel})`}        dados={rankLab.queda}  colNome="Laboratório" metric={metric} />
                <ChartRank titulo={`💊 Produtos — Crescimento (${metricLabel})`}      dados={rankProd.cresc} colNome="Produto"     metric={metric} />
                <ChartRank titulo={`🔻 Produtos — Queda (${metricLabel})`}            dados={rankProd.queda} colNome="Produto"     metric={metric} />
              </div>

              {/* Clientes por faturamento */}
              <ChartValor titulo={`👥 Clientes — Faturamento ${lblBase} (azul = cresceu · laranja = caiu)`}
                dados={fullCli} colNome="Cliente" lbl={lblBase} compactHeight={420} />

              {/* Pareto visual */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <ChartPareto titulo="📊 Curva ABC — Laboratórios" dados={data.pareto_laboratorios} colNome="Laboratório" lbl={lblBase} />
                <ChartPareto titulo="📊 Curva ABC — Produtos"     dados={data.pareto_produtos}    colNome="Produto"     lbl={lblBase} />
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}
