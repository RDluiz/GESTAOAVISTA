import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertTriangle, CheckCircle2, FileSpreadsheet, Mail, RefreshCw, Upload, XCircle } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getKpiCargas, getKpiStatus, enviarKpiPlanilha, getKpiFunil, getKpiLigacao } from '../api/kpi'

/**
 * Processos KPI — fase 1: importação diária da planilha "KPI DE PROCESSOS DIÁRIO".
 *
 * A planilha chega por e-mail toda manhã (anexo "KPI PROCESSOS dd.mm.aaaa.xlsx").
 * A rotina diária a importa sozinha; aqui o admin acompanha as cargas e pode
 * forçar a busca no Outlook ou enviar o arquivo à mão. As telas de análise
 * (funil, DL ganha sem venda, saldo a vencer, não captados) chegam nas fases 2 e 3.
 */

// Datas vêm do backend como texto local ("2026-10-26" ou "2026-10-26T08:41:12.123456").
// Fatiar a string evita o fuso do navegador (ver tests/test_frontend_fuso.py).
const fmtDia = (s) => (s ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '—')
const fmtDiaHora = (s) => (s ? `${fmtDia(s)} ${s.slice(11, 16)}` : '—')
const fmtInt = (n) => (n == null ? '—' : Number(n).toLocaleString('pt-BR'))
const fmtPct = (n) => (n == null ? '—' : `${Number(n).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`)
const fmtMi = (n) => (n == null ? '—' : `R$ ${(Number(n) / 1e6).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} mi`)

/** Funil da dispensa por regional — fase 2 (ligação checklist ↔ contrato ↔ venda). */
function FunilDispensa({ ligacao, funil }) {
  if (!funil?.total) return null
  const a = ligacao?.aceitacao
  const linhas = [...(funil.linhas || []), { chave: 'Total', ...funil.total, total: true }]
  return (
    <section className="bg-white border border-gray-200 rounded-xl overflow-hidden">
      <div className="px-4 pt-4 pb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold text-gray-900">Dispensa → venda, por regional (abertura {fmtDia(funil.de)} a {fmtDia(funil.ate)})</h2>
        {a && (
          <span className="text-xs text-gray-600">
            Ligação com contratos: <b className={a.pct_ganhos_com_contrato >= a.meta_pct ? 'text-emerald-700' : 'text-red-700'}>{fmtPct(a.pct_ganhos_com_contrato)}</b> dos {fmtInt(a.ganhos)} itens ganhos até {fmtDia(a.corte)} (meta {fmtPct(a.meta_pct)})
          </span>
        )}
      </div>
      <p className="px-4 pb-2 text-xs text-gray-600">"Vendeu" = item com contrato (mesmo CNPJ, processo e item) e quantidade faturada maior que zero.</p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-xs text-gray-600">
            <tr>
              <th className="text-left px-4 py-2">Regional</th>
              <th className="text-right px-3 py-2">Checklist</th><th className="text-right px-3 py-2">Cotados</th>
              <th className="text-right px-3 py-2">Ganhos</th><th className="text-right px-3 py-2">Vendeu</th>
              <th className="text-right px-3 py-2">% checklist → venda</th><th className="text-right px-3 py-2">% cotado → venda</th>
              <th className="text-right px-3 py-2">% ganho → venda</th><th className="text-right px-4 py-2">Faturado</th>
            </tr>
          </thead>
          <tbody>
            {linhas.map(l => (
              <tr key={l.chave} className={`border-t border-gray-100 ${l.total ? 'font-semibold bg-gray-50' : ''}`}>
                <td className="px-4 py-2">{l.chave}</td>
                <td className="text-right px-3 py-2">{fmtInt(l.checklist)}</td><td className="text-right px-3 py-2">{fmtInt(l.cotados)}</td>
                <td className="text-right px-3 py-2">{fmtInt(l.ganhos)}</td><td className="text-right px-3 py-2">{fmtInt(l.vendeu)}</td>
                <td className="text-right px-3 py-2">{fmtPct(l.pct_checklist_venda)}</td><td className="text-right px-3 py-2">{fmtPct(l.pct_cotado_venda)}</td>
                <td className="text-right px-3 py-2">{fmtPct(l.pct_ganho_venda)}</td><td className="text-right px-4 py-2">{fmtMi(l.faturado)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function StatusCarga({ status }) {
  const mapa = {
    ok: ['bg-emerald-100 text-emerald-800', 'ok'],
    erro: ['bg-red-100 text-red-800', 'erro'],
    processando: ['bg-amber-100 text-amber-800', 'processando'],
  }
  const [cls, txt] = mapa[status] || ['bg-gray-100 text-gray-700', status]
  return <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${cls}`}>{txt}</span>
}

function Numero({ rotulo, valor, detalhe }) {
  return (
    <div className="bg-white border border-gray-200 rounded-xl px-4 py-3 flex flex-col gap-1">
      <span className="text-xs font-semibold uppercase tracking-wide text-gray-500">{rotulo}</span>
      <span className="text-2xl font-bold text-brand-900">{valor}</span>
      {detalhe && <span className="text-xs text-gray-600">{detalhe}</span>}
    </div>
  )
}

export default function KpiProcessosPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const [status, setStatus] = useState(null)
  const [cargas, setCargas] = useState([])
  const [erro, setErro] = useState('')
  const [rodando, setRodando] = useState(false)
  const [progresso, setProgresso] = useState([])
  const [resultado, setResultado] = useState(null)
  const fileRef = useRef(null)
  const abortRef = useRef(null)

  const carregar = useCallback(() => {
    setErro('')
    Promise.all([getKpiStatus(), getKpiCargas(30)])
      .then(([s, c]) => { setStatus(s); setCargas(c) })
      .catch(e => setErro(e?.response?.data?.detail || e.message))
  }, [])

  useEffect(() => { carregar() }, [carregar])

  // Fase 2: carrega à parte — a ligação pode levar uns segundos no 1º acesso do dia.
  const [ligacao, setLigacao] = useState(null)
  const [funil, setFunil] = useState(null)
  useEffect(() => {
    if (!status?.ultima_carga_ok) return
    Promise.all([getKpiLigacao(), getKpiFunil({ grupo: 'Dispensa' })])
      .then(([l, f]) => { setLigacao(l); setFunil(f) })
      .catch(() => { /* fase 2 indisponível não esconde a fase 1 */ })
  }, [status?.ultima_carga_ok?.id])

  function buscarOutlook() {
    const token = localStorage.getItem('oncoprod_token')
    const ctrl = new AbortController(); abortRef.current = ctrl
    setRodando(true); setProgresso([]); setResultado(null)
    fetch('/api/kpi/importar_outlook', {
      method: 'POST', headers: { Authorization: `Bearer ${token}` }, signal: ctrl.signal,
    }).then(async res => {
      const reader = res.body.getReader(), dec = new TextDecoder(); let buf = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        const partes = buf.split('\n\n'); buf = partes.pop()
        for (const p of partes) {
          if (!p.startsWith('data: ')) continue
          try {
            const ev = JSON.parse(p.slice(6))
            if (ev.tipo === 'status') setProgresso(m => [...m, ev.texto])
            if (ev.tipo === 'erro') setResultado({ status: 'erro', mensagem: ev.texto })
            if (ev.tipo === 'ok') setResultado(JSON.parse(ev.texto))
          } catch { /* evento malformado: ignora */ }
        }
      }
    }).catch(e => { if (e.name !== 'AbortError') setResultado({ status: 'erro', mensagem: e.message }) })
      .finally(() => { setRodando(false); carregar() })
  }

  async function enviarArquivo(ev) {
    const arq = ev.target.files?.[0]
    ev.target.value = ''
    if (!arq) return
    setRodando(true); setProgresso([`Enviando ${arq.name}...`]); setResultado(null)
    try {
      setResultado(await enviarKpiPlanilha(arq))
    } catch (e) {
      setResultado({ status: 'erro', mensagem: e?.response?.data?.detail || e.message })
    } finally {
      setRodando(false); carregar()
    }
  }

  const ult = status?.ultima_carga_ok
  const res = ult?.resumo
  const conf = res?.conferencia_dinamica
  const confTotal = conf ? Object.keys(conf).length : 0
  const confOk = conf ? Object.values(conf).filter(v => JSON.stringify(v.planilha) === JSON.stringify(v.base)).length : 0

  return (
    <div className="p-4 md:p-6 flex flex-col gap-5 max-w-6xl">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-gray-900 flex items-center gap-2">
            <FileSpreadsheet size={22} className="text-brand-600" /> Processos KPI
          </h1>
          <p className="text-sm text-gray-600">
            Planilha "KPI DE PROCESSOS DIÁRIO" — importada todo dia do e-mail. Análises (funil, DL sem venda,
            não captados) nas próximas fases.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={carregar} className="inline-flex items-center gap-1.5 px-3 h-10 rounded-lg border border-gray-300 bg-white text-sm text-gray-700 hover:bg-gray-50">
            <RefreshCw size={15} /> Atualizar
          </button>
          {isAdmin && status?.outlook_disponivel && (
            <button type="button" disabled={rodando} onClick={buscarOutlook} className="inline-flex items-center gap-1.5 px-3 h-10 rounded-lg bg-brand-700 text-white text-sm font-semibold hover:bg-brand-900 disabled:opacity-50">
              <Mail size={15} /> Buscar no Outlook
            </button>
          )}
          {isAdmin && (
            <>
              <input ref={fileRef} type="file" accept=".xlsx" className="hidden" onChange={enviarArquivo} />
              <button type="button" disabled={rodando} onClick={() => fileRef.current?.click()} className="inline-flex items-center gap-1.5 px-3 h-10 rounded-lg border border-brand-600 text-brand-700 bg-white text-sm font-semibold hover:bg-brand-50 disabled:opacity-50">
                <Upload size={15} /> Enviar planilha
              </button>
            </>
          )}
        </div>
      </div>

      {erro && <div className="px-4 py-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-800">{erro}</div>}

      {(rodando || resultado) && (
        <div className="bg-white border border-gray-200 rounded-xl p-4 flex flex-col gap-2">
          {progresso.map((m, i) => <div key={i} className="text-sm text-gray-600">{m}</div>)}
          {rodando && <div className="text-sm text-brand-700 font-medium">Processando... a leitura leva cerca de 1 minuto.</div>}
          {resultado?.status === 'ok' && (
            <div className="text-sm text-emerald-800 flex items-center gap-2"><CheckCircle2 size={16} />
              Carga {resultado.carga_id} concluída: checklist {fmtInt(resultado.resultado?.cl?.novos)} novos,
              {' '}{fmtInt(resultado.resultado?.cl?.alterados)} alterados; propostas {fmtInt(resultado.resultado?.pr?.novos)} novas,
              {' '}{fmtInt(resultado.resultado?.pr?.alterados)} alteradas.</div>
          )}
          {resultado?.status === 'ja_importado' && <div className="text-sm text-gray-700">{resultado.mensagem}</div>}
          {resultado?.status === 'erro' && (
            <div className="text-sm text-red-800 flex items-center gap-2"><XCircle size={16} /> {resultado.mensagem}</div>
          )}
        </div>
      )}

      {status && !ult && (
        <div className="px-4 py-3 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-900">
          Nenhuma carga ainda. {isAdmin ? 'Use "Buscar no Outlook" ou "Enviar planilha".' : 'Peça a um administrador para importar.'}
        </div>
      )}

      {ult && (
        <>
          <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))' }}>
            <Numero rotulo="Planilha de" valor={fmtDia(ult.data_planilha)}
              detalhe={`importada ${fmtDiaHora(ult.carimbo)} · ${ult.origem}`} />
            <Numero rotulo="Itens de checklist" valor={fmtInt(status.totais?.kpi_checklist?.ativos)}
              detalhe={`${fmtInt(status.totais?.kpi_checklist?.ausentes)} saíram da planilha`} />
            <Numero rotulo="Itens de proposta" valor={fmtInt(status.totais?.kpi_proposta?.ativos)}
              detalhe={`${fmtInt(status.totais?.kpi_proposta?.ausentes)} saíram da planilha`} />
            <Numero rotulo="Confere com a dinâmica" valor={conf ? `${confOk} de ${confTotal}` : '—'}
              detalhe={conf ? 'status do checklist: itens e editais' : 'dinâmica não encontrada'} />
          </div>

          <FunilDispensa ligacao={ligacao} funil={funil} />

          {res?.avisos?.length > 0 && (
            <div className="px-4 py-3 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-900 flex gap-2">
              <AlertTriangle size={16} className="flex-shrink-0 mt-0.5" />
              <ul className="list-disc ml-4">{res.avisos.map((a, i) => <li key={i}>{a}</li>)}</ul>
            </div>
          )}

          {conf && (
            <section className="bg-white border border-gray-200 rounded-xl overflow-hidden">
              <h2 className="px-4 pt-4 pb-2 text-sm font-semibold text-gray-900">Checklist por status — planilha × base importada</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 text-gray-600 text-xs">
                    <tr><th className="text-left px-4 py-2">Status</th><th className="text-right px-4 py-2">Itens (dinâmica)</th>
                      <th className="text-right px-4 py-2">Itens (base)</th><th className="text-right px-4 py-2">Editais (dinâmica)</th>
                      <th className="text-right px-4 py-2">Editais (base)</th></tr>
                  </thead>
                  <tbody>
                    {Object.entries(conf).map(([st, v]) => {
                      const igual = JSON.stringify(v.planilha) === JSON.stringify(v.base)
                      return (
                        <tr key={st} className="border-t border-gray-100">
                          <td className="px-4 py-2">{st}</td>
                          <td className="px-4 py-2 text-right">{fmtInt(v.planilha[0])}</td>
                          <td className={`px-4 py-2 text-right ${igual ? '' : 'text-red-700 font-semibold'}`}>{fmtInt(v.base[0])}</td>
                          <td className="px-4 py-2 text-right">{fmtInt(v.planilha[1])}</td>
                          <td className={`px-4 py-2 text-right ${igual ? '' : 'text-red-700 font-semibold'}`}>{fmtInt(v.base[1])}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}

      <section className="bg-white border border-gray-200 rounded-xl overflow-hidden">
        <h2 className="px-4 pt-4 pb-2 text-sm font-semibold text-gray-900">Histórico de cargas</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-600 text-xs">
              <tr><th className="text-left px-4 py-2">Planilha de</th><th className="text-left px-4 py-2">Importada</th>
                <th className="text-left px-4 py-2">Origem</th><th className="text-left px-4 py-2">Status</th>
                <th className="text-right px-4 py-2">Checklist novos / alterados / saíram</th>
                <th className="text-right px-4 py-2">Proposta novos / alterados / saíram</th>
                <th className="text-left px-4 py-2">Observação</th></tr>
            </thead>
            <tbody>
              {cargas.map(c => {
                const r = c.resumo?.resultado
                const trio = (x) => (x ? `${fmtInt(x.novos)} / ${fmtInt(x.alterados)} / ${fmtInt(x.ausentes)}` : '—')
                return (
                  <tr key={c.id} className="border-t border-gray-100 align-top">
                    <td className="px-4 py-2 whitespace-nowrap">{fmtDia(c.data_planilha)}</td>
                    <td className="px-4 py-2 whitespace-nowrap">{fmtDiaHora(c.carimbo)}</td>
                    <td className="px-4 py-2">{c.origem}</td>
                    <td className="px-4 py-2"><StatusCarga status={c.status} /></td>
                    <td className="px-4 py-2 text-right whitespace-nowrap">{trio(r?.cl)}</td>
                    <td className="px-4 py-2 text-right whitespace-nowrap">{trio(r?.pr)}</td>
                    <td className="px-4 py-2 text-gray-600 max-w-md">{c.mensagem || ''}</td>
                  </tr>
                )
              })}
              {cargas.length === 0 && <tr><td colSpan={7} className="px-4 py-6 text-center text-gray-500">Nenhuma carga registrada.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
