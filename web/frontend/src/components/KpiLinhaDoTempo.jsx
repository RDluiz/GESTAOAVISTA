import { createContext, useContext, useEffect, useState } from 'react'
import { History, X } from 'lucide-react'
import { getKpiLinhaDoTempo } from '../api/kpi'

/**
 * Linha do tempo de um item do Processos KPI (12/11/2026, pedido do Luiz):
 * clicar num item em QUALQUER aba abre este painel lateral com tudo o que
 * aconteceu com ele na planilha — checklist e proposta juntos, mais o
 * contrato ligado. Regras no backend (services/kpi_linha_tempo.py).
 *
 * Uso: a página envolve tudo em <LinhaDoTempoProvider>; cada tabela pega
 * `const abrir = useLinhaDoTempo()` e, na linha,
 * `onClick={e => clicouLinha(e, () => abrir({ aba: 'cl', chave }))}`.
 * Alvos: { aba, chave } · { codigo } (checklist inteiro) · { contrato_id }.
 *
 * Datas chegam como "AAAA-MM-DD": fatiar a string evita o fuso do navegador
 * (tests/test_frontend_fuso.py).
 */

const fmtDia = (s) => (s ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '—')
const ehData = (s) => typeof s === 'string' && /^\d{4}-\d{2}-\d{2}/.test(s)
const ehNumero = (s) => typeof s === 'string' && /^-?\d+(\.\d+)?$/.test(s)

function fmtValor(v, campo) {
  if (v == null || v === '') return '(vazio)'
  if (ehData(v)) return fmtDia(v) + (v.length >= 16 && v.slice(11, 16) !== '00:00' ? ` ${v.slice(11, 16)}` : '')
  if (ehNumero(v) && /^(valor|preco)/.test(campo || '')) {
    return `R$ ${Number(v).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
  }
  return v
}

const TEXTO_TIPO = { novo: 'Entrou na planilha', saiu: 'Saiu da planilha', voltou: 'Voltou à planilha', trocou_item: 'Trocou o código do item' }
const COR = { planilha: 'bg-gray-400', contrato: 'bg-emerald-500', historico: 'bg-brand-600' }
const ROT_ABA = { cl: 'Checklist', pr: 'Proposta' }

const Ctx = createContext(null)

/** Função para abrir o painel; fora do provider não faz nada. */
export function useLinhaDoTempo() {
  return useContext(Ctx) || (() => {})
}

/** Clique na linha da tabela — ignora clique em botão, link ou campo, que têm ação própria. */
export function clicouLinha(e, abrir) {
  if (e.target.closest && e.target.closest('button, a, input, select, textarea, label, form')) return
  abrir()
}

export function LinhaDoTempoProvider({ children }) {
  const [alvo, setAlvo] = useState(null)
  return (
    <Ctx.Provider value={setAlvo}>
      {children}
      {alvo && <PainelLinhaDoTempo alvo={alvo} fechar={() => setAlvo(null)} />}
    </Ctx.Provider>
  )
}

function CabecalhoItem({ it, n }) {
  const status = it.aba === 'cl' ? it.status_checklist : it.status_item || it.status
  return (
    <li className="border border-gray-200 rounded-lg px-3 py-2 text-sm">
      <div className="flex items-center gap-2 flex-wrap">
        {n != null && <span className="text-[11px] font-bold text-gray-500">#{n}</span>}
        <span className={`text-[11px] font-semibold px-1.5 py-0.5 rounded ${it.aba === 'cl' ? 'bg-sky-100 text-sky-900' : 'bg-violet-100 text-violet-900'}`}>
          {ROT_ABA[it.aba]} {it.aba === 'cl' ? it.codigo : it.cod_proposta}
        </span>
        {it.aba === 'pr' && it.checklist_origem && <span className="text-xs text-gray-500">do checklist {it.checklist_origem}</span>}
        {status && <span className="text-xs font-semibold text-gray-800">{status}</span>}
        {it.aba === 'pr' && it.status && it.status_item && <span className="text-xs text-gray-500">· proposta {it.status}</span>}
        {!it.ativo && <span className="text-[11px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-800">saiu da planilha</span>}
      </div>
      <div className="font-medium text-gray-900 mt-0.5">{it.produto || '—'}</div>
      <div className="text-xs text-gray-500">
        {it.cliente} · {it.uf}{it.cod_edital || it.edital ? ` · edital ${it.cod_edital || it.edital}` : ''}
        {it.aba === 'cl' && it.contratos ? ` · contrato ${it.contratos}` : ''}{it.aba === 'cl' && it.vendeu ? ' · já vendeu' : ''}
        {it.aba === 'pr' && it.concorrente ? ` · concorrente ${it.concorrente}` : ''}
      </div>
    </li>
  )
}

function Evento({ e, numero, muitos }) {
  const titulo = e.tipo === 'marco' ? e.rotulo
    : e.tipo === 'alterado' ? <>{e.rotulo}: {fmtValor(e.de, e.campo)} → <b>{fmtValor(e.para, e.campo)}</b></>
      : e.tipo === 'trocou_item' ? <>{TEXTO_TIPO.trocou_item}: {e.de} → <b>{e.para}</b></>
        : TEXTO_TIPO[e.tipo] || e.tipo
  const fonte = e.origem === 'planilha' ? 'data que a planilha traz'
    : e.origem === 'contrato' ? 'do contrato ligado'
      : e.fonte_fato ? `data da coluna "${e.fonte_fato}" · vista na planilha de ${fmtDia(e.visto_em)}`
        : e.visto_desde ? `mudou entre as planilhas de ${fmtDia(e.visto_desde)} e ${fmtDia(e.visto_em)}`
          : `vista na planilha de ${fmtDia(e.visto_em)}`
  const quais = muitos ? e.chaves.map(k => numero[k]).filter(Boolean) : []
  return (
    <li className="relative pl-5 py-1">
      <span className={`absolute left-0 top-2.5 w-2.5 h-2.5 rounded-full ${COR[e.origem] || 'bg-gray-400'}`} />
      <div className="text-sm text-gray-900">
        {e.hora && <span className="text-gray-500 mr-1">{e.hora}</span>}
        {titulo}
        {e.futuro && <span className="ml-1.5 text-[11px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-800">previsto</span>}
      </div>
      <div className="text-xs text-gray-500">
        <span className={e.aba === 'cl' ? 'text-sky-800' : 'text-violet-800'}>{ROT_ABA[e.aba]}</span>
        {quais.length > 0 && <> · {quais.length === 1 ? `item #${quais[0]}` : `itens ${quais.map(n => `#${n}`).join(', ')}`}</>}
        {' · '}{fonte}
      </div>
    </li>
  )
}

function PainelLinhaDoTempo({ alvo, fechar }) {
  const [d, setD] = useState(null)
  const [erro, setErro] = useState('')
  const [soMudancas, setSoMudancas] = useState(false)
  const chave = JSON.stringify(alvo)
  useEffect(() => {
    setD(null); setErro('')
    getKpiLinhaDoTempo(alvo).then(setD).catch(e => setErro(e?.response?.data?.detail || e.message))
  }, [chave]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const tecla = (e) => { if (e.key === 'Escape') fechar() }
    window.addEventListener('keydown', tecla)
    return () => window.removeEventListener('keydown', tecla)
  }, [fechar])

  const itens = d?.itens || []
  const muitos = itens.filter(i => i.aba === 'cl').length > 1 || itens.filter(i => i.aba === 'pr').length > 1
  const numero = Object.fromEntries(itens.map((it, i) => [it.chave, i + 1]))
  const eventos = (d?.eventos || []).filter(e => !soMudancas || e.origem === 'historico')
  const porDia = []
  for (const e of eventos) {
    const ult = porDia[porDia.length - 1]
    if (ult && ult.data === e.data) ult.eventos.push(e)
    else porDia.push({ data: e.data, eventos: [e] })
  }

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label="Linha do tempo do item">
      <div className="absolute inset-0 bg-black/30" onClick={fechar} />
      <aside className="relative w-full max-w-xl h-full bg-white shadow-xl flex flex-col">
        <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200">
          <h2 className="text-base font-semibold text-gray-900 flex items-center gap-2"><History size={18} className="text-brand-600" /> Linha do tempo</h2>
          <button type="button" onClick={fechar} aria-label="Fechar" className="p-2 rounded hover:bg-gray-100"><X size={18} /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-4 py-3 flex flex-col gap-4">
          {!d && !erro && <div className="text-sm text-gray-500">Carregando...</div>}
          {erro && <div className="text-sm text-red-700">{erro}</div>}
          {d?.motivo === 'fora_do_setor' && <div className="text-sm text-gray-700">Este item é de fora do seu setor.</div>}
          {d?.motivo === 'nao_encontrado' && (
            <div className="text-sm text-gray-700">
              {alvo.contrato_id ? 'Este contrato não está ligado a nenhum item da planilha KPI (CNPJ + processo + item).' : 'Item não encontrado na planilha KPI.'}
            </div>
          )}
          {itens.length > 0 && (<>
            <ul className="flex flex-col gap-2">
              {itens.map(it => <CabecalhoItem key={`${it.aba}|${it.chave}`} it={it} n={muitos ? numero[it.chave] : null} />)}
            </ul>
            {d.cortado && (
              <div className="text-xs px-3 py-2 rounded bg-amber-50 border border-amber-200 text-amber-900">
                Este checklist tem {d.n_itens_total} itens e propostas; aparecem os {d.max_itens} primeiros. Abra um item pela aba Checklist para ver só ele.
              </div>
            )}
            <label className="flex items-center gap-1.5 text-xs text-gray-700">
              <input type="checkbox" checked={soMudancas} onChange={e => setSoMudancas(e.target.checked)} /> Só as mudanças vistas pelo sistema
            </label>
            {porDia.length === 0 && <div className="text-sm text-gray-500">Nenhum acontecimento registrado.</div>}
            <ol className="flex flex-col gap-3">
              {porDia.map(g => (
                <li key={g.data}>
                  <div className="text-xs font-bold text-gray-600 uppercase tracking-wide">{fmtDia(g.data)}</div>
                  <ol className="border-l border-gray-200 ml-1 mt-1">
                    {g.eventos.map((e, i) => <Evento key={i} e={e} numero={numero} muitos={muitos} />)}
                  </ol>
                </li>
              ))}
            </ol>
          </>)}
        </div>
        {d && (
          <div className="px-4 py-2 border-t border-gray-200 text-xs text-gray-500 flex flex-wrap gap-x-3 gap-y-1">
            <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-gray-400" /> data que a planilha traz</span>
            <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-brand-600" /> mudança vista pelo sistema</span>
            <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-emerald-500" /> contrato</span>
            {d.historico_desde && <span>As mudanças só são guardadas desde {fmtDia(d.historico_desde)}; antes disso aparecem apenas as datas da planilha.</span>}
          </div>
        )}
      </aside>
    </div>
  )
}
