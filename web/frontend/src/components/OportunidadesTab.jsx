/**
 * Oportunidades — disputas ABERTAS em âmbito nacional.
 *
 * A aba PNCP parte dos nossos contratos e só olha os CNPJs que já são clientes.
 * Aqui é o contrário: parte do princípio ativo e varre o país, então aparece
 * também o órgão onde ainda não vendemos — que é onde está a venda nova.
 */
import { useRegrasOrgao } from '../hooks/useRegrasOrgao'
import { textoRegra } from '../utils/regras'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Radar, RefreshCw, AlertTriangle, Search, ExternalLink, Check, Zap, Building2,
  Upload, ListChecks, StopCircle,
} from 'lucide-react'
import api from '../api/client'
import { urlFichaMolecula } from '../api/moleculas'
import DataTable from './DataTable'
import EsferaFiltro, { TODAS_ESFERAS, paramEsferas } from './EsferaFiltro'
import { fmtDataPncp, diasAte } from '../utils/pncp'
import { fmtBRL } from '../utils/format'

/* De onde saem as moléculas da varredura quando o usuário não digita nenhuma.
   Espelha o seletor da Prospecção — mesma ideia, mesmos rótulos. */
const FONTES_VARREDURA = [
  { id: 'auto',         rot: 'Automático',       dica: 'Lista de prioritários quando existe; senão, carteira + REME. Era o único comportamento antes.' },
  { id: 'carteira',     rot: 'Nossos contratos', dica: 'Só o que já vendemos. Com UF marcada, só o que vendemos naquelas UFs.' },
  { id: 'prioritarios', rot: 'Lista prioritária', dica: 'O catálogo importado — inclui o que ainda não vendemos em lugar nenhum.' },
  { id: 'reme',         rot: 'REME / RENAME',    dica: 'As moléculas que o SUS lista, mesmo as que não trabalhamos hoje.' },
]

const COLS = [
  'PRAZO', 'ENCERRA', 'RELACAO', 'PRINCIPIO_ATIVO', 'ORGAO', 'REGRA', 'UF',
  'MODALIDADE', 'OBJETO', 'MUNICIPIO', 'PUBLICADO', 'NUMERO_CONTROLE',
]

export default function OportunidadesTab() {
  const [resumo, setResumo] = useState(null)
  const [itens, setItens] = useState([])
  const [loading, setLoading] = useState(false)
  const [erro, setErro] = useState('')
  const [varredura, setVarredura] = useState(null)
  const [moleculas, setMoleculas] = useState(null)
  const [fonte, setFonte] = useState(null)
  const [catalogo, setCatalogo] = useState(null)
  const [importando, setImportando] = useState(false)
  const [msg, setMsg] = useState('')
  //: `ufs` é LISTA. Era um campo de texto com UMA UF; o Luiz pediu em
  //: 11/09/2026 para escolher várias, como já era na Prospecção — o setor
  //: dele é um bloco de estados e filtrar um por um não responde "o que
  //: está aberto no MEU setor".
  const [filtros, setFiltros] = useState({ ufs: [], principio_ativo: '', apenas_clientes: false, dias_max: '' })
  const [ufsDisp, setUfsDisp] = useState([])
  //: De onde saem as moléculas da VARREDURA quando nada é digitado.
  const [fonteVarredura, setFonteVarredura] = useState('auto')
  const [contagensFonte, setContagensFonte] = useState({})
  const [config, setConfig] = useState({ apenas_vigentes: true, limite_moleculas: 400 })
  const [limite, setLimite] = useState(2000)
  // Total REAL (a base pode ser maior que o limite) e se a listagem cortou.
  const [meta, setMeta] = useState({ total: 0, exibidos: 0, truncado: false })
  //: Esfera do órgão publicador (30/10/2026) — filtro de servidor.
  const [esferas, setEsferas] = useState(TODAS_ESFERAS)
  const [contagemEsfera, setContagemEsfera] = useState(null)
  const timerRef = useRef(null)

  // "," separa moléculas DIFERENTES (lote); ";" ou "+" junta ativos da MESMA
  // combinação num só termo — "SACUBITRIL;VALSARTANA" é 1 produto, não 2.
  function alvosDigitados(texto) {
    return texto.split(/[,\n]+/)
      .map(g => g.replace(/[;+]/g, ' ').replace(/\s+/g, ' ').trim())
      .filter(Boolean)
  }

  function carregar() {
    setLoading(true); setErro('')
    const filtroParams = {}
    if (filtros.ufs.length) filtroParams.uf = filtros.ufs.join(';')
    // A listagem segue a MESMA origem da varredura (pedido do Luiz,
    // 11/09/2026: "o filtro para ver os lançamentos pode seguir também").
    // 'auto' não recorta — senão o usuário perderia a visão geral sem perceber.
    if (fonteVarredura && fonteVarredura !== 'auto') filtroParams.fonte = fonteVarredura
    // O backend entende a convenção do campo ("," separa moléculas/OU, ";" ou
    // "+" combina/E) — manda o texto cru SEMPRE. Antes, com 2+ moléculas o
    // filtro não era enviado e a tela exibia a base inteira (Defeito 4).
    if (filtros.principio_ativo.trim()) filtroParams.principio_ativo = filtros.principio_ativo.trim()
    if (filtros.apenas_clientes) filtroParams.apenas_clientes = true
    if (filtros.dias_max) filtroParams.dias_max = filtros.dias_max
    const esf = paramEsferas(esferas)
    if (esf) filtroParams.esferas = esf
    // Mesmos filtros para a LISTAGEM e para os cartões (o /resumo ignora o
    // limite) — o cartão nunca anuncia um total diferente do da tabela.
    const params = { ...filtroParams, limite }
    Promise.all([
      api.get('/oportunidades/', { params }).then(r => r.data),
      api.get('/oportunidades/resumo', { params: filtroParams }).then(r => r.data),
    ])
      .then(([lista, res]) => {
        setItens(lista.oportunidades ?? []); setResumo(res)
        setContagemEsfera(lista.contagem_esfera ?? null)
        setMeta({
          total: lista.total ?? 0,
          exibidos: lista.exibidos ?? (lista.oportunidades?.length ?? 0),
          truncado: !!lista.truncado,
        })
        if (lista.erro) setErro(lista.erro)
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }

  function carregarCatalogo() {
    api.get('/oportunidades/fonte').then(r => setFonte(r.data)).catch(() => setFonte(null))
    api.get('/produtos/resumo').then(r => setCatalogo(r.data)).catch(() => setCatalogo(null))
  }

  useEffect(() => {
    carregar(); carregarCatalogo()
    api.get('/oportunidades/moleculas', { params: { apenas_vigentes: config.apenas_vigentes } })
      .then(r => setMoleculas(r.data.total)).catch(() => setMoleculas(null))
    // A lista de UFs é a mesma da Prospecção (já respeita o setor do usuário).
    api.get('/prospeccao/ufs').then(r => setUfsDisp(r.data.ufs ?? [])).catch(() => setUfsDisp([]))
    return () => clearInterval(timerRef.current)
  }, [config.apenas_vigentes])

  // Quantas moléculas cada origem ofereceria — recalcula quando as UFs mudam,
  // porque "nossos contratos" em CE/BA/PE é bem menor que no país inteiro.
  // Cada molécula é uma consulta ao PNCP: o número tem de aparecer ANTES de
  // disparar a varredura, não depois.
  useEffect(() => {
    api.get('/oportunidades/fontes', { params: { ufs: filtros.ufs.join(';') } })
      .then(r => setContagensFonte(r.data.contagens ?? {}))
      .catch(() => setContagensFonte({}))
  }, [filtros.ufs])

  // Trocar a origem recarrega a listagem: o chip é filtro de tela, e filtro de
  // tela que não recarrega deixa a tabela mentindo até o próximo clique em
  // Filtrar (a armadilha de `chip_estagio_stale_closure`). O `carregar` lê
  // `fonteVarredura` do estado já atualizado porque roda no efeito, não no
  // onClick.
  const primeiraCarga = useRef(true)
  useEffect(() => {
    if (primeiraCarga.current) { primeiraCarga.current = false; return }
    carregar()
  }, [fonteVarredura, esferas.join(',')]) // eslint-disable-line react-hooks/exhaustive-deps

  function importarLista(e) {
    const f = e.target.files?.[0]
    if (!f) return
    setImportando(true); setErro(''); setMsg('')
    const fd = new FormData()
    fd.append('file', f)
    api.post('/produtos/importar', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      .then(r => {
        const d = r.data
        setMsg(`${d.itens} produtos · ${d.moleculas} moléculas · ${d.monitoradas} monitoradas `
             + `(${d.ativos} ativos, ${d.inativos} inativos).`)
        carregarCatalogo()
      })
      .catch(err => setErro(err.response?.data?.detail || String(err)))
      .finally(() => { setImportando(false); e.target.value = '' })
  }

  function alternarUf(uf) {
    setFiltros(f => ({
      ...f,
      ufs: f.ufs.includes(uf) ? f.ufs.filter(u => u !== uf) : [...f.ufs, uf],
    }))
  }

  function varrer() {
    setErro('')
    const parseados = alvosDigitados(filtros.principio_ativo)
    const alvos = parseados.length ? parseados : null
    const ufs = filtros.ufs.length ? filtros.ufs : null
    // O teto nunca pode ficar abaixo do total da ORIGEM ESCOLHIDA — senão a
    // varredura corta sempre as mesmas (a lista é alfabética e não gira),
    // deixando parte do catálogo de fora pra sempre.
    //
    // Bug de 11/09/2026, relatado pelo Luiz com a tela na mão: o teto vinha de
    // `moleculas`, que é a contagem da origem AUTOMÁTICA (472, os
    // prioritários). Escolhendo REME/RENAME (620) a tela prometia "vai varrer
    // 620" e o teto continuava 472 — 148 substâncias ficavam de fora, sempre
    // as mesmas, a partir de "RIFABUTINA". O teto tem de seguir a origem.
    const totalDaFonte = fonteVarredura === 'auto'
      ? (moleculas || 0)
      : (contagensFonte[fonteVarredura] || 0)
    const teto = Math.max(Number(config.limite_moleculas) || 0, totalDaFonte, 400)
    api.post('/oportunidades/varrer', {
      moleculas: alvos,
      ufs,
      apenas_vigentes: config.apenas_vigentes,
      limite_moleculas: teto,
      fonte: fonteVarredura,
    })
      .then(() => {
        setVarredura({ rodando: true, mensagem: 'Iniciando…', atual: 0, total: 0 })
        clearInterval(timerRef.current)
        timerRef.current = setInterval(async () => {
          try {
            const st = (await api.get('/oportunidades/status')).data
            setVarredura(st)
            if (!st.rodando) { clearInterval(timerRef.current); carregar() }
          } catch { clearInterval(timerRef.current) }
        }, 2000)
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
  }

  function cancelar() {
    // O backend só pede para parar; a thread encerra o item corrente e grava
    // o que já achou. Por isso a barra continua até o status virar.
    api.post('/oportunidades/cancelar').catch(() => {})
  }

  function marcarLidas() {
    api.post('/oportunidades/marcar_lidas', { ids: null }).then(carregar).catch(() => {})
  }

  const regrasOrgao = useRegrasOrgao()
  const linhas = useMemo(() => itens.map(o => {
    const d = diasAte(o.encerramento_proposta)
    return {
      PRAZO: d === null ? '' : d < 0 ? 'encerrado' : d === 0 ? 'HOJE' : `${d} dia(s)`,
      ENCERRA: fmtDataPncp(o.encerramento_proposta),
      // O que torna a linha acionável: já vendemos isso aqui, ou ao menos
      // já somos fornecedores do órgão.
      RELACAO: o.ja_fornecemos ? '★ já fornecemos aqui'
             : o.ja_cliente ? '• já é cliente' : 'novo órgão',
      PRINCIPIO_ATIVO: o.principio_ativo,
      ORGAO: o.orgao || o.unidade,
      // Aviso do painel de Regras (11/11/2026): órgão inadimplente, só exclusivos…
      REGRA: textoRegra(regrasOrgao, { cnpj: o.cnpj_orgao, orgao: o.orgao, unidade: o.unidade, uf: o.uf }),
      UF: o.uf,
      MODALIDADE: o.modalidade,
      OBJETO: o.objeto,
      MUNICIPIO: o.municipio,
      PUBLICADO: fmtDataPncp(o.data_publicacao),
      NUMERO_CONTROLE: o.numero_controle,
      _link: o.link,
      _dias: d,
      _rel: o.ja_fornecemos ? 2 : o.ja_cliente ? 1 : 0,
    }
  }), [itens, regrasOrgao])
  // Chip "Órgão com regra" (11/11/2026): filtra a lista pelos editais avisados.
  const [soComRegra, setSoComRegra] = useState(false)
  const linhasComRegra = useMemo(() => linhas.filter(l => l.REGRA), [linhas])

  const pct = varredura?.total ? Math.round((varredura.atual / varredura.total) * 100) : 0
  const cards = [
    { rot: 'Disputas abertas', v: resumo?.total, cor: 'bg-sky-500', icon: Radar },
    { rot: 'Já fornecemos', v: resumo?.fornecemos, cor: 'bg-emerald-500', icon: Check },
    { rot: 'Já é cliente', v: resumo?.clientes, cor: 'bg-brand-600', icon: Building2 },
    { rot: 'Encerra em 7 dias', v: resumo?.urgentes, cor: 'bg-amber-500', icon: Zap },
  ]

  return (
    <div className="space-y-5">
      {erro && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{erro}</p>
        </div>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        {cards.map(({ rot, v, cor, icon: Icon }) => (
          <div key={rot} className="bg-white rounded-xl shadow-sm p-4 flex items-center gap-3">
            <div className={`p-2 rounded-lg ${cor}`}><Icon size={16} className="text-white" /></div>
            <div>
              <p className="text-xs text-gray-500">{rot}</p>
              <p className="text-base font-bold text-gray-800">
                {v === undefined || v === null ? '—' : v.toLocaleString('pt-BR')}
              </p>
            </div>
          </div>
        ))}
      </div>

      {msg && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-4 text-sm text-emerald-700">{msg}</div>
      )}

      {/* Lista de produtos que dirige a varredura */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-3">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div>
            <p className="text-xs font-semibold text-gray-600 uppercase tracking-wide flex items-center gap-2">
              <ListChecks size={15} className="text-brand-600" /> Produtos monitorados
            </p>
            {/* Este bloco descreve o CATÁLOGO importado, não o alvo da
                varredura — quem escolhe o alvo é o seletor de origem lá
                embaixo. Antes ele afirmava "Buscando pela lista de
                prioritários", o que virou mentira quando passou a dar para
                escolher REME/RENAME ou a carteira. */}
            <p className="text-xs text-gray-500 mt-1">
              {catalogo?.moleculas ? (
                <><strong>Lista prioritária</strong> importada —{' '}
                {catalogo.moleculas.toLocaleString('pt-BR')} moléculas, independente de
                termos contrato. Escolha abaixo se a varredura vai usar ela, a carteira
                ou a REME.</>
              ) : (
                <>Nenhuma lista prioritária importada. Sem ela, a origem
                &quot;Automático&quot; cai na <strong>carteira de contratos</strong>, o que
                deixa de fora produto que ainda não vendemos em lugar nenhum.</>
              )}
            </p>
          </div>
          <label className="flex items-center gap-2 px-4 py-2 border border-gray-200 text-gray-600
                            text-sm rounded-lg hover:bg-gray-50 transition cursor-pointer shrink-0">
            {importando ? <RefreshCw size={14} className="animate-spin" /> : <Upload size={14} />}
            {importando ? 'Importando…' : 'Importar lista (.xlsx)'}
            <input type="file" accept=".xlsx,.xls" onChange={importarLista}
                   className="hidden" disabled={importando} />
          </label>
        </div>

        {catalogo?.itens > 0 && (
          <div className="flex gap-4 flex-wrap text-xs">
            <span className="text-gray-600">
              <strong>{catalogo.itens.toLocaleString('pt-BR')}</strong> produtos ·{' '}
              <strong>{catalogo.moleculas}</strong> moléculas ·{' '}
              <strong>{catalogo.laboratorios}</strong> laboratórios
            </span>
            <span className="px-2 py-0.5 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">
              {catalogo.ja_fornecemos} já fornecemos
            </span>
            <span className="px-2 py-0.5 rounded-lg bg-sky-50 text-sky-700 border border-sky-200"
                  title="Moléculas do catálogo que nunca vendemos em nenhum órgão — a oportunidade pura.">
              {catalogo.nunca_fornecemos} nunca fornecemos
            </span>
          </div>
        )}
      </div>

      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-3">
        <div className="flex items-center gap-2">
          <Radar size={16} className="text-sky-600" />
          <p className="text-xs font-semibold text-gray-600 uppercase tracking-wide">
            Varredura nacional de disputas abertas
          </p>
        </div>
        <p className="text-xs text-gray-500">
          Busca por <strong>princípio ativo em todo o país</strong>, filtrando no próprio PNCP
          por editais que ainda recebem proposta. Diferente da aba PNCP, <strong>não exige
          contrato prévio no órgão</strong> — é assim que aparece a venda nova.
          {/* O texto seguia fixo na origem automática e mentia quando o usuário
              escolhia outra — dizia "473 da lista de prioritários" com
              REME/RENAME (620) selecionada. Agora acompanha o seletor abaixo. */}
          {' '}A origem das moléculas é a escolhida abaixo.
        </p>

        {/* UFs — várias de uma vez, mesma barra da Prospecção. O setor é um
            bloco de estados; uma UF por vez não responde "o que está aberto
            no MEU setor". Vazio = país inteiro. */}
        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="text-[10px] font-medium text-gray-500 uppercase tracking-wide">
              UFs {filtros.ufs.length
                ? `(${filtros.ufs.length} selecionada${filtros.ufs.length > 1 ? 's' : ''})`
                : '— vazio busca em todas'}
            </label>
            {filtros.ufs.length > 0 && (
              <button onClick={() => setFiltros(f => ({ ...f, ufs: [] }))}
                className="text-[11px] text-gray-500 hover:text-gray-700 underline">limpar</button>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {ufsDisp.map(uf => (
              <button key={uf} onClick={() => alternarUf(uf)}
                className={`px-2.5 py-1 rounded-lg border text-xs font-medium transition ${
                  filtros.ufs.includes(uf)
                    ? 'bg-brand-600 text-white border-brand-600'
                    : 'bg-white text-gray-600 border-gray-200 hover:border-brand-400'
                }`}>{uf}</button>
            ))}
          </div>
        </div>

        {/* Origem das moléculas da VARREDURA. Antes era sempre a lista de
            prioritários (ou a carteira, quando não havia lista) e não dava
            para escolher. "Nossos contratos" respeita as UFs marcadas: é o
            "somente aquilo que temos contrato" que o Luiz pediu. */}
        <div className="border-t border-gray-100 pt-3">
          <label className="block text-[10px] font-medium text-gray-500 mb-2 uppercase tracking-wide">
            Origem das moléculas — vale para a busca no PNCP e para a lista abaixo
          </label>
          <div className="flex flex-wrap gap-2">
            {FONTES_VARREDURA.map(({ id, rot, dica }) => {
              const n = id === 'auto' ? null : contagensFonte[id]
              const ativo = fonteVarredura === id
              return (
                <button key={id} title={dica} onClick={() => setFonteVarredura(id)}
                  className={`px-3 py-1.5 rounded-lg border text-xs font-medium transition ${
                    ativo ? 'bg-brand-600 text-white border-brand-600'
                          : 'bg-white text-gray-600 border-gray-200 hover:border-brand-400'
                  }`}>
                  {rot}
                  {n !== null && n !== undefined && (
                    <span className={`ml-1.5 ${ativo ? 'opacity-80' : 'text-gray-400'}`}>
                      {n.toLocaleString('pt-BR')}
                    </span>
                  )}
                </button>
              )
            })}
          </div>
          <p className="text-[11px] text-gray-500 mt-2">
            {fonteVarredura === 'auto' ? (
              <>Automático: a busca no PNCP usa a lista de prioritários quando ela
              existe; senão, carteira + REME. <strong>A lista abaixo mostra tudo</strong>,
              sem recorte por origem.</>
            ) : (
              <><strong>{(contagensFonte[fonteVarredura] ?? 0).toLocaleString('pt-BR')}</strong> molécula(s)
              {filtros.ufs.length
                ? <> em <strong>{filtros.ufs.join(', ')}</strong></>
                : ' em todas as UFs'}
              {' '}— é o que a busca no PNCP vai procurar <strong>e</strong> o recorte da
              lista abaixo. Volte em &quot;Automático&quot; para ver tudo de novo.</>
            )}
            {' '}Cada molécula é uma consulta ao PNCP; digitar um princípio ativo acima
            tem precedência sobre a origem na busca.
          </p>
        </div>

        <div className="flex items-end gap-3 flex-wrap">

          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide"
                   title='Vírgula separa moléculas diferentes (lote). ";" ou "+" junta ativos da mesma combinação — ex.: SACUBITRIL;VALSARTANA é 1 produto.'>
              Princípio ativo
            </label>
            <input value={filtros.principio_ativo}
              onChange={e => setFiltros(f => ({ ...f, principio_ativo: e.target.value }))}
              onKeyDown={e => e.key === 'Enter' && carregar()}
              placeholder="Contém… (; combina, , separa)" className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-44 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <div>
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Encerra em até</label>
            <select value={filtros.dias_max} onChange={e => setFiltros(f => ({ ...f, dias_max: e.target.value }))}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none">
              <option value="">Qualquer prazo</option>
              <option value="3">3 dias</option>
              <option value="7">7 dias</option>
              <option value="15">15 dias</option>
            </select>
          </div>
          <label className="flex items-center gap-2 text-xs text-gray-600 pb-2">
            <input type="checkbox" checked={filtros.apenas_clientes}
              onChange={e => setFiltros(f => ({ ...f, apenas_clientes: e.target.checked }))} className="rounded" />
            Só onde já sou cliente
          </label>
          {/* Limite pertence ao grupo de LEITURA — vem junto dos filtros,
              antes do Filtrar (não colado no botão de varredura). */}
          <div title="Linhas carregadas por vez — a base pode ser maior; a faixa âmbar avisa quando a listagem corta.">
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Limite</label>
            <input type="number" min={100} max={20000} step={500} value={limite}
              onChange={e => setLimite(Number(e.target.value) || 2000)}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-24 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <button onClick={carregar} disabled={loading}
            className="flex items-center gap-2 px-4 py-2 border border-gray-200 text-gray-600 text-sm rounded-lg hover:bg-gray-50 transition disabled:opacity-50">
            <Search size={14} /> Filtrar
          </button>

          {/* Bloco de VARREDURA no PNCP — separado visualmente dos filtros de
              leitura para um clique aqui não ser confundido com "Filtrar". */}
          <div className="ml-auto flex items-end gap-2 border-l border-gray-200 pl-4">
            <div className="mr-1 hidden sm:block text-[10px] text-gray-400 uppercase tracking-wide self-center pr-1">
              Buscar no PNCP
            </div>
            {fonte?.fonte !== 'prioritarios' && (
              <label className="flex items-center gap-2 text-xs text-gray-600 pb-2"
                     title="Restringe às moléculas com contrato nos últimos 24 meses. Só se aplica quando não há lista de prioritários.">
                <input type="checkbox" checked={config.apenas_vigentes}
                  onChange={e => setConfig(c => ({ ...c, apenas_vigentes: e.target.checked }))} className="rounded" />
                Só carteira recente
              </label>
            )}
            {varredura?.rodando ? (
              <button onClick={cancelar} disabled={varredura?.cancelar}
                title="Para na próxima molécula. O que já foi encontrado é gravado."
                className="flex items-center gap-2 px-5 py-2 bg-red-600 hover:bg-red-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-60">
                <StopCircle size={15} />
                {varredura?.cancelar ? 'Parando…' : 'Cancelar'}
              </button>
            ) : (
              <button onClick={varrer}
                className="flex items-center gap-2 px-5 py-2 bg-sky-600 hover:bg-sky-700 text-white text-sm font-medium rounded-lg transition">
                <RefreshCw size={15} /> Buscar disputas abertas
              </button>
            )}
          </div>
        </div>

        {varredura?.rodando && (
          <div className="space-y-1.5">
            <div className="flex justify-between text-xs text-gray-500">
              <span className="truncate">{varredura.mensagem}</span>
              <span>{varredura.atual}/{varredura.total || '?'}</span>
            </div>
            <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
              <div className="h-full bg-sky-600 transition-all" style={{ width: `${pct}%` }} />
            </div>
          </div>
        )}
        {/* 13/11/2026: erro da rodada (canário, cliente indisponível) aparecia
            como "undefined disputa(s)" na linha verde. */}
        {varredura && !varredura.rodando && varredura.erro && (
          <p className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2 font-medium">
            ⚠ A varredura falhou: {varredura.erro}
          </p>
        )}
        {varredura && !varredura.rodando && varredura.resultado && !varredura.erro && (
          <p className="text-xs text-emerald-700">
            {varredura.resultado.achados} disputa(s) aberta(s) em {varredura.resultado.moleculas} moléculas
            {varredura.resultado.novas ? ` · ${varredura.resultado.novas} nova(s)` : ''}.
            {/* Zero sem ressalva é o pior resultado possível nesta aba: quem lê
                conclui que não há disputa aberta no país, quando pode ser que a
                rodada tenha parado no meio ou nem consultado parte do catálogo. */}
            {varredura.resultado.cancelado && (
              <span className="block mt-1 text-red-700 font-medium">
                ⚠ A rodada foi INTERROMPIDA antes do fim — o que está na tela é parcial,
                e o acervo anterior foi preservado de propósito. Rode de novo.
              </span>
            )}
            {varredura.resultado.falhas_busca > 0 && (
              <span className="block mt-1 text-red-700 font-medium">
                ⚠ {varredura.resultado.falhas_busca} molécula(s) NÃO puderam ser consultadas
                (o PNCP falhou) — para elas, "nada aberto" não quer dizer que não há disputa.
                Rode de novo.
                {varredura.resultado.falhas_busca_exemplos?.length > 0 && (
                  <span className="block text-[11px] font-normal opacity-90 mt-0.5">
                    {varredura.resultado.falhas_busca_exemplos.join(' · ')}
                  </span>
                )}
              </span>
            )}
            {varredura.resultado.moleculas_truncadas?.length > 0 && (
              <span className="block mt-1 text-amber-700">
                ⚠ Teto de resultados atingido em: {varredura.resultado.moleculas_truncadas.join(' · ')}
                {' '}— parte dos editais dessas moléculas não foi baixada.
              </span>
            )}
            {varredura.resultado.lista_truncada && (
              <span className="block mt-1 text-red-700 font-medium">
                ⚠ Consultou{' '}
                {varredura.resultado.moleculas_pedidas - varredura.resultado.moleculas_cortadas}{' '}
                de {varredura.resultado.moleculas_pedidas} substâncias —{' '}
                <strong>{varredura.resultado.moleculas_cortadas} ficaram de fora</strong>{' '}
                pelo limite. O corte é alfabético, então some sempre o mesmo fim da lista
                {varredura.resultado.primeira_cortada
                  ? `, a partir de "${varredura.resultado.primeira_cortada}"` : ''}.
              </span>
            )}
          </p>
        )}
      </div>

      <div className="bg-white rounded-xl shadow-sm border border-gray-100 px-4 py-3">
        <EsferaFiltro valor={esferas} onChange={setEsferas} contagem={contagemEsfera} />
      </div>

      {meta.truncado && (
        <div className="flex items-center justify-between gap-3 bg-amber-50 border border-amber-200 rounded-xl px-4 py-2.5 text-sm text-amber-800">
          <span className="flex items-center gap-2">
            <AlertTriangle size={15} className="flex-shrink-0" />
            Mostrando {meta.exibidos.toLocaleString('pt-BR')} de {meta.total.toLocaleString('pt-BR')}.
            Refine o filtro, ou aumente o limite e clique em Filtrar.
          </span>
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-10 text-gray-400 text-sm gap-2">
          <RefreshCw size={16} className="animate-spin" /> Carregando…
        </div>
      ) : linhas.length === 0 ? (
        <div className="bg-white rounded-xl shadow-sm p-10 text-center">
          <Radar size={28} className="mx-auto text-gray-300 mb-2" />
          <p className="text-sm text-gray-500">Nenhuma disputa aberta registrada.</p>
          <p className="text-xs text-gray-400 mt-1">
            Clique em “Buscar disputas abertas”. Editais abertos duram dias, então vale repetir com frequência.
          </p>
        </div>
      ) : (
        <div className="bg-white rounded-xl shadow-sm">
          <div className="px-6 py-4 border-b flex items-center justify-between flex-wrap gap-2">
            <h2 className="font-semibold text-gray-700">
              {linhas.length.toLocaleString('pt-BR')} disputa(s) aberta(s)
            </h2>
            <div className="flex items-center gap-3">
              <span className="text-xs text-gray-400">Clique numa linha para abrir no PNCP</span>
              {resumo?.novas > 0 && (
                <button onClick={marcarLidas}
                  className="text-xs px-3 py-1.5 border border-gray-200 rounded-lg hover:bg-gray-50">
                  Marcar {resumo.novas} como lidas
                </button>
              )}
            </div>
          </div>
          <DataTable
            ordemInicial={{ col: 'PUBLICADO', dir: 'desc' }}  // regra do Luiz (30/10/2026): mais novo primeiro
            rows={soComRegra ? linhasComRegra : linhas}
            chips={linhasComRegra.length ? [{ key: 'regra', rot: 'Órgão com regra', qtd: linhasComRegra.length,
              dica: 'Editais de órgãos que têm regra no painel de Regras (não cotar, inadimplente, só exclusivos…)' }] : null}
            chipAtivo={soComRegra ? 'regra' : ''}
            onChip={k => setSoComRegra(k === 'regra')}
            columns={COLS}
            pageSize={50}
            exportNome="oportunidades_abertas"
            exportPdf
            onRowClick={row => row._link && window.open(row._link, '_blank', 'noopener')}
            cellLinks={{ PRINCIPIO_ATIVO: { href: row => urlFichaMolecula(row.PRINCIPIO_ATIVO), title: 'Abrir a ficha da molécula numa aba nova' } }}
            getRowClass={row => row._rel === 2 ? 'bg-emerald-50'
                              : row._dias !== null && row._dias <= 3 ? 'bg-amber-50' : ''}
          />
        </div>
      )}
    </div>
  )
}
