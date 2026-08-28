import { useEffect, useState, useCallback } from 'react'
import api from '../api/client'
import { Plus, RefreshCw, AlertTriangle, Warehouse, Users2 } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'

const UFS_BR = [
  'AC','AL','AM','AP','BA','CE','DF','ES','GO','MA','MG','MS','MT',
  'PA','PB','PE','PI','PR','RJ','RN','RO','RR','RS','SC','SE','SP','TO',
]

// ─── Mini-tabela com formulário embutido ─────────────────────────────────────
function TabelaComForm({ titulo, icon: Icon, color, colunas, rows, total, loading, onRefresh,
  formulario, onSalvar, saving, erro, sucesso, isAdmin }) {

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <div className="flex items-center gap-3">
          <div className={`p-2 rounded-lg ${color}`}><Icon size={18} className="text-white" /></div>
          <div>
            <p className="font-semibold text-gray-700">{titulo}</p>
            <p className="text-xs text-gray-400">{total} registros</p>
          </div>
        </div>
        <button onClick={onRefresh} disabled={loading}
          className="flex items-center gap-1 px-3 py-1.5 border border-gray-300 rounded-lg text-sm hover:bg-gray-50 disabled:opacity-50">
          <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
          Atualizar
        </button>
      </div>

      {/* Formulário admin */}
      {isAdmin && (
        <div className="px-5 py-4 border-b bg-gray-50">
          {formulario}
          {erro   && <p className="mt-2 text-xs text-red-600">{erro}</p>}
          {sucesso && <p className="mt-2 text-xs text-emerald-600">{sucesso}</p>}
        </div>
      )}

      {/* Tabela */}
      {loading ? (
        <div className="p-6 text-center text-gray-400 text-sm">Carregando…</div>
      ) : rows.length === 0 ? (
        <div className="p-6 text-center text-gray-400 text-sm">Nenhum registro encontrado.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-gray-50 border-b">
              <tr>
                {colunas.map(c => (
                  <th key={c} className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">{c}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {rows.map((r, i) => (
                <tr key={i} className="hover:bg-gray-50">
                  {colunas.map(c => (
                    <td key={c} className="px-4 py-2.5 text-gray-700 whitespace-nowrap max-w-xs truncate" title={String(r[c] ?? '')}>
                      {r[c] ?? '—'}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ─── Página ───────────────────────────────────────────────────────────────────
export default function AjustesPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'

  // --- Estoque state ---
  const [estoqueRows, setEstoqueRows]   = useState([])
  const [estoqueTotal, setEstoqueTotal] = useState(0)
  const [estoqueLoading, setEstoqueL]   = useState(false)
  const [estoqueForm, setEstoqueForm]   = useState({ produto: '', laboratorio: '', cliente: '', quantidade: '' })
  const [estoqueSaving, setEstoqueSaving] = useState(false)
  const [estoqueErro, setEstoqueErro]   = useState('')
  const [estoqueSucesso, setEstoqueSucesso] = useState('')

  // --- Pacientes state ---
  const [pacRows, setPacRows]     = useState([])
  const [pacTotal, setPacTotal]   = useState(0)
  const [pacLoading, setPacL]     = useState(false)
  const [pacForm, setPacForm]     = useState({ produto: '', laboratorio: '', cliente: '', uf: '', qtd_pacientes: '' })
  const [pacSaving, setPacSaving] = useState(false)
  const [pacErro, setPacErro]     = useState('')
  const [pacSucesso, setPacSucesso] = useState('')

  function setEF(k, v) { setEstoqueForm(f => ({ ...f, [k]: v })) }
  function setPF(k, v) { setPacForm(f => ({ ...f, [k]: v })) }

  // --- Carregamentos ---
  const carregarEstoque = useCallback(() => {
    setEstoqueL(true)
    api.get('/ajustes/estoque')
      .then(r => { setEstoqueRows(r.data.dados ?? []); setEstoqueTotal(r.data.total ?? 0) })
      .catch(() => {})
      .finally(() => setEstoqueL(false))
  }, [])

  const carregarPacientes = useCallback(() => {
    setPacL(true)
    api.get('/ajustes/pacientes')
      .then(r => { setPacRows(r.data.dados ?? []); setPacTotal(r.data.total ?? 0) })
      .catch(() => {})
      .finally(() => setPacL(false))
  }, [])

  useEffect(() => { carregarEstoque(); carregarPacientes() }, [])

  // --- Submits ---
  async function salvarEstoque(e) {
    e.preventDefault()
    const { produto, laboratorio, cliente, quantidade } = estoqueForm
    if (!produto || !laboratorio || quantidade === '') { setEstoqueErro('Produto, laboratório e quantidade são obrigatórios.'); return }
    setEstoqueSaving(true); setEstoqueErro(''); setEstoqueSucesso('')
    try {
      await api.post('/ajustes/estoque', { produto, laboratorio, cliente, quantidade: parseFloat(quantidade) })
      setEstoqueSucesso('Ajuste salvo com sucesso.')
      setEstoqueForm({ produto: '', laboratorio: '', cliente: '', quantidade: '' })
      carregarEstoque()
    } catch (err) {
      setEstoqueErro(err.response?.data?.detail || String(err))
    } finally {
      setEstoqueSaving(false)
    }
  }

  async function salvarPacientes(e) {
    e.preventDefault()
    const { produto, laboratorio, cliente, uf, qtd_pacientes } = pacForm
    if (!produto || !laboratorio || qtd_pacientes === '') { setPacErro('Produto, laboratório e Nº Pacientes são obrigatórios.'); return }
    setPacSaving(true); setPacErro(''); setPacSucesso('')
    try {
      await api.post('/ajustes/pacientes', { produto, laboratorio, cliente, uf, qtd_pacientes: parseInt(qtd_pacientes) })
      setPacSucesso('Nº Pacientes salvo.')
      setPacForm({ produto: '', laboratorio: '', cliente: '', uf: '', qtd_pacientes: '' })
      carregarPacientes()
    } catch (err) {
      setPacErro(err.response?.data?.detail || String(err))
    } finally {
      setPacSaving(false)
    }
  }

  // --- Colunas ---
  const estoqueColsBase = ['produto','laboratorio','cliente','quantidade_real','data_ajuste']
  const estoqueCols = estoqueRows.length > 0
    ? estoqueColsBase.filter(c => estoqueRows[0][c] !== undefined)
    : estoqueColsBase

  const pacColsBase = ['produto','laboratorio','cliente','uf','qtd_pacientes']
  const pacCols = pacRows.length > 0
    ? pacColsBase.filter(c => pacRows[0][c] !== undefined)
    : pacColsBase

  return (
    <div className="p-8 space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Ajustes Operacionais</h1>
        <p className="text-gray-500 text-sm mt-1">Estoque manual e Nº Pacientes por produto/laboratório</p>
      </div>

      {!isAdmin && (
        <div className="flex items-start gap-3 bg-amber-50 border border-amber-200 rounded-xl p-4 text-sm text-amber-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
          <p>Você está no modo leitura. Apenas administradores podem adicionar ou editar registros.</p>
        </div>
      )}

      {/* Ajuste de Estoque */}
      <TabelaComForm
        titulo="Ajuste de Estoque Manual"
        icon={Warehouse}
        color="bg-brand-600"
        colunas={estoqueCols}
        rows={estoqueRows}
        total={estoqueTotal}
        loading={estoqueLoading}
        onRefresh={carregarEstoque}
        isAdmin={isAdmin}
        saving={estoqueSaving}
        erro={estoqueErro}
        sucesso={estoqueSucesso}
        formulario={
          <form onSubmit={salvarEstoque}>
            <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">Novo ajuste</p>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {[
                { key: 'produto',     label: 'Produto *',     ph: 'Nome exato…' },
                { key: 'laboratorio', label: 'Laboratório *', ph: 'Nome exato…' },
                { key: 'cliente',     label: 'Cliente',       ph: 'Opcional…'   },
              ].map(({ key, label, ph }) => (
                <div key={key}>
                  <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase">{label}</label>
                  <input value={estoqueForm[key]} onChange={e => setEF(key, e.target.value)} placeholder={ph}
                    className="w-full border border-gray-300 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
                </div>
              ))}
              <div>
                <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase">Quantidade *</label>
                <input type="number" step="any" value={estoqueForm.quantidade} onChange={e => setEF('quantidade', e.target.value)} placeholder="Ex: 120"
                  className="w-full border border-gray-300 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
              </div>
            </div>
            <button type="submit" disabled={estoqueSaving}
              className="mt-3 flex items-center gap-2 px-4 py-1.5 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
              <Plus size={14} />
              {estoqueSaving ? 'Salvando…' : 'Salvar Ajuste'}
            </button>
          </form>
        }
      />

      {/* Nº Pacientes */}
      <TabelaComForm
        titulo="Nº Pacientes por Produto/Cliente"
        icon={Users2}
        color="bg-violet-500"
        colunas={pacCols}
        rows={pacRows}
        total={pacTotal}
        loading={pacLoading}
        onRefresh={carregarPacientes}
        isAdmin={isAdmin}
        saving={pacSaving}
        erro={pacErro}
        sucesso={pacSucesso}
        formulario={
          <form onSubmit={salvarPacientes}>
            <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">Adicionar / atualizar</p>
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
              {[
                { key: 'produto',     label: 'Produto *',     ph: 'Nome exato…' },
                { key: 'laboratorio', label: 'Laboratório *', ph: 'Nome exato…' },
                { key: 'cliente',     label: 'Cliente',       ph: 'Opcional…'   },
              ].map(({ key, label, ph }) => (
                <div key={key}>
                  <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase">{label}</label>
                  <input value={pacForm[key]} onChange={e => setPF(key, e.target.value)} placeholder={ph}
                    className="w-full border border-gray-300 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
                </div>
              ))}
              <div>
                <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase">UF</label>
                <select value={pacForm.uf} onChange={e => setPF('uf', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none">
                  <option value="">Todas</option>
                  {UFS_BR.map(u => <option key={u} value={u}>{u}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase">Nº Pacientes *</label>
                <input type="number" min="0" step="1" value={pacForm.qtd_pacientes} onChange={e => setPF('qtd_pacientes', e.target.value)} placeholder="Ex: 15"
                  className="w-full border border-gray-300 rounded-lg px-2.5 py-1.5 text-sm focus:ring-2 focus:ring-brand-400 outline-none" />
              </div>
            </div>
            <button type="submit" disabled={pacSaving}
              className="mt-3 flex items-center gap-2 px-4 py-1.5 bg-violet-600 hover:bg-violet-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
              <Plus size={14} />
              {pacSaving ? 'Salvando…' : 'Salvar Nº Pacientes'}
            </button>
          </form>
        }
      />
    </div>
  )
}
