/**
 * Busca por ÓRGÃO — o que este órgão tem com proposta ABERTA agora, item a item.
 *
 * Pedido do Luiz (15/10/2026): a busca por molécula só acha o edital se o nome
 * escrito pelo órgão bater com as nossas listas — e muitos editais abertos
 * não batem. Aqui a molécula não entra na consulta: o backend traz todos os
 * editais abertos do órgão, abre os itens e classifica cada um:
 *   PORTFOLIO    casou com prioritários / contratos / REME
 *   MEDICAMENTO  tem cara de medicamento, mas o nome não está nas listas
 *   OUTRO        o resto (material, serviço…) — escondido por padrão
 *   SEM_ITENS    o PNCP não devolveu itens — o edital NÃO some
 *
 * Consulta sob demanda, nada é gravado. Ver services/busca_por_orgao.py.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { Building2, Search, RefreshCw, AlertTriangle, Info, ClipboardList, X } from 'lucide-react'
import api from '../api/client'
import DataTable from './DataTable'
import FichaLabModal from './FichaLabModal'

const CLASSES = {
  PORTFOLIO:   { rot: 'Do portfólio', cor: 'bg-emerald-100 text-emerald-800 border-emerald-200',
                 dica: 'O item casou com uma molécula das nossas listas (prioritários, contratos ou REME).' },
  MEDICAMENTO: { rot: 'Medicamento fora das listas', cor: 'bg-sky-100 text-sky-800 border-sky-200',
                 dica: 'Tem cara de medicamento (descritor CATMAT, dose + forma, ou objeto do edital é medicamento), mas o nome não está nas nossas listas. É aqui que aparecem os editais que a busca por molécula não acha.' },
  SEM_ITENS:   { rot: 'Sem itens', cor: 'bg-amber-100 text-amber-800 border-amber-200',
                 dica: 'O PNCP não devolveu a lista de itens (lista vazia ou falha de rede). O edital fica na tela com o objeto — abra no portal.' },
  OUTRO:       { rot: 'Outros itens', cor: 'bg-gray-100 text-gray-600 border-gray-200',
                 dica: 'Material, serviço e o que não parece medicamento.' },
}
const MOTIVO = {
  lista: 'nas listas', descritor: 'descritor de medicamento',
  dose_forma: 'dose + forma', objeto: 'pelo objeto do edital',
}

const COLUNAS = ['PUBLICADO', 'ENCERRA', 'DIAS', 'UNIDADE', 'UASG', 'UF', 'OBJETO', 'ITEM', 'DESCRICAO_ITEM',
                 'QTD', 'VL_UNIT_ESTIMADO', 'VL_TOTAL_ITEM', 'CLASSE', 'POR_QUE', 'MOLECULA', 'FONTE']

const fmtData = iso => {
  const d = String(iso || '').slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(d) ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : ''
}
const diasAte = iso => {
  const d = String(iso || '').slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) return null
  const hoje = new Date(); hoje.setHours(0, 0, 0, 0)
  return Math.round((new Date(`${d}T00:00:00`) - hoje) / 86400000)
}
const fmtCnpj = c => {
  const d = String(c || '').replace(/\D/g, '')
  return d.length === 14 ? `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}` : c
}

/* Ficha "Dados para o laboratório" (28/10/2026) — a mesma da Prospecção por
   molécula. Só para o que pode virar proposta de medicamento: OUTRO
   (material, serviço) fica sem ficha. */
const CLASSES_COM_FICHA = ['PORTFOLIO', 'MEDICAMENTO', 'SEM_ITENS']

/* Converte a linha desta busca para o formato que a ficha lê. O título do
   cartão é a molécula; item fora das listas não tem molécula, então usa o
   começo da descrição (até o primeiro ':' ou ','). Orçamento sigiloso não
   leva valor — e a ficha só mostra valor se o usuário ligar a chave. */
function linhaParaFicha(l) {
  const desc = String(l.descricao_item || '').trim()
  const titulo = String(l.moleculas || '').trim() || desc.split(/[:,;]/)[0].trim()
  return {
    principio_ativo: titulo,
    descricao_item: desc,
    objeto: l.objeto,
    orgao: l.orgao,
    municipio: l.municipio,
    uf: l.uf,
    modalidade: l.modalidade,
    data_publicacao: l.data_publicacao,
    encerramento_proposta: l.encerramento_proposta,
    quantidade: l.quantidade,
    valor_total: l.sigiloso ? 0 : l.valor_total_item,
    preco_unitario: l.sigiloso ? 0 : l.valor_unitario,
    numero_controle: l.numero_controle,
    link: l.link,
  }
}

/* Selo "N editais" à frente do nome do órgão — o resultado da ÚLTIMA busca
   (pedido do Luiz, 15/10/2026). É uma foto com data: edital encerra e outro
   abre, então o título diz quando foi e com quais UFs. */
function UltimaBusca({ u }) {
  if (!u) return null
  const quando = fmtData(u.buscado_em)
  const titulo = `Última busca em ${quando}${u.ufs ? ` (${u.ufs})` : ' (todas as UFs)'}: `
    + `${u.editais} edital(is) aberto(s) — ${u.portfolio} com item do portfólio, `
    + `${u.medicamento} com medicamento fora das listas`
  if (!u.editais) {
    return (
      <span title={titulo}
        className="shrink-0 px-1.5 py-0.5 rounded border border-gray-200 bg-gray-50 text-[10px] font-medium text-gray-400">
        0 abertos · {quando.slice(0, 5)}
      </span>
    )
  }
  return (
    <span title={titulo}
      className={`shrink-0 px-1.5 py-0.5 rounded border text-[10px] font-semibold ${
        u.portfolio ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                    : 'bg-sky-50 text-sky-700 border-sky-200'}`}>
      {u.editais} edita{u.editais === 1 ? 'l' : 'is'} · {quando.slice(0, 5)}
    </span>
  )
}

/* De onde veio a prioridade do publicador (16/10/2026). */
function OrigemPublicador({ u }) {
  if (u.origem === 'escolha') {
    return (
      <span title={`Você escolheu esta unidade para este texto${u.vezes ? ` (${u.vezes}x)` : ''} — buscar só pelo texto já vai direto para ela.`}
        className="shrink-0 px-1.5 py-0.5 rounded border border-amber-300 bg-amber-50 text-[10px] font-semibold text-amber-800">
        ★ sua escolha
      </span>
    )
  }
  if (u.origem === 'vinculo') {
    return (
      <span title={`Vínculo aprovado (aba PNCP → Vínculos) dos clientes: ${(u.clientes || []).join('; ')}`}
        className="shrink-0 px-1.5 py-0.5 rounded border border-emerald-300 bg-emerald-50 text-[10px] font-semibold text-emerald-800">
        ✓ vínculo
      </span>
    )
  }
  return null
}

export default function BuscaPorOrgao({ ufsDisp = [] }) {
  const [orgao, setOrgao] = useState('')
  const [ufs, setUfs] = useState([])
  const [sugestoes, setSugestoes] = useState([])
  // Unidades que o sistema já viu PUBLICANDO no PNCP (16/10/2026). Escolher
  // uma consulta pelo par exato CNPJ publicador + UASG ("cnpj:uasg").
  const [unidadesSug, setUnidadesSug] = useState([])
  const [selecionado, setSelecionado] = useState('')   // chave "cnpj:uasg" ou CNPJ escolhido
  // O que o usuário DIGITOU antes de escolher na lista — vai junto na busca
  // para o sistema aprender "este texto → este publicador" (16/10/2026).
  const [textoDigitado, setTextoDigitado] = useState('')
  const [mostrarSug, setMostrarSug] = useState(false)
  const [loading, setLoading] = useState(false)
  const [erro, setErro] = useState('')
  const [res, setRes] = useState(null)
  const [classe, setClasse] = useState('')          // '' = portfólio + medicamento + sem itens
  const [unidade, setUnidade] = useState('')
  const [ficha, setFicha] = useState(null)        // linha no formato da ficha, ou null
  // Várias unidades marcadas para buscar JUNTAS (Luiz, 28/10/2026 — ex.: as 3
  // secretarias estaduais da PB). Cada uma: { chave: "cnpj:uasg", rotulo }.
  // O backend recebe "par1+par2+..." e faz uma consulta por CNPJ.
  const [marcadas, setMarcadas] = useState([])
  const timer = useRef(null)
  // Sobe a cada busca concluída: a lista de órgãos é recarregada e o
  // contador "N editais" ao lado do nome já sai atualizado.
  const [versaoBusca, setVersaoBusca] = useState(0)

  // Autocomplete: só clientes nossos. Texto livre continua valendo (CNPJ,
  // UASG ou nome de qualquer órgão). Com UF marcada, só aparecem órgãos
  // daquelas UFs — e com o campo vazio a lista mostra os clientes da UF
  // (pedido do Luiz, 15/10/2026).
  useEffect(() => {
    clearTimeout(timer.current)
    const t = orgao.trim()
    if (t.length < 3 && !ufs.length) { setSugestoes([]); setUnidadesSug([]); return }
    // Com um órgão escolhido, o campo mostra o RÓTULO dele — não se busca pelo
    // rótulo; com UF marcada a lista volta a ser a da UF (já com o contador).
    if (selecionado && !ufs.length) { setSugestoes([]); setUnidadesSug([]); return }
    timer.current = setTimeout(() => {
      const comTexto = t.length >= 3 && !selecionado
      const params = { q: comTexto ? t : '', limite: comTexto ? 15 : 100 }
      if (ufs.length) params.ufs = ufs.join(',')
      api.get('/prospeccao/orgao/sugestoes', { params })
        .then(r => { setSugestoes(r.data.orgaos ?? []); setUnidadesSug(r.data.unidades ?? []) })
        .catch(() => { setSugestoes([]); setUnidadesSug([]) })
    }, 300)
    return () => clearTimeout(timer.current)
  }, [orgao, ufs, versaoBusca, selecionado])

  function buscar(valor = selecionado || orgao, rotulo = '') {
    const alvo = String(valor || '').trim()
    if (alvo.length < 3) { setErro('Informe o CNPJ, a UASG ou o nome do órgão.'); return }
    setLoading(true); setErro(''); setMostrarSug(false)
    const params = { orgao: alvo }
    // Escolha feita na lista a partir de um texto digitado → aprendizado.
    if (textoDigitado.trim().length >= 3 && alvo !== textoDigitado.trim()) {
      params.texto = textoDigitado.trim()
      if (rotulo) params.rotulo = rotulo
    }
    if (ufs.length) params.ufs = ufs.join(',')
    api.get('/prospeccao/orgao/abertos', { params, timeout: 300000 })
      .then(r => { setRes(r.data); setClasse(''); setUnidade(''); setVersaoBusca(v => v + 1) })
      .catch(e => { setRes(null); setErro(e.response?.data?.detail || String(e)) })
      .finally(() => setLoading(false))
  }

  function escolher(s) {
    setOrgao(s.nome)
    setSelecionado(s.cnpj)
    setMostrarSug(false)
    buscar(s.cnpj, `${s.nome} (cliente ${fmtCnpj(s.cnpj)})`)
  }

  const rotuloUnidade = u => `${u.unidade || u.orgao} — ${u.orgao} (UASG ${u.uasg})`

  function alternarMarcada(u) {
    setMarcadas(m => m.some(x => x.chave === u.chave)
      ? m.filter(x => x.chave !== u.chave)
      : [...m, { chave: u.chave, rotulo: rotuloUnidade(u), curto: u.unidade || u.orgao, uasg: u.uasg, u }])
  }

  function buscarMarcadas() {
    if (marcadas.length === 1) return escolherUnidade(marcadas[0].u)
    buscar(marcadas.map(m => m.chave).join('+'),
           `${marcadas.length} unidades: ${marcadas.map(m => m.rotulo).join('; ')}`)
  }

  function escolherUnidade(u) {
    const rotulo = rotuloUnidade(u)
    setOrgao(rotulo)
    setSelecionado(u.chave)
    setMostrarSug(false)
    buscar(u.chave, rotulo)
  }


  const linhas = useMemo(() => {
    if (!res) return []
    return res.linhas
      .filter(l => classe ? l.classe === classe : l.classe !== 'OUTRO')
      .filter(l => !unidade || `${l.unidade || l.orgao}${l.uasg ? ` (${l.uasg})` : ''}` === unidade)
      .map(l => {
        const dias = diasAte(l.encerramento_proposta)
        // Orçamento sigiloso (Lei 14.133, art. 24): o PNCP não publica o
        // valor — a célula diz isso em vez de ficar vazia como "sem preço".
        const valor = v => l.sigiloso ? 'sigiloso' : (v || '')
        return {
          PUBLICADO: fmtData(l.data_publicacao),
          ENCERRA: fmtData(l.encerramento_proposta),
          DIAS: dias === null ? '' : dias,
          UNIDADE: l.unidade || l.orgao || fmtCnpj(l.cnpj_orgao),
          UASG: l.uasg,
          UF: l.uf,
          EDITAL: l.numero_controle,
          OBJETO: l.objeto,
          ITEM: l.numero_item,
          DESCRICAO_ITEM: l.descricao_item || (l.classe === 'SEM_ITENS' ? '(o PNCP não devolveu os itens — abra o edital)' : ''),
          QTD: l.quantidade || '',
          VL_UNIT_ESTIMADO: valor(l.valor_unitario),
          VL_TOTAL_ITEM: valor(l.valor_total_item),
          CLASSE: CLASSES[l.classe]?.rot ?? l.classe,
          POR_QUE: MOTIVO[l.motivo] ?? '',
          MOLECULA: l.moleculas,
          FONTE: l.fontes,
          LINK: l.link,
          _link: l.link,
          _classe: l.classe,
          _raw: l,
        }
      })
  }, [res, classe, unidade])

  const chips = res ? ['PORTFOLIO', 'MEDICAMENTO', 'SEM_ITENS', 'OUTRO'].map(k => ({
    key: k, rot: CLASSES[k].rot, qtd: res.contagem?.[k] ?? 0, dica: CLASSES[k].dica,
    cor: CLASSES[k].cor,
  })) : null

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Building2 size={16} className="text-brand-600" />
          <p className="text-xs font-semibold text-gray-600 uppercase tracking-wide">
            O que este órgão tem aberto agora
          </p>
        </div>
        <p className="text-xs text-gray-500">
          Traz <strong>todos os editais com proposta aberta</strong> do órgão e confere item a item —
          sem depender do nome da molécula. Itens de medicamento que não estão nas nossas listas
          aparecem como <strong>"Medicamento fora das listas"</strong>. Escolhendo um cliente nosso,
          a busca usa os publicadores aprovados em Vínculos (quem assina o contrato nem sempre é quem
          publica no PNCP).
        </p>

        <div className="flex items-end gap-3 flex-wrap">
          <div className="flex-1 min-w-[280px] relative">
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">
              Órgão <span className="normal-case text-gray-400">(CNPJ, UASG ou nome — clientes nossos aparecem na lista)</span>
            </label>
            <input value={orgao}
              onChange={e => { setOrgao(e.target.value); setTextoDigitado(e.target.value); setSelecionado(''); setMostrarSug(true) }}
              onFocus={() => setMostrarSug(true)}
              onBlur={() => setTimeout(() => setMostrarSug(false), 200)}
              onKeyDown={e => e.key === 'Enter' && (marcadas.length ? buscarMarcadas() : buscar())}
              placeholder={ufs.length
                ? `Clique para ver os clientes de ${ufs.join(', ')} ou digite…`
                : 'SECRETARIA DA SAUDE, 07.954.480/0001-79, 240001…'}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
            {mostrarSug && (sugestoes.length > 0 || unidadesSug.length > 0) && (
              <div className="absolute z-20 mt-1 w-full bg-white border border-gray-200 rounded-lg shadow-lg max-h-96 overflow-auto">
                {unidadesSug.length > 0 && (
                  <div className="px-3 py-1.5 text-[10px] uppercase tracking-wide text-brand-700 bg-brand-50 border-b border-brand-100"
                       title="Quem PUBLICA no PNCP (CNPJ publicador + UASG). Vem primeiro: a sua escolha anterior para este texto, depois a unidade aprovada nos Vínculos dos nossos clientes, depois as unidades que o sistema já viu com esse nome.">
                    Publicador no PNCP (prioridade) — {unidadesSug.length}
                    <span className="normal-case text-gray-400"> · marque a caixinha para buscar várias juntas</span>
                  </div>
                )}
                {unidadesSug.map(u => {
                  const marcada = marcadas.some(x => x.chave === u.chave)
                  return (
                  <div key={u.chave}
                    className={`flex items-stretch border-b border-gray-50 last:border-0 ${marcada ? 'bg-brand-50' : ''}`}>
                  {/* preventDefault: marcar NÃO tira o foco do campo, então a lista fica aberta */}
                  <label title="Marcar para buscar junto com outras unidades"
                    onMouseDown={e => { e.preventDefault(); alternarMarcada(u) }}
                    className="flex items-center px-3 cursor-pointer hover:bg-brand-100">
                    <input type="checkbox" readOnly checked={marcada} tabIndex={-1}
                      className="rounded accent-brand-600 pointer-events-none" />
                  </label>
                  <button type="button" onMouseDown={() => escolherUnidade(u)}
                    className="flex-1 text-left pr-3 py-2 hover:bg-brand-50 text-sm">
                    <div className="flex items-center gap-2 font-medium text-gray-800">
                      <UltimaBusca u={u.ultima_busca} />
                      <OrigemPublicador u={u} />
                      <span>{u.unidade || u.orgao}</span>
                    </div>
                    <div className="text-[11px] text-gray-500">
                      {u.orgao} · {fmtCnpj(u.cnpj)} · UASG {u.uasg} · {u.uf} · {u.registros} registro(s) no acervo
                      {u.clientes?.length > 0 && (
                        <span className="text-emerald-700"> · publica por {u.clientes.length} cliente(s) nosso(s)</span>
                      )}
                    </div>
                  </button>
                  </div>
                  )
                })}
                {sugestoes.length > 0 && (
                  <div className="px-3 py-1.5 text-[10px] uppercase tracking-wide text-gray-400 bg-gray-50 border-y border-gray-100">
                    Clientes nossos — {sugestoes.length}{ufs.length ? ` em ${ufs.join(', ')}` : ''}
                  </div>
                )}
                {sugestoes.map(s => (
                  <button key={s.cnpj} type="button" onMouseDown={() => escolher(s)}
                    className="w-full text-left px-3 py-2 hover:bg-brand-50 text-sm border-b border-gray-50 last:border-0">
                    <div className="flex items-center gap-2 font-medium text-gray-800">
                      <UltimaBusca u={s.ultima_busca} />
                      <span>{s.nome}</span>
                    </div>
                    <div className="text-[11px] text-gray-500">
                      {fmtCnpj(s.cnpj)} · {s.uf} · {s.contratos} linha(s) de contrato ·{' '}
                      {s.vinculos
                        ? <span className="text-emerald-700">{s.vinculos} publicador(es) aprovado(s)</span>
                        : <span className="text-amber-700">sem vínculo de publicador</span>}
                      {s.publica_como?.length > 0 && (
                        <div className="text-emerald-700">publica como: {s.publica_como.join(' · ')}</div>
                      )}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
          <button onClick={() => (marcadas.length ? buscarMarcadas() : buscar())} disabled={loading}
            className="flex items-center gap-2 px-5 py-2 bg-brand-600 text-white text-sm rounded-lg hover:bg-brand-700 transition disabled:opacity-60">
            {loading ? <RefreshCw size={14} className="animate-spin" /> : <Search size={14} />}
            {loading ? 'Buscando no PNCP…'
              : marcadas.length > 1 ? `Buscar as ${marcadas.length} unidades` : 'Buscar editais abertos'}
          </button>
        </div>

        {marcadas.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap text-xs">
            <span className="text-[10px] font-medium text-gray-500 uppercase tracking-wide mr-1">
              Buscar juntas ({marcadas.length})
            </span>
            {marcadas.map(m => (
              <span key={m.chave} title={m.rotulo}
                className="inline-flex items-center gap-1 pl-2 pr-1 py-0.5 rounded-md border border-brand-200 bg-brand-50 text-brand-800">
                {m.curto} <span className="text-brand-500">· {m.uasg}</span>
                <button type="button" onClick={() => setMarcadas(x => x.filter(y => y.chave !== m.chave))}
                  className="p-0.5 rounded hover:bg-brand-100"><X size={11} /></button>
              </span>
            ))}
            <button type="button" onClick={() => setMarcadas([])}
              className="text-[11px] text-gray-500 underline ml-1">limpar</button>
          </div>
        )}

        <div>
          <div className="flex items-center justify-between mb-2">
            <label className="text-[10px] font-medium text-gray-500 uppercase tracking-wide">
              UFs {ufs.length ? `(${ufs.length} selecionada${ufs.length > 1 ? 's' : ''})` : '— vazio busca em todas'}
            </label>
            {ufs.length > 0 && (
              <button onClick={() => setUfs([])} className="text-[11px] text-gray-500 underline">limpar</button>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {ufsDisp.map(uf => {
              const ativo = ufs.includes(uf)
              return (
                <button key={uf}
                  onClick={() => setUfs(u => u.includes(uf) ? u.filter(x => x !== uf) : [...u, uf])}
                  className={`px-2.5 py-1 rounded-md border text-xs font-medium transition ${
                    ativo ? 'bg-brand-600 text-white border-brand-600'
                          : 'bg-white text-gray-600 border-gray-200 hover:border-brand-400'}`}>
                  {uf}
                </button>
              )
            })}
          </div>
        </div>
      </div>

      {erro && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{erro}</p>
        </div>
      )}

      {res && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-3">
          <div className="flex items-start gap-2 text-xs text-gray-600">
            <Info size={14} className="flex-shrink-0 mt-0.5 text-brand-600" />
            <p>
              <strong>{res.editais.length}</strong> edital(is) com proposta aberta publicados por{' '}
              <strong>{res.escopo.descricao}</strong>
              {res.escopo.ufs?.length ? <> em <strong>{res.escopo.ufs.join(', ')}</strong></> : ' em todas as UFs'}
              {' '}· {res.linhas.filter(l => l.classe !== 'SEM_ITENS').length} item(ns) lidos
              {' '}· vocabulário de {res.escopo.vocabulario} molécula(s).
            </p>
          </div>
          {(res.avisos || []).map((a, i) => (
            <div key={i} className="flex items-start gap-2 bg-amber-50 border border-amber-200 rounded-lg p-3 text-xs text-amber-800">
              <AlertTriangle size={14} className="flex-shrink-0 mt-0.5" /><p>{a}</p>
            </div>
          ))}
          {res.editais.length === 0 && res.recusados?.length > 0 && (
            <div className="bg-sky-50 border border-sky-200 rounded-lg p-3 text-xs text-sky-900 space-y-2">
              <p>
                O PNCP devolveu editais abertos destes órgãos para a sua busca, mas o nome
                não casou com o que você digitou. Se um deles for o órgão certo, clique para buscar por ele:
              </p>
              <div className="flex flex-wrap gap-1.5">
                {res.recusados.map(r => (
                  <button key={`${r.cnpj}:${r.uasg}`} type="button"
                    onClick={() => escolherUnidade({ ...r, chave: `${r.cnpj}:${r.uasg}` })}
                    className="px-2 py-1 rounded border border-sky-300 bg-white hover:bg-sky-100 text-left">
                    <span className="font-medium">{r.unidade || r.orgao}</span>
                    <span className="text-sky-700"> · {r.orgao} · {r.uf} · {r.editais} edital(is)</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {res.unidades?.length > 1 && (
            <div className="flex items-center gap-2 text-xs">
              <label className="text-gray-500 uppercase tracking-wide text-[10px]">Unidade</label>
              <select value={unidade} onChange={e => setUnidade(e.target.value)}
                className="border border-gray-300 rounded-lg px-2 py-1 text-xs">
                <option value="">Todas ({res.unidades.length})</option>
                {res.unidades.map(u => (
                  <option key={u.unidade} value={u.unidade}>{u.unidade} — {u.editais} edital(is)</option>
                ))}
              </select>
            </div>
          )}
          <DataTable
            ordemInicial={{ col: 'PUBLICADO', dir: 'desc' }}  // regra do Luiz (30/10/2026): mais novo primeiro
            rows={linhas}
            columns={COLUNAS}
            exportExtraColumns={['EDITAL', 'LINK']}
            pageSize={50}
            exportNome="editais_abertos_por_orgao"
            exportPdf
            colTipos={{ VL_UNIT_ESTIMADO: 'brl', VL_TOTAL_ITEM: 'brl', QTD: 'qty', PUBLICADO: 'text', ENCERRA: 'text', DIAS: 'qty', ITEM: 'text', UASG: 'text' }}
            chips={chips}
            chipAtivo={classe}
            chipsTitulo="Itens"
            onChip={k => setClasse(k)}
            getRowClass={r => r._classe === 'PORTFOLIO' ? 'bg-emerald-50/40'
                            : r._classe === 'MEDICAMENTO' ? 'bg-sky-50/40'
                            : r._classe === 'SEM_ITENS' ? 'bg-amber-50/40' : ''}
            onRowClick={row => row._link && window.open(row._link, '_blank', 'noopener')}
            rowAction={{
              icon: ClipboardList,
              title: 'Dados para o laboratório',
              visivel: row => CLASSES_COM_FICHA.includes(row._classe),
              onClick: row => setFicha(linhaParaFicha(row._raw)),
            }}
          />
          <p className="text-[11px] text-gray-400">
            Sem chip ligado a tabela mostra portfólio, medicamento fora das listas e editais sem itens
            (os "outros itens" ficam no chip). Clique na linha para abrir o edital no PNCP.
          </p>
        </div>
      )}

      {ficha && <FichaLabModal row={ficha} onClose={() => setFicha(null)} onErro={setErro} />}
    </div>
  )
}
