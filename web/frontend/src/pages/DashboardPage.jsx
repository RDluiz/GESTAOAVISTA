import { useEffect, useState, useCallback } from 'react'
import { Link } from 'react-router-dom'
import api from '../api/client'
import { FileText, ShoppingCart, Download, Printer } from 'lucide-react'
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, Legend,
} from 'recharts'
import { useConsultor } from '../hooks/useConsultor'
import { fmtBRL, fmtBRLM, fmtQty, escaparCSV } from '../utils/format'


const MESES_ABREV = ['Jan','Fev','Mar','Abr','Mai','Jun','Jul','Ago','Set','Out','Nov','Dez']

function fmtMes(str) {
  const [ano, mes] = str.split('-')
  return `${MESES_ABREV[parseInt(mes, 10) - 1]}/${ano.slice(2)}`
}

/* ─── Export CSV (dashboard completo) ───────────────────────────────── */
function exportarDashboardCSV({
  stats, consultor, anoSel, anoBase, anoAnt,
  dadosAnoAtual, dadosComp, dadosUF, mesLimite, MESES_ABREV,
}) {
  const esc = escaparCSV
  const lines = ['﻿']

  // Cabeçalho
  lines.push('=== GESTÃO A VISTA - DASHBOARD ===')
  lines.push(`Exportado em: ${new Date().toLocaleString('pt-BR')}`)
  lines.push(`Consultor: ${consultor === 'TODOS' ? 'Todos' : consultor}`)
  lines.push(`Ano: ${anoSel}`)
  lines.push('')

  // Stats
  lines.push('RESUMO')
  lines.push('Indicador;Valor')
  lines.push(`Contratos;${stats.contratos ?? '-'}`)
  lines.push(`Registros de Venda;${stats.vendas ?? '-'}`)
  lines.push('')

  // Vendas por Mês
  lines.push(`VENDAS POR MÊS - ${anoBase}`)
  lines.push('Mês;Valor')
  dadosAnoAtual.forEach(d => lines.push(`${d.mes};${d.valor}`))
  const totalAno = dadosAnoAtual.reduce((a, d) => a + d.valor, 0)
  lines.push(`TOTAL;${totalAno}`)
  lines.push('')

  // Comparativo
  lines.push(`COMPARATIVO ${anoBase} × ${anoAnt}`)
  lines.push(`Mês;${anoBase};${anoAnt}`)
  const mesesLabel = MESES_ABREV.slice(0, mesLimite)
  dadosComp.forEach(d => lines.push(`${d.mes};${d[anoBase] ?? 0};${d[anoAnt] ?? 0}`))
  const totalBase = dadosComp.reduce((a, d) => a + (d[anoBase] ?? 0), 0)
  const totalAnt  = dadosComp.reduce((a, d) => a + (d[anoAnt] ?? 0), 0)
  lines.push(`TOTAL;${totalBase};${totalAnt}`)
  lines.push('')

  // Vendas por UF
  lines.push('VENDAS POR UF')
  lines.push('UF;Valor')
  dadosUF.forEach(d => lines.push(`${d.uf};${d.total}`))
  const totalUF = dadosUF.reduce((a, d) => a + d.total, 0)
  lines.push(`TOTAL;${totalUF}`)

  // Download
  const csv = lines.join('\r\n')
  const a = Object.assign(document.createElement('a'), {
    href: URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' })),
    download: `dashboard_${new Date().toISOString().slice(0, 10)}.csv`,
  })
  a.click()
  URL.revokeObjectURL(a.href)
}

/* ─── Export PDF (dashboard completo) ────────────────────────────────── */
function exportarDashboardPDF({
  stats, consultor, anoSel, anoBase, anoAnt,
  dadosAnoAtual, dadosComp, dadosUF, mesLimite, MESES_ABREV,
}) {
  const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const hoje = new Date().toLocaleDateString('pt-BR')
  const totalAno = dadosAnoAtual.reduce((a, d) => a + d.valor, 0)
  const totalBase = dadosComp.reduce((a, d) => a + (d[anoBase] ?? 0), 0)
  const totalAnt  = dadosComp.reduce((a, d) => a + (d[anoAnt] ?? 0), 0)
  const totalUF   = dadosUF.reduce((a, d) => a + d.total, 0)
  const mesesLabel = MESES_ABREV.slice(0, mesLimite)

  const html = `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"/><title>Dashboard - Gestao a Vista</title>
<style>
body{font-family:Arial,sans-serif;font-size:11px;margin:10mm;color:#333}
h1{font-size:18px;color:#1e3a5f;margin-bottom:2px}
h2{font-size:14px;color:#1e3a5f;margin:20px 0 8px;border-bottom:2px solid #1e3a5f;padding-bottom:4px}
h3{font-size:12px;color:#374151;margin:12px 0 6px}
.info{font-size:10px;color:#6b7280;margin-bottom:16px}
table{border-collapse:collapse;width:100%;margin-bottom:12px}
th{background:#1e3a5f;color:#fff;padding:5px 8px;text-align:left;white-space:nowrap;font-size:10px}
td{padding:4px 8px;border-bottom:1px solid #e5e7eb;font-size:10px}
tr:nth-child(even) td{background:#f8fafc}
.total-row td{font-weight:bold;border-top:2px solid #1e3a5f;background:#eef2f7!important}
.stat-grid{display:flex;gap:16px;margin:12px 0}
.stat-box{background:#f0f4f8;border-radius:8px;padding:12px 20px;flex:1}
.stat-label{font-size:10px;color:#6b7280;text-transform:uppercase}
.stat-value{font-size:22px;font-weight:bold;color:#1e3a5f;margin-top:2px}
@media print{@page{size:landscape;margin:8mm}body{margin:0;padding:8mm}}
</style></head><body>
<h1>Gestao a Vista — Dashboard</h1>
<p class="info">Exportado em: ${esc(hoje)} | Consultor: ${esc(consultor === 'TODOS' ? 'Todos' : consultor)} | Ano: ${anoSel}</p>

<h2>Resumo</h2>
<div class="stat-grid">
  <div class="stat-box"><div class="stat-label">Contratos</div><div class="stat-value">${stats.contratos?.toLocaleString('pt-BR') ?? '-'}</div></div>
  <div class="stat-box"><div class="stat-label">Registros de Venda</div><div class="stat-value">${stats.vendas?.toLocaleString('pt-BR') ?? '-'}</div></div>
</div>

<h2>Vendas por Mes — ${anoBase}</h2>
<p class="info">${anoBase === new Date().getFullYear() ? `Jan a ${MESES_ABREV[mesLimite-1]} (ano corrente)` : 'Jan a Dez'}</p>
<table><thead><tr><th>Mes</th><th style="text-align:right">Valor</th></tr></thead><tbody>
${dadosAnoAtual.map(d => `<tr><td>${esc(d.mes)}</td><td style="text-align:right">R$ ${d.valor.toLocaleString('pt-BR')}</td></tr>`).join('')}
<tr class="total-row"><td>TOTAL</td><td style="text-align:right">R$ ${totalAno.toLocaleString('pt-BR')}</td></tr>
</tbody></table>

<h2>Comparativo ${anoBase} x ${anoAnt}</h2>
<p class="info">Mesmo periodo (Jan a ${MESES_ABREV[mesLimite-1]})</p>
<table><thead><tr><th>Mes</th><th style="text-align:right">${anoBase}</th><th style="text-align:right">${anoAnt}</th><th style="text-align:right">Variacao</th></tr></thead><tbody>
${dadosComp.map(d => {
  const vBase = d[anoBase] ?? 0
  const vAnt  = d[anoAnt] ?? 0
  const variacao = vAnt > 0 ? (((vBase - vAnt) / vAnt) * 100).toFixed(1) : '-'
  return `<tr><td>${esc(d.mes)}</td><td style="text-align:right">R$ ${vBase.toLocaleString('pt-BR')}</td><td style="text-align:right">R$ ${vAnt.toLocaleString('pt-BR')}</td><td style="text-align:right">${variacao !== '-' ? (variacao > 0 ? '+' : '') + variacao + '%' : '-'}</td></tr>`
}).join('')}
<tr class="total-row"><td>TOTAL</td><td style="text-align:right">R$ ${totalBase.toLocaleString('pt-BR')}</td><td style="text-align:right">R$ ${totalAnt.toLocaleString('pt-BR')}</td><td style="text-align:right">${totalAnt > 0 ? (((totalBase - totalAnt) / totalAnt) * 100).toFixed(1) + '%' : '-'}</td></tr>
</tbody></table>

<h2>Vendas por UF</h2>
<table><thead><tr><th>UF</th><th style="text-align:right">Valor</th></tr></thead><tbody>
${dadosUF.map(d => `<tr><td>${esc(d.uf)}</td><td style="text-align:right">R$ ${d.total.toLocaleString('pt-BR')}</td></tr>`).join('')}
<tr class="total-row"><td>TOTAL</td><td style="text-align:right">R$ ${totalUF.toLocaleString('pt-BR')}</td></tr>
</tbody></table>
</body></html>`

  const w = window.open('', '_blank', 'width=1200,height=800')
  if (!w) { alert('Permita pop-ups para gerar o PDF.'); return }
  w.document.write(html); w.document.close(); w.focus()
  setTimeout(() => w.print(), 400)
}

function StatCard({ icon: Icon, label, value, sub, color, loading }) {
  return (
    <div className="bg-white rounded-xl shadow-sm p-5 flex items-start gap-4">
      <div className={`p-3 rounded-xl flex-shrink-0 ${color}`}>
        <Icon size={22} className="text-white" />
      </div>
      <div className="min-w-0">
        <p className="text-xs font-medium text-gray-500 uppercase tracking-wide">{label}</p>
        <p className="text-2xl font-bold text-gray-800 mt-0.5">
          {loading
            ? <span className="inline-block w-20 h-7 bg-gray-200 animate-pulse rounded" />
            : (value ?? '—')}
        </p>
        {sub && !loading && <p className="text-xs text-gray-400 mt-0.5">{sub}</p>}
      </div>
    </div>
  )
}

function EmptyChart({ msg = 'Sem dados' }) {
  return (
    <div className="h-52 flex items-center justify-center text-gray-300 text-sm">{msg}</div>
  )
}

const tooltipStyle = { fontSize: 12 }
const tickStyle    = { fontSize: 11 }

export default function DashboardPage() {
  const anoHoje = new Date().getFullYear()
  const mesHoje = new Date().getMonth() + 1 // 1-12
  // Lista do CONTEXTO, não do MAPA_CONSULTORES do módulo: aquele é um `let`
  // preenchido depois da chamada à API e não re-renderiza — num F5 direto
  // nesta página o seletor ficava só com "Todos" (corrigido em 01/10/2026).
  const { consultor: consultorSalvo, MAPA } = useConsultor()
  const CONSULTORES = ['TODOS', ...Object.keys(MAPA || {})]

  // ── estado ──────────────────────────────────────────────────────────────
  const [stats,         setStats]         = useState({})
  const [loadingStats,  setLoadingStats]  = useState(true)

  const [consultor,     setConsultor]     = useState(() => consultorSalvo || 'TODOS')

  // Sincroniza o estado local com o consultor global (context)
  useEffect(() => {
    setConsultor(consultorSalvo || 'TODOS')
  }, [consultorSalvo])
  const [anoSel,        setAnoSel]        = useState(anoHoje)
  const [anosDisp,      setAnosDisp]      = useState([anoHoje])

  const [dadosMes,      setDadosMes]      = useState([])
  const [ufData,        setUfData]        = useState([])
  const [anoBase,       setAnoBase]       = useState(anoHoje)
  const [anoAnt,        setAnoAnt]        = useState(anoHoje - 1)
  const [loadingCharts, setLoadingCharts] = useState(true)

  // ── anos disponíveis ─────────────────────────────────────────────────────
  useEffect(() => {
    api.get('/vendas/anos')
      .then(r => {
        const anos = (r.data.anos || []).map(Number).filter(a => a >= 2020).sort((a,b) => b-a)
        if (anos.length) setAnosDisp(anos)
      })
      .catch(() => {})
  }, [])

  // ── cards de totais ──────────────────────────────────────────────────────
  useEffect(() => {
    const params = consultor !== 'TODOS' ? { consultor } : {}
    Promise.allSettled([
      api.get('/contratos/', { params }).then(r => r.data.total),
      api.get('/vendas/', { params }).then(r => r.data.total),
    ]).then(([contratos, vendas]) => {
      setStats({
        contratos: contratos.status === 'fulfilled' ? contratos.value : null,
        vendas:    vendas.status    === 'fulfilled' ? vendas.value    : null,
      })
    }).finally(() => setLoadingStats(false))
  }, [consultor])

  // ── dados dos gráficos (quando filtros mudam) ─────────────────────────────
  useEffect(() => {
    setLoadingCharts(true)
    const params = new URLSearchParams({ ano: anoSel })
    if (consultor !== 'TODOS') params.set('consultor', consultor)

    api.get(`/cmm/por_mes?${params}`)
      .then(r => {
        setDadosMes(r.data.dados  ?? [])
        setUfData(r.data.ufs      ?? [])
        setAnoBase(r.data.ano_base    ?? anoSel)
        setAnoAnt(r.data.ano_anterior ?? anoSel - 1)
      })
      .catch(() => {})
      .finally(() => setLoadingCharts(false))
  }, [consultor, anoSel])

  // ── gráfico 1: vendas do ano selecionado (Jan → mês atual ou Dez) ─────────
  const mesLimite = anoBase === anoHoje ? mesHoje : 12

  const dadosAnoAtual = MESES_ABREV.slice(0, mesLimite).map((mes, idx) => {
    const mesNum = idx + 1
    const row = dadosMes.find(d => d.ano_num === anoBase && d.mes_num === mesNum)
    return { mes, valor: row ? Math.round(row.total_valor) : 0 }
  })

  // ── gráfico 2: comparativo mesmo período ─────────────────────────────────
  const dadosComp = MESES_ABREV.slice(0, mesLimite).map((mes, idx) => {
    const mesNum = idx + 1
    const r1 = dadosMes.find(d => d.ano_num === anoBase && d.mes_num === mesNum)
    const r2 = dadosMes.find(d => d.ano_num === anoAnt  && d.mes_num === mesNum)
    return {
      mes,
      [anoBase]: r1 ? Math.round(r1.total_valor) : 0,
      [anoAnt]:  r2 ? Math.round(r2.total_valor) : 0,
    }
  })

  // ── gráfico 3: UF (barras horizontais) ───────────────────────────────────
  const dadosUF = ufData
    .map(d => ({ uf: String(d.uf).toUpperCase(), total: Math.round(d.total) }))
    .filter(d => d.total > 0)

  // ── state do dropdown de export ─────────────────────────────────────
  const [showExportMenu, setShowExportMenu] = useState(false)

  // ── handlers de export (com dados atuais) ────────────────────────────
  const handleExportCSV = useCallback(() => {
    setShowExportMenu(false)
    exportarDashboardCSV({
      stats, consultor, anoSel, anoBase, anoAnt,
      dadosAnoAtual, dadosComp, dadosUF, mesLimite, MESES_ABREV,
    })
  }, [stats, consultor, anoSel, anoBase, anoAnt, dadosAnoAtual, dadosComp, dadosUF, mesLimite])

  const handleExportPDF = useCallback(() => {
    setShowExportMenu(false)
    exportarDashboardPDF({
      stats, consultor, anoSel, anoBase, anoAnt,
      dadosAnoAtual, dadosComp, dadosUF, mesLimite, MESES_ABREV,
    })
  }, [stats, consultor, anoSel, anoBase, anoAnt, dadosAnoAtual, dadosComp, dadosUF, mesLimite])

  // Fecha o dropdown ao clicar fora
  useEffect(() => {
    if (!showExportMenu) return
    const fechar = () => setShowExportMenu(false)
    document.addEventListener('click', fechar, { once: true })
    return () => document.removeEventListener('click', fechar)
  }, [showExportMenu])

  // ── render ───────────────────────────────────────────────────────────────
  return (
    <div className="p-8 space-y-6">

      {/* Cabeçalho + filtros */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Dashboard</h1>
          <p className="text-gray-500 mt-1 text-sm">Visão geral do sistema</p>
        </div>

        <div className="flex items-center gap-3 flex-wrap">
          <div className="flex flex-col gap-0.5">
            <label className="text-xs text-gray-500 font-medium">Consultor</label>
            <select
              value={consultor}
              onChange={e => setConsultor(e.target.value)}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm bg-white shadow-sm focus:outline-none focus:ring-2 focus:ring-brand-500 min-w-[180px]"
            >
              {CONSULTORES.map(c => (
                <option key={c} value={c}>{c === 'TODOS' ? 'Todos os Consultores' : c}</option>
              ))}
            </select>
          </div>

          <div className="flex flex-col gap-0.5">
            <label className="text-xs text-gray-500 font-medium">Ano</label>
            <select
              value={anoSel}
              onChange={e => setAnoSel(Number(e.target.value))}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm bg-white shadow-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
            >
              {anosDisp.map(a => (
                <option key={a} value={a}>{a}</option>
              ))}
            </select>
          </div>

          {/* Botão de exportação */}
          <div className="relative">
            <label className="text-xs text-gray-500 font-medium invisible">Exportar</label>
            <button
              onClick={e => { e.stopPropagation(); setShowExportMenu(v => !v) }}
              disabled={loadingCharts}
              className="flex items-center gap-1.5 px-4 py-2 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition disabled:opacity-50 whitespace-nowrap"
            >
              <Download size={14} /> Exportar
            </button>
            {showExportMenu && (
              <div className="absolute right-0 top-full mt-1 bg-white border border-gray-200 rounded-xl shadow-lg z-50 w-44 overflow-hidden">
                <button onClick={handleExportCSV}
                  className="flex items-center gap-2 w-full px-4 py-2.5 text-sm text-gray-700 hover:bg-gray-50 transition border-b border-gray-100">
                  <Download size={15} className="text-emerald-600" /> Exportar Excel (CSV)
                </button>
                <button onClick={handleExportPDF}
                  className="flex items-center gap-2 w-full px-4 py-2.5 text-sm text-gray-700 hover:bg-gray-50 transition">
                  <Printer size={15} className="text-red-500" /> Exportar PDF
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Cards de totais */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
        <StatCard icon={FileText}     label="Contratos"          value={stats.contratos?.toLocaleString('pt-BR')} color="bg-brand-600"   loading={loadingStats} />
        <StatCard icon={ShoppingCart} label="Registros de Venda" value={stats.vendas?.toLocaleString('pt-BR')}    color="bg-emerald-500" loading={loadingStats} />
      </div>

      {/* Gráfico 1: Vendas por mês — ano selecionado */}
      <div className="bg-white rounded-xl shadow-sm p-5">
        <h2 className="font-semibold text-gray-700 mb-1">
          Vendas por Mês — {anoBase}
          {consultor !== 'TODOS' && <span className="ml-2 text-brand-600 text-sm font-normal">({consultor})</span>}
        </h2>
        <p className="text-xs text-gray-400 mb-4">
          {anoBase === anoHoje ? `Jan a ${MESES_ABREV[mesHoje - 1]}/${String(anoHoje).slice(2)} (ano corrente)` : `Jan a Dez`}
        </p>

        {loadingCharts ? (
          <div className="h-52 flex items-center justify-center text-gray-300 text-sm">Carregando…</div>
        ) : dadosAnoAtual.every(d => d.valor === 0) ? (
          <EmptyChart msg="Sem vendas neste período" />
        ) : (
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={dadosAnoAtual} margin={{ top: 4, right: 8, left: 8, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f0f0f0" />
              <XAxis dataKey="mes" tick={tickStyle} />
              <YAxis tick={tickStyle} tickFormatter={v => `R$${(v/1000).toFixed(0)}k`} />
              <Tooltip
                formatter={v => [fmtBRL(v), 'Valor']}
                labelStyle={tooltipStyle}
              />
              <Bar dataKey="valor" name="Valor" fill="#0284c7" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>

      {/* Gráficos 2 e 3 lado a lado */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">

        {/* Gráfico 2: Comparativo */}
        <div className="lg:col-span-2 bg-white rounded-xl shadow-sm p-5">
          <h2 className="font-semibold text-gray-700 mb-1">
            Comparativo {anoBase} × {anoAnt}
          </h2>
          <p className="text-xs text-gray-400 mb-4">
            Mesmo período (Jan a {MESES_ABREV[mesLimite - 1]})
          </p>

          {loadingCharts ? (
            <div className="h-52 flex items-center justify-center text-gray-300 text-sm">Carregando…</div>
          ) : dadosComp.every(d => d[anoBase] === 0 && d[anoAnt] === 0) ? (
            <EmptyChart msg="Sem dados para comparação" />
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={dadosComp} margin={{ top: 4, right: 8, left: 8, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f0f0f0" />
                <XAxis dataKey="mes" tick={tickStyle} />
                <YAxis tick={tickStyle} tickFormatter={v => `R$${(v/1000).toFixed(0)}k`} />
                <Tooltip
                  formatter={v => [fmtBRL(v)]}
                  labelStyle={tooltipStyle}
                />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey={String(anoBase)} fill="#0284c7" radius={[3, 3, 0, 0]} />
                <Bar dataKey={String(anoAnt)}  fill="#94a3b8" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>

        {/* Gráfico 3: Volume por UF */}
        <div className="bg-white rounded-xl shadow-sm p-5">
          <h2 className="font-semibold text-gray-700 mb-1">Vendas por UF</h2>
          <p className="text-xs text-gray-400 mb-4">{anoBase} — top UFs</p>

          {loadingCharts ? (
            <div className="h-52 flex items-center justify-center text-gray-300 text-sm">Carregando…</div>
          ) : dadosUF.length === 0 ? (
            <EmptyChart msg="Sem dados de UF" />
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart
                layout="vertical"
                data={dadosUF}
                margin={{ top: 4, right: 16, left: 24, bottom: 4 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#f0f0f0" horizontal={false} />
                <XAxis type="number" tick={tickStyle} tickFormatter={v => `${(v/1000).toFixed(0)}k`} />
                <YAxis type="category" dataKey="uf" tick={tickStyle} width={28} />
                <Tooltip
                  formatter={v => [fmtBRL(v), 'Valor']}
                  labelStyle={tooltipStyle}
                />
                <Bar dataKey="total" name="Valor" fill="#0ea5e9" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>

      </div>

      {/* Acesso rápido */}
      <div className="bg-white rounded-xl shadow-sm p-6">
        <h2 className="font-semibold text-gray-700 mb-4">Acesso Rápido</h2>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {[
            { label: '📋 Contratos',  to: '/contratos' },
            { label: '📊 CMM',        to: '/cmm'       },
            { label: '📈 Vendas',     to: '/vendas'    },
            { label: '📄 Reservas',   to: '/relatorio' },
            { label: '🗄️ Reservas',  to: '/reservas'  },
          ].map(({ label, to }) => (
            <Link key={to} to={to}
              className="block text-center py-3 px-4 border border-gray-200 rounded-lg hover:bg-brand-50 hover:border-brand-300 text-sm font-medium transition">
              {label}
            </Link>
          ))}
        </div>
      </div>

    </div>
  )
}
