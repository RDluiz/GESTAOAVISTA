import { useEffect, useState, useCallback } from 'react'
import api from '../api/client'
import { Plus, Trash2, RefreshCw, AlertTriangle, Users, Info } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'

const UFS_BR = [
  'AC','AL','AM','AP','BA','CE','DF','ES','GO','MA','MG','MS','MT',
  'PA','PB','PE','PI','PR','RJ','RN','RO','RR','RS','SC','SE','SP','TO',
]

export default function ClientesUnificadosPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'

  const [rows, setRows]       = useState([])
  const [total, setTotal]     = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState('')
  const [success, setSuccess] = useState('')
  const [form, setForm]       = useState({ uf: '', cliente_a: '', cliente_b: '' })
  const [saving, setSaving]   = useState(false)
  const [deleting, setDeleting] = useState(null)
  const [filtroUF, setFiltroUF] = useState('')

  function setF(k, v) { setForm(f => ({ ...f, [k]: v })) }

  const carregar = useCallback(() => {
    setLoading(true)
    setError('')
    api.get('/clientes_unificados/')
      .then(r => { setRows(r.data.dados ?? []); setTotal(r.data.total ?? 0) })
      .catch(e => setError(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => { carregar() }, [carregar])

  async function adicionar(e) {
    e.preventDefault()
    if (!form.uf || !form.cliente_a || !form.cliente_b) {
      setError('Preencha todos os campos.')
      return
    }
    setSaving(true); setError(''); setSuccess('')
    try {
      const r = await api.post('/clientes_unificados/', form)
      setSuccess(r.data.mensagem || 'Unificação adicionada.')
      setForm({ uf: '', cliente_a: '', cliente_b: '' })
      carregar()
    } catch (e) {
      setError(e.response?.data?.detail || String(e))
    } finally {
      setSaving(false)
    }
  }

  async function remover(id) {
    if (!window.confirm('Remover esta unificação?')) return
    setDeleting(id); setError(''); setSuccess('')
    try {
      await api.delete(`/clientes_unificados/${id}`)
      setSuccess('Unificação removida.')
      carregar()
    } catch (e) {
      setError(e.response?.data?.detail || String(e))
    } finally {
      setDeleting(null)
    }
  }

  const rowsFilt = filtroUF
    ? rows.filter(r => (r.uf || r.UF || '') === filtroUF)
    : rows

  const ufsExistentes = [...new Set(rows.map(r => r.uf || r.UF || '').filter(Boolean))].sort()

  return (
    <div className="p-8 space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Unificar Clientes</h1>
        <p className="text-gray-500 text-sm mt-1">
          Vincula nomes alternativos do mesmo órgão para cruzamentos precisos entre contratos e vendas.
        </p>
      </div>

      {/* Info */}
      <div className="flex items-start gap-3 bg-blue-50 border border-blue-200 rounded-xl p-4 text-sm text-blue-700">
        <Info size={18} className="flex-shrink-0 mt-0.5" />
        <p>
          Quando o mesmo órgão aparece com nomes ligeiramente diferentes nos contratos e nas vendas,
          cadastre aqui os dois nomes como equivalentes. O sistema passará a tratá-los como o mesmo cliente.
        </p>
      </div>

      {/* Formulário de adição (admin only) */}
      {isAdmin && (
        <form onSubmit={adicionar} className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">
            Adicionar nova equivalência
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">UF <span className="text-red-400">*</span></label>
              <select value={form.uf} onChange={e => setF('uf', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
                <option value="">Selecione…</option>
                {UFS_BR.map(u => <option key={u} value={u}>{u}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Cliente A (nome no contrato) <span className="text-red-400">*</span></label>
              <input value={form.cliente_a} onChange={e => setF('cliente_a', e.target.value)}
                placeholder="Nome exato no contrato…"
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Cliente B (nome na venda) <span className="text-red-400">*</span></label>
              <input value={form.cliente_b} onChange={e => setF('cliente_b', e.target.value)}
                placeholder="Nome exato na venda…"
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
          </div>

          {error && <p className="mt-2 text-xs text-red-600">{error}</p>}
          {success && <p className="mt-2 text-xs text-emerald-600">{success}</p>}

          <div className="mt-4">
            <button type="submit" disabled={saving}
              className="flex items-center gap-2 px-5 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
              <Plus size={15} />
              {saving ? 'Salvando…' : 'Adicionar Equivalência'}
            </button>
          </div>
        </form>
      )}

      {/* Filtro + tabela */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100">
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-brand-600"><Users size={18} className="text-white" /></div>
            <div>
              <p className="font-semibold text-gray-700">Equivalências cadastradas</p>
              <p className="text-xs text-gray-400">{total} registros</p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            {ufsExistentes.length > 0 && (
              <select value={filtroUF} onChange={e => setFiltroUF(e.target.value)}
                className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
                <option value="">Todas as UFs</option>
                {ufsExistentes.map(u => <option key={u} value={u}>{u}</option>)}
              </select>
            )}
            <button onClick={carregar} disabled={loading}
              className="flex items-center gap-1 px-3 py-1.5 border border-gray-300 rounded-lg text-sm hover:bg-gray-50 disabled:opacity-50">
              <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
              Atualizar
            </button>
          </div>
        </div>

        {/* Lista */}
        {loading ? (
          <div className="p-8 text-center text-gray-400 text-sm">Carregando…</div>
        ) : rowsFilt.length === 0 ? (
          <div className="p-8 text-center text-gray-400 text-sm">
            {total === 0
              ? 'Nenhuma equivalência cadastrada ainda.'
              : 'Nenhum resultado para o filtro aplicado.'}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 border-b">
                <tr>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 w-16">ID</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 w-20">UF</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600">Cliente A</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600">Cliente B</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 w-36">Criado em</th>
                  {isAdmin && <th className="px-4 py-3 w-14" />}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {rowsFilt.map((r, i) => {
                  const id = r.id || r.ID || i
                  return (
                    <tr key={id} className="hover:bg-gray-50">
                      <td className="px-4 py-2.5 text-gray-500 text-xs">{id}</td>
                      <td className="px-4 py-2.5">
                        <span className="px-2 py-0.5 bg-brand-100 text-brand-700 rounded-full text-xs font-medium">
                          {r.uf || r.UF || '—'}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-gray-700 max-w-xs truncate" title={r.cliente_a || r.CLIENTE_A}>
                        {r.cliente_a || r.CLIENTE_A || '—'}
                      </td>
                      <td className="px-4 py-2.5 text-gray-700 max-w-xs truncate" title={r.cliente_b || r.CLIENTE_B}>
                        {r.cliente_b || r.CLIENTE_B || '—'}
                      </td>
                      <td className="px-4 py-2.5 text-gray-400 text-xs">
                        {r.data_criacao || r.DATA_CRIACAO || '—'}
                      </td>
                      {isAdmin && (
                        <td className="px-4 py-2.5 text-center">
                          <button onClick={() => remover(id)} disabled={deleting === id}
                            className="p-1.5 rounded hover:bg-red-50 text-red-400 hover:text-red-600 transition disabled:opacity-40"
                            title="Remover">
                            {deleting === id ? <RefreshCw size={14} className="animate-spin" /> : <Trash2 size={14} />}
                          </button>
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
