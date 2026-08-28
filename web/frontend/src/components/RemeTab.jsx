/**
 * REME — responsabilidade de aquisição e vigilância permanente.
 *
 * Duas funções:
 *   1. mostrar a lista importada (1A/1B/2/SES) e quais moléculas já são nossas;
 *   2. gerenciar os órgãos onde essas moléculas são buscadas no PNCP mesmo sem
 *      contrato — a "lista que quero buscar sempre".
 */
import { useEffect, useMemo, useState } from 'react'
import {
  ClipboardList, Upload, RefreshCw, AlertTriangle, Trash2, Plus, Eye,
  CheckCircle, Building2,
} from 'lucide-react'
import api from '../api/client'
import DataTable from './DataTable'

const CORES_FAIXA = {
  '1A':  'bg-sky-100 text-sky-700 border-sky-200',
  '1B':  'bg-violet-100 text-violet-700 border-violet-200',
  '2':   'bg-amber-100 text-amber-700 border-amber-200',
  'SES': 'bg-emerald-100 text-emerald-700 border-emerald-200',
}

const EXPLICACAO = {
  '1A':  'Compra centralizada pelo Ministério da Saúde',
  '1B':  'Compra pelo estado, financiada pelo MS',
  '2':   'Compra e financiamento do estado',
  'SES': 'Decisão própria da Secretaria Estadual',
}

export default function RemeTab() {
  const [resumo, setResumo] = useState(null)
  const [itens, setItens] = useState([])
  const [vigilancia, setVigilancia] = useState([])
  const [consultas, setConsultas] = useState(0)
  const [loading, setLoading] = useState(false)
  const [erro, setErro] = useState('')
  const [msg, setMsg] = useState('')
  const [faixa, setFaixa] = useState('')
  const [termo, setTermo] = useState('')
  const [importando, setImportando] = useState(false)
  const [novo, setNovo] = useState({ cnpj: '', orgao: '', uf: '' })

  function carregar() {
    setLoading(true); setErro('')
    const params = {}
    if (faixa) params.faixa = faixa
    if (termo.trim()) params.termo = termo.trim()
    Promise.all([
      api.get('/reme/resumo').then(r => r.data),
      api.get('/reme/itens', { params }).then(r => r.data),
      api.get('/reme/vigilancia').then(r => r.data),
    ])
      .then(([res, its, vig]) => {
        setResumo(res); setItens(its.itens ?? [])
        setVigilancia(vig.orgaos ?? []); setConsultas(vig.consultas_estimadas ?? 0)
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }
  useEffect(() => { carregar() }, [faixa])

  function importar(e) {
    const f = e.target.files?.[0]
    if (!f) return
    setImportando(true); setErro(''); setMsg('')
    const fd = new FormData()
    fd.append('file', f)
    api.post('/reme/importar', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      .then(r => { setMsg(`${r.data.itens} apresentações e ${r.data.moleculas} moléculas importadas.`); carregar() })
      .catch(err => setErro(err.response?.data?.detail || String(err)))
      .finally(() => { setImportando(false); e.target.value = '' })
  }

  function addVigilancia() {
    const cnpj = novo.cnpj.replace(/\D/g, '')
    if (cnpj.length !== 14) { setErro('CNPJ precisa ter 14 dígitos.'); return }
    setErro('')
    api.post('/reme/vigilancia', { ...novo, cnpj })
      .then(() => { setNovo({ cnpj: '', orgao: '', uf: '' }); carregar() })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
  }

  function removerVigilancia(cnpj) {
    if (!window.confirm('Remover este órgão da vigilância permanente?')) return
    api.delete(`/reme/vigilancia/${cnpj}`).then(carregar)
      .catch(e => setErro(e.response?.data?.detail || String(e)))
  }

  const linhas = useMemo(() => itens.map(i => ({
    DCB: i.dcb,
    MOLECULA: i.dcb_base,
    CONCENTRACAO: i.concentracao,
    FORMA: i.forma,
    COMPONENTE: i.componente,
    RESPONSABILIDADE: i.aquisicao,
    COMPRADOR: i.comprador,
    ONCOLOGIA: i.oncologia,
    ATC: i.atc,
    AWARE: i.aware,
    FONTE: i.fonte,
    DOCUMENTO: i.documento,
  })), [itens])

  return (
    <div className="space-y-5">
      {erro && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{erro}</p>
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 bg-emerald-50 border border-emerald-200 rounded-xl p-4 text-sm text-emerald-700">
          <CheckCircle size={16} />{msg}
        </div>
      )}

      {/* Resumo */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div>
            <h2 className="font-semibold text-gray-700 flex items-center gap-2">
              <ClipboardList size={16} className="text-brand-600" />
              Responsabilidade de aquisição
            </h2>
            <p className="text-xs text-gray-500 mt-1">
              {resumo?.fontes?.length
                ? resumo.fontes.join(' + ')
                : (resumo?.fonte || 'Nenhuma lista importada')}
              {resumo?.itens ? ` · ${resumo.itens} apresentações · ${resumo.moleculas} moléculas` : ''}
            </p>
            <p className="text-[11px] text-gray-400 mt-0.5">
              A RENAME é a base nacional; as listas estaduais entram por cima só onde
              acrescentam (Lista Estadual Complementar, decisões próprias da SES).
            </p>
          </div>
          <label className="flex items-center gap-2 px-4 py-2 border border-gray-200 text-gray-600 text-sm
                            rounded-lg hover:bg-gray-50 transition cursor-pointer">
            {importando ? <RefreshCw size={14} className="animate-spin" /> : <Upload size={14} />}
            {importando ? 'Importando…' : 'Importar PDF da REME'}
            <input type="file" accept=".pdf" onChange={importar} className="hidden" disabled={importando} />
          </label>
        </div>

        {resumo?.por_faixa && (
          <div className="flex gap-3 flex-wrap mt-4">
            {Object.entries(resumo.por_faixa).map(([f, n]) => (
              <button key={f} onClick={() => setFaixa(faixa === f ? '' : f)}
                title={EXPLICACAO[f] || ''}
                className={`px-3 py-1.5 rounded-lg border text-xs font-medium transition
                            ${CORES_FAIXA[f] || 'bg-gray-100 text-gray-600 border-gray-200'}
                            ${faixa === f ? 'ring-2 ring-brand-500' : 'hover:opacity-80'}`}>
                {f} — {n}
              </button>
            ))}
            <span className="text-xs text-gray-400 self-center ml-2">
              {resumo.com_contrato} já temos contrato · {resumo.sem_contrato} sem contrato
            </span>
          </div>
        )}
      </div>

      {/* Vigilância */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-3">
        <h2 className="font-semibold text-gray-700 flex items-center gap-2">
          <Eye size={16} className="text-brand-600" /> Vigilância permanente
        </h2>
        <p className="text-xs text-gray-500">
          Nestes órgãos as moléculas da REME são buscadas no PNCP <strong>mesmo sem contrato nosso</strong> —
          é como oportunidade nova aparece. Cada órgão adicionado multiplica as consultas pelo número
          de moléculas, então vale escolher poucos e relevantes.
          {consultas > 0 && (
            <> Hoje esta lista gera <strong>{consultas.toLocaleString('pt-BR')}</strong> consultas por varredura.</>
          )}
        </p>

        <div className="flex items-end gap-2 flex-wrap">
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">CNPJ</label>
            <input value={novo.cnpj} onChange={e => setNovo({ ...novo, cnpj: e.target.value })}
              placeholder="08.778.268/0001-60"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-48 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Órgão</label>
            <input value={novo.orgao} onChange={e => setNovo({ ...novo, orgao: e.target.value })}
              placeholder="Nome de referência"
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-56 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">UF</label>
            <input value={novo.uf} onChange={e => setNovo({ ...novo, uf: e.target.value })}
              placeholder="PB" maxLength={2}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-20 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <button onClick={addVigilancia}
            className="flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition">
            <Plus size={14} /> Adicionar
          </button>
        </div>

        {vigilancia.length === 0 ? (
          <p className="text-xs text-gray-400 pt-1">
            Nenhum órgão sob vigilância. Sem isso, a busca cobre apenas os princípios ativos
            que já temos contrato.
          </p>
        ) : (
          <div className="overflow-x-auto border border-gray-100 rounded-lg">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 border-b">
                <tr className="text-left text-gray-600">
                  {['Órgão', 'CNPJ', 'UF', ''].map((h, i) => (
                    <th key={i} className="px-4 py-2 font-medium">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {vigilancia.map(v => (
                  <tr key={v.cnpj} className="hover:bg-gray-50">
                    <td className="px-4 py-2 flex items-center gap-2">
                      <Building2 size={13} className="text-gray-400" />{v.orgao || '—'}
                    </td>
                    <td className="px-4 py-2 text-gray-500">{v.cnpj}</td>
                    <td className="px-4 py-2">{v.uf}</td>
                    <td className="px-4 py-2 text-right">
                      <button onClick={() => removerVigilancia(v.cnpj)}
                        className="p-1.5 rounded text-gray-400 hover:text-red-600 hover:bg-red-50 transition">
                        <Trash2 size={14} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Tabela da REME */}
      <div className="bg-white rounded-xl shadow-sm">
        <div className="px-6 py-4 border-b flex items-center gap-3 flex-wrap">
          <h2 className="font-semibold text-gray-700">
            {linhas.length.toLocaleString('pt-BR')} apresentação(ões)
            {faixa && <span className="ml-2 text-xs font-normal text-gray-500">faixa {faixa}</span>}
          </h2>
          <input value={termo} onChange={e => setTermo(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && carregar()}
            placeholder="Buscar medicamento…"
            className="ml-auto border border-gray-300 rounded-lg px-3 py-1.5 text-sm w-56 focus:ring-2 focus:ring-brand-500 outline-none" />
        </div>
        {loading ? (
          <div className="flex items-center justify-center py-10 text-gray-400 text-sm gap-2">
            <RefreshCw size={16} className="animate-spin" /> Carregando…
          </div>
        ) : linhas.length === 0 ? (
          <div className="p-8 text-center text-gray-400 text-sm">
            Nenhuma lista importada. Use “Importar PDF da REME” acima.
          </div>
        ) : (
          <DataTable rows={linhas} columns={Object.keys(linhas[0])} pageSize={50}
            exportNome="reme" exportPdf />
        )}
      </div>
    </div>
  )
}
