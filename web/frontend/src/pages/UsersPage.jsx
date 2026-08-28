import { useEffect, useState } from 'react'
import { useAuth } from '../hooks/useAuth'
import { useNavigate } from 'react-router-dom'
import api from '../api/client'
import { UserPlus, Trash2, ShieldCheck, User, MapPin, AlertTriangle } from 'lucide-react'

export default function UsersPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [users, setUsers] = useState([])
  const [loading, setLoading] = useState(true)
  const [consultores, setConsultores] = useState([])
  const [form, setForm] = useState({ username: '', email: '', password: '' , role: 'consultor', setor: '' })
  const [formErr, setFormErr] = useState('')
  const [formOk, setFormOk] = useState('')
  const [deleteConfirm, setDeleteConfirm] = useState(null) // { id, username }

  // Só admin acessa
  useEffect(() => {
    if (user?.role !== 'admin') { navigate('/dashboard'); return }
    fetchUsers()
    // Carrega lista de consultores dinamicamente
    api.get('/config/consultores').then(r => {
      const data = r.data
      if (Array.isArray(data)) {
        setConsultores(data.map(c => c.nome))
      } else if (data && typeof data === 'object') {
        setConsultores(Object.keys(data))
      }
    }).catch(() => {
      setConsultores([])
    })
  }, [])

  function fetchUsers() {
    setLoading(true)
    api.get('/auth/users').then(r => setUsers(r.data)).finally(() => setLoading(false))
  }

  async function handleDelete(id) {
    try {
      await api.delete(`/auth/users/${id}`)
      setDeleteConfirm(null)
      fetchUsers()
    } catch (err) {
      alert(err.response?.data?.detail || 'Erro ao excluir usuário')
      setDeleteConfirm(null)
    }
  }

  async function handleCreate(e) {
    e.preventDefault()
    setFormErr(''); setFormOk('')
    try {
      const payload = {
        username: form.username,
        email: form.email,
        password: form.password,
        role: form.role,
        setor: form.setor || null,
      }
      await api.post('/auth/users', payload)
      setFormOk(`Usuário "${form.username}" criado com sucesso!`)
      setForm({ username: '', email: '', password: '', role: 'consultor', setor: '' })
      fetchUsers()
    } catch(err) {
      setFormErr(err.response?.data?.detail || 'Erro ao criar usuário')
    }
  }

  return (
    <div className="p-6 space-y-6 max-w-4xl">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Gestão de Usuários</h1>
        <p className="text-gray-500 text-sm mt-1">Apenas administradores podem acessar esta página</p>
      </div>

      {/* Formulário de criação */}
      <div className="bg-white rounded-xl shadow-sm p-6">
        <h2 className="font-semibold text-gray-700 mb-4 flex items-center gap-2">
          <UserPlus size={18} /> Adicionar Usuário
        </h2>
        <form onSubmit={handleCreate} className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Usuário</label>
            <input required value={form.username} onChange={e => setForm(f => ({...f, username: e.target.value}))}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none"
              placeholder="nome.sobrenome" />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">E-mail</label>
            <input required type="email" value={form.email} onChange={e => setForm(f => ({...f, email: e.target.value}))}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none"
              placeholder="email@empresa.com.br" />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Senha inicial</label>
            <input required type="password" value={form.password} onChange={e => setForm(f => ({...f, password: e.target.value}))}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none"
              placeholder="mínimo 6 caracteres" minLength={6} />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Perfil</label>
            <select value={form.role} onChange={e => setForm(f => ({...f, role: e.target.value}))}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
              <option value="consultor">Consultor</option>
              <option value="supervisor">Supervisor</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1 flex items-center gap-1">
              <MapPin size={12} /> Setor (apenas para consultor)
            </label>
            <select value={form.setor} onChange={e => setForm(f => ({...f, setor: e.target.value}))}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
              <option value="">— Sem restrição —</option>
              {consultores.map(n => (
                <option key={n} value={n}>{n}</option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-2 flex items-center gap-3">
            <button type="submit"
              className="px-5 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition">
              Criar usuário
            </button>
            {formErr && <span className="text-red-600 text-sm">{formErr}</span>}
            {formOk  && <span className="text-emerald-600 text-sm">{formOk}</span>}
          </div>
        </form>
      </div>

      {/* Lista de usuários */}
      <div className="bg-white rounded-xl shadow-sm overflow-hidden">
        <div className="px-6 py-4 border-b">
          <h2 className="font-semibold text-gray-700">Usuários cadastrados</h2>
        </div>
        {loading ? (
          <div className="p-6 text-gray-400 text-sm">Carregando…</div>
        ) : (
          <table className="min-w-full text-sm">
            <thead className="bg-gray-50 border-b">
              <tr>
                {['Usuário','E-mail','Perfil','Setor','Criado em','Ação'].map(h => (
                  <th key={h} className="px-4 py-3 text-left font-medium text-gray-600">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {users.map(u => (
                <tr key={u.id}>
                  <td className="px-4 py-3 font-medium flex items-center gap-2">
                    {u.role === 'admin' ? <ShieldCheck size={15} className="text-brand-600"/> : <User size={15} className="text-gray-400"/>}
                    {u.username}
                  </td>
                  <td className="px-4 py-3 text-gray-600">{u.email}</td>
                  <td className="px-4 py-3">
                    <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                      u.role === 'admin' ? 'bg-brand-100 text-brand-700' :
                      u.role === 'supervisor' ? 'bg-purple-100 text-purple-700' :
                      'bg-gray-100 text-gray-600'
                    }`}>
                      {u.role}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    {u.setor ? (
                      <span className="text-xs bg-blue-100 text-blue-700 font-medium px-2 py-0.5 rounded-full">
                        {u.setor}
                      </span>
                    ) : (
                      <span className="text-xs text-gray-400">—</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-gray-500">{u.created_at?.slice(0,10)}</td>
                  <td className="px-4 py-3">
                    {u.username !== 'admin' && (
                      <button onClick={() => setDeleteConfirm({ id: u.id, username: u.username })}
                        className="flex items-center gap-1 text-xs text-red-500 hover:text-red-700 transition">
                        <Trash2 size={15} />
                        Excluir
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Modal de confirmação de exclusão */}
      {deleteConfirm && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-sm mx-4 p-6">
            <div className="flex items-center gap-3 mb-4">
              <div className="flex-shrink-0 w-10 h-10 rounded-full bg-red-100 flex items-center justify-center">
                <AlertTriangle size={20} className="text-red-600" />
              </div>
              <div>
                <h2 className="text-lg font-bold text-gray-800">Excluir usuário</h2>
                <p className="text-sm text-gray-500">
                  Tem certeza que deseja excluir <strong>{deleteConfirm.username}</strong>?
                </p>
              </div>
            </div>
            <p className="text-xs text-gray-400 mb-4">
              Esta ação é irreversível. O usuário será removido permanentemente.
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteConfirm(null)}
                className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 rounded-lg transition">
                Cancelar
              </button>
              <button onClick={() => handleDelete(deleteConfirm.id)}
                className="px-4 py-2 text-sm font-medium text-white bg-red-600 hover:bg-red-700 rounded-lg transition">
                Excluir
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
