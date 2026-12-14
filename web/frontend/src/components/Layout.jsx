import { Outlet, NavLink, useNavigate, useLocation } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'
import { useConsultor } from '../hooks/useConsultor'
import {
  LayoutDashboard, FileText, BarChart3, ShoppingCart, LogOut, ChevronLeft, ChevronRight,
  Users, Activity, Link2, Warehouse, AlertCircle, Search, Settings, UserCheck, Key, X, Menu, FileSpreadsheet, Store, Pill, ShieldAlert
} from 'lucide-react'
import { useState, useEffect } from 'react'
import { changePassword } from '../api/auth'
import { contarNovidades } from '../api/pncp'
import { getAtualizacao } from '../api/atualizacao'
import { getBadges, marcarBadgeVisto } from '../api/badges'
import { registrarAcao, montarTicket, enviarTicket, drenarFila } from '../utils/errorReporter'

// `badge` = módulo correspondente em /api/badges. A etiqueta mostra o que
// entrou de novo na última importação (ou auditoria) e some quando o usuário
// abre a tela — mesma ideia do contador de novidades do PNCP em Contratos.
const NAV = [
  { to: '/contratos', label: 'Contratos',        icon: FileText },
  { to: '/relatorio', label: 'Reservas', icon: BarChart3, badge: 'reservas' },
  { to: '/auditoria', label: 'Auditoria',        icon: Search, badge: 'auditoria' },
  { to: '/vendas',    label: 'Vendas',           icon: ShoppingCart, badge: 'vendas' },
  { to: '/titulos',   label: 'Títulos',          icon: AlertCircle },
  { to: '/cmm',       label: 'CMM',              icon: Activity },
  { to: '/dashboard-comparativo', label: 'Dash Vendas', icon: LayoutDashboard },
  { to: '/processos-kpi', label: 'Processos KPI', icon: FileSpreadsheet },
  { to: '/mercado', label: 'Mercado', icon: Store },
  { to: '/moleculas', label: 'Moléculas', icon: Pill },
  // Regras de captação por órgão/laboratório (11/11/2026). Fica no menu de
  // todos: supervisor edita, consultor lê. O admin também acha em Configurações.
  { to: '/regras', label: 'Regras', icon: ShieldAlert },
]

/** Hook simples de media query inline */
function useMediaQuery(q) {
  const [match, setMatch] = useState(() => window.matchMedia(q).matches)
  useEffect(() => {
    const mq = window.matchMedia(q)
    const handler = e => setMatch(e.matches)
    mq.addEventListener('change', handler)
    return () => mq.removeEventListener('change', handler)
  }, [q])
  return match
}

/** Modal de troca de senha.
 * `obrigatorio=true` → sem botão de fechar; o usuário só continua após trocar
 * (usado quando o backend sinaliza deve_trocar_senha, ex.: senha padrão antiga).
 */
function ChangePasswordModal({ onClose, onSucesso, obrigatorio = false }) {
  const [current, setCurrent] = useState('')
  const [newPass, setNewPass] = useState('')
  const [confirm, setConfirm] = useState('')
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError(''); setMsg('')
    if (newPass !== confirm) { setError('Senhas não conferem'); return }
    if (newPass.length < 8) { setError('Mínimo 8 caracteres'); return }
    setLoading(true)
    try {
      const r = await changePassword(current, newPass)
      if (r.ok) {
        setMsg('Senha alterada com sucesso!')
        if (onSucesso) onSucesso()
        // 07/12/2026 (Fase 3): com a troca obrigatória pendente, a API
        // respondia 403 às telas por trás do modal. Depois da troca a página
        // recarrega e elas buscam os dados de novo, já com o token novo
        // (guardado em api/auth.js).
        setTimeout(obrigatorio ? () => window.location.reload() : onClose, 1500)
      } else {
        setError(r.error || 'Erro ao alterar senha')
      }
    } catch (err) {
      setError(err.response?.data?.detail || 'Erro ao alterar senha')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50 p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-sm mx-4 p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-gray-800 flex items-center gap-2">
            <Key size={20} className="text-brand-600" />
            Alterar Senha
          </h2>
          {!obrigatorio && (
            <button onClick={onClose} className="p-1 rounded hover:bg-gray-100">
              <X size={18} className="text-gray-400" />
            </button>
          )}
        </div>
        {obrigatorio && (
          <p className="text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 mb-3">
            Por segurança, sua senha ainda é uma senha padrão antiga.
            Você precisa criar uma nova senha para continuar.
          </p>
        )}
        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Senha atual</label>
            <input type="password" required value={current} onChange={e => setCurrent(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Nova senha</label>
            <input type="password" required minLength={8} value={newPass} onChange={e => setNewPass(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Confirmar nova senha</label>
            <input type="password" required minLength={8} value={confirm} onChange={e => setConfirm(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          {error && <div className="bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg px-3 py-2">{error}</div>}
          {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm rounded-lg px-3 py-2">{msg}</div>}
          <button type="submit" disabled={loading}
            className="w-full bg-brand-600 hover:bg-brand-700 disabled:opacity-60 text-white font-semibold py-2 rounded-lg transition">
            {loading ? 'Alterando…' : 'Alterar Senha'}
          </button>
        </form>
      </div>
    </div>
  )
}

/** Modal de reportar erro — o usuário só digita o comentário opcional. */
function ReportErrorModal({ onClose }) {
  const [comentario, setComentario] = useState('')
  const [status, setStatus] = useState('') // '' | 'enviando' | 'ok' | 'erro'

  async function enviar() {
    setStatus('enviando')
    const ticket = montarTicket({ origem: 'reportar', comentario })
    try {
      await enviarTicket(ticket)
      setStatus('ok')
      setTimeout(onClose, 1200)
    } catch {
      setStatus('erro')
    }
  }

  return (
    <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/50 p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md mx-4 p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-gray-800 flex items-center gap-2">
            <AlertCircle size={20} className="text-brand-600" />
            Reportar erro
          </h2>
          <button onClick={onClose} className="p-1 rounded hover:bg-gray-100">
            <X size={18} className="text-gray-400" />
          </button>
        </div>
        <p className="text-sm text-gray-600 mb-3">
          Já vamos enviar automaticamente: tela atual, sua versão do sistema,
          últimas ações e o erro técnico. Se quiser, descreva o que estava
          fazendo:
        </p>
        <textarea
          value={comentario}
          onChange={e => setComentario(e.target.value)}
          rows={4}
          maxLength={4000}
          placeholder="Ex.: estava filtrando contratos quando a tela travou…"
          className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none"
        />
        {status === 'erro' && (
          <p className="text-sm text-red-600 mt-2">
            Não foi possível enviar agora — o relatório ficou na fila e será
            enviado na próxima abertura do sistema.
          </p>
        )}
        <button
          onClick={enviar}
          disabled={status === 'enviando'}
          className="w-full mt-4 bg-brand-600 hover:bg-brand-700 disabled:opacity-60 text-white font-semibold py-2 rounded-lg transition"
        >
          {status === 'enviando' ? 'Enviando…' : 'Enviar relatório'}
        </button>
      </div>
    </div>
  )
}

export default function Layout() {
  const { user, logout, marcarSenhaTrocada } = useAuth()
  const { consultor, setConsultor, limparConsultor } = useConsultor()
  const navigate = useNavigate()
  const location = useLocation()
  const isMobile = useMediaQuery('(max-width: 768px)')
  const [open, setOpen] = useState(!isMobile)
  const [showChangePassword, setShowChangePassword] = useState(false)
  const [showReportError, setShowReportError] = useState(false)

  // Recolhe sidebar automaticamente em telas pequenas
  useEffect(() => { setOpen(!isMobile) }, [isMobile])

  // Troca obrigatória de senha: se o backend sinalizou que a senha ainda é
  // padrão antiga (ou inicial), o modal abre sozinho e não pode ser fechado.
  useEffect(() => {
    if (user?.trocar_senha) setShowChangePassword(true)
  }, [user])

  // Error reporting (pilar 8): registra ações do usuário para contexto do
  // ticket e tenta reenviar pendentes a cada 2 min.
  useEffect(() => {
    const aoClicar = e => {
      const alvo = e.target?.closest('button, a')
      if (alvo) registrarAcao('clique', alvo.textContent?.trim() || alvo.tagName)
    }
    document.addEventListener('click', aoClicar, { capture: true })
    drenarFila()
    const t = setInterval(drenarFila, 2 * 60 * 1000)
    return () => {
      document.removeEventListener('click', aoClicar, { capture: true })
      clearInterval(t)
    }
  }, [])

  // Aviso de escopo fail-closed (pilar de segurança, achado B3/P2 da
  // auditoria de 11/08/2026): o client.js dispara este evento sempre que
  // alguma resposta vier com `aviso_escopo` (backend bloqueou dado por não
  // conseguir aplicar o escopo do usuário com segurança). Mostra um banner
  // fixo até o usuário fechar — troca de tela não deve escondê-lo sozinha,
  // porque o mesmo bloqueio tende a se repetir em outras telas do setor.
  const [avisoEscopo, setAvisoEscopo] = useState('')
  useEffect(() => {
    const aoAvisar = e => setAvisoEscopo(e.detail || '')
    window.addEventListener('oncoprod:aviso-escopo', aoAvisar)
    return () => window.removeEventListener('oncoprod:aviso-escopo', aoAvisar)
  }, [])

  // Atualização do sistema pronta no GitHub (10/12/2026): só o admin (é quem fecha
  // e abre o sistema). O backend olha o GitHub de tempos em tempos e só AVISA; a
  // versão nova é aplicada na próxima abertura (iniciar_rapido.bat). Lê agora e
  // a cada 30 min. Falha de rede/403 não mostra nada (aviso é conveniência).
  const [atualizacaoPronta, setAtualizacaoPronta] = useState(null)
  const ehAdmin = user?.role === 'admin'
  useEffect(() => {
    if (!ehAdmin) return undefined
    let vivo = true
    const ler = () => getAtualizacao()
      .then(r => { if (vivo) setAtualizacaoPronta(r?.disponivel ? r : null) })
      .catch(() => {})
    ler()
    const t = setInterval(ler, 30 * 60 * 1000)
    return () => { vivo = false; clearInterval(t) }
  }, [ehAdmin])

  // Contador de novidades do PNCP. Recarrega ao trocar de rota (barato: lê do
  // cache no banco) e a cada 5 min, para pegar o fim da varredura automática.
  const [novidadesPncp, setNovidadesPncp] = useState(0)
  useEffect(() => {
    let vivo = true
    const ler = () => contarNovidades()
      .then(r => { if (vivo) setNovidadesPncp(r.total ?? 0) })
      .catch(() => {})
    ler()
    const t = setInterval(ler, 5 * 60 * 1000)
    return () => { vivo = false; clearInterval(t) }
  }, [])

  // Etiquetas do menu (reservas novas, achados da auditoria, vendas novas).
  // Recarrega ao trocar de rota, ao trocar de consultor e a cada 5 min. Ao
  // entrar na tela correspondente, marca como vista — o número só volta na
  // próxima importação.
  const [badges, setBadges] = useState({})
  useEffect(() => {
    let vivo = true

    async function carregar() {
      try {
        const dados = await getBadges(consultor)
        if (!vivo) return
        setBadges(dados || {})

        const item = NAV.find(n => n.badge && n.to === location.pathname)
        const modulo = item?.badge
        if (modulo && dados?.[modulo]?.valor) {
          await marcarBadgeVisto(modulo, consultor)
          if (!vivo) return
          setBadges(b => ({ ...b, [modulo]: { ...b[modulo], valor: 0, texto: '' } }))
        }
      } catch { /* etiqueta é enfeite: falhou, segue sem número */ }
    }

    carregar()
    const t = setInterval(carregar, 5 * 60 * 1000)
    return () => { vivo = false; clearInterval(t) }
  }, [location.pathname, consultor])

  // Fase 3B (item d): espera o servidor derrubar a sessão antes de ir ao login
  async function handleLogout() {
    await logout()
    navigate('/login')
  }

  const sidebarWidth = open ? (isMobile ? 'w-64' : 'w-56') : (isMobile ? 'w-0' : 'w-16')
  const showContent = open || !isMobile

  return (
    <div className="flex h-screen bg-gray-100">
      {/* Overlay em mobile */}
      {isMobile && open && (
        <div className="fixed inset-0 z-30 bg-black/50" onClick={() => setOpen(false)} />
      )}

      <aside className={`${sidebarWidth} flex-shrink-0 bg-brand-900 text-white flex flex-col transition-all duration-200 overflow-hidden ${isMobile ? 'fixed z-40 h-full' : 'relative'}`}>
        <div className="flex items-center justify-between px-4 py-4 border-b border-white/10 min-h-[57px]">
          {open && <span className="font-bold text-lg tracking-wide whitespace-nowrap">GESTÃO A VISTA</span>}
          <button onClick={() => setOpen(o => !o)} className="p-1 rounded hover:bg-white/10 flex-shrink-0">
            {isMobile ? <X size={18} /> : (open ? <ChevronLeft size={18} /> : <ChevronRight size={18} />)}
          </button>
        </div>

        <nav className="flex-1 py-4 space-y-1 px-2 overflow-y-auto">
          {NAV.map(({ to, label, icon: Icon, badge }) => (
            <NavLink key={to} to={to} onClick={() => isMobile && setOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                  isActive ? 'bg-brand-600 text-white' : 'text-brand-100 hover:bg-white/10'
                }`
              }>
              <Icon size={18} className="flex-shrink-0" />
              {showContent && label}
              {/* Novidades do PNCP ficam dentro de Contratos; o contador
                  aparece aqui para ser visto de qualquer tela. */}
              {to === '/contratos' && novidadesPncp > 0 && (
                <span className={`px-1.5 py-0.5 rounded-full bg-amber-400 text-brand-900
                                  text-[10px] font-bold leading-none ${showContent ? 'ml-auto' : 'ml-0'}`}
                      title={`${novidadesPncp} novidade(s) no PNCP`}>
                  {novidadesPncp > 99 ? '99+' : novidadesPncp}
                </span>
              )}
              {badge && badges[badge]?.texto && (
                <span className={`px-1.5 py-0.5 rounded-full bg-amber-400 text-brand-900
                                  text-[10px] font-bold leading-none whitespace-nowrap
                                  ${showContent ? 'ml-auto' : 'ml-0'}`}
                      title={badges[badge].titulo}>
                  {badges[badge].texto}
                </span>
              )}
            </NavLink>
          ))}

          {user?.role === 'admin' && (
            <>
              <div className="border-t border-white/10 my-2 mx-2" />
              <NavLink to="/usuarios" onClick={() => isMobile && setOpen(false)}
                className={({ isActive }) => `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${isActive ? 'bg-brand-600 text-white' : 'text-brand-100 hover:bg-white/10'}`}>
                <Users size={18} />{showContent && 'Usuários'}
              </NavLink>
              <NavLink to="/clientes-unificados" onClick={() => isMobile && setOpen(false)}
                className={({ isActive }) => `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${isActive ? 'bg-brand-600 text-white' : 'text-brand-100 hover:bg-white/10'}`}>
                <Link2 size={18} />{showContent && 'Unif. Clientes'}
              </NavLink>
              <NavLink to="/vinculos-orgao" onClick={() => isMobile && setOpen(false)}
                className={({ isActive }) => `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${isActive ? 'bg-brand-600 text-white' : 'text-brand-100 hover:bg-white/10'}`}>
                <Link2 size={18} />{showContent && 'Vínculos PNCP'}
              </NavLink>
              <NavLink to="/ajustes" onClick={() => isMobile && setOpen(false)}
                className={({ isActive }) => `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${isActive ? 'bg-brand-600 text-white' : 'text-brand-100 hover:bg-white/10'}`}>
                <Warehouse size={18} />{showContent && 'Ajustes'}
              </NavLink>
              <NavLink to="/configuracoes" onClick={() => isMobile && setOpen(false)}
                className={({ isActive }) => `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${isActive ? 'bg-brand-600 text-white' : 'text-brand-100 hover:bg-white/10'}`}>
                <Settings size={18} />{showContent && 'Configurações'}
              </NavLink>
            </>
          )}
        </nav>

        <div className="border-t border-white/10 p-3">
          {showContent && (
            <div className="text-xs text-brand-200 mb-2 px-1">
              <div className="font-semibold text-white">{user?.username}</div>
              <div className="capitalize">{user?.role}</div>
              {user?.setor && (
                <div className="text-brand-300 text-[10px] mt-0.5">Setor: {user.setor}</div>
              )}
            </div>
          )}

          {/* Badge do consultor — aparece para admin/supervisor (sem setor fixo) */}
          {showContent && !user?.setor && (
            <div className="mb-2 px-1">
              <div className="flex items-center gap-1.5 text-xs text-brand-200 mb-1">
                <UserCheck size={12} />
                <span>Consultor</span>
              </div>
              <div className="flex items-center gap-1 flex-wrap">
                <span className="inline-block bg-brand-600 text-white text-xs font-semibold px-2.5 py-1 rounded-lg">
                  {consultor || 'TODOS'}
                </span>
                <button
                  onClick={limparConsultor}
                  title="Trocar consultor"
                  className="text-[10px] text-brand-300 hover:text-white underline underline-offset-2 transition"
                >
                  trocar
                </button>
              </div>
            </div>
          )}

          {/* Badge do consultor fixo — só exibe, sem opção de trocar */}
          {showContent && user?.setor && (
            <div className="mb-2 px-1">
              <div className="flex items-center gap-1.5 text-xs text-brand-200 mb-1">
                <UserCheck size={12} />
                <span>Seu setor</span>
              </div>
              <div className="flex items-center gap-1 flex-wrap">
                <span className="inline-block bg-brand-600 text-white text-xs font-semibold px-2.5 py-1 rounded-lg">
                  {user.setor}
                </span>
              </div>
            </div>
          )}

          {/* Botão alterar senha */}
          <button
            onClick={() => setShowChangePassword(true)}
            className="flex items-center gap-2 w-full px-3 py-2 rounded-lg text-sm text-brand-100 hover:bg-white/10 transition"
          >
            <Key size={16} />{showContent && 'Alterar Senha'}
          </button>

          {/* Reportar erro — visível em toda tela (pilar 8) */}
          <button
            onClick={() => setShowReportError(true)}
            title="Reportar um erro ou problema"
            className="flex items-center gap-2 w-full px-3 py-2 rounded-lg text-sm text-amber-300 hover:bg-white/10 transition"
          >
            <AlertCircle size={16} />{showContent && 'Reportar erro'}
          </button>

          <button onClick={handleLogout} className="flex items-center gap-2 w-full px-3 py-2 rounded-lg text-sm text-brand-100 hover:bg-white/10 transition">
            <LogOut size={16} />{showContent && 'Sair'}
          </button>
        </div>
      </aside>

      {/* Coluna principal */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Barra superior — só em telas pequenas. Garante botão para abrir o menu. */}
        {isMobile && (
          <header className="flex items-center gap-3 bg-brand-900 text-white px-4 py-3 shadow-md flex-shrink-0 min-h-[57px]">
            <button
              onClick={() => setOpen(true)}
              aria-label="Abrir menu"
              className="p-1 rounded hover:bg-white/10 flex-shrink-0"
            >
              <Menu size={22} />
            </button>
            <span className="font-bold text-lg tracking-wide whitespace-nowrap">GESTÃO A VISTA</span>
          </header>
        )}
        {avisoEscopo && (
          <div className="flex items-start gap-2 bg-amber-50 border-b border-amber-300 text-amber-800 text-sm px-4 py-2 flex-shrink-0">
            <AlertCircle size={16} className="flex-shrink-0 mt-0.5" />
            <span className="flex-1">{avisoEscopo}</span>
            <button
              onClick={() => setAvisoEscopo('')}
              aria-label="Fechar aviso"
              className="p-0.5 rounded hover:bg-amber-100 flex-shrink-0"
            >
              <X size={14} />
            </button>
          </div>
        )}
        {atualizacaoPronta && (
          <div className="flex items-start gap-2 bg-sky-50 border-b border-sky-300 text-sky-800 text-sm px-4 py-2 flex-shrink-0">
            <AlertCircle size={16} className="flex-shrink-0 mt-0.5" />
            <span className="flex-1">
              Há uma atualização do sistema pronta
              {atualizacaoPronta.commits > 0 ? ` (${atualizacaoPronta.commits} alteraç${atualizacaoPronta.commits === 1 ? 'ão' : 'ões'})` : ''}.
              Para aplicar, feche esta janela do sistema e abra de novo.
            </span>
            <button
              onClick={() => setAtualizacaoPronta(null)}
              aria-label="Fechar aviso de atualização"
              className="p-0.5 rounded hover:bg-sky-100 flex-shrink-0"
            >
              <X size={14} />
            </button>
          </div>
        )}
        <main className="flex-1 overflow-y-auto min-w-0"><Outlet /></main>
      </div>

      {showChangePassword && (
        <ChangePasswordModal
          obrigatorio={!!user?.trocar_senha}
          onSucesso={marcarSenhaTrocada}
          onClose={() => setShowChangePassword(false)}
        />
      )}

      {showReportError && (
        <ReportErrorModal onClose={() => setShowReportError(false)} />
      )}
    </div>
  )
}
