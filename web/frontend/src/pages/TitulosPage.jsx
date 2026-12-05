import { useEffect, useState, useRef, useMemo, useCallback } from 'react'
import api from '../api/client'
import { MAPA_CONSULTORES } from '../utils/consultores'
import { useConsultor } from '../hooks/useConsultor'
import { usePersistedState } from '../hooks/usePersistedState'
import {
  Upload, Mail, CheckCircle, RefreshCw, AlertCircle, DownloadCloud,
  Loader2, X, FileText, Inbox, Trash2, Clock, MessageSquare, FileSpreadsheet, Scale, Printer,
} from 'lucide-react'
import { fmtBRL } from '../utils/format'
import { useImportDate } from '../hooks/useImportDate'
import NotificacaoModal from '../components/NotificacaoModal'
import ThOrdenavel from '../components/ThOrdenavel'
import { useOrdenacao } from '../hooks/useOrdenacao'

/* ORDENAÇÃO PELO CABEÇALHO (23/11/2026) — pedido do Luiz: classificar por
   valor, data e A–Z clicando no cabeçalho, e o que sai da tela (Copiar, Email
   Outlook, Notificação) seguir a MESMA ordem da tela. Por isso tudo que lê a
   tabela usa a lista `ordenadas` do useOrdenacao, nunca `rows` cru. */

// Selecionados na ordem da tela; os que estão fora da tela (filtro local)
// vão no fim, na ordem em que foram marcados — nada selecionado se perde.
function naOrdemDaTela(selecionados, ordenadas, chaveDe) {
  const sel = new Set(selecionados)
  const vistos = new Set()
  const out = []
  for (const r of ordenadas) {
    const k = chaveDe(r)
    if (sel.has(k) && !vistos.has(k)) { vistos.add(k); out.push(k) }
  }
  for (const k of selecionados) if (!vistos.has(k)) out.push(k)
  return out
}

const TIPOS_TITULOS = {
  ndoc: 'texto', nome: 'texto', montante: 'num', venc_liq: 'data', texto: 'texto',
  local: 'texto', empresa: 'texto', status: 'texto', data_pagamento: 'data',
}

function StatCard({ label, value, color, onClick, active }) {
  const Comp = onClick ? 'button' : 'div'
  return (
    <Comp onClick={onClick}
      className={`bg-white rounded-xl shadow-sm border ${active ? 'border-brand-500 ring-2 ring-brand-200' : 'border-gray-100'} p-4 flex-1 min-w-[140px] text-left transition-all ${onClick ? 'cursor-pointer hover:shadow-md hover:-translate-y-0.5' : ''}`}>
      <p className="text-xs text-gray-500 uppercase tracking-wide">{label}{active && ' ✓'}</p>
      <p className={`text-2xl font-bold mt-1 ${color || 'text-gray-800'}`}>{value}</p>
    </Comp>
  )
}

function ProgressModal({ title, icon: Icon, loading, progress, msgs, result, onCancel, onClose, iconColor }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg mx-4 p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-gray-800 flex items-center gap-2">
            {Icon && <Icon size={20} className={iconColor || 'text-emerald-600'} />}
            {title}
          </h2>
          {!loading && (
            <button onClick={onClose} className="p-1 rounded hover:bg-gray-100"><X size={18} className="text-gray-400" /></button>
          )}
        </div>
        {loading && (
          <div className="flex items-center gap-3 text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-4 py-3">
            <Loader2 size={18} className="animate-spin" />
            <div className="text-sm font-medium">{progress || 'Processando...'}</div>
          </div>
        )}
        {msgs.length > 0 && (
          <div className="bg-gray-50 rounded-lg border border-gray-200 max-h-48 overflow-y-auto p-3 space-y-1 mt-3">
            {msgs.map((msg, i) => (<p key={i} className="text-xs text-gray-600 leading-relaxed">{msg}</p>))}
          </div>
        )}
        {result && (
          <div className={`flex items-start gap-2 rounded-lg px-4 py-3 text-sm mt-3 ${
            result === 'ok' ? 'bg-emerald-50 border border-emerald-200 text-emerald-700' : 'bg-red-50 border border-red-200 text-red-700'
          }`}>
            {result === 'ok' ? <CheckCircle size={18} className="flex-shrink-0 mt-0.5" /> : <AlertCircle size={18} className="flex-shrink-0 mt-0.5" />}
            <span>{result === 'ok' ? 'Operação concluída!' : msgs[msgs.length - 1] || 'Erro na operação.'}</span>
          </div>
        )}
        <div className="flex gap-2 pt-3">
          {loading && <button onClick={onCancel} className="px-4 py-2 border border-red-200 text-red-600 rounded-lg text-sm hover:bg-red-50 transition">Cancelar</button>}
          {result && <button onClick={onClose} className="px-4 py-2 bg-gray-800 text-white rounded-lg text-sm hover:bg-gray-700 transition">Fechar</button>}
        </div>
      </div>
    </div>
  )
}

function ObsModal({ titulo, onSalvar, onClose }) {
  const [obs, setObs] = useState(titulo?.observacao || '')
  const [salvando, setSalvando] = useState(false)
  async function salvar() {
    setSalvando(true)
    try { await api.post('/titulos/observacao', { ndoc: titulo.ndoc, observacao: obs }); onSalvar(); onClose() }
    catch { alert('Erro ao salvar observação.') }
    finally { setSalvando(false) }
  }
  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md">
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <h2 className="text-base font-bold text-gray-800">Observação — Doc. {titulo?.ndoc}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700 text-xl font-bold">✕</button>
        </div>
        <div className="p-6">
          <textarea value={obs} onChange={e => setObs(e.target.value)} rows={4} className="w-full border rounded-lg px-3 py-2 text-sm resize-none" placeholder="Digite a observação..." />
        </div>
        <div className="px-6 py-4 border-t flex justify-end gap-3">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border text-sm text-gray-600 hover:bg-gray-50">Cancelar</button>
          <button onClick={salvar} disabled={salvando}
            className="px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700 disabled:opacity-50">
            {salvando ? 'Salvando...' : 'Salvar'}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   MODAL — observação de inadimplência (persistente com timestamps)
   ═══════════════════════════════════════════════════════════════ */
function ObsInadModal({ row, onSalvar, onClose }) {
  const [obs, setObs] = useState('')
  const [historico, setHistorico] = useState('')
  const [carregando, setCarregando] = useState(true)
  const [salvando, setSalvando] = useState(false)
  const inputRef = useRef(null)

  useEffect(() => {
    let active = true
    api.get('/titulos/inadimplencia/observacao', {
      params: { cod_sap: row.cod_sap, titulo: row.titulo }
    }).then(r => {
      if (!active) return
      const texto = r.data.observacao || ''
      setHistorico(texto)
      setCarregando(false)
      setTimeout(() => inputRef.current?.focus(), 100)
    }).catch(() => {
      if (active) setCarregando(false)
    })
    return () => { active = false }
  }, [row.cod_sap, row.titulo])

  async function salvar() {
    const texto = inputRef.current?.value?.trim()
    if (!texto) return
    setSalvando(true)
    try {
      const r = await api.post('/titulos/inadimplencia/observacao', {
        cod_sap: row.cod_sap,
        titulo: row.titulo,
        texto,
      })
      setHistorico(r.data.observacao)
      inputRef.current.value = ''
      onSalvar()
    } catch { alert('Erro ao salvar observação.') }
    finally { setSalvando(false) }
  }

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg">
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <h2 className="text-base font-bold text-gray-800 flex items-center gap-2">
            <MessageSquare size={16} />
            Observações — {row.cliente} (Título {row.titulo})
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700 text-xl font-bold">✕</button>
        </div>

        <div className="p-6 space-y-4">
          {/* Histórico */}
          <div>
            <p className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-2">Histórico</p>
            {carregando ? (
              <div className="flex items-center gap-2 text-sm text-gray-400"><Loader2 size={14} className="animate-spin" /> Carregando...</div>
            ) : historico ? (
              <div className="bg-gray-50 rounded-lg border border-gray-200 p-3 max-h-40 overflow-y-auto text-sm text-gray-700 whitespace-pre-wrap font-mono text-xs leading-relaxed">
                {historico}
              </div>
            ) : (
              <p className="text-sm text-gray-400 italic">Nenhuma observação ainda.</p>
            )}
          </div>

          {/* Nova observação */}
          <div>
            <p className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-2">Nova observação</p>
            <textarea ref={inputRef} rows={3}
              className="w-full border rounded-lg px-3 py-2 text-sm resize-none"
              placeholder="Digite o acompanhamento... (ex: 13/07 cobrado)" />
          </div>
        </div>

        <div className="px-6 py-4 border-t flex justify-end gap-3">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border text-sm text-gray-600 hover:bg-gray-50">Fechar</button>
          <button onClick={salvar} disabled={salvando}
            className="px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700 disabled:opacity-50">
            {salvando ? 'Salvando...' : 'Salvar'}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   IMPRESSÃO EM PDF — relatórios de observações
   Mesma convenção do DataTable: abre janela com HTML próprio e chama
   print(); o usuário escolhe "Salvar como PDF". Sem dependência nova.
   ═══════════════════════════════════════════════════════════════ */
function imprimirObservacoes(titulo, itens, metaDe) {
  const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const agora = new Date().toLocaleString('pt-BR')
  const blocos = itens.map(d => `
<div class="card">
  <div class="cab"><b>${esc(d.cliente)}</b>${metaDe(d).filter(Boolean).map(m => `<span>${esc(m)}</span>`).join('')}
    <span class="upd">Atualizado: ${esc(d.atualizado_em)}</span></div>
  <pre>${esc(d.observacao)}</pre>
</div>`).join('')
  const html = `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"/><title>${esc(titulo)}</title>
<style>
body{font-family:Arial,sans-serif;font-size:11px;margin:10mm;color:#1f2937}
h2{font-size:15px;margin:0 0 2px;color:#1e3a5f}
.sub{font-size:10px;color:#6b7280;margin-bottom:10px}
.card{border:1px solid #d1d5db;border-radius:6px;padding:8px 10px;margin-bottom:8px;page-break-inside:avoid;break-inside:avoid}
.cab{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline;font-size:10px;color:#4b5563;margin-bottom:6px}
.cab b{font-size:11px;color:#111827}
.upd{margin-left:auto;font-size:9px;color:#9ca3af}
pre{background:#f3f4f6;border-radius:4px;padding:6px 8px;margin:0;white-space:pre-wrap;word-wrap:break-word;font-family:Consolas,monospace;font-size:10px;line-height:1.5}
@media print{@page{size:portrait;margin:10mm}}
</style></head><body>
<h2>${esc(titulo)}</h2>
<div class="sub">${itens.length} registro(s) — emitido em ${esc(agora)}</div>
${blocos}
</body></html>`
  const w = window.open('', '_blank', 'width=1000,height=800')
  if (!w) { alert('Permita pop-ups para gerar o PDF.'); return }
  w.document.write(html); w.document.close(); w.focus()
  setTimeout(() => w.print(), 400)
}

/* Barra de seleção + botão de impressão, comum aos dois relatórios. */
function BarraImpressao({ dados, chaveDe, selecionados, setSelecionados, onImprimir }) {
  const todos = dados.length > 0 && dados.every(d => selecionados.has(chaveDe(d)))
  const qtd = dados.filter(d => selecionados.has(chaveDe(d))).length
  function alternarTodos() {
    setSelecionados(todos ? new Set() : new Set(dados.map(chaveDe)))
  }
  return (
    <div className="px-6 py-2 border-b flex flex-wrap items-center gap-3 text-sm">
      <label className="flex items-center gap-2 cursor-pointer text-gray-600 select-none">
        <input type="checkbox" checked={todos} onChange={alternarTodos} disabled={dados.length === 0}
          className="w-4 h-4 accent-brand-600" />
        Selecionar todos
      </label>
      <span className="text-xs text-gray-400">
        {qtd > 0 ? `${qtd} selecionado(s)` : 'Nenhum selecionado — imprime todos'}
      </span>
      <button onClick={onImprimir} disabled={dados.length === 0}
        className="ml-auto px-3 py-1.5 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700 disabled:opacity-50 flex items-center gap-1.5">
        <Printer size={14} />
        {qtd > 0 ? `Imprimir selecionados (${qtd})` : `Imprimir todos (${dados.length})`}
      </button>
    </div>
  )
}

function itensParaImprimir(dados, chaveDe, selecionados) {
  const sel = dados.filter(d => selecionados.has(chaveDe(d)))
  return sel.length > 0 ? sel : dados
}

function alternarSelecao(setSelecionados, chave) {
  setSelecionados(prev => {
    const n = new Set(prev)
    n.has(chave) ? n.delete(chave) : n.add(chave)
    return n
  })
}

/* ═══════════════════════════════════════════════════════════════
   MODAL — relatório de observações
   ═══════════════════════════════════════════════════════════════ */
function RelatorioObsInadModal({ onClose }) {
  const [dados, setDados] = useState([])
  const [loading, setLoading] = useState(true)
  const [filtroConsultor, setFiltroConsultor] = useState('')
  const [filtroCliente, setFiltroCliente] = useState('')
  const [selecionados, setSelecionados] = useState(() => new Set())
  const chaveDe = d => `${d.titulo}|${d.cliente}`

  function imprimir() {
    const fmtValor = v => (v && v !== '0.0') ? `R$ ${parseFloat(v).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}` : ''
    imprimirObservacoes('Relatório de Observações — Inadimplência',
      itensParaImprimir(dados, chaveDe, selecionados),
      d => [`Título ${d.titulo}`, d.consultor, d.uf, fmtValor(d.valor)])
  }

  async function carregar() {
    setLoading(true)
    try {
      const params = {}
      if (filtroConsultor) params.consultor = filtroConsultor
      if (filtroCliente) params.cliente = filtroCliente
      const r = await api.get('/titulos/inadimplencia/observacoes-relatorio', { params })
      setDados(r.data.dados || [])
      setSelecionados(new Set())
    } catch { alert('Erro ao carregar relatório.') }
    finally { setLoading(false) }
  }

  useEffect(() => { carregar() }, [])

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-4xl max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <h2 className="text-base font-bold text-gray-800 flex items-center gap-2">
            <FileSpreadsheet size={16} />
            Relatório de Observações
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700 text-xl font-bold">✕</button>
        </div>

        {/* Filtros */}
        <div className="px-6 py-3 border-b bg-gray-50 flex flex-wrap items-center gap-3">
          <input value={filtroConsultor} onChange={e => setFiltroConsultor(e.target.value)}
            placeholder="Filtrar consultor..." className="border rounded-lg px-3 py-1.5 text-sm w-40" />
          <input value={filtroCliente} onChange={e => setFiltroCliente(e.target.value)}
            placeholder="Filtrar cliente..." className="border rounded-lg px-3 py-1.5 text-sm w-40" />
          <button onClick={carregar} className="px-3 py-1.5 rounded-lg bg-gray-200 hover:bg-gray-300 text-sm font-medium">
            <RefreshCw size={13} className={`inline ${loading ? 'animate-spin' : ''}`} /> Filtrar
          </button>
          <span className="text-xs text-gray-500 ml-auto">{dados.length} registro(s)</span>
        </div>
        <BarraImpressao dados={dados} chaveDe={chaveDe} selecionados={selecionados}
          setSelecionados={setSelecionados} onImprimir={imprimir} />

        {/* Tabela */}
        <div className="flex-1 overflow-y-auto p-6">
          {loading ? (
            <div className="text-center text-gray-400 text-sm py-8"><Loader2 size={16} className="animate-spin inline" /> Carregando...</div>
          ) : dados.length === 0 ? (
            <div className="text-center text-gray-400 text-sm py-8">Nenhuma observação encontrada.</div>
          ) : (
            <div className="space-y-3">
              {dados.map((d, i) => (
                <div key={i} className={`border rounded-xl p-4 bg-white hover:shadow-sm transition ${selecionados.has(chaveDe(d)) ? 'border-brand-500 ring-1 ring-brand-100' : 'border-gray-200'}`}>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-500 mb-2">
                    <input type="checkbox" checked={selecionados.has(chaveDe(d))}
                      onChange={() => alternarSelecao(setSelecionados, chaveDe(d))}
                      className="w-4 h-4 accent-brand-600 cursor-pointer" title="Selecionar para impressão" />
                    <span className="font-semibold text-gray-800">{d.cliente}</span>
                    <span>Título {d.titulo}</span>
                    {d.consultor && <span>👤 {d.consultor}</span>}
                    {d.uf && <span>📍 {d.uf}</span>}
                    {d.valor && d.valor !== '0.0' && <span>💰 R$ {parseFloat(d.valor).toLocaleString('pt-BR', {minimumFractionDigits:2})}</span>}
                    <span className="text-[10px] text-gray-400 ml-auto">Atualizado: {d.atualizado_em}</span>
                  </div>
                  <div className="bg-gray-50 rounded-lg p-3 text-sm text-gray-700 whitespace-pre-wrap font-mono text-xs leading-relaxed">
                    {d.observacao}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="px-6 py-4 border-t flex justify-end">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border text-sm text-gray-600 hover:bg-gray-50">Fechar</button>
        </div>
      </div>
    </div>
  )
}


/* ═══════════════════════════════════════════════════════════════
   MODAL — observação de título em aberto (persistente com timestamps)
   ═══════════════════════════════════════════════════════════════ */
function ObsTituloModal({ row, onSalvar, onClose }) {
  const [historico, setHistorico] = useState('')
  const [carregando, setCarregando] = useState(true)
  const [salvando, setSalvando] = useState(false)
  const inputRef = useRef(null)

  useEffect(() => {
    let active = true
    api.get('/titulos/observacao-titulo', { params: { ndoc: row.ndoc } })
      .then(r => { if (active) { setHistorico(r.data.observacao || ''); setCarregando(false); setTimeout(() => inputRef.current?.focus(), 100) } })
      .catch(() => { if (active) setCarregando(false) })
    return () => { active = false }
  }, [row.ndoc])

  async function salvar() {
    const texto = inputRef.current?.value?.trim()
    if (!texto) return
    setSalvando(true)
    try {
      const r = await api.post('/titulos/observacao-titulo', { ndoc: row.ndoc, texto })
      setHistorico(r.data.observacao)
      inputRef.current.value = ''
      onSalvar()
    } catch { alert('Erro ao salvar observação.') }
    finally { setSalvando(false) }
  }

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg">
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <h2 className="text-base font-bold text-gray-800 flex items-center gap-2">
            <MessageSquare size={16} />
            Observações — {row.nome} (N° Doc. {row.ndoc})
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700 text-xl font-bold">✕</button>
        </div>
        <div className="p-6 space-y-4">
          <div>
            <p className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-2">Histórico</p>
            {carregando ? (
              <div className="flex items-center gap-2 text-sm text-gray-400"><Loader2 size={14} className="animate-spin" /> Carregando...</div>
            ) : historico ? (
              <div className="bg-gray-50 rounded-lg border border-gray-200 p-3 max-h-40 overflow-y-auto text-sm text-gray-700 whitespace-pre-wrap font-mono text-xs leading-relaxed">
                {historico}
              </div>
            ) : (
              <p className="text-sm text-gray-400 italic">Nenhuma observação ainda.</p>
            )}
          </div>
          <div>
            <p className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-2">Nova observação</p>
            <textarea ref={inputRef} rows={3}
              className="w-full border rounded-lg px-3 py-2 text-sm resize-none"
              placeholder="Digite o acompanhamento... (ex: 13/07 cobrado)" />
          </div>
        </div>
        <div className="px-6 py-4 border-t flex justify-end gap-3">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border text-sm text-gray-600 hover:bg-gray-50">Fechar</button>
          <button onClick={salvar} disabled={salvando}
            className="px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700 disabled:opacity-50">
            {salvando ? 'Salvando...' : 'Salvar'}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   MODAL — relatório de observações de títulos em aberto
   ═══════════════════════════════════════════════════════════════ */
function RelatorioObsTitulosModal({ onClose }) {
  const [dados, setDados] = useState([])
  const [loading, setLoading] = useState(true)
  const [filtroNome, setFiltroNome] = useState('')
  const [selecionados, setSelecionados] = useState(() => new Set())
  const chaveDe = d => `${d.ndoc}|${d.cliente}`

  function imprimir() {
    imprimirObservacoes('Relatório de Observações — Títulos',
      itensParaImprimir(dados, chaveDe, selecionados),
      d => [`N° Doc. ${d.ndoc}`, d.status])
  }

  async function carregar() {
    setLoading(true)
    try {
      const params = {}
      if (filtroNome) params.nome = filtroNome
      const r = await api.get('/titulos/observacoes-titulos-relatorio', { params })
      setDados(r.data.dados || [])
      setSelecionados(new Set())
    } catch { alert('Erro ao carregar relatório.') }
    finally { setLoading(false) }
  }

  useEffect(() => { carregar() }, [])

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-4xl max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <h2 className="text-base font-bold text-gray-800 flex items-center gap-2">
            <FileSpreadsheet size={16} />
            Relatório de Observações — Títulos
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700 text-xl font-bold">✕</button>
        </div>
        <div className="px-6 py-3 border-b bg-gray-50 flex flex-wrap items-center gap-3">
          <input value={filtroNome} onChange={e => setFiltroNome(e.target.value)}
            placeholder="Filtrar cliente..." className="border rounded-lg px-3 py-1.5 text-sm w-40" />
          <button onClick={carregar} className="px-3 py-1.5 rounded-lg bg-gray-200 hover:bg-gray-300 text-sm font-medium">
            <RefreshCw size={13} className={`inline ${loading ? 'animate-spin' : ''}`} /> Filtrar
          </button>
          <span className="text-xs text-gray-500 ml-auto">{dados.length} registro(s)</span>
        </div>
        <BarraImpressao dados={dados} chaveDe={chaveDe} selecionados={selecionados}
          setSelecionados={setSelecionados} onImprimir={imprimir} />
        <div className="flex-1 overflow-y-auto p-6">
          {loading ? (
            <div className="text-center text-gray-400 text-sm py-8"><Loader2 size={16} className="animate-spin inline" /> Carregando...</div>
          ) : dados.length === 0 ? (
            <div className="text-center text-gray-400 text-sm py-8">Nenhuma observação encontrada.</div>
          ) : (
            <div className="space-y-3">
              {dados.map((d, i) => (
                <div key={i} className={`border rounded-xl p-4 bg-white hover:shadow-sm transition ${selecionados.has(chaveDe(d)) ? 'border-brand-500 ring-1 ring-brand-100' : 'border-gray-200'}`}>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-500 mb-2">
                    <input type="checkbox" checked={selecionados.has(chaveDe(d))}
                      onChange={() => alternarSelecao(setSelecionados, chaveDe(d))}
                      className="w-4 h-4 accent-brand-600 cursor-pointer" title="Selecionar para impressão" />
                    <span className="font-semibold text-gray-800">{d.cliente}</span>
                    <span>N° Doc. {d.ndoc}</span>
                    {d.status && <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${d.status === 'PAGO' ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'}`}>{d.status}</span>}
                    <span className="text-[10px] text-gray-400 ml-auto">Atualizado: {d.atualizado_em}</span>
                  </div>
                  <div className="bg-gray-50 rounded-lg p-3 text-sm text-gray-700 whitespace-pre-wrap font-mono text-xs leading-relaxed">
                    {d.observacao}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="px-6 py-4 border-t flex justify-end">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border text-sm text-gray-600 hover:bg-gray-50">Fechar</button>
        </div>
      </div>
    </div>
  )
}
/* ═══════════════════════════════════════════════════════════════
   PAGE PRINCIPAL — Combobox de visão no topo
   ═══════════════════════════════════════════════════════════════ */

export default function TitulosPage() {
  // 'titulos_abertos' | 'inadimplencia' | 'risco' — persistido: continua na
  // mesma visão ao trocar de aba ou logar de novo.
  const [visao, setVisao] = usePersistedState('titulos_visao', 'titulos_abertos')

  const [msg, setMsg] = useState('')
  const msgTimer = useRef(null)
  function mostrarMsg(txt, dur = 3000) {
    setMsg(txt)
    if (msgTimer.current) clearTimeout(msgTimer.current)
    msgTimer.current = setTimeout(() => setMsg(''), dur)
  }

  return (
    <div className="p-6 space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">💰 Títulos</h1>
          <p className="text-sm text-gray-500 mt-0.5">Controle de inadimplência e títulos em aberto</p>
        </div>
        {msg && (
          <div className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-50 border border-blue-200 text-blue-700 text-sm font-medium max-w-md">
            <AlertCircle size={16} className="flex-shrink-0" /><span>{msg}</span>
          </div>
        )}
      </div>

      {/* Combobox de Visão (igual desktop) */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
        <div className="flex items-center gap-4">
          <label className="text-sm font-medium text-gray-600">Visão:</label>
          <select value={visao} onChange={e => setVisao(e.target.value)}
            className="border border-gray-300 rounded-lg px-4 py-2.5 text-sm bg-white font-medium focus:ring-2 focus:ring-brand-500 outline-none min-w-[200px]">
            <option value="titulos_abertos">Títulos em Aberto</option>
            <option value="inadimplencia">Inadimplência</option>
            <option value="risco">Risco 90 dias</option>
          </select>
          <span className="text-xs text-gray-400">
            {visao === 'titulos_abertos'
              ? 'Importação automática via Outlook (Job Diário) — atualização diária'
              : visao === 'inadimplencia'
                ? 'Importado via planilha — a cada importação a base anterior é substituída'
                : 'Contagem regressiva até o título virar perda — recalculada todo dia pelo vencimento'}
          </span>
        </div>
      </div>

      {/* Conteúdo por visão */}
      {visao === 'titulos_abertos' && <VisaoTitulosAbertos mostrarMsg={mostrarMsg} />}
      {visao === 'inadimplencia' && <VisaoInadimplencia mostrarMsg={mostrarMsg} />}
      {visao === 'risco' && <VisaoRisco mostrarMsg={mostrarMsg} />}
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   VISÃO: TÍTULOS EM ABERTO
   ═══════════════════════════════════════════════════════════════ */
function VisaoTitulosAbertos({ mostrarMsg }) {
  const [rows, setRows] = useState([])
  const [resumo, setResumo] = useState({ qtd_abertos: 0, valor_aberto: 0, qtd_pagos: 0, clientes_abertos: 0 })
  const [loading, setLoading] = useState(false)
  // Persistidos: a última busca feita continua na tela ao trocar de aba ou
  // logar de novo, igual à Auditoria.
  const [statusFiltro, setStatusFiltro] = usePersistedState('titulos_status_filtro', 'ABERTO')
  const [busca, setBusca] = usePersistedState('titulos_busca', '')
  const [selecionados, setSelecionados] = useState([])
  const fileRef = useRef(null)
  const [obsTituloRow, setObsTituloRow] = useState(null)
  const [obsTituloCache, setObsTituloCache] = useState({})
  const [relatorioObsTitulosOpen, setRelatorioObsTitulosOpen] = useState(false)

  // Outlook states
  const [outlookDisp, setOutlookDisp] = useState(null)
  const [outL, setOutL] = useState(false)
  const [outP, setOutP] = useState('')
  const [outM, setOutM] = useState([])
  const [outR, setOutR] = useState(null)
  const [outShow, setOutShow] = useState(false)
  const abortRef = useRef(null)
  // Filtro de exibição local
  const [exibicaoTitulos, setExibicaoTitulos] = usePersistedState('titulos_exibicao', '')

  // Aplica filtro local nos dados carregados
  const rowsFiltradas = useMemo(() => {
    if (!rows.length) return []
    if (!exibicaoTitulos) return rows
    if (exibicaoTitulos === 'com_perda') return rows.filter(r => parseFloat(r.perda) > 0)
    if (exibicaoTitulos === 'sem_perda') return rows.filter(r => !parseFloat(r.perda))
    return rows
  }, [rows, exibicaoTitulos])
  const { ordenadas: rowsOrdenadas, ordem, alternar } = useOrdenacao(rowsFiltradas, TIPOS_TITULOS, 'titulos_abertos_ordem')
  // Aborta SSE Outlook ao desmontar
  useEffect(() => {
    return () => { abortRef.current?.abort() }
  }, [])
  const { data: dataImportOutlook, refresh: refreshOutlookDate } = useImportDate('titulos_outlook')
  const { data: dataImportCSV,     refresh: refreshCSVDate }     = useImportDate('titulos_csv')

  useEffect(() => {
    api.get('/titulos/outlook_disponivel')
      .then(r => setOutlookDisp(r.data.disponivel))
      .catch(() => setOutlookDisp(false))
  }, [])

  // As observações sobrevivem a "Limpar" + reimportação (tabela separada de
  // `titulos`), mas o ícone OBS só reflete isso se a gente carregar de onde
  // aquilo realmente mora — senão toda recarga da tela mostra tudo "sem
  // observação" até o usuário abrir título por título.
  useEffect(() => {
    api.get('/titulos/observacoes-titulos/chaves')
      .then(r => {
        const marcados = {}
        for (const ndoc of (r.data.ndocs || [])) marcados[ndoc] = true
        setObsTituloCache(c => ({ ...marcados, ...c }))
      })
      .catch(() => {})
  }, [])

  async function carregar() {
    setLoading(true)
    try {
      const params = {}
      if (statusFiltro !== 'TODOS') params.status = statusFiltro
      if (busca) params.nome = busca
      const [r1, r2] = await Promise.all([
        api.get('/titulos/', { params }),
        api.get('/titulos/resumo'),
      ])
      setRows(r1.data.dados || [])
      setResumo(r2.data)
      setSelecionados([])
    } catch { mostrarMsg('Erro ao carregar títulos.') }
    finally { setLoading(false) }
  }
  useEffect(() => { carregar() }, [statusFiltro])

  async function importarCSV(e) {
    const file = e.target.files?.[0]
    if (!file) return
    // 04/12/2026 (item 2 dos riscos): o servidor não dá título como pago
    // quando o arquivo parece incompleto e explica em `avisos`. Se só a trava
    // da metade segurou (`forcavel`), quem importa confirma e reenvia.
    const enviar = async (forcar) => {
      const fd = new FormData()
      fd.append('file', file)
      const r = await api.post(`/titulos/importar${forcar ? '?forcar=true' : ''}`, fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      return r.data
    }
    setLoading(true)
    try {
      let d = await enviar(false)
      if (d.forcavel && confirm(`${d.avisos.join('\n\n')}\n\nOK = o arquivo está completo e esses títulos foram pagos: marcar como PAGO.\nCancelar = deixar todos em aberto.`)) {
        d = await enviar(true)
      }
      const avisos = d.avisos?.length ? ` | ⚠ ${d.avisos.join(' ')}` : ''
      mostrarMsg(`✓ Importado! Novos: ${d.novos} | Atualizados: ${d.atualizados} | Reabertos: ${d.reabertos ?? 0} | Pagos: ${d.pagos}${avisos}`, avisos ? 15000 : 5000)
      refreshCSVDate()
      carregar()
    } catch (e) { mostrarMsg(e.response?.data?.detail || 'Erro ao importar.') }
    finally { setLoading(false); e.target.value = '' }
  }

  async function marcarPagoBatch() {
    if (!selecionados.length) { mostrarMsg('Selecione ao menos um título.'); return }
    if (!confirm(`Marcar ${selecionados.length} título(s) como PAGO?`)) return
    try {
      const r = await api.post('/titulos/pago-batch', { ndocs: selecionados })
      const { sucesso, total, erros: errosLista } = r.data
      const msg = `✓ ${sucesso}/${total} título(s) marcado(s) como pago.`
      if (errosLista?.length > 0) {
        const detalhes = errosLista.slice(0, 3).map(e => `${e.ndoc}: ${e.erro}`).join('; ')
        const resto = errosLista.length > 3 ? ` (+${errosLista.length - 3} outros)` : ''
        mostrarMsg(msg + ` | Erros: ${detalhes}${resto}`, 6000)
      } else {
        mostrarMsg(msg, 4000)
      }
    } catch (e) {
      mostrarMsg(e.response?.data?.detail || 'Erro ao marcar pagamento em lote.', 4000)
    }
    carregar()
  }

  function importarOutlook() {
    abortRef.current?.abort()
    setOutShow(true); setOutL(true); setOutM([]); setOutR(null); setOutP('Conectando ao Outlook...')
    const ctrl = new AbortController(); abortRef.current = ctrl
    const token = localStorage.getItem('oncoprod_token')
    fetch('/api/titulos/importar_outlook?data_base=', {
      method: 'POST', headers: { Authorization: `Bearer ${token}` }, signal: ctrl.signal,
    }).then(async res => {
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
            setOutM(m => [...m, evt.texto]); setOutP(evt.texto)
            if (evt.tipo === 'ok') { setOutR('ok'); setOutP(''); refreshOutlookDate(); carregar() }
            if (evt.tipo === 'erro') { setOutR('erro'); setOutP('') }
            if (evt.tipo === 'fim') { setOutR('ok'); setOutP(''); refreshOutlookDate(); carregar() }
          } catch {}
        }
      }
    }).catch(err => { if (err.name !== 'AbortError') { setOutR('erro'); setOutM(m => [...m, `Erro: ${err.message}`]); setOutP('') } })
    .finally(() => setOutL(false))
  }

  function cancelarOut() { abortRef.current?.abort(); setOutL(false); setOutP('') }

  async function enviarEmailOutlook() {
    if (!selecionados.length) { mostrarMsg('Selecione títulos.'); return }
    if (!confirm(`Abrir rascunho de cobrança no Outlook para ${selecionados.length} título(s)?`)) return
    try {
      const ndocs = naOrdemDaTela(selecionados, rowsOrdenadas, r => r.ndoc)
      const r = await api.post('/titulos/email-send', { ndocs })
      mostrarMsg(`✓ ${r.data.mensagem}`, 4000)
    } catch (e) { mostrarMsg(e.response?.data?.detail || 'Erro ao abrir Outlook.') }
  }

  async function limparTudo() {
    if (!confirm('Apagar TODOS os títulos e o controle de importação?')) return
    try { await api.post('/titulos/limpar_outlook'); mostrarMsg('✓ Títulos apagados.'); carregar() }
    catch (e) { mostrarMsg('Erro: ' + (e.response?.data?.detail || e.message)) }
  }

  const colunas = [
    { key: 'sel', label: '', render: (_, row) => (
      <input type="checkbox" checked={selecionados.includes(row.ndoc)}
        onChange={() => setSelecionados(p => p.includes(row.ndoc) ? p.filter(x => x !== row.ndoc) : [...p, row.ndoc])}
        onClick={e => e.stopPropagation()} className="w-4 h-4 accent-brand-600 cursor-pointer" />
    )},
    { key: 'ndoc', label: 'N° Doc.' },
    { key: 'nome', label: 'Cliente' },
    { key: 'montante', label: 'Montante', render: v => <span className="font-semibold text-gray-800">{fmtBRL(v)}</span> },
    { key: 'venc_liq', label: 'Vencimento' },
    { key: 'texto', label: 'Descrição' },
    { key: 'local', label: 'Cidade' },
    { key: 'empresa', label: 'Esfera' },
    { key: 'status', label: 'Status', render: v => (
      <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${v === 'PAGO' ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'}`}>{v}</span>
    )},
    { key: 'data_pagamento', label: 'DATA DA BAIXA' },
  ]

  return (
    <div className="space-y-4">
      {/* Cards */}
      <div className="flex flex-wrap gap-3">
        <StatCard label="Em Aberto" value={resumo.qtd_abertos} color="text-red-600" />
        <StatCard label="Valor Aberto" value={fmtBRL(resumo.valor_aberto)} color="text-red-700" />
        <StatCard label="Pagos" value={resumo.qtd_pagos} color="text-green-600" />
        <StatCard label="Clientes c/ Pendência" value={resumo.clientes_abertos} color="text-orange-600" />
      </div>

      {/* Filtros rápidos em chips */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-gray-500 mr-1">Exibir:</span>
        {[
          { value: '',           label: '📋 Todos' },
          { value: 'com_perda',  label: '🔴 Com Perda' },
          { value: 'sem_perda',  label: '🟢 Sem Perda' },
        ].map(t => (
          <button key={t.value}
            onClick={() => setExibicaoTitulos(t.value)}
            className={`px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${
              exibicaoTitulos === t.value
                ? 'bg-brand-600 text-white border-brand-600 shadow-sm'
                : 'bg-white text-gray-600 border-gray-200 hover:border-brand-300 hover:text-brand-600'
            }`}>
            {t.label}
          </button>
        ))}
        {exibicaoTitulos && (
          <span className="text-xs text-gray-400 ml-1">({rowsFiltradas.length} de {rows.length})</span>
        )}
      </div>

      {/* Ações */}
      <div className="flex flex-wrap items-center gap-3">
        <select value={statusFiltro} onChange={e => setStatusFiltro(e.target.value)}
          className="border rounded-lg px-3 py-2 text-sm bg-white">
          <option value="ABERTO">Em Aberto</option>
          <option value="PAGO">Pagos</option>
          <option value="TODOS">Todos</option>
        </select>
        <input value={busca} onChange={e => setBusca(e.target.value)} onKeyDown={e => e.key === 'Enter' && carregar()}
          placeholder="Cliente ou N° Doc..." title="Busca por nome do cliente ou pelo N° Doc."
          className="border rounded-lg px-3 py-2 text-sm w-48" />
        <button onClick={carregar} className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-gray-100 hover:bg-gray-200 text-sm font-medium">
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Filtrar
        </button>

        <div className="flex-1" />

        {outlookDisp && (
          <>
            <button onClick={importarOutlook} disabled={outL}
              className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium disabled:opacity-60">
              {outL ? <Loader2 size={14} className="animate-spin" /> : <DownloadCloud size={14} />} Outlook
            </button>
            {dataImportOutlook && (
              <span className="flex items-center gap-1 text-[10px] text-gray-400">
                <Clock size={10} /> Última: {dataImportOutlook}
              </span>
            )}
          </>
        )}
        <input ref={fileRef} type="file" accept=".csv" className="hidden" onChange={importarCSV} />
        <button onClick={() => fileRef.current?.click()}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-medium">
          <Upload size={14} /> CSV
        </button>
        {dataImportCSV && (
          <span className="flex items-center gap-1 text-[10px] text-gray-400">
            <Clock size={10} /> Última: {dataImportCSV}
          </span>
        )}
        <button onClick={marcarPagoBatch} disabled={!selecionados.length}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-green-600 hover:bg-green-700 text-white text-sm font-medium disabled:opacity-40">
          <CheckCircle size={14} /> Pagar ({selecionados.length})
        </button>
        <button onClick={enviarEmailOutlook} disabled={!selecionados.length}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium disabled:opacity-40">
          <Mail size={14} /> Email ({selecionados.length})
        </button>
        <button onClick={() => setRelatorioObsTitulosOpen(true)}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-gray-700 hover:bg-gray-800 text-white text-sm font-medium">
          <FileSpreadsheet size={14} /> Relatório Obs
        </button>
        <button onClick={limparTudo}
          className="flex items-center gap-1.5 px-3 py-2 rounded-lg border border-red-200 text-red-600 hover:bg-red-50 text-sm">
          <Trash2 size={13} /> Limpar
        </button>
      </div>

      {/* Seleção rápida */}
      {rowsFiltradas.length > 0 && (
        <div className="flex items-center gap-4 text-xs text-gray-500">
          <button onClick={() => setSelecionados(rowsOrdenadas.map(r => r.ndoc))} className="hover:text-brand-600 underline">Todos ({rowsFiltradas.length})</button>
          {selecionados.length > 0 && <button onClick={() => setSelecionados([])} className="hover:text-red-600 underline">Limpar</button>}
          {selecionados.length > 0 && <span className="font-medium text-brand-600">{selecionados.length} selecionado(s)</span>}
        </div>
      )}

      {/* Tabela */}
      <div className="bg-white rounded-xl shadow-sm">
        {loading ? (
          <div className="p-8 text-center text-gray-400 text-sm flex items-center justify-center gap-2"><RefreshCw size={16} className="animate-spin" /> Carregando...</div>
        ) : rowsFiltradas.length === 0 ? (
          <div className="p-8 text-center text-gray-400 text-sm">Nenhum título encontrado.</div>
        ) : (
          <div className="overflow-x-auto overflow-y-auto" style={{ maxHeight: 'calc(100vh - 320px)' }}>
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 border-b sticky top-0 z-10">
                <tr>{colunas.map(c => c.key === 'sel'
                  ? <th key={c.key} className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">{c.label}</th>
                  : <ThOrdenavel key={c.key} col={c.key} ordem={ordem} onOrdenar={alternar}
                      className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">{c.label}</ThOrdenavel>)}
                  <th className="px-4 py-3 text-center font-medium text-gray-600 whitespace-nowrap text-[11px] uppercase w-12">OBS</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {rowsOrdenadas.map((row, i) => (
                  <tr key={row.ndoc || i} className={`hover:bg-brand-50 transition-colors ${row.status === 'PAGO' ? 'bg-green-50' : ''}`}>
                    {colunas.map(c => <td key={c.key} className="px-4 py-2.5 text-gray-700 whitespace-nowrap max-w-xs truncate">{c.render ? c.render(row[c.key], row) : row[c.key] ?? ''}</td>)}
                    <td className="px-4 py-2.5 text-center">
                      <button onClick={() => setObsTituloRow(row)}
                        className="inline-flex items-center justify-center w-7 h-7 rounded-full hover:bg-brand-50 text-brand-600 transition"
                        title="Ver/complementar observação">
                        {obsTituloCache[row.ndoc] ? (
                          <MessageSquare size={14} className="fill-brand-200 text-brand-500" />
                        ) : (
                          <MessageSquare size={14} className="text-gray-300 hover:text-brand-400" />
                        )}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {obsTituloRow && (
        <ObsTituloModal
          row={obsTituloRow}
          onSalvar={() => setObsTituloCache(c => ({ ...c, [obsTituloRow.ndoc]: true }))}
          onClose={() => setObsTituloRow(null)}
        />
      )}
      {relatorioObsTitulosOpen && (
        <RelatorioObsTitulosModal onClose={() => setRelatorioObsTitulosOpen(false)} />
      )}

      {outShow && (
        <ProgressModal title="Importar do Outlook (Job Diário)" icon={Inbox} iconColor="text-emerald-600"
          loading={outL} progress={outP} msgs={outM} result={outR}
          onCancel={cancelarOut}
          onClose={() => { setOutShow(false); setOutR(null); setOutM([]) }} />
      )}
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   VISÃO: INADIMPLÊNCIA
   ═══════════════════════════════════════════════════════════════ */

// Célula da coluna "BAIXA (CSV DIÁRIO)" — usada tanto na tabela normal
// quanto na visão compacta. Três estados:
//   1. Baixada agora (data_baixa preenchida) — mostra a data, com ⚠ se
//      estava classificada em perda/recuperação quando baixou.
//   2. Baixa foi desfeita numa reimportação da planilha mensal
//      (baixa_revertida=1) — mostra aviso âmbar em vez de sumir sem
//      explicação, com o documento/data que geraram a baixa original.
//   3. Nunca baixada — traço cinza.
function renderBaixaCsv(v, row) {
  if (v) {
    return (
      <span className="text-blue-600 font-semibold whitespace-nowrap" title={`Documento ${row.baixa_ndoc || ''}`}>
        {v}{String(row.baixa_conferir) === '1' && <span className="ml-1 text-amber-500" title="Estava em perda/recuperação — conferir">⚠</span>}
      </span>
    )
  }
  if (String(row.baixa_revertida) === '1') {
    return (
      <span className="text-amber-600 text-xs font-medium whitespace-nowrap inline-flex items-center gap-1"
        title={`Baixa detectada pelo CSV diário (documento ${row.baixa_revertida_ndoc || '?'}) foi desfeita ao reimportar a planilha em ${row.baixa_revertida_em || '?'} — confira se o título ainda está em aberto de verdade.`}>
        <span className="text-amber-500">⚠</span> revertida
      </span>
    )
  }
  return <span className="text-gray-300">-</span>
}

// Definição das colunas (base fixa + perdas por mês dinâmicas).
// As colunas "PERDA MÊS <mês>" mudam a cada importação (agosto →
// SETEMBRO/OUTUBRO; setembro → OUTUBRO/NOVEMBRO...) e são geradas a partir
// de `mesesPerda` vindo do backend — só aparecem os meses do relatório atual.
function montarColunasInad(mesesPerda) {
  const colPerdaMes = Object.entries(mesesPerda || {}).map(([col, nome]) => ({
    key: col,
    label: `PERDA MÊS ${String(nome).toUpperCase()}`,
    render: v => {
      const n = parseFloat(v)||0
      return n > 0 ? <span className="font-semibold text-amber-600">{fmtBRL(n)}</span> : <span className="text-gray-400">-</span>
    },
  }))
  return [
    // Baixa detectada pelo CSV diário (antes da planilha do mês seguinte).
    // O ⚠ marca a baixa de um título que estava classificado em perda/
    // recuperação — vale, mas pede conferência. Se a linha reaparecer numa
    // reimportação da planilha mensal, a baixa é desfeita automaticamente
    // (relatório oficial manda) — mas fica sinalizada aqui em vez de
    // simplesmente sumir, porque pode ter sido a planilha que estava
    // desatualizada, não o CSV diário que errou.
    { key: 'data_baixa', label: 'BAIXA (CSV DIÁRIO)', render: (v, row) => renderBaixaCsv(v, row) },
    { key: 'loja',            label: 'LOJA' },
    { key: 'cod_sap',         label: 'COD SAP' },
    { key: 'titulo',          label: 'TITULO' },
    { key: 'cod',             label: 'COD.' },
    { key: 'cliente',         label: 'CLIENTE' },
    { key: 'uf',              label: 'UF' },
    { key: 'consultor',       label: 'CONSULTOR' },
    { key: 'regional',        label: 'REGIONAL' },
    { key: 'emissao',         label: 'EMISSÃO' },
    { key: 'vencimento',      label: 'VENCIMENTO' },
    { key: 'valor',           label: 'VALOR',        render: v => <span className="font-semibold text-gray-800">{fmtBRL(parseFloat(v)||0)}</span> },
    { key: 'df_da',           label: 'DF/ DA' },
    { key: 'empenho',         label: 'EMPENHO' },
    { key: 'mes',             label: 'MÊS' },
    { key: 'dias_atraso',     label: 'DIAS EM ATRASO', render: v => (
      <span className={`font-bold ${parseInt(v) > 90 ? 'text-red-600' : parseInt(v) > 30 ? 'text-orange-500' : 'text-gray-700'}`}>{v}</span>
    )},
    { key: 'perda',           label: 'PERDA',        render: v => {
      const n = parseFloat(v)||0; return n > 0 ? <span className="font-bold text-red-600">{fmtBRL(n)}</span> : <span className="text-gray-400">-</span>
    }},
    { key: 'recuperacao',     label: 'RECUPERAÇÃO',  render: v => {
      const n = parseFloat(v)||0; return n > 0 ? <span className="font-bold text-emerald-600">{fmtBRL(n)}</span> : <span className="text-gray-400">-</span>
    }},
    ...colPerdaMes,
    { key: 'perda_recuperacao', label: 'PERDA+RECUPERAÇÃO', render: v => {
      const n = parseFloat(v)||0; return n > 0 ? <span className="font-bold text-purple-600">{fmtBRL(n)}</span> : <span className="text-gray-400">-</span>
    }},
    { key: 'data_pagamento', label: 'DATA DA BAIXA', render: v => v ? <span className="text-blue-600 font-semibold">{v}</span> : null },
  ]
}

// Tipo de cada coluna da Inadimplência para a ordenação (23/11/2026).
// As colunas PERDA MÊS <mês> são dinâmicas: todas numéricas.
const TIPOS_INAD_BASE = {
  data_baixa: 'data', loja: 'texto', cod_sap: 'texto', titulo: 'texto', cod: 'texto',
  cliente: 'texto', uf: 'texto', consultor: 'texto', regional: 'texto',
  emissao: 'data', vencimento: 'data', valor: 'num', df_da: 'texto', empenho: 'texto',
  mes: 'mes', dias_atraso: 'num', perda: 'num', recuperacao: 'num',
  perda_recuperacao: 'num', data_pagamento: 'data',
}
function tiposColunasInad(mesesPerda) {
  const t = { ...TIPOS_INAD_BASE }
  for (const col of Object.keys(mesesPerda || {})) t[col] = 'num'
  return t
}

// Mapeamento dos KPIs para os filtros correspondentes.
// Os cards de mês (Perda (Setembro), Perda (Outubro)...) são gerados a
// partir de `meses_perda` vindo do backend — só aparecem os meses que o
// relatório atual realmente traz (o de agosto traz Setembro e Outubro,
// não Agosto; o de julho traria Agosto). O KPI "Perda (Atual)" é a coluna
// principal PERDA do relatório (a perda do mês de referência).
function montarKpis(mesesPerda) {
  const meses = Object.entries(mesesPerda || {}).map(([col, nome]) => ({
    key: col,
    label: `Perda (${nome})`,
    color: 'text-amber-600',
    filter: col,
  }))
  return [
    { key: 'perda', label: 'Perda (Atual)', color: 'text-red-600', filter: 'perda' },
    { key: 'recuperacao', label: 'Recuperação', color: 'text-emerald-600', filter: 'recuperacao' },
    ...meses,
    { key: 'perda_recuperacao', label: 'Perda+Recup.', color: 'text-purple-600', filter: 'perda_recuperacao' },
    // KPI de títulos pagos entre importações (saiu de julho, não está em agosto)
    { key: 'pagos', label: 'Pagos', color: 'text-blue-600', filter: 'pagos' },
  ]
}

function montarChips(mesesPerda) {
  const meses = Object.entries(mesesPerda || {}).map(([col, nome]) => ({
    value: col,
    label: `🟠 Perda (${nome})`,
    desc: `Perda que entrará em ${nome}`,
  }))
  return [
    { value: '', label: '📊 Todas', desc: 'Todos os registros' },
    { value: 'perda', label: '🔴 Perda', desc: 'Perda > 0 (já venceu)' },
    { value: 'recuperacao', label: '🟢 Recuperação', desc: 'Recuperação > 0 (já foi perda)' },
    ...meses,
    { value: 'perda_recuperacao', label: '🟣 Perda+Recuperação', desc: 'Soma de Perda + Recuperação > 0' },
    { value: 'pagos', label: '🔵 Pagos', desc: 'Títulos pagos entre as importações (saiu da anterior, não está na atual)' },
  ]
}

/* ═══════════════════════════════════════════════════════════════
   RENDER EM LOTES (01/10/2026)
   A Inadimplência tem ~4.250 linhas × ~15 colunas. Renderizar tudo de uma
   vez (e re-renderizar a cada clique de checkbox) travava a tela. Mostra
   os primeiros PASSO_RENDER e o usuário pede mais. Totais/KPIs não mudam:
   vêm do servidor. "Selecionar todos" continua selecionando TODAS as linhas.
   ═══════════════════════════════════════════════════════════════ */
const PASSO_RENDER = 200

function useRenderEmLotes(rows, passo = PASSO_RENDER) {
  const [limite, setLimite] = useState(passo)
  useEffect(() => { setLimite(passo) }, [rows, passo])
  const visiveis = useMemo(() => rows.slice(0, limite), [rows, limite])
  return {
    visiveis,
    restantes: Math.max(0, rows.length - limite),
    mostrarMais: () => setLimite(l => l + passo * 5),
    mostrarTodos: () => setLimite(Number.MAX_SAFE_INTEGER),
  }
}

function BarraMostrarMais({ lote, total }) {
  if (!lote.restantes) return null
  return (
    <div className="flex items-center justify-center gap-4 text-xs text-gray-500 py-2">
      <span>Exibindo {total - lote.restantes} de {total}</span>
      <button onClick={lote.mostrarMais} className="px-3 py-1 rounded-lg border border-gray-300 hover:bg-gray-50 text-brand-600">
        Mostrar mais {Math.min(lote.restantes, PASSO_RENDER * 5)}
      </button>
      <button onClick={lote.mostrarTodos} className="underline hover:text-brand-600" title="Pode ficar lento com milhares de linhas">
        Mostrar todos
      </button>
    </div>
  )
}

function VisaoInadimplencia({ mostrarMsg }) {
  const { consultor: consultorSalvo } = useConsultor()
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(false)
  // Persistidos: a última busca feita continua na tela ao trocar de aba ou
  // logar de novo, igual à Auditoria.
  const [filtros, setFiltros] = usePersistedState('titulos_inad_filtros', { busca: '', consultor: consultorSalvo || '', cliente: '', uf: '' })
  const [hasData, setHasData] = useState(false)
  const [selecionados, setSelecionados] = useState([])
  // Desempenho (01/10/2026): Set para o "está marcado?" (antes includes() no
  // array — com "Selecionar todos" eram milhões de comparações por render) e
  // render em lotes (antes as ~4.250 linhas iam de uma vez para o DOM).
  const selSet = useMemo(() => new Set(selecionados), [selecionados])
  const fileRef = useRef(null)

  // Filtros específicos da Inadimplência
  const [mesFiltro, setMesFiltro] = usePersistedState('titulos_inad_mes', '')
  const [vencimentoFiltro, setVencimentoFiltro] = usePersistedState('titulos_inad_vencimento', '')
  const [empenhoDoc, setEmpenhoDoc] = usePersistedState('titulos_inad_empenho_doc', '')
  const [tipoExibicao, setTipoExibicao] = usePersistedState('titulos_inad_tipo_exibicao', '')
  const [opcoesMes, setOpcoesMes] = useState([])
  const [opcoesVenc, setOpcoesVenc] = useState([])
  const [opcoesConsultor, setOpcoesConsultor] = useState([])
  const [obsInadRow, setObsInadRow] = useState(null)
  const [relatorioObsOpen, setRelatorioObsOpen] = useState(false)
  const [obsCache, setObsCache] = useState({})
  const [notifOpen, setNotifOpen] = useState(false)
  // Totais dos KPIs (base inteira, sem o filtro de tipo) + meses presentes
  const [totais, setTotais] = useState({
    total: 0, perda: 0, recuperacao: 0,
    perda_julho: 0, perda_agosto: 0, perda_setembro: 0, perda_outubro: 0,
    perda_recuperacao: 0, pagos: 0,
  })
  const [mesesPerda, setMesesPerda] = useState({})
  const kpis = useMemo(() => montarKpis(mesesPerda), [mesesPerda])
  const chips = useMemo(() => montarChips(mesesPerda), [mesesPerda])
  const colunasInad = useMemo(() => montarColunasInad(mesesPerda), [mesesPerda])
  const tiposInad = useMemo(() => tiposColunasInad(mesesPerda), [mesesPerda])
  const { ordenadas: rowsOrd, ordem, alternar } = useOrdenacao(rows, tiposInad, 'titulos_inad_ordem')
  const lote = useRenderEmLotes(rowsOrd)

  // Carrega valores distintos para os comboboxes
  useEffect(() => {
    api.get('/titulos/inadimplencia/meses').then(r => {
      if (r.data.valores) setOpcoesMes(r.data.valores.filter(Boolean))
    }).catch(() => {})
    api.get('/titulos/inadimplencia/vencimentos').then(r => {
      if (r.data.valores) setOpcoesVenc(r.data.valores.filter(Boolean))
    }).catch(() => {})
    api.get('/titulos/inadimplencia/consultores').then(r => {
      if (r.data.valores) setOpcoesConsultor(r.data.valores.filter(Boolean))
    }).catch(() => {})
  }, [])

  // Mesma lógica da aba Títulos em Aberto: a observação sobrevive a
  // reimportações (tabela separada de `inadimplencia`), mas o ícone OBS só
  // reflete isso se a gente carregar as chaves já marcadas de uma vez.
  useEffect(() => {
    api.get('/titulos/inadimplencia/observacoes/chaves')
      .then(r => {
        const marcados = {}
        for (const { cod_sap, titulo } of (r.data.chaves || [])) marcados[cod_sap + titulo] = true
        setObsCache(c => ({ ...marcados, ...c }))
      })
      .catch(() => {})
  }, [])

  // tipoOverride: os cliques nos KPIs/chips passam o valor novo direto —
  // sem setTimeout, que usava o estado antigo (stale closure) e fazia o
  // filtro não ser aplicado de forma confiável.
  async function carregar(tipoOverride) {
    setLoading(true)
    try {
      const params = Object.fromEntries(Object.entries(filtros).filter(([, v]) => v))
      if (params.uf) {
        const ufUpper = params.uf.toUpperCase().trim()
        const ufsCons = MAPA_CONSULTORES[ufUpper]
        if (ufsCons) params.uf = ufsCons.join(';')
      }
      if (mesFiltro && mesFiltro !== 'Todos') params.mes_filtro = mesFiltro
      if (vencimentoFiltro && vencimentoFiltro !== 'Todos') params.vencimento_filtro = vencimentoFiltro
      if (empenhoDoc) params.empenho_doc = empenhoDoc
      if (filtros.consultor) params.consultor = filtros.consultor
      const tipo = tipoOverride !== undefined ? tipoOverride : tipoExibicao
      if (tipo) params.tipo_exibicao = tipo

      const r = await api.get('/titulos/inadimplencia', { params })
      const novos = r.data.dados || []
      setRows(novos); setHasData(true); setSelecionados([])
      if (r.data.totais) {
        setTotais(r.data.totais)
      } else {
        // Fallback (resposta antiga sem totais): soma das linhas visíveis
        setTotais({
          total: novos.length,
          perda: novos.reduce((s, x) => s + (parseFloat(x.perda) || 0), 0),
          recuperacao: novos.reduce((s, x) => s + (parseFloat(x.recuperacao) || 0), 0),
          perda_julho: novos.reduce((s, x) => s + (parseFloat(x.perda_julho) || 0), 0),
          perda_agosto: novos.reduce((s, x) => s + (parseFloat(x.perda_agosto) || 0), 0),
          perda_setembro: novos.reduce((s, x) => s + (parseFloat(x.perda_setembro) || 0), 0),
          perda_outubro: novos.reduce((s, x) => s + (parseFloat(x.perda_outubro) || 0), 0),
          perda_recuperacao: novos.reduce((s, x) => s + (parseFloat(x.perda_recuperacao) || 0), 0),
          pagos: novos.filter(x => x.data_pagamento).reduce((s, x) => s + (parseFloat(x.valor) || 0), 0),
        })
      }
      if (r.data.meses_perda) setMesesPerda(r.data.meses_perda)
    } catch { mostrarMsg('Erro ao carregar inadimplência.') }
    finally { setLoading(false) }
  }
  useEffect(() => { carregar() }, [])

  async function importarInad(e) {
    const file = e.target.files?.[0]
    if (!file) return
    const fd = new FormData(); fd.append('file', file)
    setLoading(true)
    try {
      const r = await api.post('/titulos/importar_inadimplencia', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      mostrarMsg(`✓ Inadimplência importada! Base anterior substituída. Total: ${r.data.total} | Vinculados: ${r.data.vinculados} | Pagos: ${r.data.pagos ?? 0}`, 6000)
      api.get('/titulos/inadimplencia/meses').then(r2 => {
        if (r2.data.valores) setOpcoesMes(r2.data.valores.filter(Boolean))
      }).catch(() => {})
      api.get('/titulos/inadimplencia/vencimentos').then(r2 => {
        if (r2.data.valores) setOpcoesVenc(r2.data.valores.filter(Boolean))
      }).catch(() => {})
      api.get('/titulos/inadimplencia/consultores').then(r2 => {
        if (r2.data.valores) setOpcoesConsultor(r2.data.valores.filter(Boolean))
      }).catch(() => {})
      carregar()
    } catch (err) { mostrarMsg(err.response?.data?.detail || 'Erro ao importar inadimplência.') }
    finally { setLoading(false); e.target.value = '' }
  }

  async function gerarEmailInad() {
    if (!selecionados.length) { mostrarMsg('Selecione ao menos um item.'); return }
    const itemsSel = rowsOrd.filter(r => selSet.has(r.cliente + r.titulo))
    try {
      const r = await api.post('/titulos/email-template-inad', { rows: itemsSel })
      const dados = r.data
      await navigator.clipboard.writeText(`Assunto: ${dados.assunto}\n\n${dados.corpo}`)
      mostrarMsg(`✓ Template copiado! ${dados.qtd_titulos} título(s), total ${fmtBRL(dados.total)}`, 6000)
    } catch (e) { mostrarMsg(e.response?.data?.detail || 'Erro ao gerar template.') }
  }

  async function enviarEmailOutlookInad() {
    if (!selecionados.length) { mostrarMsg('Selecione ao menos um item.'); return }
    const itemsSel = rowsOrd.filter(r => selSet.has(r.cliente + r.titulo))
    try {
      const ndocs = itemsSel.map(i => i.ndoc_vinculado).filter(Boolean)
      if (!ndocs.length) { mostrarMsg('Nenhum título vinculado encontrado.'); return }
      const r = await api.post('/titulos/email-send', { ndocs })
      mostrarMsg(`✓ ${r.data.mensagem}`, 4000)
    } catch (e) { mostrarMsg(e.response?.data?.detail || 'Erro ao abrir Outlook.') }
  }

  return (
    <div className="space-y-4">
      {/* Cards de totais — clicáveis para filtrar.
          Os valores vêm do backend sobre a base inteira (sem o filtro de
          tipo ativo) — clicar num KPI não muda os valores dos outros. */}
      {hasData && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
          {kpis.map(kpi => (
            <StatCard key={kpi.key}
              label={kpi.label}
              value={fmtBRL(totais[kpi.key] ?? 0)}
              color={kpi.color}
              active={tipoExibicao === kpi.filter}
              onClick={() => {
                const novo = tipoExibicao === kpi.filter ? '' : kpi.filter
                setTipoExibicao(novo)
                carregar(novo)
              }}
            />
          ))}
        </div>
      )}

      {/* Filtros tipo exibição — chips */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-gray-500 mr-1">Exibir:</span>
        {chips.map(t => (
          <button key={t.value}
            onClick={() => { setTipoExibicao(t.value); carregar(t.value) }}
            className={`px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${
              tipoExibicao === t.value
                ? 'bg-brand-600 text-white border-brand-600 shadow-sm'
                : 'bg-white text-gray-600 border-gray-200 hover:border-brand-300 hover:text-brand-600'
            }`}
            title={t.desc}>
            {t.label}
          </button>
        ))}
      </div>

      {/* Filtros padrão do sistema */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 space-y-3">
        {/* Linha 1: busca, consultor, UF, cliente */}
        <div className="flex flex-wrap items-center gap-3">
          <input value={filtros.busca} onChange={e => setFiltros(f => ({ ...f, busca: e.target.value }))}
            placeholder="Buscar..." className="border rounded-lg px-3 py-2 text-sm w-44" />
          <select value={filtros.consultor} onChange={e => setFiltros(f => ({ ...f, consultor: e.target.value }))}
            className="border rounded-lg px-3 py-2 text-sm bg-white w-44">
            <option value="">Consultor: Todos</option>
            {opcoesConsultor.map(n => <option key={n} value={n}>{n}</option>)}
          </select>
          <input value={filtros.uf} onChange={e => setFiltros(f => ({ ...f, uf: e.target.value }))}
            placeholder="UF" className="border rounded-lg px-3 py-2 text-sm w-24" />
          <input value={filtros.cliente} onChange={e => setFiltros(f => ({ ...f, cliente: e.target.value }))}
            placeholder="Cliente..." className="border rounded-lg px-3 py-2 text-sm w-44" />
          <input value={empenhoDoc} onChange={e => setEmpenhoDoc(e.target.value)}
            placeholder="Empenho/Título" title="Busca pelo Empenho ou pelo Título."
            className="border rounded-lg px-3 py-2 text-sm w-32" />
          <button onClick={carregar} className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-gray-100 hover:bg-gray-200 text-sm font-medium">
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Filtrar
          </button>
        </div>
        {/* Linha 2: Mês, Vencimento */}
        <div className="flex flex-wrap items-center gap-3">
          <label className="text-xs font-medium text-gray-500">Mês:</label>
          <select value={mesFiltro} onChange={e => setMesFiltro(e.target.value)}
            className="border rounded-lg px-3 py-2 text-sm bg-white w-32">
            <option value="">Todos</option>
            {opcoesMes.map(v => <option key={v} value={v}>{v}</option>)}
          </select>
          <label className="text-xs font-medium text-gray-500 ml-1">Vencimento:</label>
          <select value={vencimentoFiltro} onChange={e => setVencimentoFiltro(e.target.value)}
            className="border rounded-lg px-3 py-2 text-sm bg-white w-40">
            <option value="">Todos</option>
            {opcoesVenc.map(v => <option key={v} value={v}>{v}</option>)}
          </select>
        </div>
      </div>

      {/* Botões de ação */}
      <div className="flex flex-wrap items-center gap-3">
        <button onClick={gerarEmailInad} disabled={!selecionados.length}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium disabled:opacity-40">
          <Mail size={14} /> Copiar ({selecionados.length})
        </button>
        <button onClick={enviarEmailOutlookInad} disabled={!selecionados.length}
          className="flex items-center gap-1.5 px-3 py-2 rounded-lg border border-brand-200 text-brand-600 hover:bg-brand-50 text-sm disabled:opacity-40">
          <Mail size={13} /> Email Outlook
        </button>
        <button onClick={() => setNotifOpen(true)} disabled={!selecionados.length}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-red-600 hover:bg-red-700 text-white text-sm font-medium disabled:opacity-40">
          <Scale size={14} /> Notificação Extrajudicial
        </button>
        <button onClick={() => setRelatorioObsOpen(true)}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-gray-700 hover:bg-gray-800 text-white text-sm font-medium">
          <FileSpreadsheet size={14} /> Relatório Obs
        </button>
        <div className="flex-1" />
        <input ref={fileRef} type="file" accept=".xlsx,.xls" className="hidden" onChange={importarInad} />
        <button onClick={() => fileRef.current?.click()}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-medium">
          <Upload size={14} /> Importar Inadimplência
        </button>
      </div>

      {/* Tabela */}
      {!hasData && !loading && (
        <div className="bg-white rounded-xl shadow-sm p-8 text-center text-gray-400 text-sm">
          Importe um arquivo de inadimplência (.xlsx) para começar.
        </div>
      )}
      {loading && <div className="p-8 text-center text-gray-400 text-sm flex items-center justify-center gap-2"><RefreshCw size={16} className="animate-spin" /> Carregando...</div>}
      {hasData && !loading && rows.length === 0 && (
        <div className="bg-white rounded-xl shadow-sm p-8 text-center text-gray-400 text-sm">Nenhum registro encontrado.</div>
      )}

      {rows.length > 0 && (
        <>
          <div className="flex items-center gap-4 text-xs text-gray-500">
            <span className="font-medium">{rows.length} registro(s)</span>
            <button onClick={() => setSelecionados(rowsOrd.map(r => r.cliente + r.titulo))} className="hover:text-brand-600 underline">Selecionar todos</button>
            {selecionados.length > 0 && <button onClick={() => setSelecionados([])} className="hover:text-red-600 underline">Limpar</button>}
            {selecionados.length > 0 && <span className="font-medium text-brand-600">{selecionados.length} selecionado(s)</span>}
          </div>
          <div className="bg-white rounded-xl shadow-sm overflow-x-auto overflow-y-auto" style={{ maxHeight: 'calc(100vh - 320px)' }}>
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 border-b sticky top-0 z-10">
                <tr>
                  <th className="px-4 py-3 w-10">
                    <input type="checkbox" onChange={e => setSelecionados(e.target.checked ? rowsOrd.map(r => r.cliente + r.titulo) : [])}
                      className="w-4 h-4 accent-brand-600 cursor-pointer" />
                  </th>
                  <th className="px-4 py-3 text-center font-medium text-gray-600 whitespace-nowrap text-[11px] uppercase tracking-wider w-12">OBS</th>
                  {colunasInad.map(c => (
                    <ThOrdenavel key={c.key} col={c.key} ordem={ordem} onOrdenar={alternar}
                      className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap text-[11px] uppercase tracking-wider">
                      {c.label}
                    </ThOrdenavel>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {lote.visiveis.map((row, i) => {
                  const key = row.cliente + row.titulo
                  const temPerda = parseFloat(row.perda) > 0
                  const temRecuperacao = parseFloat(row.recuperacao) > 0
                  return (
                    <tr key={key || i} className={`hover:bg-brand-50 transition-colors ${temPerda ? 'bg-red-50/30' : temRecuperacao ? 'bg-emerald-50/30' : ''}`}>
                      <td className="px-4 py-2.5">
                        <input type="checkbox" checked={selSet.has(key)}
                          onChange={() => setSelecionados(p => p.includes(key) ? p.filter(x => x !== key) : [...p, key])}
                          className="w-4 h-4 accent-brand-600 cursor-pointer" />
                      </td>
                      <td className="px-4 py-2.5 text-center">
                        <button onClick={() => setObsInadRow(row)}
                          className="inline-flex items-center justify-center w-7 h-7 rounded-full hover:bg-brand-50 text-brand-600 transition"
                          title="Ver/complementar observação">
                          {obsCache[row.cod_sap + row.titulo] ? (
                            <MessageSquare size={14} className="fill-brand-200 text-brand-500" />
                          ) : (
                            <MessageSquare size={14} className="text-gray-300 hover:text-brand-400" />
                          )}
                        </button>
                      </td>
                      {colunasInad.map(c => (
                        <td key={c.key} className="px-4 py-2.5 text-gray-700 whitespace-nowrap max-w-[200px] truncate text-xs" title={String(row[c.key] ?? '')}>
                          {c.render ? c.render(row[c.key], row) : row[c.key] ?? ''}
                        </td>
                      ))}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <BarraMostrarMais lote={lote} total={rows.length} />
        </>
      )}

      {/* Modais */}
      {obsInadRow && (
        <ObsInadModal
          row={obsInadRow}
          onSalvar={() => {
            setObsCache(c => ({ ...c, [obsInadRow.cod_sap + obsInadRow.titulo]: true }))
          }}
          onClose={() => setObsInadRow(null)}
        />
      )}
      {relatorioObsOpen && (
        <RelatorioObsInadModal onClose={() => setRelatorioObsOpen(false)} />
      )}
      {notifOpen && (
        <NotificacaoModal
          rows={rowsOrd.filter(r => selSet.has(r.cliente + r.titulo))}
          onClose={() => setNotifOpen(false)}
          mostrarMsg={mostrarMsg}
        />
      )}
    </div>
  )
}

/* ═══════════════════════════════════════════════════════════════
   VISÃO: RISCO 90 DIAS
   Contagem regressiva até o título virar perda. Os dias são
   recalculados pelo vencimento a cada consulta (a coluna
   DIAS EM ATRASO da planilha congela na data da importação).
   ═══════════════════════════════════════════════════════════════ */

// Ordem = urgência. É a ordem em que os cards aparecem.
const ZONAS_RISCO = [
  { key: 'critico',     label: 'Crítico (61-89d)',  color: 'text-red-600',     linha: 'bg-red-50/40' },
  { key: 'atencao',     label: 'Atenção (31-60d)',  color: 'text-amber-600',   linha: 'bg-amber-50/40' },
  { key: 'recente',     label: 'Recente (1-30d)',   color: 'text-yellow-600',  linha: '' },
  { key: 'a_vencer',    label: 'A vencer',          color: 'text-blue-600',    linha: '' },
  { key: 'perda',       label: 'Em perda',          color: 'text-gray-700',    linha: 'bg-gray-100/60' },
  { key: 'recuperacao', label: 'Em recuperação',    color: 'text-emerald-600', linha: 'bg-emerald-50/40' },
  { key: 'baixado',     label: 'Baixado',           color: 'text-blue-600',    linha: 'bg-blue-50/40' },
]

function BadgePrazo({ dias, zona }) {
  if (zona === 'baixado') return <span className="px-2 py-0.5 rounded-full bg-blue-100 text-blue-700 text-[11px] font-semibold">Baixado</span>
  if (zona === 'perda') return <span className="px-2 py-0.5 rounded-full bg-gray-200 text-gray-700 text-[11px] font-semibold">Virou perda</span>
  if (zona === 'recuperacao') return <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700 text-[11px] font-semibold">Recuperação</span>
  const n = parseInt(dias, 10)
  if (isNaN(n)) return <span className="text-gray-400 text-xs">—</span>
  const cls = n <= 15 ? 'bg-red-100 text-red-700'
    : n <= 30 ? 'bg-amber-100 text-amber-700'
      : n <= 60 ? 'bg-yellow-100 text-yellow-700'
        : 'bg-blue-100 text-blue-700'
  return <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold whitespace-nowrap ${cls}`}>{n} dias</span>
}

// Cabeçalho da tabela de risco: [rótulo, campo da linha] — o campo é o que ordena.
const COLUNAS_RISCO = [
  ['Prazo', 'dias_para_perda'], ['Situação', 'zona_label'], ['Título', 'titulo'],
  ['Cliente', 'cliente'], ['UF', 'uf'], ['Consultor', 'consultor'],
  ['Vencimento', 'vencimento'], ['Atraso', 'dias_atraso_calc'], ['Valor', 'valor'],
  ['DATA DA BAIXA', 'data_baixa'], ['Empenho', 'empenho'],
]
const TIPOS_RISCO = {
  dias_para_perda: 'num', zona_label: 'texto', titulo: 'texto', cliente: 'texto',
  uf: 'texto', consultor: 'texto', vencimento: 'data', dias_atraso_calc: 'num',
  valor: 'num', data_baixa: 'data', empenho: 'texto',
}

function VisaoRisco({ mostrarMsg }) {
  const { consultor: consultorSalvo } = useConsultor()
  const [rows, setRows] = useState([])
  const [resumo, setResumo] = useState(null)
  const [loading, setLoading] = useState(false)
  const [carregou, setCarregou] = useState(false)
  // Persistidos: a última busca feita continua na tela ao trocar de aba ou
  // logar de novo, igual à Auditoria.
  const [filtros, setFiltros] = usePersistedState('titulos_risco_filtros', { busca: '', consultor: consultorSalvo || '', cliente: '', uf: '' })
  const [zona, setZona] = usePersistedState('titulos_risco_zona', '')
  const [opcoesConsultor, setOpcoesConsultor] = useState([])
  const [selecionados, setSelecionados] = useState([])
  // Desempenho (01/10/2026): Set para o "está marcado?" (antes includes() no
  // array — com "Selecionar todos" eram milhões de comparações por render) e
  // render em lotes (antes as ~4.250 linhas iam de uma vez para o DOM).
  const selSet = useMemo(() => new Set(selecionados), [selecionados])
  const { ordenadas: rowsOrd, ordem, alternar } = useOrdenacao(rows, TIPOS_RISCO, 'titulos_risco_ordem')
  const lote = useRenderEmLotes(rowsOrd)
  const [obsInadRow, setObsInadRow] = useState(null)
  const [obsCache, setObsCache] = useState({})
  const [notifOpen, setNotifOpen] = useState(false)

  useEffect(() => {
    api.get('/titulos/inadimplencia/consultores')
      .then(r => setOpcoesConsultor(r.data?.valores || []))
      .catch(() => setOpcoesConsultor([]))
  }, [])

  // Mesma lógica das outras visões: a observação sobrevive a reimportações,
  // mas o ícone OBS só reflete isso se carregarmos as chaves já marcadas.
  useEffect(() => {
    api.get('/titulos/inadimplencia/observacoes/chaves')
      .then(r => {
        const marcados = {}
        for (const { cod_sap, titulo } of (r.data.chaves || [])) marcados[cod_sap + titulo] = true
        setObsCache(c => ({ ...marcados, ...c }))
      })
      .catch(() => {})
  }, [])

  const carregar = useCallback(async (zonaOverride) => {
    setLoading(true)
    try {
      const params = {}
      if (filtros.busca) params.busca = filtros.busca
      if (filtros.consultor) params.consultor = filtros.consultor
      if (filtros.cliente) params.cliente = filtros.cliente
      if (filtros.uf) params.uf = filtros.uf
      const z = zonaOverride !== undefined ? zonaOverride : zona
      if (z) params.zona = z
      const r = await api.get('/titulos/inadimplencia/risco', { params })
      setRows(r.data?.dados || [])
      setResumo(r.data?.resumo || null)
      setCarregou(true)
    } catch (e) {
      mostrarMsg('Erro ao carregar painel de risco.')
      setRows([]); setResumo(null)
    } finally {
      setLoading(false)
    }
  }, [filtros, zona, mostrarMsg])

  useEffect(() => { carregar() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function clicarZona(z) {
    const nova = zona === z ? '' : z
    setZona(nova)
    setSelecionados([])
    carregar(nova)
  }

  async function gerarEmailRisco() {
    const sel = rowsOrd.filter(r => selSet.has(r.cod_sap + r.titulo))
    if (!sel.length) return mostrarMsg('Selecione ao menos um título.')
    try {
      const r = await api.post('/titulos/email-template-inad', { rows: sel })
      await navigator.clipboard.writeText(`${r.data.assunto}\n\n${r.data.corpo}`)
      mostrarMsg('Email copiado para a área de transferência.')
    } catch (e) {
      mostrarMsg(e.response?.data?.detail || 'Erro ao gerar email.')
    }
  }

  const temDados = carregou && (rows.length > 0 || (resumo?.total ?? 0) > 0)

  return (
    <div className="space-y-4">
      {/* Cards por zona */}
      {resumo && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-3">
            {ZONAS_RISCO.map(z => (
              <StatCard key={z.key}
                label={z.label}
                value={fmtBRL(resumo.zonas?.[z.key]?.valor ?? 0)}
                color={z.color}
                active={zona === z.key}
                onClick={() => clicarZona(z.key)}
              />
            ))}
          </div>
          {/* Destaque: o que ainda dá para salvar e o que está prestes a cair */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
              <p className="text-xs text-gray-500 uppercase tracking-wide">Total em risco (ainda dá para agir)</p>
              <p className="text-2xl font-bold mt-1 text-brand-600">{fmtBRL(resumo.valor_em_risco ?? 0)}</p>
              <p className="text-xs text-gray-400 mt-0.5">{resumo.qtd_em_risco ?? 0} título(s) ainda dentro dos {resumo.dias_limite ?? 90} dias</p>
            </div>
            <div className="bg-white rounded-xl shadow-sm border border-red-200 p-4">
              <p className="text-xs text-red-500 uppercase tracking-wide font-medium">⚠ Vira perda neste ciclo</p>
              <p className="text-2xl font-bold mt-1 text-red-600">{fmtBRL(resumo.valor_critico ?? 0)}</p>
              <p className="text-xs text-gray-400 mt-0.5">{resumo.qtd_critico ?? 0} título(s) entre 61 e 89 dias de atraso</p>
            </div>
          </div>
        </>
      )}

      {/* Filtros */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 space-y-3">
        <div className="flex flex-wrap gap-2 items-center">
          <input value={filtros.busca} onChange={e => setFiltros(f => ({ ...f, busca: e.target.value }))}
            onKeyDown={e => e.key === 'Enter' && carregar()}
            placeholder="Buscar..." className="border rounded-lg px-3 py-1.5 text-sm w-52" />
          <select value={filtros.consultor} onChange={e => setFiltros(f => ({ ...f, consultor: e.target.value }))}
            className="border rounded-lg px-3 py-1.5 text-sm">
            <option value="">Consultor: Todos</option>
            {opcoesConsultor.map(n => <option key={n} value={n}>{n}</option>)}
          </select>
          <input value={filtros.uf} onChange={e => setFiltros(f => ({ ...f, uf: e.target.value }))}
            onKeyDown={e => e.key === 'Enter' && carregar()}
            placeholder="UF" className="border rounded-lg px-3 py-1.5 text-sm w-24" />
          <input value={filtros.cliente} onChange={e => setFiltros(f => ({ ...f, cliente: e.target.value }))}
            onKeyDown={e => e.key === 'Enter' && carregar()}
            placeholder="Cliente..." className="border rounded-lg px-3 py-1.5 text-sm w-52" />
          <button onClick={() => carregar()}
            className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-gray-100 hover:bg-gray-200 text-sm">
            <RefreshCw size={13} /> Filtrar
          </button>
          {zona && (
            <button onClick={() => clicarZona(zona)}
              className="px-3 py-1.5 rounded-lg border border-brand-200 text-brand-600 hover:bg-brand-50 text-xs">
              Limpar zona
            </button>
          )}
        </div>
        <div className="flex flex-wrap gap-2 items-center">
          <button onClick={gerarEmailRisco} disabled={!selecionados.length}
            className="flex items-center gap-1.5 px-3 py-2 rounded-lg border border-brand-200 text-brand-600 hover:bg-brand-50 text-sm disabled:opacity-40">
            <Mail size={13} /> Copiar cobrança ({selecionados.length})
          </button>
          <button onClick={() => setNotifOpen(true)} disabled={!selecionados.length}
            className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-red-600 hover:bg-red-700 text-white text-sm font-medium disabled:opacity-40">
            <Scale size={13} /> Notificação Extrajudicial
          </button>
        </div>
      </div>

      {/* Tabela */}
      {loading && (
        <div className="p-8 text-center text-gray-400 text-sm flex items-center justify-center gap-2">
          <RefreshCw size={16} className="animate-spin" /> Carregando...
        </div>
      )}
      {!loading && !temDados && (
        <div className="bg-white rounded-xl shadow-sm p-8 text-center text-gray-400 text-sm">
          Importe um arquivo de inadimplência (.xlsx) na visão Inadimplência para alimentar este painel.
        </div>
      )}
      {!loading && temDados && rows.length === 0 && (
        <div className="bg-white rounded-xl shadow-sm p-8 text-center text-gray-400 text-sm">Nenhum título nesta zona.</div>
      )}

      {!loading && rows.length > 0 && (
        <>
          <div className="flex items-center gap-4 text-xs text-gray-500">
            <span className="font-medium">{rows.length} título(s)</span>
            <button onClick={() => setSelecionados(rowsOrd.map(r => r.cod_sap + r.titulo))} className="hover:text-brand-600 underline">Selecionar todos</button>
            {selecionados.length > 0 && <button onClick={() => setSelecionados([])} className="hover:text-red-600 underline">Limpar</button>}
          </div>
          <div className="bg-white rounded-xl shadow-sm overflow-x-auto overflow-y-auto" style={{ maxHeight: 'calc(100vh - 420px)' }}>
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 border-b sticky top-0 z-10">
                <tr>
                  <th className="px-4 py-3 w-10"></th>
                  <th className="px-4 py-3 text-center font-medium text-gray-600 text-[11px] uppercase tracking-wider w-12">OBS</th>
                  {COLUNAS_RISCO.map(([h, col]) => (
                    <ThOrdenavel key={h} col={col} ordem={ordem} onOrdenar={alternar}
                      className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap text-[11px] uppercase tracking-wider">{h}</ThOrdenavel>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {lote.visiveis.map((row, i) => {
                  const key = row.cod_sap + row.titulo
                  const cfg = ZONAS_RISCO.find(z => z.key === row.zona)
                  return (
                    <tr key={key || i} className={`hover:bg-brand-50 transition-colors ${cfg?.linha || ''}`}>
                      <td className="px-4 py-2.5">
                        <input type="checkbox" checked={selSet.has(key)}
                          onChange={() => setSelecionados(p => p.includes(key) ? p.filter(x => x !== key) : [...p, key])}
                          className="w-4 h-4 accent-brand-600 cursor-pointer" />
                      </td>
                      <td className="px-4 py-2.5 text-center">
                        <button onClick={() => setObsInadRow(row)}
                          className="inline-flex items-center justify-center w-7 h-7 rounded-full hover:bg-brand-50 text-brand-600 transition"
                          title="Ver/complementar observação">
                          <MessageSquare size={14} className={obsCache[key] ? 'fill-brand-200 text-brand-500' : 'text-gray-300 hover:text-brand-400'} />
                        </button>
                      </td>
                      <td className="px-4 py-2.5"><BadgePrazo dias={row.dias_para_perda} zona={row.zona} /></td>
                      <td className="px-4 py-2.5 text-xs text-gray-600 whitespace-nowrap">{row.zona_label}</td>
                      <td className="px-4 py-2.5 text-xs text-gray-700 whitespace-nowrap">{row.titulo}</td>
                      <td className="px-4 py-2.5 text-xs text-gray-700 max-w-[220px] truncate" title={row.cliente}>{row.cliente}</td>
                      <td className="px-4 py-2.5 text-xs text-gray-700">{row.uf}</td>
                      <td className="px-4 py-2.5 text-xs text-gray-700 max-w-[160px] truncate" title={row.consultor}>{row.consultor}</td>
                      <td className="px-4 py-2.5 text-xs text-gray-700 whitespace-nowrap">{row.vencimento}</td>
                      <td className="px-4 py-2.5 text-xs text-gray-500 whitespace-nowrap">{row.dias_atraso_calc}d</td>
                      <td className="px-4 py-2.5 text-xs font-medium text-gray-800 whitespace-nowrap">{fmtBRL(parseFloat(row.valor) || 0)}</td>
                      <td className="px-4 py-2.5 text-xs whitespace-nowrap">
                        {renderBaixaCsv(row.data_baixa, row)}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-gray-500 max-w-[160px] truncate" title={row.empenho}>{row.empenho}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <BarraMostrarMais lote={lote} total={rows.length} />
        </>
      )}

      {obsInadRow && (
        <ObsInadModal
          row={obsInadRow}
          onSalvar={() => setObsCache(c => ({ ...c, [obsInadRow.cod_sap + obsInadRow.titulo]: true }))}
          onClose={() => setObsInadRow(null)}
        />
      )}
      {notifOpen && (
        <NotificacaoModal
          rows={rowsOrd.filter(r => selSet.has(r.cod_sap + r.titulo))}
          onClose={() => setNotifOpen(false)}
          mostrarMsg={mostrarMsg}
        />
      )}
    </div>
  )
}
