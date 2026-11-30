import { useEffect, useMemo, useState, useCallback } from 'react'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid, Legend,
} from 'recharts'
import {
  Store, RefreshCw, Loader2, AlertTriangle, X, Filter, DownloadCloud, Info, Search,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { usePersistedState } from '../hooks/usePersistedState'
import { fmtBRL, fmtBRLM, fmtPct } from '../utils/format'
import {
  getMercadoOpcoes, getMercadoPainel, getMercadoCompras, getMercadoStatus, coletarMercado,
} from '../api/mercado'
import PlanoCompras from '../components/PlanoCompras'
import LicitacoesVencedores from '../components/LicitacoesVencedores'

// Aba Mercado: quem vende medicamentos à Saúde de cada estado, segundo os
// portais de dados abertos. A tela só lê o banco local; a busca é por demanda
// (botões "Atualizar", admin) e a rotina `dados_publicos` só atualiza sozinha o
// que já está em uso e passou de N dias parado.

const FILTROS_VAZIOS = {
  uf: 'PB', data_ini: '', data_fim: '', molecula: [], laboratorio: '', marca: '', fornecedor: '', so_carteira: false,
}
const UF_NOME = {
  PB: 'Paraíba', CE: 'Ceará', MA: 'Maranhão', ES: 'Espírito Santo', SC: 'Santa Catarina', PE: 'Pernambuco',
  MG: 'Minas Gerais', RJ: 'Rio de Janeiro', PI: 'Piauí', GO: 'Goiás', BA: 'Bahia',
}
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']

// Datas vêm como 'AAAA-MM-DD'; formatar por texto evita o erro de fuso de new Date().
const dataBR = s => (s && s.length >= 10 ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '—')
const mesBR = am => (am ? `${MESES[Number(am.slice(5, 7)) - 1]}/${am.slice(2, 4)}` : '')
const pct = v => (v === null || v === undefined ? '—' : fmtPct(v * 100))

function paraParams(f, opcoes) {
  // "TODOS" não é uma UF: a API recebe a lista explícita. O modo "todos" mostra
  // um comparativo por estado, nunca uma soma (as bases são diferentes).
  const ufs = f.uf === 'TODOS'
    ? (opcoes?.ufs?.length ? opcoes.ufs : Object.keys(UF_NOME))
    : [f.uf]
  return {
    uf: ufs.join(','),
    data_ini: f.data_ini || undefined,
    data_fim: f.data_fim || undefined,
    molecula: f.molecula.length ? f.molecula.join(',') : undefined,
    laboratorio: f.laboratorio || undefined,
    marca: f.marca || undefined,
    fornecedor: f.fornecedor || undefined,
    so_carteira: f.so_carteira || undefined,
  }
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

function Campo({ label, children }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-gray-600 min-w-[140px]">
      {label}
      {children}
    </label>
  )
}

const inputCls = 'border border-gray-200 rounded-lg px-2 py-1.5 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-brand-200'

function Filtros({ rascunho, setRascunho, opcoes, aplicar, limpar }) {
  const [molTexto, setMolTexto] = useState('')
  const set = (k, v) => setRascunho(r => ({ ...r, [k]: v }))
  const addMol = () => {
    const m = molTexto.trim().toUpperCase()
    if (m && !rascunho.molecula.includes(m)) set('molecula', [...rascunho.molecula, m])
    setMolTexto('')
  }
  // Quem digita a molécula e clica em "Aplicar" sem teclar Enter não perdia o
  // texto: ele ficava só no campo e o filtro saía vazio. O botão agora aplica
  // a molécula pendente junto com os demais filtros.
  const aplicarComPendente = () => {
    const m = molTexto.trim().toUpperCase()
    const prox = m && !rascunho.molecula.includes(m)
      ? { ...rascunho, molecula: [...rascunho.molecula, m] }
      : rascunho
    if (prox !== rascunho) setRascunho(prox)
    setMolTexto('')
    aplicar(prox)
  }
  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-3">
      <div className="flex flex-wrap gap-3 items-end">
        <Campo label="Estado">
          <select className={inputCls} value={rascunho.uf} onChange={e => set('uf', e.target.value)}>
            <option value="TODOS">Todos os estados</option>
            {(opcoes?.ufs || ['PB', 'CE']).map(u => <option key={u} value={u}>{UF_NOME[u] || u}</option>)}
          </select>
        </Campo>
        <Campo label="De">
          <input type="date" className={inputCls} value={rascunho.data_ini} onChange={e => set('data_ini', e.target.value)} />
        </Campo>
        <Campo label="Até">
          <input type="date" className={inputCls} value={rascunho.data_fim} onChange={e => set('data_fim', e.target.value)} />
        </Campo>
        <Campo label="Produto (molécula)">
          <div className="flex gap-1">
            <input list="mercado-moleculas" className={inputCls} value={molTexto} placeholder="Digite e tecle Enter"
              onChange={e => setMolTexto(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addMol() } }} />
            <datalist id="mercado-moleculas">
              {(opcoes?.moleculas || []).map(m => <option key={m} value={m} />)}
            </datalist>
          </div>
        </Campo>
        <Campo label="Laboratório (da nossa carteira)">
          <select className={inputCls} value={rascunho.laboratorio} onChange={e => set('laboratorio', e.target.value)}>
            <option value="">Todos</option>
            {(opcoes?.laboratorios || []).map(l => <option key={l} value={l}>{l}</option>)}
          </select>
        </Campo>
        <Campo label="Marca / fabricante">
          <input list="mercado-marcas" className={inputCls} value={rascunho.marca} onChange={e => set('marca', e.target.value)} />
          <datalist id="mercado-marcas">
            {(opcoes?.marcas || []).map(m => <option key={m} value={m} />)}
          </datalist>
        </Campo>
        <Campo label="Empresa (fornecedor)">
          <input list="mercado-fornecedores" className={inputCls} value={rascunho.fornecedor} placeholder="Nome ou raiz do CNPJ"
            onChange={e => set('fornecedor', e.target.value)} />
          <datalist id="mercado-fornecedores">
            {(opcoes?.fornecedores || []).map(f => <option key={f.raiz} value={f.raiz}>{f.nome}</option>)}
          </datalist>
        </Campo>
        <label className="flex items-center gap-2 text-sm text-gray-700 pb-1.5">
          <input id="mercado-so-carteira" type="checkbox" checked={rascunho.so_carteira} onChange={e => set('so_carteira', e.target.checked)} />
          Só moléculas da carteira
        </label>
        <div className="flex gap-2 pb-0.5">
          <button onClick={aplicarComPendente} className="flex items-center gap-1 px-3 py-1.5 bg-brand-600 text-white rounded-lg text-sm hover:bg-brand-700">
            <Filter size={14} /> Aplicar
          </button>
          <button onClick={() => { setMolTexto(''); limpar() }} className="px-3 py-1.5 border border-gray-200 rounded-lg text-sm text-gray-600 hover:bg-gray-50">Limpar</button>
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

function Ranking({ fornecedores, aoClicar }) {
  const top = fornecedores.slice(0, 12)
  const max = Math.max(1, ...top.map(f => f.valor))
  return (
    <div className="flex flex-col gap-1.5">
      {top.map(f => (
        <button key={f.raiz} onClick={() => aoClicar(f.raiz)} title="Filtrar por esta empresa"
          className="grid grid-cols-[minmax(0,14rem)_1fr_5.5rem] items-center gap-2 text-left group">
          <span className={`truncate text-xs ${f.nos ? 'font-bold text-brand-700' : 'text-gray-700'} group-hover:underline`}>
            {f.posicao}. {f.nos ? 'Oncoprod (nós)' : f.nome}
          </span>
          <span className="h-3 rounded bg-gray-100 overflow-hidden">
            <span className={`block h-3 rounded ${f.nos ? 'bg-brand-600' : 'bg-gray-400'}`} style={{ width: `${Math.max(1, 100 * f.valor / max)}%` }} />
          </span>
          <span className="text-xs text-gray-600 text-right tabular-nums">{fmtBRLM(f.valor)}</span>
        </button>
      ))}
    </div>
  )
}

function TabelaFornecedores({ linhas, aoClicar }) {
  return (
    <div className="overflow-auto max-h-[32rem]">
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-white">
          <tr className="text-left text-xs text-gray-500 border-b">
            <th className="py-2 pr-2">#</th><th className="pr-2">Empresa</th><th className="pr-2">CNPJ (raiz)</th>
            <th className="pr-2 text-right">Vendido</th><th className="pr-2 text-right">Pago</th><th className="pr-2 text-right">% pago</th>
            <th className="pr-2 text-right">Compras</th><th>Principais moléculas da carteira</th>
          </tr>
        </thead>
        <tbody>
          {linhas.map(f => (
            <tr key={f.raiz} className={`border-b border-gray-50 ${f.nos ? 'bg-brand-50 font-semibold' : ''}`}>
              <td className="py-1.5 pr-2 text-gray-500">{f.posicao}</td>
              <td className="pr-2"><button className="text-left hover:underline" onClick={() => aoClicar(f.raiz)}>{f.nos ? 'Oncoprod (nós)' : f.nome}</button></td>
              <td className="pr-2 text-gray-500 tabular-nums">{f.raiz}</td>
              <td className="pr-2 text-right tabular-nums">{fmtBRL(f.valor)}</td>
              <td className="pr-2 text-right tabular-nums">{fmtBRL(f.pago)}</td>
              <td className="pr-2 text-right tabular-nums">{f.valor > 0 ? pct(f.pago / f.valor) : '—'}</td>
              <td className="pr-2 text-right tabular-nums">{f.compras}</td>
              <td className="text-xs text-gray-600">{f.principais || '—'}</td>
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
            <th className="py-2 pr-2">Molécula</th><th className="pr-2 text-right">Comprado</th><th className="pr-2 text-right">Oncoprod</th>
            <th className="pr-2 text-right">Nossa parte</th><th className="pr-2 text-right">Concorrentes</th><th className="pr-2">Quem mais vendeu</th>
            <th className="pr-2 text-right">Valor do líder</th><th className="pr-2 text-right">Fornecedores</th><th>Laboratório (carteira)</th>
          </tr>
        </thead>
        <tbody>
          {linhas.map(m => (
            <tr key={m.molecula} className="border-b border-gray-50">
              <td className="py-1.5 pr-2"><button className="font-medium hover:underline" onClick={() => aoClicar(m.molecula)}>{m.molecula}</button></td>
              <td className="pr-2 text-right tabular-nums">{fmtBRL(m.total)}</td>
              <td className="pr-2 text-right tabular-nums">{fmtBRL(m.oncoprod)}</td>
              <td className={`pr-2 text-right tabular-nums ${m.participacao === 0 ? 'text-red-600' : ''}`}>{pct(m.participacao)}</td>
              <td className="pr-2 text-right tabular-nums">{fmtBRL(m.concorrentes)}</td>
              <td className="pr-2 text-xs">{m.lider || '—'}</td>
              <td className="pr-2 text-right tabular-nums">{fmtBRL(m.valor_lider)}</td>
              <td className="pr-2 text-right">{m.fornecedores}</td>
              <td className="text-xs text-gray-500">{m.laboratorios || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// "Todos os estados": uma linha por estado, sem somar. Empenhado (PB, MA…),
// contratado (CE) e as demais bases são grandezas diferentes; o comparativo
// mostra cada uma na sua coluna e o detalhe fica a um clique.
function TabelaEstados({ linhas, aoClicar }) {
  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-2">
      <div>
        <h2 className="text-sm font-semibold text-gray-700">Comparativo por estado</h2>
        <p className="text-xs text-gray-500">Cada estado usa uma base diferente (empenhado ou contratado). Os valores não se somam; clique num estado para ver ranking, moléculas e compras.</p>
      </div>
      <div className="overflow-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-gray-500 border-b">
              <th className="py-2 pr-2">Estado</th><th className="pr-2">Base</th>
              <th className="pr-2 text-right">Mercado</th><th className="pr-2 text-right">Oncoprod</th>
              <th className="pr-2 text-right">Nossa parte</th><th className="pr-2 text-right">Pago</th>
              <th className="pr-2 text-right">Posição</th><th className="pr-2 text-right">Fornecedores</th>
              <th className="text-right">Compras</th>
            </tr>
          </thead>
          <tbody>
            {linhas.map(x => {
              const vazio = !x.mercado && !x.compras
              return (
                <tr key={x.uf} onClick={() => aoClicar(x.uf)}
                  className="border-b border-gray-50 cursor-pointer hover:bg-brand-50/60">
                  <td className="py-1.5 pr-2 font-medium">{UF_NOME[x.uf] || x.uf}</td>
                  <td className="pr-2 text-xs text-gray-500">{x.base}</td>
                  <td className="pr-2 text-right tabular-nums">{vazio ? <span className="text-gray-400">sem dados</span> : fmtBRLM(x.mercado)}</td>
                  <td className="pr-2 text-right tabular-nums">{vazio ? '—' : fmtBRLM(x.oncoprod)}</td>
                  <td className="pr-2 text-right tabular-nums">{vazio ? '—' : pct(x.participacao)}</td>
                  <td className="pr-2 text-right tabular-nums">{vazio ? '—' : fmtBRLM(x.pago)}</td>
                  <td className="pr-2 text-right tabular-nums">{x.posicao ? `${x.posicao}º` : '—'}</td>
                  <td className="pr-2 text-right tabular-nums">{vazio ? '—' : x.fornecedores}</td>
                  <td className="text-right tabular-nums">{vazio ? '—' : x.compras}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// 23/11/2026: busca livre só da lista de compras (molécula, empresa, marca e
// descrição), feita no servidor — a lista é paginada, filtrar no navegador só
// veria as 50 linhas da página. Espera 400 ms parado de digitar antes de pedir.
function TabelaCompras({ params }) {
  const [pagina, setPagina] = useState(1)
  const [dados, setDados] = useState(null)
  const [carregando, setCarregando] = useState(false)
  const [texto, setTexto] = useState('')
  const [busca, setBusca] = useState('')
  useEffect(() => {
    const t = setTimeout(() => setBusca(texto.trim()), 400)
    return () => clearTimeout(t)
  }, [texto])
  useEffect(() => { setPagina(1) }, [params, busca])
  useEffect(() => {
    let vivo = true
    setCarregando(true)
    getMercadoCompras({ ...params, pagina, por_pagina: 50, ...(busca ? { busca } : {}) })
      .then(d => { if (vivo) setDados(d) })
      .catch(() => { if (vivo) setDados({ total: 0, linhas: [], erro: true }) })
      .finally(() => { if (vivo) setCarregando(false) })
    return () => { vivo = false }
  }, [params, pagina, busca])
  const paginas = dados ? Math.max(1, Math.ceil(dados.total / 50)) : 1
  return (
    <div className="flex flex-col gap-2">
      <div className="relative max-w-md">
        <Search size={14} className="absolute left-2 top-1/2 -translate-y-1/2 text-gray-400" />
        <input id="mercado-busca-compras" className={`${inputCls} w-full pl-7 pr-7`} value={texto}
          placeholder="Buscar molécula, empresa ou marca…" onChange={e => setTexto(e.target.value)} />
        {texto && (
          <button onClick={() => setTexto('')} title="Limpar busca"
            className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"><X size={14} /></button>
        )}
      </div>
      <div className="overflow-auto max-h-[32rem]">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-white">
            <tr className="text-left text-xs text-gray-500 border-b">
              <th className="py-2 pr-2">Data</th><th className="pr-2">Empresa</th><th className="pr-2">Descrição</th>
              <th className="pr-2">Moléculas</th><th className="pr-2">Marca</th><th className="pr-2 text-right">Valor</th>
              <th className="pr-2 text-right">Pago</th><th>Situação</th>
            </tr>
          </thead>
          <tbody>
            {(dados?.linhas || []).map((c, i) => (
              <tr key={i} className={`border-b border-gray-50 align-top ${c.nos ? 'bg-brand-50' : ''}`}>
                <td className="py-1.5 pr-2 whitespace-nowrap">{dataBR(c.data)}</td>
                <td className="pr-2 text-xs">{c.fornecedor}</td>
                <td className="pr-2 text-xs text-gray-600 max-w-[28rem]" title={c.descricao}>
                  {c.tipo === 'anulacao' && <span className="text-red-600 font-medium">Anulação · </span>}
                  {c.descricao.length > 140 ? c.descricao.slice(0, 139) + '…' : c.descricao}
                </td>
                <td className="pr-2 text-xs">{c.moleculas || '—'}</td>
                <td className="pr-2 text-xs">{c.marca || '—'}</td>
                <td className={`pr-2 text-right tabular-nums ${c.valor < 0 ? 'text-red-600' : ''}`}>{fmtBRL(c.valor)}</td>
                <td className="pr-2 text-right tabular-nums">{fmtBRL(c.pago)}</td>
                <td className="text-xs text-gray-500">{c.situacao || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {carregando && <div className="py-4 text-center text-sm text-gray-500"><Loader2 size={16} className="inline animate-spin" /> Carregando…</div>}
        {dados?.erro && <div className="py-4 text-center text-sm text-red-600">Não foi possível carregar as compras.</div>}
      </div>
      <div className="flex items-center justify-between text-xs text-gray-600">
        <span>{dados ? `${dados.total.toLocaleString('pt-BR')} compras${busca ? ` com “${busca}”` : ''}` : ''}</span>
        <div className="flex gap-2 items-center">
          <button disabled={pagina <= 1} onClick={() => setPagina(p => p - 1)} className="px-2 py-1 border rounded disabled:opacity-40">Anterior</button>
          <span>Página {pagina} de {paginas}</span>
          <button disabled={pagina >= paginas} onClick={() => setPagina(p => p + 1)} className="px-2 py-1 border rounded disabled:opacity-40">Próxima</button>
        </div>
      </div>
    </div>
  )
}

function Situacao({ ultima, desatualizado, emUso }) {
  if (!emUso) return <span className="text-gray-400">nunca buscado</span>
  return (
    <span className={desatualizado ? 'text-amber-700' : 'text-green-700'}>
      {ultima ? `atualizado em ${dataBR(ultima)}` : 'sem atualização completa'}{desatualizado ? ' · desatualizado' : ''}
    </span>
  )
}

// Busca por demanda: cada estado e o plano de compras têm seu botão. Sozinho, o
// sistema só atualiza o que já está em uso e passou de N dias sem atualizar.
function StatusColeta({ status, admin, aoAtualizar, coletando, aoVerOrgaos }) {
  if (!status) return null
  const rodando = status.coleta?.rodando
  const bloqueado = coletando || rodando
  const btn = 'flex items-center gap-1 px-2 py-1 border border-brand-300 text-brand-700 rounded-lg text-xs hover:bg-brand-50 disabled:opacity-50'
  const plano = status.plano || {}
  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-3 text-sm">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h2 className="font-semibold text-gray-700">Atualização dos dados</h2>
        {rodando && (
          <span className="text-brand-700 flex items-center gap-1"><Loader2 size={14} className="animate-spin" /> {status.coleta.mensagem}</span>
        )}
        {/* 23/11/2026: a busca por molécula (Brasil, 2×/semana) roda à parte e não trava os botões */}
        {!rodando && status.busca_molecula?.rodando && (
          <span className="text-gray-500 text-xs flex items-center gap-1" title="Vencedores e marcas de todo o Brasil pelo Compras.gov. Roda à parte, 2 vezes por semana; os botões continuam livres.">
            <Loader2 size={12} className="animate-spin" /> {status.busca_molecula.mensagem}
          </span>
        )}
      </div>
      <table className="w-full text-sm">
        <tbody>
          {(status.estados || []).map(e => (
            <tr key={e.uf} className="border-b border-gray-50">
              <td className="py-1.5 pr-2 font-medium">{e.nome}</td>
              <td className="pr-2 text-xs"><Situacao ultima={e.ultima_atualizacao} desatualizado={e.desatualizado} emUso={e.em_uso} /></td>
              <td className="pr-2 text-xs text-gray-500">
                {e.em_uso ? `${mesBR(e.de)} a ${mesBR(e.ate)} · ${e.meses} meses` : ''}
                {e.incompletos?.length > 0 && <span className="text-amber-700" title={e.incompletos.join(', ')}> · {e.incompletos.length} incompletos (tenta de novo)</span>}
                {e.aguardando?.length > 0 && <span className="text-gray-500" title={e.aguardando.join(', ')}> · {e.aguardando.length} aguardando o estado publicar</span>}
                {e.fonte_nao_publica?.length > 0 && <span className="text-gray-400" title={e.fonte_nao_publica.join(', ')}> · {e.fonte_nao_publica.length} sem dado na fonte</span>}
              </td>
              <td className="text-right">
                {admin && (
                  <button className={btn} disabled={bloqueado} onClick={() => aoAtualizar([e.uf], false)}>
                    <DownloadCloud size={13} /> {e.em_uso ? 'Atualizar' : 'Buscar (desde jan/2025)'}
                  </button>
                )}
              </td>
            </tr>
          ))}
          <tr>
            <td className="py-1.5 pr-2 font-medium">Plano de compras</td>
            <td className="pr-2 text-xs"><Situacao ultima={plano.ultima_atualizacao} desatualizado={plano.desatualizado} emUso={plano.em_uso} /></td>
            <td className="pr-2 text-xs text-gray-500">
              {/* 23/11/2026: o número leva ao quadro "Planos coletados", com cada órgão e a situação */}
              <button type="button" onClick={aoVerOrgaos} className="underline decoration-dotted hover:text-brand-700"
                title="Ver cada órgão, por estado, e a situação do plano">
                {(plano.orgaos || []).length} órgãos no PNCP
              </button>
            </td>
            <td className="text-right">
              {admin && (
                <button className={btn} disabled={bloqueado} onClick={() => aoAtualizar([], true)}>
                  <DownloadCloud size={13} /> {plano.em_uso ? 'Atualizar' : 'Buscar'}
                </button>
              )}
            </td>
          </tr>
        </tbody>
      </table>
      <p className="text-xs text-gray-500">
        A busca é feita quando você pede. {status.auto_dias > 0
          ? <>O que já está em uso e ficar mais de <b>{status.auto_dias} dias</b> sem atualizar se atualiza sozinho, uma vez, buscando só o período que faltou.</>
          : 'A atualização automática está desligada.'}
      </p>
    </div>
  )
}

export default function MercadoPage() {
  const { user } = useAuth()
  const admin = user?.role === 'admin'
  const [filtros, setFiltros] = usePersistedState('mercado_filtros', FILTROS_VAZIOS)
  const [rascunho, setRascunho] = useState(filtros)
  const [opcoes, setOpcoes] = useState(null)
  const [painel, setPainel] = useState(null)
  const [erro, setErro] = useState('')
  const [carregando, setCarregando] = useState(false)
  const [status, setStatus] = useState(null)
  const [coletando, setColetando] = useState(false)
  const [aba, setAba] = usePersistedState('mercado_aba', 'fornecedores')
  const [visao, setVisao] = usePersistedState('mercado_visao', 'vendas')
  const [recarga, setRecarga] = useState(0)

  const params = useMemo(() => paraParams(filtros, opcoes), [filtros, opcoes])
  const multi = filtros.uf === 'TODOS'

  const carregarStatus = useCallback(() => getMercadoStatus().then(setStatus).catch(() => {}), [])
  useEffect(() => { getMercadoOpcoes().then(setOpcoes).catch(() => {}); carregarStatus() }, [carregarStatus])

  useEffect(() => {
    if (visao !== 'vendas') return undefined
    let vivo = true
    setCarregando(true)
    setErro('')
    // No modo "todos" a tela só precisa do comparativo por estado; o ranking
    // e a série somariam bases diferentes (empenhado x contratado).
    const pedido = multi ? { ...params, resumo_apenas: true } : params
    getMercadoPainel(pedido)
      .then(d => { if (vivo) setPainel(d) })
      .catch(e => { if (vivo) setErro(e?.response?.data?.detail || 'Não foi possível carregar o painel.') })
      .finally(() => { if (vivo) setCarregando(false) })
    return () => { vivo = false }
  }, [params, visao, multi])

  // Enquanto uma coleta (ou a busca por molécula) roda, confere o andamento a cada 5 s e recarrega no fim.
  const algoRodando = !!(status?.coleta?.rodando || status?.busca_molecula?.rodando)
  useEffect(() => {
    if (!algoRodando) return
    const t = setInterval(() => {
      getMercadoStatus().then(s => {
        setStatus(s)
        if (!s.coleta?.rodando && !s.busca_molecula?.rodando) {
          getMercadoOpcoes().then(setOpcoes).catch(() => {})
          setFiltros(f => ({ ...f }))
          setRecarga(n => n + 1)
        }
      }).catch(() => {})
    }, 5000)
    return () => clearInterval(t)
  }, [algoRodando, setFiltros])

  const aplicar = (f = rascunho) => setFiltros({ ...f })
  const limpar = () => { setRascunho(FILTROS_VAZIOS); setFiltros(FILTROS_VAZIOS) }
  // 23/11/2026: "N órgãos no PNCP" abre o Plano de compras e desce até o quadro
  // dos órgãos. O quadro só existe depois que o plano carrega: tenta por até 8 s.
  const verOrgaosPlano = () => {
    setVisao('plano')
    let n = 0
    const ir = () => {
      const el = document.getElementById('planos-coletados')
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
      else if (n++ < 40) setTimeout(ir, 200)
    }
    setTimeout(ir, 50)
  }
  const porEmpresa = raiz => { const n = { ...filtros, fornecedor: raiz }; setRascunho(n); setFiltros(n) }
  const porMolecula = mol => { const n = { ...filtros, molecula: [mol] }; setRascunho(n); setFiltros(n) }
  const porEstado = uf => { const n = { ...filtros, uf }; setRascunho(n); setFiltros(n) }

  const coletar = async (ufs, plano) => {
    setColetando(true)
    try {
      const r = await coletarMercado({ ufs, plano })
      if (!r.iniciada) setErro(r.mensagem || 'Já há uma coleta em andamento.')
      await carregarStatus()
    } catch (e) {
      setErro(e?.response?.data?.detail || 'Não foi possível iniciar a coleta.')
    } finally { setColetando(false) }
  }

  const r = multi ? null : painel?.resumo?.[0]
  const serie = (painel?.serie || []).map(s => ({ ...s, mes: mesBR(s.ano_mes), outros: s.mercado - s.oncoprod }))
  const semDados = painel && !carregando && (multi
    ? !(painel.resumo || []).some(x => x.mercado || x.compras)
    : !r?.mercado && !(painel.avisos || []).length)

  return (
    <div className="flex flex-col gap-4 p-4 max-w-[1500px] mx-auto">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h1 className="text-xl font-bold text-gray-800 flex items-center gap-2"><Store size={22} className="text-brand-600" /> Mercado e concorrentes</h1>
          <p className="text-sm text-gray-500">Compras de medicamentos da Saúde dos estados e o que eles ainda planejam comprar.</p>
        </div>
        <button onClick={() => { setFiltros(f => ({ ...f })); setRecarga(n => n + 1) }} className="flex items-center gap-1 text-sm text-gray-600 px-3 py-1.5 border rounded-lg hover:bg-gray-50">
          <RefreshCw size={14} className={carregando ? 'animate-spin' : ''} /> Atualizar
        </button>
      </div>

      <div className="flex gap-1 border-b">
        {[['vendas', 'Vendas e concorrentes'], ['plano', 'Plano de compras'], ['vencedores', 'Vencedores e preços']].map(([k, l]) => (
          <button key={k} onClick={() => setVisao(k)}
            className={`px-4 py-2 text-sm border-b-2 -mb-px ${visao === k ? 'border-brand-600 text-brand-700 font-semibold' : 'border-transparent text-gray-500 hover:text-gray-700'}`}>{l}</button>
        ))}
      </div>

      {visao === 'plano' && <PlanoCompras opcoes={opcoes} recarregar={recarga} admin={admin} />}
      {visao === 'vencedores' && <LicitacoesVencedores admin={admin} />}

      {visao === 'vendas' && <>
      <Filtros rascunho={rascunho} setRascunho={setRascunho} opcoes={opcoes} aplicar={aplicar} limpar={limpar} />

      {erro && <div className="bg-red-50 border border-red-200 text-red-700 rounded-lg px-4 py-2 text-sm">{erro}</div>}
      {(painel?.avisos || []).length > 0 && (
        <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-4 py-2 text-sm flex gap-2">
          <AlertTriangle size={16} className="flex-shrink-0 mt-0.5" />
          <span>Meses com coleta incompleta no período (os números podem estar faltando): {painel.avisos.join('; ')}</span>
        </div>
      )}

      {semDados && (
        <div className="bg-white rounded-xl border border-dashed border-gray-300 p-6 text-center text-sm text-gray-600">
          Nenhuma compra encontrada com estes filtros.
          {!(status?.meses || []).length && <> Nenhum estado foi buscado ainda{admin ? ': use "Buscar" em Atualização dos dados, abaixo' : ''}.</>}
        </div>
      )}

      {multi && (painel?.resumo || []).length > 0 && (
        <TabelaEstados linhas={painel.resumo} aoClicar={porEstado} />
      )}

      {!multi && r && (
        <>
          <div className="flex flex-wrap gap-3">
            <Card label={`Mercado (${r.base})`} valor={fmtBRLM(r.mercado)} sub={`${r.fornecedores} fornecedores · ${r.orgao}`} />
            <Card label="Oncoprod" valor={fmtBRLM(r.oncoprod)} sub={`Pago: ${fmtBRLM(r.oncoprod_pago)}`} destaque />
            <Card label="Nossa participação" valor={pct(r.participacao)} sub="do valor do período" destaque />
            <Card label="Posição no ranking" valor={r.posicao ? `${r.posicao}º` : '—'} sub="entre os fornecedores" />
            <Card label="Pago pelo Estado" valor={fmtBRLM(r.pago)} sub={r.mercado ? `${pct(r.pago / r.mercado)} do mercado` : ''} />
            {r.rescindido > 0 && <Card label="Rescindido (fora do mercado)" valor={fmtBRLM(r.rescindido)} />}
            {painel?.rateio?.nes > 0 && (
              <Card label="Valor rateado (estimado)" valor={fmtBRLM(painel.rateio.valor)}
                sub={`${painel.rateio.nes} NEs com mais de uma molécula · ${Object.entries(painel.rateio.bases || {}).map(([k, v]) => `${k}: ${v}`).join(' · ')}`} />
            )}
          </div>
          {filtros.molecula.length > 0 && (
            <p className="text-xs text-gray-500">Valores da(s) molécula(s) selecionada(s): compra com mais de uma molécula é dividida entre elas.</p>
          )}

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
              <h2 className="text-sm font-semibold text-gray-700 mb-1">Quem mais vende</h2>
              <p className="text-xs text-gray-500 mb-3">Clique numa empresa para filtrar.</p>
              <Ranking fornecedores={painel.fornecedores || []} aoClicar={porEmpresa} />
            </div>
            <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
              <h2 className="text-sm font-semibold text-gray-700 mb-1">Mercado por mês</h2>
              <p className="text-xs text-gray-500 mb-3">Valor {r.base} da Oncoprod e dos demais fornecedores.</p>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={serie} margin={{ top: 4, right: 8, left: 8, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="mes" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} tickFormatter={v => fmtBRLM(v)} width={70} />
                    <Tooltip formatter={v => fmtBRL(v)} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="oncoprod" name="Oncoprod" stackId="a" fill="#2563eb" />
                    <Bar dataKey="outros" name="Outros fornecedores" stackId="a" fill="#cbd5e1" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-3">
            <div className="flex gap-1 border-b">
              {[['fornecedores', 'Empresas'], ['moleculas', 'Produtos (moléculas)'], ['compras', 'Compras']].map(([k, l]) => (
                <button key={k} onClick={() => setAba(k)}
                  className={`px-3 py-2 text-sm border-b-2 -mb-px ${aba === k ? 'border-brand-600 text-brand-700 font-medium' : 'border-transparent text-gray-500 hover:text-gray-700'}`}>{l}</button>
              ))}
            </div>
            {aba === 'fornecedores' && <TabelaFornecedores linhas={painel.fornecedores || []} aoClicar={porEmpresa} />}
            {aba === 'moleculas' && (
              <>
                <p className="text-xs text-gray-500 flex gap-1"><Info size={14} className="flex-shrink-0" />
                  Moléculas da nossa carteira citadas na descrição da compra, ordenadas pelo valor que foi para outros fornecedores. Compra com várias moléculas tem o valor dividido entre elas.</p>
                <TabelaMoleculas linhas={painel.moleculas || []} aoClicar={porMolecula} />
              </>
            )}
            {aba === 'compras' && <TabelaCompras params={params} />}
          </div>
        </>
      )}

      {carregando && !painel && <div className="py-10 text-center text-gray-500"><Loader2 className="inline animate-spin" /> Carregando…</div>}
      </>}

      <StatusColeta status={status} admin={admin} aoAtualizar={coletar} coletando={coletando} aoVerOrgaos={verOrgaosPlano} />
      {visao === 'vendas' && <p className="text-xs text-gray-400">
        Valor empenhado pela Saúde de cada estado, com as anulações descontadas; no Ceará, valor contratado (sem os rescindidos). Pernambuco não informa a data: o ano aparece em janeiro. Minas, Rio de Janeiro e Piauí não trazem a descrição do produto: ali dá para ver quem vende, não a molécula. Os estados não se somam.
      </p>}
    </div>
  )
}
