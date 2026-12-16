import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { Pill, Search, Loader2, AlertTriangle, ChevronDown, ChevronRight, Download, ExternalLink, Info, Filter, X, Printer } from 'lucide-react'
import { abrirFichaPdf, abrirParceiroPdf } from '../utils/moleculaPdf'
import { usePersistedState } from '../hooks/usePersistedState'
import { useConsultor } from '../hooks/useConsultor'
import { fmtBRL, fmtQty, linhaCSV } from '../utils/format'
import { agruparPrecos, rotuloMg } from '../utils/moleculaPreco'
import { getSugestoesMolecula, getFichaMolecula, getMercadoMolecula } from '../api/moleculas'
import EstoqueRS from '../components/EstoqueRS'

// Ficha da molécula (pedido do Luiz, 09/11/2026): digita o princípio ativo e vê
// marcas, onde vendemos (marca ATUAL = evento mais recente, contrato ou
// empenho), laboratórios, concorrência com marca e preço e próximas compras.
// Duas chamadas em paralelo: nossos dados chegam primeiro.
//
// FILTROS (09/11/2026):
// - no SERVIDOR (refazem a consulta): consultor, estados, esfera, período.
//   O consultor logado fica preso ao próprio setor (o backend também trava).
// - na TELA (instantâneos): marca, apresentação, fornecedor, órgão, só
//   concorrentes. Cartões e medianas são RECALCULADOS com eles — o preço usa
//   utils/moleculaPreco.js, a mesma régua do servidor (teste compara as duas).

const UFS_BR = ['AC', 'AL', 'AM', 'AP', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MG', 'MS', 'MT', 'PA', 'PB', 'PE', 'PI', 'PR', 'RJ', 'RN', 'RO', 'RR', 'RS', 'SC', 'SE', 'SP', 'TO']
const ESFERAS = [['E', 'Estadual'], ['M', 'Municipal'], ['F', 'Federal'], ['X', 'Não identificada']]
const ESFERA_NOME = Object.fromEntries(ESFERAS)
const FILTROS_PADRAO = {
  consultor: '', ufs: [], esferas: [], meses: 36, mesesExt: 0,
  marca: '', mg: '', fornecedor: '', orgao: '', soConc: true,
}

const dataBR = s => (s && s.length >= 10 ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '—')
const preco = v => (v === null || v === undefined ? '—' : fmtBRL(v))
const pctTxt = v => (v === null || v === undefined ? '' : `${v > 0 ? '+' : ''}${String(v).replace('.', ',')}%`)
const sem = s => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toUpperCase().trim()
const contem = (texto, busca) => !busca || sem(texto).includes(sem(busca))

function baixarCSV(nome, colunas, linhas) {
  const corpo = [linhaCSV(colunas.map(c => c[0])), ...linhas.map(l => linhaCSV(colunas.map(c => c[1](l))))].join('\n')
  const blob = new Blob(['﻿' + corpo], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `${nome}.csv`
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

function Card({ label, valor, sub, destaque }) {
  return (
    <div className={`bg-white rounded-xl shadow-sm border ${destaque ? 'border-brand-300' : 'border-gray-100'} p-4 flex-1 min-w-[150px]`}>
      <p className="text-xs text-gray-500 uppercase tracking-wide">{label}</p>
      <p className={`text-xl font-bold mt-1 ${destaque ? 'text-brand-700' : 'text-gray-800'}`}>{valor}</p>
      {sub && <p className="text-xs text-gray-500 mt-1">{sub}</p>}
    </div>
  )
}

const Etiqueta = ({ tom = 'neutro', children, title }) => {
  const cores = {
    neutro: 'bg-gray-100 text-gray-700', ok: 'bg-green-100 text-green-800', nosso: 'bg-brand-100 text-brand-800',
    alerta: 'bg-amber-100 text-amber-800', ruim: 'bg-red-100 text-red-700',
  }
  return <span title={title} className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium whitespace-nowrap ${cores[tom]}`}>{children}</span>
}

const Esf = ({ e }) => (e
  ? <span title={ESFERA_NOME[e] || e} className="ml-1 inline-block text-[10px] font-semibold text-gray-500 border border-gray-200 rounded px-1">{e}</span>
  : null)

function Secao({ titulo, sub, children, aberta = true, acao, carregando }) {
  const [aberto, setAberto] = useState(aberta)
  return (
    <section className="bg-white rounded-xl shadow-sm border border-gray-100">
      <header className="flex items-center justify-between gap-2 px-4 py-3 border-b border-gray-100">
        <button onClick={() => setAberto(a => !a)} className="flex items-center gap-2 text-left">
          {aberto ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          <span className="font-semibold text-gray-800">{titulo}</span>
          {sub && <span className="text-xs text-gray-500">{sub}</span>}
          {carregando && <Loader2 size={14} className="animate-spin text-gray-400" />}
        </button>
        {aberto && acao}
      </header>
      {aberto && <div className="p-4 overflow-x-auto">{children}</div>}
    </section>
  )
}

const BotaoCSV = ({ onClick }) => (
  <button onClick={onClick} className="flex items-center gap-1 text-xs text-gray-600 px-2 py-1 border rounded-lg hover:bg-gray-50">
    <Download size={12} /> CSV
  </button>
)

const Vazio = ({ children }) => <p className="text-sm text-gray-500">{children}</p>
const th = 'py-2 pr-3 text-left text-xs font-semibold text-gray-500 uppercase whitespace-nowrap'
const thr = th + ' text-right'
const td = 'py-1.5 pr-3 align-top'
const tdr = td + ' text-right tabular-nums whitespace-nowrap'

function FontesIndisponiveis({ fontes }) {
  const ruins = Object.entries(fontes || {}).filter(([, f]) => !f.ok)
  if (!ruins.length) return null
  return (
    <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-4 py-2 text-sm flex gap-2">
      <Info size={16} className="mt-0.5 shrink-0" />
      <span>Fonte sem dado nesta consulta (não quer dizer que não existe compra): {ruins.map(([, f]) => f.erro).join(' · ')}</span>
    </div>
  )
}

// ── barra de filtros ────────────────────────────────────────────────────────

function Chip({ ativo, onClick, children, title }) {
  return (
    <button type="button" title={title} onClick={onClick}
      className={`px-2 py-0.5 rounded-full text-xs border ${ativo ? 'bg-brand-600 text-white border-brand-600' : 'bg-white text-gray-600 border-gray-200 hover:border-gray-400'}`}>
      {children}
    </button>
  )
}

const alternar = (lista, v) => (lista.includes(v) ? lista.filter(x => x !== v) : [...lista, v])

function resumoFiltros(f, setorFixo) {
  const r = []
  if (f.consultor && !setorFixo) r.push(f.consultor)
  if (f.ufs.length) r.push(f.ufs.join(', '))
  if (f.esferas.length) r.push(f.esferas.map(e => ESFERA_NOME[e]).join(', '))
  if (f.meses !== 36) r.push(`nossos ${f.meses} meses`)
  if (f.mesesExt) r.push(`concorrência ${f.mesesExt} meses`)
  if (f.marca) r.push(f.marca)
  if (f.mg) r.push(rotuloMg(Number(f.mg)))
  if (f.fornecedor) r.push(`fornecedor "${f.fornecedor}"`)
  if (f.orgao) r.push(`órgão "${f.orgao}"`)
  return r.join(' · ')
}

function BarraFiltros({ f, setF, setorFixo, consultores, ufsPossiveis, marcas, apresentacoes, ativos, limpar }) {
  // Recolhível e lembrado: aberta, a barra fixa ocupa espaço ao rolar a página.
  const [aberta, setAberta] = usePersistedState('moleculas.filtros_abertos', true)
  const sel = 'border rounded-lg px-2 py-1 text-sm bg-white'
  return (
    <div className="sticky top-0 z-10 bg-white/95 backdrop-blur rounded-xl shadow-sm border border-gray-100 px-4 py-3">
      <div className="flex items-center justify-between gap-2">
        <button onClick={() => setAberta(!aberta)} className="flex items-center gap-2 text-sm font-semibold text-gray-700 min-w-0">
          <Filter size={15} className="shrink-0" /> Filtros {ativos > 0 && <Etiqueta tom="nosso">{ativos} ativo{ativos > 1 ? 's' : ''}</Etiqueta>}
          {aberta ? <ChevronDown size={14} className="shrink-0" /> : <ChevronRight size={14} className="shrink-0" />}
          {!aberta && ativos > 0 && <span className="font-normal text-xs text-gray-500 truncate">{resumoFiltros(f, setorFixo)}</span>}
        </button>
        {ativos > 0 && <button onClick={limpar} className="flex items-center gap-1 text-xs text-gray-600 hover:text-gray-900"><X size={12} /> Limpar</button>}
      </div>
      {aberta && (
        <div className="mt-3 flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <label className="text-xs text-gray-500 flex items-center gap-2">Consultor
              {setorFixo
                ? <span className="text-sm font-medium text-gray-800">{setorFixo}</span>
                : (
                  <select className={sel} value={f.consultor} onChange={e => setF({ consultor: e.target.value, ufs: [] })}>
                    <option value="">Todos</option>
                    {consultores.map(c => <option key={c} value={c}>{c}</option>)}
                  </select>
                )}
            </label>
            <label className="text-xs text-gray-500 flex items-center gap-2">Nossos dados
              <select className={sel} value={f.meses} onChange={e => setF({ meses: Number(e.target.value) })}>
                <option value={36}>últimos 3 anos</option><option value={24}>últimos 2 anos</option><option value={12}>últimos 12 meses</option>
              </select>
            </label>
            <label className="text-xs text-gray-500 flex items-center gap-2">Concorrência
              <select className={sel} value={f.mesesExt} onChange={e => setF({ mesesExt: Number(e.target.value) })}>
                <option value={0}>desde 2025</option><option value={12}>últimos 12 meses</option><option value={6}>últimos 6 meses</option>
              </select>
            </label>
            <div className="flex items-center gap-1 flex-wrap">
              <span className="text-xs text-gray-500 mr-1">Esfera</span>
              {ESFERAS.map(([k, l]) => <Chip key={k} ativo={f.esferas.includes(k)} onClick={() => setF({ esferas: alternar(f.esferas, k) })}>{l}</Chip>)}
            </div>
          </div>
          <div className="flex items-center gap-1 flex-wrap">
            <span className="text-xs text-gray-500 mr-1">Estados</span>
            {ufsPossiveis.map(u => <Chip key={u} ativo={f.ufs.includes(u)} onClick={() => setF({ ufs: alternar(f.ufs, u) })}>{u}</Chip>)}
          </div>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-gray-100 pt-3">
            <label className="text-xs text-gray-500 flex items-center gap-2">Marca
              <select className={sel} value={f.marca} onChange={e => setF({ marca: e.target.value })}>
                <option value="">Todas</option>
                {marcas.map(m => <option key={m} value={m}>{m}</option>)}
              </select>
            </label>
            <label className="text-xs text-gray-500 flex items-center gap-2">Apresentação
              <select className={sel} value={f.mg} onChange={e => setF({ mg: e.target.value })}>
                <option value="">Todas</option>
                {apresentacoes.map(mg => <option key={mg} value={mg}>{rotuloMg(mg)}</option>)}
              </select>
            </label>
            <label className="text-xs text-gray-500 flex items-center gap-2">Fornecedor
              <input className={sel + ' w-40'} value={f.fornecedor} onChange={e => setF({ fornecedor: e.target.value })} placeholder="ex.: semear" />
            </label>
            <label className="text-xs text-gray-500 flex items-center gap-2">Órgão
              <input className={sel + ' w-44'} value={f.orgao} onChange={e => setF({ orgao: e.target.value })} placeholder="ex.: saude do estado" />
            </label>
            <label className="text-xs text-gray-600 flex items-center gap-1">
              <input type="checkbox" checked={f.soConc} onChange={e => setF({ soConc: e.target.checked })} /> só concorrentes
            </label>
          </div>
        </div>
      )}
    </div>
  )
}

// ── blocos ──────────────────────────────────────────────────────────────────

function Marcas({ ficha, f }) {
  const cat = (ficha.catalogo || []).filter(c => !f.marca || c.marca === f.marca)
  const fora = ficha.resumo?.marcas_fora_catalogo || []
  return (
    <Secao titulo="Marcas" sub={`${ficha.resumo?.marcas_catalogo || 0} no catálogo`}
      acao={<BotaoCSV onClick={() => baixarCSV(`marcas_${ficha.molecula}`, [
        ['Marca', l => l.marca], ['Laboratório', l => l.laboratorio], ['Apresentação', l => l.apresentacao],
        ['Status', l => l.status], ['Vendemos', l => (l.vendemos ? 'sim' : 'não')]], cat)} />}>
      {!cat.length && <Vazio>{f.marca ? `${f.marca} não está no catálogo de produtos.` : 'Molécula não está no catálogo de produtos.'}</Vazio>}
      {!!cat.length && (
        <table className="w-full text-sm">
          <thead><tr><th className={th}>Marca</th><th className={th}>Laboratório</th><th className={th}>Apresentação</th><th className={th}>Catálogo</th><th className={th}>Vendemos</th></tr></thead>
          <tbody>
            {cat.map((c, i) => (
              <tr key={i} className="border-t border-gray-50">
                <td className={td + ' font-medium'}>{c.marca}{c.associacao && <span className="ml-1 text-xs text-gray-500">(associação)</span>}
                  {c.colunas_trocadas && <span title="No catálogo a marca e o laboratório estão em colunas trocadas" className="ml-1 text-amber-600">⚠</span>}</td>
                <td className={td}>{c.laboratorio}</td>
                <td className={td + ' text-gray-600'}>{c.apresentacao}</td>
                <td className={td}><Etiqueta tom={c.ativo ? 'ok' : 'neutro'}>{c.status || '—'}</Etiqueta></td>
                <td className={td}>{c.vendemos ? <Etiqueta tom="nosso">vendemos</Etiqueta> : <span className="text-gray-400">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!!fora.length && !f.marca && <p className="text-xs text-amber-700 mt-3">Vendemos e não estão no catálogo: {fora.join(', ')}</p>}
    </Secao>
  )
}

function DetalheUF({ u, f }) {
  const marcas = u.marcas.filter(m => !f.marca || m.marca === f.marca)
  const orgaos = u.orgaos.filter(o => contem(o.orgao, f.orgao) && (!f.marca || o.marcas.includes(f.marca)))
  return (
    <div className="flex flex-col gap-4 bg-gray-50 rounded-lg p-3">
      <div>
        <p className="text-xs font-semibold text-gray-500 uppercase mb-1">Marcas na UF</p>
        <table className="w-full text-xs">
          <thead><tr><th className={th}>Marca</th><th className={th}>Última</th><th className={thr}>Contratos</th><th className={thr}>Empenhos</th><th className={thr}>Contratado</th><th className={thr}>Saldo</th><th className={thr}>Preço recente</th></tr></thead>
          <tbody>
            {marcas.map(m => (
              <tr key={m.marca} className="border-t border-gray-100">
                <td className={td + ' font-medium'}>{m.marca} <span className="text-gray-500 font-normal">{m.laboratorio}</span></td>
                <td className={td}>{dataBR(m.ultima_data)} <span className="text-gray-500">{m.ultima_fonte}</span></td>
                <td className={tdr}>{m.contratos}</td>
                <td className={tdr}>{m.empenhos}</td>
                <td className={tdr}>{fmtBRL(m.vl_contratado)}</td>
                <td className={tdr}>{fmtQty(m.saldo_qtd)}</td>
                <td className={tdr}>{preco(m.preco_recente)} <span className="text-gray-500">{m.apresentacao_recente}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div>
        <p className="text-xs font-semibold text-gray-500 uppercase mb-1">Por órgão (marca do evento mais recente)</p>
        <table className="w-full text-xs">
          <thead><tr><th className={th}>Órgão</th><th className={th}>Marca atual</th><th className={th}>Desde</th><th className={th}>Outras</th></tr></thead>
          <tbody>
            {orgaos.map((o, i) => (
              <tr key={i} className="border-t border-gray-100">
                <td className={td}>{o.orgao}<Esf e={o.esfera} /></td>
                <td className={td + ' font-medium'}>{o.marca_atual}</td>
                <td className={td}>{dataBR(o.data)} <span className="text-gray-500">{o.fonte}</span></td>
                <td className={td + ' text-gray-500'}>{o.marcas.filter(m => m !== o.marca_atual).join(', ') || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function OndeVendemos({ ficha, ufs, f }) {
  const [aberta, setAberta] = useState(null)
  return (
    <Secao titulo="Onde vendemos" sub={`contratos e empenhos desde ${dataBR(ficha.corte_nossos)} · marca atual = evento mais recente`}
      acao={<BotaoCSV onClick={() => baixarCSV(`onde_vendemos_${ficha.molecula}`, [
        ['UF', u => u.uf], ['Marca atual', u => u.marca_atual], ['Laboratório', u => u.laboratorio_atual],
        ['Desde', u => dataBR(u.data_atual)], ['Origem', u => u.fonte_atual], ['Órgão', u => u.orgao_atual],
        ['Outras marcas', u => u.outras_marcas.join(', ')], ['Contratado', u => u.vl], ['Faturado', u => u.fat]], ufs)} />}>
      {!ufs.length && <Vazio>Nenhum contrato ou empenho desta molécula com os filtros escolhidos{ficha.escopo_restrito ? ' (e dentro do seu escopo)' : ''}.</Vazio>}
      {!!ufs.length && (
        <table className="w-full text-sm">
          <thead><tr><th className={th} /><th className={th}>UF</th><th className={th}>Marca atual</th><th className={th}>Laboratório</th><th className={th}>Desde</th><th className={th}>Órgão</th><th className={th}>Outras marcas</th><th className={thr}>Contratado</th><th className={thr}>Faturado</th></tr></thead>
          <tbody>
            {ufs.map(u => (
              <Fragment key={u.uf}>
                <tr onClick={() => setAberta(a => (a === u.uf ? null : u.uf))} className="border-t border-gray-50 cursor-pointer hover:bg-gray-50">
                  <td className={td}>{aberta === u.uf ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</td>
                  <td className={td + ' font-semibold'}>{u.uf}</td>
                  <td className={td}><Etiqueta tom="nosso">{u.marca_atual}</Etiqueta></td>
                  <td className={td}>{u.laboratorio_atual}</td>
                  <td className={td + ' whitespace-nowrap'}>{dataBR(u.data_atual)} <span className="text-xs text-gray-500">{u.fonte_atual}</span></td>
                  <td className={td + ' text-gray-600'}>{u.orgao_atual}</td>
                  <td className={td}>{u.outras_marcas.length ? u.outras_marcas.join(', ') : <span className="text-gray-400">—</span>}</td>
                  <td className={tdr}>{fmtBRL(u.vl)}</td>
                  <td className={tdr}>{fmtBRL(u.fat)}</td>
                </tr>
                {aberta === u.uf && <tr><td colSpan={9} className="pb-3"><DetalheUF u={u} f={f} /></td></tr>}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
      {(f.marca || f.orgao) && !!ufs.length && <p className="text-xs text-gray-500 mt-2">
        A "marca atual" continua sendo a do evento mais recente da UF; o filtro mostra as UFs onde {f.marca ? `${f.marca} foi usada` : 'o órgão aparece'} e os valores só {f.marca ? 'dela' : 'dele'}{f.marca && f.orgao ? ' nesse órgão' : ''}.</p>}
    </Secao>
  )
}

function Laboratorios({ ficha, f, ufsVis }) {
  const ufsOk = new Set(ufsVis.map(u => u.uf))
  const labs = (ficha.laboratorios || []).filter(l => (!f.marca || l.marcas.includes(f.marca)))
  return (
    <Secao titulo="Laboratórios" sub="com quem trabalhamos a molécula"
      acao={<BotaoCSV onClick={() => baixarCSV(`laboratorios_${ficha.molecula}`, [
        ['Laboratório', l => l.laboratorio], ['Marcas', l => l.marcas.join(', ')], ['UFs', l => l.ufs.join(', ')],
        ['Contratos', l => l.contratos], ['Contratado', l => l.vl_contratado], ['Faturado', l => l.vl_faturado],
        ['Na reserva consta', l => l.industria_reserva.join(', ')], ['Vendemos', l => (l.vendemos ? 'sim' : 'não')]], labs)} />}>
      {!labs.length && <Vazio>Nenhum laboratório encontrado.</Vazio>}
      {!!labs.length && (
        <table className="w-full text-sm">
          <thead><tr><th className={th}>Laboratório</th><th className={th}>Marcas</th><th className={th}>UFs</th><th className={thr}>Contratos</th><th className={thr}>Contratado</th><th className={thr}>Faturado</th><th className={th}>Última</th></tr></thead>
          <tbody>
            {labs.map((l, i) => (
              <tr key={i} className={`border-t border-gray-50 ${l.vendemos ? '' : 'text-gray-400'}`}>
                <td className={td + ' font-medium'}>{l.laboratorio}
                  {!!l.industria_reserva.length && <span className="ml-1 text-xs text-gray-500" title="Nome do fabricante na reserva">(na reserva: {l.industria_reserva.join(', ')})</span>}
                  {!l.vendemos && <span className="ml-1 text-xs">· só no catálogo</span>}</td>
                <td className={td}>{l.marcas.join(', ')}</td>
                <td className={td}>{l.ufs.filter(u => ufsOk.has(u)).join(', ') || '—'}</td>
                <td className={tdr}>{l.contratos || '—'}</td>
                <td className={tdr}>{l.vl_contratado ? fmtBRL(l.vl_contratado) : '—'}</td>
                <td className={tdr}>{l.vl_faturado ? fmtBRL(l.vl_faturado) : '—'}</td>
                <td className={td}>{dataBR(l.ultima_data)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="text-xs text-gray-500 mt-2">Totais do laboratório no período e escopo da consulta (órgão e apresentação não se aplicam aqui).</p>
    </Secao>
  )
}

function resumoFornecedores(linhas) {
  const m = new Map()
  for (const r of linhas) {
    if (r.nosso) continue
    const k = r.fornecedor_raiz || sem(r.fornecedor)
    if (!m.has(k)) m.set(k, { fornecedor: r.fornecedor, ufs: new Set(), marcas: new Set(), labs: new Set(), vitorias: 0, ultima: '' })
    const g = m.get(k)
    g.ufs.add(r.uf)
    if (r.marca) g.marcas.add(r.marca)
    if (r.laboratorio) g.labs.add(r.laboratorio)
    g.vitorias += 1
    if (r.data > g.ultima) g.ultima = r.data
  }
  return [...m.values()].map(g => ({ ...g, ufs: [...g.ufs].sort(), marcas: [...g.marcas].sort(), labs: [...g.labs].sort() }))
    .sort((a, b) => b.vitorias - a.vitorias || a.fornecedor.localeCompare(b.fornecedor))
}

function Concorrencia({ merc, carregando, linhas, todas, empenhos, contratoNosso = {}, f }) {
  const conc = merc?.concorrencia
  const fornecedores = useMemo(() => resumoFornecedores(todas), [todas])
  return (
    <Secao titulo="Concorrência" carregando={carregando}
      sub={merc ? `compras públicas desde ${dataBR(merc.corte_externos)} · ${linhas.length} de ${conc?.total_vencedores || 0} resultados` : 'carregando…'}
      acao={conc && <BotaoCSV onClick={() => baixarCSV(`concorrencia_${merc.molecula}`, [
        ['Data', r => dataBR(r.data)], ['UF', r => r.uf], ['Órgão', r => r.orgao], ['Esfera', r => ESFERA_NOME[r.esfera] || ''],
        ['Fornecedor', r => r.fornecedor], ['Nosso', r => (r.nosso ? 'sim' : 'não')], ['Marca', r => r.marca],
        ['Marca informada', r => r.marca_informada], ['Laboratório', r => r.laboratorio], ['Quantidade', r => r.quantidade],
        ['Preço unitário', r => r.preco ?? ''], ['Apresentação (mg)', r => r.mg ?? ''], ['Origem', r => r.origem],
        ['Descrição', r => r.descricao]], linhas)} />}>
      {!conc && <Vazio>Carregando compras públicas…</Vazio>}
      {conc && <>
        {conc.contratado_total?.ufs?.length > 0 && <>
          <p className="text-xs font-semibold text-gray-500 uppercase mb-1">Valor total contratado do item (todos os fornecedores)</p>
          <table className="w-full text-sm mb-1">
            <thead><tr><th className={th}>UF</th><th className={thr}>Total contratado</th><th className={thr}>Pregão / licitação</th><th className={thr}>Dispensa / inexigibilidade</th><th className={thr}>Contratos</th><th className={thr}>Oncoprod</th><th className={thr}>Empenhado (estado)</th><th className={thr}>Outros fornecedores</th></tr></thead>
            <tbody>
              {conc.contratado_total.ufs.map((u, i) => (
                <tr key={i} className="border-t border-gray-50">
                  <td className={td}>{u.uf}</td>
                  <td className={tdr + ' font-semibold'}>{fmtBRL(u.valor)}{u.valor_possivel_repeticao > 0 && <span className="text-amber-700" title={`${u.licitacoes_mesma_qtd} licitações do mesmo fornecedor com a MESMA quantidade: pode ser a mesma demanda registrada duas vezes (até ${fmtBRL(u.valor_possivel_repeticao)}). Pregões distintos no PNCP — conferir.`}> ⚠</span>}</td>
                  <td className={tdr}>{fmtBRL(u.valor_licitacao)}{u.valor_ata > 0 && <span className="block text-xs text-gray-400">{fmtBRL(u.valor_ata)} em ata (teto)</span>}</td>
                  <td className={tdr}>{fmtBRL(u.valor_direta)}{u.itens_direta > 0 && <span className="block text-xs text-gray-400">{u.itens_direta} item(ns)</span>}</td>
                  <td className={tdr}>{fmtBRL(u.valor_contrato)}</td>
                  <td className={tdr}>{fmtBRL(u.valor_nosso)}{contratoNosso[u.uf] > 0 && <span className="block text-xs text-gray-400" title="Contrato da Oncoprod com o estado (aba Onde vendemos); fora da soma do total">contrato nosso {fmtBRL(contratoNosso[u.uf])}</span>}</td>
                  <td className={tdr} title="Empenhado líquido de anulações, de todos os fornecedores (Empenhos dos estados). Fora do total: pode ser a mesma compra que um item já somado.">{fmtBRL(u.empenhado)}</td>
                  <td className={tdr}>{fmtBRL(u.valor_outros)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-xs text-gray-500 mb-5">Quantidade × preço unitário homologado, de todas as licitações e contratações coletadas (portais estaduais, Compras.gov.br e PNCP). Dispensa e inexigibilidade ficam separadas do pregão. Ata de registro de preço é o TETO: o estado pode comprar menos. O que o estado de fato empenhou está em "Empenhos dos estados", abaixo. A mesma compra vista em duas fontes (Compras.gov × PNCP, provada por idCompra + item + fornecedor) conta uma vez só{conc.contratado_total.repetidas_removidas?.itens > 0 && <>: {conc.contratado_total.repetidas_removidas.itens} item(ns) repetido(s), {fmtBRL(conc.contratado_total.repetidas_removidas.valor)}, ficaram de fora</>}. ⚠ = mesma quantidade em compras DIFERENTES (números distintos), não provada como repetição: conferir.</p>
        </>}
        <p className="text-xs font-semibold text-gray-500 uppercase mb-1">Quem vence (por fornecedor)</p>
        {!fornecedores.length && <Vazio>Nenhum concorrente com os filtros escolhidos.</Vazio>}
        {!!fornecedores.length && (
          <table className="w-full text-sm mb-5">
            <thead><tr><th className={th}>Fornecedor</th><th className={th}>Marcas</th><th className={th}>Laboratórios</th><th className={th}>UFs</th><th className={thr}>Vitórias</th><th className={th}>Última</th></tr></thead>
            <tbody>
              {fornecedores.slice(0, 30).map((g, i) => (
                <tr key={i} className="border-t border-gray-50">
                  <td className={td + ' font-medium'}>{g.fornecedor}</td>
                  <td className={td}>{g.marcas.join(', ') || <span className="text-gray-400">não informada</span>}</td>
                  <td className={td}>{g.labs.join(', ') || '—'}</td>
                  <td className={td}>{g.ufs.join(', ')}</td>
                  <td className={tdr}>{g.vitorias}</td>
                  <td className={td}>{dataBR(g.ultima)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="text-xs font-semibold text-gray-500 uppercase mb-1">Compras, da mais nova para a mais antiga</p>
        <table className="w-full text-sm">
          <thead><tr><th className={th}>Data</th><th className={th}>UF</th><th className={th}>Órgão</th><th className={th}>Fornecedor</th><th className={th}>Marca</th><th className={thr}>Qtd</th><th className={thr}>Preço un.</th><th className={th}>Apres.</th><th className={th}>Origem</th></tr></thead>
          <tbody>
            {linhas.map((r, i) => (
              <tr key={i} className={`border-t border-gray-50 ${r.nosso ? 'bg-brand-50' : ''}`}>
                <td className={td + ' whitespace-nowrap'}>{dataBR(r.data)}</td>
                <td className={td}>{r.uf}</td>
                <td className={td + ' text-gray-600 max-w-[260px]'}>{r.orgao}<Esf e={r.esfera} /></td>
                <td className={td}>{r.nosso ? <Etiqueta tom="nosso">Oncoprod</Etiqueta> : r.fornecedor}</td>
                <td className={td} title={r.marca_informada || ''}>{r.marca || (r.marca_informada ? <span className="text-gray-500">{r.marca_informada.slice(0, 30)}</span> : <span className="text-gray-400">—</span>)}
                  {r.laboratorio && <span className="text-xs text-gray-500"> · {r.laboratorio}</span>}</td>
                <td className={tdr}>{fmtQty(r.quantidade)}</td>
                <td className={tdr}>{preco(r.preco)}</td>
                <td className={td + ' whitespace-nowrap'}>{r.mg ? rotuloMg(r.mg) : <span className="text-gray-400" title="Apresentação não identificada — fica fora da comparação de preço">?</span>}</td>
                <td className={td + ' text-xs text-gray-500'}>{r.origem}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {conc.total_vencedores > conc.vencedores.length && <p className="text-xs text-gray-500 mt-2">A consulta trouxe as {conc.vencedores.length} compras mais recentes de {conc.total_vencedores}; estreite estado ou período para ver as mais antigas.</p>}
        {!!conc.excluidas_outra_molecula && <p className="text-xs text-gray-500 mt-2">{conc.excluidas_outra_molecula} compras de molécula irmã (ex.: conjugados) foram deixadas de fora.</p>}
        {!!empenhos.length && <>
          <p className="text-xs font-semibold text-gray-500 uppercase mt-5 mb-1">Empenhos dos estados (quem recebeu; sem preço unitário)</p>
          <table className="w-full text-sm">
            <thead><tr><th className={th}>UF</th><th className={th}>Fornecedor</th><th className={thr}>Empenhos</th><th className={thr}>Anuladas</th><th className={thr}>Valor líquido</th><th className={thr}>Pago</th><th className={th}>Último</th><th className={th}>Marca</th></tr></thead>
            <tbody>
              {empenhos.map((g, i) => (
                <tr key={i} className={`border-t border-gray-50 ${g.nosso ? 'bg-brand-50' : ''}`}>
                  <td className={td}>{g.uf}</td>
                  <td className={td}>{g.nosso ? <Etiqueta tom="nosso">Oncoprod</Etiqueta> : g.fornecedor}
                    {g.selo && <span className={`ml-1 text-[10px] px-1.5 py-0.5 rounded ${g.selo === 'confirmado' ? 'bg-green-50 text-green-700' : 'bg-amber-50 text-amber-700'}`}
                      title={g.selo === 'confirmado' ? 'O texto do empenho cita esta molécula.' : g.selo === 'estimado' ? 'Empenho com mais de um medicamento: a parte desta molécula é rateio estimado.' : 'Nada deste fornecedor neste processo pôde ser ligado a esta molécula.'}>
                      {g.selo === 'confirmado' ? 'confirmado' : g.selo === 'estimado' ? 'estimado' : 'não atribuído'}</span>}
                    {g.nao_atribuido > 0 && <div className="text-xs text-amber-700" title="Empenhos do mesmo fornecedor e processo cujo texto não diz qual medicamento é (o estado não publica o item). Podem ou não ser desta molécula: NÃO estão somados ao valor líquido.">
                      + {fmtBRL(g.nao_atribuido)} em {g.nao_atribuido_empenhos} empenho(s) do mesmo processo sem molécula no texto — não somado</div>}</td>
                  <td className={tdr}>{g.empenhos}</td>
                  <td className={tdr}>{g.anulacoes || '—'}</td>
                  <td className={tdr}>{fmtBRL(g.valor)}{g.rateado && <span className="text-gray-400" title="Empenho dividido entre medicamentos: entra só a parte desta molécula (rateio estimado)"> ≈</span>}</td>
                  <td className={tdr}>{fmtBRL(g.pago)}{g.pago_acima && <div className="text-xs text-amber-700" title="O valor pago que a fonte informa é maior que o empenhado líquido (dado da fonte: agregado mensal ou número de empenho reaproveitado). O número é o da fonte, sem correção: conferir antes de usar.">⚠ pago acima do empenhado</div>}</td>
                  <td className={td}>{dataBR(g.ultima)}</td>
                  <td className={td + ' text-gray-600'}>{g.marcas.join(', ') || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-xs text-gray-500 mt-2">Valor líquido = empenhos menos anulações. Empenho com mais de um medicamento entra só com a parte desta molécula (≈ = rateio estimado). "Pago" é o que o estado já desembolsou: empenho recente costuma estar com pago zero. Em âmbar: valor de empenhos do mesmo processo que o texto não liga a nenhum medicamento — o teto possível, fora da soma.</p>
          {(f.mg || f.orgao) && <p className="text-xs text-gray-500 mt-2">Os empenhos dos estados não têm apresentação nem órgão por linha: para eles valem só estado, fornecedor e marca.</p>}
        </>}
      </>}
    </Secao>
  )
}

const Faixa = ({ e }) => (e?.n
  ? <span className="tabular-nums">{fmtBRL(e.mediana)} <span className="text-xs text-gray-500">({fmtBRL(e.min)} – {fmtBRL(e.max)} · {e.n})</span></span>
  : <span className="text-gray-400">—</span>)

function Precos({ merc, carregando, calc }) {
  const p = merc?.precos
  return (
    <Secao titulo="Preço: nosso x concorrente" carregando={carregando}
      sub="mediana (mín – máx · nº de preços) por apresentação">
      {!p && <Vazio>Carregando…</Vazio>}
      {p && !calc.apresentacoes.length && <Vazio>Sem preço com apresentação identificável para os filtros escolhidos.</Vazio>}
      {p && calc.apresentacoes.map(a => (
        <div key={a.mg} className="mb-5">
          <div className="flex items-baseline gap-3 flex-wrap mb-1">
            <span className="font-semibold text-gray-800">{a.rotulo}</span>
            <span className="text-sm">Nosso: <Faixa e={a.nosso} /></span>
            <span className="text-sm">Concorrente: <Faixa e={a.concorrente} /></span>
            {a.diferenca_pct !== null && <Etiqueta tom={a.diferenca_pct > 0 ? 'alerta' : 'ok'}>nosso {pctTxt(a.diferenca_pct)}</Etiqueta>}
          </div>
          <div className="grid lg:grid-cols-2 gap-4">
            <table className="w-full text-xs self-start">
              <thead><tr><th className={th}>Marca</th><th className={th}>Nosso</th><th className={th}>Concorrente</th></tr></thead>
              <tbody>
                {a.por_marca.map(m => (
                  <tr key={m.marca} className="border-t border-gray-50">
                    <td className={td + ' font-medium'}>{m.marca === 'NÃO INFORMADA' ? <span className="text-gray-400">não informada</span> : m.marca}</td>
                    <td className={td}><Faixa e={m.nosso} /></td><td className={td}><Faixa e={m.concorrente} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <table className="w-full text-xs self-start">
              <thead><tr><th className={th}>UF</th><th className={th}>Nosso</th><th className={th}>Concorrente</th></tr></thead>
              <tbody>
                {a.por_uf.map(u => (
                  <tr key={u.uf} className="border-t border-gray-50">
                    <td className={td + ' font-medium'}>{u.uf}</td><td className={td}><Faixa e={u.nosso} /></td><td className={td}><Faixa e={u.concorrente} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
      {p && <p className="text-xs text-gray-500">Nosso = contratos e empenhos desde {dataBR(merc.corte_nossos)}; concorrente = compras de terceiros desde {dataBR(merc.corte_externos)}.
        Fora da comparação: {p.incertos} preços sem apresentação identificável e {calc.fora_da_curva} fora da curva (mais de 10x acima ou abaixo da mediana).</p>}
    </Secao>
  )
}

// Edital aberto × checklist do KPI (pedido do Luiz, 25/11/2026): "pedimos
// credenciamento do item?". A resposta é POR ITEM da molécula, não por edital
// (regra em services/molecula_ficha.py::checklist_dos_editais). "sem cálculo"
// = o sistema não sabe — nunca mostrar como "não pedimos".
// 25/11/2026: "item não pedido" e "não captado" são o MESMO alerta (edital
// aberto da molécula sem pedido nosso) — os dois em vermelho e contados no
// título da seção. Item casado pelo nome comercial vem marcado "pela marca".
const TOM_AUTORIZ = { autorizado: 'ok', 'negado pelo lab': 'ruim', 'aguardando lab': 'alerta' }
const SEM_PEDIDO = c => !!c && (c.situacao === 'item_nao_pedido' || (c.situacao === 'nao_captado' && c.decisao !== 'nao_e_nosso'))

function textoChecklist(c) {
  if (!c) return 'indisponível'
  switch (c.situacao) {
    case 'pedido':
      return `checklist ${c.codigo}: ` + c.itens.map(i =>
        `${i.produto}${i.por_marca ? ' (pela marca)' : ''} · credenciamento ${dataBR(i.credenciamento)} · ${i.autorizacao || 'sem autorização'} · ${i.status || ''}`).join(' | ')
    case 'item_nao_pedido': return `checklist ${c.codigo}: edital captado, item não pedido`
    case 'item_incerto': return `checklist ${c.codigo}: edital captado, ${c.sem_molecula} item(ns) sem molécula identificada: ${(c.produtos_sem_molecula || []).join(', ')}`
    case 'nao_captado': return c.decisao === 'nao_e_nosso' ? 'não captado (marcado: não é nosso)'
      : c.decisao === 'ja_captado' ? 'marcado como já captado' : 'não captado'
    default: return 'sem cálculo'
  }
}

function ChecklistKpi({ c, calculadoEm }) {
  const quando = calculadoEm ? ` · cruzamento de ${dataBR(calculadoEm)} ${calculadoEm.slice(11, 16)}` : ''
  if (!c) return <span className="text-gray-400" title="checklist do KPI indisponível">indisponível</span>
  if (c.situacao === 'pedido') {
    return (
      <div className="space-y-0.5" title={`checklist ${c.codigo} · status ${c.status || '—'} · abertura ${dataBR(c.abertura)}${quando}`}>
        {c.itens.map((i, k) => (
          <div key={k} className="flex flex-wrap items-center gap-1 text-xs">
            <span className="font-medium text-gray-700">#{c.codigo}</span>
            <span className="text-gray-600">{i.produto}</span>
            {i.por_marca && <span className="text-[10px] text-gray-500 border border-gray-200 rounded px-1"
              title="O item do checklist não tem molécula cadastrada; casou pelo nome comercial (marca conhecida desta molécula).">pela marca</span>}
            <span className="text-gray-500">cred. {dataBR(i.credenciamento)}</span>
            <Etiqueta tom={TOM_AUTORIZ[i.autorizacao] || 'neutro'}
              title={i.retorno_lab ? `retorno do lab em ${dataBR(i.retorno_lab)}` : 'sem retorno do lab'}>
              {i.autorizacao || 'sem autorização'}
            </Etiqueta>
            {i.status && <span className="text-gray-500">{i.status}</span>}
          </div>
        ))}
      </div>
    )
  }
  if (c.situacao === 'item_nao_pedido') {
    return (
      <span className="text-xs" title={`O edital está no checklist ${c.codigo} (status ${c.status || '—'}), mas nenhum item desta molécula foi pedido${quando}`}>
        <Etiqueta tom="ruim">item não pedido</Etiqueta>
        <span className="text-gray-500"> · edital no checklist #{c.codigo}</span>
      </span>
    )
  }
  if (c.situacao === 'item_incerto') {
    return (
      <div className="text-xs" title={`checklist ${c.codigo} · status ${c.status || '—'}${quando}`}>
        <Etiqueta tom="alerta">confira os itens</Etiqueta>
        <span className="text-gray-500"> #{c.codigo} · {c.sem_molecula} sem molécula:</span>
        {(c.produtos_sem_molecula || []).map((p, k) => <div key={k} className="text-gray-600">{p}</div>)}
      </div>
    )
  }
  if (c.situacao === 'nao_captado') {
    return <span title={`nenhum checklist casou${quando}`}>
      <Etiqueta tom={c.decisao === 'nao_e_nosso' ? 'neutro' : 'ruim'}>{textoChecklist(c)}</Etiqueta></span>
  }
  return <span className="text-gray-400 text-xs"
    title="Edital fora do cruzamento com o KPI (molécula nunca cotada ou publicado depois do último cálculo). O sistema não sabe — não quer dizer que não pedimos.">sem cálculo</span>
}

function Proximas({ merc, carregando, f }) {
  const pr = merc?.proximas
  const kpi = merc?.fontes?.checklist_kpi   // ausente = módulo KPI desligado: coluna some
  const editais = (pr?.editais || []).filter(e => contem(e.orgao, f.orgao))
  const plano = (pr?.plano || []).filter(p => contem(p.orgao, f.orgao) && (!f.mg || p.rotulo === rotuloMg(Number(f.mg))))
  const semPedido = kpi?.ok ? editais.filter(e => SEM_PEDIDO(e.checklist)).length : 0
  return (
    <Secao titulo="Próximas compras" carregando={carregando}
      sub={pr ? <>{editais.length} editais abertos{semPedido > 0 && <> · <span className="text-red-700 font-semibold">{semPedido} sem pedido do item</span></>} · {plano.length} itens no plano anual</> : 'carregando…'}
      acao={pr && <BotaoCSV onClick={() => baixarCSV(`proximas_${merc.molecula}`, [
        ['Tipo', r => r.tipo], ['UF', r => r.uf], ['Órgão', r => r.orgao], ['Esfera', r => ESFERA_NOME[r.esfera] || ''],
        ['Data', r => r.data], ['Qtd', r => r.quantidade ?? ''], ['Valor', r => r.valor ?? ''], ['Link/descrição', r => r.extra],
        ...(kpi ? [['Checklist KPI', r => r.checklist ?? '']] : [])],
        [...editais.map(e => ({ tipo: 'Edital aberto', uf: e.uf, orgao: e.orgao, esfera: e.esfera, data: e.encerramento, valor: e.valor_estimado, extra: e.link,
                               checklist: kpi ? textoChecklist(e.checklist) : '' })),
         ...plano.map(p => ({ tipo: 'Plano anual', uf: p.uf, orgao: p.orgao, esfera: p.esfera, data: p.data_desejada, quantidade: p.quantidade, valor: p.valor_unitario, extra: p.descricao }))])} />}>
      {!pr && <Vazio>Carregando…</Vazio>}
      {pr && <>
        <p className="text-xs font-semibold text-gray-500 uppercase mb-1">Editais abertos (publicado mais novo primeiro)</p>
        {!editais.length && <Vazio>Nenhum edital aberto encontrado na última varredura.</Vazio>}
        {!!editais.length && (
          <table className="w-full text-sm mb-5">
            <thead><tr><th className={th}>Publicado</th><th className={th}>Encerra</th><th className={th}>UF</th><th className={th}>Órgão</th><th className={th}>Modalidade</th><th className={thr}>Estimado</th>{kpi && <th className={th} title="item desta molécula no checklist do KPI: credenciamento pedido e autorização do laboratório">Checklist</th>}<th className={th} /></tr></thead>
            <tbody>
              {editais.map((e, i) => (
                <tr key={i} className="border-t border-gray-50">
                  <td className={td}>{dataBR(e.publicado)}</td><td className={td}>{dataBR(e.encerramento)}</td>
                  <td className={td}>{e.uf}</td><td className={td}>{e.orgao}<Esf e={e.esfera} />{e.municipio && <span className="text-gray-500"> · {e.municipio}</span>}</td>
                  <td className={td + ' text-gray-600'}>{e.modalidade}</td><td className={tdr}>{e.valor_estimado ? fmtBRL(e.valor_estimado) : '—'}</td>
                  {kpi && <td className={td}><ChecklistKpi c={kpi.ok ? e.checklist : null} calculadoEm={kpi.calculado_em} /></td>}
                  <td className={td}>{e.link && <a href={e.link} target="_blank" rel="noreferrer" className="text-brand-600"><ExternalLink size={14} /></a>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="text-xs font-semibold text-gray-500 uppercase mb-1">Plano anual de compras (data desejada a partir de hoje)</p>
        {!plano.length && <Vazio>Nenhum item no plano de compras coletado.</Vazio>}
        {!!plano.length && (
          <table className="w-full text-sm">
            <thead><tr><th className={th}>Quando</th><th className={th}>UF</th><th className={th}>Órgão</th><th className={th}>Apres.</th><th className={thr}>Qtd</th><th className={thr}>Valor un. estimado</th><th className={th} /></tr></thead>
            <tbody>
              {plano.map((p, i) => (
                <tr key={i} className="border-t border-gray-50">
                  <td className={td}>{dataBR(p.data_desejada)}</td><td className={td}>{p.uf}</td>
                  <td className={td}>{p.orgao}<Esf e={p.esfera} />{p.unidade && <span className="text-gray-500"> · {p.unidade}</span>}</td>
                  <td className={td}>{p.rotulo || '?'}</td>
                  <td className={tdr}>{fmtQty(p.quantidade)}</td><td className={tdr}>{preco(p.valor_unitario)}</td>
                  <td className={td}>{p.acao_judicial && <Etiqueta tom="alerta">judicial</Etiqueta>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </>}
    </Secao>
  )
}

function Historico({ ficha, eventos }) {
  return (
    <Secao titulo="Histórico de contratos e empenhos" sub={`${eventos.length} registros`} aberta={false}
      acao={<BotaoCSV onClick={() => baixarCSV(`historico_${ficha.molecula}`, [
        ['Data', e => dataBR(e.data)], ['Origem', e => e.fonte], ['UF', e => e.uf], ['Órgão', e => e.orgao],
        ['Esfera', e => ESFERA_NOME[e.esfera] || ''], ['Contrato', e => e.contrato], ['Empenho', e => e.empenho],
        ['Produto', e => e.produto], ['Marca', e => e.marca], ['Laboratório', e => e.laboratorio], ['Qtd', e => e.qtd],
        ['Preço un.', e => e.preco], ['Valor', e => e.valor]], eventos)} />}>
      <table className="w-full text-sm">
        <thead><tr><th className={th}>Data</th><th className={th}>Origem</th><th className={th}>UF</th><th className={th}>Órgão</th><th className={th}>Contrato / empenho</th><th className={th}>Produto</th><th className={thr}>Qtd</th><th className={thr}>Preço un.</th></tr></thead>
        <tbody>
          {eventos.map((e, i) => (
            <tr key={i} className="border-t border-gray-50">
              <td className={td + ' whitespace-nowrap'}>{dataBR(e.data)}</td><td className={td}>{e.fonte}</td><td className={td}>{e.uf}</td>
              <td className={td + ' text-gray-600'}>{e.orgao}<Esf e={e.esfera} /></td><td className={td}>{e.contrato}{e.empenho && <span className="text-gray-500"> · {e.empenho}</span>}</td>
              <td className={td}>{e.produto}</td><td className={tdr}>{fmtQty(e.qtd)}</td><td className={tdr}>{preco(e.preco)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {ficha.total_eventos > (ficha.eventos || []).length && <p className="text-xs text-gray-500 mt-2">Mostrando os {(ficha.eventos || []).length} registros mais recentes de {ficha.total_eventos}.</p>}
    </Secao>
  )
}

// ── página ──────────────────────────────────────────────────────────────────

export function paramsServidor(f) {
  return {
    uf: f.ufs.length ? f.ufs.join(',') : undefined,
    consultor: f.consultor || undefined,
    esfera: f.esferas.length ? f.esferas.join(',') : undefined,
    meses: f.meses !== 36 ? f.meses : undefined,
    meses_externos: f.mesesExt || undefined,
  }
}

export default function MoleculasPage() {
  const { consultor: consultorGlobal, setorFixo, MAPA, mapaCarregado } = useConsultor()
  const [ultima, setUltima] = usePersistedState('moleculas.ultima', '')
  // Link vindo da Prospecção/Oportunidades (10/11/2026): /moleculas?nome=X abre
  // a ficha de X direto, numa aba nova. O nome da URL vence a última consulta.
  const [nomeUrl] = useState(() => {
    try { return (new URLSearchParams(window.location.search).get('nome') || '').trim() } catch { return '' }
  })
  const inicial = nomeUrl || ultima
  const [filtrosSalvos, setFiltrosSalvos] = usePersistedState('moleculas.filtros', null)
  const [f, setFiltros] = useState(() => {
    const base = { ...FILTROS_PADRAO, ...(filtrosSalvos || {}) }
    if (setorFixo) base.consultor = setorFixo
    else if (!filtrosSalvos && consultorGlobal) base.consultor = consultorGlobal
    // marca e apresentação salvas eram de outra molécula
    if (nomeUrl) { base.marca = ''; base.mg = '' }
    return base
  })
  useEffect(() => { if (nomeUrl) setUltima(nomeUrl) }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const setF = mudanca => setFiltros(atual => {
    const novo = { ...atual, ...mudanca }
    setFiltrosSalvos(novo)
    return novo
  })
  const [texto, setTexto] = useState(inicial)
  const [consultado, setConsultado] = useState(inicial)
  const [sugestoes, setSugestoes] = useState([])
  const [mostrarSug, setMostrarSug] = useState(false)
  const [ficha, setFicha] = useState(null)
  const [merc, setMerc] = useState(null)
  const [carregandoA, setCarregandoA] = useState(false)
  const [carregandoB, setCarregandoB] = useState(false)
  const [erro, setErro] = useState('')
  const pedido = useRef(0)

  // O setor do consultor logado chega depois do 1º render: trava assim que vier.
  useEffect(() => { if (setorFixo && f.consultor !== setorFixo) setF({ consultor: setorFixo }) }, [setorFixo]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const q = texto.trim()
    if (q.length < 3) { setSugestoes([]); return undefined }
    const t = setTimeout(() => {
      getSugestoesMolecula(q).then(r => setSugestoes(r.itens || [])).catch(() => setSugestoes([]))
    }, 250)
    return () => clearTimeout(t)
  }, [texto])

  // Consulta SEMPRE com os filtros recebidos por parâmetro (nunca do closure):
  // evita o "um clique atrasado" (chip_estagio_stale_closure).
  const consultar = (nome, filtros) => {
    const q = (nome || '').trim()
    if (q.length < 3) return
    const id = ++pedido.current
    const params = paramsServidor(filtros)
    setErro(''); setCarregandoA(true); setCarregandoB(true)
    getFichaMolecula(q, params)
      .then(r => { if (id === pedido.current) { if (r.erro) { setErro(r.erro); setFicha(null) } else setFicha(r) } })
      .catch(e => { if (id === pedido.current) setErro(e?.response?.data?.detail || 'Erro ao buscar a molécula.') })
      .finally(() => { if (id === pedido.current) setCarregandoA(false) })
    getMercadoMolecula(q, params)
      .then(r => { if (id === pedido.current && !r.erro) setMerc(r) })
      .catch(() => { if (id === pedido.current) setMerc({ falhou: true }) })
      .finally(() => { if (id === pedido.current) setCarregandoB(false) })
  }

  const buscar = (nome) => {
    let q = (nome ?? texto).trim()
    // "bevac" + Enter: usa a 1ª sugestão que começa com o texto digitado.
    if (nome === undefined && sugestoes.length && sem(sugestoes[0]).startsWith(sem(q)) && sem(sugestoes[0]) !== sem(q)) q = sugestoes[0]
    if (q.length < 3) return
    setTexto(q); setUltima(q); setConsultado(q); setMostrarSug(false)
    // O endereço acompanha a molécula consultada: F5 ou link copiado reabrem a mesma.
    try { window.history.replaceState(null, '', `/moleculas?nome=${encodeURIComponent(q)}`) } catch { /* ignora */ }
    setFicha(null); setMerc(null)
    setF({ marca: '', mg: '' }) // marca e apresentação eram da molécula anterior
    consultar(q, { ...f, marca: '', mg: '' })
  }

  // Filtros do servidor mudaram: refaz a consulta da molécula aberta.
  const chaveServidor = JSON.stringify(paramsServidor(f))
  useEffect(() => { if (consultado) consultar(consultado, f) }, [chaveServidor]) // eslint-disable-line react-hooks/exhaustive-deps

  const limpar = () => {
    const base = { ...FILTROS_PADRAO, consultor: setorFixo || '' }
    setFiltros(base); setFiltrosSalvos(base)
  }

  // ── filtros da tela ──
  const mercOk = merc && !merc.falhou ? merc : null
  const mgSel = f.mg ? Number(f.mg) : null

  const ufsVis = useMemo(() => {
    if (!ficha) return []
    return ficha.ufs.map(u => {
      const orgaos = u.orgaos.filter(o => contem(o.orgao, f.orgao) && (!f.marca || o.marcas.includes(f.marca)))
      if (!orgaos.length) return null
      let vl = 0
      let fat = 0
      for (const o of orgaos) {
        for (const [m, v] of Object.entries(o.valores || {})) {
          if (f.marca && m !== f.marca) continue
          vl += v.vl_contratado; fat += v.vl_faturado
        }
      }
      return { ...u, vl, fat }
    }).filter(Boolean)
  }, [ficha, f.marca, f.orgao])

  const eventos = useMemo(() => (ficha?.eventos || []).filter(e =>
    (!f.marca || e.marca === f.marca) && (!mgSel || e.mg === mgSel) && contem(e.orgao, f.orgao)
    && ufsVis.some(u => u.uf === e.uf)), [ficha, f.marca, mgSel, f.orgao, ufsVis])

  const todasConc = useMemo(() => (mercOk?.concorrencia?.vencedores || []).filter(r =>
    (!f.marca || r.marca === f.marca) && (!mgSel || r.mg === mgSel)
    && (r.nosso || contem(r.fornecedor, f.fornecedor)) && contem(r.orgao, f.orgao)), [mercOk, f.marca, mgSel, f.fornecedor, f.orgao])
  const linhasConc = useMemo(() => todasConc.filter(r => !f.soConc || !r.nosso), [todasConc, f.soConc])
  const empenhosEst = useMemo(() => (mercOk?.concorrencia?.empenhos_estaduais || []).filter(g =>
    contem(g.fornecedor, f.fornecedor) && (!f.marca || g.marcas.some(m => contem(m, f.marca)))), [mercOk, f.fornecedor, f.marca])

  const calcPreco = useMemo(() => {
    const p = mercOk?.precos
    if (!p) return { apresentacoes: [], fora_da_curva: 0 }
    const pontos = p.pontos.filter(x => (!f.marca || x.marca === f.marca) && (!mgSel || x.mg === mgSel)
      && (x.lado === 'nosso' || contem(x.fornecedor, f.fornecedor)) && contem(x.orgao, f.orgao))
    return agruparPrecos(pontos, p.fator_curva)
  }, [mercOk, f.marca, mgSel, f.fornecedor, f.orgao])

  const marcasOpcoes = useMemo(() => {
    const s = new Set()
    ;(ficha?.catalogo || []).forEach(c => c.marca && s.add(c.marca))
    ;(ficha?.resumo?.marcas_vendidas || []).forEach(m => m && s.add(m))
    ;(mercOk?.resumo?.marcas_concorrentes || []).forEach(m => m && s.add(m))
    if (f.marca) s.add(f.marca)
    return [...s].sort()
  }, [ficha, mercOk, f.marca])
  const mgsOpcoes = useMemo(() => {
    const s = new Set((mercOk?.precos?.pontos || []).map(p => p.mg))
    ;(mercOk?.concorrencia?.vencedores || []).forEach(r => r.mg && s.add(r.mg))
    if (mgSel) s.add(mgSel)
    return [...s].sort((a, b) => a - b)
  }, [mercOk, mgSel])

  const consultoresLista = useMemo(() => Object.keys(MAPA || {}).sort(), [MAPA])
  const ufsPossiveis = f.consultor && (MAPA || {})[f.consultor]?.length ? MAPA[f.consultor] : UFS_BR
  const ativos = [f.consultor && !setorFixo, f.ufs.length, f.esferas.length, f.meses !== 36, f.mesesExt, f.marca, f.mg, f.fornecedor, f.orgao]
    .filter(Boolean).length

  // ── cartões (recalculados com os filtros) ──
  const marcasVendidas = [...new Set(ufsVis.flatMap(u => u.orgaos.filter(o => contem(o.orgao, f.orgao)).flatMap(o => o.marcas)))]
    .filter(m => !f.marca || m === f.marca).sort()
  const vlTotal = ufsVis.reduce((s, u) => s + u.vl, 0)
  const fatTotal = ufsVis.reduce((s, u) => s + u.fat, 0)
  const nConc = new Set(todasConc.filter(r => !r.nosso).map(r => r.fornecedor_raiz || sem(r.fornecedor))).size
  const marcasConc = [...new Set(todasConc.filter(r => !r.nosso && r.marca).map(r => r.marca))].filter(m => !marcasVendidas.includes(m)).sort()
  const pp = calcPreco.apresentacoes[0]

  // PDF (10/11/2026): o relatório leva EXATAMENTE o que está na tela, com os
  // filtros aplicados — mesmos blocos já filtrados acima.
  const exportarPdf = () => {
    const filtrosTexto = resumoFiltros(f, setorFixo)
    abrirFichaPdf({
      molecula: ficha.molecula,
      gerado_em: new Date().toLocaleString('pt-BR'),
      corte_nossos: ficha.corte_nossos,
      corte_externos: mercOk?.corte_externos || '',
      filtros: [...(setorFixo ? [`setor ${setorFixo}`] : []), ...(filtrosTexto ? filtrosTexto.split(' · ') : [])],
      cards: {
        marcasVendidas, ufs: ufsVis.length, contratado: vlTotal, faturado: fatTotal,
        laboratorios: (ficha.laboratorios || []).filter(l => l.vendemos && (!f.marca || l.marcas.includes(f.marca))).length,
        marcasCatalogo: ficha.resumo.marcas_catalogo, concorrentes: nConc, marcasConc,
        preco: pp ? { rotulo: pp.rotulo, nosso: pp.nosso.mediana, concorrente: pp.concorrente.mediana, diferenca_pct: pp.diferenca_pct } : null,
      },
      ufs: ufsVis.map(u => ({ ...u, orgaos: u.orgaos.filter(o => contem(o.orgao, f.orgao) && (!f.marca || o.marcas.includes(f.marca))) })),
      catalogo: (ficha.catalogo || []).filter(c => !f.marca || c.marca === f.marca),
      laboratorios: (ficha.laboratorios || []).filter(l => !f.marca || l.marcas.includes(f.marca)),
      fornecedores: resumoFornecedores(todasConc),
      compras: linhasConc,
      empenhos: empenhosEst,
      contratadoTotal: mercOk?.concorrencia?.contratado_total || null,
      contratoNosso: Object.fromEntries(ufsVis.map(u => [u.uf, u.vl_contratado])),
      precos: { ...calcPreco, incertos: mercOk?.precos?.incertos ?? 0 },
      editais: (mercOk?.proximas?.editais || []).filter(e => contem(e.orgao, f.orgao)),
      plano: (mercOk?.proximas?.plano || []).filter(x => contem(x.orgao, f.orgao) && (!f.mg || x.rotulo === rotuloMg(Number(f.mg)))),
      avisos: ficha.avisos || [],
      fontesIndisponiveis: Object.values({ ...(ficha.fontes || {}), ...(mercOk?.fontes || {}) }).filter(x => !x.ok).map(x => x.erro),
      excluidasIrmas: mercOk?.concorrencia?.excluidas_outra_molecula || 0,
    })
  }

  // PDF para o PARCEIRO (10/11/2026): só o panorama agregado que o servidor
  // monta (panorama em molecula_ficha.py). Vale o recorte de estados, esfera e
  // período; NÃO leva consultor, nem os filtros de marca/fornecedor/órgão.
  const exportarParceiro = () => {
    abrirParceiroPdf({
      molecula: mercOk.molecula,
      gerado_em: new Date().toLocaleDateString('pt-BR'),
      corte_externos: mercOk.corte_externos,
      regiao: mercOk.filtros?.ufs || null,
      esferas: (mercOk.filtros?.esferas || []).map(e => ESFERA_NOME[e]),
      panorama: mercOk.panorama,
    })
  }
  const [menuPdf, setMenuPdf] = useState(false)

  return (
    <div className="flex flex-col gap-4 p-4 max-w-[1500px] mx-auto">
      <div>
        <h1 className="text-xl font-bold text-gray-800 flex items-center gap-2"><Pill size={22} className="text-brand-600" /> Moléculas</h1>
        <p className="text-sm text-gray-500">Digite o princípio ativo: marcas, onde vendemos, laboratórios, concorrência, preço e próximas compras.</p>
      </div>

      <div className="relative max-w-xl">
        <form onSubmit={e => { e.preventDefault(); buscar() }} className="flex gap-2">
          <div className="relative flex-1">
            <Search size={16} className="absolute left-3 top-2.5 text-gray-400" />
            <input value={texto} onChange={e => { setTexto(e.target.value); setMostrarSug(true) }}
              onFocus={() => setMostrarSug(true)} onBlur={() => setTimeout(() => setMostrarSug(false), 150)}
              placeholder="ex.: bevacizumabe" className="w-full pl-9 pr-3 py-2 border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand-300" />
          </div>
          <button type="submit" disabled={texto.trim().length < 3}
            className="px-4 py-2 bg-brand-600 text-white rounded-lg text-sm font-medium disabled:opacity-50">Consultar</button>
        </form>
        {mostrarSug && sugestoes.length > 0 && (
          <ul className="absolute z-20 mt-1 w-full bg-white border rounded-lg shadow-lg max-h-72 overflow-auto">
            {sugestoes.map(s => (
              <li key={s}><button onMouseDown={() => buscar(s)} className="w-full text-left px-3 py-1.5 text-sm hover:bg-gray-50">{s}</button></li>
            ))}
          </ul>
        )}
      </div>

      <BarraFiltros f={f} setF={setF} setorFixo={setorFixo} consultores={mapaCarregado ? consultoresLista : []}
        ufsPossiveis={ufsPossiveis} marcas={marcasOpcoes} apresentacoes={mgsOpcoes} ativos={ativos} limpar={limpar} />

      {erro && <div className="bg-red-50 border border-red-200 text-red-700 rounded-lg px-4 py-2 text-sm">{erro}</div>}
      {carregandoA && !ficha && <div className="flex items-center gap-2 text-sm text-gray-500"><Loader2 size={16} className="animate-spin" /> Consultando…</div>}

      {ficha && <>
        <div className="flex items-baseline gap-3 flex-wrap">
          <h2 className="text-lg font-bold text-gray-800">{ficha.molecula}</h2>
          {carregandoA && <Loader2 size={14} className="animate-spin text-gray-400" />}
          {ficha.escopo_restrito && <span className="text-xs text-gray-500">recorte de consultor/estados aplicado</span>}
          <div className="ml-auto relative">
            <button onClick={() => setMenuPdf(m => !m)} disabled={carregandoA || carregandoB || !mercOk}
              title={mercOk ? 'Escolha a versão do PDF' : 'Aguarde a concorrência e os preços carregarem'}
              className="flex items-center gap-1 text-sm text-gray-700 px-3 py-1.5 border rounded-lg hover:bg-gray-50 disabled:opacity-50">
              <Printer size={14} className="text-red-500" /> Exportar PDF <ChevronDown size={13} />
            </button>
            {menuPdf && mercOk && (
              <div className="absolute right-0 mt-1 w-80 bg-white border rounded-lg shadow-lg z-20 py-1" onMouseLeave={() => setMenuPdf(false)}>
                <button onClick={() => { setMenuPdf(false); exportarPdf() }} className="w-full text-left px-3 py-2 hover:bg-gray-50">
                  <span className="text-sm font-medium text-gray-800">Interno (equipe)</span>
                  <span className="block text-xs text-gray-500">Tudo o que está na tela, com os filtros. Leva o aviso "uso interno".</span>
                </button>
                <button onClick={() => { setMenuPdf(false); exportarParceiro() }} className="w-full text-left px-3 py-2 hover:bg-gray-50">
                  <span className="text-sm font-medium text-gray-800">Para parceiro</span>
                  <span className="block text-xs text-gray-500">Panorama de mercado: tamanho, preço de mercado, marcas e demanda. Sem dados nossos, sem nomes de órgãos ou distribuidores. Usa estados, esfera e período.</span>
                </button>
              </div>
            )}
          </div>
        </div>

        <div className="flex gap-3 flex-wrap">
          <Card label="Marcas que vendemos" valor={marcasVendidas.length} sub={marcasVendidas.join(', ') || '—'} destaque />
          <Card label="UFs onde vendemos" valor={ufsVis.length} sub={`contrato ou empenho desde ${dataBR(ficha.corte_nossos)}`} />
          <Card label="Contratado" valor={fmtBRL(vlTotal)} sub={`faturado ${fmtBRL(fatTotal)}`} />
          <Card label="Laboratórios" valor={(ficha.laboratorios || []).filter(l => l.vendemos && (!f.marca || l.marcas.includes(f.marca))).length} sub={`${ficha.resumo.marcas_catalogo} marcas no catálogo`} />
          <Card label="Concorrentes" valor={mercOk ? nConc : '…'} sub={mercOk ? (marcasConc.join(', ') || 'mesmas marcas que as nossas') : 'carregando'} />
          <Card label={pp ? `Preço ${pp.rotulo}` : 'Preço'} valor={pp ? preco(pp.nosso.mediana) : (mercOk ? '—' : '…')}
            sub={pp ? `concorrente ${preco(pp.concorrente.mediana)} ${pctTxt(pp.diferenca_pct) && `· nosso ${pctTxt(pp.diferenca_pct)}`}` : 'medianas'} />
        </div>

        {(ficha.avisos || []).length > 0 && (
          <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-4 py-2 text-sm flex gap-2">
            <AlertTriangle size={16} className="mt-0.5 shrink-0" />
            <ul>{ficha.avisos.map((a, i) => <li key={i}>{a}</li>)}</ul>
          </div>
        )}
        <FontesIndisponiveis fontes={{ ...(ficha.fontes || {}), ...(mercOk?.fontes || {}) }} />
        {merc?.falhou && <div className="bg-red-50 border border-red-200 text-red-700 rounded-lg px-4 py-2 text-sm">Não foi possível carregar concorrência e preços agora — os nossos dados acima estão completos.</div>}

        <OndeVendemos ficha={ficha} ufs={ufsVis} f={f} />
        <Concorrencia merc={mercOk} carregando={carregandoB} linhas={linhasConc} todas={todasConc} empenhos={empenhosEst} contratoNosso={Object.fromEntries(ufsVis.map(u => [u.uf, u.vl_contratado]))} f={f} />
        <Precos merc={mercOk} carregando={carregandoB} calc={calcPreco} />
        <EstoqueRS principioAtivo={ficha.molecula} />
        <Marcas ficha={ficha} f={f} />
        <Laboratorios ficha={ficha} f={f} ufsVis={ufsVis} />
        <Proximas merc={mercOk} carregando={carregandoB} f={f} />
        <Historico ficha={ficha} eventos={eventos} />
      </>}
    </div>
  )
}
