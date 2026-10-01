import { toDate, linhaCSV } from '../utils/format'
import { useState, useMemo, useRef, useEffect } from 'react'
import api from '../api/client'
import { RefreshCw, AlertTriangle, Info, ChevronUp, ChevronDown, ChevronRight, Check, X, Layers, List, Download } from 'lucide-react'
import { useConsultor } from '../hooks/useConsultor'
import { usePersistedState } from '../hooks/usePersistedState'
import { MAPA_CONSULTORES } from '../utils/consultores'

function parseNum(v) {
  if (v === '' || v == null) return null
  if (typeof v === 'number') return isNaN(v) ? null : v
  const s = String(v).trim()
  if (s.includes(',')) {
    const n = parseFloat(s.replace(/\./g, '').replace(',', '.'))
    return isNaN(n) ? null : n
  } else {
    const n = parseFloat(s.replace(/[^\d.]/g, ''))
    return isNaN(n) ? null : n
  }
}

function fmtNum(v, dec = 2) {
  if (v == null || v === '') return ''
  const n = parseNum(v)
  if (n == null) return ''
  return n.toLocaleString('pt-BR', { minimumFractionDigits: dec, maximumFractionDigits: dec })
}

function fmtInt(v) {
  const n = parseNum(v)
  if (n == null || n === 0) return ''
  return Math.round(n).toLocaleString('pt-BR')
}

function drugKey(s, maxTokens = 3) {
  if (!s) return ''
  const t = s.toUpperCase().replace(/[^\w\s]/g, ' ').replace(/\s+/g, ' ').trim()
  const tokens = t.split(' ')
  const UNITS = /^(MG|ML|MCG|G|UI|IU|MEQ|MMOL)$/
  const UNIT_SUFFIX = /(MG|ML|MCG|G|UI|IU)$/i
  const merged = []
  let i = 0
  while (i < tokens.length && merged.length < maxTokens) {
    const tok = tokens[i]
    if (/^\d+$/.test(tok)) {
      const nxt = tokens[i + 1] || ''
      if (UNITS.test(nxt))                                { merged.push(tok + nxt); i += 2 }
      else if (/^\d/.test(nxt) && UNIT_SUFFIX.test(nxt)) { merged.push(tok + nxt); i += 2 }
      else break
    } else if (/^\d/.test(tok)) {
      if (UNIT_SUFFIX.test(tok)) { merged.push(tok); i++ }
      else break
    } else { merged.push(tok); i++ }
  }
  return merged.join(' ')
}

const MAX_DIAS_ESTOQUE = 3650

function calcRow(row) {
  const consMes   = parseNum(row.CMM_OVERRIDE) ?? parseNum(row['_CONS_MES_MAT']) ?? 0
  const estSecRaw = parseNum(row.ESTOQUE_SECRETARIA)   // valor bruto informado pela secretaria
  const ultQtd    = parseNum(row._ULT_COMPRA_QTD)
  const now       = Date.now()

  // toDate ancora à meia-noite local; `new Date('YYYY-MM-DD')` é parseado como
  // UTC e desloca o decay em 3h. Pouco, mas não há razão para carregar o erro.
  const secData = row.ESTOQUE_SECRETARIA_DATA ? toDate(row.ESTOQUE_SECRETARIA_DATA) : null
  const ultData = row._ULT_COMPRA_DATA        ? toDate(row._ULT_COMPRA_DATA)        : null
  const secMs   = secData && !isNaN(secData)  ? secData.getTime() : null
  const ultMs   = ultData && !isNaN(ultData)  ? ultData.getTime() : null

  // ── EST. SEC. ────────────────────────────────────────────────────────────────
  // Exibe o valor exato que a secretaria informou (sem decay).
  // Para o cálculo de estBase, aplica decay se a data de lançamento for conhecida.
  const estSecParaCalc = estSecRaw == null ? null
    : secMs != null && consMes > 0
      ? Math.max(0, estSecRaw - (consMes / 30.44) * Math.max(0, (now - secMs) / 86400000))
      : estSecRaw  // sem data → valor atual conforme secretaria

  // ── EST. CAL. ────────────────────────────────────────────────────────────────
  // Automático: qtd da última compra decaída pelo CMM desde a data da entrega.
  let estCal = null
  if (ultQtd != null && ultMs != null) {
    if (consMes > 0) {
      const dias = Math.max(0, (now - ultMs) / 86400000)
      estCal = Math.max(0, ultQtd - (consMes / 30.44) * dias)
    } else {
      estCal = ultQtd
    }
  }

  // ── Base para DIAS EST. e PREV. COMPRA ───────────────────────────────────────
  // Prioridade: EST. SEC. (secretaria é fonte primária) › EST. CAL. (automático)
  const estBase = estSecParaCalc != null ? estSecParaCalc : estCal

  let diasEstoque = null
  if (consMes > 0 && estBase != null && estBase >= 0) {
    diasEstoque = Math.min((estBase / consMes) * 30.44, MAX_DIAS_ESTOQUE)
  }

  // Consolidado (isPorProduto): mostra data real de esgotamento — igual ao desktop
  // Por Contrato: avisa COMPRAR quando faltam ≤45 dias (lead time de compra)
  const isPorProduto = !!row._IS_POR_PRODUTO
  let prevCompra = 'N/A'
  if (consMes > 0 && estBase != null && diasEstoque != null) {
    if (diasEstoque <= 0) {
      prevCompra = 'COMPRAR'
    } else if (diasEstoque >= MAX_DIAS_ESTOQUE) {
      prevCompra = '> 10 anos'
    } else if (!isPorProduto && diasEstoque <= 45) {
      prevCompra = 'COMPRAR'
    } else {
      const offset = isPorProduto ? 0 : 45
      const dataCompra = new Date(now + (diasEstoque - offset) * 86400000)
      if (!isNaN(dataCompra)) {
        // Só mês/ano, a pedido do usuário — a data exata do dia não é
        // relevante pra uma previsão, só o mês em que a compra deve ocorrer.
        const mm = String(dataCompra.getMonth() + 1).padStart(2, '0')
        const yyyy = dataCompra.getFullYear()
        prevCompra = mm + '/' + yyyy
      }
    }
  }

  // ── PREV. COMPRA QTD. ──────────────────────────────────────────────────────
  // Quantidade prevista da próxima compra: padrão de 6 meses de consumo médio
  // (CMM x 6), baseado no histórico de compras/vendas que já alimenta o CMM.
  const MESES_PREVISAO = 6
  const prevCompraQtd = consMes > 0 ? consMes * MESES_PREVISAO : null

  return {
    _CONS_MES_CALC: consMes,
    _EST_SEC_VIVO:  estSecRaw,    // bruto (o que a secretaria disse) — exibido em EST. SEC.
    _EST_CAL:       estCal,       // automático da compra            — exibido em EST. CAL.
    _EST_BASE:      estBase,
    _DIAS_ESTOQUE:  diasEstoque,
    _PREV_COMPRA:   prevCompra,
    _PREV_COMPRA_QTD: prevCompraQtd,
  }
}


const PRIORIDADE_OPTS   = ['', 'P0', 'P1', 'P2', 'P3']
const OPORTUNIDADE_OPTS = ['', 'ALTA', 'MEDIA', 'BAIXA', 'ESTIMATIVA', 'N/A']

function CelulaEditavel({ valor, opcoes, onSalvar, salvando, tipo }) {
  const [editando, setEditando] = useState(false)
  const [draft, setDraft]       = useState('')
  const ref = useRef(null)

  function abrir() {
    let v = String(valor ?? '')
    if (tipo === 'number' && v) {
      const n = parseNum(v)
      if (n != null) v = String(n % 1 === 0 ? Math.round(n) : n)
    }
    setDraft(v)
    setEditando(true)
  }

  function cancelar() { setEditando(false) }

  function salvar() {
    setEditando(false)
    const novo  = (draft ?? '').trim()
    const atual = String(valor ?? '').trim()
    if (novo !== atual) onSalvar(novo)
  }

  useEffect(() => {
    if (editando && ref.current) {
      ref.current.focus()
      if (ref.current.select) ref.current.select()
    }
  }, [editando])

  if (salvando) return <span className="text-gray-300 text-xs animate-pulse">...</span>

  if (editando) {
    return (
      <span className="flex items-center gap-1">
        {opcoes ? (
          <select ref={ref} value={draft} onChange={e => setDraft(e.target.value)} onBlur={salvar}
            className="border border-blue-400 rounded px-1 py-0.5 text-xs bg-white focus:outline-none focus:ring-1 focus:ring-blue-500">
            {opcoes.map(o => <option key={o} value={o}>{o || '--'}</option>)}
          </select>
        ) : (
          <input ref={ref} value={draft} onChange={e => setDraft(e.target.value)}
            onBlur={salvar}
            onKeyDown={e => { if (e.key === 'Enter') salvar(); if (e.key === 'Escape') cancelar() }}
            className="border border-blue-400 rounded px-1 py-0.5 text-xs w-20 focus:outline-none focus:ring-1 focus:ring-blue-500"
          />
        )}
        <button onClick={salvar}   className="text-emerald-600 hover:text-emerald-700"><Check size={11} /></button>
        <button onClick={cancelar} className="text-gray-400 hover:text-gray-600"><X size={11} /></button>
      </span>
    )
  }

  return (
    <span onClick={abrir} title="Clique para editar"
      className={'cursor-pointer px-1 py-0.5 rounded text-xs transition hover:bg-blue-50 hover:text-blue-700 ' + (valor ? 'text-gray-700 font-medium' : 'text-gray-300 italic')}>
      {valor || '--'}
    </span>
  )
}

const COLUNAS = [
  { key: 'LABORATORIO',       label: 'LABORATORIO',   w: 130 },
  { key: 'CONTRATO',          label: 'CONTRATO',      w: 110 },
  { key: 'ORGAO',             label: 'ORGAO',         w: 200 },
  { key: 'UF_CLIENTE',        label: 'UF',            w: 50  },
  { key: 'DESCRICAO',         label: 'DESCRICAO',     w: 240 },
  { key: '_ULT_COMPRA_QTD',   label: 'ULT. COMPRA',  w: 90  },
  { key: '_ULT_COMPRA_DATA',  label: 'DATA ULT.',     w: 85  },
  { key: '_TOTAL_HISTORICO',  label: 'TOTAL',         w: 80,
    title: 'Total acumulado de todas as compras no historico (FUNDO + equivalentes unificados)' },
  { key: '_CONS_MES_CALC',    label: 'CONS./MES',     w: 90, editavel: true, campo: 'cmm_override',       tipo: 'number' },
  { key: '_PREV_COMPRA',      label: 'PREV. COMPRA',  w: 100 },
  { key: '_PREV_COMPRA_QTD',  label: 'QTD. PREVISTA', w: 95,
    title: 'Quantidade prevista da próxima compra: padrão de 6 meses de consumo médio (CMM x 6)' },
  { key: 'QTD_PACIENTES',     label: 'Np PAC.',       w: 65, editavel: true, campo: 'qtd_pacientes',      tipo: 'number' },
  { key: '_EST_SEC_VIVO',     label: 'EST. SEC.',     w: 85, editavel: true, campo: 'estoque_secretaria', tipo: 'number',
    title: 'Estoque informado pela secretaria (editavel). Data de referencia define o decay no calculo.' },
  { key: '_EST_CAL',          label: 'EST. CAL.',     w: 80,
    title: 'Estoque calculado automaticamente: qtd da ultima compra - (CMM x dias desde entrega)' },
  { key: '_DIAS_ESTOQUE',     label: 'DIAS EST.',     w: 75  },
  { key: 'PRIORIDADE',        label: 'PRIORIDADE',    w: 90, editavel: true, campo: 'prioridade',  opcoes: PRIORIDADE_OPTS },
  { key: 'OPORTUNIDADE',      label: 'OPORTUNIDADE',  w: 110, editavel: true, campo: 'oportunidade', opcoes: OPORTUNIDADE_OPTS },
]

// ── Exportação CSV ────────────────────────────────────────────────────────────
// Mesma formatação exibida na tela (fmtCell), reaplicada aqui para o export.
function formatarValorExport(col, row) {
  const v = row[col.key]
  if (['_ULT_COMPRA_QTD', '_TOTAL_HISTORICO', '_EST_SEC_VIVO', '_EST_CAL', '_DIAS_ESTOQUE',
       '_PREV_COMPRA_QTD', 'QTD_PACIENTES'].includes(col.key)) {
    return v != null ? fmtInt(v) : ''
  }
  if (col.key === '_ULT_COMPRA_DATA') {
    if (!v) return ''
    const parts = String(v).split('-')
    return parts.length === 3 ? parts[2] + '/' + parts[1] + '/' + parts[0] : v
  }
  if (col.key === '_CONS_MES_CALC') {
    const isOverride = row.CMM_OVERRIDE && parseNum(row.CMM_OVERRIDE) > 0
    const disp = (!v && !row.CMM_OVERRIDE) ? '' : fmtNum(v, 2)
    return isOverride ? disp + ' *' : disp
  }
  if (col.key === '_PREV_COMPRA') return v || 'N/A'
  return v != null && v !== '' ? String(v) : ''
}

function exportarCmmCSV(rows, modoConsolidado) {
  if (!rows || !rows.length) return
  const cabecalho = linhaCSV(COLUNAS.map(c => c.label))
  const linhas = rows.map(row => linhaCSV(COLUNAS.map(c => formatarValorExport(c, row))))
  const csv = '﻿' + [cabecalho, ...linhas].join('\r\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  const modo = modoConsolidado ? 'Consolidado' : 'Por_Contrato'
  a.download = `CMM_${modo}_${new Date().toISOString().slice(0, 10)}.csv`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

function Filtros({ filtros, onChange, onBuscar, loading }) {
  function set(k, v) { onChange({ ...filtros, [k]: v }) }
  function handleKey(e) { if (e.key === 'Enter') onBuscar() }
  return (
    <div className="bg-white border border-gray-200 rounded-xl p-4 shadow-sm">
      <p className="text-xs font-bold text-gray-400 uppercase tracking-wide mb-3">Filtros</p>
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <input value={filtros.lab}  onChange={e => set('lab',  e.target.value)} onKeyDown={handleKey} placeholder="Laboratorio"
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:ring-2 focus:ring-blue-500 outline-none" />
        <input value={filtros.uf}   onChange={e => set('uf',   e.target.value)} onKeyDown={handleKey} placeholder="UF / Consultor"
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:ring-2 focus:ring-blue-500 outline-none" />
        <input value={filtros.prod} onChange={e => set('prod', e.target.value)} onKeyDown={handleKey} placeholder="Produto"
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:ring-2 focus:ring-blue-500 outline-none" />
        <input value={filtros.cli}  onChange={e => set('cli',  e.target.value)} onKeyDown={handleKey} placeholder="Cliente / Orgao"
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:ring-2 focus:ring-blue-500 outline-none" />
        <input value={filtros.doc}  onChange={e => set('doc',  e.target.value)} onKeyDown={handleKey} placeholder="Contrato"
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:ring-2 focus:ring-blue-500 outline-none" />
        <select value={filtros.pri} onChange={e => set('pri', e.target.value)}
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:ring-2 focus:ring-blue-500 outline-none">
          <option value="">Prioridade (todas)</option>
          {['P0','P1','P2','P3'].map(p => <option key={p} value={p}>{p}</option>)}
          <option value="SEM">Sem prioridade</option>
        </select>
      </div>
      <div className="flex items-center justify-between mt-3">
        <div className="flex gap-5">
          <label className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer">
            <input type="checkbox" checked={filtros.saldo} onChange={e => set('saldo', e.target.checked)}
              className="rounded border-gray-300 text-blue-600 focus:ring-blue-500" />
            Saldo maior que 0
          </label>
          <label className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer">
            <input type="checkbox" checked={filtros.vigente} onChange={e => set('vigente', e.target.checked)}
              className="rounded border-gray-300 text-blue-600 focus:ring-blue-500" />
            Apenas vigentes
          </label>
        </div>
        <button onClick={() => onBuscar()} disabled={loading}
          className="flex items-center gap-2 px-4 py-1.5 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
          {loading ? <RefreshCw size={13} className="animate-spin" /> : null}
          Buscar
        </button>
      </div>
    </div>
  )
}

const PAGE_SIZE = 50

function TabelaCmm({ rows, modoConsolidado, salvando, onSalvar }) {
  const [sort, setSort]         = useState({ col: null, dir: 'asc' })
  const [page, setPage]         = useState(1)
  const [expanded, setExpanded] = useState(new Set())
  const prevModo = useRef(modoConsolidado)
  if (prevModo.current !== modoConsolidado) {
    prevModo.current = modoConsolidado
    setExpanded(new Set())
    setPage(1)
  }

  function toggleSort(col) {
    setSort(s => s.col === col ? { col, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { col, dir: 'asc' })
    setPage(1)
  }

  function toggleExpand(gk) {
    setExpanded(s => { const n = new Set(s); n.has(gk) ? n.delete(gk) : n.add(gk); return n })
  }

  const sorted = useMemo(() => {
    if (!sort.col) return rows
    return [...rows].sort((a, b) => {
      const va = a[sort.col] ?? '', vb = b[sort.col] ?? ''
      const na = parseNum(va), nb = parseNum(vb)
      let cmp
      if (na != null && nb != null) cmp = na - nb
      else cmp = String(va).localeCompare(String(vb), 'pt-BR')
      return sort.dir === 'asc' ? cmp : -cmp
    })
  }, [rows, sort])

  const totalPages = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE))
  const curPage    = Math.min(page, totalPages)
  const paged      = sorted.slice((curPage - 1) * PAGE_SIZE, curPage * PAGE_SIZE)

  function fmtCell(col, row) {
    const v = row[col.key]
    if (col.key === '_ULT_COMPRA_QTD')   return v != null ? fmtInt(v) : ''
    if (col.key === '_TOTAL_HISTORICO')  return v != null ? fmtInt(v) : ''
    if (col.key === '_ULT_COMPRA_DATA') {
      if (!v) return ''
      const parts = String(v).split('-')
      return parts.length === 3 ? parts[2] + '/' + parts[1] + '/' + parts[0] : v
    }
    if (col.key === '_CONS_MES_CALC') {
      const isOverride = row.CMM_OVERRIDE && parseNum(row.CMM_OVERRIDE) > 0
      const disp = (!v && !row.CMM_OVERRIDE) ? '--' : fmtNum(v, 2)
      return isOverride ? disp + ' *' : disp
    }
    if (col.key === 'QTD_PACIENTES')     return fmtInt(v)
    if (col.key === '_EST_SEC_VIVO') return v != null ? fmtInt(v) : ''
    if (col.key === '_EST_CAL')      return v != null ? fmtInt(v) : ''
    if (col.key === '_DIAS_ESTOQUE')     return v != null ? fmtInt(v) : ''
    if (col.key === '_PREV_COMPRA')      return v || 'N/A'
    if (col.key === '_PREV_COMPRA_QTD')  return v != null ? fmtInt(v) : ''
    return v != null && v !== '' ? String(v) : ''
  }

  const editKey = row => row.CONTRATO + '|' + row.DESCRICAO

  const displayRows = useMemo(() => {
    const result = []
    for (const row of paged) {
      result.push(row)
      const gk = row._groupKey || editKey(row)
      const isExp = expanded.has(gk)
      if (isExp && row._groupRows?.length) {
        for (const child of row._groupRows) {
          result.push(Object.assign({}, child, { _isChild: true, _parentKey: gk }))
        }
      }
    }
    return result
  }, [paged, expanded])

  function renderRow(row, i) {
    const isConsolidated = !!row._isConsolidated || !!row._IS_POR_PRODUTO
    const isChild        = !!row._isChild || !!row._IS_CT_ROW
    const gk             = row._groupKey || editKey(row)
    const isExpanded     = isConsolidated && expanded.has(gk)
    const key            = gk
    const rowSalvando    = (!isConsolidated && salvando[key]) || {}

    const priBg = row.PRIORIDADE === 'P0' ? 'bg-red-50' :
                  row.PRIORIDADE === 'P1' ? 'bg-orange-50' :
                  row.PRIORIDADE === 'P2' ? 'bg-yellow-50' : ''

    const trClass = isChild
      ? 'border-l-2 border-blue-300 bg-blue-50/60 hover:bg-blue-100/60'
      : isConsolidated
        ? priBg + ' hover:bg-indigo-50 font-medium cursor-pointer'
        : priBg + ' hover:bg-blue-50 transition-colors'

    return (
      <tr key={i + '-' + key} className={'transition-colors ' + trClass}
        onClick={isConsolidated ? () => toggleExpand(gk) : undefined}>
        {COLUNAS.map(col => {
          const displayVal = fmtCell(col, row)

          let cellTitle = col.title || displayVal
          if (col.key === '_CONS_MES_CALC') {
            const meses = row._CMM_MESES, total = row._CMM_TOTAL, dtMax = row._CMM_DATA_MAX
            const metodo = row._CMM_METODO || (row.CMM_OVERRIDE ? 'MANUAL' : 'MAT/12')
            if (row.CMM_OVERRIDE && parseNum(row.CMM_OVERRIDE) > 0) {
              cellTitle = 'Valor manual (override) — calculado automaticamente seria ' + fmtNum(row._CONS_MES_MAT, 2) + ' | ' + metodo
            } else if (meses) {
              const dtFmt = dtMax ? dtMax.split('-').reverse().join('/') : '--'
              cellTitle = fmtNum(total,1) + ' un. em ' + meses + ' mes(es) | ultima: ' + dtFmt + ' | ' + metodo
              if (isConsolidated) cellTitle = '[Consolidado] ' + cellTitle
            } else if (!displayVal || displayVal === '--') {
              cellTitle = 'Sem historico de vendas'
            }
          }

          if (col.key === 'CONTRATO') {
            return (
              <td key={col.key}
                style={{ minWidth: col.w, maxWidth: col.w * 1.5 }}
                className="px-2 py-1.5 border-r border-gray-100 whitespace-nowrap overflow-hidden">
                {isConsolidated ? (
                  <span className="flex items-center gap-1 text-indigo-700 font-semibold select-none">
                    {isExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                    <span title={row._groupRows ? 'Contratos: ' + row._groupRows.map(r => r.CONTRATO).join(', ') : ''}>
                      {displayVal}
                    </span>
                  </span>
                ) : isChild ? (
                  <span className="pl-4 text-gray-500 text-xs">{displayVal}</span>
                ) : (
                  <span className="text-gray-700">{displayVal}</span>
                )}
              </td>
            )
          }

          return (
            <td key={col.key}
              style={{ minWidth: col.w, maxWidth: col.w * 1.5 }}
              className="px-2 py-1.5 border-r border-gray-100 whitespace-nowrap overflow-hidden text-ellipsis max-w-xs">
              {col.editavel && !isConsolidated && !row._IS_POR_PRODUTO ? (
                <CelulaEditavel
                  valor={displayVal}
                  opcoes={col.opcoes || null}
                  salvando={!!rowSalvando[col.campo]}
                  tipo={col.tipo || 'text'}
                  onSalvar={v => onSalvar(row, col.campo, v)}
                />
              ) : (
                <span title={cellTitle || displayVal}
                  className={
                    col.key === '_PREV_COMPRA' && displayVal === 'COMPRAR'
                      ? 'text-red-600 font-bold'
                      : col.key === 'PRIORIDADE' && displayVal === 'P0'
                      ? 'text-red-700 font-bold'
                      : col.key === 'PRIORIDADE' && displayVal === 'P1'
                      ? 'text-orange-600 font-semibold'
                      : isChild ? 'text-gray-500' : 'text-gray-700'
                  }>
                  {displayVal}
                </span>
              )}
            </td>
          )
        })}
      </tr>
    )
  }

  return (
    <div>
      <div className="flex items-center justify-between px-4 py-2 border-b bg-amber-50">
        <span className="text-amber-700 text-xs">
          Colunas em azul sao editaveis
          <span className="ml-2">· * = CMM manual (override)</span>
          {modoConsolidado && <span className="ml-3 text-indigo-600 font-medium"> · Visao por produto — base: vendas + contratos unificados</span>}
        </span>
        <span className="text-sm text-gray-500 font-medium">
          {rows.length.toLocaleString('pt-BR')} {modoConsolidado ? 'produtos' : 'registros'}
        </span>
      </div>
      <div className="overflow-x-auto text-xs">
        <table className="min-w-full border-collapse">
          <thead className="bg-gray-50 border-b border-gray-200 sticky top-0 z-10">
            <tr>
              {COLUNAS.map(col => (
                <th key={col.key}
                  onClick={() => toggleSort(col.key)}
                  style={{ minWidth: col.w }}
                  className={'px-2 py-2 text-left font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100 border-r border-gray-200 ' + (col.editavel ? 'text-blue-600' : 'text-gray-600')}>
                  <span className="flex items-center gap-0.5">
                    {col.label}
                    {sort.col === col.key ? (sort.dir === 'asc' ? <ChevronUp size={11} /> : <ChevronDown size={11} />) : null}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {displayRows.length === 0
              ? <tr><td colSpan={COLUNAS.length} className="text-center py-10 text-gray-400">Nenhum resultado</td></tr>
              : displayRows.map((row, i) => renderRow(row, i))
            }
          </tbody>
        </table>
      </div>
      {totalPages > 1 && (
        <div className="flex items-center justify-between px-4 py-3 border-t text-sm text-gray-600">
          <span>Pagina {curPage} de {totalPages}</span>
          <div className="flex gap-1">
            {[['primeiro',1],['anterior',curPage-1],['proximo',curPage+1],['ultimo',totalPages]].map(([lbl, p]) => (
              <button key={lbl} onClick={() => setPage(Math.max(1, Math.min(totalPages, p)))}
                disabled={p < 1 || p > totalPages || p === curPage}
                className="px-2 py-1 rounded hover:bg-gray-100 disabled:opacity-30 text-xs">{lbl}</button>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function TabCmm() {
  const { consultor: consultorSalvo } = useConsultor()
  const [dados, setDados]                = useState(null)
  const [loading, setLoading]            = useState(false)
  const [error, setError]                = useState('')
  const [salvando, setSalvando]          = useState({})
  // Persistidos: os filtros continuam preenchidos ao trocar de aba/logar de
  // novo (igual à Auditoria). A tabela em si não recarrega sozinha aqui de
  // propósito — é um cálculo pesado, o usuário clica em "Carregar CMM".
  const [modoConsolidado, setModoConsol] = usePersistedState('cmm_modo_consolidado', false)
  // Pré-popula o filtro UF com o consultor global, se houver
  const [filtros, setFiltros]            = usePersistedState('cmm_filtros', {
    lab: '', uf: consultorSalvo || '', prod: '', cli: '', doc: '', pri: '', saldo: false, vigente: false,
  })

  // Quando o consultor global mudar, atualiza o filtro UF (se estiver vazio ou tiver o nome do consultor anterior)
  useEffect(() => {
    if (consultorSalvo) {
      setFiltros(f => ({ ...f, uf: consultorSalvo }))
    }
  }, [consultorSalvo])

  // Ao trocar de modo, limpa dados para forcar recarga com o endpoint correto
  function handleModoChange(novoModo) {
    setModoConsol(novoModo)
    setDados(null)
    setError('')
  }

  function carregar(modo, invalidarCache = false) {
    const consolidado = modo !== undefined ? modo : modoConsolidado
    setLoading(true); setError('')
    const params = new URLSearchParams()
    if (filtros.lab)     params.set('lab',  filtros.lab.trim().toUpperCase())
    if (filtros.prod)    params.set('prod', filtros.prod.trim().toUpperCase())
    if (filtros.cli)     params.set('cli',  filtros.cli.trim().toUpperCase())
    if (filtros.pri)     params.set('prioridade', filtros.pri.trim().toUpperCase())
    if (filtros.uf) {
      const ufUp = filtros.uf.trim().toUpperCase()
      if (MAPA_CONSULTORES[ufUp]) params.set('consultor', ufUp)
      else params.set('uf', filtros.uf.trim())
    }
    if (filtros.vigente) params.set('vigente', 'true')
    // Filtros so do modo contratos
    if (!consolidado) {
      if (filtros.saldo)   params.set('saldo_positivo', 'true')
      if (filtros.doc)     params.set('doc',  filtros.doc.trim().toUpperCase())
    }
    // Carrega até 50000 registros (paginação no backend, ordenação/mostragem no frontend)
    if (!consolidado) { params.set('limit', '50000') }
    const endpoint = consolidado ? '/cmm/por_produto' : '/cmm/'
    const qs = params.toString()

    const doFetch = () =>
      api.get(endpoint + (qs ? '?' + qs : ''))
        .then(r => {
          const data = r.data
          // Surface backend errors (silently caught exceptions return {erro:..., dados:[]})
          if (data?.erro) {
            setError('Erro no servidor: ' + data.erro)
            setDados(null)
          } else {
            setDados(data)
          }
        })
        .catch(e => setError(e.response?.data?.detail || String(e)))
        .finally(() => setLoading(false))

    if (consolidado && invalidarCache) {
      // Invalida o cache de vendas antes de recarregar no modo Consolidado
      api.post('/cmm/recarregar_cache')
        .catch(() => {}) // ignora erro no cache invalidation
        .finally(() => doFetch())
    } else {
      doFetch()
    }
  }

  // Quando modo muda e nao ha dados, carrega automaticamente
  useEffect(() => {
    if (dados === null && !loading) {
      // nao auto-carrega na abertura — usuario clica em Carregar CMM
      // mas apos primeira carga, ao trocar modo, recarrega automaticamente
    }
  }, [modoConsolidado]) // eslint-disable-line

  const rowsParaTabela = useMemo(() => {
    if (!dados?.dados) return []
    return dados.dados.map(row => Object.assign({}, row, calcRow(row)))
  }, [dados])

  // Alias para retrocompatibilidade com a tabela
  const rowsEnriquecidas = rowsParaTabela
  const rowsConsolidadas = rowsParaTabela

  async function salvarCampo(row, campo, valor) {
    const contrato  = row.CONTRATO  ?? ''
    const descricao = row.DESCRICAO ?? ''
    const key = contrato + '|' + descricao

    // Para estoque_secretaria, pergunta a data da verificação
    let dataRef = undefined
    if (campo === 'estoque_secretaria' && valor && valor !== '') {
      dataRef = prompt('Data da verificação do estoque (dd/mm/aaaa):', new Date().toLocaleDateString('pt-BR'))
      if (dataRef === null) return // cancelou
      const parts = dataRef.split('/')
      if (parts.length === 3 && parts[2].length === 4) {
        dataRef = parts[2] + '-' + parts[1] + '-' + parts[0]
      } else {
        alert('Data inválida. Use dd/mm/aaaa.')
        return
      }
    }

    setSalvando(s => Object.assign({}, s, { [key]: Object.assign({}, s[key] || {}, { [campo]: true }) }))
    try {
      await api.post('/cmm/info_contrato', { contrato, descricao, campo, valor, data_referencia: dataRef })
      setDados(d => {
        if (!d) return d
        return Object.assign({}, d, {
          dados: d.dados.map(r =>
            r.CONTRATO === contrato && r.DESCRICAO === descricao
              ? Object.assign({}, r, { [campo.toUpperCase()]: valor })
              : r
          ),
        })
      })
    } catch (e) {
      alert('Erro ao salvar: ' + (e.response?.data?.detail || String(e)))
    } finally {
      setSalvando(s => {
        const n = Object.assign({}, s)
        if (n[key]) { delete n[key][campo]; if (!Object.keys(n[key]).length) delete n[key] }
        return n
      })
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          {dados && (
            <span className="text-sm text-gray-500">
              {rowsParaTabela.length.toLocaleString('pt-BR')} {modoConsolidado ? 'produtos' : `de ${(dados.total ?? rowsParaTabela.length).toLocaleString('pt-BR')} registros`}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-lg border border-gray-200 overflow-hidden text-xs font-medium">
            <button
              onClick={() => { handleModoChange(false); setTimeout(() => carregar(false), 0) }}
              className={'flex items-center gap-1.5 px-3 py-1.5 transition ' + (!modoConsolidado ? 'bg-blue-600 text-white' : 'bg-white text-gray-600 hover:bg-gray-50')}>
              <List size={13} />
              Por Contrato
            </button>
            <button
              onClick={() => { handleModoChange(true); setTimeout(() => carregar(true), 0) }}
              className={'flex items-center gap-1.5 px-3 py-1.5 transition border-l border-gray-200 ' + (modoConsolidado ? 'bg-indigo-600 text-white' : 'bg-white text-gray-600 hover:bg-gray-50')}>
              <Layers size={13} />
              Consolidado
            </button>
          </div>
          <button onClick={() => carregar(undefined, true)} disabled={loading}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
            {loading ? 'Carregando...' : dados ? 'Recarregar' : 'Carregar CMM'}
          </button>
          <button onClick={() => exportarCmmCSV(rowsParaTabela, modoConsolidado)}
            disabled={!rowsParaTabela.length}
            title="Exportar os dados carregados (respeitando os filtros aplicados) para CSV"
            className="flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50 disabled:cursor-not-allowed">
            <Download size={15} />
            Exportar CSV
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{error}</p>
        </div>
      )}

      {!dados && !loading && !error && (
        <div className="flex items-start gap-3 bg-blue-50 border border-blue-200 rounded-xl p-4 text-sm text-blue-700">
          <Info size={18} className="flex-shrink-0 mt-0.5" />
          <div>
            <p className="font-medium">Clique em Carregar CMM para iniciar</p>
            <p className="mt-0.5 text-blue-600">Exibe contratos com estoque, consumo medio, previsao de compra e edicao inline.</p>
          </div>
        </div>
      )}

      {(dados || loading) && (
        <Filtros filtros={filtros} onChange={setFiltros} onBuscar={carregar} loading={loading} />
      )}

      {dados && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
          <TabelaCmm
            rows={rowsConsolidadas}
            modoConsolidado={modoConsolidado}
            salvando={salvando}
            onSalvar={salvarCampo}
          />
        </div>
      )}
    </div>
  )
}

function TabCrescimento() {
  const anoAtual = new Date().getFullYear()
  const [dados, setDados]     = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState('')
  // Persistidos: esta aba recarrega sozinha (useEffect abaixo), então
  // restaurar os valores já refaz a última consulta automaticamente.
  const [agrup, setAgrup]     = usePersistedState('cmm_cresc_agrup', 'UF')
  const [anoBase, setAnoBase] = usePersistedState('cmm_cresc_ano_base', anoAtual)
  const [anoCmp, setAnoCmp]   = usePersistedState('cmm_cresc_ano_cmp', anoAtual - 1)

  function carregar() {
    setLoading(true); setError('')
    const params = new URLSearchParams({
      agrupamento: agrup,
      ano_base: anoBase,
      ano_comparacao: anoCmp,
    })
    api.get('/cmm/crescimento?' + params.toString())
      .then(r => setDados(r.data))
      .catch(e => setError(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }

  useEffect(() => { carregar() }, [agrup, anoBase, anoCmp])

  const rows = dados?.dados || []

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-4 flex-wrap">
        <select value={agrup} onChange={e => setAgrup(e.target.value)}
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:ring-2 focus:ring-blue-500 outline-none">
          <option value="UF">Por UF</option>
          <option value="LABORATORIO">Por Laboratorio</option>
          <option value="PRODUTO">Por Produto</option>
        </select>
        <div className="flex items-center gap-2 text-sm">
          <label className="text-gray-600">Ano base:</label>
          <input type="number" value={anoBase} onChange={e => setAnoBase(Number(e.target.value))} min={2018} max={anoAtual}
            className="border border-gray-300 rounded-lg px-2 py-1.5 w-24 text-sm focus:ring-2 focus:ring-blue-500 outline-none" />
        </div>
        <div className="flex items-center gap-2 text-sm">
          <label className="text-gray-600">vs:</label>
          <input type="number" value={anoCmp} onChange={e => setAnoCmp(Number(e.target.value))} min={2018} max={anoAtual}
            className="border border-gray-300 rounded-lg px-2 py-1.5 w-24 text-sm focus:ring-2 focus:ring-blue-500 outline-none" />
        </div>
        <button onClick={carregar} disabled={loading}
          className="flex items-center gap-2 px-4 py-1.5 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
          <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
          Atualizar
        </button>
      </div>

      {error && <div className="bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">{error}</div>}

      {rows.length > 0 && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
          <div className="overflow-x-auto text-xs">
            <table className="min-w-full border-collapse">
              <thead className="bg-gray-50 border-b border-gray-200">
                <tr>
                  {Object.keys(rows[0]).map(k => (
                    <th key={k} className="px-3 py-2 text-left font-semibold text-gray-600 whitespace-nowrap border-r border-gray-200">{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {rows.map((r, i) => (
                  <tr key={i} className="hover:bg-blue-50 transition-colors">
               
                    {Object.values(r).map((v, j) => (
                      <td key={j} className="px-3 py-1.5 border-r border-gray-100 whitespace-nowrap text-gray-700">
                        {typeof v === 'number' ? fmtNum(v, 1) : String(v ?? '')}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {!loading && rows.length === 0 && !error && (
        <div className="text-center py-10 text-gray-400 text-sm">Nenhum dado encontrado para o periodo selecionado</div>
      )}
    </div>
  )
}

export default function CmmPage() {
  const [aba, setAba] = usePersistedState('cmm_aba', 'cmm')

  return (
    <div className="p-6 space-y-6 max-w-screen-2xl mx-auto">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">CMM / Analise de Vendas</h1>
        <p className="text-sm text-gray-500 mt-0.5">Consumo medio mensal, estoque e previsao de compra</p>
      </div>

      <div className="border-b border-gray-200">
        <nav className="flex gap-0">
          {[['cmm', 'CMM / Estoque e Pacientes'], ['crescimento', 'Crescimento de Vendas']].map(([id, label]) => (
            <button key={id} onClick={() => setAba(id)}
              className={'px-5 py-2.5 text-sm font-medium border-b-2 transition ' + (aba === id
                ? 'border-blue-600 text-blue-600'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300')}>
              {label}
            </button>
          ))}
        </nav>
      </div>

      {aba === 'cmm'         && <TabCmm />}
      {aba === 'crescimento' && <TabCrescimento />}
    </div>
  )
}
