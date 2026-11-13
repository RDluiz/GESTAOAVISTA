/**
 * Painel de REGRAS — por órgão e por laboratório (11/11/2026, pedido do Luiz).
 *
 * As regras de captação viviam em planilha (portal Oncolicita). Aqui viram
 * cadastro editável: admin e supervisor editam, consultor só lê. A regra de
 * órgão aparece como aviso nas telas de editais (coluna REGRA em
 * Oportunidades e Prospecção) — ver utils/regras.js para como ela acha o órgão.
 *
 * Mora em dois lugares: aba "Regras" de Configurações (admin) e a página
 * /regras do menu (para o supervisor editar e o consultor consultar, já que
 * Configurações é só do admin).
 */
import { useEffect, useMemo, useState } from 'react'
import { Plus, Save, X, Edit3, Ban, RefreshCw, AlertTriangle, Building2, FlaskConical } from 'lucide-react'
import api from '../api/client'
import { TIPOS_REGRA, regraAvisa } from '../utils/regras'
import { invalidarRegras } from '../hooks/useRegrasOrgao'

const VAZIO_ORGAO = { orgao: '', uf: '', regional: '', tipo: 'ATENCAO', texto: '', cnpjs: '', termos: '' }
const VAZIO_LAB = { laboratorio: '', status: '', credenciamento: '', quem_solicita: '', regionalizacao: '', contas_diretas: '', obs: '' }

const CAMPOS_LAB = [
  ['laboratorio', 'Laboratório', 'ex.: NOVARTIS'],
  ['status', 'Status', 'ATIVO / OBSOLETO'],
  ['credenciamento', 'Canal de credenciamento', 'DOL/SOLUTION, WINNER, ESSENCIZ, E-MAIL…'],
  ['quem_solicita', 'Regionalizado ou quem solicita primeiro?', 'REGIONALIZADO / PRIMEIRO A SOLICITAR'],
  ['regionalizacao', 'Regionalização da Oncoprod', 'ex.: NÍVEL BRASIL, SE/CEO/SUL/NORTE'],
  ['contas_diretas', 'Contas que o laboratório atende direto', 'ex.: DLOG, SES CE'],
  ['obs', 'Observação', ''],
]

const inputCls = 'w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none'

function Campo({ rotulo, dica, children }) {
  return (
    <label className="block">
      <span className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">{rotulo}</span>
      {children}
      {dica && <span className="block text-[11px] text-gray-400 mt-1">{dica}</span>}
    </label>
  )
}

function Selo({ tipo }) {
  const t = TIPOS_REGRA[tipo] || { rotulo: tipo, cor: 'bg-gray-100 text-gray-600 border-gray-200' }
  return <span className={'inline-block px-2 py-0.5 rounded border text-[11px] font-semibold whitespace-nowrap ' + t.cor}>{t.rotulo}</span>
}

export default function RegrasPainel() {
  const [aba, setAba] = useState('orgaos')
  const [orgaos, setOrgaos] = useState([])
  const [labs, setLabs] = useState([])
  const [podeEditar, setPodeEditar] = useState(false)
  const [loading, setLoading] = useState(false)
  const [erro, setErro] = useState('')
  const [form, setForm] = useState(null)       // null = fechado; objeto = criando/editando
  const [salvando, setSalvando] = useState(false)
  const [busca, setBusca] = useState('')
  const [fUf, setFUf] = useState('')
  const [fTipo, setFTipo] = useState('')

  function carregar() {
    setLoading(true); setErro('')
    Promise.all([api.get('/regras/orgaos'), api.get('/regras/laboratorios')])
      .then(([o, l]) => {
        setOrgaos(o.data.dados || []); setLabs(l.data.dados || [])
        setPodeEditar(!!o.data.pode_editar)
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }
  useEffect(() => { carregar() }, [])

  function trocarAba(a) { setAba(a); setForm(null); setErro(''); setBusca('') }

  async function salvar() {
    setSalvando(true); setErro('')
    try {
      await api.post(aba === 'orgaos' ? '/regras/orgaos' : '/regras/laboratorios', form)
      invalidarRegras()
      setForm(null); carregar()
    } catch (e) {
      setErro(e.response?.data?.detail || String(e))
    } finally { setSalvando(false) }
  }

  async function desativar(r) {
    const nome = aba === 'orgaos' ? r.orgao : r.laboratorio
    if (!window.confirm('Desativar a regra de "' + nome + '"? Ela sai dos avisos, mas o registro fica guardado.')) return
    try {
      await api.post((aba === 'orgaos' ? '/regras/orgaos/' : '/regras/laboratorios/') + r.id + '/desativar')
      invalidarRegras(); carregar()
    } catch (e) { setErro(e.response?.data?.detail || String(e)) }
  }

  const ufs = useMemo(() => [...new Set(orgaos.map(r => r.uf).filter(Boolean))].sort(), [orgaos])
  const q = busca.trim().toUpperCase()
  const orgaosVisiveis = useMemo(() => orgaos.filter(r =>
    (!fUf || r.uf === fUf) && (!fTipo || r.tipo === fTipo) &&
    (!q || [r.orgao, r.texto, r.cnpjs, r.termos].join(' ').toUpperCase().includes(q))
  ), [orgaos, fUf, fTipo, q])
  const labsVisiveis = useMemo(() => labs.filter(r =>
    !q || Object.values(r).join(' ').toUpperCase().includes(q)
  ), [labs, q])
  const semAviso = orgaos.filter(r => !regraAvisa(r)).length

  const set = (k, v) => setForm(f => ({ ...f, [k]: v }))

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="flex rounded-lg border border-gray-200 overflow-hidden text-sm font-medium">
          <button onClick={() => trocarAba('orgaos')}
            className={'flex items-center gap-2 px-4 py-2 transition ' + (aba === 'orgaos' ? 'bg-brand-600 text-white' : 'bg-white text-gray-600 hover:bg-gray-50')}>
            <Building2 size={15} /> Órgãos ({orgaos.length})
          </button>
          <button onClick={() => trocarAba('labs')}
            className={'flex items-center gap-2 px-4 py-2 transition border-l border-gray-200 ' + (aba === 'labs' ? 'bg-brand-600 text-white' : 'bg-white text-gray-600 hover:bg-gray-50')}>
            <FlaskConical size={15} /> Laboratórios ({labs.length})
          </button>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={carregar} disabled={loading}
            className="flex items-center gap-2 px-3 py-2 border border-gray-300 text-gray-600 text-sm rounded-lg hover:bg-gray-50 disabled:opacity-50">
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Atualizar
          </button>
          {podeEditar && !form && (
            <button onClick={() => setForm(aba === 'orgaos' ? { ...VAZIO_ORGAO } : { ...VAZIO_LAB })}
              className="flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg">
              <Plus size={15} /> Nova regra
            </button>
          )}
        </div>
      </div>

      {!podeEditar && !loading && (
        <p className="text-xs text-gray-500">Somente leitura. Quem edita as regras é o administrador ou o supervisor.</p>
      )}

      {erro && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-3 text-sm text-red-700">
          <AlertTriangle size={16} className="flex-shrink-0 mt-0.5" /><p>{erro}</p>
        </div>
      )}

      {form && aba === 'orgaos' && (
        <div className="bg-white rounded-xl shadow-sm border border-brand-100 p-5 space-y-4">
          <h3 className="font-semibold text-gray-700">{form.id ? 'Editar regra do órgão' : 'Nova regra de órgão'}</h3>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="md:col-span-2">
              <Campo rotulo="Órgão (como vocês chamam)">
                <input className={inputCls} value={form.orgao || ''} onChange={e => set('orgao', e.target.value)} placeholder="ex.: SES AL" />
              </Campo>
            </div>
            <Campo rotulo="UF">
              <input className={inputCls} maxLength={2} value={form.uf || ''} onChange={e => set('uf', e.target.value.toUpperCase())} placeholder="AL" />
            </Campo>
            <Campo rotulo="Tipo">
              <select className={inputCls} value={form.tipo} onChange={e => set('tipo', e.target.value)}>
                {Object.entries(TIPOS_REGRA).map(([k, t]) => <option key={k} value={k}>{t.rotulo}</option>)}
              </select>
            </Campo>
          </div>
          <Campo rotulo="Regra (o texto que aparece no aviso)">
            <textarea className={inputCls} rows={2} value={form.texto || ''} onChange={e => set('texto', e.target.value)} />
          </Campo>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Campo rotulo="CNPJs do órgão" dica="Separados por vírgula. É o jeito mais seguro de o aviso achar o órgão.">
              <input className={inputCls} value={form.cnpjs || ''} onChange={e => set('cnpjs', e.target.value)} placeholder="12.200.259/0001-65, 11.659.171/0001-43" />
            </Campo>
            <Campo rotulo="Palavras do nome" dica='Todas precisam estar no nome do órgão, na UF acima. Alternativas com ";" — ex.: SECRETARIA ESTADO SAUDE; FUNDO ESTADUAL SAUDE'>
              <input className={inputCls} value={form.termos || ''} onChange={e => set('termos', e.target.value)} />
            </Campo>
          </div>
          <div className="flex gap-2">
            <button onClick={salvar} disabled={salvando}
              className="flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg disabled:opacity-50">
              <Save size={15} /> {salvando ? 'Salvando…' : 'Salvar'}
            </button>
            <button onClick={() => { setForm(null); setErro('') }}
              className="flex items-center gap-2 px-4 py-2 border border-gray-300 text-gray-600 text-sm rounded-lg hover:bg-gray-50">
              <X size={15} /> Cancelar
            </button>
          </div>
        </div>
      )}

      {form && aba === 'labs' && (
        <div className="bg-white rounded-xl shadow-sm border border-brand-100 p-5 space-y-4">
          <h3 className="font-semibold text-gray-700">{form.id ? 'Editar regra do laboratório' : 'Nova regra de laboratório'}</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {CAMPOS_LAB.map(([k, rot, ph]) => (
              <Campo key={k} rotulo={rot}>
                <input className={inputCls} value={form[k] || ''} onChange={e => set(k, e.target.value)} placeholder={ph} />
              </Campo>
            ))}
          </div>
          <div className="flex gap-2">
            <button onClick={salvar} disabled={salvando}
              className="flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg disabled:opacity-50">
              <Save size={15} /> {salvando ? 'Salvando…' : 'Salvar'}
            </button>
            <button onClick={() => { setForm(null); setErro('') }}
              className="flex items-center gap-2 px-4 py-2 border border-gray-300 text-gray-600 text-sm rounded-lg hover:bg-gray-50">
              <X size={15} /> Cancelar
            </button>
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl shadow-sm border border-gray-200">
        <div className="flex flex-wrap items-center gap-3 px-4 py-3 border-b border-gray-100">
          <input value={busca} onChange={e => setBusca(e.target.value)} placeholder="Buscar…"
            className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm w-64 focus:ring-2 focus:ring-brand-500 outline-none" />
          {aba === 'orgaos' && (
            <>
              <select value={fUf} onChange={e => setFUf(e.target.value)} className="border border-gray-300 rounded-lg px-2 py-1.5 text-sm">
                <option value="">Todas as UFs</option>
                {ufs.map(u => <option key={u} value={u}>{u}</option>)}
              </select>
              <select value={fTipo} onChange={e => setFTipo(e.target.value)} className="border border-gray-300 rounded-lg px-2 py-1.5 text-sm">
                <option value="">Todos os tipos</option>
                {Object.entries(TIPOS_REGRA).map(([k, t]) => <option key={k} value={k}>{t.rotulo}</option>)}
              </select>
              {semAviso > 0 && (
                <span className="text-xs text-amber-700" title="Regra sem CNPJ e sem palavras do nome (ou sem UF): fica no painel, mas nenhuma tela consegue ligar a regra a um edital.">
                  {semAviso} regra(s) sem como avisar — falta CNPJ ou palavras do nome
                </span>
              )}
            </>
          )}
        </div>
        <div className="overflow-x-auto">
          {aba === 'orgaos' ? (
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-[11px] uppercase tracking-wide text-gray-500">
                <tr>
                  <th className="text-left px-3 py-2">Órgão</th><th className="text-left px-3 py-2">UF</th>
                  <th className="text-left px-3 py-2">Tipo</th><th className="text-left px-3 py-2">Regra</th>
                  <th className="text-left px-3 py-2">Como o aviso acha o órgão</th>
                  <th className="text-left px-3 py-2">Última alteração</th>{podeEditar && <th />}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {orgaosVisiveis.map(r => (
                  <tr key={r.id} className="hover:bg-gray-50 align-top">
                    <td className="px-3 py-2 font-medium text-gray-800">{r.orgao}</td>
                    <td className="px-3 py-2">{r.uf}</td>
                    <td className="px-3 py-2"><Selo tipo={r.tipo} /></td>
                    <td className="px-3 py-2 text-gray-700 max-w-md">{r.texto}</td>
                    <td className="px-3 py-2 text-xs text-gray-500 max-w-xs">
                      {regraAvisa(r)
                        ? <>{r.cnpjs && <div>CNPJ: {r.cnpjs}</div>}{r.termos && <div>Nome: {r.termos}</div>}</>
                        : <span className="text-amber-700">sem CNPJ nem palavras — não avisa</span>}
                    </td>
                    <td className="px-3 py-2 text-xs text-gray-400 whitespace-nowrap">
                      {(r.alterado_por || r.criado_por || '')}<br />{String(r.alterado_em || r.criado_em || '').slice(0, 10).split('-').reverse().join('/')}
                    </td>
                    {podeEditar && (
                      <td className="px-3 py-2 whitespace-nowrap text-right">
                        <button onClick={() => { setForm({ ...VAZIO_ORGAO, ...r }); setErro('') }} title="Editar"
                          className="p-1.5 rounded text-gray-400 hover:text-brand-700 hover:bg-brand-50"><Edit3 size={15} /></button>
                        <button onClick={() => desativar(r)} title="Desativar"
                          className="p-1.5 rounded text-gray-400 hover:text-red-600 hover:bg-red-50"><Ban size={15} /></button>
                      </td>
                    )}
                  </tr>
                ))}
                {!orgaosVisiveis.length && (
                  <tr><td colSpan={7} className="px-3 py-8 text-center text-gray-400">{loading ? 'Carregando…' : 'Nenhuma regra de órgão.'}</td></tr>
                )}
              </tbody>
            </table>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-[11px] uppercase tracking-wide text-gray-500">
                <tr>
                  {CAMPOS_LAB.map(([k, rot]) => <th key={k} className="text-left px-3 py-2">{rot}</th>)}
                  {podeEditar && <th />}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {labsVisiveis.map(r => (
                  <tr key={r.id} className="hover:bg-gray-50 align-top">
                    {CAMPOS_LAB.map(([k]) => (
                      <td key={k} className={'px-3 py-2 ' + (k === 'laboratorio' ? 'font-medium text-gray-800' : 'text-gray-700')}>{r[k]}</td>
                    ))}
                    {podeEditar && (
                      <td className="px-3 py-2 whitespace-nowrap text-right">
                        <button onClick={() => { setForm({ ...VAZIO_LAB, ...r }); setErro('') }} title="Editar"
                          className="p-1.5 rounded text-gray-400 hover:text-brand-700 hover:bg-brand-50"><Edit3 size={15} /></button>
                        <button onClick={() => desativar(r)} title="Desativar"
                          className="p-1.5 rounded text-gray-400 hover:text-red-600 hover:bg-red-50"><Ban size={15} /></button>
                      </td>
                    )}
                  </tr>
                ))}
                {!labsVisiveis.length && (
                  <tr><td colSpan={CAMPOS_LAB.length + 1} className="px-3 py-8 text-center text-gray-400">
                    {loading ? 'Carregando…' : 'Nenhuma regra de laboratório cadastrada ainda.'}
                  </td></tr>
                )}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}
