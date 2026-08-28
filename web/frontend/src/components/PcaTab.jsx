/**
 * Plano de Contratações Anual (PCA).
 *
 * É o que o órgão PLANEJA comprar no ano — publicado meses antes de existir
 * edital. Todo o resto do sistema só enxerga depois que a licitação saiu;
 * aqui dá para chegar antes.
 */
import { useEffect, useMemo, useState } from 'react'
import {
  CalendarClock, RefreshCw, AlertTriangle, Search, Building2, Download,
} from 'lucide-react'
import api from '../api/client'
import DataTable from './DataTable'
import { fmtBRL, fmtBRLM } from '../utils/format'
import { fmtDataPncp, diasAte } from '../utils/pncp'

const COLS = [
  'PRINCIPIO_ATIVO', 'DESCRICAO', 'ORGAO', 'UF', 'QUANTIDADE',
  'VALOR_UNITARIO', 'VALOR_TOTAL', 'DATA_DESEJADA', 'PRAZO',
  'UNIDADE', 'ANO', 'GRUPO',
]

export default function PcaTab() {
  const [resumo, setResumo] = useState(null)
  const [itens, setItens] = useState([])
  const [loading, setLoading] = useState(false)
  const [importando, setImportando] = useState(false)
  const [erro, setErro] = useState('')
  const [msg, setMsg] = useState('')
  const [filtros, setFiltros] = useState({ cnpj: '', principio_ativo: '', ano: '' })

  function carregar() {
    setLoading(true); setErro('')
    const params = {}
    if (filtros.cnpj.trim()) params.cnpj = filtros.cnpj.trim()
    if (filtros.principio_ativo.trim()) params.principio_ativo = filtros.principio_ativo.trim()
    if (filtros.ano) params.ano = filtros.ano
    Promise.all([
      api.get('/pca/', { params }).then(r => r.data),
      api.get('/pca/resumo').then(r => r.data),
    ])
      .then(([lista, res]) => {
        setItens(lista.itens ?? []); setResumo(res)
        if (lista.erro) setErro(lista.erro)
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }
  useEffect(() => { carregar() }, [])

  function importar(todosVigiados) {
    setImportando(true); setErro(''); setMsg('')
    api.post('/pca/importar', {
      cnpj: todosVigiados ? null : filtros.cnpj.trim() || null,
      ano: filtros.ano ? Number(filtros.ano) : null,
      todos_vigiados: todosVigiados,
      apenas_de_interesse: true,
    })
      .then(r => {
        setMsg(`${r.data.itens} item(ns) planejados importados de ${r.data.orgaos} órgão(s).`)
        carregar()
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setImportando(false))
  }

  const linhas = useMemo(() => itens.map(i => {
    const d = diasAte(i.data_desejada)
    return {
      PRINCIPIO_ATIVO: i.principio_ativo || '—',
      DESCRICAO: i.descricao,
      ORGAO: i.orgao || i.unidade_requisitante || '—',
      UF: i.uf,
      QUANTIDADE: i.quantidade,
      VALOR_UNITARIO: i.valor_unitario,
      VALOR_TOTAL: i.valor_total,
      DATA_DESEJADA: fmtDataPncp(i.data_desejada),
      // Quanto falta para a data em que o órgão quer comprar — é a janela
      // para se posicionar antes do edital sair.
      PRAZO: d === null ? '' : d < 0 ? 'passou' : d === 0 ? 'hoje' : `${d} dias`,
      UNIDADE: i.unidade_fornecimento,
      ANO: i.ano,
      GRUPO: i.grupo,
      _dias: d,
    }
  }), [itens])

  const valorFiltrado = linhas.reduce((a, l) => a + (Number(l.VALOR_TOTAL) || 0), 0)

  return (
    <div className="space-y-5">
      {erro && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{erro}</p>
        </div>
      )}
      {msg && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-4 text-sm text-emerald-700">{msg}</div>
      )}

      {/* Resumo */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        {[
          { rot: 'Itens planejados', v: resumo?.itens?.toLocaleString('pt-BR') },
          { rot: 'Órgãos', v: resumo?.orgaos?.toLocaleString('pt-BR') },
          { rot: 'Moléculas', v: resumo?.moleculas?.toLocaleString('pt-BR') },
          { rot: 'Valor planejado', v: resumo ? fmtBRLM(resumo.valor_total) : null },
        ].map(({ rot, v }) => (
          <div key={rot} className="bg-white rounded-xl shadow-sm p-4">
            <p className="text-xs text-gray-500">{rot}</p>
            <p className="text-lg font-bold text-gray-800">{v ?? '—'}</p>
          </div>
        ))}
      </div>

      {/* Controles */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-3">
        <div className="flex items-center gap-2">
          <CalendarClock size={16} className="text-brand-600" />
          <p className="text-xs font-semibold text-gray-600 uppercase tracking-wide">
            Plano de Contratações Anual
          </p>
        </div>
        <p className="text-xs text-gray-500">
          O que cada órgão <strong>planeja</strong> comprar, publicado antes de existir edital.
          Só entram itens cujo texto casa com um princípio ativo da nossa carteira ou da REME —
          um plano de prefeitura tem milhares de linhas, de merenda a combustível.
        </p>

        <div className="flex items-end gap-3 flex-wrap">
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">CNPJ do órgão</label>
            <input value={filtros.cnpj} onChange={e => setFiltros(f => ({ ...f, cnpj: e.target.value }))}
              placeholder="08.778.268/0001-60"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-48 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide"
                   title='Vírgula separa moléculas diferentes. ";" ou "+" junta ativos da mesma combinação — ex.: SACUBITRIL;VALSARTANA é 1 produto.'>
              Princípio ativo
            </label>
            <input value={filtros.principio_ativo}
              onChange={e => setFiltros(f => ({ ...f, principio_ativo: e.target.value }))}
              onKeyDown={e => e.key === 'Enter' && carregar()}
              placeholder="Contém… (; combina, , separa)"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-48 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Ano</label>
            <select value={filtros.ano} onChange={e => setFiltros(f => ({ ...f, ano: e.target.value }))}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
              <option value="">Todos</option>
              {(resumo?.anos ?? []).map(a => <option key={a} value={a}>{a}</option>)}
            </select>
          </div>
          <button onClick={carregar} disabled={loading}
            className="flex items-center gap-2 px-4 py-2 border border-gray-200 text-gray-600 text-sm rounded-lg hover:bg-gray-50 transition disabled:opacity-50">
            <Search size={14} /> Filtrar
          </button>

          <div className="ml-auto flex gap-2">
            <button onClick={() => importar(false)} disabled={importando || !filtros.cnpj.trim()}
              title="Baixa o PCA do CNPJ informado"
              className="flex items-center gap-2 px-4 py-2 border border-brand-200 text-brand-700 text-sm font-medium rounded-lg hover:bg-brand-50 transition disabled:opacity-50">
              <Download size={14} /> Importar deste CNPJ
            </button>
            <button onClick={() => importar(true)} disabled={importando}
              title="Baixa o PCA de todos os órgãos cadastrados na vigilância (aba REME)"
              className="flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-50">
              {importando ? <RefreshCw size={14} className="animate-spin" /> : <Building2 size={14} />}
              {importando ? 'Importando…' : 'Importar dos vigiados'}
            </button>
          </div>
        </div>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-10 text-gray-400 text-sm gap-2">
          <RefreshCw size={16} className="animate-spin" /> Carregando…
        </div>
      ) : linhas.length === 0 ? (
        <div className="bg-white rounded-xl shadow-sm p-10 text-center">
          <CalendarClock size={28} className="mx-auto text-gray-300 mb-2" />
          <p className="text-sm text-gray-500">Nenhum item planejado importado ainda.</p>
          <p className="text-xs text-gray-400 mt-1">
            Cadastre os órgãos na aba REME e clique em “Importar dos vigiados”, ou informe um CNPJ.
          </p>
        </div>
      ) : (
        <div className="bg-white rounded-xl shadow-sm">
          <div className="px-6 py-4 border-b flex items-center justify-between flex-wrap gap-2">
            <h2 className="font-semibold text-gray-700">
              {linhas.length.toLocaleString('pt-BR')} item(ns) planejado(s)
            </h2>
            <span className="text-sm text-gray-500">
              Valor planejado nesta seleção: <strong>{fmtBRL(valorFiltrado)}</strong>
            </span>
          </div>
          <DataTable
            rows={linhas}
            columns={COLS}
            pageSize={50}
            exportNome="plano_contratacoes"
            exportPdf
            colTipos={{ VALOR_UNITARIO: 'brl', VALOR_TOTAL: 'brl', QUANTIDADE: 'qty' }}
            getRowClass={row => (row._dias !== null && row._dias >= 0 && row._dias <= 90)
              ? 'bg-sky-50' : ''}
          />
        </div>
      )}
    </div>
  )
}
