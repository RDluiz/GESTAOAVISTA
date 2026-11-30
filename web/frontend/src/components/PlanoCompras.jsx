import { useEffect, useMemo, useState } from 'react'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid,
} from 'recharts'
import { Loader2, AlertTriangle, X, Filter, Info, CalendarClock, RefreshCw, ShieldCheck, FileWarning } from 'lucide-react'
import { usePersistedState } from '../hooks/usePersistedState'
import { fmtBRL, fmtBRLM } from '../utils/format'
import {
  getMercadoPlano, getMercadoPlanoCobertura, getMercadoPlanoRisco, reconstruirCobertura,
  getMercadoStatus, corrigirItemPlano, apagarCorrecaoItemPlano,
} from '../api/mercado'

// Plano de compras (PCA publicado no PNCP): o que cada órgão AINDA vai comprar,
// com quantidade, valor estimado e a data em que pretende comprar. A tela lê o
// banco local; a busca é por demanda (botão na Atualização dos dados).

const ANO = new Date().getFullYear()
const FILTROS_VAZIOS = {
  uf: [], ano: String(ANO), data_ini: '', data_fim: '', molecula: [], laboratorio: '', busca: '',
  so_carteira: false, mostrar_excluidos: false, acao_judicial: false, grupo: '',
}
const UF_NOME = {
  AC: 'Acre', AL: 'Alagoas', AP: 'Amapá', AM: 'Amazonas', BA: 'Bahia', CE: 'Ceará', DF: 'Distrito Federal',
  ES: 'Espírito Santo', GO: 'Goiás', MA: 'Maranhão', MT: 'Mato Grosso', MS: 'Mato Grosso do Sul',
  MG: 'Minas Gerais', PA: 'Pará', PB: 'Paraíba', PR: 'Paraná', PE: 'Pernambuco', PI: 'Piauí',
  RJ: 'Rio de Janeiro', RN: 'Rio Grande do Norte', RS: 'Rio Grande do Sul', RO: 'Rondônia', RR: 'Roraima',
  SC: 'Santa Catarina', SP: 'São Paulo', SE: 'Sergipe', TO: 'Tocantins', BR: 'Ministério da Saúde',
}
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
const dataBR = s => (s && s.length >= 10 ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '—')
const mesBR = am => (am ? `${MESES[Number(am.slice(5, 7)) - 1]}/${am.slice(2, 4)}` : '')
const qtd = v => (v === null || v === undefined ? '—' : Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 2 }))
const hojeISO = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
const inputCls = 'border border-gray-200 rounded-lg px-2 py-1.5 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-brand-200'

// Cruzamento PCA × contratos. Os status vêm do backend em minúsculas.
const COB_STATUS = {
  coberto: { label: 'Coberto', cls: 'bg-green-50 text-green-700 border-green-200' },
  coberto_estado: { label: 'Estado (unidade não confirmada)', cls: 'bg-sky-50 text-sky-700 border-sky-200' },
  coberto_apresentacao_diferente: { label: 'Coberto ~ outra apresentação', cls: 'bg-teal-50 text-teal-700 border-teal-200' },
  apresentacao_nao_conferida: { label: 'Apresentação não conferida', cls: 'bg-violet-50 text-violet-700 border-violet-200' },
  saldo_nao_conferido: { label: 'Saldo não conferido', cls: 'bg-yellow-50 text-yellow-700 border-yellow-200' },
  saldo_insuficiente: { label: 'Saldo insuficiente', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
  vence_antes: { label: 'Vence antes da compra', cls: 'bg-orange-50 text-orange-700 border-orange-200' },
  contrato_encerrado: { label: 'Contrato encerrado (histórico)', cls: 'bg-stone-50 text-stone-600 border-stone-200' },
  sem_contrato: { label: 'Sem contrato (oportunidade)', cls: 'bg-gray-50 text-gray-600 border-gray-200' },
}
// Variantes do card "Com contrato nosso" (decisão de 29/10/2026). A ordem é a
// mesma do backend; "Coberto" puro (card próprio) é só `coberto`.
const CARD_VARIANTES = [
  ['coberto', 'Coberto'],
  ['coberto_apresentacao_diferente', '~ outra apresentação'],
  ['coberto_estado', 'Estado (mesma raiz de CNPJ)'],
  ['apresentacao_nao_conferida', 'Apresentação não conferida'],
  ['saldo_nao_conferido', 'Saldo não conferido'],
]
const RISCO_LABEL = {
  sem_plano_completo: 'Risco (plano completo)',
  plano_agregado: 'Plano agregado',
  plano_nao_coletado: 'Plano não coletado',
  plano_incompleto: 'Plano incompleto',
  plano_parcial_fonte: 'Plano parcial na fonte',
  fora_planejamento_judicial_dispensa: 'Fora do planejamento (judicial/dispensa)',
}
// Grupos da classificação do item planejado (Ponto 7). Grupo vazio = linha
// antiga, gravada quando a tabela só guardava medicamento.
const GRUPO_ITEM = {
  medicamento: { label: 'Medicamento', cls: 'bg-green-50 text-green-700 border-green-200' },
  medicamento_sem_molecula: { label: 'Sem molécula', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
  outros: { label: 'Outros (nutrição/suplemento)', cls: 'bg-indigo-50 text-indigo-700 border-indigo-200' },
  nao_medicamento: { label: 'Não medicamento', cls: 'bg-gray-100 text-gray-600 border-gray-200' },
  a_revisar: { label: 'A revisar', cls: 'bg-sky-50 text-sky-700 border-sky-200' },
  '': { label: 'Medicamento (legado)', cls: 'bg-green-50 text-green-700 border-green-200' },
}
const COB_MOTIVO = {
  coberto: 'Contrato vigente para a molécula',
  estado_nao_confirmado: 'Vínculo por UASG: a unidade do plano não é confirmada',
  mesma_raiz_cnpj: 'Mesma raiz de CNPJ: a unidade do plano não é confirmada',
  apresentacao_diferente: 'Mesma molécula, outra dose/forma (~ outra apresentação)',
  apresentacao_nao_conferida: 'Um lado declara a forma e o outro não',
  unidade: 'Unidade do contrato não comparável com a do plano',
  sem_saldo: 'Contrato vigente sem saldo',
  quantidade: 'Quantidade planejada maior que o saldo',
  vigencia: 'O contrato vence antes da data desejada',
  vigencia_anterior_ao_ano: 'Contrato encerrado antes do ano do plano (histórico)',
  sem_contrato: 'Nenhum contrato nosso para este órgão/molécula',
}
const MODALIDADES = [
  'PREGÃO ELETRÔNICO', 'PREGÃO PRESENCIAL', 'DISPENSA DE LICITAÇÃO', 'DISPENSA ELETRÔNICA',
  'ADESÃO A ATA', 'INEXIGIBILIDADE', 'BLOQUEIO JUDICIAL', 'ADITIVO', 'CONVITE',
  'CONCORRÊNCIA PÚBLICA', 'TOMADA DE PREÇOS', 'EMERGENCIAL',
]
const MOTIVOS = [
  ['apresentacao_diferente', 'Apresentação diferente'],
  ['apresentacao_nao_conferida', 'Apresentação não conferida'],
  ['unidade', 'Saldo não conferido (unidade)'],
  ['sem_saldo', 'Sem saldo'],
  ['quantidade', 'Quantidade maior que o saldo'],
  ['vigencia', 'Vence antes'],
  ['estado_nao_confirmado', 'Unidade não confirmada'],
  ['mesma_raiz_cnpj', 'Mesma raiz de CNPJ'],
]
const truncar = (s, n = 150) => (s && s.length > n ? s.slice(0, n - 1) + '…' : s || '—')
// Valor do plano que a fonte publicou como 0: não é R$ 0, é valor não informado.
const FONTE_SEM_VALOR = 'valor não informado pela fonte'
const fmtBRLFonte = v => (v === null || v === undefined || Number(v) === 0 ? FONTE_SEM_VALOR : fmtBRL(v))
const fmtBRLMFonte = (v, naoInformado = false) =>
  (naoInformado || v === null || v === undefined || Number(v) === 0 ? FONTE_SEM_VALOR : fmtBRLM(v))

function Campo({ label, children }) {
  return <label className="flex flex-col gap-1 text-xs font-medium text-gray-600 min-w-[130px]">{label}{children}</label>
}

function Card({ label, valor, sub, destaque }) {
  return (
    <div className={`bg-white rounded-xl shadow-sm border ${destaque ? 'border-brand-300' : 'border-gray-100'} p-4 flex-1 min-w-[150px]`}>
      <p className="text-xs text-gray-500 uppercase tracking-wide">{label}</p>
      <p className={`text-2xl font-bold mt-1 ${destaque ? 'text-brand-700' : 'text-gray-800'}`}>{valor}</p>
      {sub && <p className="text-xs text-gray-500 mt-1">{sub}</p>}
    </div>
  )
}

function paraParams(f) {
  return {
    uf: f.uf.length ? f.uf.join(',') : undefined,
    ano: f.ano || undefined,
    data_ini: f.data_ini || undefined,
    data_fim: f.data_fim || undefined,
    molecula: f.molecula.length ? f.molecula.join(',') : undefined,
    laboratorio: f.laboratorio || undefined,
    busca: f.busca || undefined,
    so_carteira: f.so_carteira ? 1 : 0,
    mostrar_excluidos: f.mostrar_excluidos ? 1 : 0,
    acao_judicial: f.acao_judicial ? 1 : 0,
    grupo: f.grupo || undefined,
  }
}

function Filtros({ rascunho, setRascunho, ufs, opcoes, aplicar, limpar, excluidos }) {
  const [molTexto, setMolTexto] = useState('')
  const set = (k, v) => setRascunho(r => ({ ...r, [k]: v }))
  const addMol = () => {
    const m = molTexto.trim().toUpperCase()
    if (m && !rascunho.molecula.includes(m)) set('molecula', [...rascunho.molecula, m])
    setMolTexto('')
  }
  const toggleUf = u => set('uf', rascunho.uf.includes(u) ? rascunho.uf.filter(x => x !== u) : [...rascunho.uf, u])
  const proximos90 = () => {
    const d = new Date(); d.setDate(d.getDate() + 90)
    const fim = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
    setRascunho(r => ({ ...r, data_ini: hojeISO(), data_fim: fim }))
  }
  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-3">
      <div className="flex flex-wrap gap-1 items-center text-xs">
        <span className="text-gray-600 font-medium mr-1">Órgão:</span>
        {ufs.map(u => (
          <button key={u} onClick={() => toggleUf(u)}
            className={`px-2 py-0.5 rounded-full border ${rascunho.uf.includes(u) ? 'bg-brand-600 text-white border-brand-600' : 'border-gray-200 text-gray-600 hover:bg-gray-50'}`}>
            {UF_NOME[u] || u}
          </button>
        ))}
        {rascunho.uf.length > 0 && <button className="text-gray-500 underline ml-1" onClick={() => set('uf', [])}>todos</button>}
      </div>
      <div className="flex flex-wrap gap-3 items-end">
        <Campo label="Ano do plano">
          <select className={inputCls} value={rascunho.ano} onChange={e => set('ano', e.target.value)}>
            {[ANO - 1, ANO, ANO + 1].map(a => <option key={a} value={String(a)}>{a}</option>)}
          </select>
        </Campo>
        <Campo label="Compra prevista de">
          <input type="date" className={inputCls} value={rascunho.data_ini} onChange={e => set('data_ini', e.target.value)} />
        </Campo>
        <Campo label="até">
          <input type="date" className={inputCls} value={rascunho.data_fim} onChange={e => set('data_fim', e.target.value)} />
        </Campo>
        <button onClick={proximos90} className="px-2 py-1.5 border border-gray-200 rounded-lg text-xs text-gray-600 hover:bg-gray-50 mb-0.5">Próximos 90 dias</button>
        <Campo label="Produto (molécula)">
          <input list="plano-moleculas" className={inputCls} value={molTexto} placeholder="Digite e tecle Enter"
            onChange={e => setMolTexto(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addMol() } }} />
          <datalist id="plano-moleculas">
            {(opcoes?.moleculas || []).map(m => <option key={m} value={m} />)}
          </datalist>
        </Campo>
        <Campo label="Laboratório (da nossa carteira)">
          <select className={inputCls} value={rascunho.laboratorio} onChange={e => set('laboratorio', e.target.value)}>
            <option value="">Todos</option>
            {(opcoes?.laboratorios || []).map(l => <option key={l} value={l}>{l}</option>)}
          </select>
        </Campo>
        <Campo label="Texto na descrição">
          <input className={inputCls} value={rascunho.busca} placeholder="ex.: 50 MG" onChange={e => set('busca', e.target.value)} />
        </Campo>
        <Campo label="Grupo">
          <select className={inputCls} value={rascunho.grupo || ''} onChange={e => set('grupo', e.target.value)}>
            <option value="">Todos (medicamento + outros)</option>
            <option value="medicamento">Medicamentos</option>
            <option value="outros">Outros (nutrição/suplemento)</option>
            <option value="a_revisar">A revisar</option>
            <option value="nao_medicamento">Não medicamento</option>
          </select>
        </Campo>
        <label className="flex items-center gap-2 text-sm text-gray-700 pb-1.5">
          <input type="checkbox" checked={rascunho.so_carteira} onChange={e => set('so_carteira', e.target.checked)} />
          Só moléculas da carteira
        </label>
        <label className="flex items-center gap-2 text-sm text-gray-700 pb-1.5">
          <input type="checkbox" checked={rascunho.mostrar_excluidos}
            onChange={e => set('mostrar_excluidos', e.target.checked)} />
          Mostrar excluídos{excluidos ? ` (${Number(excluidos).toLocaleString('pt-BR')})` : ''}
        </label>
        <label className="flex items-center gap-2 text-sm text-gray-700 pb-1.5">
          <input type="checkbox" checked={rascunho.acao_judicial}
            onChange={e => set('acao_judicial', e.target.checked)} />
          Ação judicial
        </label>
        <div className="flex gap-2 pb-0.5">
          <button onClick={aplicar} className="flex items-center gap-1 px-3 py-1.5 bg-brand-600 text-white rounded-lg text-sm hover:bg-brand-700">
            <Filter size={14} /> Aplicar
          </button>
          <button onClick={limpar} className="px-3 py-1.5 border border-gray-200 rounded-lg text-sm text-gray-600 hover:bg-gray-50">Limpar</button>
        </div>
      </div>
      {rascunho.molecula.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {rascunho.molecula.map(m => (
            <span key={m} className="inline-flex items-center gap-1 bg-brand-50 text-brand-700 border border-brand-200 rounded-full px-2 py-0.5 text-xs">
              {m}
              <button aria-label={`Tirar ${m}`} onClick={() => set('molecula', rascunho.molecula.filter(x => x !== m))}><X size={12} /></button>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

// 23/11/2026: coluna UF, ordem por estado e também os órgãos consultados que
// não têm plano (ou nunca foram lidos) — antes eles sumiam e não dava para
// saber se o sistema tinha olhado. O backend manda `orgaos_sem_plano`.
const SITUACAO_SEM_PLANO = {
  sem_plano: ['não publicou plano neste ano', 'text-gray-500'],
  leitura_incompleta: ['leitura incompleta (vai tentar de novo)', 'text-amber-700'],
  nunca_lido: ['ainda não lido', 'text-gray-400'],
}

function TabelaPlanos({ planos, semPlano = [] }) {
  const linhas = [
    ...planos.map(p => ({ ...p, _tem: true })),
    ...semPlano.map(p => ({ ...p, _tem: false })),
  ].sort((a, b) => (a.uf || '').localeCompare(b.uf || '') || (b._tem - a._tem))
  return (
    <div className="overflow-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-gray-500 border-b">
            <th className="py-2 pr-2">UF</th>
            <th className="pr-2">Órgão</th><th className="pr-2 text-right">Plano inteiro</th>
            <th className="pr-2 text-right">Medicamentos</th><th className="pr-2 text-right">Itens de medicamento</th>
            <th className="pr-2 text-right">Da carteira</th><th className="pr-2">Detalhe</th><th>Atualizado pelo órgão</th>
          </tr>
        </thead>
        <tbody>
          {linhas.map(p => p._tem ? (
            <tr key={p.cnpj} className="border-b border-gray-50">
              <td className="py-1.5 pr-2 font-medium">{p.uf}</td>
              <td className="pr-2"><span className="font-medium">{p.sigla || p.uf}</span> <span className="text-xs text-gray-500">{p.orgao}</span></td>
              <td className="pr-2 text-right tabular-nums">{fmtBRLMFonte(p.valor_plano)}</td>
              <td className="pr-2 text-right tabular-nums"
                title={p.valor_medicamento_nao_informado
                  ? `${p.itens_sem_valor || 0} de ${p.itens_medicamento || 0} itens sem valor na fonte`
                  : ''}>
                {fmtBRLMFonte(p.valor_medicamento, p.valor_medicamento_nao_informado)}
              </td>
              <td className="pr-2 text-right tabular-nums">{p.itens_medicamento.toLocaleString('pt-BR')}</td>
              <td className="pr-2 text-right tabular-nums">{p.itens_carteira.toLocaleString('pt-BR')}</td>
              <td className="pr-2 text-xs">
                {p.possivel_corte && <span className="text-amber-700">possível corte na publicação</span>}
                {p.possivel_corte && (p.detalhado || !p.completo) ? ' · ' : ''}
                {p.detalhado ? <span className="text-green-700">por molécula</span> : <span className="text-amber-700">só valor agregado</span>}
                {!p.completo && !p.possivel_corte && <span className="text-amber-700"> · leitura incompleta</span>}
              </td>
              <td className="text-xs text-gray-500">{dataBR((p.atualizado_fonte || '').slice(0, 10))}</td>
            </tr>
          ) : (
            <tr key={p.cnpj} className="border-b border-gray-50 bg-gray-50/60">
              <td className="py-1.5 pr-2 font-medium text-gray-500">{p.uf}</td>
              <td className="pr-2"><span className="font-medium text-gray-600">{p.sigla}</span> <span className="text-xs text-gray-400">{p.orgao}</span></td>
              <td className="pr-2 text-right text-gray-400">—</td><td className="pr-2 text-right text-gray-400">—</td>
              <td className="pr-2 text-right text-gray-400">—</td><td className="pr-2 text-right text-gray-400">—</td>
              <td className={`pr-2 text-xs ${(SITUACAO_SEM_PLANO[p.situacao] || ['', ''])[1]}`}>
                {(SITUACAO_SEM_PLANO[p.situacao] || [p.situacao])[0]}
              </td>
              <td className="text-xs text-gray-400" title="Quando o sistema consultou">
                {p.coletado_em ? `consultado em ${dataBR(p.coletado_em.slice(0, 10))}` : ''}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TabelaMoleculas({ linhas, aoClicar }) {
  return (
    <div className="overflow-auto max-h-[32rem]">
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-white">
          <tr className="text-left text-xs text-gray-500 border-b">
            <th className="py-2 pr-2">Molécula</th><th className="pr-2 text-right">Planejado</th>
            <th className="pr-2 text-right">Próximos 90 dias</th><th className="pr-2">Próxima compra</th>
            <th className="pr-2">Onde</th><th className="pr-2 text-right">Itens</th>
            <th className="pr-2 text-right" title="Só nos estados que também têm base de compras">Já comprado no ano</th>
            <th>Laboratório (carteira)</th>
          </tr>
        </thead>
        <tbody>
          {linhas.map(m => (
            <tr key={m.molecula} className="border-b border-gray-50">
              <td className="py-1.5 pr-2"><button className="font-medium hover:underline" onClick={() => aoClicar(m.molecula)}>{m.molecula}</button></td>
              <td className="pr-2 text-right tabular-nums">{fmtBRLFonte(m.planejado)}</td>
              <td className="pr-2 text-right tabular-nums">{m.proximos_90 ? fmtBRL(m.proximos_90) : '—'}</td>
              <td className="pr-2 whitespace-nowrap">{dataBR(m.proxima_data)}</td>
              <td className="pr-2 text-xs">{m.estados.join(', ')}</td>
              <td className="pr-2 text-right">{m.itens}</td>
              <td className="pr-2 text-right tabular-nums text-xs">
                {m.comprado === null ? <span className="text-gray-400">sem base</span> : <>{fmtBRL(m.comprado)}{m.comprado_oncoprod ? <span className="text-brand-700"> (nós {fmtBRL(m.comprado_oncoprod)})</span> : null}</>}
              </td>
              <td className="text-xs text-gray-500">{m.laboratorios || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TabelaItens({ linhas, total, hoje, admin, aoCorrigir }) {
  const [pagina, setPagina] = useState(1)
  useEffect(() => { setPagina(1) }, [linhas])
  const POR = 50
  const paginas = Math.max(1, Math.ceil(linhas.length / POR))
  const fatia = linhas.slice((pagina - 1) * POR, pagina * POR)
  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-auto max-h-[32rem]">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-white">
            <tr className="text-left text-xs text-gray-500 border-b">
              <th className="py-2 pr-2">Compra prevista</th><th className="pr-2">Órgão</th><th className="pr-2">Item planejado</th>
              <th className="pr-2">Grupo</th><th className="pr-2">Molécula</th>
              <th className="pr-2 text-right">Quantidade</th>
              <th className="pr-2 text-right">Valor unit.</th><th className="pr-2 text-right">Valor total</th>
              {admin && <th className="pr-2" />}
            </tr>
          </thead>
          <tbody>
            {fatia.map((c, i) => {
              const g = GRUPO_ITEM[c.grupo] || GRUPO_ITEM['']
              const excluido = c.grupo === 'nao_medicamento'
              return (
                <tr key={`${c.cnpj}-${c.sequencial}-${c.numero_item}-${i}`}
                  className={`border-b border-gray-50 align-top ${excluido ? 'opacity-50' : ''}`}>
                  <td className={`py-1.5 pr-2 whitespace-nowrap ${c.data_desejada < hoje ? 'text-gray-400' : ''}`}
                    title={c.data_desejada < hoje ? 'Data prevista já passou' : ''}>{dataBR(c.data_desejada)}</td>
                  <td className="pr-2 text-xs">{c.sigla || c.uf}<div className="text-gray-400">{c.unidade}</div></td>
                  <td className="pr-2 text-xs text-gray-600 max-w-[30rem]" title={c.descricao}>
                    {c.descricao.length > 150 ? c.descricao.slice(0, 149) + '…' : c.descricao}
                    {c.acao_judicial ? (
                      <span className="ml-1 inline-block border rounded-full px-1.5 py-0.5 text-[10px] bg-purple-50 text-purple-700 border-purple-200">
                        ação judicial
                      </span>
                    ) : null}
                  </td>
                  <td className="pr-2 text-xs">
                    <span className={`inline-block border rounded-full px-2 py-0.5 text-[11px] ${g.cls}`} title={c.motivo || c.regra || ''}>{g.label}</span>
                    {c.regra ? <div className="text-[10px] text-gray-400">{c.regra}</div> : null}
                  </td>
                  <td className="pr-2 text-xs">
                    {[c.moleculas, c.moleculas_extras].filter(Boolean).join(', ') || c.pdm_nome || '—'}
                    {c.moleculas_extras && !c.moleculas ? <span className="text-[10px] text-gray-400"> (catálogo)</span> : null}
                  </td>
                  <td className="pr-2 text-right tabular-nums text-xs">{qtd(c.quantidade)} <span className="text-gray-400">{c.unidade_fornecimento}</span></td>
                  <td className="pr-2 text-right tabular-nums text-xs">{fmtBRLFonte(c.valor_unitario)}</td>
                  <td className="pr-2 text-right tabular-nums">{fmtBRLFonte(c.valor_total)}</td>
                  {admin && (
                    <td className="pr-2 text-right">
                      <button onClick={() => aoCorrigir(c)} className="text-[11px] text-brand-700 underline whitespace-nowrap">corrigir</button>
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between text-xs text-gray-600">
        <span>{total.toLocaleString('pt-BR')} itens{total > linhas.length ? ` (mostrando os ${linhas.length} primeiros; filtre para ver os demais)` : ''}</span>
        <div className="flex gap-2 items-center">
          <button disabled={pagina <= 1} onClick={() => setPagina(p => p - 1)} className="px-2 py-1 border rounded disabled:opacity-40">Anterior</button>
          <span>Página {pagina} de {paginas}</span>
          <button disabled={pagina >= paginas} onClick={() => setPagina(p => p + 1)} className="px-2 py-1 border rounded disabled:opacity-40">Próxima</button>
        </div>
      </div>
    </div>
  )
}

function CorrecaoModal({ item, aoFechar, aoSalvar, aoDesfazer, salvando }) {
  const [grupo, setGrupo] = useState(item.grupo === 'nao_medicamento' ? 'nao_medicamento' : 'medicamento')
  const [molecula, setMolecula] = useState('')
  const [motivo, setMotivo] = useState('')
  const manual = String(item.regra || '').startsWith('manual:')
  return (
    <div className="fixed inset-0 bg-black/30 flex items-center justify-center z-50 p-4" onClick={aoFechar}>
      <div className="bg-white rounded-xl shadow-xl max-w-lg w-full p-5" onClick={e => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3">
          <h3 className="text-sm font-semibold text-gray-800">Corrigir item planejado</h3>
          <button onClick={aoFechar} aria-label="Fechar"><X size={16} /></button>
        </div>
        <p className="text-xs text-gray-500 mt-1">{truncar(item.descricao, 240)}</p>
        <div className="mt-3 flex flex-col gap-2 text-sm">
          <label className="flex items-center gap-2">
            <input type="radio" checked={grupo === 'medicamento'} onChange={() => setGrupo('medicamento')} /> É medicamento
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" checked={grupo === 'nao_medicamento'} onChange={() => setGrupo('nao_medicamento')} /> Não é medicamento
          </label>
          {grupo === 'medicamento' && (
            <Campo label="Molécula (opcional)">
              <input className={inputCls} value={molecula} onChange={e => setMolecula(e.target.value)} placeholder="ex.: NIVOLUMABE" />
            </Campo>
          )}
          <Campo label="Motivo (opcional)">
            <input className={inputCls} value={motivo} onChange={e => setMotivo(e.target.value)} />
          </Campo>
          <p className="text-xs text-gray-500">A correção vale em toda reconstrução; a cobertura e o risco deste plano são recalculados em segundo plano.</p>
        </div>
        <div className="mt-4 flex justify-between items-center gap-2">
          <div>
            {manual && (
              <button onClick={aoDesfazer} disabled={salvando}
                className="text-xs text-red-700 underline disabled:opacity-50">Remover correção</button>
            )}
          </div>
          <div className="flex gap-2">
            <button onClick={aoFechar} className="px-3 py-1.5 border border-gray-200 rounded-lg text-sm">Cancelar</button>
            <button disabled={salvando} onClick={() => aoSalvar({ grupo, molecula, motivo })}
              className="px-3 py-1.5 bg-brand-600 text-white rounded-lg text-sm hover:bg-brand-700 disabled:opacity-50">
              {salvando ? 'Salvando…' : 'Salvar e recalcular'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

function CoberturaContratos({ filtros, opcoes, recarregar, admin }) {
  const [vista, setVista] = useState('itens')       // itens | risco
  const [status, setStatus] = useState('')
  const [modalidade, setModalidade] = useState('')
  const [motivo, setMotivo] = useState('')
  const [soContrato, setSoContrato] = useState(false)
  const [statusRisco, setStatusRisco] = useState('sem_plano_completo')
  const [pagina, setPagina] = useState(1)
  const [dados, setDados] = useState(null)
  const [erro, setErro] = useState('')
  const [carregando, setCarregando] = useState(false)
  const [recalculando, setRecalculando] = useState(false)
  const [versao, setVersao] = useState(0)

  const base = useMemo(() => ({
    uf: filtros.uf.length ? filtros.uf.join(',') : undefined,
    ano: filtros.ano || undefined,
    data_ini: filtros.data_ini || undefined,
    data_fim: filtros.data_fim || undefined,
    molecula: filtros.molecula.length ? filtros.molecula.join(',') : undefined,
    laboratorio: filtros.laboratorio || undefined,
    busca: filtros.busca || undefined,
  }), [filtros])

  const params = useMemo(() => (vista === 'risco'
    ? { ...base, modalidade: modalidade || undefined,
        status_risco: statusRisco || undefined, pagina, por_pagina: 50 }
    : { ...base, status: status || undefined, modalidade: modalidade || undefined,
        motivo: motivo || undefined, so_com_contrato: soContrato ? 1 : undefined,
        pagina, por_pagina: 50 }),
  [base, vista, status, modalidade, motivo, soContrato, statusRisco, pagina])

  useEffect(() => { setPagina(1) }, [vista, status, modalidade, motivo, soContrato, statusRisco, base])
  useEffect(() => {
    let vivo = true
    setCarregando(true)
    setErro('')
    const fn = vista === 'risco' ? getMercadoPlanoRisco : getMercadoPlanoCobertura
    fn(params)
      .then(d => { if (vivo) setDados(d) })
      .catch(e => { if (vivo) setErro(e?.response?.data?.detail || 'Não foi possível carregar o cruzamento com os contratos.') })
      .finally(() => { if (vivo) setCarregando(false) })
    return () => { vivo = false }
  }, [params, vista, recarregar, versao])

  const recalc = async () => {
    setRecalculando(true)
    setErro('')
    try {
      await reconstruirCobertura()
      setVersao(v => v + 1)
    } catch (e) {
      setErro(e?.response?.data?.detail || 'Não foi possível recalcular o cruzamento.')
    } finally { setRecalculando(false) }
  }

  const resumo = dados?.resumo || {}
  const meta = dados?.meta || {}
  const linhas = dados?.linhas || []
  const total = dados?.total || 0
  const paginas = Math.max(1, Math.ceil(total / 50))
  const n = k => (resumo[k]?.itens || 0)
  // Fallback para um backend antigo: o card ainda soma as variantes do resumo.
  const cardContrato = dados?.com_contrato_nosso || {
    itens: CARD_VARIANTES.reduce((s, [k]) => s + n(k), 0),
    valor: CARD_VARIANTES.reduce((s, [k]) => s + (resumo[k]?.valor || 0), 0),
    variantes: Object.fromEntries(CARD_VARIANTES.map(([k]) => [k, {
      itens: n(k), valor: resumo[k]?.valor || 0,
    }])),
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="flex gap-1 border-b">
          {[['itens', 'Itens do plano'], ['risco', 'Contrato sem plano (risco)']].map(([k, l]) => (
            <button key={k} onClick={() => setVista(k)}
              className={`px-3 py-2 text-sm border-b-2 -mb-px ${vista === k ? 'border-brand-600 text-brand-700 font-medium' : 'border-transparent text-gray-500 hover:text-gray-700'}`}>{l}</button>
          ))}
        </div>
        {admin && (
          <button onClick={recalc} disabled={recalculando}
            className="flex items-center gap-1 px-2 py-1.5 border border-brand-300 text-brand-700 rounded-lg text-xs hover:bg-brand-50 disabled:opacity-50">
            <RefreshCw size={13} className={recalculando ? 'animate-spin' : ''} /> Recalcular cruzamento
          </button>
        )}
      </div>

      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-3 flex flex-wrap gap-2 items-end">
        {vista === 'itens' && (
          <>
            <Campo label="Status">
              <select className={inputCls} value={status} onChange={e => setStatus(e.target.value)}>
                <option value="">Todos</option>
                {Object.entries(COB_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </select>
            </Campo>
            <Campo label="Motivo">
              <select className={inputCls} value={motivo} onChange={e => setMotivo(e.target.value)}>
                <option value="">Todos</option>
                {MOTIVOS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </Campo>
            <label className="flex items-center gap-2 text-sm text-gray-700 pb-1.5"
              title="Mesmo conjunto do card: coberto, coberto ~ outra apresentação, estado (mesma raiz), apresentação não conferida e saldo não conferido, com contrato vigente na data e saldo disponível > 0.">
              <input type="checkbox" checked={soContrato} onChange={e => setSoContrato(e.target.checked)} />
              Só com contrato nosso
            </label>
          </>
        )}
        {vista === 'risco' && (
          <Campo label="Status do risco">
            <select className={inputCls} value={statusRisco} onChange={e => setStatusRisco(e.target.value)}>
              <option value="">Todos</option>
              {Object.entries(RISCO_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Campo>
        )}
        <Campo label="Modalidade">
          <select className={inputCls} value={modalidade} onChange={e => setModalidade(e.target.value)}>
            <option value="">Todas</option>
            {MODALIDADES.map(m => <option key={m} value={m}>{m}</option>)}
          </select>
        </Campo>
      </div>

      {erro && <div className="bg-red-50 border border-red-200 text-red-700 rounded-lg px-4 py-2 text-sm">{erro}</div>}
      {meta.desatualizado && (
        <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-4 py-2 text-sm flex gap-2">
          <AlertTriangle size={16} className="flex-shrink-0 mt-0.5" />
          <span>Cruzamento desatualizado: contratos ou plano mudaram depois do último cálculo. {admin ? 'Use "Recalcular cruzamento".' : 'Peça ao administrador para recalcular.'}</span>
        </div>
      )}
      {!meta.build_em && !carregando && (
        <div className="bg-white rounded-xl border border-dashed border-gray-300 p-6 text-center text-sm text-gray-600">
          O cruzamento ainda não foi construído. {admin ? 'Use "Recalcular cruzamento".' : 'Peça ao administrador para construir.'}
        </div>
      )}
      {meta.build_em && <p className="text-xs text-gray-400">Cruzamento calculado em {dataBR((meta.build_em || '').slice(0, 10))}{meta.duracao_s ? ` em ${meta.duracao_s}s` : ''}.</p>}

      {vista === 'itens' && (
        <>
          <div className="flex flex-wrap gap-3">
            <Card label="Com contrato nosso" valor={cardContrato.itens.toLocaleString('pt-BR')}
              sub={`${fmtBRL(cardContrato.valor)} estimados · vigente na data + saldo > 0`} destaque />
            <Card label="Coberto" valor={n('coberto').toLocaleString('pt-BR')}
              sub={`${fmtBRL(resumo.coberto?.valor || 0)} estimados`} />
            <Card label="Coberto ~ outra apresentação" valor={n('coberto_apresentacao_diferente').toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.coberto_apresentacao_diferente?.valor || 0)} estimados`} />
            <Card label="Apresentação não conferida" valor={n('apresentacao_nao_conferida').toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.apresentacao_nao_conferida?.valor || 0)} estimados`} />
            <Card label="Estado (não confirmado)" valor={n('coberto_estado').toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.coberto_estado?.valor || 0)} estimados`} />
            <Card label="Saldo insuficiente" valor={n('saldo_insuficiente').toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.saldo_insuficiente?.valor || 0)} estimados`} />
            <Card label="Vence antes" valor={n('vence_antes').toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.vence_antes?.valor || 0)} estimados`} />
            <Card label="Sem contrato" valor={n('sem_contrato').toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.sem_contrato?.valor || 0)} estimados`} />
          </div>
          <div className="bg-white rounded-xl border border-gray-100 px-4 py-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-600">
            <span className="font-medium text-gray-700">Quebra de "Com contrato nosso":</span>
            {CARD_VARIANTES.map(([k, label]) => {
              const v = cardContrato.variantes?.[k] || { itens: 0, valor: 0 }
              return (
                <span key={k} className="inline-flex items-center gap-1">
                  <span className={`inline-block border rounded-full px-1.5 py-0.5 text-[10px] ${COB_STATUS[k].cls}`}>{label}</span>
                  <b className="tabular-nums">{v.itens.toLocaleString('pt-BR')}</b>
                  <span className="text-gray-400">{fmtBRL(v.valor)}</span>
                </span>
              )
            })}
            <span className="text-gray-400">Saldo insuficiente, vence antes e encerrado ficam fora (cards próprios).</span>
          </div>
        </>
      )}
      {vista === 'risco' && (
        <div className="flex flex-wrap gap-3">
          <Card label="Risco (plano completo)" valor={(resumo.sem_plano_completo?.contratos || 0).toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.sem_plano_completo?.valor || 0)} em saldo`} destaque />
          <Card label="Plano agregado (não é risco)" valor={(resumo.plano_agregado?.contratos || 0).toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.plano_agregado?.valor || 0)} em saldo`} />
          <Card label="Plano não coletado" valor={(resumo.plano_nao_coletado?.contratos || 0).toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.plano_nao_coletado?.valor || 0)} em saldo`} />
          <Card label="Plano incompleto" valor={(resumo.plano_incompleto?.contratos || 0).toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.plano_incompleto?.valor || 0)} em saldo`} />
          <Card label="Plano parcial na fonte (não é risco)" valor={(resumo.plano_parcial_fonte?.contratos || 0).toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.plano_parcial_fonte?.valor || 0)} em saldo`} />
          <Card label="Fora do planejamento (judicial/dispensa)" valor={(resumo.fora_planejamento_judicial_dispensa?.contratos || 0).toLocaleString('pt-BR')} sub={`${fmtBRL(resumo.fora_planejamento_judicial_dispensa?.valor || 0)} em saldo`} />
        </div>
      )}

      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-2">
        {vista === 'itens' ? (
          <>
            <p className="text-xs text-gray-500 flex gap-1"><ShieldCheck size={14} className="flex-shrink-0" />
              Cobertura por CNPJ exato ou vínculo aprovado; UASG entra como estado, sem confirmar a unidade. “Saldo não conferido” = a descrição do contrato não permite afirmar a mesma unidade de medida do plano.</p>
            <div className="overflow-auto max-h-[34rem]">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-white">
                  <tr className="text-left text-xs text-gray-500 border-b">
                    <th className="py-2 pr-2">Compra prevista</th><th className="pr-2">Órgão</th>
                    <th className="pr-2">Item planejado</th><th className="pr-2">Molécula</th>
                    <th className="pr-2 text-right">Qtd</th><th className="pr-2 text-right">Estimado</th>
                    <th className="pr-2">Status</th><th className="pr-2">Contrato</th>
                    <th className="pr-2">Vigência</th><th className="pr-2 text-right">Saldo</th>
                    <th className="pr-2 text-right">Preço contr.</th><th>Laboratório</th>
                  </tr>
                </thead>
                <tbody>
                  {linhas.map(r => {
                    const st = COB_STATUS[r.status] || COB_STATUS.sem_contrato
                    return (
                      <tr key={`${r.cnpj}-${r.sequencial}-${r.numero_item}`} className="border-b border-gray-50 align-top">
                        <td className={`py-1.5 pr-2 whitespace-nowrap ${r.data_passada ? 'text-gray-400' : ''}`}
                          title={r.data_passada ? 'Data desejada já passou' : r.data_nao_confiavel ? 'Órgão não informou a data' : ''}>
                          {r.data_desejada ? dataBR(r.data_desejada) : 'sem data'}
                        </td>
                        <td className="pr-2 text-xs">{r.uf} {r.orgao}<div className="text-gray-400">{r.unidade}</div></td>
                        <td className="pr-2 text-xs text-gray-600 max-w-[28rem]" title={r.descricao}>{truncar(r.descricao)}</td>
                        <td className="pr-2 text-xs">{(r.moleculas || '').replaceAll('|', ', ') || '—'}
                          {r.vencedor_ref ? (
                            <div className={`text-[11px] ${r.vencedor_ref.nosso ? 'text-green-700' : 'text-gray-500'}`}
                              title={`Última licitação do estado (${r.vencedor_ref.vezes} itens, ${r.vencedor_ref.fornecedores} vencedores): ${r.vencedor_ref.orgao || ''} — ${r.vencedor_ref.descricao || ''}`}>
                              últ. licitação: {r.vencedor_ref.nosso ? 'Oncoprod' : r.vencedor_ref.fornecedor}{r.vencedor_ref.marca ? ` (${r.vencedor_ref.marca})` : ''} · {fmtBRL(r.vencedor_ref.preco)}{r.vencedor_ref.unidade ? `/${r.vencedor_ref.unidade}` : ''} · {dataBR(r.vencedor_ref.data)}
                            </div>
                          ) : null}
                        </td>
                        <td className="pr-2 text-right tabular-nums text-xs">{qtd(r.quantidade)} <span className="text-gray-400">{r.unidade_fornecimento}</span></td>
                        <td className="pr-2 text-right tabular-nums">{fmtBRL(r.valor_total)}</td>
                        <td className="pr-2 text-xs">
                          <span className={`inline-block border rounded-full px-2 py-0.5 text-[11px] ${st.cls}`}>{st.label}</span>
                          <div className="text-[11px] text-gray-500">{COB_MOTIVO[r.motivo] || r.motivo}</div>
                          {r.cobertura_parcial ? <div className="text-[11px] text-amber-700">cobre parte da combinação</div> : null}
                          {r.contrato && !r.saldo_conferido ? <div className="text-[11px] text-amber-700">saldo não conferido (unidade)</div> : null}
                          {(r.n_itens_item || r.n_itens_contrato) > 1 ? (
                            <div className="text-[11px] text-amber-700">
                              saldo compartilhado com {r.n_itens_item || r.n_itens_contrato} itens
                              {r.saldo_disponivel != null ? ` (${qtd(r.saldo_disponivel)} disponível para este item)` : ''}
                            </div>
                          ) : null}
                          {r.apresentacao === 'nao_conferida' ? <div className="text-[11px] text-violet-700">forma de um dos lados não declarada</div> : null}
                          {r.apresentacao === 'divergente' ? (
                            <div className="text-[11px] text-teal-700">
                              plano: {r.dose_pca ? `${r.dose_pca} mg ` : ''}{r.forma_pca || '—'} × contrato: {r.dose_contrato ? `${r.dose_contrato} mg ` : ''}{r.forma_contrato || '—'}
                              {(r.detalhe || []).some(d => d.motivo_apresentacao === 'protamina') ? ' · protamina' : ''}
                            </div>
                          ) : null}
                          {r.apresentacao === 'nao_identificada' ? <div className="text-[11px] text-gray-500">apresentação não confirmada</div> : null}
                        </td>
                        <td className="pr-2 text-xs">{r.contrato || '—'}<div className="text-gray-500">{r.modalidade}</div><div className="text-gray-400">{r.nivel}</div></td>
                        <td className="pr-2 text-xs whitespace-nowrap">{r.vigencia ? dataBR(r.vigencia) : '—'}</td>
                        <td className="pr-2 text-right tabular-nums text-xs">{r.contrato ? qtd(r.saldo) : '—'}</td>
                        <td className="pr-2 text-right tabular-nums text-xs">
                          {r.contrato ? fmtBRL(r.valor_unt) : '—'}
                          {r.preco_delta_pct != null && <div className={r.preco_delta_pct > 0 ? 'text-red-600' : 'text-green-700'}>{(r.preco_delta_pct * 100).toFixed(1)}% vs plano</div>}
                        </td>
                        <td className="text-xs text-gray-500">{r.laboratorio || '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <>
            <p className="text-xs text-gray-500 flex gap-1"><FileWarning size={14} className="flex-shrink-0" />
              Contratos nossos vigentes e com saldo para moléculas que NÃO aparecem no plano do mesmo órgão. O card <b>Risco</b> só conta pregão/ata/adesão em plano completo e não parcial. Plano parcial na fonte, agregado/incompleto e compras reativas (judicial/dispensa/aditivo) ficam nos cards próprios.</p>
            <div className="overflow-auto max-h-[34rem]">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-white">
                  <tr className="text-left text-xs text-gray-500 border-b">
                    <th className="py-2 pr-2">Órgão do plano</th><th className="pr-2">Status</th>
                    <th className="pr-2">Contrato</th><th className="pr-2">Molécula</th>
                    <th className="pr-2">Modalidade</th><th className="pr-2">Vigência</th>
                    <th className="pr-2 text-right">Saldo</th><th className="pr-2 text-right">Saldo R$</th>
                    <th className="pr-2 text-right">Preço</th><th className="pr-2">Leitura do plano</th>
                    <th className="pr-2 text-right">% genérico</th><th>Laboratório</th>
                  </tr>
                </thead>
                <tbody>
                  {linhas.map((r, i) => (
                    <tr key={`${r.cnpj}-${r.contrato}-${r.item_contrato}-${i}`} className="border-b border-gray-50 align-top">
                      <td className="py-1.5 pr-2 text-xs">{r.uf} {r.orgao}</td>
                      <td className="pr-2 text-xs">
                        <span className="inline-block border rounded-full px-2 py-0.5 text-[11px] bg-gray-50 text-gray-700 border-gray-200">
                          {RISCO_LABEL[r.status_risco] || r.status_risco}
                        </span>
                        <div className="text-[11px] text-gray-500">{r.motivo_status}</div>
                      </td>
                      <td className="pr-2 text-xs">{r.contrato} <span className="text-gray-400">{r.item_contrato}</span><div className="text-gray-500">{r.cnpj_contrato}</div></td>
                      <td className="pr-2 text-xs">{(r.molecula || '').replaceAll('|', ', ')}</td>
                      <td className="pr-2 text-xs">{r.modalidade}</td>
                      <td className="pr-2 text-xs whitespace-nowrap">{dataBR(r.vigencia)}</td>
                      <td className="pr-2 text-right tabular-nums text-xs">{qtd(r.saldo)}</td>
                      <td className="pr-2 text-right tabular-nums">{fmtBRL(r.saldo_valor)}</td>
                      <td className="pr-2 text-right tabular-nums text-xs">{fmtBRL(r.valor_unt)}</td>
                      <td className="pr-2 text-xs whitespace-nowrap">{r.plano_lido_em ? dataBR(r.plano_lido_em.slice(0, 10)) : '—'}</td>
                      <td className="pr-2 text-right tabular-nums text-xs">{r.plano_agregado_pct ? `${(r.plano_agregado_pct * 100).toFixed(1)}%` : '—'}
                        {r.plano_agregado_valor > 0 && <div className="text-gray-400">{fmtBRLM(r.plano_agregado_valor)}</div>}
                      </td>
                      <td className="text-xs text-gray-500">{r.laboratorio || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
        {carregando && <div className="py-4 text-center text-sm text-gray-500"><Loader2 size={16} className="inline animate-spin" /> Carregando…</div>}
        <div className="flex items-center justify-between text-xs text-gray-600">
          <span>{total.toLocaleString('pt-BR')} {vista === 'itens' ? 'itens' : 'contratos'}</span>
          <div className="flex gap-2 items-center">
            <button disabled={pagina <= 1} onClick={() => setPagina(p => p - 1)} className="px-2 py-1 border rounded disabled:opacity-40">Anterior</button>
            <span>Página {pagina} de {paginas}</span>
            <button disabled={pagina >= paginas} onClick={() => setPagina(p => p + 1)} className="px-2 py-1 border rounded disabled:opacity-40">Próxima</button>
          </div>
        </div>
      </div>
    </div>
  )
}

export default function PlanoCompras({ opcoes, recarregar, admin }) {
  // v2: o padrão mudou (so_carteira=false, mostrar_excluidos e ação judicial).
  const [filtrosSalvos, setFiltros] = usePersistedState('mercado_plano_filtros_v2', FILTROS_VAZIOS)
  const filtros = useMemo(() => ({ ...FILTROS_VAZIOS, ...filtrosSalvos }), [filtrosSalvos])
  const [rascunho, setRascunho] = useState(filtros)
  const [dados, setDados] = useState(null)
  const [erro, setErro] = useState('')
  const [carregando, setCarregando] = useState(false)
  const [aba, setAba] = usePersistedState('mercado_plano_aba', 'moleculas')
  const [versao, setVersao] = useState(0)
  const [correcaoItem, setCorrecaoItem] = useState(null)
  const [salvandoCorrecao, setSalvandoCorrecao] = useState(false)
  const [recalculandoPlano, setRecalculandoPlano] = useState(false)
  const [chaveRecalculo, setChaveRecalculo] = useState('')
  const params = useMemo(() => paraParams(filtros), [filtros])
  const hoje = hojeISO()

  useEffect(() => {
    let vivo = true
    setCarregando(true)
    setErro('')
    getMercadoPlano(params)
      .then(d => { if (vivo) setDados(d) })
      .catch(e => { if (vivo) setErro(e?.response?.data?.detail || 'Não foi possível carregar o plano de compras.') })
      .finally(() => { if (vivo) setCarregando(false) })
    return () => { vivo = false }
  }, [params, recarregar, versao])

  // Recalcula em segundo plano depois da correção manual: consulta /status
  // até o plano sair de "rodando" e então recarrega a tela.
  useEffect(() => {
    if (!recalculandoPlano || !chaveRecalculo) return undefined
    let vivo = true
    const timer = setInterval(async () => {
      try {
        const s = await getMercadoStatus()
        const st = (s?.plano_recalculo || {})[chaveRecalculo]
        if (!vivo) return
        if (!st || !st.rodando) {
          setRecalculandoPlano(false)
          setVersao(v => v + 1)
          if (st?.erro) setErro(`Recálculo do plano: ${st.erro}`)
        }
      } catch { /* mantém o polling */ }
    }, 2000)
    return () => { vivo = false; clearInterval(timer) }
  }, [recalculandoPlano, chaveRecalculo])

  const aplicar = () => setFiltros({ ...rascunho })
  const limpar = () => { setRascunho(FILTROS_VAZIOS); setFiltros(FILTROS_VAZIOS) }
  const porMolecula = mol => { const n = { ...filtros, molecula: [mol] }; setRascunho(n); setFiltros(n); setAba('itens') }

  const salvarCorrecao = async ({ grupo, molecula, motivo }) => {
    if (!correcaoItem) return
    setSalvandoCorrecao(true)
    setErro('')
    try {
      await corrigirItemPlano({
        cnpj: correcaoItem.cnpj, ano: correcaoItem.ano,
        sequencial: correcaoItem.sequencial, numero_item: correcaoItem.numero_item,
        grupo, molecula, motivo,
      })
      setChaveRecalculo(`${correcaoItem.cnpj}|${correcaoItem.ano}`)
      setRecalculandoPlano(true)
      setCorrecaoItem(null)
    } catch (e) {
      setErro(e?.response?.data?.detail || 'Não foi possível gravar a correção.')
    } finally { setSalvandoCorrecao(false) }
  }

  const desfazerCorrecao = async () => {
    if (!correcaoItem) return
    setSalvandoCorrecao(true)
    try {
      await apagarCorrecaoItemPlano({
        cnpj: correcaoItem.cnpj, ano: correcaoItem.ano,
        sequencial: correcaoItem.sequencial, numero_item: correcaoItem.numero_item,
      })
      setChaveRecalculo(`${correcaoItem.cnpj}|${correcaoItem.ano}`)
      setRecalculandoPlano(true)
      setCorrecaoItem(null)
    } catch (e) {
      setErro(e?.response?.data?.detail || 'Não foi possível desfazer a correção.')
    } finally { setSalvandoCorrecao(false) }
  }

  const r = dados?.resumo || {}
  const serie = (dados?.serie || []).map(s => ({ ...s, rotulo: mesBR(s.mes) }))
  const ufs = dados?.ufs?.length ? dados.ufs : Object.keys(UF_NOME)

  return (
    <div className="flex flex-col gap-4">
      <Filtros rascunho={rascunho} setRascunho={setRascunho} ufs={ufs} opcoes={opcoes}
        aplicar={aplicar} limpar={limpar} excluidos={dados?.resumo?.itens_excluidos} />

      {recalculandoPlano && (
        <div className="bg-brand-50 border border-brand-200 text-brand-800 rounded-lg px-4 py-2 text-sm flex items-center gap-2">
          <Loader2 size={15} className="animate-spin" /> Recalculando a cobertura e o risco deste plano…
        </div>
      )}
      {erro && <div className="bg-red-50 border border-red-200 text-red-700 rounded-lg px-4 py-2 text-sm">{erro}</div>}
      {(dados?.avisos || []).length > 0 && (
        <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-4 py-2 text-sm flex gap-2">
          <AlertTriangle size={16} className="flex-shrink-0 mt-0.5" />
          <ul className="list-none">{dados.avisos.map(a => <li key={a}>{a}</li>)}</ul>
        </div>
      )}

      {dados && !carregando && !(dados.planos || []).length && (
        <>
          <div className="bg-white rounded-xl border border-dashed border-gray-300 p-6 text-center text-sm text-gray-600">
            {(dados.orgaos_sem_plano || []).some(o => o.situacao !== 'nunca_lido')
              ? <>Nenhum dos órgãos consultados publicou plano de compras para {filtros.ano}. A lista está abaixo.</>
              : <>Nenhum plano de compras buscado para {filtros.ano}. Use "Buscar" na linha Plano de compras, em Atualização dos dados, abaixo.</>}
          </div>
          {(dados.orgaos_sem_plano || []).length > 0 && (
            <div id="planos-coletados" className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 scroll-mt-4">
              <h2 className="text-sm font-semibold text-gray-700 mb-3">Órgãos consultados</h2>
              <TabelaPlanos planos={[]} semPlano={dados.orgaos_sem_plano} />
            </div>
          )}
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-3">
            <div className="flex gap-1 border-b">
              <button onClick={() => setAba('cobertura')}
                className={`px-3 py-2 text-sm border-b-2 -mb-px ${aba === 'cobertura' ? 'border-brand-600 text-brand-700 font-medium' : 'border-transparent text-gray-500 hover:text-gray-700'}`}>Cobertura por contrato</button>
            </div>
            {aba === 'cobertura' && <CoberturaContratos filtros={filtros} opcoes={opcoes} recarregar={recarregar} admin={admin} />}
          </div>
        </>
      )}

      {(dados?.planos || []).length > 0 && (
        <>
          <div className="flex flex-wrap gap-3">
            <Card label="Planejado (filtros)" valor={fmtBRLMFonte(r.valor || 0)} sub={`${(r.itens || 0).toLocaleString('pt-BR')} itens · ${r.orgaos || 0} órgãos`} destaque />
            <Card label="Próximos 90 dias" valor={fmtBRLMFonte(r.proximos_90 || 0)} sub={`${(r.itens_proximos_90 || 0).toLocaleString('pt-BR')} itens com compra prevista`} destaque />
            <Card label="Moléculas" valor={(r.moleculas || 0).toLocaleString('pt-BR')} sub="da carteira, nos itens filtrados" />
            <Card label="Data já passou" valor={fmtBRLMFonte(r.vencido || 0)} sub="previsto antes de hoje (pode já ter licitado)" />
          </div>
          <p className="text-xs text-gray-500">
            {fmtBRLFonte(r.valor_excluido || 0)} em {(r.itens_excluidos || 0).toLocaleString('pt-BR')} itens excluídos como não medicamento
            {r.itens_sem_molecula ? ` · ${r.itens_sem_molecula.toLocaleString('pt-BR')} medicamentos sem molécula (${fmtBRLFonte(r.valor_sem_molecula || 0)})` : ''}
            {r.itens_outros ? ` · ${r.itens_outros.toLocaleString('pt-BR')} outros (nutrição/suplemento) (${fmtBRLFonte(r.valor_outros || 0)})` : ''}
            {r.itens_a_revisar ? ` · ${r.itens_a_revisar.toLocaleString('pt-BR')} itens a revisar` : ''}
            {r.itens_excluidos ? ' — use "Mostrar excluídos" para ver as linhas.' : ''}
          </p>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
              <h2 className="text-sm font-semibold text-gray-700 mb-1 flex items-center gap-1"><CalendarClock size={15} /> Quando pretendem comprar</h2>
              <p className="text-xs text-gray-500 mb-3">Valor planejado por mês da data desejada informada pelo órgão.</p>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={serie} margin={{ top: 4, right: 8, left: 8, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="rotulo" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} tickFormatter={v => fmtBRLM(v)} width={70} />
                    <Tooltip formatter={v => fmtBRL(v)} />
                    <Bar dataKey="valor" name="Planejado" fill="#2563eb" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
            <div id="planos-coletados" className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 scroll-mt-4">
              <h2 className="text-sm font-semibold text-gray-700 mb-1">Planos coletados</h2>
              <p className="text-xs text-gray-500 mb-3">
                Todos os órgãos consultados no PNCP, por estado — inclusive os que não publicaram plano no ano (em cinza).
                Alguns órgãos publicam medicamento numa linha só: dá o orçamento, não a molécula.</p>
              <TabelaPlanos planos={dados.planos} semPlano={dados.orgaos_sem_plano || []} />
            </div>
          </div>

          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-3">
            <div className="flex gap-1 border-b">
              {[['moleculas', 'Por molécula'], ['itens', 'Itens planejados'], ['cobertura', 'Cobertura por contrato']].map(([k, l]) => (
                <button key={k} onClick={() => setAba(k)}
                  className={`px-3 py-2 text-sm border-b-2 -mb-px ${aba === k ? 'border-brand-600 text-brand-700 font-medium' : 'border-transparent text-gray-500 hover:text-gray-700'}`}>{l}</button>
              ))}
            </div>
            {aba === 'moleculas' && (
              <>
                <p className="text-xs text-gray-500 flex gap-1"><Info size={14} className="flex-shrink-0" />
                  Valor estimado pelo órgão no plano. "Já comprado" só aparece onde também coletamos as compras do estado.</p>
                <TabelaMoleculas linhas={dados.moleculas || []} aoClicar={porMolecula} />
              </>
            )}
            {aba === 'itens' && (
              <TabelaItens linhas={dados.itens || []} total={dados.total_itens || 0} hoje={hoje}
                admin={admin} aoCorrigir={setCorrecaoItem} />
            )}
            {aba === 'cobertura' && (
              <CoberturaContratos filtros={filtros} opcoes={opcoes} recarregar={recarregar} admin={admin} />
            )}
          </div>
        </>
      )}

      {carregando && !dados && <div className="py-10 text-center text-gray-500"><Loader2 className="inline animate-spin" /> Carregando…</div>}
      {correcaoItem && (
        <CorrecaoModal item={correcaoItem} aoFechar={() => setCorrecaoItem(null)}
          aoSalvar={salvarCorrecao} aoDesfazer={desfazerCorrecao} salvando={salvandoCorrecao} />
      )}
      <p className="text-xs text-gray-400">
        Fonte: Plano de Contratações Anual publicado no PNCP por cada órgão. Valores são estimativas do órgão, não compras. Item que saiu do plano numa releitura completa deixa de aparecer.
      </p>
    </div>
  )
}
