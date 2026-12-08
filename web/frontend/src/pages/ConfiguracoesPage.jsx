import { useEffect, useState } from 'react'
import api from '../api/client'
import RegrasPainel from '../components/RegrasPainel'
import {
  Settings, Save, RefreshCw, AlertCircle, CheckCircle, Wrench,
  AlertTriangle, Trash2, Layers, Edit3, User, MapPin, Mail, FileText,
  Users, ShieldCheck, UserPlus, Database, Search, X, Plus, Building2, Tag, Radar, Scale
} from 'lucide-react'

const FRASE_CONFIRMACAO_ZERAR = 'ZERAR'

const TABS = [
  { id: 'usuarios', label: 'Usuários / Consultores', icon: Users },
  { id: 'email',    label: 'Email Reserva',          icon: Mail },
  { id: 'cobranca', label: 'Template Cobrança',     icon: FileText },
  { id: 'notificacao', label: 'Template Notificação', icon: Scale },
  { id: 'manutencao', label: 'Manutenção de Dados',  icon: Database },
  // Regras de captação por órgão e por laboratório (11/11/2026)
  { id: 'regras', label: 'Regras',  icon: ShieldCheck },
]

const NOTIF_TEXTOS_VAZIO = {
  item_credora: '', item_anterior_1: '', item_anterior_2: '', item_mora: '',
  item_mapa_risco: '', item_equilibrio: '', item_lei_14133: '', item_lei_8666: '',
  item_enunciado6_intro: '', item_enunciado6_citacao: '', item_jurisprudencia_intro: '',
  item_jurisprudencia: '', item_conclusao: '', item_prazo: '', item_desconsiderar: '',
}

const SUS_TEXTOS_VAZIO = {
  intro: '', credora: '', solicitacao: '', prazo_suspensao: '', encerramento: '',
}

export default function ConfiguracoesPage() {
  const [tabAtiva, setTabAtiva] = useState('usuarios')

  // ── Carregamento inicial ──────────────────────────────────────
  const [loading, setLoading] = useState(true)
  const [config, setConfig] = useState(null)

  // ── Email / Auditoria ─────────────────────────────────────────
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const [form, setForm] = useState({
    email_alvo: '', pasta_outlook: '', texto_anexo: '', aba_origem: '',
    email_cobranca: '', intro_cobranca: '', rodape_cobranca: '',
    auditoria_dias: 15, pastas_auditoria: '', ignorar_assuntos: '',
    bloquear_dominios: '', termos_busca_auditoria: '',
  })

  // ── Notificação Extrajudicial ───────────────────────────────────
  const [notifSubTab, setNotifSubTab] = useState('inadimplemento') // 'inadimplemento' | 'suspensao'
  const [notifForm, setNotifForm] = useState({
    razao_social: '', cnpj: '', endereco: '', cidade_origem: '', uf_origem: '',
    prazo_dias_uteis: 5, textos: { ...NOTIF_TEXTOS_VAZIO },
  })
  const [notifSaving, setNotifSaving] = useState(false)
  const [notifMsg, setNotifMsg] = useState({ tipo: '', texto: '' })

  // ── Ofício de Suspensão de Fornecimento ─────────────────────────
  const [susForm, setSusForm] = useState({
    telefone: '', email: '', signatario_nome: '', signatario_cargo: '',
    signatario_rg: '', signatario_cpf: '', dias_14133: 60, dias_8666: 90,
    prazo_horas: 72, textos: { ...SUS_TEXTOS_VAZIO },
  })
  const [susSaving, setSusSaving] = useState(false)
  const [susMsg, setSusMsg] = useState({ tipo: '', texto: '' })

  // ── Usuários ──────────────────────────────────────────────────
  const [users, setUsers] = useState([])
  const [usersLoading, setUsersLoading] = useState(true)
  const [uForm, setUForm] = useState({ username: '', email: '', password: '', role: 'consultor', setor: '' })
  const [uFormErr, setUFormErr] = useState('')
  const [uFormOk, setUFormOk] = useState('')
  const [deleteConfirm, setDeleteConfirm] = useState(null)

  // ── Consultores ───────────────────────────────────────────────
  const [consultores, setConsultores] = useState([])          // lista rica: [{nome, ufs, clientes, ativo}]
  const [consultoresList, setConsultoresList] = useState([])   // só nomes
  const [renameTarget, setRenameTarget] = useState(null)
  const [nomeNovo, setNomeNovo] = useState('')
  const [renameLoading, setRenameLoading] = useState(false)
  const [renameMsg, setRenameMsg] = useState(null)
  const [clientesDisponiveis, setClientesDisponiveis] = useState([])
  const [showConsModal, setShowConsModal] = useState(null)    // 'novo' | {nome, ...} | null
  const [consForm, setConsForm] = useState({ nome: '', ufs: [], clientes: [] })
  const [consSaving, setConsSaving] = useState(false)
  const [consErr, setConsErr] = useState('')
  const [deleteConsTarget, setDeleteConsTarget] = useState(null)

  // ── Manutenção ────────────────────────────────────────────────
  const [reprocessando, setReprocessando] = useState(false)
  const [reprocessMsg, setReprocessMsg] = useState(null)
  const [recalculando, setRecalculando] = useState(false)
  const [recalcularMsg, setRecalcularMsg] = useState(null)
  const [zerarInput, setZerarInput] = useState('')
  const [zerando, setZerando] = useState(false)
  const [zerarMsg, setZerarMsg] = useState(null)
  const [preservarManuais, setPreservarManuais] = useState(true)

  // ── Carregar dados no mount ───────────────────────────────────
  useEffect(() => {
    api.get('/config/')
      .then(r => {
        const d = r.data
        setConfig(d)
        setForm({
          email_alvo: d.email?.alvo || '',
          pasta_outlook: d.email?.pasta_outlook || '',
          texto_anexo: d.email?.texto_anexo || '',
          aba_origem: d.email?.aba_origem || '',
          email_cobranca:  d.email?.email_cobranca  || '',
          intro_cobranca:  d.email?.intro_cobranca  || '',
          rodape_cobranca: d.email?.rodape_cobranca || '',
          auditoria_dias:  d.auditoria?.dias || 15,
          pastas_auditoria: (d.pastas_auditoria || []).join('; '),
          ignorar_assuntos: (d.ignorar_assuntos || []).join('; '),
          bloquear_dominios: (d.bloquear_dominios || []).join('; '),
          termos_busca_auditoria: (d.termos_busca_auditoria || []).join('; '),
        })
        if (d.notificante) {
          setNotifForm({
            razao_social: d.notificante.razao_social || '',
            cnpj: d.notificante.cnpj || '',
            endereco: d.notificante.endereco || '',
            cidade_origem: d.notificante.cidade_origem || '',
            uf_origem: d.notificante.uf_origem || '',
            prazo_dias_uteis: d.notificante.prazo_dias_uteis || 5,
            textos: { ...NOTIF_TEXTOS_VAZIO, ...(d.notificante.textos || {}) },
          })
          const sus = d.notificante.suspensao || {}
          setSusForm({
            telefone: sus.telefone || '',
            email: sus.email || '',
            signatario_nome: sus.signatario_nome || '',
            signatario_cargo: sus.signatario_cargo || '',
            signatario_rg: sus.signatario_rg || '',
            signatario_cpf: sus.signatario_cpf || '',
            dias_14133: sus.dias_14133 || 60,
            dias_8666: sus.dias_8666 || 90,
            prazo_horas: sus.prazo_horas || 72,
            textos: { ...SUS_TEXTOS_VAZIO, ...(sus.textos || {}) },
          })
        }
      })
      .catch(() => setMsg({ tipo: 'erro', texto: 'Erro ao carregar configurações.' }))
      .finally(() => setLoading(false))

    // Carrega consultores (suporta formato novo array e antigo dict)
    api.get('/config/consultores')
      .then(r => {
        const data = r.data
        if (Array.isArray(data)) {
          // Formato novo: [{nome, ufs, clientes}]
          setConsultores(data)
          setConsultoresList(data.map(c => c.nome))
        } else if (data && typeof data === 'object') {
          // Formato antigo/fallback: {NOME: [UFs]}
          const lista = Object.entries(data).map(([nome, ufs]) => ({
            nome, ufs: Array.isArray(ufs) ? ufs : [], clientes: []
          }))
          setConsultores(lista)
          setConsultoresList(lista.map(c => c.nome))
        }
      })
      .catch(() => {})
    // Carrega clientes disponíveis para autocomplete
    api.get('/config/clientes-disponiveis')
      .then(r => setClientesDisponiveis(r.data?.clientes || []))
      .catch(() => {})

    // Carrega usuários
    fetchUsers()
  }, [])

  // ── Helpers ───────────────────────────────────────────────────
  function setF(k, v) { setForm(f => ({ ...f, [k]: v })) }

  // ── Email — Salvar ────────────────────────────────────────────
  async function salvar(e) {
    e.preventDefault()
    setSaving(true)
    setMsg({ tipo: '', texto: '' })
    try {
      const r = await api.post('/config/', form)
      setMsg({ tipo: 'ok', texto: r.data.mensagem })
      setTimeout(() => setMsg({ tipo: '', texto: '' }), 3000)
    } catch (err) {
      setMsg({ tipo: 'erro', texto: err.response?.data?.detail || 'Erro ao salvar.' })
    } finally {
      setSaving(false)
    }
  }

  // ── Notificação Extrajudicial — helpers + salvar ────────────────
  function setNotifField(k, v) { setNotifForm(f => ({ ...f, [k]: v })) }
  function setNotifTexto(k, v) { setNotifForm(f => ({ ...f, textos: { ...f.textos, [k]: v } })) }

  async function salvarNotificante(e) {
    e.preventDefault()
    setNotifSaving(true)
    setNotifMsg({ tipo: '', texto: '' })
    try {
      const r = await api.post('/config/', { notificante: notifForm })
      setNotifMsg({ tipo: 'ok', texto: r.data.mensagem })
      setTimeout(() => setNotifMsg({ tipo: '', texto: '' }), 3000)
    } catch (err) {
      setNotifMsg({ tipo: 'erro', texto: err.response?.data?.detail || 'Erro ao salvar.' })
    } finally {
      setNotifSaving(false)
    }
  }

  // ── Ofício de Suspensão — helpers + salvar ──────────────────────
  function setSusField(k, v) { setSusForm(f => ({ ...f, [k]: v })) }
  function setSusTexto(k, v) { setSusForm(f => ({ ...f, textos: { ...f.textos, [k]: v } })) }

  async function salvarSuspensao(e) {
    e.preventDefault()
    setSusSaving(true)
    setSusMsg({ tipo: '', texto: '' })
    try {
      const r = await api.post('/config/', { notificante: { suspensao: susForm } })
      setSusMsg({ tipo: 'ok', texto: r.data.mensagem })
      setTimeout(() => setSusMsg({ tipo: '', texto: '' }), 3000)
    } catch (err) {
      setSusMsg({ tipo: 'erro', texto: err.response?.data?.detail || 'Erro ao salvar.' })
    } finally {
      setSusSaving(false)
    }
  }

  // ── Usuários ─────────────────────────────────────────────────
  function fetchUsers() {
    setUsersLoading(true)
    api.get('/auth/users').then(r => setUsers(r.data)).finally(() => setUsersLoading(false))
  }

  async function handleDeleteUser(id) {
    try {
      await api.delete(`/auth/users/${id}`)
      setDeleteConfirm(null)
      fetchUsers()
    } catch (err) {
      alert(err.response?.data?.detail || 'Erro ao excluir usuário')
      setDeleteConfirm(null)
    }
  }

  async function handleCreateUser(e) {
    e.preventDefault()
    setUFormErr(''); setUFormOk('')
    try {
      await api.post('/auth/users', {
        username: uForm.username, email: uForm.email, password: uForm.password,
        role: uForm.role, setor: uForm.setor || null,
      })
      setUFormOk(`Usuário "${uForm.username}" criado com sucesso!`)
      setUForm({ username: '', email: '', password: '', role: 'consultor', setor: '' })
      fetchUsers()
    } catch (err) {
      setUFormErr(err.response?.data?.detail || 'Erro ao criar usuário')
    }
  }

  // ── Consultores — Renomear ───────────────────────────────────
  async function handleRename() {
    const nome = nomeNovo.trim().toUpperCase()
    if (!nome || !renameTarget) return
    setRenameLoading(true)
    setRenameMsg(null)
    try {
      const r = await api.post('/config/consultores/rename', {
        nome_antigo: renameTarget, nome_novo: nome,
      })
      setRenameMsg({ tipo: 'ok', texto: r.data.mensagem, stats: r.data.estatisticas })
      setNomeNovo('')
      setRenameTarget(null)
      const res = await api.get('/config/consultores')
      const dados = Array.isArray(res.data) ? res.data : []
      setConsultores(dados)
      setConsultoresList(dados.map(c => c.nome))
    } catch (e) {
      setRenameMsg({ tipo: 'erro', texto: e.response?.data?.detail || 'Erro ao renomear consultor' })
    } finally {
      setRenameLoading(false)
    }
  }

  // ── Manutenção ────────────────────────────────────────────────
  async function reprocessarEmpenhos() {
    setReprocessando(true); setReprocessMsg(null)
    try {
      const r = await api.post('/vendas/reprocessar_empenhos')
      setReprocessMsg({ tipo: 'ok', texto: r.data.mensagem || `${r.data.atualizados} vendas atualizadas.` })
    } catch (e) {
      setReprocessMsg({ tipo: 'erro', texto: e.response?.data?.detail || 'Erro ao reprocessar.' })
    } finally { setReprocessando(false) }
  }

  async function recalcularReservas() {
    setRecalculando(true); setRecalcularMsg(null)
    try {
      const r = await api.post('/reservas/recalcular')
      setRecalcularMsg({ tipo: 'ok', texto: r.data.mensagem })
    } catch (e) {
      setRecalcularMsg({ tipo: 'erro', texto: e.response?.data?.detail || 'Erro ao recalcular.' })
    } finally { setRecalculando(false) }
  }

  // ── Dados do PNCP ─────────────────────────────────────────────
  // É cache: apagar não perde nada de origem nossa, só obriga a revarrer.
  const [pncpDados, setPncpDados] = useState(null)
  const [pncpLimpando, setPncpLimpando] = useState(false)
  const [pncpMsg, setPncpMsg] = useState(null)
  // Cache marcado por padrão; configuração não — apagar a lista de produtos ou
  // os órgãos vigiados significa reimportar arquivo e recadastrar CNPJ.
  const [pncpAlvos, setPncpAlvos] = useState({ cruzamentos: true, oportunidades: true })

  async function carregarDadosPncp() {
    try {
      const r = await api.get('/pncp/dados')
      setPncpDados(r.data)
    } catch { setPncpDados(null) }
  }
  useEffect(() => { if (tabAtiva === 'manutencao') carregarDadosPncp() }, [tabAtiva])

  const PNCP_TABELAS = [
    { k: 'cruzamentos',   rot: 'Cruzamentos (olho dos contratos)', cache: true },
    { k: 'oportunidades', rot: 'Oportunidades (disputas abertas)', cache: true },
    { k: 'prospeccao',    rot: 'Prospecção (quem compra a molécula)', cache: true },
    { k: 'pca',           rot: 'Plano de Compras (PCA)',           cache: true },
    { k: 'uasg',          rot: 'Cache de UASG',                    cache: true },
    { k: 'vigilancia',    rot: 'Órgãos sob vigilância',            cache: false },
    { k: 'produtos',      rot: 'Lista de produtos prioritários',   cache: false },
    { k: 'reme',          rot: 'REME / RENAME importadas',         cache: false },
  ]

  async function limparPncp() {
    const escolhidas = PNCP_TABELAS.filter(t => pncpAlvos[t.k])
    if (!escolhidas.length) return
    const linhas = escolhidas
      .map(t => `· ${t.rot}: ${(pncpDados?.por_tabela?.[t.k] ?? 0).toLocaleString('pt-BR')}`)
      .join('\n')
    const perdeConfig = escolhidas.some(t => !t.cache)
    if (!window.confirm(
      `Apagar estes dados do PNCP?\n\n${linhas}\n\n` +
      (perdeConfig
        ? 'ATENÇÃO: itens de configuração exigem reimportar arquivo ou recadastrar CNPJ.\n\n'
        : 'Tudo isso volta rodando a varredura de novo.\n\n') +
      'Contratos, vendas e reservas NÃO são afetados.'
    )) return

    setPncpLimpando(true); setPncpMsg(null)
    try {
      const r = await api.delete('/pncp/cruzamentos', {
        params: { alvos: escolhidas.map(t => t.k).join(',') },
      })
      const det = Object.entries(r.data.removidos || {})
        .filter(([, n]) => n > 0)
        .map(([k, n]) => `${k}: ${n.toLocaleString('pt-BR')}`)
        .join(' · ')
      setPncpMsg({
        tipo: 'ok',
        texto: `${(r.data.total ?? 0).toLocaleString('pt-BR')} registro(s) apagado(s)${det ? ` — ${det}` : '.'}`,
      })
      carregarDadosPncp()
    } catch (e) {
      setPncpMsg({ tipo: 'erro', texto: e.response?.data?.detail || 'Erro ao limpar dados do PNCP.' })
    } finally { setPncpLimpando(false) }
  }

  async function zerarBanco() {
    if (zerarInput.trim().toUpperCase() !== FRASE_CONFIRMACAO_ZERAR) return
    const aviso = preservarManuais
      ? 'Dados manuais (pacientes, estoques, prioridades e unificações) SERÃO PRESERVADOS.'
      : 'Dados manuais TAMBÉM serão apagados.'
    if (!window.confirm(`Zerar todo o banco de dados?\n\n${aviso}\n\nAção IRREVERSÍVEL!`)) return
    setZerando(true); setZerarMsg(null)
    try {
      const r = await api.post('/config/zerar_banco', {
        confirmacao: zerarInput.trim().toUpperCase(), preservar_manuais: preservarManuais,
      })
      setZerarMsg({ tipo: 'ok', texto: r.data.mensagem }); setZerarInput('')
    } catch (e) {
      setZerarMsg({ tipo: 'erro', texto: e.response?.data?.detail || 'Erro ao zerar banco.' })
    } finally { setZerando(false) }
  }

  // ── Loading inicial ───────────────────────────────────────────
  if (loading) {
    return (
      <div className="p-8">
        <div className="flex items-center justify-center py-12 text-gray-400 text-sm gap-2">
          <RefreshCw size={16} className="animate-spin" /> Carregando...
        </div>
      </div>
    )
  }

  // ── Render ────────────────────────────────────────────────────
  return (
    <div className="p-6 space-y-5 max-w-4xl">
      {/* Cabeçalho */}
      <div>
        <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
          <Settings size={22} className="text-brand-600" />
          Configurações
        </h1>
        <p className="text-gray-500 text-sm mt-0.5">Configurações do sistema</p>
      </div>

      {/* Abas */}
      <div className="flex gap-1 border-b border-gray-200 overflow-x-auto">
        {TABS.map(tab => {
          const Icon = tab.icon
          return (
            <button
              key={tab.id}
              onClick={() => setTabAtiva(tab.id)}
              className={`flex items-center gap-2 px-4 py-3 text-sm font-medium border-b-2 transition whitespace-nowrap ${
                tabAtiva === tab.id
                  ? 'border-brand-600 text-brand-700 bg-brand-50/50'
                  : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
            >
              <Icon size={16} />
              {tab.label}
            </button>
          )
        })}
      </div>

      {/* ────────────── ABA: USUÁRIOS / CONSULTORES ────────────── */}
      {tabAtiva === 'usuarios' && (
        <div className="space-y-6">
          {/* GESTÃO DE USUÁRIOS */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
            <h2 className="font-semibold text-gray-700 mb-4 flex items-center gap-2">
              <Users size={18} className="text-brand-500" /> Gestão de Usuários Web
            </h2>

            {/* Formulário de criação */}
            <form onSubmit={handleCreateUser} className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-6 pb-6 border-b border-gray-100">
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Usuário</label>
                <input required value={uForm.username} onChange={e => setUForm(f => ({...f, username: e.target.value}))}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none"
                  placeholder="nome.sobrenome" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">E-mail</label>
                <input required type="email" value={uForm.email} onChange={e => setUForm(f => ({...f, email: e.target.value}))}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none"
                  placeholder="email@empresa.com.br" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Senha inicial</label>
                <input required type="password" value={uForm.password} onChange={e => setUForm(f => ({...f, password: e.target.value}))}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none"
                  placeholder="mínimo 6 caracteres" minLength={6} />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Perfil</label>
                <select value={uForm.role} onChange={e => setUForm(f => ({...f, role: e.target.value}))}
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
                <select value={uForm.setor} onChange={e => setUForm(f => ({...f, setor: e.target.value}))}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
                  <option value="">— Sem restrição —</option>
                  {consultoresList.map(n => <option key={n} value={n}>{n}</option>)}
                </select>
              </div>
              <div className="sm:col-span-2 flex items-center gap-3">
                <button type="submit"
                  className="flex items-center gap-2 px-5 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition">
                  <UserPlus size={15} /> Criar usuário
                </button>
                {uFormErr && <span className="text-red-600 text-sm">{uFormErr}</span>}
                {uFormOk && <span className="text-emerald-600 text-sm">{uFormOk}</span>}
              </div>
            </form>

            {/* Tabela de usuários */}
            <div className="overflow-x-auto">
              {usersLoading ? (
                <div className="text-gray-400 text-sm py-4">Carregando...</div>
              ) : (
                <table className="min-w-full text-sm">
                  <thead className="bg-gray-50 border-b">
                    <tr>
                      {['Usuário', 'E-mail', 'Perfil', 'Setor', 'Criado em', 'Ação'].map(h => (
                        <th key={h} className="px-4 py-3 text-left font-medium text-gray-600">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    {users.map(u => (
                      <tr key={u.id}>
                        <td className="px-4 py-3 font-medium flex items-center gap-2">
                          {u.role === 'admin' ? <ShieldCheck size={15} className="text-brand-600" /> : <User size={15} className="text-gray-400" />}
                          {u.username}
                        </td>
                        <td className="px-4 py-3 text-gray-600">{u.email}</td>
                        <td className="px-4 py-3">
                          <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                            u.role === 'admin' ? 'bg-brand-100 text-brand-700' :
                            u.role === 'supervisor' ? 'bg-purple-100 text-purple-700' :
                            'bg-gray-100 text-gray-600'
                          }`}>{u.role}</span>
                        </td>
                        <td className="px-4 py-3">
                          {u.setor ? (
                            <span className="text-xs bg-blue-100 text-blue-700 font-medium px-2 py-0.5 rounded-full">{u.setor}</span>
                          ) : <span className="text-xs text-gray-400">—</span>}
                        </td>
                        <td className="px-4 py-3 text-gray-500">{u.created_at?.slice(0, 10)}</td>
                        <td className="px-4 py-3">
                          {u.username !== 'admin' && (
                            <button onClick={() => setDeleteConfirm({ id: u.id, username: u.username })}
                              className="flex items-center gap-1 text-xs text-red-500 hover:text-red-700 transition">
                              <Trash2 size={15} /> Excluir
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>

          {/* CONSULTORES */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h2 className="font-semibold text-gray-700 flex items-center gap-2">
                  <MapPin size={18} className="text-brand-500" /> Consultores
                </h2>
                <p className="text-xs text-gray-400 mt-0.5">
                  Gerencie consultores: UFs (prioridade) e/ou clientes específicos.
                  Clientes atribuídos a um consultor são removidos automaticamente dos demais.
                </p>
              </div>
              <button onClick={() => {
                setConsForm({ nome: '', ufs: [], clientes: [] }); setConsErr('')
                setShowConsModal('novo')
              }}
                className="flex items-center gap-1.5 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition">
                <Plus size={15} /> Novo Consultor
              </button>
            </div>

            {consultores.length === 0 ? (
              <p className="text-sm text-gray-400 py-4 text-center">Nenhum consultor encontrado.</p>
            ) : (
              <div className="space-y-2">
                {consultores.map(c => (
                  <div key={c.nome}
                    className="flex items-start justify-between px-4 py-3 rounded-lg border border-gray-200 bg-gray-50 gap-4">
                    <div className="flex-1 min-w-0">
                      <span className="font-semibold text-gray-800">{c.nome}</span>
                      {c.ufs && c.ufs.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1 mt-1">
                          <MapPin size={10} className="text-gray-400 flex-shrink-0" />
                          {c.ufs.map(u => (
                            <span key={u} className="inline-block bg-blue-100 text-blue-700 text-[10px] font-medium px-1.5 py-0.5 rounded">
                              {u}
                            </span>
                          ))}
                        </div>
                      )}
                      {c.clientes && c.clientes.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1 mt-1">
                          <Building2 size={10} className="text-gray-400 flex-shrink-0" />
                          {c.clientes.map(cl => (
                            <span key={cl} className="inline-block bg-emerald-100 text-emerald-700 text-[10px] font-medium px-1.5 py-0.5 rounded max-w-[200px] truncate" title={cl}>
                              {cl}
                            </span>
                          ))}
                        </div>
                      )}
                      {(!c.ufs || c.ufs.length === 0) && (!c.clientes || c.clientes.length === 0) && (
                        <span className="text-xs text-gray-400 italic ml-1">Sem UFs ou clientes definidos</span>
                      )}
                    </div>
                    <div className="flex items-center gap-2 flex-shrink-0">
                      <button onClick={() => {
                        setConsForm({ nome: c.nome, ufs: [...(c.ufs || [])], clientes: [...(c.clientes || [])] })
                        setConsErr(''); setShowConsModal(c)
                      }}
                        className="flex items-center gap-1 text-xs font-medium text-brand-600 hover:text-brand-800 transition">
                        <Edit3 size={12} /> Editar
                      </button>
                      <button onClick={() => { setRenameTarget(c.nome); setNomeNovo(''); setRenameMsg(null) }}
                        className="flex items-center gap-1 text-xs font-medium text-gray-500 hover:text-gray-700 transition">
                        <Tag size={12} /> Renomear
                      </button>
                      <button onClick={() => setDeleteConsTarget(c.nome)}
                        className="flex items-center gap-1 text-xs font-medium text-red-500 hover:text-red-700 transition">
                        <Trash2 size={12} /> Excluir
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ────────────── ABA: EMAIL RESERVA ──────────────────────── */}
      {tabAtiva === 'email' && (
        <form onSubmit={salvar} className="space-y-6">
          {/* Mensagem */}
          {msg.texto && (
            <div className={`flex items-center gap-2 px-4 py-3 rounded-lg text-sm ${
              msg.tipo === 'ok'
                ? 'bg-emerald-50 border border-emerald-200 text-emerald-700'
                : 'bg-red-50 border border-red-200 text-red-700'
            }`}>
              {msg.tipo === 'ok' ? <CheckCircle size={16} /> : <AlertCircle size={16} />}
              {msg.texto}
            </div>
          )}

          {/* Outlook */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <Mail size={16} className="text-brand-500" /> Configuração de Email / Outlook
            </h2>
            <p className="text-xs text-gray-400">Configurações de importação de relatórios de reserva via Outlook</p>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Email Alvo</label>
              <input value={form.email_alvo} onChange={e => setF('email_alvo', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              <p className="text-xs text-gray-400 mt-1">Conta de email usada para importação do Outlook</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Pasta Outlook</label>
              <input value={form.pasta_outlook} onChange={e => setF('pasta_outlook', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              <p className="text-xs text-gray-400 mt-1">Nome da pasta onde estão os relatórios de reserva</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Texto do Anexo</label>
              <input value={form.texto_anexo} onChange={e => setF('texto_anexo', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              <p className="text-xs text-gray-400 mt-1">Texto que identifica o anexo (ex: RESERVA)</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Aba de Origem</label>
              <input value={form.aba_origem} onChange={e => setF('aba_origem', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              <p className="text-xs text-gray-400 mt-1">Nome da aba na planilha Excel</p>
            </div>
          </div>

          {/* Auditoria */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <Search size={16} className="text-brand-500" /> Auditoria de E-mails
            </h2>
            <p className="text-xs text-gray-400">Configurações da varredura de e-mails para identificar empenhos e contratos</p>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Dias para Auditoria</label>
              <input type="number" min="1" max="365" value={form.auditoria_dias}
                onChange={e => setF('auditoria_dias', parseInt(e.target.value) || 15)}
                className="w-32 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              <p className="text-xs text-gray-400 mt-1">Quantidade de dias para trás na varredura de e-mails</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">
                Pastas para Auditar <span className="text-gray-400 font-normal">(separadas por ;)</span>
              </label>
              <input value={form.pastas_auditoria} onChange={e => setF('pastas_auditoria', e.target.value)}
                placeholder="Caixa de Entrada; Inbox; Recebimentos"
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">
                Assuntos a Ignorar <span className="text-gray-400 font-normal">(separados por ;)</span>
              </label>
              <textarea rows={3} value={form.ignorar_assuntos} onChange={e => setF('ignorar_assuntos', e.target.value)}
                placeholder="AGENDAMENTO; PROGRAMAÇÃO; COTAÇÃO; ORÇAMENTO; PEDIDO DE COMPRA; SOLICITAÇÃO DE CERTIDÕES; ESPELHO"
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">
                Domínios a Bloquear <span className="text-gray-400 font-normal">(separados por ;)</span>
              </label>
              <input value={form.bloquear_dominios} onChange={e => setF('bloquear_dominios', e.target.value)}
                placeholder="ex.: @empresa.com.br; @grupo.com.br"
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">
                Termos de Busca de Empenho <span className="text-gray-400 font-normal">(separados por ;)</span>
              </label>
              <input value={form.termos_busca_auditoria} onChange={e => setF('termos_busca_auditoria', e.target.value)}
                placeholder="NE; EMPENHO; NED; AFM; OF"
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
          </div>

          <button type="submit" disabled={saving}
            className="flex items-center gap-2 px-5 py-2.5 bg-brand-600 hover:bg-brand-700 disabled:opacity-50 text-white font-medium rounded-lg transition text-sm">
            {saving ? <RefreshCw size={15} className="animate-spin" /> : <Save size={15} />}
            {saving ? 'Salvando…' : 'Salvar Configurações'}
          </button>
        </form>
      )}

      {/* ────────────── ABA: TEMPLATE COBRANÇA ─────────────────── */}
      {tabAtiva === 'cobranca' && (
        <form onSubmit={salvar} className="space-y-6">
          {/* Mensagem */}
          {msg.texto && (
            <div className={`flex items-center gap-2 px-4 py-3 rounded-lg text-sm ${
              msg.tipo === 'ok'
                ? 'bg-emerald-50 border border-emerald-200 text-emerald-700'
                : 'bg-red-50 border border-red-200 text-red-700'
            }`}>
              {msg.tipo === 'ok' ? <CheckCircle size={16} /> : <AlertCircle size={16} />}
              {msg.texto}
            </div>
          )}

          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <FileText size={16} className="text-brand-500" /> Template de Email de Cobrança
            </h2>
            <p className="text-xs text-gray-400">
              Texto usado ao gerar emails de cobrança. Os títulos e o total são inseridos
              automaticamente entre os dois blocos. O nome do consultor e a assinatura do sistema
              são adicionados ao final automaticamente.
            </p>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Email Remetente</label>
              <input value={form.email_cobranca} onChange={e => setF('email_cobranca', e.target.value)}
                placeholder="ex.: cobranca@empresa.com.br"
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              <p className="text-xs text-gray-400 mt-1">Email que aparece como remetente das cobranças</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Texto de Introdução</label>
              <textarea rows={4} value={form.intro_cobranca} onChange={e => setF('intro_cobranca', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
              <p className="text-xs text-gray-400 mt-1">Exibido antes da lista de títulos. Ex: "Prezado(a), ..."</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Texto de Encerramento</label>
              <textarea rows={4} value={form.rodape_cobranca} onChange={e => setF('rodape_cobranca', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
              <p className="text-xs text-gray-400 mt-1">
                Exibido após o total. A assinatura automática ({'{'}nome do consultor{'}'} + GESTÃO A VISTA) é adicionada ao final.
              </p>
            </div>
          </div>

          <button type="submit" disabled={saving}
            className="flex items-center gap-2 px-5 py-2.5 bg-brand-600 hover:bg-brand-700 disabled:opacity-50 text-white font-medium rounded-lg transition text-sm">
            {saving ? <RefreshCw size={15} className="animate-spin" /> : <Save size={15} />}
            {saving ? 'Salvando…' : 'Salvar Template'}
          </button>
        </form>
      )}

      {/* ────────────── ABA: TEMPLATE NOTIFICAÇÃO ──────────────── */}
      {tabAtiva === 'notificacao' && (
        <div className="space-y-6">
          <div className="flex items-start gap-2 bg-blue-50 border border-blue-200 text-blue-800 rounded-lg px-4 py-3 text-xs">
            <Scale size={14} className="flex-shrink-0 mt-0.5" />
            <span>
              Ao clicar em "Notificação Extrajudicial" (na tela de Inadimplência ou no Painel de Risco),
              o sistema pergunta qual dos dois documentos abaixo gerar. Edite aqui o texto de cada um.
            </span>
          </div>

          {/* Pill switch entre os dois templates */}
          <div className="inline-flex rounded-lg border border-gray-200 bg-gray-50 p-1 gap-1">
            {[
              { id: 'inadimplemento', label: 'Notificação de Inadimplemento' },
              { id: 'suspensao', label: 'Ofício de Suspensão' },
            ].map(t => (
              <button key={t.id} type="button" onClick={() => setNotifSubTab(t.id)}
                className={`px-3 py-1.5 text-xs font-medium rounded-md transition ${
                  notifSubTab === t.id ? 'bg-white text-brand-700 shadow-sm' : 'text-gray-500 hover:text-gray-700'
                }`}>
                {t.label}
              </button>
            ))}
          </div>

        {notifSubTab === 'inadimplemento' && (
        <form onSubmit={salvarNotificante} className="space-y-6">
          {notifMsg.texto && (
            <div className={`flex items-center gap-2 px-4 py-3 rounded-lg text-sm ${
              notifMsg.tipo === 'ok'
                ? 'bg-emerald-50 border border-emerald-200 text-emerald-700'
                : 'bg-red-50 border border-red-200 text-red-700'
            }`}>
              {notifMsg.tipo === 'ok' ? <CheckCircle size={16} /> : <AlertCircle size={16} />}
              {notifMsg.texto}
            </div>
          )}

          <div className="flex items-start gap-2 bg-blue-50 border border-blue-200 text-blue-800 rounded-lg px-4 py-3 text-xs">
            <FileText size={14} className="flex-shrink-0 mt-0.5" />
            <span>
              Texto usado ao gerar a Notificação de Inadimplemento. Os campos entre chaves, ex.:{' '}
              <code className="bg-white px-1 rounded">{'{valor_total_fmt}'}</code>,
              são preenchidos automaticamente — mantenha-os exatamente como estão se quiser que o
              dado apareça no lugar. Apague um texto e o item correspondente some da notificação
              (a numeração dos demais se ajusta sozinha).
            </span>
          </div>

          {/* Dados do Notificante */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <Building2 size={16} className="text-brand-500" /> Dados do Notificante (sua empresa)
            </h2>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Razão Social</label>
              <input value={notifForm.razao_social} onChange={e => setNotifField('razao_social', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">CNPJ</label>
                <input value={notifForm.cnpj} onChange={e => setNotifField('cnpj', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Prazo padrão (dias úteis)</label>
                <input type="number" min={1} max={90} value={notifForm.prazo_dias_uteis}
                  onChange={e => setNotifField('prazo_dias_uteis', parseInt(e.target.value) || 5)}
                  className="w-32 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Endereço</label>
              <input value={notifForm.endereco} onChange={e => setNotifField('endereco', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Cidade de origem</label>
                <input value={notifForm.cidade_origem} onChange={e => setNotifField('cidade_origem', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">UF de origem</label>
                <input value={notifForm.uf_origem} onChange={e => setNotifField('uf_origem', e.target.value.toUpperCase())}
                  maxLength={2}
                  className="w-24 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
            </div>
          </div>

          {/* Abertura */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <FileText size={16} className="text-brand-500" /> Abertura — "Considerando, que:"
            </h2>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">
                (i) Quando NÃO há notificação anterior
              </label>
              <textarea rows={4} value={notifForm.textos.item_credora}
                onChange={e => setNotifTexto('item_credora', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
              <p className="text-xs text-gray-400 mt-1">Placeholders: {'{valor_total_fmt}'}, {'{valor_total_extenso}'}</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">
                (i) Quando É uma reiteração — referencia a notificação anterior
              </label>
              <textarea rows={4} value={notifForm.textos.item_anterior_1}
                onChange={e => setNotifTexto('item_anterior_1', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
              <p className="text-xs text-gray-400 mt-1">Placeholders: {'{data_anterior}'}, {'{valor_anterior_fmt}'}, {'{valor_anterior_extenso}'}</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">
                (ii) Complemento da reiteração — inércia da notificada
              </label>
              <textarea rows={3} value={notifForm.textos.item_anterior_2}
                onChange={e => setNotifTexto('item_anterior_2', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
          </div>

          {/* Fundamentação */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <Scale size={16} className="text-brand-500" /> Fundamentação
            </h2>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Mora qualificada</label>
              <textarea rows={3} value={notifForm.textos.item_mora}
                onChange={e => setNotifTexto('item_mora', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">
                Mapa de Risco (só entra quando marcado na hora de gerar)
              </label>
              <textarea rows={3} value={notifForm.textos.item_mapa_risco}
                onChange={e => setNotifTexto('item_mapa_risco', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Equilíbrio econômico-financeiro (art. 37 CF / Lei 14.133)</label>
              <textarea rows={3} value={notifForm.textos.item_equilibrio}
                onChange={e => setNotifTexto('item_equilibrio', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Lei nº 14.133/2021 (art. 137, § 2º, IV)</label>
              <textarea rows={3} value={notifForm.textos.item_lei_14133}
                onChange={e => setNotifTexto('item_lei_14133', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Lei nº 8.666/1993 (art. 78, XV)</label>
              <textarea rows={3} value={notifForm.textos.item_lei_8666}
                onChange={e => setNotifTexto('item_lei_8666', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
          </div>

          {/* Jurisprudência */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <Scale size={16} className="text-brand-500" /> Enunciado e Jurisprudência
            </h2>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Frase de introdução ao Enunciado 6 CJF</label>
              <input value={notifForm.textos.item_enunciado6_intro}
                onChange={e => setNotifTexto('item_enunciado6_intro', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Texto do Enunciado 6 CJF (citação recuada)</label>
              <textarea rows={2} value={notifForm.textos.item_enunciado6_citacao}
                onChange={e => setNotifTexto('item_enunciado6_citacao', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Frase de introdução à jurisprudência</label>
              <input value={notifForm.textos.item_jurisprudencia_intro}
                onChange={e => setNotifTexto('item_jurisprudencia_intro', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Ementas / precedentes (citações recuadas)</label>
              <textarea rows={10} value={notifForm.textos.item_jurisprudencia}
                onChange={e => setNotifTexto('item_jurisprudencia', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
              <p className="text-xs text-gray-400 mt-1">
                Para incluir mais de um precedente, separe cada um com uma linha contendo só{' '}
                <code className="bg-gray-100 px-1 rounded">---</code>. Cada bloco vira uma citação recuada
                própria no documento.
              </p>
            </div>
          </div>

          {/* Encerramento */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <FileText size={16} className="text-brand-500" /> Encerramento
            </h2>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Conclusão (inadimplemento absoluto)</label>
              <textarea rows={3} value={notifForm.textos.item_conclusao}
                onChange={e => setNotifTexto('item_conclusao', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Concessão do prazo</label>
              <textarea rows={3} value={notifForm.textos.item_prazo}
                onChange={e => setNotifTexto('item_prazo', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
              <p className="text-xs text-gray-400 mt-1">Placeholders: {'{prazo_extenso}'}, {'{prazo_dias}'}</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Desconsiderar se já pago</label>
              <textarea rows={2} value={notifForm.textos.item_desconsiderar}
                onChange={e => setNotifTexto('item_desconsiderar', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
          </div>

          <button type="submit" disabled={notifSaving}
            className="flex items-center gap-2 px-5 py-2.5 bg-brand-600 hover:bg-brand-700 disabled:opacity-50 text-white font-medium rounded-lg transition text-sm">
            {notifSaving ? <RefreshCw size={15} className="animate-spin" /> : <Save size={15} />}
            {notifSaving ? 'Salvando…' : 'Salvar Template'}
          </button>
        </form>
        )}

        {notifSubTab === 'suspensao' && (
        <form onSubmit={salvarSuspensao} className="space-y-6">
          {susMsg.texto && (
            <div className={`flex items-center gap-2 px-4 py-3 rounded-lg text-sm ${
              susMsg.tipo === 'ok'
                ? 'bg-emerald-50 border border-emerald-200 text-emerald-700'
                : 'bg-red-50 border border-red-200 text-red-700'
            }`}>
              {susMsg.tipo === 'ok' ? <CheckCircle size={16} /> : <AlertCircle size={16} />}
              {susMsg.texto}
            </div>
          )}

          <div className="flex items-start gap-2 bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-4 py-3 text-xs">
            <FileText size={14} className="flex-shrink-0 mt-0.5" />
            <span>
              Texto usado ao gerar o Ofício de Suspensão de Fornecimento. Reutiliza a Razão Social/CNPJ/Endereço/
              Cidade/UF cadastrados na aba "Notificação de Inadimplemento". Placeholders disponíveis:{' '}
              <code className="bg-white px-1 rounded">{'{razao_social}'}</code>,{' '}
              <code className="bg-white px-1 rounded">{'{razao_social_curta}'}</code>,{' '}
              <code className="bg-white px-1 rounded">{'{valor_total_fmt}'}</code>,{' '}
              <code className="bg-white px-1 rounded">{'{valor_total_extenso}'}</code>,{' '}
              <code className="bg-white px-1 rounded">{'{dias_14133}'}</code>,{' '}
              <code className="bg-white px-1 rounded">{'{dias_8666}'}</code>,{' '}
              <code className="bg-white px-1 rounded">{'{prazo_horas}'}</code> (e as versões "_extenso" de cada um).
            </span>
          </div>

          {/* Contato e assinatura */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <Building2 size={16} className="text-brand-500" /> Contato e Assinatura
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Telefone(s)</label>
                <input value={susForm.telefone} onChange={e => setSusField('telefone', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">E-mail</label>
                <input value={susForm.email} onChange={e => setSusField('email', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
            </div>
            <p className="text-xs text-gray-400">
              Deixe os campos de assinatura abaixo em branco para o documento sair com "(assinatura digital)".
              Preencha apenas se quiser que o nome/cargo/RG/CPF de um signatário específico apareçam impressos.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Nome do signatário</label>
                <input value={susForm.signatario_nome} onChange={e => setSusField('signatario_nome', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Cargo</label>
                <input value={susForm.signatario_cargo} onChange={e => setSusField('signatario_cargo', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">RG</label>
                <input value={susForm.signatario_rg} onChange={e => setSusField('signatario_rg', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">CPF</label>
                <input value={susForm.signatario_cpf} onChange={e => setSusField('signatario_cpf', e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
            </div>
          </div>

          {/* Prazos */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <Scale size={16} className="text-brand-500" /> Prazos e Base Legal
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Dias — Lei 14.133/2021</label>
                <input type="number" min={1} max={365} value={susForm.dias_14133}
                  onChange={e => setSusField('dias_14133', parseInt(e.target.value) || 60)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Dias — Lei 8.666/1993</label>
                <input type="number" min={1} max={365} value={susForm.dias_8666}
                  onChange={e => setSusField('dias_8666', parseInt(e.target.value) || 90)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Prazo p/ regularizar (horas)</label>
                <input type="number" min={1} max={720} value={susForm.prazo_horas}
                  onChange={e => setSusField('prazo_horas', parseInt(e.target.value) || 72)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
            </div>
          </div>

          {/* Corpo do texto */}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <FileText size={16} className="text-brand-500" /> Corpo do Ofício
            </h2>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Introdução</label>
              <textarea rows={4} value={susForm.textos.intro}
                onChange={e => setSusTexto('intro', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Qualificação da credora / débito</label>
              <textarea rows={4} value={susForm.textos.credora}
                onChange={e => setSusTexto('credora', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Solicitação de regularização</label>
              <textarea rows={4} value={susForm.textos.solicitacao}
                onChange={e => setSusTexto('solicitacao', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Aviso de suspensão do fornecimento</label>
              <textarea rows={4} value={susForm.textos.prazo_suspensao}
                onChange={e => setSusTexto('prazo_suspensao', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">Encerramento</label>
              <textarea rows={3} value={susForm.textos.encerramento}
                onChange={e => setSusTexto('encerramento', e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none font-mono resize-y" />
            </div>
          </div>

          <button type="submit" disabled={susSaving}
            className="flex items-center gap-2 px-5 py-2.5 bg-brand-600 hover:bg-brand-700 disabled:opacity-50 text-white font-medium rounded-lg transition text-sm">
            {susSaving ? <RefreshCw size={15} className="animate-spin" /> : <Save size={15} />}
            {susSaving ? 'Salvando…' : 'Salvar Template'}
          </button>
        </form>
        )}
        </div>
      )}

      {/* ────────────── ABA: MANUTENÇÃO DE DADOS ───────────────── */}
      {tabAtiva === 'regras' && <RegrasPainel />}

      {tabAtiva === 'manutencao' && (
        <div className="space-y-6">
          {/* Reprocessar Empenhos */}
          <div className="bg-white rounded-xl shadow-sm border border-amber-100 p-6 space-y-4">
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <Wrench size={16} className="text-amber-500" /> Manutenção de Dados
            </h2>
            <div className="border border-dashed border-amber-200 rounded-lg p-4 space-y-3 bg-amber-50">
              <p className="text-sm font-medium text-amber-800">Re-extrair Empenho/Contrato das Observações de Vendas</p>
              <p className="text-xs text-amber-700">
                Varre todas as vendas onde o campo <strong>Empenho</strong> está vazio mas o campo <strong>OBS DA NOTA</strong> contém
                texto como <em>"EMPENHO: 2025NE2540 - CONTRATO: 90079/2024"</em>. Extrai e preenche automaticamente.
                Use após importar planilhas antigas ou quando o modal de detalhes mostrar "Nenhuma venda encontrada".
              </p>
              <div className="flex items-center gap-3 flex-wrap">
                <button onClick={reprocessarEmpenhos} disabled={reprocessando}
                  className="flex items-center gap-2 px-4 py-2 bg-amber-500 hover:bg-amber-600 disabled:opacity-50 text-white text-sm font-medium rounded-lg transition">
                  {reprocessando ? <RefreshCw size={14} className="animate-spin" /> : <Wrench size={14} />}
                  {reprocessando ? 'Reprocessando…' : 'Reprocessar Empenhos'}
                </button>
                {reprocessMsg && (
                  <span className={`text-sm flex items-center gap-1.5 ${reprocessMsg.tipo === 'ok' ? 'text-emerald-700' : 'text-red-600'}`}>
                    {reprocessMsg.tipo === 'ok' ? <CheckCircle size={14} /> : <AlertCircle size={14} />}
                    {reprocessMsg.texto}
                  </span>
                )}
              </div>
            </div>

            <div className="border border-dashed border-amber-200 rounded-lg p-4 space-y-3 bg-amber-50">
              <p className="text-sm font-medium text-amber-800">Recalcular Reservas (recolapsar duplicadas)</p>
              <p className="text-xs text-amber-700">
                Reaplica a deduplicação nas reservas já salvas, sem precisar reimportar nada. Use quando o
                total de "Registros" da tela de Reservas parecer alto demais.
              </p>
              <div className="flex items-center gap-3 flex-wrap">
                <button onClick={recalcularReservas} disabled={recalculando}
                  className="flex items-center gap-2 px-4 py-2 bg-amber-500 hover:bg-amber-600 disabled:opacity-50 text-white text-sm font-medium rounded-lg transition">
                  {recalculando ? <RefreshCw size={14} className="animate-spin" /> : <Layers size={14} />}
                  {recalculando ? 'Recalculando…' : 'Recalcular Reservas'}
                </button>
                {recalcularMsg && (
                  <span className={`text-sm flex items-center gap-1.5 ${recalcularMsg.tipo === 'ok' ? 'text-emerald-700' : 'text-red-600'}`}>
                    {recalcularMsg.tipo === 'ok' ? <CheckCircle size={14} /> : <AlertCircle size={14} />}
                    {recalcularMsg.texto}
                  </span>
                )}
              </div>
            </div>

            {/* Limpeza dos dados do PNCP — cache, não dado de origem */}
            <div className="border border-dashed border-amber-200 rounded-lg p-4 space-y-3 bg-amber-50">
              <p className="text-sm font-medium text-amber-800 flex items-center gap-2">
                <Radar size={14} /> Apagar dados do PNCP
              </p>
              <p className="text-xs text-amber-700">
                Escolha o que apagar. <strong>Contratos, vendas e reservas nunca são tocados.</strong>{' '}
                O que é resultado de busca volta rodando a varredura de novo; o que é configuração
                exige reimportar a planilha ou recadastrar os CNPJs.
              </p>

              {pncpDados?.ultima_varredura && (
                <p className="text-xs text-amber-600">
                  Última varredura: {String(pncpDados.ultima_varredura).slice(0, 16).replace('T', ' ')}
                </p>
              )}

              {/* Cache x configuração: a distinção evita apagar por engano a
                  lista de produtos achando que é só resultado de busca. */}
              <div className="grid sm:grid-cols-2 gap-4">
                {[true, false].map(ehCache => (
                  <div key={String(ehCache)}>
                    <p className="text-[11px] font-semibold text-amber-800 uppercase tracking-wide mb-1">
                      {ehCache ? 'Resultado de busca — volta sozinho' : 'Configuração — exige reimportar'}
                    </p>
                    <div className="space-y-1">
                      {PNCP_TABELAS.filter(t => t.cache === ehCache).map(t => {
                        const n = pncpDados?.por_tabela?.[t.k] ?? 0
                        return (
                          <label key={t.k}
                            className={`flex items-center gap-2 text-xs ${n ? 'text-amber-800' : 'text-amber-400'}`}>
                            <input type="checkbox" checked={!!pncpAlvos[t.k]} disabled={!n}
                              onChange={e => setPncpAlvos(a => ({ ...a, [t.k]: e.target.checked }))}
                              className="rounded" />
                            {t.rot} <span className="font-semibold">({n.toLocaleString('pt-BR')})</span>
                          </label>
                        )
                      })}
                    </div>
                  </div>
                ))}
              </div>

              <div className="flex items-center gap-3 flex-wrap">
                <button onClick={limparPncp}
                  disabled={pncpLimpando || !PNCP_TABELAS.some(t => pncpAlvos[t.k] && (pncpDados?.por_tabela?.[t.k] ?? 0))}
                  className="flex items-center gap-2 px-4 py-2 bg-amber-500 hover:bg-amber-600 disabled:opacity-50 text-white text-sm font-medium rounded-lg transition">
                  {pncpLimpando ? <RefreshCw size={14} className="animate-spin" /> : <Trash2 size={14} />}
                  {pncpLimpando ? 'Apagando…' : 'Apagar dados do PNCP'}
                </button>
                {pncpMsg && (
                  <span className={`text-sm flex items-center gap-1.5 ${pncpMsg.tipo === 'ok' ? 'text-emerald-700' : 'text-red-600'}`}>
                    {pncpMsg.tipo === 'ok' ? <CheckCircle size={14} /> : <AlertCircle size={14} />}
                    {pncpMsg.texto}
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Zerar Banco */}
          <div className="bg-white rounded-xl shadow-sm border-2 border-red-200 p-6 space-y-4">
            <h2 className="font-semibold text-red-700 flex items-center gap-2">
              <AlertTriangle size={16} className="text-red-500" /> Zona de Risco
            </h2>
            <div className="border border-dashed border-red-300 rounded-lg p-4 space-y-3 bg-red-50">
              <p className="text-sm font-medium text-red-800">Zerar Banco de Dados Completo</p>
              <p className="text-xs text-red-700">
                Apaga os dados de vendas, contratos, reservas, títulos, inadimplência e o histórico de
                arquivos importados. <strong>Não afeta</strong> usuários/login nem as configurações.
              </p>
              <p className="text-xs text-red-800 font-semibold">Esta ação é irreversível.</p>

              <label className="flex items-start gap-2 text-xs text-red-800 bg-white border border-red-200 rounded-lg px-3 py-2 cursor-pointer">
                <input type="checkbox" checked={preservarManuais}
                  onChange={e => setPreservarManuais(e.target.checked)} className="mt-0.5" />
                <span>
                  <strong>Preservar dados preenchidos manualmente</strong> — nº de pacientes, estoques,
                  prioridade/oportunidade e unificações manuais de clientes não serão apagados.
                </span>
              </label>

              <div className="flex items-center gap-3 flex-wrap">
                <input value={zerarInput} onChange={e => setZerarInput(e.target.value)}
                  placeholder={`Digite "${FRASE_CONFIRMACAO_ZERAR}" para habilitar`}
                  className="border border-red-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-red-400 outline-none w-64" />
                <button onClick={zerarBanco}
                  disabled={zerando || zerarInput.trim().toUpperCase() !== FRASE_CONFIRMACAO_ZERAR}
                  className="flex items-center gap-2 px-4 py-2 bg-red-600 hover:bg-red-700 disabled:opacity-40 disabled:cursor-not-allowed text-white text-sm font-medium rounded-lg transition">
                  {zerando ? <RefreshCw size={14} className="animate-spin" /> : <Trash2 size={14} />}
                  {zerando ? 'Zerando…' : 'Zerar Banco de Dados'}
                </button>
                {zerarMsg && (
                  <span className={`text-sm flex items-center gap-1.5 ${zerarMsg.tipo === 'ok' ? 'text-emerald-700' : 'text-red-600'}`}>
                    {zerarMsg.tipo === 'ok' ? <CheckCircle size={14} /> : <AlertCircle size={14} />}
                    {zerarMsg.texto}
                  </span>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ────────────── MODAL: Renomear Consultor ──────────────── */}
      {renameTarget && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md mx-4 p-6">
            <div className="flex items-center gap-3 mb-4">
              <div className="flex-shrink-0 w-10 h-10 rounded-full bg-brand-100 flex items-center justify-center">
                <Edit3 size={20} className="text-brand-600" />
              </div>
              <div>
                <h2 className="text-lg font-bold text-gray-800">Renomear Consultor</h2>
                <p className="text-sm text-gray-500">
                  Alterar nome de <strong>{renameTarget}</strong> para:
                </p>
              </div>
            </div>
            <input value={nomeNovo} onChange={e => setNomeNovo(e.target.value)}
              placeholder="NOVO NOME"
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm font-medium uppercase focus:ring-2 focus:ring-brand-500 outline-none mb-4"
              autoFocus onKeyDown={e => { if (e.key === 'Enter') handleRename() }} />
            {renameMsg && (
              <div className={`flex items-start gap-2 px-3 py-2 rounded-lg text-sm mb-4 ${
                renameMsg.tipo === 'ok'
                  ? 'bg-emerald-50 border border-emerald-200 text-emerald-700'
                  : 'bg-red-50 border border-red-200 text-red-700'
              }`}>
                {renameMsg.tipo === 'ok' ? <CheckCircle size={15} className="mt-0.5 flex-shrink-0" /> : <AlertCircle size={15} className="mt-0.5 flex-shrink-0" />}
                <div>
                  <p>{renameMsg.texto}</p>
                  {renameMsg.stats && (
                    <ul className="text-xs mt-1 list-disc list-inside">
                      {renameMsg.stats.titulos_atualizados !== undefined && <li>{renameMsg.stats.titulos_atualizados} títulos atualizados</li>}
                      {renameMsg.stats.inadimplencia_atualizados !== undefined && <li>{renameMsg.stats.inadimplencia_atualizados} registros de inadimplência atualizados</li>}
                      {renameMsg.stats.usuarios_web_atualizados !== undefined && <li>{renameMsg.stats.usuarios_web_atualizados} usuários web atualizados</li>}
                      {renameMsg.stats.consultores_tabela !== undefined && <li>Tabela de consultores atualizada</li>}
                    </ul>
                  )}
                </div>
              </div>
            )}
            <div className="flex justify-end gap-2">
              <button onClick={() => { setRenameTarget(null); setRenameMsg(null) }}
                className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 rounded-lg transition">Cancelar</button>
              <button onClick={handleRename} disabled={renameLoading || !nomeNovo.trim()}
                className="flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-brand-600 hover:bg-brand-700 disabled:opacity-50 rounded-lg transition">
                {renameLoading ? <RefreshCw size={14} className="animate-spin" /> : <Save size={14} />}
                {renameLoading ? 'Renomeando…' : 'Confirmar'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ────────────── MODAL: Excluir Usuário ─────────────────── */}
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
            <p className="text-xs text-gray-400 mb-4">Esta ação é irreversível.</p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteConfirm(null)}
                className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 rounded-lg transition">Cancelar</button>
              <button onClick={() => handleDeleteUser(deleteConfirm.id)}
                className="px-4 py-2 text-sm font-medium text-white bg-red-600 hover:bg-red-700 rounded-lg transition">Excluir</button>
            </div>
          </div>
        </div>
      )}

      {/* ────────────── MODAL: Criar/Editar Consultor ──────────── */}
      {showConsModal && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg mx-4 p-6 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-bold text-gray-800">
                {showConsModal === 'novo' ? 'Novo Consultor' : `Editar ${showConsModal.nome}`}
              </h2>
              <button onClick={() => { setShowConsModal(null); setConsErr('') }}
                className="p-1 rounded hover:bg-gray-100">
                <X size={18} className="text-gray-400" />
              </button>
            </div>

            <div className="space-y-4">
              {/* Nome (só editável na criação) */}
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Nome do Consultor</label>
                <input value={consForm.nome} onChange={e => setConsForm(f => ({ ...f, nome: e.target.value.toUpperCase() }))}
                  disabled={showConsModal !== 'novo'}
                  placeholder="Ex: NOVO_CONSULTOR"
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm font-medium uppercase focus:ring-2 focus:ring-brand-500 outline-none disabled:bg-gray-100 disabled:text-gray-500" />
              </div>

              {/* UFs (multiselect) */}
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1 flex items-center gap-1">
                  <MapPin size={12} /> UFs (prioridade)
                </label>
                <p className="text-[10px] text-gray-400 mb-2">Selecione as UFs que este consultor cobre.</p>
                <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto p-2 border border-gray-200 rounded-lg">
                  {['AC','AL','AM','AP','BA','CE','DF','ES','GO','MA','MG','MS','MT','PA','PB','PE','PI','PR','RJ','RN','RO','RR','RS','SC','SE','SP','TO'].map(uf => (
                    <label key={uf}
                      className={`flex items-center gap-1 px-2 py-1 rounded text-xs font-medium cursor-pointer transition border ${
                        consForm.ufs.includes(uf)
                          ? 'bg-blue-100 border-blue-300 text-blue-700'
                          : 'bg-white border-gray-200 text-gray-600 hover:border-blue-300'
                      }`}>
                      <input type="checkbox" checked={consForm.ufs.includes(uf)}
                        onChange={() => setConsForm(f => ({
                          ...f,
                          ufs: f.ufs.includes(uf) ? f.ufs.filter(x => x !== uf) : [...f.ufs, uf]
                        }))}
                        className="sr-only" />
                      {uf}
                    </label>
                  ))}
                </div>
              </div>

              {/* Clientes (autocomplete) */}
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1 flex items-center gap-1">
                  <Building2 size={12} /> Clientes Específicos
                </label>
                <p className="text-[10px] text-gray-400 mb-2">
                  Digite o nome do cliente/órgão. Clientes adicionados aqui são removidos do consultor da UF correspondente.
                </p>
                <div className="flex flex-wrap gap-1.5 mb-2">
                  {consForm.clientes.map(cl => (
                    <span key={cl}
                      className="flex items-center gap-1 px-2 py-1 rounded-lg bg-emerald-100 text-emerald-700 text-xs font-medium">
                      {cl}
                      <button onClick={() => setConsForm(f => ({ ...f, clientes: f.clientes.filter(x => x !== cl) }))}
                        className="hover:text-red-500">
                        <X size={11} />
                      </button>
                    </span>
                  ))}
                </div>
                <input
                  placeholder="Digite para buscar cliente..."
                  className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-400 outline-none"
                  onChange={e => {
                    const val = e.target.value.toUpperCase().trim()
                    if (!val) return
                    // Quando seleciona do datalist ou digita exato, adiciona automaticamente
                    if (clientesDisponiveis.includes(val) && !consForm.clientes.includes(val)) {
                      setConsForm(f => ({ ...f, clientes: [...f.clientes, val] }))
                      e.target.value = ''
                    }
                  }}
                  onKeyDown={e => {
                    if (e.key === 'Enter') {
                      e.preventDefault()
                      const val = e.target.value.toUpperCase().trim()
                      if (val && !consForm.clientes.includes(val)) {
                        setConsForm(f => ({ ...f, clientes: [...f.clientes, val] }))
                      }
                      e.target.value = ''
                    }
                  }}
                  list="clientes-datalist" />
                <datalist id="clientes-datalist">
                  {clientesDisponiveis
                    .filter(c => !consForm.clientes.includes(c))
                    .map(c => <option key={c} value={c} />)}
                </datalist>
              </div>

              {consErr && (
                <div className="bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg px-3 py-2 flex items-start gap-2">
                  <AlertCircle size={14} className="flex-shrink-0 mt-0.5" />
                  <span>{consErr}</span>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button onClick={() => { setShowConsModal(null); setConsErr('') }}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 rounded-lg transition">
                  Cancelar
                </button>
                <button onClick={async () => {
                  setConsSaving(true); setConsErr('')
                  try {
                    const isNovo = showConsModal === 'novo'
                    const payload = {
                      nome: consForm.nome,
                      ufs: consForm.ufs,
                      clientes: consForm.clientes,
                    }
                    if (isNovo) {
                      await api.post('/config/consultores', payload)
                    } else {
                      await api.put(`/config/consultores/${encodeURIComponent(showConsModal.nome)}`, payload)
                    }
                    setShowConsModal(null)
                    // Recarrega lista
                    const r = await api.get('/config/consultores')
                    const dados = Array.isArray(r.data) ? r.data : []
                    setConsultores(dados)
                    setConsultoresList(dados.map(c => c.nome))
                  } catch (err) {
                    setConsErr(err.response?.data?.detail || 'Erro ao salvar consultor')
                  } finally {
                    setConsSaving(false)
                  }
                }} disabled={consSaving || !consForm.nome.trim()}
                  className="flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-brand-600 hover:bg-brand-700 disabled:opacity-50 rounded-lg transition">
                  {consSaving ? <RefreshCw size={14} className="animate-spin" /> : <Save size={14} />}
                  {consSaving ? 'Salvando…' : (showConsModal === 'novo' ? 'Criar' : 'Salvar')}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ────────────── MODAL: Excluir Consultor ────────────────── */}
      {deleteConsTarget && (
        <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-sm mx-4 p-6">
            <div className="flex items-center gap-3 mb-4">
              <div className="flex-shrink-0 w-10 h-10 rounded-full bg-red-100 flex items-center justify-center">
                <AlertTriangle size={20} className="text-red-600" />
              </div>
              <div>
                <h2 className="text-lg font-bold text-gray-800">Excluir Consultor</h2>
                <p className="text-sm text-gray-500">
                  Tem certeza que deseja excluir <strong>{deleteConsTarget}</strong>?
                </p>
              </div>
            </div>
            <p className="text-xs text-gray-400 mb-4">
              Esta ação é irreversível. O consultor será removido da lista e não poderá mais ser selecionado.
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteConsTarget(null)}
                className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 rounded-lg transition">Cancelar</button>
              <button onClick={async () => {
                try {
                  await api.delete(`/config/consultores/${encodeURIComponent(deleteConsTarget)}`)
                  setDeleteConsTarget(null)
                  const r = await api.get('/config/consultores')
                  const dados = Array.isArray(r.data) ? r.data : []
                  setConsultores(dados)
                  setConsultoresList(dados.map(c => c.nome))
                } catch (err) {
                  alert(err.response?.data?.detail || 'Erro ao excluir consultor')
                }
              }}
                className="flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-red-600 hover:bg-red-700 rounded-lg transition">
                <Trash2 size={14} /> Excluir
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
