import { useState, useMemo, useEffect } from 'react'
import { ChevronUp, ChevronDown, ChevronsUpDown, ChevronLeft, ChevronRight, Download, Printer, Eye, CircleDot } from 'lucide-react'
import { parseBRL, toDate, detectTipo, formatVal, cellAlign, linhaCSV, chaveData, chavePrazo } from '../utils/format'

const PAGE_SIZES = [25, 50, 100]

/* Cores do olho semafórico (prop `eyeStatus`). */
const EYE_CORES = {
  azul:     'text-sky-600 hover:text-sky-700 hover:bg-sky-50',
  verde:    'text-emerald-600 hover:text-emerald-700 hover:bg-emerald-50',
  vermelho: 'text-red-600 hover:text-red-700 hover:bg-red-50',
  laranja:  'text-orange-500 hover:text-orange-700 hover:bg-orange-50',  // 09/11/2026: SEM_VENCEDOR
  amarelo:  'text-amber-500 hover:text-amber-600 hover:bg-amber-50',
  cinza:    'text-gray-300 hover:text-brand-600 hover:bg-gray-100',
}

/* ─── Export CSV ─────────────────────────────────────────────────────── */
function exportarCSV(cols, data, nome = 'exportacao') {
  // escaparCSV protege o ';' — princípio ativo com 2+ moléculas vinha quebrando
  // a linha em colunas e empurrando todo o resto para a direita.
  const csv = '﻿' + [
    linhaCSV(cols),
    ...data.map(row => linhaCSV(cols.map(c => row[c] ?? ''))),
  ].join('\r\n')
  const a = Object.assign(document.createElement('a'), {
    href: URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' })),
    download: `${nome}_${new Date().toISOString().slice(0, 10)}.csv`,
  })
  a.click()
  URL.revokeObjectURL(a.href)
}

/* ─── Export PDF ─────────────────────────────────────────────────────── */
function exportarPDF(cols, data, nome = 'exportacao') {
  const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const html = `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"/><title>${esc(nome)}</title>
<style>
body{font-family:Arial,sans-serif;font-size:10px;margin:10mm}
h2{font-size:13px;margin-bottom:6px;color:#1e3a5f}
p{font-size:9px;color:#6b7280;margin-bottom:6px}
table{border-collapse:collapse;width:100%}
th{background:#1e3a5f;color:#fff;padding:4px 6px;text-align:left;white-space:nowrap;font-size:9px}
td{padding:3px 6px;border-bottom:1px solid #e5e7eb;font-size:9px}
tr:nth-child(even) td{background:#f8fafc}
@media print{@page{size:landscape;margin:8mm}}
</style></head><body>
<h2>${esc(nome)} — ${new Date().toLocaleDateString('pt-BR')}</h2>
<p>${data.length.toLocaleString('pt-BR')} registros</p>
<table>
<thead><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead>
<tbody>${data.map(row => `<tr>${cols.map(c => `<td>${esc(row[c] ?? '')}</td>`).join('')}</tr>`).join('')}</tbody>
</table></body></html>`
  const w = window.open('', '_blank', 'width=1200,height=800')
  if (!w) { alert('Permita pop-ups para gerar o PDF.'); return }
  w.document.write(html); w.document.close(); w.focus()
  setTimeout(() => w.print(), 400)
}

/* ─── Componente ─────────────────────────────────────────────────────── */
export default function DataTable({
  rows = [],
  columns = null,
  pageSize: initPageSize = 50,
  onRowClick,
  exportNome = 'dados',
  exportPdf = false,
  visibleColumns = null,
  colTipos = null,   // { COLNAME: 'brl'|'qty'|'date'|'pct'|'text' } — sobrescreve detectTipo
  getRowClass = null, // (row) => string extra de className para a <tr>
  selectable = false,    // habilita coluna de checkbox por linha
  isSelected = null,     // (row) => bool
  onToggleRow = null,    // (row) => void
  onToggleAll = null,    // (rowsFiltradas, todosMarcados) => void
  eyeActive = null,      // (row) => bool — destaca o ícone de olho (verde) quando true
  eyeTitle = 'Ver vendas do empenho',
  eyeActiveTitle = 'Há vendas registradas para este empenho — clique para ver',
  // (row) => { cor: 'verde'|'vermelho'|'amarelo'|'cinza', titulo: string }
  // Olho semafórico. Quando informado, a coluna do olho aparece mesmo sem
  // `selectable` — é o caso da aba Contratos, que não tem checkbox.
  eyeStatus = null,
  // Colunas que não aparecem na tela mas entram no CSV/PDF. Serve para dados
  // que a tela mostra de outro jeito (ex.: o status do PNCP, que na tabela é
  // a cor do olho e na planilha precisa virar texto).
  exportExtraColumns = [],
  // Chips de situação ao lado da busca — legenda e filtro ao mesmo tempo.
  // [{ key, rot, qtd, cor, ponto, dica }]. O filtro em si é do chamador:
  // aqui só se desenha e se avisa qual foi clicado.
  chips = null,
  chipAtivo = '',        // key do chip ligado ('' = todos)
  onChip = null,         // (key) => void — '' quando o usuário volta para "todos"
  chipsTitulo = '',      // rótulo curto antes dos chips (ex.: 'PNCP')
  // Botão de ação por linha, na mesma célula do checkbox/olho — e portanto já
  // com stopPropagation: o clique NÃO dispara o onRowClick da linha (que em
  // várias abas abre o portal numa aba nova).
  // { icon: Componente, title: string | (row)=>string, onClick: (row)=>void,
  //   visivel?: (row)=>bool }
  rowAction = null,
  // Ordem ao abrir a tabela: { col, dir }. Regra do Luiz (30/10/2026): onde
  // há data de PUBLICAÇÃO, abre do mais novo para o mais antigo.
  ordemInicial = null,
  // Células que viram link para uma aba nova (10/11/2026 — a molécula da
  // Prospecção/Oportunidades abre a ficha da aba Moléculas):
  // { COLUNA: { href: (row) => url | null, title?: string } }.
  // O clique no link NÃO dispara o onRowClick (que abre o edital no portal).
  cellLinks = null,
}) {
  const [page,     setPage]     = useState(1)
  const [pageSize, setPageSize] = useState(initPageSize)
  const [search,   setSearch]   = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [sort,     setSort]     = useState(() => ordemInicial || { col: null, dir: 'asc' })

  // Debounce de 250ms na busca para evitar travar a UI em datasets grandes
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(search), 250)
    return () => clearTimeout(timer)
  }, [search])

  const allCols = useMemo(() => {
    if (columns) return columns
    if (!rows.length) return []
    return Object.keys(rows[0]).slice(0, 14)
  }, [columns, rows])

  const cols = useMemo(() => {
    if (visibleColumns) return allCols.filter(c => visibleColumns.includes(c))
    return allCols
  }, [allCols, visibleColumns])

  // Colunas do CSV/PDF: as visíveis mais as que só existem na planilha.
  const colsExport = useMemo(
    () => [...cols, ...exportExtraColumns.filter(c => !cols.includes(c))],
    [cols, exportExtraColumns],
  )

  // Pré-calcula tipos UMA vez por conjunto de colunas
  const tipoMap = useMemo(() => {
    const m = {}
    cols.forEach(c => { m[c] = (colTipos && colTipos[c]) ? colTipos[c] : detectTipo(c) })
    return m
  }, [cols, colTipos])

  // Coluna de DATA por conteúdo (30/10/2026): o nome não basta — PUBLICADO,
  // ENCERRA, ÚLTIMA COMPRA... chegavam como texto e ordenavam pelo dia.
  // Vale como data quando >= 80% dos valores preenchidos são datas.
  const ehData = useMemo(() => {
    const m = {}
    const amostra = rows.length > 400 ? rows.slice(0, 400) : rows
    for (const c of cols) {
      const t = tipoMap[c]
      if (t === 'date') { m[c] = true; continue }
      if (t === 'brl' || t === 'qty' || t === 'pct') { m[c] = false; continue }
      let n = 0, ok = 0
      for (const r of amostra) {
        const v = r[c]
        if (v === null || v === undefined || v === '' || v === '—' || v === '-') continue
        n++
        if (chaveData(v) !== null) ok++
      }
      m[c] = n > 0 && ok / n >= 0.8
    }
    return m
  }, [rows, cols, tipoMap])

  const filtered = useMemo(() => {
    if (!debouncedSearch.trim()) return rows
    const q = debouncedSearch.toLowerCase()
    return rows.filter(row => cols.some(c => String(row[c] ?? '').toLowerCase().includes(q)))
  }, [rows, cols, debouncedSearch])

  // Pré-computa valores parseados para ordenação (evita parseBRL/toDate repetido)
  const parsedCache = useMemo(() => {
    return filtered.map(row => {
      const cache = {}
      for (const c of cols) {
        const tipo = tipoMap[c]
        if (ehData[c]) {
          // timestamp; formatos fora do padrão ainda passam pelo toDate
          const k = chaveData(row[c])
          const d = k === null ? toDate(String(row[c] ?? '')) : null
          cache[c] = k !== null ? k : (d ? d.getTime() : null)
        } else if (tipo === 'brl' || tipo === 'qty' || tipo === 'pct') {
          cache[c] = parseBRL(row[c])
        } else {
          // Texto: prazo ("HOJE", "12 dia(s)") ou número, quando houver
          const pz = chavePrazo(row[c])
          cache[c + '__num'] = pz !== null ? pz : parseBRL(row[c])
        }
      }
      return cache
    })
  }, [filtered, cols, tipoMap, ehData])

  const sorted = useMemo(() => {
    if (!sort.col) return filtered
    const tipo = tipoMap[sort.col] ?? 'text'
    const data = !!ehData[sort.col]
    // Ordena ÍNDICES: antes cada comparação procurava a linha com indexOf(), que
    // percorre a lista inteira — com 5.000 linhas o clique travava a tela.
    const ordem = filtered.map((_, i) => i)
    ordem.sort((idxA, idxB) => {
      const a = filtered[idxA], b = filtered[idxB]
      const parsedA = parsedCache[idxA]
      const parsedB = parsedCache[idxB]
      const av = a[sort.col] ?? ''
      const bv = b[sort.col] ?? ''

      // Data (pelo nome ou pelo conteúdo). Sem data vai SEMPRE para o fim.
      if (data) {
        const da = parsedA?.[sort.col]
        const db = parsedB?.[sort.col]
        if (da != null && db != null) return sort.dir === 'asc' ? da - db : db - da
        if (da != null) return -1
        if (db != null) return 1
        return 0
      }

      // Vazio ('', '—') vai sempre para o fim, em qualquer direção.
      const vazioA = av === '' || av === '—' || av === '-'
      const vazioB = bv === '' || bv === '—' || bv === '-'
      if (vazioA !== vazioB) return vazioA ? 1 : -1

      // Numérico: BRL, qty, pct
      if (tipo === 'brl' || tipo === 'qty' || tipo === 'pct') {
        const na = parsedA?.[sort.col]
        const nb = parsedB?.[sort.col]
        if (!isNaN(na) && !isNaN(nb)) return sort.dir === 'asc' ? na - nb : nb - na
      }

      // Texto genérico: usa valor numérico pré-calculado
      const na = parsedA?.[sort.col + '__num']
      const nb = parsedB?.[sort.col + '__num']
      if (!isNaN(na) && !isNaN(nb)) return sort.dir === 'asc' ? na - nb : nb - na

      const cmp = String(av).localeCompare(String(bv), 'pt-BR', { sensitivity: 'base' })
      return sort.dir === 'asc' ? cmp : -cmp
    })
    return ordem.map(i => filtered[i])
  }, [filtered, sort, tipoMap, parsedCache, ehData])

  const totalPages = Math.max(1, Math.ceil(sorted.length / pageSize))
  const curPage    = Math.min(page, totalPages)
  const paged      = sorted.slice((curPage - 1) * pageSize, curPage * pageSize)

  function toggleSort(col) {
    // 1º clique numa coluna de DATA = mais novo primeiro (regra do Luiz,
    // 30/10/2026); nas demais, crescente. O 2º clique inverte.
    setSort(s => s.col === col
      ? { col, dir: s.dir === 'asc' ? 'desc' : 'asc' }
      : { col, dir: ehData[col] ? 'desc' : 'asc' }
    )
    setPage(1)
  }

  function SortIcon({ col }) {
    if (sort.col !== col) return <ChevronsUpDown size={13} className="text-gray-400 ml-1 inline" />
    return sort.dir === 'asc'
      ? <ChevronUp   size={13} className="text-brand-600 ml-1 inline" />
      : <ChevronDown size={13} className="text-brand-600 ml-1 inline" />
  }

  return (
    <div className="bg-white rounded-xl shadow-sm overflow-hidden">
      {/* Toolbar */}
      <div className="flex items-center justify-between px-4 py-3 border-b gap-3 flex-wrap">
        <div className="flex items-center gap-3 flex-wrap">
        <input
          type="text"
          placeholder="Buscar em qualquer coluna…"
          value={search}
          onChange={e => { setSearch(e.target.value); setPage(1) }}
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm w-64 focus:ring-2 focus:ring-brand-500 focus:border-brand-500 outline-none"
        />
        {chips?.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            {chipsTitulo && (
              <span className="text-[10px] font-medium text-gray-500 uppercase tracking-wide mr-0.5">
                {chipsTitulo}
              </span>
            )}
            <button type="button" onClick={() => onChip && onChip('')}
              title="Mostrar todas as situações"
              className={`px-2.5 py-1 rounded-lg border text-[11px] font-medium transition ${
                !chipAtivo ? 'bg-gray-800 text-white border-gray-800' : 'bg-white text-gray-600 border-gray-200 hover:bg-gray-50'
              }`}>todos</button>
            {chips.map(({ key, rot, qtd, cor, ponto, dica }) => {
              const ativo = chipAtivo === key
              return (
                <button key={key} type="button" title={dica || rot}
                  onClick={() => onChip && onChip(ativo ? '' : key)}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[11px] font-medium transition ${
                    ativo ? 'ring-2 ring-brand-400 ' : ''}${cor || 'bg-gray-100 text-gray-600 border-gray-200'}`}>
                  <CircleDot size={10} className={ponto} />{rot}
                  {qtd !== undefined && qtd !== null && <span className="opacity-70">{qtd}</span>}
                </button>
              )
            })}
          </div>
        )}
        </div>
        <div className="flex items-center gap-2 text-sm text-gray-500">
          <span>{sorted.length.toLocaleString('pt-BR')} registros</span>
          <select
            value={pageSize}
            onChange={e => { setPageSize(Number(e.target.value)); setPage(1) }}
            className="border border-gray-200 rounded px-2 py-1 text-sm"
          >
            {PAGE_SIZES.map(s => <option key={s} value={s}>{s} por página</option>)}
          </select>
          {sorted.length > 0 && (
            <button
              onClick={() => exportarCSV(colsExport, sorted, exportNome)}
              className="flex items-center gap-1.5 px-3 py-1.5 border border-emerald-300 text-emerald-700 bg-emerald-50 hover:bg-emerald-100 rounded-lg text-sm font-medium transition"
            >
              <Download size={13} /> Exportar CSV
            </button>
          )}
          {exportPdf && sorted.length > 0 && (
            <button
              onClick={() => exportarPDF(colsExport, sorted, exportNome)}
              className="flex items-center gap-1.5 px-3 py-1.5 border border-red-200 text-red-600 bg-red-50 hover:bg-red-100 rounded-lg text-sm font-medium transition"
            >
              <Printer size={13} /> PDF
            </button>
          )}
        </div>
      </div>

      {/* Tabela — max-height mantém a barra horizontal sempre visível no viewport */}
      <div className="overflow-x-auto overflow-y-auto" style={{ maxHeight: 'calc(100vh - 280px)' }}>
        <table className="min-w-full text-sm">
          <thead className="bg-gray-50 border-b sticky top-0 z-10">
            <tr>
              {(selectable || eyeStatus || rowAction) && (
                <th className="px-3 py-3 w-10">
                  {selectable && (
                    <input
                      type="checkbox"
                      className="accent-brand-600 w-4 h-4 align-middle"
                      checked={sorted.length > 0 && isSelected && sorted.every(r => isSelected(r))}
                      onChange={() => onToggleAll && onToggleAll(sorted, sorted.length > 0 && sorted.every(r => isSelected(r)))}
                      title="Selecionar todos (filtrados)"
                    />
                  )}
                </th>
              )}
              {cols.map(c => (
                <th
                  key={c}
                  onClick={() => toggleSort(c)}
                  className={`px-4 py-3 font-medium text-gray-600 whitespace-nowrap cursor-pointer hover:bg-gray-100 select-none ${cellAlign(tipoMap[c])}`}
                >
                  {c}<SortIcon col={c} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {paged.length === 0 ? (
              <tr>
                <td colSpan={cols.length + (selectable || eyeStatus || rowAction ? 1 : 0)} className="text-center py-10 text-gray-400">
                  Nenhum registro encontrado
                </td>
              </tr>
            ) : paged.map((row, i) => {
              const rowClick = selectable
                ? () => onToggleRow && onToggleRow(row)
                : (onRowClick ? () => onRowClick(row) : undefined)
              return (
              <tr
                key={i}
                onClick={rowClick}
                className={`hover:bg-brand-50 transition-colors ${(selectable || onRowClick) ? 'cursor-pointer' : ''} ${selectable && isSelected && isSelected(row) ? 'bg-brand-50' : ''} ${getRowClass ? getRowClass(row) : ''}`}
              >
                {(selectable || eyeStatus || rowAction) && (
                  <td className="px-3 py-2.5 w-16" onClick={e => e.stopPropagation()}>
                    <div className="flex items-center gap-1.5">
                      {selectable && (
                        <input
                          type="checkbox"
                          className="accent-brand-600 w-4 h-4 align-middle"
                          checked={isSelected ? isSelected(row) : false}
                          onChange={() => onToggleRow && onToggleRow(row)}
                        />
                      )}
                      {onRowClick && (() => {
                        // Modo semafórico tem prioridade sobre o binário legado.
                        if (eyeStatus) {
                          const { cor = 'cinza', titulo = '' } = eyeStatus(row) ?? {}
                          return (
                            <button
                              onClick={() => onRowClick(row)}
                              title={titulo}
                              className={`p-1 rounded transition ${EYE_CORES[cor] ?? EYE_CORES.cinza}`}
                            >
                              <Eye size={14} fill={cor === 'cinza' ? 'none' : 'currentColor'} />
                            </button>
                          )
                        }
                        const ativo = eyeActive ? !!eyeActive(row) : false
                        return (
                          <button
                            onClick={() => onRowClick(row)}
                            title={ativo ? eyeActiveTitle : eyeTitle}
                            className={`p-1 rounded transition ${
                              ativo
                                ? 'text-emerald-600 hover:text-emerald-700 hover:bg-emerald-50'
                                : 'text-gray-400 hover:text-brand-600 hover:bg-gray-100'
                            }`}
                          >
                            <Eye size={14} fill={ativo ? 'currentColor' : 'none'} />
                          </button>
                        )
                      })()}
                      {rowAction && (!rowAction.visivel || rowAction.visivel(row)) && (() => {
                        const Icone = rowAction.icon
                        const titulo = typeof rowAction.title === 'function'
                          ? rowAction.title(row) : rowAction.title
                        return (
                          <button
                            onClick={() => rowAction.onClick(row)}
                            title={titulo || ''}
                            className="p-1 rounded text-gray-400 hover:text-brand-600 hover:bg-gray-100 transition"
                          >
                            {Icone ? <Icone size={14} /> : '•'}
                          </button>
                        )
                      })()}
                    </div>
                  </td>
                )}
                {cols.map(c => {
                  const tipo    = tipoMap[c]
                  const display = formatVal(row[c], tipo)
                  return (
                    <td
                      key={c}
                      title={String(row[c] ?? '')}
                      className={`px-4 py-2.5 text-gray-700 whitespace-nowrap max-w-xs truncate ${cellAlign(tipo)}`}
                    >
                      {cellLinks?.[c] && cellLinks[c].href(row)
                        ? (
                          <a href={cellLinks[c].href(row)} target="_blank" rel="noopener noreferrer"
                            title={cellLinks[c].title || ''} onClick={e => e.stopPropagation()}
                            className="text-brand-700 hover:underline">
                            {display}
                          </a>
                        )
                        : display}
                    </td>
                  )
                })}
              </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Paginação */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between px-4 py-3 border-t text-sm text-gray-600">
          <span>Página {curPage} de {totalPages}</span>
          <div className="flex items-center gap-1">
            <button onClick={() => setPage(1)} disabled={curPage === 1}
              className="px-2 py-1 rounded hover:bg-gray-100 disabled:opacity-30">«</button>
            <button onClick={() => setPage(p => Math.max(1, p - 1))} disabled={curPage === 1}
              className="p-1 rounded hover:bg-gray-100 disabled:opacity-30"><ChevronLeft size={16} /></button>
            {[...Array(Math.min(5, totalPages))].map((_, idx) => {
              const p = Math.max(1, Math.min(totalPages - 4, curPage - 2)) + idx
              return (
                <button key={p} onClick={() => setPage(p)}
                  className={`px-3 py-1 rounded text-sm ${p === curPage ? 'bg-brand-600 text-white' : 'hover:bg-gray-100'}`}>
                  {p}
                </button>
              )
            })}
            <button onClick={() => setPage(p => Math.min(totalPages, p + 1))} disabled={curPage === totalPages}
              className="p-1 rounded hover:bg-gray-100 disabled:opacity-30"><ChevronRight size={16} /></button>
            <button onClick={() => setPage(totalPages)} disabled={curPage === totalPages}
              className="px-2 py-1 rounded hover:bg-gray-100 disabled:opacity-30">»</button>
          </div>
        </div>
      )}
    </div>
  )
}
