import { useEffect, useState } from 'react'
import api from '../api/client'
import { Scale, Loader2, AlertTriangle, Download, X, FileWarning, PackageX, Plus, Trash2, ArrowLeft } from 'lucide-react'
import { fmtBRL } from '../utils/format'

const TIPOS = [
  {
    id: 'inadimplemento',
    titulo: 'Notificação de Inadimplemento',
    desc: 'Modelo formal com fundamentação legal e jurisprudência (Lei 14.133, Lei 8.666, CJF). Concede um prazo em dias úteis para quitação.',
    icon: FileWarning,
    cor: 'red',
  },
  {
    id: 'suspensao',
    titulo: 'Ofício de Suspensão de Fornecimento',
    desc: 'Mais direto: cobra o valor em aberto e lista os empenhos cujo fornecimento fica retido até o pagamento, com prazo em horas.',
    icon: PackageX,
    cor: 'amber',
  },
]

/**
 * Modal de geração de Notificação Extrajudicial (.docx).
 *
 * Passo 1: escolher o tipo (Inadimplemento x Suspensão de Fornecimento).
 * Passo 2: preview com processo/CNPJ/contrato resolvidos automaticamente
 * (via vendas → contratos), revisão/edição, e — no caso de Suspensão — a
 * tabela de produtos/empenhos retidos. Depois baixa o .docx pronto.
 */
export default function NotificacaoModal({ rows, onClose, mostrarMsg }) {
  const [tipo, setTipo] = useState(null) // null = tela de escolha

  const [loading, setLoading] = useState(true)
  const [erro, setErro] = useState('')
  const [cliente, setCliente] = useState('')
  const [uf, setUf] = useState('')
  const [titulos, setTitulos] = useState([])
  const [valorTotalFmt, setValorTotalFmt] = useState('')
  const [valorTotalExtenso, setValorTotalExtenso] = useState('')

  // Opções — Notificação de Inadimplemento
  const [temNotifAnterior, setTemNotifAnterior] = useState(false)
  const [dataAnterior, setDataAnterior] = useState('')
  const [valorAnterior, setValorAnterior] = useState('')
  const [prazoDiasUteis, setPrazoDiasUteis] = useState(5)
  const [incluirMapaRisco, setIncluirMapaRisco] = useState(false)
  const [anexoContratoSocial, setAnexoContratoSocial] = useState(true)

  // Opções — Ofício de Suspensão
  const [produtosRetidos, setProdutosRetidos] = useState([])

  const [gerando, setGerando] = useState(false)

  useEffect(() => {
    if (!tipo) return
    let ativo = true
    setLoading(true)
    setErro('')
    api.post('/titulos/notificacao-extrajudicial/preview', { rows })
      .then(r => {
        if (!ativo) return
        setCliente(r.data.cliente)
        setUf(r.data.uf)
        setTitulos(r.data.titulos || [])
        setValorTotalFmt(r.data.valor_total_fmt)
        setValorTotalExtenso(r.data.valor_total_extenso)
        if (tipo === 'suspensao') {
          setProdutosRetidos((r.data.titulos || []).map(t => ({
            empenho: t.empenho, contrato: t.contrato || '', produto: '', qtd: '', valor_unit: '', valor_total: '',
          })))
        }
      })
      .catch(e => ativo && setErro(e.response?.data?.detail || 'Erro ao preparar a notificação.'))
      .finally(() => ativo && setLoading(false))
    return () => { ativo = false }
  }, [tipo, rows])

  function atualizarProcesso(idx, valor) {
    setTitulos(prev => prev.map((t, i) => i === idx ? { ...t, processo: valor, processo_confiavel: true } : t))
  }
  function atualizarContrato(idx, valor) {
    setTitulos(prev => prev.map((t, i) => i === idx ? { ...t, contrato: valor } : t))
  }

  function atualizarProduto(idx, campo, valor) {
    setProdutosRetidos(prev => prev.map((p, i) => {
      if (i !== idx) return p
      const novo = { ...p, [campo]: valor }
      if (campo === 'qtd' || campo === 'valor_unit') {
        const qtd = parseFloat(String(campo === 'qtd' ? valor : novo.qtd).replace(',', '.'))
        const unit = parseFloat(String(campo === 'valor_unit' ? valor : novo.valor_unit).replace(',', '.'))
        if (!isNaN(qtd) && !isNaN(unit)) novo.valor_total = (qtd * unit).toFixed(2)
      }
      return novo
    }))
  }
  function adicionarProduto() {
    setProdutosRetidos(prev => [...prev, { empenho: '', contrato: '', produto: '', qtd: '', valor_unit: '', valor_total: '' }])
  }
  function removerProduto(idx) {
    setProdutosRetidos(prev => prev.filter((_, i) => i !== idx))
  }

  async function baixar() {
    if (tipo === 'inadimplemento' && temNotifAnterior && !dataAnterior) {
      mostrarMsg?.('Informe a data da notificação anterior.')
      return
    }
    setGerando(true)
    try {
      const body = {
        tipo,
        cliente,
        uf,
        titulos: titulos.map(t => ({
          titulo: t.titulo, emissao: t.emissao, vencimento: t.vencimento,
          valor: t.valor, empenho: t.empenho, dias_atraso: t.dias_atraso,
          processo: t.processo, contrato: t.contrato || '',
        })),
        notificacao_anterior: (tipo === 'inadimplemento' && temNotifAnterior)
          ? { data: dataAnterior, valor: parseFloat(String(valorAnterior).replace(',', '.')) || 0 }
          : null,
        prazo_dias_uteis: Number(prazoDiasUteis) || 5,
        incluir_mapa_risco: incluirMapaRisco,
        anexo_contrato_social: anexoContratoSocial,
        produtos_retidos: tipo === 'suspensao'
          ? produtosRetidos
            .filter(p => p.empenho || p.produto)
            .map(p => ({
              empenho: p.empenho, contrato: p.contrato, produto: p.produto,
              qtd: String(p.qtd ?? ''), valor_unit: parseFloat(String(p.valor_unit).replace(',', '.')) || 0,
              valor_total: parseFloat(String(p.valor_total).replace(',', '.')) || 0,
            }))
          : [],
      }
      const r = await api.post('/titulos/notificacao-extrajudicial/gerar', body, { responseType: 'blob' })
      const disp = r.headers?.['content-disposition'] || ''
      const m = disp.match(/filename="?([^"]+)"?/)
      const filename = m ? m[1] : `Notificacao_${cliente}.docx`
      const url = URL.createObjectURL(new Blob([r.data], {
        type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      }))
      const a = Object.assign(document.createElement('a'), { href: url, download: filename })
      a.click()
      URL.revokeObjectURL(url)
      mostrarMsg?.('✓ Documento gerado.')
      onClose()
    } catch (e) {
      mostrarMsg?.(e.response?.data?.detail || 'Erro ao gerar o documento.')
    } finally {
      setGerando(false)
    }
  }

  const qtdSemProcesso = titulos.filter(t => !t.processo).length
  const tipoInfo = TIPOS.find(t => t.id === tipo)

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-4xl max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <h2 className="text-base font-bold text-gray-800 flex items-center gap-2">
            <Scale size={17} className="text-brand-600" />
            {tipo ? `${tipoInfo.titulo}${cliente ? ` — ${cliente}` : ''}` : 'Notificação Extrajudicial'}
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700 text-xl font-bold">
            <X size={20} />
          </button>
        </div>

        {/* Passo 1 — escolher o tipo */}
        {!tipo && (
          <div className="p-6 space-y-4">
            <p className="text-sm text-gray-500">Qual documento você quer gerar para este cliente?</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {TIPOS.map(t => {
                const Icon = t.icon
                return (
                  <button key={t.id} onClick={() => setTipo(t.id)}
                    className={`text-left border-2 rounded-xl p-5 hover:shadow-md transition space-y-2 ${
                      t.cor === 'red' ? 'border-red-200 hover:border-red-400' : 'border-amber-200 hover:border-amber-400'
                    }`}>
                    <div className={`w-10 h-10 rounded-lg flex items-center justify-center ${
                      t.cor === 'red' ? 'bg-red-100 text-red-600' : 'bg-amber-100 text-amber-600'
                    }`}>
                      <Icon size={20} />
                    </div>
                    <p className="font-semibold text-gray-800">{t.titulo}</p>
                    <p className="text-xs text-gray-500">{t.desc}</p>
                  </button>
                )
              })}
            </div>
            <div className="flex justify-end pt-2">
              <button onClick={onClose} className="px-4 py-2 rounded-lg border text-sm text-gray-600 hover:bg-gray-50">
                Cancelar
              </button>
            </div>
          </div>
        )}

        {/* Passo 2 — preview/edição */}
        {tipo && (
          <>
            <div className="flex-1 overflow-y-auto p-6 space-y-5">
              <button onClick={() => setTipo(null)} className="flex items-center gap-1.5 text-xs text-gray-500 hover:text-brand-600">
                <ArrowLeft size={13} /> Trocar tipo de documento
              </button>

              {loading && (
                <div className="text-center text-gray-400 text-sm py-10 flex items-center justify-center gap-2">
                  <Loader2 size={16} className="animate-spin" /> Resolvendo processo/CNPJ/contrato dos títulos…
                </div>
              )}
              {erro && (
                <div className="flex items-center gap-2 bg-red-50 border border-red-200 text-red-700 rounded-lg px-4 py-3 text-sm">
                  <AlertTriangle size={15} className="flex-shrink-0" /> {erro}
                </div>
              )}

              {!loading && !erro && (
                <>
                  <div className="bg-gray-50 rounded-xl border border-gray-200 p-4 flex flex-wrap items-center gap-x-8 gap-y-2 text-sm">
                    <div><span className="text-gray-500">Cliente: </span><span className="font-semibold text-gray-800">{cliente}</span></div>
                    <div><span className="text-gray-500">UF: </span><span className="font-semibold text-gray-800">{uf}</span></div>
                    <div><span className="text-gray-500">Total: </span><span className="font-semibold text-gray-800">{valorTotalFmt}</span></div>
                    <div className="text-xs text-gray-400 italic">{valorTotalExtenso}</div>
                  </div>

                  {qtdSemProcesso > 0 && (
                    <div className="flex items-start gap-2 bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-4 py-3 text-xs">
                      <AlertTriangle size={14} className="flex-shrink-0 mt-0.5" />
                      <span>
                        {qtdSemProcesso} de {titulos.length} título(s) não tiveram o {tipo === 'suspensao' ? 'contrato' : 'nº de processo'} localizado
                        automaticamente (cruzamento por empenho com Vendas/Contratos). Preencha manualmente antes de baixar, se necessário.
                      </span>
                    </div>
                  )}

                  {/* Tabela de títulos em aberto */}
                  <div className="border border-gray-200 rounded-xl overflow-x-auto">
                    <table className="min-w-full text-xs">
                      <thead className="bg-gray-50 border-b">
                        <tr>
                          {['NF', 'Emissão', 'Vencimento', 'Valor', 'Empenho', 'Atraso', tipo === 'suspensao' ? 'Contrato' : 'Processo'].map(h => (
                            <th key={h} className="px-3 py-2 text-left font-medium text-gray-600 whitespace-nowrap">{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100">
                        {titulos.map((t, i) => (
                          <tr key={i}>
                            <td className="px-3 py-2 whitespace-nowrap">{t.titulo}</td>
                            <td className="px-3 py-2 whitespace-nowrap">{t.emissao}</td>
                            <td className="px-3 py-2 whitespace-nowrap">{t.vencimento}</td>
                            <td className="px-3 py-2 whitespace-nowrap">{fmtBRL(t.valor)}</td>
                            <td className="px-3 py-2 max-w-[140px] truncate" title={t.empenho}>{t.empenho}</td>
                            <td className="px-3 py-2 whitespace-nowrap">{t.dias_atraso}d</td>
                            <td className="px-3 py-2">
                              <input
                                value={tipo === 'suspensao' ? (t.contrato || '') : t.processo}
                                onChange={e => tipo === 'suspensao' ? atualizarContrato(i, e.target.value) : atualizarProcesso(i, e.target.value)}
                                placeholder="[preencher]"
                                className={`w-40 border rounded px-2 py-1 text-xs ${
                                  !(tipo === 'suspensao' ? t.contrato : t.processo) ? 'border-amber-300 bg-amber-50' : 'border-gray-200'
                                }`}
                              />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {tipo === 'inadimplemento' && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div className="space-y-2">
                        <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer select-none">
                          <input type="checkbox" checked={temNotifAnterior}
                            onChange={e => setTemNotifAnterior(e.target.checked)}
                            className="accent-brand-600" />
                          Esta é uma reiteração (referencia notificação anterior)
                        </label>
                        {temNotifAnterior && (
                          <div className="flex flex-wrap gap-2 pl-6">
                            <input type="text" value={dataAnterior} onChange={e => setDataAnterior(e.target.value)}
                              placeholder="Data anterior (DD/MM/AAAA)"
                              className="border border-gray-200 rounded-lg px-3 py-1.5 text-xs w-44" />
                            <input type="text" value={valorAnterior} onChange={e => setValorAnterior(e.target.value)}
                              placeholder="Valor da notif. anterior"
                              className="border border-gray-200 rounded-lg px-3 py-1.5 text-xs w-44" />
                          </div>
                        )}

                        <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer select-none">
                          <input type="checkbox" checked={incluirMapaRisco}
                            onChange={e => setIncluirMapaRisco(e.target.checked)}
                            className="accent-brand-600" />
                          Incluir menção ao Mapa de Risco (anexar separadamente)
                        </label>
                        <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer select-none">
                          <input type="checkbox" checked={anexoContratoSocial}
                            onChange={e => setAnexoContratoSocial(e.target.checked)}
                            className="accent-brand-600" />
                          Listar Contrato Social como anexo (doc. 01)
                        </label>
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-gray-500 mb-1">Prazo para quitação (dias úteis)</label>
                        <input type="number" min={1} max={90} value={prazoDiasUteis}
                          onChange={e => setPrazoDiasUteis(e.target.value)}
                          className="border border-gray-200 rounded-lg px-3 py-1.5 text-sm w-24" />
                      </div>
                    </div>
                  )}

                  {tipo === 'suspensao' && (
                    <div className="space-y-2">
                      <div className="flex items-center justify-between">
                        <label className="block text-xs font-medium text-gray-500">
                          Empenhos/produtos cujo fornecimento fica retido até o pagamento
                        </label>
                        <button onClick={adicionarProduto}
                          className="flex items-center gap-1 text-xs text-brand-600 hover:text-brand-800 font-medium">
                          <Plus size={13} /> Adicionar linha
                        </button>
                      </div>
                      <div className="border border-gray-200 rounded-xl overflow-x-auto">
                        <table className="min-w-full text-xs">
                          <thead className="bg-gray-50 border-b">
                            <tr>
                              {['Empenho', 'Contrato', 'Produto', 'Qtd', 'Valor Unit.', 'Valor Total', ''].map(h => (
                                <th key={h} className="px-3 py-2 text-left font-medium text-gray-600 whitespace-nowrap">{h}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-gray-100">
                            {produtosRetidos.map((p, i) => (
                              <tr key={i}>
                                <td className="px-2 py-1.5"><input value={p.empenho} onChange={e => atualizarProduto(i, 'empenho', e.target.value)} className="w-32 border border-gray-200 rounded px-2 py-1 text-xs" /></td>
                                <td className="px-2 py-1.5"><input value={p.contrato} onChange={e => atualizarProduto(i, 'contrato', e.target.value)} className="w-28 border border-gray-200 rounded px-2 py-1 text-xs" /></td>
                                <td className="px-2 py-1.5"><input value={p.produto} onChange={e => atualizarProduto(i, 'produto', e.target.value)} placeholder="Nome do produto" className="w-40 border border-gray-200 rounded px-2 py-1 text-xs" /></td>
                                <td className="px-2 py-1.5"><input value={p.qtd} onChange={e => atualizarProduto(i, 'qtd', e.target.value)} className="w-16 border border-gray-200 rounded px-2 py-1 text-xs" /></td>
                                <td className="px-2 py-1.5"><input value={p.valor_unit} onChange={e => atualizarProduto(i, 'valor_unit', e.target.value)} className="w-24 border border-gray-200 rounded px-2 py-1 text-xs" /></td>
                                <td className="px-2 py-1.5"><input value={p.valor_total} onChange={e => atualizarProduto(i, 'valor_total', e.target.value)} className="w-24 border border-gray-200 rounded px-2 py-1 text-xs" /></td>
                                <td className="px-2 py-1.5">
                                  <button onClick={() => removerProduto(i)} className="text-gray-300 hover:text-red-500">
                                    <Trash2 size={13} />
                                  </button>
                                </td>
                              </tr>
                            ))}
                            {produtosRetidos.length === 0 && (
                              <tr><td colSpan={7} className="px-3 py-4 text-center text-gray-400">Nenhum item — clique em "Adicionar linha".</td></tr>
                            )}
                          </tbody>
                        </table>
                      </div>
                      <p className="text-xs text-gray-400">
                        Prazo (72h) e a base legal (60/90 dias) deste ofício são fixos pelo template — ajuste em
                        Configurações → Template Notificação → Ofício de Suspensão, se precisar.
                      </p>
                    </div>
                  )}
                </>
              )}
            </div>

            <div className="px-6 py-4 border-t flex justify-end gap-3">
              <button onClick={onClose} className="px-4 py-2 rounded-lg border text-sm text-gray-600 hover:bg-gray-50">
                Cancelar
              </button>
              <button onClick={baixar} disabled={loading || !!erro || gerando}
                className="flex items-center gap-2 px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700 disabled:opacity-50">
                {gerando ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
                {gerando ? 'Gerando…' : 'Baixar Documento (.docx)'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
