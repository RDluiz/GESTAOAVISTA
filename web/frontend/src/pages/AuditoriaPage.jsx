import { isoLocal, linhaCSV } from '../utils/format'
import { useState, useRef, useEffect } from 'react'
import api from '../api/client'
import { AlertTriangle, RefreshCw, DownloadCloud, Loader2, CheckCircle, X, Search, Mail, EyeOff, Eye, Clock } from 'lucide-react'

export default function AuditoriaPage() {
  const [outlookDisp, setOutlookDisp] = useState(null)
  const [loading, setLoading] = useState(false)
  const [progress, setProgress] = useState('')
  const [msgs, setMsgs] = useState([])
  const [resultado, setResultado] = useState(null) // null | {total, dados[]} | 'ok_vazio' | string erro
  const [ultimaAuditoria, setUltimaAuditoria] = useState(null) // {data_hora, data_auditoria}
  const [carregandoSalvo, setCarregandoSalvo] = useState(true)
  const [abrindo, setAbrindo] = useState(null)
  const [ignorados, setIgnorados] = useState(() => {
    try { return JSON.parse(localStorage.getItem('auditoria_ignorados') || '[]') } catch { return [] }
  })
  const [mostrarIgnorados, setMostrarIgnorados] = useState(false)
  const [dataLimite, setDataLimite] = useState(() => {
    const d = new Date(); d.setDate(d.getDate() - 15)
    return isoLocal(d)   // local, não UTC — ver comentário em utils/format.js
  })
  const dataLimiteTocadaRef = useRef(false)
  const abortRef = useRef(null)

  // Carrega último resultado salvo e status do Outlook ao montar
  useEffect(() => {
    api.get('/auditoria/outlook_disponivel')
      .then(r => setOutlookDisp(r.data.disponivel))
      .catch(() => setOutlookDisp(false))

    // O default acima (15 dias) é só o chute inicial até a config carregar.
    // Antes esse hardcode nunca era corrigido: mesmo configurando "Dias para
    // Auditoria" = 30 em Configurações, a tela continuava sugerindo só 15
    // dias — e um e-mail com empenho recebido entre os dois prazos ficava de
    // fora da varredura sem nenhum aviso.
    api.get('/config/')
      .then(r => {
        if (dataLimiteTocadaRef.current) return
        const dias = Number(r.data?.auditoria?.dias) || 15
        const d = new Date(); d.setDate(d.getDate() - dias)
        // toISOString devolveria AMANHÃ das 21h à meia-noite: a janela de
        // auditoria encolhia um dia e o e-mail mais antigo sumia sem aviso.
        setDataLimite(isoLocal(d))
      })
      .catch(() => {})

    api.get('/auditoria/ultimo_resultado')
      .then(r => {
        const data = r.data
        setUltimaAuditoria({ data_hora: data.data_hora, data_auditoria: data.data_auditoria })
        if (data.total > 0 && data.dados?.length > 0) {
          setResultado({ total: data.total, dados: data.dados })
        } else if (data.total === 0 && data.data_hora) {
          setResultado('ok_vazio')
        }
      })
      .catch(() => {})
      .finally(() => setCarregandoSalvo(false))

    return () => { abortRef.current?.abort() }
  }, [])

  function iniciar() {
    abortRef.current?.abort()
    setLoading(true)
    setMsgs([])
    setResultado(null)
    setProgress('Iniciando auditoria...')

    const controller = new AbortController()
    abortRef.current = controller
    const token = localStorage.getItem('oncoprod_token')

    const dataStr = dataLimite.split('-').reverse().join('/')
    fetch('/api/auditoria/?data_limite=' + encodeURIComponent(dataStr), {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
    }).then(async res => {
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const parts = buf.split('\n\n')
        buf = parts.pop()
        for (const part of parts) {
          if (!part.startsWith('data: ')) continue
          try {
            const evt = JSON.parse(part.slice(6))
            setMsgs(m => [...m, evt.texto])
            setProgress(evt.texto)
            if (evt.tipo === 'ok') {
              // Registra data/hora desta auditoria
              const agora = new Date()
              const dataHora = agora.toLocaleString('pt-BR')
              setUltimaAuditoria({ data_hora: dataHora, data_auditoria: dataHora })
              // Tenta parsear como JSON (resultado) ou string (vazio)
              try {
                const dados = JSON.parse(evt.texto)
                setResultado(dados)
              } catch {
                setResultado('ok_vazio')
              }
              setProgress('')
            }
            if (evt.tipo === 'erro') {
              setResultado(evt.texto)
              setProgress('')
            }
            if (evt.tipo === 'fim') {
              // Use functional update para evitar race condition do closure
              setResultado(prev => prev || 'ok_vazio')
              setProgress('')
            }
          } catch {}
        }
      }
    }).catch(err => {
      if (err.name === 'AbortError') return
      setResultado(`Erro: ${err.message}`)
      setProgress('')
    }).finally(() => {
      // Só reseta loading se não foi abortado
      setLoading(false)
    })
  }

  function ignorarEmpenho(empenho) {
    setIgnorados(prev => {
      const novo = [...new Set([...prev, empenho])]
      localStorage.setItem('auditoria_ignorados', JSON.stringify(novo))
      return novo
    })
  }

  function cancelar() {
    abortRef.current?.abort()
    setLoading(false)
    setProgress('')
  }

  async function abrirEmail(row) {
    setAbrindo(row.EMPENHO_ACHADO || row.DATA)
    try {
      const r = await api.post('/auditoria/abrir_email', {
        entry_id: row.OUTLOOK_ENTRYID,
        store_id: row.OUTLOOK_STOREID || '',
      })
      // Não mostra toast — o Outlook já abriu
    } catch (e) {
      alert('Erro ao abrir e-mail: ' + (e.response?.data?.detail || e.message))
    } finally {
      setAbrindo(null)
    }
  }

  function exportarExcel() {
    if (!resultado || resultado === 'ok_vazio' || typeof resultado === 'string') return
    const cols = ['DATA', 'REMETENTE', 'EMPENHO ACHADO', 'ASSUNTO', 'ORIGEM']
    const cabecalho = linhaCSV(cols)
    const linhas = resultado.dados.map(row => linhaCSV(cols.map(c => row[c] ?? '')))
    const csv = '﻿' + [cabecalho, ...linhas].join('\r\n')
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `Auditoria_${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  const temResultados = resultado && typeof resultado === 'object' && resultado.total > 0
  const dadosAtivos   = temResultados ? resultado.dados.filter(r => !ignorados.includes(r['EMPENHO ACHADO'])) : []
  const dadosIgnorados = temResultados ? resultado.dados.filter(r => ignorados.includes(r['EMPENHO ACHADO'])) : []

  return (
    <div className="p-8 space-y-5">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Search size={22} className="text-brand-600" />
            Auditoria Outlook
          </h1>
          <p className="text-gray-500 text-sm mt-0.5">
            Varre e-mails do Outlook e identifica empenhos que não estão na base de reservas
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Data limite</label>
            <input type="date" value={dataLimite}
              onChange={e => { dataLimiteTocadaRef.current = true; setDataLimite(e.target.value) }}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>

          {ultimaAuditoria?.data_hora && !loading && (
            <div className="flex items-center gap-1.5 px-3 py-2 bg-gray-50 border border-gray-200 rounded-lg text-xs text-gray-500 whitespace-nowrap">
              <Clock size={13} />
              <span>Última auditoria: <strong>{ultimaAuditoria.data_hora}</strong></span>
            </div>
          )}
        </div>
        {outlookDisp && !loading && !temResultados && (
          <button onClick={iniciar}
            className="flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium rounded-lg transition">
            <DownloadCloud size={15} />
            Iniciar Auditoria
          </button>
        )}
      </div>

      {/* Status do Outlook */}
      {outlookDisp === false && (
        <div className="flex items-start gap-3 bg-amber-50 border border-amber-200 rounded-xl p-4 text-sm text-amber-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
          <div>
            <p className="font-medium">Outlook não disponível</p>
            <p className="mt-0.5">O win32com não está instalado ou o Outlook não está acessível nesta máquina.</p>
          </div>
        </div>
      )}

      {/* Carregando resultado salvo */}
      {carregandoSalvo && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-10 text-center">
          <Loader2 size={32} className="text-gray-300 mx-auto mb-3 animate-spin" />
          <p className="text-gray-400 text-sm">Carregando última auditoria...</p>
        </div>
      )}

      {/* Sem resultados ainda (nunca executou auditoria) */}
      {!carregandoSalvo && !loading && !resultado && !temResultados && outlookDisp && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-10 text-center">
          <Search size={32} className="text-gray-300 mx-auto mb-3" />
          <p className="text-gray-500 font-medium">Pronto para auditar</p>
          <p className="text-gray-400 text-sm mt-1">
            Clique em "Iniciar Auditoria" para varrer os e-mails no Outlook
            e comparar com a base de reservas.
          </p>
        </div>
      )}

      {/* Loading state */}
      {loading && (
        <div className="space-y-3">
          <div className="flex items-center gap-3 text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-xl px-5 py-4">
            <Loader2 size={20} className="animate-spin" />
            <div>
              <p className="text-sm font-medium">Auditando e-mails do Outlook...</p>
              <p className="text-xs text-emerald-600 mt-0.5">{progress}</p>
            </div>
          </div>
          {msgs.length > 0 && (
            <div className="bg-gray-50 rounded-lg border border-gray-200 max-h-48 overflow-y-auto p-3 space-y-1">
              {msgs.map((msg, i) => (
                <p key={i} className="text-xs text-gray-600 leading-relaxed">{msg}</p>
              ))}
            </div>
          )}
          <button onClick={cancelar}
            className="text-sm text-red-600 hover:text-red-700 underline">
            Cancelar
          </button>
        </div>
      )}

      {/* Resultado vazio (tudo certo) */}
      {!loading && resultado === 'ok_vazio' && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-8 text-center">
          <CheckCircle size={40} className="text-emerald-500 mx-auto mb-3" />
          <p className="text-emerald-700 text-lg font-bold">Tudo certo!</p>
          <p className="text-emerald-600 text-sm mt-1">Nenhum empenho faltante encontrado.</p>
          <button onClick={iniciar}
            className="mt-4 flex items-center gap-2 mx-auto px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium rounded-lg transition">
            <RefreshCw size={14} /> Nova Auditoria
          </button>
        </div>
      )}

      {/* Resultado erro */}
      {!loading && typeof resultado === 'string' && resultado !== 'ok_vazio' && (
        <div className="bg-red-50 border border-red-200 rounded-xl p-6">
          <div className="flex items-start gap-3">
            <AlertTriangle size={20} className="flex-shrink-0 text-red-500" />
            <div>
              <p className="font-medium text-red-700">Erro na auditoria</p>
              <p className="text-sm text-red-600 mt-1">{resultado}</p>
            </div>
          </div>
          <button onClick={iniciar}
            className="mt-4 flex items-center gap-2 px-4 py-2 bg-red-600 hover:bg-red-700 text-white text-sm font-medium rounded-lg transition">
            <RefreshCw size={14} /> Tentar Novamente
          </button>
        </div>
      )}

      {/* Tabela de resultados */}
      {!loading && temResultados && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <AlertTriangle size={20} className="text-red-500" />
              <p className="text-red-700 font-bold text-lg">
                {dadosAtivos.length} empenho(s) faltante(s) encontrado(s)
                {dadosIgnorados.length > 0 && (
                  <span className="ml-2 text-sm font-normal text-gray-400">
                    ({dadosIgnorados.length} ignorado{dadosIgnorados.length > 1 ? 's' : ''})
                  </span>
                )}
              </p>
            </div>
            <div className="flex gap-2">
              <button onClick={exportarExcel}
                className="flex items-center gap-1.5 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition">
                <DownloadCloud size={14} /> Baixar CSV
              </button>
              <button onClick={iniciar}
                className="flex items-center gap-1.5 px-4 py-2 border border-gray-200 text-gray-600 rounded-lg text-sm hover:bg-gray-50 transition">
                <RefreshCw size={14} /> Nova Auditoria
              </button>
            </div>
          </div>

          <div className="bg-white rounded-xl shadow-sm overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 border-b">
                <tr>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">DATA</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">REMETENTE</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">EMPENHO ACHADO</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">ASSUNTO</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">ORIGEM</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 whitespace-nowrap">AÇÃO</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {dadosAtivos.map((row, i) => (
                  <tr key={i} className="hover:bg-red-50 transition-colors">
                    <td className="px-4 py-2.5 text-gray-700 whitespace-nowrap">{row.DATA || ''}</td>
                    <td className="px-4 py-2.5 text-gray-700 max-w-xs truncate">{row.REMETENTE || ''}</td>
                    <td className="px-4 py-2.5 font-mono font-bold text-red-700 whitespace-nowrap">{row['EMPENHO ACHADO'] || ''}</td>
                    <td className="px-4 py-2.5 text-gray-600 max-w-sm truncate" title={row.ASSUNTO || ''}>{row.ASSUNTO || ''}</td>
                    <td className="px-4 py-2.5 text-gray-600">{row.ORIGEM || ''}</td>
                    <td className="px-4 py-2.5">
                      <div className="flex items-center gap-2">
                        {row.OUTLOOK_ENTRYID ? (
                          <button onClick={() => abrirEmail(row)} disabled={abrindo === (row['EMPENHO ACHADO'] || row.DATA)}
                            className="flex items-center gap-1 text-xs text-brand-600 hover:text-brand-700 disabled:opacity-50">
                            {abrindo === (row['EMPENHO ACHADO'] || row.DATA)
                              ? <Loader2 size={12} className="animate-spin" />
                              : <Mail size={12} />}
                            Abrir E-mail
                          </button>
                        ) : (
                          <span className="text-xs text-gray-400">—</span>
                        )}
                        <button
                          onClick={() => ignorarEmpenho(row['EMPENHO ACHADO'])}
                          title="Marcar como já cadastrado — não aparecerá na próxima auditoria"
                          className="flex items-center gap-1 text-xs text-gray-400 hover:text-amber-600 border border-gray-200 hover:border-amber-300 rounded px-1.5 py-0.5 transition-colors">
                          <EyeOff size={11} /> Ignorar
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}

                {dadosIgnorados.length > 0 && (
                  <>
                    <tr>
                      <td colSpan={6} className="px-4 py-2">
                        <button
                          onClick={() => setMostrarIgnorados(v => !v)}
                          className="flex items-center gap-1.5 text-xs text-gray-400 hover:text-gray-600 transition-colors">
                          {mostrarIgnorados ? <Eye size={12} /> : <EyeOff size={12} />}
                          {mostrarIgnorados ? 'Ocultar' : 'Mostrar'} {dadosIgnorados.length} ignorado{dadosIgnorados.length > 1 ? 's' : ''}
                        </button>
                      </td>
                    </tr>
                    {mostrarIgnorados && dadosIgnorados.map((row, i) => (
                      <tr key={`ign-${i}`} className="opacity-40 bg-gray-50">
                        <td className="px-4 py-2 text-gray-500 whitespace-nowrap text-xs">{row.DATA || ''}</td>
                        <td className="px-4 py-2 text-gray-500 max-w-xs truncate text-xs">{row.REMETENTE || ''}</td>
                        <td className="px-4 py-2 font-mono text-gray-500 whitespace-nowrap text-xs line-through">{row['EMPENHO ACHADO'] || ''}</td>
                        <td className="px-4 py-2 text-gray-400 max-w-sm truncate text-xs" title={row.ASSUNTO || ''}>{row.ASSUNTO || ''}</td>
                        <td className="px-4 py-2 text-gray-400 text-xs">{row.ORIGEM || ''}</td>
                        <td className="px-4 py-2">
                          <span className="text-xs text-green-600 font-medium">✔ Já cadastrado</span>
                        </td>
                      </tr>
                    ))}
                  </>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
