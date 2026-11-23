import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertTriangle, CheckCircle2, FileSpreadsheet, Mail, RefreshCw, Upload, XCircle } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getKpiCargas, getKpiStatus, enviarKpiPlanilha, getKpiOpcoes, getKpiPainel } from '../api/kpi'
import { AndamentoDl, BarraFiltros, Dispensas, Mudancas, QualidadeDados, FILTROS_VAZIOS, NaoCaptados, SaldoVencer, VisaoGeral, paramsDe } from '../components/KpiAbas'
import { useConsultor } from '../hooks/useConsultor'
import { CAPA_VAZIA, ChecklistLista, Painel, ProcurarProcessos, PropostaResumo } from '../components/KpiPainel'
import { LinhaDoTempoProvider } from '../components/KpiLinhaDoTempo'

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

  // Abas (fases 3 e 4) e filtros. Os filtros ficam no navegador; o consultor
  // começa no escolhido no menu lateral (useConsultor).
  const { consultor: consultorGlobal, setorFixo } = useConsultor()
  const [aba, setAba] = useState('painel')
  // Procurar nas duas agendas (23/11/2026): a caixa fica sempre à vista.
  const [textoBusca, setTextoBusca] = useState('')
  const [termo, setTermo] = useState('')
  const procurar = (e) => { e.preventDefault(); setTermo(textoBusca); setAba('busca') }
  const [subDl, setSubDl] = useState('sem_venda')
  // Segmentações da capa (ano, equipe, analista...): valem para Painel e Checklist;
  // a aba Proposta tem as suas (lá status/indústria significam outra coluna).
  const [capa, setCapa] = useState(CAPA_VAZIA)
  const [capaPr, setCapaPr] = useState(CAPA_VAZIA)
  const [verFiltros, setVerFiltros] = useState(false)
  const [filtros, setFiltros] = useState(() => {
    let salvo = null
    try { salvo = JSON.parse(localStorage.getItem('kpi_filtros') || 'null') } catch { /* sem storage */ }
    const base = { ...FILTROS_VAZIOS, ...(salvo || {}) }
    if (!Array.isArray(base.clientes)) base.clientes = []
    if (!Array.isArray(base.ufs)) base.ufs = []
    if (setorFixo) base.consultor = setorFixo
    else if (!salvo && consultorGlobal) base.consultor = consultorGlobal
    return base
  })
  const [opcoes, setOpcoes] = useState(null)
  const [painel, setPainel] = useState(null)
  const [erroPainel, setErroPainel] = useState('')
  useEffect(() => {
    try { localStorage.setItem('kpi_filtros', JSON.stringify(filtros)) } catch { /* sem storage: só não lembra */ }
  }, [filtros])
  useEffect(() => {
    if (!status?.ultima_carga_ok) return
    getKpiOpcoes().then(setOpcoes).catch(() => { /* seletores vazios: filtros digitados ainda valem */ })
  }, [status?.ultima_carga_ok?.id])
  const chaveFiltros = JSON.stringify(filtros)
  useEffect(() => {
    if (!status?.ultima_carga_ok) return
    setPainel(null); setErroPainel('')
    getKpiPainel(paramsDe(filtros))
      .then(setPainel)
      .catch(e => setErroPainel(e?.response?.data?.detail || e.message))
  }, [status?.ultima_carga_ok?.id, chaveFiltros]) // eslint-disable-line react-hooks/exhaustive-deps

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

  // Linha do tempo (12/11/2026): clicar num item de qualquer aba abre o painel lateral.
  return (
    <LinhaDoTempoProvider>
    <div className="p-4 md:p-6 flex flex-col gap-5 max-w-6xl">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-gray-900 flex items-center gap-2">
            <FileSpreadsheet size={22} className="text-brand-600" /> Processos KPI
          </h1>
          <p className="text-sm text-gray-600">
            Planilha "KPI DE PROCESSOS DIÁRIO"{ult ? ` de ${fmtDia(ult.data_planilha)}` : ''} — ligada a contratos, vendas, títulos e ao radar do PNCP.
          </p>
        </div>
        <div className="flex flex-wrap gap-2 items-center">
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

      {status?.cadeia?.faltando?.length > 0 && (
        <div className="px-4 py-3 rounded-lg bg-amber-50 border border-amber-300 text-sm text-amber-900">
          <b>Planilhas atrasadas.</b> A última importada é de <b>{fmtDia(status.cadeia.ultima)}</b> e faltam {status.cadeia.faltando.length} dia(s) útil(eis):
          {' '}{status.cadeia.faltando.map(fmtDia).join(', ')}.
          {' '}Na próxima importação pelo Outlook (automática ou pelo botão), o sistema busca <b>todas</b> e importa em sequência, da mais antiga para a mais nova.
          {' '}Até lá, os números estão parados em {fmtDia(status.cadeia.ultima)}.
          {' '}<b>Não envie só a planilha mais nova pelo botão "Enviar planilha"</b>: depois dela as anteriores não entram mais, e as mudanças desses dias aparecem juntas, sem as etapas do meio.
        </div>
      )}

      {ult && (
        <form onSubmit={procurar} className="flex gap-2">
          <input value={textoBusca} onChange={e => setTextoBusca(e.target.value)}
            placeholder="Procurar processo nas agendas checklist e proposta: nº do checklist ou da proposta, edital, processo, CNPJ, cliente, produto, concorrente..."
            className="flex-1 h-11 rounded-lg border border-gray-300 bg-white text-sm px-3 focus:border-brand-600" />
          <button type="submit" className="h-11 px-4 rounded-lg bg-brand-700 text-white text-sm font-semibold hover:bg-brand-900">Procurar</button>
        </form>
      )}

      {ult && aba !== 'importacao' && (verFiltros
        ? <div className="flex flex-col gap-1">
            <BarraFiltros opcoes={opcoes} filtros={filtros} mudar={setFiltros} setorFixo={setorFixo} />
            <button type="button" onClick={() => setVerFiltros(false)} className="self-start text-xs text-gray-600 underline">esconder filtros gerais</button>
          </div>
        : <button type="button" onClick={() => setVerFiltros(true)}
            className="self-start text-sm px-3 h-9 rounded-lg border border-gray-300 bg-white text-gray-700 hover:bg-gray-50">
            Filtros gerais: {[filtros.consultor, filtros.regional, filtros.ufs.length ? filtros.ufs.join(', ') : '', filtros.clientes.length ? `${filtros.clientes.length} cliente(s)` : '', filtros.cliente, filtros.produto, filtros.de || filtros.ate ? `abertura ${fmtDia(filtros.de)} a ${fmtDia(filtros.ate)}` : ''].filter(Boolean).join(' · ') || 'nenhum'} — alterar
          </button>)}

      <nav className="flex flex-wrap border-b border-gray-200 -mb-2" role="tablist">
        {[
          ...(termo ? [['busca', `Busca: ${termo.length > 18 ? termo.slice(0, 18) + '…' : termo}`, null]] : []),
          ['painel', 'Painel', null],
          ['checklist', 'Checklist', null],
          ['proposta', 'Proposta', null],
          ['dl', 'Dispensas', painel?.dl_sem_venda?.total],
          ['nc', 'Não captados', painel?.nao_captados?.total],
          ['vendas', 'Contratos e vendas', painel?.saldo?.total],
          ['mudou', 'Histórico', null],
          ...(isAdmin ? [['importacao', 'Importação', null]] : []),
        ].map(([id, rot, n]) => (
          <button key={id} type="button" role="tab" aria-selected={aba === id} onClick={() => setAba(id)}
            className={`px-3.5 min-h-[44px] flex items-center gap-2 text-sm border-b-[3px] ${aba === id ? 'border-brand-600 text-brand-900 font-semibold' : 'border-transparent text-gray-600 hover:text-gray-900'}`}>
            {rot}
            {n != null && <span className={`text-[11px] font-semibold px-1.5 py-0.5 rounded-full ${aba === id ? 'bg-sky-100 text-brand-900' : 'bg-gray-100 text-gray-700'}`}>{Number(n).toLocaleString('pt-BR')}</span>}
          </button>
        ))}
      </nav>

      {aba !== 'importacao' && status && !ult && (
        <div className="px-4 py-3 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-900">
          Nenhuma carga ainda — veja a aba Importação.
        </div>
      )}
      {aba === 'busca' && ult && <ProcurarProcessos filtros={filtros} termo={termo} />}
      {aba === 'painel' && ult && <Painel filtros={filtros} capa={capa} mudarCapa={setCapa} irPara={setAba} painelAntigo={painel} />}
      {aba === 'checklist' && ult && <ChecklistLista filtros={filtros} capa={capa} mudarCapa={setCapa} />}
      {aba === 'proposta' && ult && <PropostaResumo filtros={filtros} capa={capaPr} mudarCapa={setCapaPr} />}
      {aba === 'dl' && ult && (<>
        <div className="flex gap-2">
          {[['sem_venda', 'Ganhas sem venda'], ['andamento', 'Andamento no PNCP']].map(([id, rot]) => (
            <button key={id} type="button" onClick={() => setSubDl(id)}
              className={`h-9 px-3 rounded-lg border text-sm ${subDl === id ? 'border-brand-600 bg-brand-700 text-white' : 'border-gray-300 bg-white text-gray-700'}`}>{rot}</button>))}
        </div>
        {subDl === 'sem_venda' ? <Dispensas filtros={filtros} /> : <AndamentoDl filtros={filtros} />}
      </>)}
      {aba === 'nc' && ult && <NaoCaptados filtros={filtros} />}
      {aba === 'vendas' && ult && (<>
        {erroPainel
          ? <div className="px-4 py-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-800">{erroPainel}</div>
          : <VisaoGeral dados={painel} irPara={(a) => setAba({ geral: 'painel', saldo: 'vendas', andamento: 'dl' }[a] || a)} />}
        <SaldoVencer filtros={filtros} />
      </>)}
      {aba === 'mudou' && ult && <Mudancas filtros={filtros} />}

      {aba === 'importacao' && (<>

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
          {resultado?.lacunas_recuperadas?.length > 0 && (
            <div className="text-sm text-gray-700">Planilhas que faltavam:{' '}
              {resultado.lacunas_recuperadas.map(l => `${fmtDia(l.data)} ${l.status === 'ok' ? 'importada' : l.status === 'nao_encontrada' ? 'não achada no Outlook' : `(${l.mensagem || l.status})`}`).join(' · ')}</div>
          )}
          {resultado?.status === 'ja_importado' && <div className="text-sm text-gray-700">{resultado.mensagem}</div>}
          {resultado?.status === 'erro' && (
            <div className="text-sm text-red-800 flex items-center gap-2"><XCircle size={16} /> {resultado.mensagem}</div>
          )}
        </div>
      )}

      {status?.cadeia?.buracos?.length > 0 && (
        <div className="px-4 py-3 rounded-lg bg-gray-50 border border-gray-200 text-sm text-gray-700">
          <b>Dias úteis sem planilha</b> desde {fmtDia(status.cadeia.primeira)} (feriado, e-mail não enviado ou apagado):
          {' '}{status.cadeia.buracos.map(fmtDia).join(', ')}. Mudanças desses dias aparecem na planilha seguinte; quando a planilha traz a data do acontecimento, ela é usada.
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

      {ult && <QualidadeDados />}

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
      </>)}
    </div>
    </LinhaDoTempoProvider>
  )
}
