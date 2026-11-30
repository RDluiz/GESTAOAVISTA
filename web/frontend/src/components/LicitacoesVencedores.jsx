import { useCallback, useEffect, useState } from 'react'
import { Loader2, AlertTriangle, RefreshCw, Trophy, Info } from 'lucide-react'
import { usePersistedState } from '../hooks/usePersistedState'
import { fmtBRL, fmtBRLM, hojeISO } from '../utils/format'
import { getMercadoLicitacoes, coletarLicitacoes, getMercadoStatus } from '../api/mercado'

// Vencedores e preços: os itens de medicamento que o ESTADO licitou (portal de
// compras do estado — por ora a API de dados abertos da Paraíba), com quem
// venceu e o preço homologado, cruzados com os nossos contratos. A tela lê o
// banco local; a busca na fonte é só pelo botão (admin).

const dataBR = s => (s && s.length >= 10 ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '—')
// 18/11/2026: contrato federal (Portal da Transparência) traz o fim da vigência —
// quando o órgão vai precisar comprar de novo.
const Vigencia = ({ fim }) => {
  if (!fim) return null
  const vigente = fim >= hojeISO()
  return <div className={`text-[11px] ${vigente ? 'text-brand-700' : 'text-gray-400'}`}>{vigente ? 'contrato vigente até' : 'contrato encerrado em'} {dataBR(fim)}</div>
}
const qtd = v => (v === null || v === undefined ? '—' : Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 2 }))
const truncar = (s, n = 140) => (s && s.length > n ? s.slice(0, n - 1) + '…' : s || '—')
const inputCls = 'border border-gray-200 rounded-lg px-2 py-1.5 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-brand-200'

const RELACAO = {
  nosso: { label: 'Oncoprod venceu', cls: 'bg-green-50 text-green-700 border-green-200' },
  concorrente_com_contrato_nosso: { label: 'Concorrente — temos contrato', cls: 'bg-red-50 text-red-700 border-red-200' },
  sem_contrato_nosso: { label: 'Oportunidade — sem contrato nosso', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
  fora_da_carteira: { label: 'Fora da carteira', cls: 'bg-gray-50 text-gray-500 border-gray-200' },
}
const VAZIO = { uf: 'PB', molecula: '', fornecedor: '', orgao: '', busca: '', relacao: '', data_ini: '', data_fim: '', so_carteira: true, esfera: '' }
const ESFERA = { E: 'Estadual', M: 'Municipal', F: 'Federal' }

function Card({ label, valor, sub, ativo, onClick, cls = '' }) {
  return (
    <button type="button" onClick={onClick}
      className={`text-left bg-white rounded-xl shadow-sm border p-3 ${ativo ? 'border-brand-400 ring-2 ring-brand-100' : 'border-gray-100'} ${cls}`}>
      <div className="text-xs text-gray-500">{label}</div>
      <div className="text-lg font-semibold text-gray-800">{valor}</div>
      {sub ? <div className="text-xs text-gray-400">{sub}</div> : null}
    </button>
  )
}

// Resumo da busca por molécula (varredura nacional, no máximo 1×/dia) para o aviso.
function buscaMolecula(b) {
  if (!b) return ''
  if (b.erro) return ` Busca por molécula falhou: ${b.erro}`
  if (b.em_dia) return ' Busca por molécula: em dia (roda 2 vezes por semana).'
  return ` Busca por molécula: ${b.gravados ?? 0} itens em todo o Brasil${b.repetidos_fundidos ? ` (${b.repetidos_fundidos} já conhecidos, marca anexada)` : ''}${b.completo ? '' : ' — incompleta (ver situação)'}.`
}

export default function LicitacoesVencedores({ admin }) {
  const [filtros, setFiltros] = usePersistedState('mercado_licit_filtros', VAZIO)
  const [rascunho, setRascunho] = useState(filtros)
  const [pagina, setPagina] = useState(1)
  const [dados, setDados] = useState(null)
  const [erro, setErro] = useState('')
  const [carregando, setCarregando] = useState(false)
  const [coleta, setColeta] = useState(null)
  const [aviso, setAviso] = useState('')

  const carregar = useCallback(() => {
    setCarregando(true); setErro('')
    const p = { ...filtros, pagina, por_pagina: 50 }
    Object.keys(p).forEach(k => { if (p[k] === '' || p[k] === null) delete p[k] })
    getMercadoLicitacoes(p)
      .then(setDados)
      .catch(e => setErro(e?.response?.data?.detail || 'Não foi possível carregar os vencedores.'))
      .finally(() => setCarregando(false))
  }, [filtros, pagina])

  useEffect(() => { carregar() }, [carregar])

  // Acompanha a coleta só enquanto ela roda (nada em segundo plano depois).
  useEffect(() => {
    if (!coleta?.rodando) return undefined
    const t = setInterval(() => {
      getMercadoStatus().then(s => {
        setColeta(s.coleta)
        if (!s.coleta?.rodando) {
          const r = s.coleta?.resultado || {}
          const res = r[`licitacoes_${filtros.uf}`]
          setAviso(res?.erro ? `Falhou: ${res.erro}`
            : res ? `${res.sem_mudanca ? 'Fonte sem mudança desde a última leitura' : `${res.gravados} itens de medicamento gravados`}${res.completo ? '' : ' — fonte incompleta em algum ano (ver situação)'}.${buscaMolecula(res.busca_molecula)}` : 'Coleta concluída.')
          carregar()
        }
      }).catch(() => {})
    }, 3000)
    return () => clearInterval(t)
  }, [coleta?.rodando, carregar, filtros.uf])

  const atualizar = () => {
    setAviso('')
    coletarLicitacoes({ ufs: [filtros.uf || 'PB'] })
      .then(r => {
        if (!r.iniciada) { setAviso(r.mensagem || 'Já há uma coleta em andamento.'); return }
        setColeta({ rodando: true, mensagem: 'vencedores e preços' })
      })
      .catch(e => setAviso(e?.response?.data?.detail || 'Não foi possível iniciar a atualização.'))
  }

  const aplicar = () => { setPagina(1); setFiltros(rascunho) }
  const limpar = () => { setPagina(1); setRascunho(VAZIO); setFiltros(VAZIO) }
  const porRelacao = r => { const n = { ...filtros, relacao: filtros.relacao === r ? '' : r }; setRascunho(n); setFiltros(n); setPagina(1) }

  const res = dados?.resumo || {}
  const pr = res.por_relacao || {}
  const sit = (dados?.situacao || []).find(s => s.uf === (filtros.uf || 'PB'))
  const total = dados?.total || 0
  const paginas = Math.max(1, Math.ceil(total / 50))
  const rodando = coleta?.rodando

  return (
    <div className="flex flex-col gap-4">
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3 justify-between">
          <p className="text-sm text-gray-600 flex gap-2 items-start max-w-3xl">
            <Info size={16} className="flex-shrink-0 mt-0.5 text-brand-600" />
            Itens de medicamento licitados pelo estado desde 2025, com o vencedor e o preço homologado, cruzados com os nossos contratos.
            Mostra também o que o PNCP não traz pela nossa busca por molécula. Fonte: Paraíba e Sergipe pelos portais do estado; Rio Grande do Sul pelo LicitaCon do TCE-RS; demais estados pelos dados abertos do Compras.gov.br (resultados publicados no PNCP).
            Todos os estados também pela busca por molécula da Pesquisa de Preço do Compras.gov.br, com a marca e com compras estaduais, municipais e federais feitas no estado (duas vezes por semana, à parte, sem travar a tela; filtre pela Esfera).
          </p>
          <div className="flex items-center gap-2">
            {sit && (
              <span className={`text-xs ${sit.incompleto ? 'text-amber-700' : 'text-gray-500'}`}
                title={(sit.anos || []).map(a => `${a.ano}: ${a.completo ? 'completo' : 'incompleto'} ${a.detalhe || ''}`).join('\n')}>
                {sit.ultima_atualizacao ? `Atualizado em ${dataBR(sit.ultima_atualizacao)}` : 'Nunca atualizado'}
                {sit.incompleto ? ' · fonte incompleta' : ''}
              </span>
            )}
            {admin && (
              <button onClick={atualizar} disabled={rodando}
                className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-lg bg-brand-600 text-white disabled:opacity-50">
                <RefreshCw size={14} className={rodando ? 'animate-spin' : ''} />
                {rodando ? (coleta?.mensagem || 'Atualizando…') : 'Atualizar vencedores e preços'}
              </button>
            )}
          </div>
        </div>
        {aviso && <p className="text-xs text-gray-600">{aviso}</p>}

        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-9 gap-2 items-end">
          <label className="flex flex-col text-xs text-gray-500 gap-1">Estado
            <select className={inputCls} value={rascunho.uf} onChange={e => setRascunho({ ...rascunho, uf: e.target.value })}>
              {(dados?.situacao || [{ uf: 'PB', nome: 'Paraíba' }]).map(s => <option key={s.uf} value={s.uf}>{s.nome}</option>)}
            </select>
          </label>
          <label className="flex flex-col text-xs text-gray-500 gap-1">Esfera
            <select className={inputCls} value={rascunho.esfera || ''} onChange={e => setRascunho({ ...rascunho, esfera: e.target.value })}>
              <option value="">Todas</option>
              {Object.entries(ESFERA).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label className="flex flex-col text-xs text-gray-500 gap-1">Molécula
            <input className={inputCls} value={rascunho.molecula} onChange={e => setRascunho({ ...rascunho, molecula: e.target.value })} placeholder="ex.: bevacizumabe" />
          </label>
          <label className="flex flex-col text-xs text-gray-500 gap-1">Fornecedor
            <input className={inputCls} value={rascunho.fornecedor} onChange={e => setRascunho({ ...rascunho, fornecedor: e.target.value })} placeholder="nome ou CNPJ" />
          </label>
          <label className="flex flex-col text-xs text-gray-500 gap-1">Órgão
            <input className={inputCls} value={rascunho.orgao} onChange={e => setRascunho({ ...rascunho, orgao: e.target.value })} />
          </label>
          <label className="flex flex-col text-xs text-gray-500 gap-1">Descrição
            <input className={inputCls} value={rascunho.busca} onChange={e => setRascunho({ ...rascunho, busca: e.target.value })} />
          </label>
          <label className="flex flex-col text-xs text-gray-500 gap-1">De
            <input type="date" className={inputCls} value={rascunho.data_ini} min="2025-01-01" onChange={e => setRascunho({ ...rascunho, data_ini: e.target.value })} />
          </label>
          <label className="flex flex-col text-xs text-gray-500 gap-1">Até
            <input type="date" className={inputCls} value={rascunho.data_fim} onChange={e => setRascunho({ ...rascunho, data_fim: e.target.value })} />
          </label>
          <div className="flex flex-col gap-1">
            <label className="text-xs text-gray-500 flex items-center gap-1">
              <input type="checkbox" checked={rascunho.so_carteira} onChange={e => setRascunho({ ...rascunho, so_carteira: e.target.checked })} /> só carteira
            </label>
            <div className="flex gap-1">
              <button onClick={aplicar} className="px-3 py-1.5 text-sm rounded-lg bg-gray-800 text-white">Filtrar</button>
              <button onClick={limpar} className="px-3 py-1.5 text-sm rounded-lg border border-gray-200">Limpar</button>
            </div>
          </div>
        </div>
      </div>

      {erro && <div className="text-sm text-red-700 flex gap-1 items-center"><AlertTriangle size={14} /> {erro}</div>}

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-2">
        <Card label="Itens licitados" valor={qtd(res.itens)} sub={`${res.moleculas || 0} moléculas · ${fmtBRLM(res.valor || 0)}`}
          ativo={!filtros.relacao} onClick={() => porRelacao('')} />
        {Object.entries(RELACAO).filter(([k]) => k !== 'fora_da_carteira' || pr[k]).map(([k, v]) => (
          <Card key={k} label={v.label} valor={qtd(pr[k]?.itens || 0)}
            sub={`${pr[k]?.moleculas || 0} moléculas · ${fmtBRLM(pr[k]?.valor || 0)}`}
            ativo={filtros.relacao === k} onClick={() => porRelacao(k)} />
        ))}
      </div>

      <div className="grid lg:grid-cols-3 gap-4">
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
          <h3 className="text-sm font-semibold text-gray-700 mb-2 flex items-center gap-1"><Trophy size={14} /> Quem mais venceu</h3>
          <table className="w-full text-sm">
            <tbody>
              {(dados?.fornecedores || []).map(f => (
                <tr key={f.raiz} className={`border-b border-gray-50 cursor-pointer hover:bg-gray-50 ${f.oncoprod ? 'text-green-700 font-semibold' : ''}`}
                  onClick={() => { const n = { ...filtros, fornecedor: f.raiz }; setRascunho(n); setFiltros(n); setPagina(1) }}>
                  <td className="py-1 pr-2 text-xs">{truncar(f.nome, 40)}</td>
                  <td className="pr-2 text-xs text-gray-500 text-right">{f.moleculas} mol.</td>
                  <td className="text-xs text-right tabular-nums">{fmtBRLM(f.valor)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="lg:col-span-2 bg-white rounded-xl shadow-sm border border-gray-100 p-4 flex flex-col gap-2">
          <div className="flex justify-between items-center">
            <h3 className="text-sm font-semibold text-gray-700">Itens ({qtd(total)})</h3>
            {carregando && <Loader2 size={16} className="animate-spin text-gray-400" />}
          </div>
          <div className="overflow-auto max-h-[34rem]">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-white">
                <tr className="text-left text-xs text-gray-500 border-b">
                  <th className="py-2 pr-2">Data</th><th className="pr-2">Órgão</th><th className="pr-2">Item</th>
                  <th className="pr-2 text-right">Qtd</th><th className="pr-2 text-right">Preço unit.</th>
                  <th className="pr-2">Vencedor</th><th>Relação</th>
                </tr>
              </thead>
              <tbody>
                {(dados?.linhas || []).map(r => {
                  const rel = RELACAO[r.relacao] || RELACAO.fora_da_carteira
                  const desc = r.valor_unit_estimado && r.valor_unit_homologado
                    ? (r.valor_unit_homologado / r.valor_unit_estimado - 1) : null
                  return (
                    <tr key={`${r.uf}-${r.chave}`} className="border-b border-gray-50 align-top">
                      <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{dataBR(r.data)}</td>
                      <td className="pr-2 text-xs">{truncar(r.orgao, 40)}
                        <div className="text-gray-400">{r.esfera && r.esfera !== 'E' ? <span className="text-brand-700">{ESFERA[r.esfera] || r.esfera} · </span> : null}{r.modalidade}{r.registro_preco ? ' · SRP' : ''}</div>
                        {r.numero_controle_pncp ? <div className="text-[11px] text-gray-400" title="Mesmo processo no PNCP">{r.numero_controle_pncp}</div> : null}
                        <Vigencia fim={r.vigencia_fim} />
                      </td>
                      <td className="pr-2 text-xs text-gray-600 max-w-[24rem]" title={r.descricao}>
                        <div className="font-medium text-gray-700">{(r.moleculas || '').replaceAll('|', ' + ') || '—'}</div>
                        {truncar(r.descricao)}
                      </td>
                      <td className="pr-2 text-right tabular-nums text-xs">{qtd(r.quantidade)} <span className="text-gray-400">{r.unidade_medida}</span>
                        {r.quantidade_consumida != null && r.quantidade
                          ? <div className="text-[11px] text-gray-400" title="Quanto da ata já foi consumido">consumido {qtd(r.quantidade_consumida)} ({Math.round(100 * r.quantidade_consumida / r.quantidade)}%)</div> : null}
                      </td>
                      <td className="pr-2 text-right tabular-nums text-xs">{fmtBRL(r.valor_unit_homologado)}
                        {desc !== null && Math.abs(desc) >= 0.005
                          ? <div className={`text-[11px] ${desc < 0 ? 'text-green-700' : 'text-red-700'}`}>{(desc * 100).toFixed(0)}% vs estimado</div> : null}
                      </td>
                      <td className="pr-2 text-xs">{r.fornecedor_nome || '—'}
                        {r.marca ? <div className="text-[11px] text-gray-500">marca {r.marca}</div> : null}
                      </td>
                      <td className="text-xs">
                        <span className={`inline-block border rounded-full px-2 py-0.5 text-[11px] ${rel.cls}`}>{rel.label}</span>
                        {(r.contratos_nossos || []).map(c => (
                          <div key={c.contrato} className="text-[11px] text-gray-500">contrato {c.contrato}{c.vigencia ? ` · até ${dataBR(c.vigencia)}` : ''}</div>
                        ))}
                      </td>
                    </tr>
                  )
                })}
                {!carregando && !(dados?.linhas || []).length && (
                  <tr><td colSpan={7} className="py-6 text-center text-sm text-gray-400">
                    {sit?.ultima_atualizacao ? 'Nenhum item com esses filtros.' : 'Ainda não há dados deste estado. ' + (admin ? 'Use “Atualizar vencedores e preços”.' : 'Peça ao administrador para atualizar.')}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
          {paginas > 1 && (
            <div className="flex gap-2 items-center justify-end text-xs">
              <button disabled={pagina <= 1} onClick={() => setPagina(pagina - 1)} className="px-2 py-1 border rounded disabled:opacity-40">Anterior</button>
              <span>{pagina} / {paginas}</span>
              <button disabled={pagina >= paginas} onClick={() => setPagina(pagina + 1)} className="px-2 py-1 border rounded disabled:opacity-40">Próxima</button>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
